"""Llama AI service backed by local/remote Ollama (llama3)."""
from typing import Any, Dict, List, Optional
import logging
import time
import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

PHARMA_SYSTEM_PROMPT = (
    "You are PharmaTwin AI, an expert pharmaceutical formulation scientist and digital twin assistant. "
    "You help researchers with oral solid dosage form stability (ICH Q1A zones), shelf-life prediction, "
    "Arrhenius degradation kinetics, BCS classification, excipients, packaging (Alu-Alu, PVC/PVDC Blister, HDPE), "
    "dissolution profiles, OpenFDA drug data, and therapeutic alternatives.\n"
    "Rules:\n"
    "1. Use any LIVE TELEMETRY / ML PREDICTOR / OPENFDA DATA provided in context accurately — never invent conflicting numbers.\n"
    "2. Be concise, well-structured (use clear headings/bullets), and scientifically accurate.\n"
    "3. For clinical/patient switching advice, include a brief reminder to consult a physician or pharmacist."
)


class LlamaService:
    """Async client for Ollama Llama 3 inference with graceful fallback."""

    def __init__(self):
        self.base_url = settings.OLLAMA_BASE_URL.rstrip("/")
        self.model = settings.OLLAMA_MODEL
        self.timeout = settings.LLAMA_TIMEOUT_SECONDS
        self._cached_status: Optional[Dict[str, Any]] = None
        self._cached_at: float = 0.0

    async def check_status(self) -> Dict[str, Any]:
        """Check whether Ollama is reachable (cached briefly to avoid stalling health/dashboard under load)."""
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
        model_name = await self._resolve_model()
        messages: List[Dict[str, str]] = [{"role": "system", "content": PHARMA_SYSTEM_PROMPT}]

        if context_block:
            messages.append({
                "role": "system",
                "content": f"LIVE PHARMATWIN CONTEXT:\n{context_block}",
            })

        if history:
            for item in history[-10:]:
                role = item.get("role", "user")
                content = (item.get("content") or "").strip()
                if role in ("user", "assistant") and content:
                    messages.append({"role": role, "content": content})

        messages.append({"role": "user", "content": message})

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": model_name,
                        "messages": messages,
                        "stream": False,
                        "keep_alive": "30m",
                        "options": {
                            "temperature": 0.3,
                            "num_predict": 320,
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
        prompt = (
            f"Summarize the pharmaceutical stability prediction for {drug_name} ({dosage_form}) in 2-3 concise sentences "
            f"with one actionable formulation/packaging recommendation.\n"
            f"Conditions: {params.get('temperature_c')}°C, {params.get('humidity_rh')}% RH, "
            f"pH {params.get('ph_level')}, Packaging: {params.get('packaging_type')}, ICH Zone: {params.get('ich_zone')}.\n"
            f"ML Ensemble Results: Shelf life {result.get('shelf_life_months')} months "
            f"(95% CI {result.get('shelf_life_lower')}-{result.get('shelf_life_upper')} mo), "
            f"Stability score {round(result.get('stability_score', 0) * 100, 1)}%, "
            f"Degradation risk {round(result.get('degradation_risk', 0) * 100, 1)}%, "
            f"Confidence {round(result.get('confidence', 0) * 100, 1)}%."
        )
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                model_name = await self._resolve_model()
                resp = await client.post(
                    f"{self.base_url}/api/chat",
                    json={
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": PHARMA_SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ],
                        "stream": False,
                        "keep_alive": "30m",
                        "options": {"temperature": 0.2, "num_predict": 140},
                    },
                )
                if resp.status_code == 200:
                    text = ((resp.json().get("message") or {}).get("content") or "").strip()
                    if text:
                        return text
        except Exception as exc:
            logger.debug(f"Llama prediction explanation skipped: {exc}")
        return None


llama_service = LlamaService()
