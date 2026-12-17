"""Simulations API - Monte Carlo & Environmental with Real-Time Sync."""
from datetime import datetime
from typing import Optional

import numpy as np
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.v1.auth import get_workspace_user
from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.models.models import User

router = APIRouter()


class SimulationRequest(BaseModel):
    batch_id: Optional[str] = None
    drug_name: str = "Ibuprofen"
    temperature_c: float = 25.0
    temp_std: float = 2.0
    humidity_rh: float = 60.0
    humid_std: float = 5.0
    time_months: int = 24
    n_monte_carlo: int = 1000
    simulation_type: str = "Monte Carlo"


@router.post("/run")
async def run_simulation(
    request: SimulationRequest,
    current_user: User = Depends(get_workspace_user),
):
    rng = np.random.default_rng(42)
    n_sims = max(50, min(request.n_monte_carlo, 20000))

    temps = rng.normal(request.temperature_c, max(0.05, request.temp_std), n_sims)
    humids = rng.normal(request.humidity_rh, max(0.1, request.humid_std), n_sims)

    Ea = 80_000
    R = 8.314
    T_ref = 298.15
    arr_factors = np.exp(Ea / R * (1 / T_ref - 1 / (temps + 273.15)))
    humidity_factors = 1 + (humids - 40) * 0.003
    rates = 0.012 * arr_factors * np.maximum(0.2, humidity_factors)
    shelf_lives = np.clip(-np.log(0.90) / rates * 12, 4.0, 48.0)

    percentiles = np.percentile(shelf_lives, [5, 25, 50, 75, 95])
    counts, bin_edges = np.histogram(shelf_lives, bins=20, range=(6.0, 36.0))

    result = {
        "drug_name": request.drug_name,
        "simulation_type": request.simulation_type,
        "n_simulations": n_sims,
        "temperature_c": request.temperature_c,
        "temp_std": request.temp_std,
        "humidity_rh": request.humidity_rh,
        "humid_std": request.humid_std,
        "mean_shelf_life": round(float(np.mean(shelf_lives)), 2),
        "std_shelf_life": round(float(np.std(shelf_lives)), 2),
        "percentile_5": round(float(percentiles[0]), 2),
        "percentile_25": round(float(percentiles[1]), 2),
        "percentile_50": round(float(percentiles[2]), 2),
        "percentile_75": round(float(percentiles[3]), 2),
        "percentile_95": round(float(percentiles[4]), 2),
        "histogram": {
            "bins": [round(float(x), 2) for x in bin_edges[:-1]],
            "counts": [int(c) for c in counts],
        },
        "risk_probability": round(float(np.mean(shelf_lives < 12)), 4),
        "success_probability": round(float(np.mean(shelf_lives >= 18)), 4),
        "created_at": datetime.utcnow().isoformat(),
    }

    db = get_db()
    await db.simulations.insert_one({**result, "user_id": current_user.id})
    realtime_manager.last_simulation = result
    await realtime_manager.broadcast_event("simulation_completed", result, source="api")

    return result


@router.get("/history")
async def get_simulation_history(
    limit: int = 25,
    current_user: User = Depends(get_workspace_user),
):
    """Return persisted Monte Carlo simulations sorted newest first."""
    db = get_db()
    rows = await db.simulations.find({}).sort("created_at", -1).limit(limit).to_list(limit)
    return [
        {
            "id": str(r.get("_id", "")),
            "drug_name": r.get("drug_name", "Formulation"),
            "simulation_type": r.get("simulation_type", "Monte Carlo"),
            "n_simulations": int(r.get("n_simulations") or 0),
            "temperature_c": float(r.get("temperature_c") or 25.0),
            "humidity_rh": float(r.get("humidity_rh") or 60.0),
            "mean_shelf_life": float(r.get("mean_shelf_life") or 0.0),
            "std_shelf_life": float(r.get("std_shelf_life") or 0.0),
            "percentile_5": float(r.get("percentile_5") or 0.0),
            "percentile_50": float(r.get("percentile_50") or 0.0),
            "percentile_95": float(r.get("percentile_95") or 0.0),
            "risk_probability": float(r.get("risk_probability") or 0.0),
            "success_probability": float(r.get("success_probability") or 0.0),
            "created_at": r.get("created_at").isoformat()
            if isinstance(r.get("created_at"), datetime)
            else str(r.get("created_at", "")),
        }
        for r in rows
    ]


@router.post("/environmental")
async def run_environmental_simulation(
    request: SimulationRequest,
    current_user: User = Depends(get_workspace_user),
):
    months = list(range(0, request.time_months + 1))
    Ea = 80_000
    R = 8.314
    T_ref = 298.15
    arr = np.exp(Ea / R * (1 / T_ref - 1 / (request.temperature_c + 273.15)))
    humidity_f = 1 + (request.humidity_rh - 40) * 0.003
    rate = 0.012 * arr * max(0.2, humidity_f)

    stability = [float(np.exp(-rate * m)) for m in months]

    return {
        "months": months,
        "stability_profile": stability,
        "degradation_rate": float(rate),
        "arrhenius_factor": float(arr),
    }
