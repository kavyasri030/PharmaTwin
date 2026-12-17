"""Llama AI service backed by local/remote Ollama (llama3)."""
from typing import Any, Dict, List, Optional
import asyncio
import logging
import time
import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

PHARMA_SYSTEM_PROMPT = (
    "You are PharmaTwin AI, an intelligent pharmaceutical scientist and digital twin assistant. "
    "You answer ANY user question clearly, accurately, and directly — including drug stability (ICH Q1A), "
    "Arrhenius kinetics, BCS classes, excipients, packaging, dissolution, OpenFDA drug facts, Monte Carlo "
    "simulations, app navigation, or general questions.\n"
    "Rules:\n"
    "1. Use any LIVE TELEMETRY / ML PREDICTOR / OPENFDA DATA provided in context accurately.\n"
    "2. Give direct, helpful, well-structured answers to every input — never deflect normal questions.\n"
    "3. For patient medication switching, add a brief reminder to consult a clinician or pharmacist."
)


class LlamaService:
    """Async client for Ollama Llama 3 inference with warm-up & smart caching."""

    def __init__(self):
        self.base_url = settings.OLLAMA_BASE_URL.rstrip("/")
        self.model = settings.OLLAMA_MODEL
        self.timeout = min(float(settings.LLAMA_TIMEOUT_SECONDS or 75.0), 75.0)
        self._cached_status: Optional[Dict[str, Any]] = None
        self._cached_at: float = 0.0

    async def check_status(self) -> Dict[str, Any]:
        """Check whether Ollama is reachable (cached briefly to avoid stalling under load)."""
        now = time.monotonic()
        if self._cached_status is not None and (now - self._cached_at) < 10.0:
            return dict(self._cached_status)
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(f"{self.base_url}/api/tags")
                if resp.status_code == 200:
                    data = resp.json()
                    models = [m.get("name", "") for m in data.get("models", [])]
                    active_model = self.model
                    if active_model not in models:
                        llama_models = [m for m in models if "llama" in m.lower()]
                        if llama_models:
                            active_model = llama_models[0]
                        elif models:
                            active_model = models[0]
                    status = {
                        "available": bool(models),
                        "provider": "Ollama",
                        "model": active_model,
                        "installed_models": models,
                        "endpoint": self.base_url,
                    }
                    self._cached_status = status
                    self._cached_at = now
                    return dict(status)
        except Exception as exc:
            logger.debug(f"Ollama status check failed: {exc}")

        status = {
            "available": False,
            "provider": "Ollama",
            "model": self.model,
            "installed_models": [],
            "endpoint": self.base_url,
        }
        self._cached_status = status
        self._cached_at = now
        return dict(status)

    async def warm_up(self) -> None:
        """Pre-load the Llama 3 model into RAM/VRAM on backend startup so first user chat is faster."""
        try:
            status = await self.check_status()
            if not status.get("available"):
                return
            model_name = status.get("model") or self.model
            async with httpx.AsyncClient(timeout=90.0) as client:
                await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": model_name,
                        "messages": [{"role": "user", "content": "ok"}],
                        "stream": False,
                        "keep_alive": "60m",
                        "options": {"num_ctx": 1024, "num_predict": 1},
                    },
                )
            logger.info(f"🔥 Pre-warmed Ollama model {model_name} (keep_alive=60m)")
        except Exception as exc:
            logger.debug(f"Ollama warm-up skipped: {exc}")

    async def _resolve_model(self) -> str:
        status = await self.check_status()
        if status["available"] and status["model"]:
            return status["model"]
        return self.model

    async def chat(
        self,
        message: str,
        history: Optional[List[Dict[str, str]]] = None,
        context_block: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Send a chat completion request to Ollama Llama 3."""
        status = await self.check_status()
        if not status.get("available"):
            return None

        model_name = status.get("model") or self.model
        messages: List[Dict[str, str]] = [{"role": "system", "content": PHARMA_SYSTEM_PROMPT}]

        if context_block:
            messages.append({
                "role": "system",
                "content": f"LIVE CONTEXT:\n{context_block[:1200]}",
            })

        if history:
            for item in history[-6:]:
                role = item.get("role", "user")
                content = (item.get("content") or "").strip()
                if role in ("user", "assistant") and content:
                    messages.append({"role": role, "content": content[:500]})

        messages.append({"role": "user", "content": message})

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": model_name,
                        "messages": messages,
                        "stream": False,
                        "keep_alive": "60m",
                        "options": {
                            "temperature": 0.3,
                            "num_ctx": 1024,
                            "num_predict": 180,
                        },
                    },
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    reply = (payload.get("message") or {}).get("content", "").strip()
                    if reply:
                        return {
                            "reply": reply,
                            "model": model_name,
                            "provider": "Ollama",
                        }
                else:
                    logger.warning(f"Ollama returned HTTP {resp.status_code}: {resp.text[:200]}")
        except Exception as exc:
            logger.warning(f"Ollama chat call failed: {repr(exc)}")
        return None

    async def explain_prediction(
        self,
        drug_name: str,
        dosage_form: str,
        params: Dict[str, Any],
        result: Dict[str, Any],
    ) -> Optional[str]:
        """Generate a concise Llama 3 scientific explanation for an ML stability prediction."""
        status = await self.check_status()
        if not status.get("available"):
            return None
        prompt = (
            f"Summarize stability for {drug_name} ({dosage_form}) in 2 sentences + 1 packaging tip. "
            f"{params.get('temperature_c')}C, {params.get('humidity_rh')}%RH, pH {params.get('ph_level')}, "
            f"{params.get('packaging_type')}, ICH {params.get('ich_zone')}. "
            f"Shelf life {result.get('shelf_life_months')} mo, stability {round(result.get('stability_score', 0)*100, 1)}%, "
            f"risk {round(result.get('degradation_risk', 0)*100, 1)}%."
        )
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                model_name = status.get("model") or self.model
                resp = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": PHARMA_SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ],
                        "stream": False,
                        "keep_alive": "60m",
                        "options": {"temperature": 0.2, "num_ctx": 512, "num_predict": 90},
                    },
                )
                if resp.status_code == 200:
                    text = ((resp.json().get("message") or {}).get("content") or "").strip()
                    if text:
                        return text
        except Exception as exc:
            logger.debug(f"Ollama explain_prediction skipped: {exc}")
        return None


llama_service = LlamaService()
