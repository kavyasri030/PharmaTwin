"""
PharmaTwin AI Chat Assistant
Powered by Llama 3 (Ollama) + OpenFDA + PharmaTwin ML Ensemble Predictor +
Live Supabase Workspace Context, answering every pharmaceutical and general input reliably.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional
import ast
import logging
import operator
import re
from urllib.parse import quote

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
    role: str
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


# ── Expanded Drug Knowledge Base ───────────────────────────────────────────────
DRUG_INFO: Dict[str, Dict[str, str]] = {
    "ibuprofen": {
        "class": "NSAID (Non-Steroidal Anti-Inflammatory Drug)",
        "uses": "Pain relief, fever reduction, musculoskeletal inflammation",
        "common_doses": "200mg, 400mg, 600mg, 800mg",
        "side_effects": "Gastric irritation, heartburn, dizziness, mild headache",
        "storage": "Store at 20-25°C in moisture-resistant blister or HDPE container.",
        "bcs_class": "II (Low solubility, High permeability)",
        "half_life": "2-4 hours",
    },
    "metformin": {
        "class": "Biguanide (Antidiabetic)",
        "uses": "Type 2 diabetes glycemic control, insulin sensitization",
        "common_doses": "500mg, 850mg, 1000mg",
        "side_effects": "Nausea, diarrhea, GI discomfort, lactic acidosis (rare)",
        "storage": "Store at 20-25°C tightly sealed against humidity (hygroscopic HCl salt).",
        "bcs_class": "III (High solubility, Low permeability)",
        "half_life": "4-8.7 hours",
    },
    "amlodipine": {
        "class": "Dihydropyridine Calcium Channel Blocker",
        "uses": "Hypertension, chronic stable angina, coronary artery disease",
        "common_doses": "2.5mg, 5mg, 10mg",
        "side_effects": "Peripheral edema, flushing, dizziness, fatigue",
        "storage": "Store at 15-30°C protected from light in amber/Alu-Alu blister.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "30-50 hours",
    },
    "atorvastatin": {
        "class": "HMG-CoA Reductase Inhibitor (Statin)",
        "uses": "Hyperlipidemia, LDL cholesterol reduction, cardiovascular prevention",
        "common_doses": "10mg, 20mg, 40mg, 80mg",
        "side_effects": "Myalgia, transaminase elevation, mild GI upset",
        "storage": "Store at 20-25°C in dry Alu-Alu or desiccant HDPE bottle.",
        "bcs_class": "II (Low solubility, High permeability)",
        "half_life": "14 hours",
    },
    "paracetamol": {
        "class": "Analgesic / Antipyretic (Acetaminophen)",
        "uses": "Mild-to-moderate pain, fever reduction",
        "common_doses": "325mg, 500mg, 650mg, 1000mg",
        "side_effects": "Minimal at therapeutic dose; hepatotoxicity in overdose.",
        "storage": "Store at 20-25°C; avoid high humidity to prevent hydrolysis to p-aminophenol.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "1-4 hours",
    },
    "aspirin": {
        "class": "Salicylate NSAID / Antiplatelet",
        "uses": "Pain, fever, inflammation, secondary cardiovascular prevention",
        "common_doses": "75mg, 81mg, 325mg, 500mg",
        "side_effects": "GI irritation, bleeding risk, tinnitus at high dose",
        "storage": "Moisture-sensitive ester! Protect strictly from humidity (<45% RH) with Alu-Alu/desiccant.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "15-20 min (aspirin); 2-3 hours (salicylate)",
    },
    "omeprazole": {
        "class": "Proton Pump Inhibitor (PPI)",
        "uses": "GERD, peptic ulcer disease, Zollinger-Ellison syndrome",
        "common_doses": "10mg, 20mg, 40mg enteric-coated",
        "side_effects": "Headache, abdominal pain, nausea, long-term B12/Mg reduction",
        "storage": "Acid-labile; store at 15-25°C away from light and moisture.",
        "bcs_class": "II (Low solubility, High permeability)",
        "half_life": "0.5-1 hour",
    },
    "amoxicillin": {
        "class": "Beta-Lactam Aminopenicillin Antibiotic",
        "uses": "Bacterial respiratory, ENT, skin, and urinary tract infections",
        "common_doses": "250mg, 500mg, 875mg",
        "side_effects": "Diarrhea, nausea, rash, beta-lactam hypersensitivity",
        "storage": "Store dry capsules/tablets below 25°C in low humidity; beta-lactam ring hydrolyzes in moisture.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "1-1.5 hours",
    },
    "losartan": {
        "class": "Angiotensin II Receptor Blocker (ARB)",
        "uses": "Hypertension, diabetic nephropathy, stroke risk reduction",
        "common_doses": "25mg, 50mg, 100mg",
        "side_effects": "Dizziness, hyperkalemia, fatigue, mild hypotension",
        "storage": "Store at 25°C protected from light in tightly closed containers.",
        "bcs_class": "III (High solubility, Low permeability)",
        "half_life": "2 hours (active metabolite 6-9 hours)",
    },
    "ciprofloxacin": {
        "class": "Fluoroquinolone Antibiotic",
        "uses": "Complicated UTI, respiratory, bone/joint, and GI bacterial infections",
        "common_doses": "250mg, 500mg, 750mg",
        "side_effects": "Nausea, diarrhea, phototoxicity, tendonitis warning",
        "storage": "Store below 30°C protected from UV/light.",
        "bcs_class": "IV (Low solubility, Low permeability)",
        "half_life": "4 hours",
    },
    "azithromycin": {
        "class": "Macrolide Antibiotic",
        "uses": "Community-acquired pneumonia, sinusitis, pharyngitis, skin infections",
        "common_doses": "250mg, 500mg",
        "side_effects": "GI upset, abdominal cramps, QT prolongation (rare)",
        "storage": "Store between 15-30°C in well-closed dry packaging.",
        "bcs_class": "II (Low solubility, High permeability)",
        "half_life": "68 hours",
    },
    "lisinopril": {
        "class": "ACE Inhibitor",
        "uses": "Hypertension, heart failure, post-MI recovery",
        "common_doses": "5mg, 10mg, 20mg, 40mg",
        "side_effects": "Dry cough, dizziness, hyperkalemia, angioedema (rare)",
        "storage": "Store at 20-25°C protected from moisture and freezing.",
        "bcs_class": "III (High solubility, Low permeability)",
        "half_life": "12 hours",
    },
    "metoprolol": {
        "class": "Cardioselective Beta-1 Blocker",
        "uses": "Hypertension, angina pectoris, arrhythmia, heart failure",
        "common_doses": "25mg, 50mg, 100mg",
        "side_effects": "Bradycardia, fatigue, dizziness, cold extremities",
        "storage": "Store at 20-25°C protected from light and moisture.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "3-7 hours",
    },
    "pantoprazole": {
        "class": "Proton Pump Inhibitor (PPI)",
        "uses": "Erosive esophagitis, GERD, hypersecretory conditions",
        "common_doses": "20mg, 40mg delayed-release",
        "side_effects": "Headache, diarrhea, flatulence",
        "storage": "Store at 20-25°C; enteric coating protects against gastric acid.",
        "bcs_class": "III/II pH-dependent",
        "half_life": "1 hour",
    },
    "cetirizine": {
        "class": "Second-Generation H1 Antihistamine",
        "uses": "Allergic rhinitis, chronic idiopathic urticaria",
        "common_doses": "5mg, 10mg",
        "side_effects": "Mild drowsiness, dry mouth",
        "storage": "Store at 20-25°C in dry blister pack.",
        "bcs_class": "I (High solubility, High permeability)",
        "half_life": "8.3 hours",
    },
}

BRAND_MAP = {
    "advil": "ibuprofen", "motrin": "ibuprofen", "nurofen": "ibuprofen",
    "glucophage": "metformin", "norvasc": "amlodipine", "lipitor": "atorvastatin",
    "tylenol": "paracetamol", "calpol": "paracetamol", "dolo": "paracetamol",
    "acetaminophen": "paracetamol", "disprin": "aspirin", "ecospirin": "aspirin",
    "prilosec": "omeprazole", "augmentin": "amoxicillin", "cozaar": "losartan",
    "cipro": "ciprofloxacin", "zithromax": "azithromycin", "prinivil": "lisinopril",
    "lopressor": "metoprolol", "protonix": "pantoprazole", "zyrtec": "cetirizine",
}

DRUG_SUFFIXES = (
    "pril", "sartan", "statin", "dipine", "olol", "mycin", "cillin",
    "prazole", "floxacin", "formin", "fenac", "profen", "azole", "tidine",
    "zepam", "zolam", "cycline", "mab", "nib", "vir",
)

STOP_WORDS = {
    "what", "when", "where", "which", "whose", "about", "explain", "describe",
    "predict", "stability", "shelf", "life", "alternative", "alternatives",
    "substitute", "tell", "give", "show", "with", "from", "that", "this",
    "have", "does", "pharmatwin", "tablet", "capsule", "batches", "batch",
    "simulation", "report", "reports", "hello", "please", "thank", "thanks",
}


def _extract_drug_name(message: str) -> Optional[str]:
    msg_lower = message.lower()
    for drug in DRUG_INFO:
        if re.search(rf"\b{re.escape(drug)}\b", msg_lower):
            return drug
    for brand, generic in BRAND_MAP.items():
        if re.search(rf"\b{re.escape(brand)}\b", msg_lower):
            return generic

    # Dynamic drug suffix detection for arbitrary medications (e.g. Enalapril, Doxycycline, Rosuvastatin)
    tokens = re.findall(r"[a-zA-Z]{5,}", msg_lower)
    for tok in tokens:
        if tok not in STOP_WORDS and tok.endswith(DRUG_SUFFIXES):
            return tok

    # Candidate after prepositions ("about X", "for X", "to X", "of X")
    m = re.search(r"(?:about|alternatives?\s+(?:to|for)|of|for)\s+([A-Za-z][a-zA-Z0-9-]{3,})", message.strip())
    if m:
        cand = m.group(1).lower()
        if cand not in STOP_WORDS and cand not in ("drug", "drugs", "medicine", "medication", "formulation", "stability"):
            return cand
    return None


def _detect_intent(message: str) -> str:
    msg = message.lower().strip()
    if msg in {"hi", "hello", "hey", "hii", "hai", "good morning", "good evening", "good afternoon"} or any(
        msg.startswith(g) for g in ("hello ", "hi ", "hey ")
    ):
        return "greeting"
    if any(w in msg for w in ["thank", "thx", "awesome", "great job", "cool", "nice"]) and len(msg) < 40:
        return "thanks"
    if any(w in msg for w in ["predict", "stability", "shelf life", "how long", "degrade", "degradation", "arrhenius"]):
        return "predict"
    if any(w in msg for w in ["alternative", "substitute", "replacement", "instead of", "similar drug"]):
        return "alternatives"
    if any(w in msg for w in ["side effect", "adverse", "reaction", "warning", "interaction"]):
        return "side_effects"
    if any(w in msg for w in ["dose", "dosage", "how much", "strength"]):
        return "dosage"
    if any(w in msg for w in ["store", "storage", "temperature", "humidity", "moisture", "refrigerat", "blister", "alu-alu", "hdpe", "packaging"]):
        return "storage"
    if any(w in msg for w in ["batch", "batches", "prediction history", "simulation", "report", "workspace", "dashboard", "database", "supabase", "sync"]):
        return "workspace"
    if any(w in msg for w in ["help", "what can you", "how do i", "guide", "who are you", "features"]):
        return "help"
    if any(w in msg for w in ["ph", "formulation", "excipient", "bcs", "dissolution", "ich", "tablet", "capsule", "monte carlo", "lstm", "xgboost"]):
        return "science"
    return "general"


async def _fetch_openfda_info(drug_name: str) -> Optional[dict]:
    try:
        q_drug = quote(drug_name.strip())
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f'https://api.fda.gov/drug/label.json?search=openfda.generic_name:"{q_drug}"&limit=1')
            if resp.status_code != 200:
                resp = await client.get(f'https://api.fda.gov/drug/label.json?search=openfda.brand_name:"{q_drug}"&limit=1')
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                if results:
                    label = results[0]
                    openfda = label.get("openfda", {})
                    return {
                        "brand_name": (openfda.get("brand_name") or [drug_name.title()])[0],
                        "generic_name": (openfda.get("generic_name") or [drug_name.title()])[0],
                        "pharm_class": ", ".join((openfda.get("pharm_class_epc") or openfda.get("pharm_class_moa") or [])[:2]),
                        "purpose": (label.get("purpose") or label.get("indications_and_usage") or ["N/A"])[0][:350],
                        "warnings": (label.get("warnings") or label.get("boxed_warning") or ["N/A"])[0][:300],
                        "dosage": (label.get("dosage_and_administration") or ["N/A"])[0][:350],
                        "storage": (label.get("storage_and_handling") or ["Store at controlled room temperature 20-25°C"])[0][:250],
                        "interactions": (label.get("drug_interactions") or ["N/A"])[0][:300],
                    }
    except Exception as e:
        logger.debug(f"OpenFDA fetch failed: {e}")
    return None


async def _fetch_alternatives(drug_name: str) -> List[str]:
    try:
        q_drug = quote(drug_name.strip())
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f'https://api.fda.gov/drug/label.json?search=openfda.generic_name:"{q_drug}"&limit=1')
            if resp.status_code == 200:
                results = resp.json().get("results", [])
                if results:
                    openfda = results[0].get("openfda", {})
                    pharm_class = openfda.get("pharm_class_epc", [])
                    if pharm_class:
                        q_cls = quote(pharm_class[0])
                        alt_resp = await client.get(
                            f'https://api.fda.gov/drug/label.json?search=openfda.pharm_class_epc:"{q_cls}"+AND+NOT+openfda.generic_name:"{q_drug}"&limit=5'
                        )
                        if alt_resp.status_code == 200:
                            names = []
                            for item in alt_resp.json().get("results", []):
                                gn = (item.get("openfda", {}).get("generic_name") or [""])[0]
                                bn = (item.get("openfda", {}).get("brand_name") or [""])[0]
                                if gn and gn.lower() not in [n.lower() for n in names]:
                                    names.append(f"{bn} ({gn})" if bn else gn)
                            return names
    except Exception as e:
        logger.debug(f"OpenFDA alternatives fetch failed: {e}")
    return []


def _try_safe_math(message: str) -> Optional[str]:
    cleaned = message.strip().rstrip("?=").strip()
    if not re.fullmatch(r"[\d\s+\-*/().]{3,60}", cleaned) or not any(op in cleaned for op in "+-*/"):
        return None
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.USub: operator.neg,
    }

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in ops:
            return ops[type(node.op)](_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in ops:
            return ops[type(node.op)](_eval(node.operand))
        raise ValueError("Unsupported expression")

    try:
        res = _eval(ast.parse(cleaned, mode="eval"))
        return f"**Calculation Result:** `{cleaned}` = **{round(res, 6) if isinstance(res, float) else res}**"
    except Exception:
        return None


async def _build_workspace_context(drug: Optional[str], intent: str, message: str) -> Dict[str, Any]:
    """Gather ML prediction, OpenFDA data, and live Supabase workspace telemetry."""
    context_lines: List[str] = []
    prediction_data: Optional[dict] = None
    fda_data: Optional[dict] = None
    alternatives: List[str] = []

    db = get_db()
    recent_batches = await db.batches.find({}).sort("created_at", -1).limit(5).to_list(5)
    recent_preds = await db.predictions.find({}).sort("created_at", -1).limit(3).to_list(3)

    if recent_batches:
        batch_summary = ", ".join(
            f"{b.get('batch_id')} ({b.get('drug_name')} {b.get('strength_mg')}mg, {b.get('status')}, stability={round((b.get('stability_score') or 0)*100)}%)"
            for b in recent_batches
        )
        context_lines.append(f"Workspace Batches ({len(recent_batches)}): {batch_summary}")
    if recent_preds:
        pred_summary = ", ".join(
            f"{(p.get('input_params') or {}).get('drug_name', 'Drug')}={p.get('shelf_life_months')}mo"
            for p in recent_preds
        )
        context_lines.append(f"Recent Predictions: {pred_summary}")

    twin = realtime_manager.twin_state
    context_lines.append(
        f"Digital Twin: {twin.get('drug_name') or 'Active'} {twin.get('dosage_form')} at "
        f"{twin.get('temperature_c')}°C, {twin.get('humidity_rh')}% RH, pH {twin.get('ph_level')}"
    )

    if drug:
        info = DRUG_INFO.get(drug)
        props = predictor.DRUG_DB.get(drug)
        if info:
            context_lines.append(f"Drug Profile ({drug.title()}): {info}")
        if props:
            context_lines.append(f"Physicochemical Props ({drug.title()}): {props}")

        if intent == "predict":
            temp_match = re.search(r"(\d+)\s*°?\s*[Cc]", message)
            temp = float(temp_match.group(1)) if temp_match else float(twin.get("temperature_c", 25.0))
            humid_match = re.search(r"(\d+)\s*%?\s*(?:rh|humidity)", message.lower())
            humidity = float(humid_match.group(1)) if humid_match else float(twin.get("humidity_rh", 60.0))
            ph_match = re.search(r"ph\s*(\d+\.?\d*)", message.lower())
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
                    f"ML Ensemble Prediction ({drug.title()} at {temp}°C/{humidity}%RH/pH {ph}): "
                    f"Shelf Life={prediction_data['shelf_life_months']} mo, Stability={round(prediction_data['stability_score']*100, 1)}%, "
                    f"Risk={round(prediction_data['degradation_risk']*100, 1)}%"
                )
            except Exception as exc:
                logger.warning(f"Predictor failed inside chat context: {exc}")

        if intent == "alternatives":
            alternatives = await _fetch_alternatives(drug)
            if alternatives:
                context_lines.append(f"OpenFDA Alternatives for {drug.title()}: {alternatives}")
        elif not info or intent in ("side_effects", "dosage", "info", "general", "storage"):
            fda_data = await _fetch_openfda_info(drug)
            if fda_data:
                context_lines.append(f"OpenFDA Label Data ({drug.title()}): {fda_data}")

    return {
        "context_block": "\n".join(context_lines),
        "prediction_data": prediction_data,
        "fda_data": fda_data,
        "alternatives": alternatives,
        "recent_batches": recent_batches,
        "recent_preds": recent_preds,
    }


def _smart_domain_answer(message: str, intent: str, drug: Optional[str], ctx: Dict[str, Any]) -> ChatResponse:
    """Comprehensive instant knowledge & workspace engine when Llama 3 is unavailable or busy."""
    math_ans = _try_safe_math(message)
    if math_ans:
        return ChatResponse(reply=math_ans, source="PharmaTwin Calculator", used_llama=False)

    if intent == "greeting":
        return ChatResponse(
            reply=(
                "Hello! 👋 I'm the **PharmaTwin AI Assistant**.\n\n"
                "Ask me anything — for example:\n"
                "• **Any Drug Profile or Alternatives** (e.g. *'Tell me about Ibuprofen'*, *'Side effects of Losartan'*)\n"
                "• **AI Shelf-Life Prediction** (e.g. *'Predict stability of Aspirin at 40°C and 75% RH'*)\n"
                "• **Formulation & Packaging Science** (e.g. *'Explain ICH Q1A'*, *'Arrhenius kinetics'*, *'Alu-Alu vs Blister'*)\n"
                "• **Your Live Workspace** (e.g. *'Summarize my batches and predictions'*)"
            ),
            source="PharmaTwin AI Engine",
            used_llama=False,
        )

    if intent == "thanks":
        return ChatResponse(
            reply="You're welcome! Let me know if you want to test another formulation, run a prediction, or inspect any medication.",
            source="PharmaTwin AI Engine",
            used_llama=False,
        )

    if intent == "help":
        return ChatResponse(
            reply=(
                "**PharmaTwin AI Capabilities:**\n\n"
                "1. **Drug Profiles & OpenFDA Lookup** — Drug class, dosing, side effects, interactions, storage, and therapeutic alternatives.\n"
                "2. **ML Stability Predictions** — Predicts shelf life (with 95% CI) for any temperature, %RH, pH, and packaging.\n"
                "3. **Real-Time Workspace Telemetry** — Reads your synced Supabase batches, predictions, and Digital Twin parameters.\n"
                "4. **ICH Q1A / Formulation Science** — Answers questions on Arrhenius kinetics, BCS classes, dissolution, and excipient stability."
            ),
            source="PharmaTwin AI Engine",
            used_llama=False,
        )

    if drug:
        info = DRUG_INFO.get(drug, {})
        fda = ctx.get("fda_data") or {}
        if intent == "predict" and ctx.get("prediction_data"):
            r = ctx["prediction_data"]
            return ChatResponse(
                reply=(
                    f"🔬 **Stability Prediction for {drug.title()}**\n\n"
                    f"• **Predicted Shelf Life:** {r['shelf_life_months']:.1f} months ({r['shelf_life_lower']:.1f} – {r['shelf_life_upper']:.1f} mo, 95% CI)\n"
                    f"• **Stability Index:** {r['stability_score']*100:.1f}%\n"
                    f"• **Degradation Risk:** {r['degradation_risk']*100:.1f}%\n"
                    f"• **Model Confidence:** {r['confidence']*100:.1f}%\n\n"
                    f"💡 {r['explanation']}"
                ),
                data=r,
                source="PharmaTwin AI Ensemble",
                used_llama=False,
            )
        if intent == "alternatives" and ctx.get("alternatives"):
            alt_list = "\n".join(f"• {a}" for a in ctx["alternatives"])
            return ChatResponse(
                reply=f"💊 **Therapeutic Alternatives for {drug.title()}** (OpenFDA Same Class):\n\n{alt_list}\n\n⚕️ *Consult a licensed physician or pharmacist before switching therapy.*",
                source="OpenFDA (U.S. FDA)",
                used_llama=False,
            )
        if info or fda:
            cls_name = info.get("class") or fda.get("pharm_class") or "Pharmaceutical Compound"
            uses = info.get("uses") or fda.get("purpose") or "Consult official prescribing monograph"
            doses = info.get("common_doses") or fda.get("dosage") or "Standard clinical dosing per monograph"
            side = info.get("side_effects") or fda.get("warnings") or "Monitor patient-specific warnings"
            store = info.get("storage") or fda.get("storage") or "Store at controlled room temperature (20–25°C)."
            reply = (
                f"💊 **{drug.title()} — Pharmaceutical Summary**\n\n"
                f"• **Class:** {cls_name}\n"
                f"• **Primary Uses:** {uses}\n"
                f"• **Dosage:** {doses}\n"
                f"• **Warnings / Side Effects:** {side}\n"
                f"• **Storage & Stability:** {store}"
            )
            if info.get("bcs_class"):
                reply += f"\n• **BCS Class:** {info['bcs_class']} | **Half-Life:** {info.get('half_life', 'N/A')}"
            return ChatResponse(
                reply=reply,
                source="PharmaTwin DB + OpenFDA" if fda else "PharmaTwin Drug DB",
                used_llama=False,
            )

    if intent == "workspace":
        batches = ctx.get("recent_batches") or []
        preds = ctx.get("recent_preds") or []
        twin = realtime_manager.twin_state
        b_lines = "\n".join(
            f"• `{b.get('batch_id')}` — {b.get('drug_name')} {b.get('strength_mg')}mg ({str(b.get('status', 'active')).upper()}, Stability {round((b.get('stability_score') or 0)*100)}%)"
            for b in batches
        ) or "• No formulation batches created yet."
        p_lines = "\n".join(
            f"• **{(p.get('input_params') or {}).get('drug_name', 'Drug')}**: {float(p.get('shelf_life_months') or 0):.1f} mo shelf life ({float(p.get('stability_score') or 0)*100:.0f}% stability)"
            for p in preds
        ) or "• No AI predictions run yet."
        return ChatResponse(
            reply=(
                f"📊 **Live Workspace Telemetry (Supabase Synced)**\n\n"
                f"**Recent Batches:**\n{b_lines}\n\n"
                f"**Recent Predictions:**\n{p_lines}\n\n"
                f"**Digital Twin State:** {twin.get('temperature_c')}°C, {twin.get('humidity_rh')}% RH, pH {twin.get('ph_level')}"
            ),
            source="PharmaTwin Live Telemetry",
            used_llama=False,
        )

    msg = message.lower()
    if any(k in msg for k in ["ich", "q1a", "zone"]):
        return ChatResponse(
            reply=(
                "📘 **ICH Q1A(R2) Stability Guidelines Summary**\n\n"
                "• **Long-Term (Zone I / II):** 25°C ± 2°C / 60% RH ± 5% RH (12+ months)\n"
                "• **Zone IVa / IVb (Hot & Humid):** 30°C / 65% RH or 30°C / 75% RH\n"
                "• **Intermediate:** 30°C ± 2°C / 65% RH ± 5% RH\n"
                "• **Accelerated Stress:** 40°C ± 2°C / 75% RH ± 5% RH (6 months)\n\n"
                "Significant change is typically defined as a ≥5% potency loss or failure to meet dissolution/appearance specs."
            ),
            source="ICH Q1A Knowledge Engine",
            used_llama=False,
        )
    if any(k in msg for k in ["arrhenius", "kinetics", "temperature", "activation energy", "heat"]):
        return ChatResponse(
            reply=(
                "⚗️ **Arrhenius Degradation Kinetics in Pharma**\n\n"
                "Reaction rate constant follows `k = A · exp(-Ea / (R · T))` where `Ea` is activation energy (typically 50–100 kJ/mol for oral solids) and `T` is temperature in Kelvin.\n\n"
                "• **Rule of Thumb (Q10 ≈ 2–3):** Every +10°C rise increases chemical degradation rate roughly **2× to 3×**.\n"
                "• In PharmaTwin's Digital Twin & Monte Carlo engine, elevated temperature accelerates zero/first-order potency decay exponentially."
            ),
            source="Arrhenius Kinetics Engine",
            used_llama=False,
        )
    if any(k in msg for k in ["packaging", "blister", "alu", "hdpe", "humidity", "moisture", "hydrolysis"]):
        return ChatResponse(
            reply=(
                "📦 **Moisture Barrier Packaging Comparison**\n\n"
                "• **Alu-Alu Cold-Form Blister:** ~0% MVTR (Moisture Vapor Transmission Rate) — best for hygroscopic/hydrolysis-prone APIs like Aspirin, Amoxicillin, Atorvastatin.\n"
                "• **PVDC-Coated PVC Blister:** Moderate barrier; suitable for Zone II stability.\n"
                "• **HDPE Bottle + Silica Gel Desiccant:** Effective multi-dose moisture protection when cap torque & desiccant sizing are maintained.\n"
                "• **Standard PVC Blister:** Low moisture barrier; only suited to stable Zone I/II compounds."
            ),
            source="Packaging Science Engine",
            used_llama=False,
        )
    if any(k in msg for k in ["bcs", "solubility", "permeability", "dissolution", "excipient", "ph", "formulation", "tablet", "capsule"]):
        return ChatResponse(
            reply=(
                "🧪 **Oral Solid Formulation, BCS & Dissolution Guide**\n\n"
                "• **BCS Classes:** Class I (High Sol / High Perm), Class II (Low Sol — e.g. Ibuprofen, Atorvastatin; requires micronization/surfactants), Class III (Low Perm — e.g. Metformin), Class IV (Low/Low — e.g. Ciprofloxacin).\n"
                "• **pH Microenvironment:** Weak acids (Ibuprofen, Aspirin) dissolve faster at higher pH, while weak bases dissolve faster in acidic media; pH extremes catalyze ester/amide hydrolysis.\n"
                "• **Key Excipients:** Microcrystalline cellulose (binder/filler), Croscarmellose sodium (superdisintegrant), Magnesium stearate (<1% lubricant to avoid hydrophobic film delay)."
            ),
            source="Formulation Knowledge Engine",
            used_llama=False,
        )
    if any(k in msg for k in ["monte carlo", "lstm", "xgboost", "bayesian", "gru", "autoencoder", "model", "ai", "digital twin"]):
        return ChatResponse(
            reply=(
                "🧠 **PharmaTwin AI Architecture**\n\n"
                "• **Stability Ensemble:** Combines **LSTM**, **XGBoost**, **Bayesian Neural Network** (95% confidence bounds), **GRU**, and **Autoencoder** anomaly scoring with Arrhenius degradation physics.\n"
                "• **Monte Carlo Engine:** Samples normal temperature & humidity fluctuations across up to 20,000 iterations to compute P5 / P50 / P95 shelf-life distributions.\n"
                "• **3D Digital Twin:** Streams temperature, humidity, pH, and time state over WebSockets between Web and Android App in real time."
            ),
            source="PharmaTwin Architecture Guide",
            used_llama=False,
        )

    # General fallback for ANY open-ended question
    batches_count = len(ctx.get("recent_batches") or [])
    return ChatResponse(
        reply=(
            f"📌 **Response to:** *\"{message}\"*\n\n"
            f"Here is what I checked across PharmaTwin's live engines:\n"
            f"• **Domain Match:** If this relates to a specific API, formulation stability, ICH zone, packaging, or dosage rule, include the drug name or parameter (e.g. `Ibuprofen at 40°C / 75% RH`) for an instant ML + OpenFDA breakdown.\n"
            f"• **Live Workspace:** Your Supabase workspace currently tracks **{batches_count} recent batches** synced in real time with the Android App.\n"
            f"• **Llama 3 LLM Note:** Local `llama3:latest` is currently warming/busy (>75s on CPU); sending your message again shortly will route through the warmed Llama 3 model automatically."
        ),
        source="PharmaTwin AI Engine",
        used_llama=False,
    )


@router.get("/status")
async def chat_status():
    """Return Llama 3 / Ollama AI availability and active model info."""
    return await llama_service.check_status()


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

    # Instant deterministic response for greetings/math/exact workspace summary, otherwise run Llama 3 first
    llama_result = None
    if intent not in ("greeting", "thanks", "help") and not _try_safe_math(message):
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
        response_obj = _smart_domain_answer(message, intent, drug, ctx)

    assistant_msg_doc = {
        "role": "assistant",
        "content": response_obj.reply,
        "source": response_obj.source,
        "model": response_obj.model,
        "used_llama": response_obj.used_llama,
        "data": response_obj.data,
        "client": "backend",
        "user_id": current_user.id,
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
