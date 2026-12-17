"""Real-time WebSocket synchronization hub for PharmaTwin AI Web & Mobile App."""
from datetime import datetime
from typing import Any, Dict, List, Optional
import asyncio
import logging

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ConnectionManager:
    """Manages active WebSocket clients and broadcasts real-time state updates."""

    def __init__(self):
        self._connections: List[Dict[str, Any]] = []
        self._lock = asyncio.Lock()
        self.twin_state: Dict[str, Any] = {
            "drug_name": "",
            "dosage_form": "Tablet",
            "temperature_c": 25.0,
            "humidity_rh": 60.0,
            "ph_level": 7.0,
            "time_months": 0.0,
            "drug_load_percent": 40.0,
            "mode": "solid",
            "updated_by": "system",
            "updated_at": datetime.utcnow().isoformat(),
        }
        self.last_simulation: Optional[Dict[str, Any]] = None

    async def connect(self, websocket: WebSocket, client_type: str = "unknown"):
        await websocket.accept()
        async with self._lock:
            self._connections.append({
                "ws": websocket,
                "client_type": client_type,
                "connected_at": datetime.utcnow().isoformat(),
            })
        logger.info(f"🔌 WS client connected ({client_type}). Total: {len(self._connections)}")

    async def disconnect(self, websocket: WebSocket):
        async with self._lock:
            self._connections = [c for c in self._connections if c["ws"] is not websocket]
        logger.info(f"🔌 WS client disconnected. Total: {len(self._connections)}")

    @property
    def client_counts(self) -> Dict[str, int]:
        counts = {"total": len(self._connections), "web": 0, "app": 0, "other": 0}
        for c in self._connections:
            ct = (c.get("client_type") or "").lower()
            if "web" in ct:
                counts["web"] += 1
            elif "app" in ct or "flutter" in ct or "mobile" in ct:
                counts["app"] += 1
            else:
                counts["other"] += 1
        return counts

    async def broadcast_event(
        self,
        event_type: str,
        payload: Any,
        source: str = "backend",
        exclude: Optional[WebSocket] = None,
    ):
        message = {
            "type": event_type,
            "payload": payload,
            "source": source,
            "timestamp": datetime.utcnow().isoformat(),
            "clients": self.client_counts,
        }
        async with self._lock:
            targets = list(self._connections)

        dead: List[WebSocket] = []
        for entry in targets:
            ws: WebSocket = entry["ws"]
            if exclude is not None and ws is exclude:
                continue
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)

        if dead:
            async with self._lock:
                self._connections = [c for c in self._connections if c["ws"] not in dead]

    def update_twin_state(self, patch: Dict[str, Any], source: str = "unknown") -> Dict[str, Any]:
        allowed_keys = {
            "drug_name",
            "dosage_form",
            "temperature_c",
            "humidity_rh",
            "ph_level",
            "time_months",
            "drug_load_percent",
            "mode",
        }
        for k, v in patch.items():
            if k in allowed_keys and v is not None:
                self.twin_state[k] = v
        self.twin_state["updated_by"] = source
        self.twin_state["updated_at"] = datetime.utcnow().isoformat()
        return dict(self.twin_state)


realtime_manager = ConnectionManager()
