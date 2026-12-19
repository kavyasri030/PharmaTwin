import firebase_admin
from firebase_admin import credentials, auth
import logging
import os
import json

logger = logging.getLogger(__name__)
_firebase_initialized = False
_has_credentials = False


def initialize_firebase():
    global _firebase_initialized, _has_credentials
    if _firebase_initialized:
        return

    try:
        # Check for credentials JSON in environment variable first
        cred_json = os.getenv("FIREBASE_CREDENTIALS_JSON")
        cred_path = os.getenv("FIREBASE_CREDENTIALS_PATH", "firebase-credentials.json")

        if cred_json:
            cred_dict = json.loads(cred_json)
            cred = credentials.Certificate(cred_dict)
            firebase_admin.initialize_app(cred)
            _has_credentials = True
            logger.info("Firebase Admin SDK initialized with JSON env variable")
        elif os.path.exists(cred_path):
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)
            _has_credentials = True
            logger.info("Firebase Admin SDK initialized with credentials file")
        else:
            logger.warning("No Firebase credentials found. Firebase ID token verification is disabled (fail-closed).")
            _has_credentials = False

        _firebase_initialized = True
    except Exception as e:
        logger.warning(f"Firebase init failed: {e}. Firebase ID token verification is disabled (fail-closed).")
        _has_credentials = False
        _firebase_initialized = True


def verify_firebase_token(id_token: str) -> dict:
    """Verify Firebase ID token strictly via Firebase Admin SDK (fail closed)."""
    if not id_token or not isinstance(id_token, str):
        raise ValueError("Missing Firebase ID token")

    if not _has_credentials:
        raise ValueError("Firebase Admin SDK is not initialized; cannot verify token")

    try:
        decoded = auth.verify_id_token(id_token, check_revoked=True)
        return {
            "uid": decoded["uid"],
            "email": decoded.get("email", ""),
            "name": decoded.get("name", ""),
            "email_verified": decoded.get("email_verified", False),
        }
    except Exception as e:
        logger.warning(f"Firebase token verification rejected: {e}")
        raise ValueError("Invalid or expired Firebase ID token") from e
