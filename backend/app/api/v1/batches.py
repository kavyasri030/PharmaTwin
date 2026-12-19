"""Batches API with shared workspace access and real-time sync broadcasts."""
from datetime import datetime
from typing import List, Optional
import re
import uuid

from bson import ObjectId
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.v1.auth import get_workspace_user
from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.models.models import BatchStatus, User, UserRole
from ml.inference.predictor import PharmaTwinPredictor

router = APIRouter()
_predictor = PharmaTwinPredictor()


class BatchCreateRequest(BaseModel):
    drug_name: str
    dosage_form: str = "Tablet"
    strength_mg: float = 500.0
    drug_load_percent: float = 40.0
    batch_size_kg: float = 100.0
    packaging_type: Optional[str] = "Blister"
    manufacturer: Optional[str] = None
    ich_zone: Optional[str] = "II"
    excipients: Optional[dict] = {}
    notes: Optional[str] = None
    status: Optional[str] = "active"


class BatchStatusPatch(BaseModel):
    status: str


class BatchResponse(BaseModel):
    id: str
    batch_id: str
    drug_name: str
    dosage_form: str
    strength_mg: float
    drug_load_percent: float
    batch_size_kg: float
    packaging_type: Optional[str]
    manufacturer: Optional[str]
    status: str
    stability_score: Optional[float]
    degradation_risk: Optional[float]
    predicted_shelf_life_months: Optional[float]
    notes: Optional[str]
    created_at: datetime


def _generate_batch_id() -> str:
    now = datetime.utcnow()
    suffix = str(uuid.uuid4())[:4].upper()
    return f"PT-{now.year}-{now.strftime('%m%d')}-{suffix}"


def _build_id_filter(batch_identifier: str) -> dict:
    if ObjectId.is_valid(batch_identifier):
        return {"$or": [{"_id": ObjectId(batch_identifier)}, {"batch_id": batch_identifier}]}
    return {"batch_id": batch_identifier}


def _to_response(b: dict) -> BatchResponse:
    return BatchResponse(
        id=str(b["_id"]),
        batch_id=b.get("batch_id", ""),
        drug_name=b.get("drug_name", ""),
        dosage_form=b.get("dosage_form", "Tablet"),
        strength_mg=float(b.get("strength_mg", 0) or 0),
        drug_load_percent=float(b.get("drug_load_percent", 0) or 0),
        batch_size_kg=float(b.get("batch_size_kg", 0) or 0),
        packaging_type=b.get("packaging_type"),
        manufacturer=b.get("manufacturer"),
        status=b.get("status", "active"),
        stability_score=b.get("stability_score"),
        degradation_risk=b.get("degradation_risk"),
        predicted_shelf_life_months=b.get("predicted_shelf_life_months"),
        notes=b.get("notes"),
        created_at=b.get("created_at", datetime.utcnow()),
    )


def _serialize_batch(b: dict) -> dict:
    resp = _to_response(b).model_dump()
    resp["created_at"] = resp["created_at"].isoformat()
    return resp


@router.post("/", response_model=BatchResponse, status_code=201)
async def create_batch(
    request: BatchCreateRequest,
    current_user: User = Depends(get_workspace_user),
):
    db = get_db()

    # Estimate initial stability metrics from the ML predictor
    pred = _predictor.predict(
        drug_name=request.drug_name,
        dosage_form=request.dosage_form,
        drug_load_percent=request.drug_load_percent,
        strength_mg=request.strength_mg,
        temperature_c=25.0,
        humidity_rh=60.0,
        ph_level=7.0,
        packaging_type=request.packaging_type or "Blister",
        excipients=request.excipients or {},
        ich_zone=request.ich_zone or "II",
    )

    batch_doc = {
        "batch_id": _generate_batch_id(),
        "owner_id": ObjectId(current_user.id) if ObjectId.is_valid(current_user.id) else current_user.id,
        "workspace_id": "default",
        "drug_name": request.drug_name,
        "dosage_form": request.dosage_form,
        "strength_mg": request.strength_mg,
        "drug_load_percent": request.drug_load_percent,
        "batch_size_kg": request.batch_size_kg,
        "packaging_type": request.packaging_type,
        "manufacturer": request.manufacturer,
        "ich_zone": request.ich_zone or "II",
        "excipients": request.excipients or {},
        "notes": request.notes,
        "status": (request.status or BatchStatus.ACTIVE).lower(),
        "stability_score": round(pred["stability_score"], 4),
        "degradation_risk": round(pred["degradation_risk"], 4),
        "predicted_shelf_life_months": round(pred["shelf_life_months"], 2),
        "created_at": datetime.utcnow(),
    }
    result = await db.batches.insert_one(batch_doc)
    batch_doc["_id"] = result.inserted_id

    serialized = _serialize_batch(batch_doc)
    await realtime_manager.broadcast_event("batch_created", serialized, source="api")
    await realtime_manager.broadcast_event("dashboard_updated", {"reason": "batch_created"}, source="api")

    return _to_response(batch_doc)


def _is_admin(user: User) -> bool:
    return str(user.role).lower() == UserRole.ADMIN


def _owner_filter(user: User) -> dict:
    owner_val = ObjectId(user.id) if ObjectId.is_valid(user.id) else user.id
    return {"owner_id": owner_val}


def _check_batch_access(batch: dict, user: User) -> None:
    if _is_admin(user):
        return
    if str(batch.get("owner_id", "")) != str(user.id):
        raise HTTPException(status_code=403, detail="Not authorized to access this batch")


@router.get("/", response_model=List[BatchResponse])
async def list_batches(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    search: Optional[str] = Query(None, max_length=100),
    status: Optional[str] = Query(None),
    current_user: User = Depends(get_workspace_user),
):
    db = get_db()
    if _is_admin(current_user):
        query: dict = {}
    else:
        owner_val = ObjectId(current_user.id) if ObjectId.is_valid(current_user.id) else current_user.id
        query = {"owner_id": owner_val}

    if search and search.strip():
        safe_search = re.escape(search.strip()[:100])
        query["$or"] = [
            {"drug_name": {"$regex": safe_search, "$options": "i"}},
            {"batch_id": {"$regex": safe_search, "$options": "i"}},
        ]
    if status and status.upper() != "ALL":
        query["status"] = status.lower()

    cursor = db.batches.find(query).sort("created_at", -1).skip(skip).limit(limit)
    batches = await cursor.to_list(length=limit)
    return [_to_response(b) for b in batches]


@router.get("/{batch_id}", response_model=BatchResponse)
async def get_batch(
    batch_id: str,
    current_user: User = Depends(get_workspace_user),
):
    db = get_db()
    batch = await db.batches.find_one(_build_id_filter(batch_id))
    if not batch:
        raise HTTPException(status_code=404, detail="Batch not found")
    _check_batch_access(batch, current_user)
    return _to_response(batch)


@router.patch("/{batch_id}/status")
async def update_batch_status(
    batch_id: str,
    status: Optional[str] = Query(None),
    body: Optional[BatchStatusPatch] = Body(None),
    current_user: User = Depends(get_workspace_user),
):
    new_status = (status or (body.status if body else "")).strip().lower()
    if not new_status:
        raise HTTPException(status_code=400, detail="Status is required")

    db = get_db()
    id_filter = _build_id_filter(batch_id)
    existing = await db.batches.find_one(id_filter)
    if not existing:
        raise HTTPException(status_code=404, detail="Batch not found")
    _check_batch_access(existing, current_user)

    await db.batches.update_one(
        id_filter,
        {"$set": {"status": new_status, "updated_at": datetime.utcnow()}},
    )

    updated = await db.batches.find_one(id_filter)
    payload = _serialize_batch(updated) if updated else {"batch_id": batch_id, "status": new_status}
    await realtime_manager.broadcast_event("batch_updated", payload, source="api")
    await realtime_manager.broadcast_event("dashboard_updated", {"reason": "batch_updated"}, source="api")

    return {"message": "Status updated", "batch_id": batch_id, "status": new_status}


@router.delete("/{batch_id}", status_code=204)
async def delete_batch(
    batch_id: str,
    current_user: User = Depends(get_workspace_user),
):
    db = get_db()
    id_filter = _build_id_filter(batch_id)
    existing = await db.batches.find_one(id_filter)
    if not existing:
        raise HTTPException(status_code=404, detail="Batch not found")
    _check_batch_access(existing, current_user)

    await db.batches.delete_one(id_filter)
    await realtime_manager.broadcast_event(
        "batch_deleted",
        {"id": str(existing["_id"]), "batch_id": existing.get("batch_id", batch_id)},
        source="api",
    )
    await realtime_manager.broadcast_event("dashboard_updated", {"reason": "batch_deleted"}, source="api")
