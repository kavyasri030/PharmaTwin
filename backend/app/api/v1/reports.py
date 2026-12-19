"""Reports API with DB persistence, full-detail ReportLab PDF generation, and real-time sync."""
from datetime import datetime
from io import BytesIO
from typing import Any, Dict, List, Optional
from html import escape as xml_escape
import uuid

from bson import ObjectId
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.api.v1.auth import get_current_user
from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.models.models import User, UserRole

router = APIRouter()

USP_TIME_POINTS_MIN = [0, 5, 10, 15, 20, 30, 45, 60]


class ReportGenerateBody(BaseModel):
    batch_id: Optional[str] = None
    report_type: str = "STABILITY"
    title: Optional[str] = None
    prediction_id: Optional[str] = None


def build_optimization_recommendations(input_params: Dict[str, Any], result: Dict[str, Any]) -> List[str]:
    """Generate actionable pharmaceutical formulation & stability optimization recommendations."""
    recs: List[str] = []
    temp = float(input_params.get("temperature_c", 25.0) or 25.0)
    humid = float(input_params.get("humidity_rh", 60.0) or 60.0)
    ph = float(input_params.get("ph_level", 7.0) or 7.0)
    drug_load = float(input_params.get("drug_load_percent", 40.0) or 40.0)
    packaging = str(input_params.get("packaging_type", "Blister") or "Blister")
    dosage_form = str(input_params.get("dosage_form", "Tablet") or "Tablet")
    deg_risk = float(result.get("degradation_risk", 0.0) or 0.0)
    stab_score = float(result.get("stability_score", 0.0) or 0.0)
    dissolution = result.get("dissolution_profile") or []

    if humid >= 65 or deg_risk >= 0.15:
        if "alu" not in packaging.lower():
            recs.append(
                f"Moisture Barrier Upgrade: High RH ({humid:.0f}%) or degradation risk ({deg_risk * 100:.1f}%) detected; "
                f"switch from {packaging} to Alu-Alu Cold Formed Blister or HDPE bottle with molecular-sieve desiccant."
            )
        else:
            recs.append(
                f"Maintain Alu-Alu Moisture Seal: Store at <= {min(30, int(temp))}°C and include inline desiccant validation to contain hydrolysis."
            )

    if temp >= 30:
        recs.append(
            f"Thermal Stress Control: Under {temp:.0f}°C exposure, incorporate antioxidant stabilizer (e.g., BHT/alpha-tocopherol 0.05–0.1%) and label for controlled room temperature."
        )

    if dissolution and len(dissolution) >= 6:
        pct_30 = float(dissolution[5])
        pct_60 = float(dissolution[-1])
        if dosage_form in ("Extended Release", "Delayed Release"):
            recs.append(
                f"Modified Release Matrix Control: 30-min release is {pct_30:.1f}% and 60-min release is {pct_60:.1f}%. "
                "Verify HPMC/ethylcellulose polymer viscosity grade to prevent dose dumping."
            )
        elif pct_30 < 75.0:
            recs.append(
                f"Dissolution Enhancement Needed: 30-min drug release ({pct_30:.1f}%) is below USP Q=75–80% target; "
                "increase superdisintegrant (croscarmellose sodium 2–4%) or micronize the API."
            )
        else:
            recs.append(
                f"Dissolution Target Met: Predicted 30-min release is {pct_30:.1f}% and 60-min release is {pct_60:.1f}%, aligning with USP immediate-release acceptance criteria."
            )

    if drug_load > 65:
        recs.append(
            f"Direct Compression Blend Check: High drug load ({drug_load:.0f}%) can impair tabletability; "
            "consider microcrystalline cellulose / co-processed mannitol filler to protect hardness."
        )

    if ph < 4.5 or ph > 8.5:
        recs.append(
            f"Microenvironmental pH Buffering: Extreme formulation pH ({ph:.1f}) accelerates degradation; add a biocompatible buffer (citrate or phosphate)."
        )

    if stab_score >= 0.85 and deg_risk < 0.10:
        recs.append(
            "ICH Stability Readiness: Formulation exhibits strong stability (>= 85%) and low degradation risk (< 10%); proceed with formal ICH Q1A long-term & accelerated stability registration."
        )

    return recs or [
        "Baseline formulation parameters are within acceptable ICH Q1A stability bounds; monitor routine photostability & moisture barrier integrity."
    ]


def build_report_details_from_prediction(
    prediction_id: str,
    input_params: Dict[str, Any],
    result: Dict[str, Any],
    ai_provider: str,
    recommendations: List[str],
    batches: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Assemble full structured report payload from a prediction run."""
    dissolution_profile = [round(float(x), 2) for x in (result.get("dissolution_profile") or [])]
    dissolution_rows = [
        {"time_min": t, "release_pct": dissolution_profile[i]}
        for i, t in enumerate(USP_TIME_POINTS_MIN)
        if i < len(dissolution_profile)
    ]

    timeline = [round(float(x) * 100.0, 2) for x in (result.get("stability_timeline") or [])]
    lower_ci = [round(float(x) * 100.0, 2) for x in (result.get("stability_lower_ci") or [])]
    upper_ci = [round(float(x) * 100.0, 2) for x in (result.get("stability_upper_ci") or [])]

    milestone_months = [0, 3, 6, 9, 12, 18, 24]
    timeline_milestones = []
    for m in milestone_months:
        if m < len(timeline):
            timeline_milestones.append({
                "month": m,
                "mean_pct": timeline[m],
                "lower_ci_pct": lower_ci[m] if m < len(lower_ci) else timeline[m],
                "upper_ci_pct": upper_ci[m] if m < len(upper_ci) else timeline[m],
            })

    batch_comparisons = []
    for b in (batches or [])[:15]:
        batch_comparisons.append({
            "batch_id": b.get("batch_id", ""),
            "drug_name": b.get("drug_name", ""),
            "dosage_form": b.get("dosage_form", "Tablet"),
            "strength_mg": float(b.get("strength_mg", 0) or 0),
            "packaging_type": b.get("packaging_type", "Blister"),
            "stability_score_pct": round(float(b.get("stability_score", 0) or 0) * 100.0, 1),
            "degradation_risk_pct": round(float(b.get("degradation_risk", 0) or 0) * 100.0, 1),
            "predicted_shelf_life_months": round(float(b.get("predicted_shelf_life_months", 0) or 0), 1),
            "status": str(b.get("status", "active")).upper(),
        })

    deg_risk = float(result.get("degradation_risk", 0.0) or 0.0)
    diss_30 = dissolution_profile[5] if len(dissolution_profile) > 5 else 82.0
    diss_risk = round(max(0.02, min(0.95, 1.0 - (diss_30 / 100.0))), 4) if dissolution_profile else round(deg_risk * 0.6, 4)

    return {
        "prediction_id": prediction_id,
        "ai_provider": ai_provider,
        "input_params": {
            "drug_name": input_params.get("drug_name", "Unknown"),
            "dosage_form": input_params.get("dosage_form", "Tablet"),
            "drug_load_percent": float(input_params.get("drug_load_percent", 40.0) or 40.0),
            "strength_mg": float(input_params.get("strength_mg", 400.0) or 400.0),
            "temperature_c": float(input_params.get("temperature_c", 25.0) or 25.0),
            "humidity_rh": float(input_params.get("humidity_rh", 60.0) or 60.0),
            "ph_level": float(input_params.get("ph_level", 7.0) or 7.0),
            "packaging_type": input_params.get("packaging_type", "Blister"),
            "ich_zone": input_params.get("ich_zone", "II") or "II",
            "batch_id": input_params.get("batch_id") or "Workspace",
        },
        "metrics": {
            "shelf_life_months": round(float(result.get("shelf_life_months", 0) or 0), 1),
            "shelf_life_lower": round(float(result.get("shelf_life_lower", 0) or 0), 1),
            "shelf_life_upper": round(float(result.get("shelf_life_upper", 0) or 0), 1),
            "confidence_pct": round(float(result.get("confidence", 0) or 0) * 100.0, 1),
            "stability_score_pct": round(float(result.get("stability_score", 0) or 0) * 100.0, 1),
            "degradation_risk_pct": round(deg_risk * 100.0, 1),
            "dissolution_risk_pct": round(diss_risk * 100.0, 1),
            "failure_probability_pct": round(float(result.get("failure_probability", 0) or 0) * 100.0, 1),
            "is_anomaly": bool(result.get("is_anomaly", False)),
            "anomaly_score": round(float(result.get("anomaly_score", 0) or 0), 4),
        },
        "model_contributions": result.get("model_contributions") or {},
        "feature_importance": result.get("feature_importance") or {},
        "dissolution_profile": dissolution_profile,
        "dissolution_table": dissolution_rows,
        "stability_timeline_pct": timeline,
        "timeline_milestones": timeline_milestones,
        "explanation": result.get("explanation", ""),
        "recommendations": recommendations,
        "batch_comparisons": batch_comparisons,
    }


def _safe_para(text: Any, style: ParagraphStyle) -> Paragraph:
    return Paragraph(xml_escape(str(text if text is not None else "")).replace("\n", "<br/>"), style)


def _styled_table(rows: List[List[Any]], col_widths: Optional[List[float]] = None) -> Table:
    tbl = Table(rows, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0A2540")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 9),
            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 8.5),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F8FAFC"), colors.white]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ])
    )
    return tbl


def build_report_pdf_bytes(report_doc: Dict[str, Any], user_email: str = "") -> bytes:
    """Render a comprehensive regulatory & technical PDF report using ReportLab."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=str(report_doc.get("title") or "PharmaTwin AI Report"),
        author="PharmaTwin AI Platform",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "PTTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.HexColor("#0A2540"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "PTSub",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    h2_style = ParagraphStyle(
        "PTH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        textColor=colors.HexColor("#0369A1"),
        spaceBefore=10,
        spaceAfter=5,
    )
    body_style = ParagraphStyle(
        "PTBody",
        parent=styles["Normal"],
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#1E293B"),
    )

    details = report_doc.get("details") or {}
    inputs = details.get("input_params") or {}
    metrics = details.get("metrics") or {}
    models = details.get("model_contributions") or {}
    feat_imp = details.get("feature_importance") or {}
    diss_table = details.get("dissolution_table") or []
    milestones = details.get("timeline_milestones") or []
    recs = details.get("recommendations") or []
    batches = details.get("batch_comparisons") or []
    explanation = details.get("explanation") or ""

    created_val = report_doc.get("created_at")
    created_str = (
        created_val.strftime("%Y-%m-%d %H:%M UTC")
        if isinstance(created_val, datetime)
        else str(created_val or datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"))[:19]
    )

    story: List[Any] = [
        _safe_para("PHARMATWIN AI — PHARMACEUTICAL DIGITAL TWIN REPORT", title_style),
        _safe_para(
            report_doc.get("title") or f"{report_doc.get('report_type', 'STABILITY')} Analysis Report",
            sub_style,
        ),
        _styled_table(
            [
                ["Report Metadata", "Value", "Workspace & Audit", "Value"],
                ["Report ID", str(report_doc.get("report_id", "")), "Generated At", created_str],
                ["Report Type", str(report_doc.get("report_type", "STABILITY")), "Scope / Batch", str(report_doc.get("batch_id", "Workspace"))],
                ["AI Provider", str(details.get("ai_provider", "PharmaTwin Ensemble + Llama 3")), "Generated By", user_email or "Authenticated Researcher"],
            ],
            col_widths=[36 * mm, 52 * mm, 36 * mm, 54 * mm],
        ),
        Spacer(1, 6),
    ]

    if inputs or metrics:
        story.append(_safe_para("1. Formulation Input Parameters & Stability Summary", h2_style))
        summary_rows = [
            ["Formulation Input", "Value", "Predicted Outcome", "Value"],
            [
                "Drug / API",
                str(inputs.get("drug_name", "N/A")),
                "Predicted Shelf Life",
                f"{metrics.get('shelf_life_months', '--')} Months",
            ],
            [
                "Dosage Form",
                str(inputs.get("dosage_form", "N/A")),
                "95% Confidence Interval",
                f"{metrics.get('shelf_life_lower', '--')} – {metrics.get('shelf_life_upper', '--')} Months",
            ],
            [
                "Strength / Drug Load",
                f"{inputs.get('strength_mg', '--')} mg / {inputs.get('drug_load_percent', '--')}%",
                "Stability Index",
                f"{metrics.get('stability_score_pct', '--')}%",
            ],
            [
                "Temperature / Humidity",
                f"{inputs.get('temperature_c', '--')} °C / {inputs.get('humidity_rh', '--')} %RH",
                "Degradation Risk",
                f"{metrics.get('degradation_risk_pct', '--')}%",
            ],
            [
                "pH / Packaging",
                f"pH {inputs.get('ph_level', '--')} / {inputs.get('packaging_type', '--')}",
                "Dissolution / Failure Risk",
                f"{metrics.get('dissolution_risk_pct', '--')}% / {metrics.get('failure_probability_pct', '--')}%",
            ],
            [
                "ICH Climate Zone",
                f"Zone {inputs.get('ich_zone', 'II')}",
                "Confidence / Anomaly",
                f"{metrics.get('confidence_pct', '--')}% / {'Flagged' if metrics.get('is_anomaly') else 'Normal'}",
            ],
        ]
        story.append(_styled_table(summary_rows, col_widths=[40 * mm, 48 * mm, 44 * mm, 46 * mm]))

    if models or feat_imp:
        story.append(_safe_para("2. AI Ensemble Model Breakdown & Feature Importance", h2_style))
        if models:
            model_rows = [["Ensemble Model", "Predicted Shelf Life (Months)", "Role in Ensemble"]]
            role_labels = {
                "lstm": "Long-Short Term Temporal Degradation Forecasting",
                "xgboost": "Gradient-Boosted Non-Linear Formulation Stress",
                "bayesian": "Bayesian Uncertainty Quantification (95% CI)",
                "gru": "Gated Sequence Kinetics Validation",
            }
            for k, v in models.items():
                model_rows.append([str(k).upper(), f"{v} Months", role_labels.get(str(k).lower(), "Ensemble Contributor")])
            story.append(_styled_table(model_rows, col_widths=[36 * mm, 48 * mm, 94 * mm]))
            story.append(Spacer(1, 5))
        if feat_imp:
            feat_rows = [["Critical Quality Attribute / Factor", "Relative Importance (%)"]]
            for k, v in feat_imp.items():
                feat_rows.append([str(k), f"{round(float(v) * 100, 1)}%"])
            story.append(_styled_table(feat_rows, col_widths=[108 * mm, 70 * mm]))

    if diss_table:
        story.append(_safe_para("3. Predicted USP Drug Dissolution & Release Profile (0–60 Min)", h2_style))
        d_rows = [["Sampling Time (min)", "Cumulative Drug Release (%)", "Dissolution Stage"]]
        for pt in diss_table:
            t_min = pt.get("time_min", 0)
            pct = float(pt.get("release_pct", 0))
            stage = "Baseline" if t_min == 0 else ("USP Target Met (>=75%)" if pct >= 75 else "Progressive Release")
            d_rows.append([f"{t_min} min", f"{pct:.2f}%", stage])
        story.append(_styled_table(d_rows, col_widths=[48 * mm, 60 * mm, 70 * mm]))

    if milestones:
        story.append(_safe_para("4. 24-Month Stability Timeline & 95% Confidence Bounds", h2_style))
        t_rows = [["Storage Time (Months)", "Mean Potency / Stability (%)", "Lower 95% CI (%)", "Upper 95% CI (%)"]]
        for row in milestones:
            t_rows.append([
                f"Month {row.get('month', 0)}",
                f"{row.get('mean_pct', 0):.1f}%",
                f"{row.get('lower_ci_pct', 0):.1f}%",
                f"{row.get('upper_ci_pct', 0):.1f}%",
            ])
        story.append(_styled_table(t_rows, col_widths=[42 * mm, 52 * mm, 42 * mm, 42 * mm]))

    if batches:
        story.append(_safe_para("5. Workspace Batch Comparison & Benchmarking", h2_style))
        b_rows = [["Batch ID", "Drug & Form", "Strength", "Packaging", "Stability", "Deg. Risk", "Status"]]
        for b in batches[:10]:
            b_rows.append([
                str(b.get("batch_id", "")),
                f"{b.get('drug_name', '')} {b.get('dosage_form', '')}",
                f"{round(float(b.get('strength_mg', 0)))} mg",
                str(b.get("packaging_type", "")),
                f"{b.get('stability_score_pct', 0)}%",
                f"{b.get('degradation_risk_pct', 0)}%",
                str(b.get("status", "")),
            ])
        story.append(_styled_table(b_rows, col_widths=[24 * mm, 46 * mm, 20 * mm, 28 * mm, 20 * mm, 20 * mm, 20 * mm]))

    if explanation:
        story.append(_safe_para("6. Llama 3 & Ensemble Scientific Explanation", h2_style))
        story.append(_safe_para(explanation, body_style))

    if recs:
        story.append(_safe_para("7. Formulation Optimization Recommendations", h2_style))
        for idx, rec in enumerate(recs, start=1):
            story.append(_safe_para(f"{idx}. {rec}", body_style))
            story.append(Spacer(1, 3))

    doc.build(story)
    return buffer.getvalue()


async def _hydrate_report_doc(db, report_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure every report has full structured details (backfilling legacy rows from predictions & batches)."""
    details = report_doc.get("details")
    if isinstance(details, dict) and details.get("metrics"):
        return report_doc

    pred = None
    pred_id = report_doc.get("prediction_id")
    if pred_id:
        if ObjectId.is_valid(str(pred_id)):
            pred = await db.predictions.find_one({"_id": ObjectId(str(pred_id))})
        if not pred:
            pred = await db.predictions.find_one({"_id": str(pred_id)})
    if not pred:
        preds = await db.predictions.find({}).sort("created_at", -1).limit(1).to_list(1)
        pred = preds[0] if preds else None

    batches = await db.batches.find({}).sort("created_at", -1).limit(15).to_list(15)

    if pred:
        inp = pred.get("input_params") or {}
        res_dict = {
            "shelf_life_months": pred.get("shelf_life_months", 0),
            "shelf_life_lower": pred.get("shelf_life_lower", 0),
            "shelf_life_upper": pred.get("shelf_life_upper", 0),
            "confidence": pred.get("confidence", 0),
            "stability_score": pred.get("stability_score", 0),
            "stability_timeline": pred.get("stability_timeline", []),
            "stability_lower_ci": pred.get("stability_lower_ci", []),
            "stability_upper_ci": pred.get("stability_upper_ci", []),
            "degradation_risk": pred.get("degradation_risk", 0),
            "dissolution_profile": pred.get("dissolution_profile", []),
            "failure_probability": pred.get("failure_probability", 0),
            "feature_importance": pred.get("feature_importance", {}),
            "explanation": pred.get("explanation", ""),
            "is_anomaly": pred.get("is_anomaly", False),
            "anomaly_score": pred.get("anomaly_score", 0),
            "model_contributions": pred.get("model_contributions", {}),
        }
        recs = build_optimization_recommendations(inp, res_dict)
        hydrated = build_report_details_from_prediction(
            str(pred.get("_id", "")),
            inp,
            res_dict,
            pred.get("ai_provider", "PharmaTwin Ensemble"),
            recs,
            batches=batches,
        )
    else:
        recs = [
            "Run an AI Stability Prediction to populate compound-specific Arrhenius shelf-life, dissolution curve, and Llama 3 optimization recommendations.",
            "Compare formulation stability across packaging options (PVC/PVDC Blister, Alu-Alu, HDPE + Desiccant) inside Batch Management.",
        ]
        hydrated = build_report_details_from_prediction(
            "",
            {"drug_name": report_doc.get("batch_id") or "Workspace", "dosage_form": "Tablet"},
            {"stability_score": 0, "degradation_risk": 0, "shelf_life_months": 0, "confidence": 0},
            "PharmaTwin AI",
            recs,
            batches=batches,
        )

    out = dict(report_doc)
    out["details"] = hydrated
    return out


async def create_report_record(
    db,
    user_id: str,
    report_type: str,
    batch_id: str,
    title: str,
    prediction_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    user_email: str = "",
) -> Dict[str, Any]:
    """Create, size-measure, persist, and broadcast a full report."""
    report_id = f"rpt-{str(uuid.uuid4())[:6]}"
    now = datetime.utcnow()
    doc: Dict[str, Any] = {
        "report_id": report_id,
        "batch_id": batch_id,
        "report_type": report_type,
        "title": title,
        "user_id": user_id,
        "prediction_id": prediction_id,
        "details": details or {},
        "created_at": now,
    }
    if not doc["details"]:
        doc = await _hydrate_report_doc(db, doc)

    pdf_bytes = build_report_pdf_bytes(doc, user_email=user_email)
    size_label = f"{max(1.0, len(pdf_bytes) / 1024.0):.1f} KB"
    doc["size"] = size_label

    res = await db.reports.insert_one(doc)
    payload = {
        "id": str(res.inserted_id),
        "report_id": report_id,
        "batch_id": batch_id,
        "report_type": report_type,
        "title": title,
        "size": size_label,
        "prediction_id": prediction_id or "",
        "created_at": now.strftime("%Y-%m-%d"),
        "status": "generated",
        "download_url": f"/api/v1/reports/{report_id}/pdf",
        "details": doc["details"],
        "message": f"Report '{report_type}' generated with full PDF details",
    }
    await realtime_manager.broadcast_event("report_generated", payload, source="api")
    return payload


async def _find_report_by_ref(db, report_ref: str) -> Optional[Dict[str, Any]]:
    doc = await db.reports.find_one({"report_id": report_ref})
    if not doc and ObjectId.is_valid(report_ref):
        doc = await db.reports.find_one({"_id": ObjectId(report_ref)})
    if not doc:
        doc = await db.reports.find_one({"_id": report_ref})
    return doc


def _is_admin(user: User) -> bool:
    return str(user.role).lower() == UserRole.ADMIN


def _check_report_access(doc: Dict[str, Any], user: User) -> None:
    if _is_admin(user):
        return
    if str(doc.get("user_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Not authorized to access this report")


@router.get("/")
async def list_reports(current_user: User = Depends(get_current_user)):
    db = get_db()
    query = {} if _is_admin(current_user) else {"user_id": str(current_user.id)}
    rows = await db.reports.find(query).sort("created_at", -1).limit(30).to_list(30)
    reports = []
    for r in rows:
        rid = r.get("report_id") or str(r.get("_id", ""))
        details = r.get("details") if isinstance(r.get("details"), dict) else {}
        metrics = details.get("metrics") or {}
        inputs = details.get("input_params") or {}
        reports.append({
            "id": str(r.get("_id", "")),
            "report_id": rid,
            "batch_id": r.get("batch_id", ""),
            "report_type": r.get("report_type", "STABILITY"),
            "title": r.get("title", "Stability Report"),
            "size": r.get("size", "12.0 KB"),
            "prediction_id": r.get("prediction_id") or "",
            "drug_name": inputs.get("drug_name", ""),
            "shelf_life_months": metrics.get("shelf_life_months"),
            "stability_score_pct": metrics.get("stability_score_pct"),
            "download_url": f"/api/v1/reports/{rid}/pdf",
            "created_at": r.get("created_at").strftime("%Y-%m-%d") if isinstance(r.get("created_at"), datetime) else str(r.get("created_at", ""))[:10],
        })
    return {"reports": reports, "total": len(reports)}


@router.post("/generate")
async def generate_report(
    batch_id: Optional[str] = Query(None),
    report_type: Optional[str] = Query(None),
    body: Optional[ReportGenerateBody] = Body(None),
    current_user: User = Depends(get_current_user),
):
    resolved_batch = (batch_id or (body.batch_id if body else None) or "Workspace").strip()
    resolved_type = (report_type or (body.report_type if body else "STABILITY") or "STABILITY").upper()
    pred_id = body.prediction_id if body else None
    title = body.title if body and body.title else f"{resolved_type.title()} Analysis Report – {resolved_batch}"

    db = get_db()
    return await create_report_record(
        db=db,
        user_id=str(current_user.id),
        report_type=resolved_type,
        batch_id=resolved_batch,
        title=title,
        prediction_id=pred_id,
        user_email=current_user.email or current_user.name,
    )


@router.get("/{report_ref}")
async def get_report_detail(report_ref: str, current_user: User = Depends(get_current_user)):
    db = get_db()
    doc = await _find_report_by_ref(db, report_ref)
    if not doc:
        raise HTTPException(status_code=404, detail="Report not found")
    _check_report_access(doc, current_user)
    doc = await _hydrate_report_doc(db, doc)
    rid = doc.get("report_id") or str(doc.get("_id", ""))
    return {
        "id": str(doc.get("_id", "")),
        "report_id": rid,
        "batch_id": doc.get("batch_id", "Workspace"),
        "report_type": doc.get("report_type", "STABILITY"),
        "title": doc.get("title", "PharmaTwin AI Report"),
        "size": doc.get("size", "12.0 KB"),
        "prediction_id": doc.get("prediction_id") or "",
        "download_url": f"/api/v1/reports/{rid}/pdf",
        "created_at": doc.get("created_at").strftime("%Y-%m-%d %H:%M") if isinstance(doc.get("created_at"), datetime) else str(doc.get("created_at", ""))[:16],
        "details": doc.get("details") or {},
    }


@router.get("/{report_ref}/pdf")
@router.get("/download/{report_ref}")
async def download_report_pdf(
    report_ref: str,
    inline: bool = Query(False),
    current_user: User = Depends(get_current_user),
):
    db = get_db()
    doc = await _find_report_by_ref(db, report_ref)
    if not doc:
        raise HTTPException(status_code=404, detail="Report not found")
    _check_report_access(doc, current_user)
    doc = await _hydrate_report_doc(db, doc)
    pdf_bytes = build_report_pdf_bytes(doc, user_email=current_user.email or current_user.name)
    rid = doc.get("report_id") or report_ref
    safe_rid = "".join(c if (c.isalnum() or c in "-_") else "_" for c in str(rid))
    disposition = "inline" if inline else "attachment"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="PharmaTwin_Report_{safe_rid}.pdf"',
            "X-Report-ID": safe_rid,
        },
    )


@router.delete("/{report_ref}")
async def delete_report(report_ref: str, current_user: User = Depends(get_current_user)):
    db = get_db()
    doc = await _find_report_by_ref(db, report_ref)
    if not doc:
        raise HTTPException(status_code=404, detail="Report not found")
    _check_report_access(doc, current_user)
    await db.reports.delete_one({"_id": doc["_id"]})
    await realtime_manager.broadcast_event("report_deleted", {"report_id": doc.get("report_id") or str(doc["_id"])}, source="api")
    return {"message": "Report deleted"}
