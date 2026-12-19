from typing import List
from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # App
    APP_NAME: str = "PharmaTwin AI"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # MongoDB (optional; must be supplied via environment variable)
    MONGODB_URL: str = ""
    MONGODB_DB_NAME: str = "pharmatwin_db"

    # Supabase
    SUPABASE_URL: str = ""
    SUPABASE_PUBLISHABLE_KEY: str = ""
    SUPABASE_SECRET_KEY: str = ""

    # Firebase
    FIREBASE_CREDENTIALS_PATH: str = "firebase-credentials.json"
    FIREBASE_PROJECT_ID: str = "pharmatwin-cd4eb"

    # CORS (explicit trusted origins; no wildcard with allow_credentials=True)
    ALLOWED_ORIGINS: List[str] = [
        "http://localhost",
        "http://localhost:3000",
        "http://localhost:5000",
        "http://localhost:5001",
        "http://localhost:8000",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5000",
        "http://127.0.0.1:5001",
        "http://127.0.0.1:8000",
        "http://10.0.2.2",
        "http://10.0.2.2:8000",
    ]

    # ML Models
    MODEL_CACHE_DIR: str = "./ml/saved_models"

    # Llama / Ollama AI
    OLLAMA_BASE_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "llama3:latest"
    LLAMA_TIMEOUT_SECONDS: float = 90.0

    # Storage
    UPLOAD_DIR: str = "./uploads"
    REPORT_DIR: str = "./reports"

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str) -> str:
        val = (v or "").strip()
        insecure_placeholders = {
            "",
            "your-super-secret-key-change-in-production",
            "changeme",
            "secret",
        }
        if val in insecure_placeholders or len(val) < 32:
            raise ValueError(
                "SECRET_KEY must be set in environment/.env and be at least 32 characters long."
            )
        return val

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()
