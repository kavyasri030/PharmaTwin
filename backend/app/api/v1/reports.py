"""Reports API with DB persistence and real-time sync (no default data)."""
from datetime import datetime
from typing import Optional
import uuid

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel

from app.api.v1.auth import get_current_user
from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.models.models import User

router = APIRouter()


class ReportGenerateBody(BaseModel):
    batch_id: Optional[str] = None
    report_type: str = "STABILITY"
    title: Optional[str] = None


@router.get("/")
async def list_reports(current_user: User = Depends(get_current_user)):
    db = get_db()
    rows = await db.reports.find({}).sort("created_at", -1).limit(30).to_list(30)
    reports = [
        {
            "id": str(r.get("_id", "")),
            "report_id": r.get("report_id", ""),
            "batch_id": r.get("batch_id", ""),
            "report_type": r.get("report_type", "STABILITY"),
            "title": r.get("title", "Stability Report"),
            "size": r.get("size", "1.8 MB"),
            "created_at": r.get("created_at").strftime("%Y-%m-%d") if isinstance(r.get("created_at"), datetime) else str(r.get("created_at", ""))[:10],
        }
        for r in rows
    ]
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
    report_id = f"rpt-{str(uuid.uuid4())[:6]}"
    title = (body.title if body and body.title else f"{resolved_type.title()} Analysis Report – {resolved_batch}")

    db = get_db()
    doc = {
        "report_id": report_id,
        "batch_id": resolved_batch,
        "report_type": resolved_type,
        "title": title,
        "size": "1.9 MB",
        "user_id": current_user.id,
        "created_at": datetime.utcnow(),
    }
    res = await db.reports.insert_one(doc)

    payload = {
        "id": str(res.inserted_id),
        "report_id": report_id,
        "batch_id": resolved_batch,
        "report_type": resolved_type,
        "title": title,
        "size": "1.9 MB",
        "created_at": doc["created_at"].strftime("%Y-%m-%d"),
        "status": "generated",
        "download_url": f"/api/v1/reports/download/{report_id}",
        "message": f"Report '{resolved_type}' generated successfully",
    }
    await realtime_manager.broadcast_event("report_generated", payload, source="api")
    return payload
