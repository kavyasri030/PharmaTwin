"""
PharmaTwin AI Chat Assistant
Powered by Llama 3 (Ollama) + OpenFDA + PharmaTwin ML Ensemble Predictor,
with graceful rule-based fallback and real-time Web/App sync.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional
import logging
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.v1.auth import get_workspace_user
from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.models.models import User
from app.services.llama_service import llama_service
from ml.inference.predictor import PharmaTwinPredictor

router = APIRouter()
logger = logging.getLogger(__name__)
predictor = PharmaTwinPredictor()


class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str


class ChatRequest(BaseModel):
    message: str
    history: Optional[List[ChatMessage]] = []
    client: Optional[str] = "api"


class ChatResponse(BaseModel):
    reply: str
    data: Optional[dict] = None
    source: Optional[str] = None
    model: Optional[str] = None
    used_llama: bool = False


# ── Drug knowledge base ──────────────────────────────────────────────────────
DRUG_INFO = {
    "ibuprofen": {
        "class": "NSAID (Non-Steroidal Anti-Inflammatory Drug)",
        "uses": "Pain relief, fever reduction, anti-inflammation",
        "common_doses": "200mg, 400mg, 600mg, 800mg",
        "side_effects": "Stomach upset, heartburn, dizziness, headache",
        "storage": "Store at 20-25°C. Protect from moisture.",
        "bcs_class": "II (Low solubility, High permeability)",
        "half_life": "2-4 hours",
    },
    "metformin": {
        "class": "Biguanide (Antidiabetic)",
        "uses": "Type 2 diabetes management, insulin resistance",
        "common_doses": "500mg, 850mg, 1000mg",
        "side_effects": "Nausea, diarrhea, stomach pain, lactic acidosis (rare)",
        "storage": "Store at 20-25°C. Keep container tightly closed.",
        "bcs_class": "III (High solubility, Low permeability)",
        "half_life": "4-8.7 hours",
    },
    "amlodipine": {
        "class": "Calcium Channel Blocker (Antihypertensive)",
        "uses": "High blood pressure, angina (chest pain)",
        "common_doses": "2.5mg, 5mg, 10mg",
        "side_effects": "Swelling of ankles, dizziness, flushing, fatigue",
        "storage": "Store at 15-30°C. Protect from light.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "30-50 hours",
    },
    "atorvastatin": {
        "class": "Statin (HMG-CoA Reductase Inhibitor)",
        "uses": "High cholesterol, cardiovascular disease prevention",
        "common_doses": "10mg, 20mg, 40mg, 80mg",
        "side_effects": "Muscle pain, liver enzyme changes, digestive problems",
        "storage": "Store at 20-25°C. Protect from moisture and light.",
        "bcs_class": "II (Low solubility, High permeability)",
        "half_life": "14 hours",
    },
    "paracetamol": {
        "class": "Analgesic/Antipyretic",
        "uses": "Pain relief, fever reduction",
        "common_doses": "325mg, 500mg, 650mg, 1000mg",
        "side_effects": "Rare at therapeutic doses. Liver damage at high doses.",
        "storage": "Store at 20-25°C. Protect from moisture.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "1-4 hours",
    },
    "aspirin": {
        "class": "NSAID / Antiplatelet",
        "uses": "Pain relief, fever, anti-inflammation, blood clot prevention",
        "common_doses": "75mg, 81mg, 325mg, 500mg",
        "side_effects": "Stomach irritation, bleeding risk, tinnitus",
        "storage": "Store at 25°C. Protect from moisture.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "15-20 minutes (aspirin), 2-3 hours (salicylate)",
    },
    "omeprazole": {
        "class": "Proton Pump Inhibitor (PPI)",
        "uses": "GERD, stomach ulcers, acid reflux",
        "common_doses": "10mg, 20mg, 40mg",
        "side_effects": "Headache, nausea, diarrhea, vitamin B12 deficiency (long-term)",
        "storage": "Store at 15-25°C. Protect from light and moisture.",
        "bcs_class": "II (Low solubility, High permeability)",
        "half_life": "0.5-1 hour",
    },
    "amoxicillin": {
        "class": "Penicillin-type Antibiotic",
        "uses": "Bacterial infections (ear, throat, urinary, skin)",
        "common_doses": "250mg, 500mg, 875mg",
        "side_effects": "Diarrhea, nausea, rash, allergic reactions",
        "storage": "Store at 20-25°C. Reconstituted: refrigerate, use within 14 days.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "1-1.5 hours",
    },
}


def _extract_drug_name(message: str) -> Optional[str]:
    msg_lower = message.lower()
    for drug in DRUG_INFO:
        if drug in msg_lower:
            return drug
    brand_map = {
        "advil": "ibuprofen", "motrin": "ibuprofen", "nurofen": "ibuprofen",
        "glucophage": "metformin", "norvasc": "amlodipine",
        "lipitor": "atorvastatin", "tylenol": "paracetamol", "calpol": "paracetamol",
        "acetaminophen": "paracetamol",
        "disprin": "aspirin", "prilosec": "omeprazole", "augmentin": "amoxicillin",
    }
    for brand, generic in brand_map.items():
        if brand in msg_lower:
            return generic
    return None


def _detect_intent(message: str) -> str:
    msg = message.lower()
    if any(w in msg for w in ["predict", "stability", "shelf life", "how long", "degrade", "degradation"]):
        return "predict"
    if any(w in msg for w in ["alternative", "substitute", "replacement", "instead of", "similar"]):
        return "alternatives"
    if any(w in msg for w in ["side effect", "adverse", "reaction", "danger"]):
        return "side_effects"
    if any(w in msg for w in ["dose", "dosage", "how much", "strength"]):
        return "dosage"
    if any(w in msg for w in ["store", "storage", "keep", "temperature", "refrigerat"]):
        return "storage"
    if any(w in msg for w in ["what is", "tell me about", "info", "information", "describe", "explain"]):
        return "info"
    if any(w in msg for w in ["use", "used for", "treat", "indication", "purpose"]):
        return "uses"
    if any(w in msg for w in ["hello", "hi ", "hey", "greet"]) or msg.strip() in {"hi", "hello", "hey"}:
        return "greeting"
    if any(w in msg for w in ["help", "what can you", "how do i", "guide"]):
        return "help"
    if any(w in msg for w in ["ph", "formulation", "excipient", "tablet", "capsule"]):
        return "formulation"
    return "general"


async def _fetch_openfda_info(drug_name: str) -> Optional[dict]:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f'https://api.fda.gov/drug/label.json?search=openfda.generic_name:"{drug_name}"&limit=1'
            )
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                if results:
                    label = results[0]
                    return {
                        "purpose": (label.get("purpose") or ["N/A"])[0][:300],
                        "warnings": (label.get("warnings") or ["N/A"])[0][:300],
                        "dosage": (label.get("dosage_and_administration") or ["N/A"])[0][:300],
                        "interactions": (label.get("drug_interactions") or ["N/A"])[0][:300],
                    }
    except Exception as e:
        logger.debug(f"OpenFDA fetch failed: {e}")
    return None


async def _fetch_alternatives(drug_name: str) -> List[str]:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f'https://api.fda.gov/drug/label.json?search=openfda.generic_name:"{drug_name}"&limit=1'
            )
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                if results:
                    openfda = results[0].get("openfda", {})
                    pharm_class = openfda.get("pharm_class_epc", [])
                    if pharm_class:
                        alt_resp = await client.get(
                            f'https://api.fda.gov/drug/label.json?search=openfda.pharm_class_epc:"{pharm_class[0]}"+AND+NOT+openfda.generic_name:"{drug_name}"&limit=5'
                        )
                        if alt_resp.status_code == 200:
                            alt_results = alt_resp.json().get("results", [])
                            names = []
                            for item in alt_results:
                                gn = item.get("openfda", {}).get("generic_name", [""])[0]
                                bn = item.get("openfda", {}).get("brand_name", [""])[0]
                                if gn and gn.lower() not in [n.lower() for n in names]:
                                    names.append(f"{bn} ({gn})" if bn else gn)
                            return names
    except Exception as e:
        logger.debug(f"OpenFDA alternatives fetch failed: {e}")
    return []


async def _build_workspace_context(drug: Optional[str], intent: str, message: str) -> Dict[str, Any]:
    """Gather ML prediction data, OpenFDA data, and live workspace batch telemetry for Llama."""
    context_lines: List[str] = []
    prediction_data: Optional[dict] = None
    fda_data: Optional[dict] = None
    alternatives: List[str] = []

    db = get_db()
    recent_batches = await db.batches.find({}).sort("created_at", -1).limit(5).to_list(5)
    if recent_batches:
        batch_summary = ", ".join(
            f"{b.get('batch_id')} ({b.get('drug_name')} {b.get('strength_mg')}mg, status={b.get('status')}, stability={round((b.get('stability_score') or 0)*100)}%)"
            for b in recent_batches
        )
        context_lines.append(f"Active Workspace Batches: {batch_summary}")

    twin = realtime_manager.twin_state
    context_lines.append(
        f"Current Digital Twin State: {twin.get('drug_name')} {twin.get('dosage_form')} at "
        f"{twin.get('temperature_c')}°C, {twin.get('humidity_rh')}% RH, pH {twin.get('ph_level')}, "
        f"elapsed {twin.get('time_months')} months."
    )

    if drug:
        info = DRUG_INFO.get(drug)
        props = predictor.DRUG_DB.get(drug)
        if info:
            context_lines.append(f"Local Drug DB ({drug.title()}): {info}")
        if props:
            context_lines.append(f"Physicochemical Props ({drug.title()}): {props}")

        if intent == "predict":
            temp_match = re.search(r'(\d+)\s*°?\s*[Cc]', message)
            temp = float(temp_match.group(1)) if temp_match else float(twin.get("temperature_c", 25.0))
            humid_match = re.search(r'(\d+)\s*%?\s*(?:rh|humidity)', message.lower())
            humidity = float(humid_match.group(1)) if humid_match else float(twin.get("humidity_rh", 60.0))
            ph_match = re.search(r'ph\s*(\d+\.?\d*)', message.lower())
            ph = float(ph_match.group(1)) if ph_match else float(twin.get("ph_level", 7.0))

            try:
                prediction_data = predictor.predict(
                    drug_name=drug,
                    dosage_form="Tablet",
                    drug_load_percent=40.0,
                    strength_mg=400.0,
                    temperature_c=temp,
                    humidity_rh=humidity,
                    ph_level=ph,
                    packaging_type="Blister",
                    excipients={},
                    ich_zone="II",
                )
                context_lines.append(
                    f"PharmaTwin ML Ensemble Prediction for {drug.title()} at {temp}°C / {humidity}% RH / pH {ph}: "
                    f"Shelf Life={prediction_data['shelf_life_months']} mo "
                    f"(95% CI {prediction_data['shelf_life_lower']}-{prediction_data['shelf_life_upper']} mo), "
                    f"Stability={round(prediction_data['stability_score']*100, 1)}%, "
                    f"Degradation Risk={round(prediction_data['degradation_risk']*100, 1)}%, "
                    f"Confidence={round(prediction_data['confidence']*100, 1)}%, "
                    f"Feature Importance={prediction_data['feature_importance']}."
                )
            except Exception as exc:
                logger.warning(f"Predictor failed inside chat context: {exc}")

        if intent == "alternatives":
            alternatives = await _fetch_alternatives(drug)
            if alternatives:
                context_lines.append(f"OpenFDA Same-Class Alternatives for {drug.title()}: {alternatives}")
        elif intent in ("side_effects", "dosage", "info"):
            fda_data = await _fetch_openfda_info(drug)
            if fda_data:
                context_lines.append(f"OpenFDA Label Excerpt for {drug.title()}: {fda_data}")

    return {
        "context_block": "\n".join(context_lines),
        "prediction_data": prediction_data,
        "fda_data": fda_data,
        "alternatives": alternatives,
    }


async def _rule_based_fallback(
    message: str,
    intent: str,
    drug: Optional[str],
    ctx: Dict[str, Any],
) -> ChatResponse:
    if intent == "greeting":
        return ChatResponse(
            reply="Hello! 👋 I'm the PharmaTwin AI Assistant. I can help you with:\n\n"
                  "🔬 **Drug Information** — Ask about any drug (e.g. 'Tell me about Ibuprofen')\n"
                  "📊 **Stability Predictions** — Predict shelf life (e.g. 'Predict stability of Metformin at 40°C')\n"
                  "💊 **Alternatives** — Find substitutes (e.g. 'What are alternatives to Aspirin?')\n"
                  "📋 **Dosage & Side Effects** — Get details on any medication\n"
                  "🏭 **Formulation Advice** — pH, temperature, packaging guidance\n\n"
                  "What would you like to know?",
            source="PharmaTwin AI (Fallback)",
            used_llama=False,
        )

    if intent == "help":
        return ChatResponse(
            reply="Here's how to use the PharmaTwin AI Assistant:\n\n"
                  "• Type a **drug name** to get detailed information\n"
                  "• Ask about **stability** or **shelf life** for AI predictions\n"
                  "• Ask for **alternatives** or **substitutes** for any drug\n"
                  "• Ask about **side effects**, **dosage**, or **storage** conditions\n"
                  "• Ask about **formulation** parameters like pH, temperature",
            source="PharmaTwin AI (Fallback)",
            used_llama=False,
        )

    if drug:
        info = DRUG_INFO.get(drug, {})
        if intent == "predict" and ctx["prediction_data"]:
            result = ctx["prediction_data"]
            return ChatResponse(
                reply=f"🔬 **Stability Prediction for {drug.title()}**\n\n"
                      f"📅 **Predicted Shelf Life:** {result['shelf_life_months']:.1f} months "
                      f"({result['shelf_life_lower']:.1f} – {result['shelf_life_upper']:.1f} months, 95% CI)\n"
                      f"⚠️ **Degradation Risk:** {result['degradation_risk']*100:.0f}%\n"
                      f"✅ **Stability Score:** {result['stability_score']*100:.0f}%\n"
                      f"🎯 **Model Confidence:** {result['confidence']*100:.0f}%\n\n"
                      f"💡 {result['explanation']}",
                data=result,
                source="PharmaTwin AI Ensemble",
                used_llama=False,
            )
        if intent == "alternatives":
            alts = ctx["alternatives"]
            if alts:
                alt_list = "\n".join([f"  • {a}" for a in alts])
                return ChatResponse(
                    reply=f"💊 **Alternatives to {drug.title()}** (same therapeutic class):\n\n{alt_list}\n\n"
                          f"⚕️ *Always consult your doctor before switching medications.*",
                    source="OpenFDA (U.S. FDA)",
                    used_llama=False,
                )
        fda_data = ctx["fda_data"]
        reply = (
            f"ℹ️ **{drug.title()} — Drug Profile**\n\n"
            f"**Class:** {info.get('class', 'N/A')}\n"
            f"**Uses:** {info.get('uses', 'N/A')}\n"
            f"**Common Doses:** {info.get('common_doses', 'N/A')}\n"
            f"**Side Effects:** {info.get('side_effects', 'N/A')}\n"
            f"**Half-life:** {info.get('half_life', 'N/A')}\n"
            f"**BCS Class:** {info.get('bcs_class', 'N/A')}\n"
            f"**Storage:** {info.get('storage', 'N/A')}"
        )
        if fda_data:
            reply += f"\n\n📋 **FDA Drug Interactions:**\n{fda_data.get('interactions', 'N/A')}"
        return ChatResponse(reply=reply, source="PharmaTwin DB + OpenFDA", used_llama=False)

    return ChatResponse(
        reply=f"I understand you're asking about: *\"{message}\"*\n\n"
              f"Try asking about a specific drug (Ibuprofen, Metformin, Amlodipine, Atorvastatin, "
              f"Paracetamol, Aspirin, Omeprazole, Amoxicillin), stability predictions, or formulation parameters.",
        source="PharmaTwin AI (Fallback)",
        used_llama=False,
    )


@router.get("/status")
async def chat_status():
    """Return Llama 3 / Ollama AI availability and active model info."""
    status = await llama_service.check_status()
    return status


@router.get("/history")
async def get_chat_history(
    limit: int = 30,
    current_user: User = Depends(get_workspace_user),
):
    """Return synced chat history shared across Web & Mobile App."""
    db = get_db()
    rows = await db.chat_messages.find({}).sort("created_at", -1).limit(limit).to_list(limit)
    rows.reverse()
    return [
        {
            "id": str(r.get("_id", "")),
            "role": r.get("role", "assistant"),
            "content": r.get("content", ""),
            "source": r.get("source", "Llama 3"),
            "model": r.get("model"),
            "used_llama": r.get("used_llama", False),
            "data": r.get("data"),
            "client": r.get("client", "api"),
            "created_at": r.get("created_at").isoformat() if isinstance(r.get("created_at"), datetime) else str(r.get("created_at", "")),
        }
        for r in rows
    ]


@router.post("/ask", response_model=ChatResponse)
async def chat_ask(
    request: ChatRequest,
    current_user: User = Depends(get_workspace_user),
):
    """AI pharmaceutical assistant powered by Llama 3 (Ollama) + PharmaTwin ML + OpenFDA."""
    message = request.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    intent = _detect_intent(message)
    drug = _extract_drug_name(message)
    ctx = await _build_workspace_context(drug, intent, message)

    history_dicts = [{"role": m.role, "content": m.content} for m in (request.history or [])]

    db = get_db()
    user_msg_doc = {
        "role": "user",
        "content": message,
        "client": request.client or "api",
        "user_id": current_user.id,
        "created_at": datetime.utcnow(),
    }
    await db.chat_messages.insert_one(user_msg_doc)
    await realtime_manager.broadcast_event(
        "chat_message",
        {
            "role": "user",
            "content": message,
            "client": request.client or "api",
            "created_at": user_msg_doc["created_at"].isoformat(),
        },
        source=request.client or "api",
    )

    llama_result = await llama_service.chat(
        message=message,
        history=history_dicts,
        context_block=ctx["context_block"],
    )

    if llama_result:
        model_name = llama_result["model"]
        source_label = f"Llama 3 ({model_name})"
        if ctx["prediction_data"]:
            source_label += " + PharmaTwin Ensemble"
        elif ctx["fda_data"] or ctx["alternatives"]:
            source_label += " + OpenFDA"

        response_obj = ChatResponse(
            reply=llama_result["reply"],
            data=ctx["prediction_data"],
            source=source_label,
            model=model_name,
            used_llama=True,
        )
    else:
        response_obj = await _rule_based_fallback(message, intent, drug, ctx)

    assistant_msg_doc = {
        "role": "assistant",
        "content": response_obj.reply,
        "source": response_obj.source,
        "model": response_obj.model,
        "used_llama": response_obj.used_llama,
        "data": response_obj.data,
        "client": "backend",
        "created_at": datetime.utcnow(),
    }
    await db.chat_messages.insert_one(assistant_msg_doc)
    await realtime_manager.broadcast_event(
        "chat_message",
        {
            "role": "assistant",
            "content": response_obj.reply,
            "source": response_obj.source,
            "model": response_obj.model,
            "used_llama": response_obj.used_llama,
            "data": response_obj.data,
            "created_at": assistant_msg_doc["created_at"].isoformat(),
        },
        source="llama3",
    )

    return response_obj
