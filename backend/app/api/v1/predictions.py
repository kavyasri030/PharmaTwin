"""AI Stability Predictions API with Llama 3 explanation & real-time sync."""
from datetime import datetime
from typing import List, Optional
import logging

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

from app.api.v1.auth import get_workspace_user
from app.api.v1.reports import (
    build_optimization_recommendations,
    build_report_details_from_prediction,
    create_report_record,
)
from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.models.models import User, UserRole
from app.services.llama_service import llama_service
from ml.inference.predictor import PharmaTwinPredictor

router = APIRouter()
logger = logging.getLogger(__name__)

# Singleton predictor
predictor = PharmaTwinPredictor()


class PredictionRequest(BaseModel):
    drug_name: str
    dosage_form: str = "Tablet"
    drug_load_percent: float = 40.0
    strength_mg: float = 400.0
    temperature_c: float = 25.0
    humidity_rh: float = 60.0
    ph_level: float = 7.0
    packaging_type: str = "Blister"
    batch_id: Optional[str] = None
    excipients: Optional[dict] = None
    ich_zone: Optional[str] = "II"


class PredictionResponse(BaseModel):
    prediction_id: str
    drug_name: str = ""
    dosage_form: str = "Tablet"
    shelf_life_months: float
    shelf_life_lower: float
    shelf_life_upper: float
    confidence: float
    stability_score: float
    stability_timeline: List[float]
    stability_upper_ci: List[float]
    stability_lower_ci: List[float]
    degradation_risk: float
    dissolution_profile: List[float]
    failure_probability: float
    feature_importance: dict
    explanation: str
    is_anomaly: bool
    anomaly_score: float
    model_contributions: dict
    recommendations: List[str] = []
    report_id: Optional[str] = None
    ai_provider: str = "PharmaTwin Ensemble"
    created_at: datetime


class PredictionListItem(BaseModel):
    id: str
    drug_name: str
    dosage_form: str = "Tablet"
    shelf_life_months: float
    stability_score: float
    degradation_risk: float
    confidence: float
    created_at: datetime


@router.post("/", response_model=PredictionResponse)
async def run_prediction(
    request: PredictionRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_workspace_user),
):
    """Run AI prediction ensemble + Llama 3 scientific explanation."""
    try:
        result = predictor.predict(
            drug_name=request.drug_name,
            dosage_form=request.dosage_form,
            drug_load_percent=request.drug_load_percent,
            strength_mg=request.strength_mg,
            temperature_c=request.temperature_c,
            humidity_rh=request.humidity_rh,
            ph_level=request.ph_level,
            packaging_type=request.packaging_type,
            excipients=request.excipients or {},
            ich_zone=request.ich_zone or "II",
        )

        # Enhance explanation with Llama 3 when available
        ai_provider = "PharmaTwin Ensemble"
        llama_explanation = await llama_service.explain_prediction(
            drug_name=request.drug_name,
            dosage_form=request.dosage_form,
            params=request.model_dump(),
            result=result,
        )
        if llama_explanation:
            result["explanation"] = llama_explanation
            ai_provider = "PharmaTwin Ensemble + Llama 3"

        db = get_db()
        pred_doc = {
            "user_id": ObjectId(current_user.id) if ObjectId.is_valid(current_user.id) else current_user.id,
            "workspace_id": "default",
            "batch_id": request.batch_id,
            "input_params": request.model_dump(),
            "model_type": "ensemble+llama3" if llama_explanation else "ensemble",
            "ai_provider": ai_provider,
            "shelf_life_months": result["shelf_life_months"],
            "shelf_life_lower": result["shelf_life_lower"],
            "shelf_life_upper": result["shelf_life_upper"],
            "confidence": result["confidence"],
            "stability_score": result["stability_score"],
            "stability_timeline": result["stability_timeline"],
            "stability_upper_ci": result["stability_upper_ci"],
            "stability_lower_ci": result["stability_lower_ci"],
            "degradation_risk": result["degradation_risk"],
            "dissolution_profile": result["dissolution_profile"],
            "failure_probability": result["failure_probability"],
            "feature_importance": result["feature_importance"],
            "explanation": result["explanation"],
            "is_anomaly": result["is_anomaly"],
            "anomaly_score": result["anomaly_score"],
            "model_contributions": result.get("model_contributions", {}),
            "status": "completed",
            "created_at": datetime.utcnow(),
        }
        insert_result = await db.predictions.insert_one(pred_doc)
        pred_id_str = str(insert_result.inserted_id)

        req_dict = request.model_dump()
        recommendations = build_optimization_recommendations(req_dict, result)

        # Auto-create detailed report synchronized across Web & Mobile Reports
        auto_report_id = None
        try:
            batches = await db.batches.find({}).sort("created_at", -1).limit(15).to_list(15)
            report_details = build_report_details_from_prediction(
                prediction_id=pred_id_str,
                input_params=req_dict,
                result=result,
                ai_provider=ai_provider,
                recommendations=recommendations,
                batches=batches,
            )
            rpt_payload = await create_report_record(
                db=db,
                user_id=str(current_user.id),
                report_type="PREDICTION",
                batch_id=request.batch_id or f"{request.drug_name} ({request.dosage_form})",
                title=f"{request.drug_name} {int(round(request.strength_mg))}mg {request.dosage_form} — Full Stability & Dissolution Report",
                prediction_id=pred_id_str,
                details=report_details,
                user_email=current_user.email or current_user.name,
            )
            auto_report_id = rpt_payload.get("report_id")
        except Exception as rpt_exc:
            logger.warning(f"Auto-report creation skipped: {rpt_exc}")

        resp = PredictionResponse(
            prediction_id=pred_id_str,
            drug_name=request.drug_name,
            dosage_form=request.dosage_form,
            recommendations=recommendations,
            report_id=auto_report_id,
            ai_provider=ai_provider,
            **result,
            created_at=pred_doc["created_at"],
        )

        payload = resp.model_dump()
        payload["created_at"] = payload["created_at"].isoformat()
        await realtime_manager.broadcast_event("prediction_created", payload, source="api")
        await realtime_manager.broadcast_event("dashboard_updated", {"reason": "prediction_created"}, source="api")

        return resp

    except Exception:
        logger.exception("Prediction failed")
        raise HTTPException(status_code=500, detail="Prediction failed due to an internal error.")


def _is_admin(user: User) -> bool:
    return str(user.role).lower() == UserRole.ADMIN


def _pred_owner_filter(user: User) -> dict:
    uid = ObjectId(user.id) if ObjectId.is_valid(user.id) else user.id
    return {"user_id": uid}


@router.get("/", response_model=List[PredictionListItem])
async def list_predictions(
    skip: int = 0,
    limit: int = 20,
    current_user: User = Depends(get_workspace_user),
):
    """List workspace predictions scoped by ownership (admins see all)."""
    db = get_db()
    query = {} if _is_admin(current_user) else _pred_owner_filter(current_user)
    cursor = db.predictions.find(query).sort("created_at", -1).skip(skip).limit(limit)
    predictions = await cursor.to_list(length=limit)

    return [
        PredictionListItem(
            id=str(p["_id"]),
            drug_name=p.get("input_params", {}).get("drug_name", "Unknown"),
            dosage_form=p.get("input_params", {}).get("dosage_form", "Tablet"),
            shelf_life_months=float(p.get("shelf_life_months", 0) or 0),
            stability_score=float(p.get("stability_score", 0) or 0),
            degradation_risk=float(p.get("degradation_risk", 0) or 0),
            confidence=float(p.get("confidence", 0) or 0),
            created_at=p.get("created_at", datetime.utcnow()),
        )
        for p in predictions
    ]


@router.get("/{prediction_id}", response_model=PredictionResponse)
async def get_prediction(
    prediction_id: str,
    current_user: User = Depends(get_workspace_user),
):
    """Get prediction by ID (owner or admin only)."""
    if not ObjectId.is_valid(prediction_id):
        raise HTTPException(status_code=404, detail="Prediction not found")

    db = get_db()
    pred = await db.predictions.find_one({"_id": ObjectId(prediction_id)})
    if not pred:
        raise HTTPException(status_code=404, detail="Prediction not found")
    if not _is_admin(current_user) and str(pred.get("user_id", "")) != str(current_user.id):
        raise HTTPException(status_code=403, detail="Not authorized to access this prediction")

    input_params = pred.get("input_params", {})
    recs = build_optimization_recommendations(input_params, pred)
    return PredictionResponse(
        prediction_id=str(pred["_id"]),
        drug_name=input_params.get("drug_name", "Unknown"),
        dosage_form=input_params.get("dosage_form", "Tablet"),
        shelf_life_months=pred["shelf_life_months"],
        shelf_life_lower=pred["shelf_life_lower"],
        shelf_life_upper=pred["shelf_life_upper"],
        confidence=pred["confidence"],
        stability_score=pred["stability_score"],
        stability_timeline=pred.get("stability_timeline", []),
        stability_upper_ci=pred.get("stability_upper_ci", []),
        stability_lower_ci=pred.get("stability_lower_ci", []),
        degradation_risk=pred["degradation_risk"],
        dissolution_profile=pred.get("dissolution_profile", []),
        failure_probability=pred["failure_probability"],
        feature_importance=pred.get("feature_importance", {}),
        explanation=pred.get("explanation", ""),
        is_anomaly=pred.get("is_anomaly", False),
        anomaly_score=pred.get("anomaly_score", 0),
        model_contributions=pred.get("model_contributions", {}),
        recommendations=recs,
        ai_provider=pred.get("ai_provider", "PharmaTwin Ensemble"),
        created_at=pred.get("created_at", datetime.utcnow()),
    )
