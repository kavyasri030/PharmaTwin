from datetime import datetime, timedelta
from typing import Optional
import hashlib
import hmac
import logging
import secrets

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr
import jwt

from app.core.config import settings
from app.core.database import get_db
from app.core.firebase import verify_firebase_token
from app.models.models import User, UserRole

router = APIRouter()
security = HTTPBearer()
logger = logging.getLogger(__name__)


# ─── Schemas ───────────────────────────────────────────────────────────────

class FirebaseLoginRequest(BaseModel):
    id_token: str


class RegisterRequest(BaseModel):
    firebase_uid: str
    email: EmailStr
    name: str
    role: str = "researcher"
    id_token: str
    password: Optional[str] = None


class EmailLoginRequest(BaseModel):
    email: EmailStr
    password: str


class EmailRegisterRequest(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: str = "researcher"


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    role: str
    user_id: str
    name: str
    email: str = ""


class RefreshRequest(BaseModel):
    refresh_token: str


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    role: str
    is_active: bool
    created_at: Optional[datetime] = None
    organization: Optional[str] = None


# ─── Password & JWT helpers ────────────────────────────────────────────────

def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
    return f"{salt}${digest}"


def _verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected = stored_hash.split("$", 1)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()
        return hmac.compare_digest(digest, expected)
    except Exception:
        return False


def create_access_token(user_id: str, email: str, role: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "type": "access",
        "exp": datetime.utcnow() + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_refresh_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "type": "refresh",
        "exp": datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> User:
    token = credentials.credentials
    db = get_db()

    # Strategy 1: Decode our own JWT first
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id = payload.get("sub")
        if user_id and ObjectId.is_valid(user_id):
            doc = await db.users.find_one({"_id": ObjectId(user_id)})
            if doc and doc.get("is_active", True):
                return User(doc)
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
        pass

    # Strategy 2: Verify as a raw Firebase ID token
    try:
        decoded = verify_firebase_token(token)
        firebase_uid = decoded["uid"]
        email = (decoded.get("email") or "").lower()
        name = decoded.get("name", email.split("@")[0] if email else "User")

        user_doc = await db.users.find_one({"firebase_uid": firebase_uid})
        if not user_doc and email:
            user_doc = await db.users.find_one({"email": email})
        if not user_doc:
            new_user = {
                "firebase_uid": firebase_uid,
                "email": email,
                "name": name,
                "role": UserRole.RESEARCHER,
                "is_active": True,
                "created_at": datetime.utcnow(),
                "last_login": datetime.utcnow(),
            }
            result = await db.users.insert_one(new_user)
            new_user["_id"] = result.inserted_id
            user_doc = new_user
        else:
            await db.users.update_one(
                {"_id": user_doc["_id"]},
                {"$set": {"firebase_uid": firebase_uid, "last_login": datetime.utcnow()}},
            )

        return User(user_doc)
    except Exception as e:
        logger.warning(f"Token verification failed: {e}")

    raise HTTPException(status_code=401, detail="Not authenticated")


async def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


# Keep name alias so routes require authenticated login
async def get_workspace_user(current_user: User = Depends(get_current_user)) -> User:
    return current_user


# ─── Endpoints ──────────────────────────────────────────────────────────────

@router.post("/email-register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def email_register(request: EmailRegisterRequest):
    """Register a new user with email and password (shared across Web & Mobile App)."""
    email = request.email.strip().lower()
    name = request.name.strip()
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Full name must be at least 2 characters.")
    if len(request.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")

    db = get_db()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    requested_role = (request.role or "researcher").strip().lower()
    if requested_role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role cannot be self-assigned during public registration.",
        )

    role_map = {
        "researcher": UserRole.RESEARCHER,
        "analyst": "analyst",
        "user": UserRole.USER,
    }
    resolved_role = role_map.get(requested_role, UserRole.RESEARCHER)

    auth_user_id = None
    create_auth_fn = getattr(db, "create_auth_user", None)
    if callable(create_auth_fn):
        auth_user_id = await create_auth_fn(email, request.password, name, resolved_role)

    new_user = {
        "firebase_uid": "",
        "email": email,
        "name": name,
        "password_hash": _hash_password(request.password),
        "role": resolved_role,
        "is_active": True,
        "created_at": datetime.utcnow(),
        "last_login": datetime.utcnow(),
    }
    if auth_user_id:
        new_user["auth_user_id"] = auth_user_id

    result = await db.users.insert_one(new_user)
    new_user["_id"] = result.inserted_id

    user = User(new_user)
    return TokenResponse(
        access_token=create_access_token(str(user.id), user.email, user.role),
        refresh_token=create_refresh_token(str(user.id)),
        role=user.role,
        user_id=str(user.id),
        name=user.name,
        email=user.email,
    )


@router.post("/email-login", response_model=TokenResponse)
async def email_login(request: EmailLoginRequest):
    """Sign in with email and password (shared across Web & Mobile App)."""
    email = request.email.strip().lower()
    db = get_db()
    user_doc = await db.users.find_one({"email": email})

    verified = False
    if user_doc and user_doc.get("password_hash"):
        verified = _verify_password(request.password, user_doc["password_hash"])

    verify_auth_fn = getattr(db, "verify_auth_password", None)
    if not verified and callable(verify_auth_fn):
        supa_auth = await verify_auth_fn(email, request.password)
        if supa_auth and supa_auth.get("user"):
            verified = True
            supa_user = supa_auth["user"]
            if not user_doc:
                meta_name = (supa_user.get("user_metadata") or {}).get("name") or email.split("@")[0]
                app_role = (supa_user.get("app_metadata") or {}).get("role") or UserRole.RESEARCHER
                user_doc = {
                    "auth_user_id": supa_user.get("id"),
                    "firebase_uid": "",
                    "email": email,
                    "name": meta_name,
                    "password_hash": _hash_password(request.password),
                    "role": app_role,
                    "is_active": True,
                    "created_at": datetime.utcnow(),
                    "last_login": datetime.utcnow(),
                }
                res = await db.users.insert_one(user_doc)
                user_doc["_id"] = res.inserted_id
            elif not user_doc.get("password_hash"):
                await db.users.update_one(
                    {"_id": user_doc["_id"]},
                    {"$set": {"password_hash": _hash_password(request.password), "auth_user_id": supa_user.get("id")}},
                )

    if not user_doc or not verified:
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    if not user_doc.get("is_active", True):
        raise HTTPException(status_code=403, detail="Account is disabled.")

    await db.users.update_one(
        {"_id": user_doc["_id"]},
        {"$set": {"last_login": datetime.utcnow()}},
    )

    user = User(user_doc)
    return TokenResponse(
        access_token=create_access_token(str(user.id), user.email, user.role),
        refresh_token=create_refresh_token(str(user.id)),
        role=user.role,
        user_id=str(user.id),
        name=user.name,
        email=user.email,
    )


@router.post("/login", response_model=TokenResponse)
async def login(request: FirebaseLoginRequest):
    """Exchange Firebase ID token for JWT."""
    try:
        decoded = verify_firebase_token(request.id_token)
        firebase_uid = decoded["uid"]
        email = (decoded.get("email") or "").lower()
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired Firebase token")

    db = get_db()
    user_doc = await db.users.find_one({"firebase_uid": firebase_uid})
    if not user_doc and email:
        user_doc = await db.users.find_one({"email": email})

    if not user_doc:
        new_user = {
            "firebase_uid": firebase_uid,
            "email": email,
            "name": decoded.get("name", email.split("@")[0] if email else "User"),
            "role": UserRole.RESEARCHER,
            "is_active": True,
            "created_at": datetime.utcnow(),
            "last_login": datetime.utcnow(),
        }
        result = await db.users.insert_one(new_user)
        new_user["_id"] = result.inserted_id
        user_doc = new_user
    else:
        await db.users.update_one(
            {"_id": user_doc["_id"]},
            {"$set": {"firebase_uid": firebase_uid, "last_login": datetime.utcnow()}},
        )

    user = User(user_doc)
    return TokenResponse(
        access_token=create_access_token(str(user.id), user.email, user.role),
        refresh_token=create_refresh_token(str(user.id)),
        role=user.role,
        user_id=str(user.id),
        name=user.name,
        email=user.email,
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(request: RegisterRequest):
    """Register a new user from Firebase."""
    try:
        verify_firebase_token(request.id_token)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired Firebase token")

    email = request.email.strip().lower()
    db = get_db()
    existing = await db.users.find_one({"email": email})
    if existing:
        raise HTTPException(status_code=409, detail="User already exists")

    requested_role = (request.role or "researcher").strip().lower()
    if requested_role == UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role cannot be self-assigned during public registration.",
        )

    role_map = {
        "researcher": UserRole.RESEARCHER,
        "analyst": "analyst",
        "user": UserRole.USER,
    }

    new_user = {
        "firebase_uid": request.firebase_uid,
        "email": email,
        "name": request.name.strip(),
        "role": role_map.get(requested_role, UserRole.RESEARCHER),
        "is_active": True,
        "created_at": datetime.utcnow(),
    }
    if request.password:
        new_user["password_hash"] = _hash_password(request.password)

    result = await db.users.insert_one(new_user)
    return {"message": "User registered successfully", "user_id": str(result.inserted_id)}


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(request: RefreshRequest):
    """Refresh access token."""
    try:
        payload = jwt.decode(
            request.refresh_token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
        )
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=401, detail="Invalid refresh token")
        user_id = payload.get("sub")
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Refresh token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    db = get_db()
    if not user_id or not ObjectId.is_valid(user_id):
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    doc = await db.users.find_one({"_id": ObjectId(user_id)})
    if not doc:
        raise HTTPException(status_code=401, detail="User not found")

    user = User(doc)
    return TokenResponse(
        access_token=create_access_token(str(user.id), user.email, user.role),
        refresh_token=create_refresh_token(str(user.id)),
        role=user.role,
        user_id=str(user.id),
        name=user.name,
        email=user.email,
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    """Get current user profile."""
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        name=current_user.name,
        role=current_user.role,
        is_active=current_user.is_active,
        created_at=current_user.created_at,
        organization=current_user.organization,
    )


@router.post("/forgot-password")
async def forgot_password(email: EmailStr):
    """Send password reset email (handled by Firebase on client)."""
    return {"message": "If this email exists, a reset link has been sent."}
