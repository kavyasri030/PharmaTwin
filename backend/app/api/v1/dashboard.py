"""Dashboard API - Live Workspace Telemetry (no default/seed data)."""
from fastapi import APIRouter, Depends

from app.api.v1.auth import get_current_user
from app.core.database import get_db, get_db_mode
from app.core.realtime import realtime_manager
from app.models.models import BatchStatus, User
from app.services.llama_service import llama_service

router = APIRouter()


@router.get("/summary")
async def get_dashboard_summary(
    current_user: User = Depends(get_current_user),
):
    db = get_db()

    total_batches = await db.batches.count_documents({})
    active_batches = await db.batches.count_documents({"status": BatchStatus.ACTIVE})
    total_predictions = await db.predictions.count_documents({})

    agg_result = await db.predictions.aggregate([
        {"$group": {
            "_id": None,
            "avg_stability": {"$avg": "$stability_score"},
            "avg_shelf_life": {"$avg": "$shelf_life_months"},
            "avg_degradation": {"$avg": "$degradation_risk"},
            "avg_confidence": {"$avg": "$confidence"},
            "count": {"$sum": 1},
        }}
    ]).to_list(1)
    stats = agg_result[0] if agg_result else {}

    recent_batches = await db.batches.find({}).sort("created_at", -1).limit(6).to_list(6)
    latest_pred = await db.predictions.find_one({}, sort=[("created_at", -1)])

    if stats:
        avg_stability = float(stats.get("avg_stability") or 0.0)
        avg_shelf_life = float(stats.get("avg_shelf_life") or 0.0)
        avg_degradation = float(stats.get("avg_degradation") or 0.0)
        avg_confidence = float(stats.get("avg_confidence") or 0.0)
    elif recent_batches:
        stabilities = [float(b.get("stability_score") or 0.0) for b in recent_batches]
        risks = [float(b.get("degradation_risk") or 0.0) for b in recent_batches]
        shelves = [float(b.get("predicted_shelf_life_months") or 0.0) for b in recent_batches]
        avg_stability = sum(stabilities) / len(stabilities)
        avg_degradation = sum(risks) / len(risks)
        avg_shelf_life = sum(shelves) / len(shelves)
        avg_confidence = 0.0
    else:
        avg_stability = 0.0
        avg_shelf_life = 0.0
        avg_degradation = 0.0
        avg_confidence = 0.0

    timeline = latest_pred.get("stability_timeline", []) if latest_pred else []
    upper = latest_pred.get("stability_upper_ci", []) if latest_pred else []
    lower = latest_pred.get("stability_lower_ci", []) if latest_pred else []

    llama_status = await llama_service.check_status()

    insights = []
    if latest_pred:
        drug = latest_pred.get("input_params", {}).get("drug_name", "Formulation")
        insights.append({
            "title": f"Latest AI Analysis: {drug}",
            "description": latest_pred.get("explanation", ""),
            "severity": "warning" if latest_pred.get("degradation_risk", 0) > 0.35 else "info",
        })
    if total_batches > 0 and avg_stability < 0.65:
        insights.append({
            "title": "Low Overall Stability",
            "description": "Recent batches show elevated degradation risk. Consider Alu-Alu blister packaging.",
            "severity": "warning",
        })

    alerts_count = sum(1 for b in recent_batches if b.get("status") in ("failed", "alert"))

    return {
        "stability_score": round(avg_stability, 4),
        "shelf_life_months": round(avg_shelf_life, 2),
        "shelf_life_uncertainty": 0.5 if total_predictions > 0 else 0.0,
        "degradation_risk": round(avg_degradation, 4),
        "dissolution_risk": round(min(0.95, avg_degradation * 0.65), 4) if avg_degradation > 0 else 0.0,
        "environmental_risk": round(min(0.95, avg_degradation * 1.15), 4) if avg_degradation > 0 else 0.0,
        "confidence": round(avg_confidence, 4),
        "total_batches": total_batches,
        "active_batches": active_batches,
        "alerts": alerts_count,
        "recent_predictions": total_predictions,
        "stability_timeline": timeline,
        "stability_upper": upper,
        "stability_lower": lower,
        "ai_insights": insights,
        "llama_status": llama_status,
        "db_mode": get_db_mode(),
        "connected_clients": realtime_manager.client_counts,
        "twin_state": realtime_manager.twin_state,
        "recent_batches": [
            {
                "id": str(b.get("_id", "")),
                "batchId": b.get("batch_id", ""),
                "formulation": f"{b.get('drug_name', '')} {int(b.get('strength_mg', 0) or 0)}mg {b.get('dosage_form', 'Tablet')}".strip(),
                "drugName": b.get("drug_name", ""),
                "strength": f"{int(b.get('strength_mg', 0) or 0)} mg",
                "packaging": b.get("packaging_type", "Blister"),
                "stabilityScore": float(b.get("stability_score") or 0.0),
                "riskScore": float(b.get("degradation_risk") or 0.0),
                "shelfLifeMonths": float(b.get("predicted_shelf_life_months") or 0.0),
                "status": b.get("status", "pending"),
            }
            for b in recent_batches
        ],
    }


@router.get("/analytics")
async def get_analytics(
    current_user: User = Depends(get_current_user),
):
    db = get_db()
    preds = await db.predictions.find({}).to_list(200)
    total_preds = len(preds)
    if total_preds == 0:
        return {
            "predictions_this_month": 0,
            "avg_stability_score": 0.0,
            "avg_shelf_life": 0.0,
            "risk_distribution": {"low": 0.0, "medium": 0.0, "high": 0.0},
        }
    avg_stab = sum(float(p.get("stability_score", 0) or 0) for p in preds) / total_preds
    avg_shelf = sum(float(p.get("shelf_life_months", 0) or 0) for p in preds) / total_preds
    low = sum(1 for p in preds if (p.get("degradation_risk", 0) or 0) < 0.3) / total_preds
    med = sum(1 for p in preds if 0.3 <= (p.get("degradation_risk", 0) or 0) < 0.6) / total_preds
    high = sum(1 for p in preds if (p.get("degradation_risk", 0) or 0) >= 0.6) / total_preds
    return {
        "predictions_this_month": total_preds,
        "avg_stability_score": round(avg_stab, 4),
        "avg_shelf_life": round(avg_shelf, 2),
        "risk_distribution": {
            "low": round(low, 3),
            "medium": round(med, 3),
            "high": round(high, 3),
        },
    }
