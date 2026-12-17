from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import asyncio
import json
import logging
import socket

from app.core.config import settings
from app.core.database import connect_db, close_db
from app.api.v1.router import api_router
from app.core.firebase import initialize_firebase

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class _LanDiscoveryProtocol(asyncio.DatagramProtocol):
    """Responds to UDP LAN discovery probes from mobile devices on the same Wi-Fi/hotspot."""

    def __init__(self):
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        try:
            msg = data.decode("utf-8", errors="ignore").strip()
            if msg.startswith("PHARMATWIN_DISCOVER") and self.transport:
                reply = json.dumps({"service": "PharmaTwin AI", "port": 8000, "api_prefix": "/api/v1"}).encode("utf-8")
                self.transport.sendto(reply, addr)
        except Exception:
            pass


def _get_lan_ipv4_addresses():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.add(ip)
    except Exception:
        pass
    return sorted(ips)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    logger.info("🚀 PharmaTwin AI Backend starting up...")

    # Initialize Firebase Admin
    initialize_firebase()

    # Connect to DB (Supabase -> MongoDB -> LocalDB)
    await connect_db()

    # Start LAN UDP discovery responder on port 8001 for same-network mobile devices
    udp_transport = None
    try:
        loop = asyncio.get_running_loop()
        udp_transport, _ = await loop.create_datagram_endpoint(
            _LanDiscoveryProtocol,
            local_addr=("0.0.0.0", 8001),
            allow_broadcast=True,
        )
        logger.info("📡 LAN Discovery UDP responder listening on 0.0.0.0:8001")
    except Exception as exc:
        logger.warning(f"LAN UDP discovery skipped: {exc}")

    lan_ips = _get_lan_ipv4_addresses()
    for ip in lan_ips:
        logger.info(f"🌐 Same-network URL: http://{ip}:8000/web/login.html (API: http://{ip}:8000/api/v1)")

    from app.services.llama_service import llama_service
    warmup_task = asyncio.create_task(llama_service.warm_up())

    logger.info("🧬 PharmaTwin AI is ready!")

    yield

    if not warmup_task.done():
        warmup_task.cancel()
    if udp_transport:
        udp_transport.close()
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


@app.get("/network-info")
async def network_info():
    lan_ips = _get_lan_ipv4_addresses()
    return {
        "port": 8000,
        "discovery_udp_port": 8001,
        "lan_ips": lan_ips,
        "web_urls": [f"http://{ip}:8000/web/login.html" for ip in lan_ips],
        "api_urls": [f"http://{ip}:8000/api/v1" for ip in lan_ips],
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
