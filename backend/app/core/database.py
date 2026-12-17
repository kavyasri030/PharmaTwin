"""Database connection layer with automatic local JSON-persisted fallback (no seed data)."""
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
import asyncio
import copy
import json
import logging
import re

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient

from app.core.config import settings
from app.core.supabase_db import SupabaseDatabase

logger = logging.getLogger(__name__)

client: Optional[AsyncIOMotorClient] = None
db: Any = None
db_mode: str = "disconnected"


class _InsertOneResult:
    def __init__(self, inserted_id: ObjectId):
        self.inserted_id = inserted_id


class _UpdateResult:
    def __init__(self, matched_count: int, modified_count: int):
        self.matched_count = matched_count
        self.modified_count = modified_count


class _DeleteResult:
    def __init__(self, deleted_count: int):
        self.deleted_count = deleted_count


def _serialize_value(val: Any) -> Any:
    if isinstance(val, ObjectId):
        return {"$oid": str(val)}
    if isinstance(val, datetime):
        return {"$date": val.isoformat()}
    if isinstance(val, dict):
        return {k: _serialize_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_serialize_value(v) for v in val]
    return val


def _deserialize_value(val: Any) -> Any:
    if isinstance(val, dict):
        if set(val.keys()) == {"$oid"}:
            return ObjectId(val["$oid"])
        if set(val.keys()) == {"$date"}:
            return datetime.fromisoformat(val["$date"])
        return {k: _deserialize_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_deserialize_value(v) for v in val]
    return val


def _matches_filter(doc: dict, query: Optional[dict]) -> bool:
    if not query:
        return True
    for key, condition in query.items():
        if key == "$or":
            if not any(_matches_filter(doc, sub) for sub in condition):
                return False
            continue
        doc_val = doc.get(key)
        if isinstance(condition, dict):
            if "$regex" in condition:
                pattern = condition["$regex"]
                flags = re.IGNORECASE if "i" in condition.get("$options", "") else 0
                if not re.search(pattern, str(doc_val or ""), flags):
                    return False
            elif "$in" in condition:
                if doc_val not in condition["$in"]:
                    return False
            else:
                if doc_val != condition:
                    return False
        else:
            if isinstance(doc_val, ObjectId) and isinstance(condition, str):
                if str(doc_val) != condition:
                    return False
            elif isinstance(condition, ObjectId) and isinstance(doc_val, str):
                if doc_val != str(condition):
                    return False
            elif doc_val != condition:
                return False
    return True


class _LocalCursor:
    def __init__(self, docs: List[dict]):
        self._docs = docs

    def sort(self, key_or_list: Any, direction: int = 1) -> "_LocalCursor":
        if isinstance(key_or_list, list):
            for k, d in reversed(key_or_list):
                self._docs.sort(key=lambda item: item.get(k) or datetime.min, reverse=(d == -1))
        else:
            self._docs.sort(
                key=lambda item: item.get(key_or_list) or datetime.min,
                reverse=(direction == -1),
            )
        return self

    def skip(self, n: int) -> "_LocalCursor":
        self._docs = self._docs[n:]
        return self

    def limit(self, n: int) -> "_LocalCursor":
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length: Optional[int] = None) -> List[dict]:
        if length is not None:
            return [copy.deepcopy(d) for d in self._docs[:length]]
        return [copy.deepcopy(d) for d in self._docs]


class _LocalAggregateCursor:
    def __init__(self, docs: List[dict]):
        self._docs = docs

    async def to_list(self, length: Optional[int] = None) -> List[dict]:
        if length is not None:
            return copy.deepcopy(self._docs[:length])
        return copy.deepcopy(self._docs)


class LocalCollection:
    """Async Motor-compatible collection backed by LocalDatabase."""

    def __init__(self, name: str, store: "LocalDatabase"):
        self._name = name
        self._store = store

    def _rows(self) -> List[dict]:
        return self._store.data.setdefault(self._name, [])

    async def find_one(self, query: Optional[dict] = None, sort: Optional[list] = None) -> Optional[dict]:
        matches = [d for d in self._rows() if _matches_filter(d, query)]
        if not matches:
            return None
        if sort:
            for key, direction in reversed(sort):
                matches.sort(key=lambda item: item.get(key) or datetime.min, reverse=(direction == -1))
        return copy.deepcopy(matches[0])

    def find(self, query: Optional[dict] = None) -> _LocalCursor:
        matches = [copy.deepcopy(d) for d in self._rows() if _matches_filter(d, query)]
        return _LocalCursor(matches)

    async def insert_one(self, doc: dict) -> _InsertOneResult:
        new_doc = copy.deepcopy(doc)
        if "_id" not in new_doc or new_doc["_id"] is None:
            new_doc["_id"] = ObjectId()
        self._rows().append(new_doc)
        self._store.save()
        return _InsertOneResult(new_doc["_id"])

    async def update_one(self, query: dict, update: dict, upsert: bool = False) -> _UpdateResult:
        for idx, doc in enumerate(self._rows()):
            if _matches_filter(doc, query):
                if "$set" in update:
                    for k, v in update["$set"].items():
                        doc[k] = copy.deepcopy(v)
                if "$push" in update:
                    for k, v in update["$push"].items():
                        doc.setdefault(k, []).append(copy.deepcopy(v))
                self._rows()[idx] = doc
                self._store.save()
                return _UpdateResult(1, 1)
        if upsert:
            new_doc = copy.deepcopy(query)
            if "$set" in update:
                new_doc.update(copy.deepcopy(update["$set"]))
            await self.insert_one(new_doc)
            return _UpdateResult(1, 1)
        return _UpdateResult(0, 0)

    async def delete_one(self, query: dict) -> _DeleteResult:
        rows = self._rows()
        for idx, doc in enumerate(rows):
            if _matches_filter(doc, query):
                rows.pop(idx)
                self._store.save()
                return _DeleteResult(1)
        return _DeleteResult(0)

    async def delete_many(self, query: Optional[dict] = None) -> _DeleteResult:
        rows = self._rows()
        kept = [d for d in rows if not _matches_filter(d, query)]
        deleted = len(rows) - len(kept)
        self._store.data[self._name] = kept
        if deleted:
            self._store.save()
        return _DeleteResult(deleted)

    async def count_documents(self, query: Optional[dict] = None) -> int:
        return sum(1 for d in self._rows() if _matches_filter(d, query))

    def aggregate(self, pipeline: List[dict]) -> _LocalAggregateCursor:
        docs = [d for d in self._rows()]
        for stage in pipeline:
            if "$match" in stage:
                docs = [d for d in docs if _matches_filter(d, stage["$match"])]
            elif "$group" in stage:
                spec = stage["$group"]
                if not docs:
                    docs = []
                    continue
                grouped: Dict[str, Any] = {"_id": spec.get("_id")}
                for out_field, expr in spec.items():
                    if out_field == "_id":
                        continue
                    if "$avg" in expr:
                        src_field = expr["$avg"].lstrip("$")
                        vals = [d.get(src_field) for d in docs if isinstance(d.get(src_field), (int, float))]
                        grouped[out_field] = (sum(vals) / len(vals)) if vals else 0.0
                    elif "$sum" in expr:
                        if expr["$sum"] == 1:
                            grouped[out_field] = len(docs)
                        else:
                            src_field = str(expr["$sum"]).lstrip("$")
                            grouped[out_field] = sum(
                                d.get(src_field, 0) for d in docs if isinstance(d.get(src_field), (int, float))
                            )
                docs = [grouped]
        return _LocalAggregateCursor(docs)


class LocalDatabase:
    """JSON-persisted local async database starting completely empty."""

    def __init__(self, path: Path):
        self._path = path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self.data: Dict[str, List[dict]] = {
            "users": [],
            "batches": [],
            "predictions": [],
            "simulations": [],
            "reports": [],
            "chat_messages": [],
        }
        self._load()

    def _load(self):
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                loaded = _deserialize_value(raw)
                if isinstance(loaded, dict):
                    self.data.update(loaded)
            except Exception as exc:
                logger.warning(f"Could not parse local DB file, starting empty: {exc}")

    def save(self):
        try:
            serialized = _serialize_value(self.data)
            self._path.write_text(json.dumps(serialized, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning(f"Failed saving local DB: {exc}")

    async def create_auth_user(self, email: str, password: str, name: str, role: str) -> Optional[str]:
        return None

    async def verify_auth_password(self, email: str, password: str) -> Optional[dict]:
        return None

    def __getattr__(self, name: str) -> LocalCollection:
        if name.startswith("_"):
            raise AttributeError(name)
        return LocalCollection(name, self)


async def connect_db():
    """Connect to Supabase (primary), MongoDB, or LocalDatabase fallback."""
    global client, db, db_mode

    supabase_url = (settings.SUPABASE_URL or "").strip()
    supabase_secret = (settings.SUPABASE_SECRET_KEY or "").strip()
    if supabase_url and supabase_secret:
        try:
            supa = SupabaseDatabase(
                url=supabase_url,
                secret_key=supabase_secret,
                publishable_key=settings.SUPABASE_PUBLISHABLE_KEY or "",
            )
            await asyncio.wait_for(supa.ping(), timeout=6.0)
            db = supa
            db_mode = "supabase"
            logger.info(f"✅ Connected to Supabase Postgres: {supabase_url}")
            return
        except Exception as e:
            logger.warning(f"⚠️ Supabase connection failed ({e}); checking fallback database.")

    mongo_url = settings.MONGODB_URL or ""
    if mongo_url and "cluster0.mongodb.net" not in mongo_url:
        try:
            client = AsyncIOMotorClient(mongo_url, serverSelectionTimeoutMS=3000)
            await asyncio.wait_for(client.admin.command("ping"), timeout=3.5)
            db = client[settings.MONGODB_DB_NAME]
            db_mode = "mongodb"
            logger.info(f"✅ Connected to MongoDB: {settings.MONGODB_DB_NAME}")
            return
        except Exception as e:
            logger.warning(f"⚠️ MongoDB unreachable ({e}); falling back to LocalDatabase.")
            if client:
                client.close()
                client = None
    else:
        logger.info("ℹ️ Using LocalDatabase JSON store (no seed data).")

    local_path = Path(__file__).resolve().parents[2] / "data" / "local_db.json"
    db = LocalDatabase(local_path)
    db_mode = "local_json"
    logger.info(f"✅ LocalDatabase ready at {local_path}")


async def close_db():
    """Close database connection."""
    global client, db, db_mode
    if isinstance(db, SupabaseDatabase):
        await db.close()
    if client:
        client.close()
        client = None
    db_mode = "disconnected"
    logger.info("Database connection closed")


def get_db():
    """Get database instance (lazily initializing LocalDatabase if needed)."""
    global db, db_mode
    if db is None:
        local_path = Path(__file__).resolve().parents[2] / "data" / "local_db.json"
        db = LocalDatabase(local_path)
        db_mode = "local_json"
    return db


def get_db_mode() -> str:
    return db_mode
