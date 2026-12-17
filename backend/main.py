from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import logging

from app.core.config import settings
from app.core.database import connect_db, close_db
from app.api.v1.router import api_router
from app.core.firebase import initialize_firebase

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    logger.info("🚀 PharmaTwin AI Backend starting up...")

    # Initialize Firebase Admin
    initialize_firebase()

    # Connect to MongoDB
    await connect_db()

    logger.info("✅ MongoDB connected")
    logger.info("✅ Firebase Admin SDK initialized")
    logger.info("🧬 PharmaTwin AI is ready!")

    yield

    await close_db()
    logger.info("🛑 PharmaTwin AI shutting down...")


app = FastAPI(
    title="PharmaTwin AI API",
    description="Advanced AI-Powered Pharmaceutical Digital Twin Platform",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from fastapi.staticfiles import StaticFiles
import os

# Mount Website static files if present
website_path = os.path.join(os.path.dirname(__file__), "..", "website")
if not os.path.exists(website_path):
    website_path = os.path.join(os.path.dirname(__file__), "website")


@app.middleware("http")
async def add_web_no_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/web"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


if os.path.exists(website_path):
    app.mount("/web", StaticFiles(directory=website_path, html=True), name="website")

# Include API router
app.include_router(api_router, prefix="/api/v1")


@app.get("/")
async def root():
    return {
        "service": "PharmaTwin AI API",
        "version": "1.0.0",
        "status": "operational",
        "docs": "/docs",
    }


@app.get("/health")
async def health_check():
    from app.core.database import get_db_mode
    from app.core.realtime import realtime_manager
    from app.services.llama_service import llama_service

    llama_status = await llama_service.check_status()
    return {
        "status": "healthy",
        "ai_models": "loaded",
        "llama": llama_status,
        "database": get_db_mode(),
        "connected_clients": realtime_manager.client_counts,
    }
