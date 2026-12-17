from fastapi import APIRouter
from app.api.v1 import (
    auth,
    predictions,
    batches,
    simulations,
    reports,
    dashboard,
    admin,
    alternatives,
    chat,
    sync,
)
from app.core.database import get_db_mode
from app.core.realtime import realtime_manager
from app.services.llama_service import llama_service

api_router = APIRouter()

api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(predictions.router, prefix="/predictions", tags=["AI Predictions"])
api_router.include_router(alternatives.router, prefix="/alternatives", tags=["Drug Alternatives"])
api_router.include_router(chat.router, prefix="/chat", tags=["AI Chat Assistant"])
api_router.include_router(batches.router, prefix="/batches", tags=["Batch Management"])
api_router.include_router(simulations.router, prefix="/simulations", tags=["Simulations"])
api_router.include_router(reports.router, prefix="/reports", tags=["Reports"])
api_router.include_router(dashboard.router, prefix="/dashboard", tags=["Dashboard"])
api_router.include_router(admin.router, prefix="/admin", tags=["Admin"])
api_router.include_router(sync.router, tags=["Real-Time Sync"])


@api_router.get("/health", tags=["Health"])
async def api_health():
    llama_status = await llama_service.check_status()
    return {
        "status": "healthy",
        "ai_models": "loaded",
        "llama": llama_status,
        "database": get_db_mode(),
        "connected_clients": realtime_manager.client_counts,
    }
