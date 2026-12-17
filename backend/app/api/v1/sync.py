"""Real-Time WebSocket & State Synchronization API for Web + Flutter App."""
import asyncio
from datetime import datetime
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel
import jwt

from app.api.v1.auth import get_current_user
from app.core.config import settings
from app.core.database import get_db, get_db_mode
from app.core.firebase import verify_firebase_token
from app.core.realtime import realtime_manager
from app.models.models import User
from app.services.llama_service import llama_service

router = APIRouter()


class TwinSyncPayload(BaseModel):
    drug_name: Optional[str] = None
    dosage_form: Optional[str] = None
    temperature_c: Optional[float] = None
    humidity_rh: Optional[float] = None
    ph_level: Optional[float] = None
    time_months: Optional[float] = None
    drug_load_percent: Optional[float] = None
    mode: Optional[str] = None
    source: Optional[str] = "api"


async def _verify_ws_token(token: Optional[str]) -> bool:
    if not token:
        return False
    db = get_db()
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id = payload.get("sub")
        if user_id and ObjectId.is_valid(user_id):
            doc = await db.users.find_one({"_id": ObjectId(user_id)})
            if doc and doc.get("is_active", True):
                return True
    except Exception:
        pass
    try:
        decoded = verify_firebase_token(token)
        if decoded.get("uid"):
            return True
    except Exception:
        pass
    return False


@router.get("/sync/history")
async def get_workspace_history(
    limit: int = 30,
    current_user: User = Depends(get_current_user),
):
    """Unified real-time activity history across Predictions, Batches, Simulations, Reports & AI Chat."""
    db = get_db()
    per_table = max(5, min(limit, 20))

    preds, batches, sims, reports, chats = await asyncio.gather(
        db.predictions.find({}).sort("created_at", -1).limit(per_table).to_list(per_table),
        db.batches.find({}).sort("created_at", -1).limit(per_table).to_list(per_table),
        db.simulations.find({}).sort("created_at", -1).limit(per_table).to_list(per_table),
        db.reports.find({}).sort("created_at", -1).limit(per_table).to_list(per_table),
        db.chat_messages.find({}).sort("created_at", -1).limit(per_table).to_list(per_table),
    )

    def _iso(val: Any) -> str:
        if isinstance(val, datetime):
            return val.isoformat()
        return str(val or "")

    events: List[Dict[str, Any]] = []

    for p in preds:
        drug = (p.get("input_params") or {}).get("drug_name", "Formulation")
        shelf = float(p.get("shelf_life_months") or 0.0)
        stab = float(p.get("stability_score") or 0.0) * 100.0
        events.append({
            "id": str(p.get("_id", "")),
            "category": "prediction",
            "title": f"AI Prediction: {drug}",
            "subtitle": f"Shelf life {shelf:.1f} Mo · Stability {stab:.0f}%",
            "badge": "AI",
            "created_at": _iso(p.get("created_at")),
        })

    for b in batches:
        events.append({
            "id": str(b.get("_id", "")),
            "category": "batch",
            "title": f"Batch {b.get('batch_id', '')}: {b.get('drug_name', '')}",
            "subtitle": f"{b.get('dosage_form', 'Tablet')} {round(float(b.get('strength_mg') or 0))}mg · Status {str(b.get('status', 'active')).upper()}",
            "badge": "BATCH",
            "created_at": _iso(b.get("created_at")),
        })

    for s in sims:
        events.append({
            "id": str(s.get("_id", "")),
            "category": "simulation",
            "title": f"Monte Carlo ({int(s.get('n_simulations') or 0):,} runs)",
            "subtitle": f"{s.get('drug_name', 'Formulation')} · P50 {float(s.get('percentile_50') or 0):.1f} Mo",
            "badge": "SIM",
            "created_at": _iso(s.get("created_at")),
        })

    for r in reports:
        events.append({
            "id": str(r.get("_id", "")),
            "category": "report",
            "title": r.get("title") or f"{r.get('report_type', 'STABILITY')} Report",
            "subtitle": f"{r.get('report_id', '')} · {r.get('batch_id', 'Workspace')}",
            "badge": "REPORT",
            "created_at": _iso(r.get("created_at")),
        })

    for c in chats:
        if c.get("role") == "user":
            text = str(c.get("content", "")).strip()
            snippet = text if len(text) <= 72 else text[:69] + "..."
            src = str(c.get("client") or "api").upper()
            events.append({
                "id": str(c.get("_id", "")),
                "category": "chat",
                "title": f"Llama 3 Query ({src})",
                "subtitle": snippet,
                "badge": "CHAT",
                "created_at": _iso(c.get("created_at")),
            })

    events.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return {"items": events[:limit], "total": len(events)}


@router.get("/sync/state")
async def get_sync_state(current_user: User = Depends(get_current_user)):
    """Return current synchronized workspace state."""
    llama_status = await llama_service.check_status()
    return {
        "twin_state": realtime_manager.twin_state,
        "last_simulation": realtime_manager.last_simulation,
        "connected_clients": realtime_manager.client_counts,
        "llama_status": llama_status,
        "db_mode": get_db_mode(),
    }


@router.post("/sync/twin")
async def update_twin_state(
    payload: TwinSyncPayload,
    current_user: User = Depends(get_current_user),
):
    """Update Digital Twin parameters via REST and broadcast to all connected clients."""
    source = payload.source or "api"
    updated = realtime_manager.update_twin_state(payload.model_dump(exclude={"source"}), source=source)
    await realtime_manager.broadcast_event("twin_state_updated", updated, source=source)
    return updated


@router.websocket("/ws/sync")
async def websocket_sync(
    websocket: WebSocket,
    client: str = Query("unknown"),
    token: Optional[str] = Query(None),
):
    """Bi-directional real-time sync channel shared by authenticated Web and Flutter App clients."""
    if not await _verify_ws_token(token):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await realtime_manager.connect(websocket, client_type=client)
    try:
        llama_status = await llama_service.check_status()
        await websocket.send_json({
            "type": "sync_connected",
            "payload": {
                "twin_state": realtime_manager.twin_state,
                "last_simulation": realtime_manager.last_simulation,
                "llama_status": llama_status,
                "db_mode": get_db_mode(),
                "clients": realtime_manager.client_counts,
            },
            "source": "backend",
        })
        await realtime_manager.broadcast_event(
            "clients_updated",
            realtime_manager.client_counts,
            source="backend",
        )

        while True:
            data: Dict[str, Any] = await websocket.receive_json()
            msg_type = data.get("type", "")
            payload = data.get("payload") or {}
            msg_source = data.get("source") or client

            if msg_type == "ping":
                await websocket.send_json({
                    "type": "pong",
                    "payload": {"clients": realtime_manager.client_counts},
                    "source": "backend",
                })
            elif msg_type == "twin_update":
                updated = realtime_manager.update_twin_state(payload, source=msg_source)
                await realtime_manager.broadcast_event(
                    "twin_state_updated",
                    updated,
                    source=msg_source,
                    exclude=websocket,
                )
            elif msg_type == "request_refresh":
                await realtime_manager.broadcast_event(
                    "dashboard_updated",
                    {"reason": "manual_refresh"},
                    source=msg_source,
                )

    except WebSocketDisconnect:
        await realtime_manager.disconnect(websocket)
        await realtime_manager.broadcast_event(
            "clients_updated",
            realtime_manager.client_counts,
            source="backend",
        )
    except Exception:
        await realtime_manager.disconnect(websocket)
