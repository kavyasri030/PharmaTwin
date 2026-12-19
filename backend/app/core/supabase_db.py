"""Supabase PostgREST & Auth Admin client with Motor-compatible async collection API."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import copy
import logging
import re
import uuid

from bson import ObjectId
import httpx

logger = logging.getLogger(__name__)

DATETIME_FIELDS = ("created_at", "updated_at", "last_login")


def _parse_dt(val: Any) -> Any:
    if isinstance(val, datetime):
        return val
    if isinstance(val, str) and val:
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
            return dt
        except ValueError:
            return val
    return val


def _json_safe(val: Any) -> Any:
    if isinstance(val, ObjectId):
        return str(val)
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=timezone.utc).isoformat()
        return val.isoformat()
    if isinstance(val, dict):
        return {k: _json_safe(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_json_safe(v) for v in val]
    return val


def _serialize_doc(doc: dict) -> dict:
    payload = {}
    for k, v in doc.items():
        if k == "_id":
            payload["id"] = str(v) if v is not None else str(ObjectId())
        else:
            payload[k] = _json_safe(v)
    if "id" not in payload or not payload["id"]:
        payload["id"] = str(ObjectId())
    return payload


def _hydrate_row(row: dict) -> dict:
    doc = copy.deepcopy(row)
    row_id = str(doc.get("id", ""))
    doc["_id"] = ObjectId(row_id) if ObjectId.is_valid(row_id) else row_id
    for field in DATETIME_FIELDS:
        if field in doc and doc[field] is not None:
            doc[field] = _parse_dt(doc[field])
    return doc


def _format_scalar(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, ObjectId):
        return str(val)
    return str(val)


def _condition_to_postgrest(field: str, cond: Any) -> Tuple[str, str]:
    col = "id" if field == "_id" else field
    if isinstance(cond, dict):
        if "$regex" in cond:
            raw_pattern = re.sub(r"\\(.)", r"\1", str(cond["$regex"]))
            sanitized = re.sub(r"[*%(),]", "", raw_pattern)
            op = "ilike" if "i" in str(cond.get("$options", "")) else "like"
            return col, f"{op}.*{sanitized}*"
        if "$in" in cond:
            items = ",".join(_format_scalar(x) for x in cond["$in"])
            return col, f"in.({items})"
    return col, f"eq.{_format_scalar(cond)}"


def _build_postgrest_params(query: Optional[dict]) -> List[Tuple[str, str]]:
    if not query:
        return []
    params: List[Tuple[str, str]] = []
    for key, val in query.items():
        if key == "$or" and isinstance(val, list):
            parts = []
            for sub in val:
                for sub_k, sub_v in sub.items():
                    col, expr = _condition_to_postgrest(sub_k, sub_v)
                    parts.append(f"{col}.{expr}")
            if parts:
                params.append(("or", f"({','.join(parts)})"))
        else:
            col, expr = _condition_to_postgrest(key, val)
            params.append((col, expr))
    return params


class _InsertOneResult:
    def __init__(self, inserted_id: Any):
        self.inserted_id = inserted_id


class _UpdateResult:
    def __init__(self, matched_count: int, modified_count: int):
        self.matched_count = matched_count
        self.modified_count = modified_count


class _DeleteResult:
    def __init__(self, deleted_count: int):
        self.deleted_count = deleted_count


class _SupabaseCursor:
    def __init__(self, collection: "SupabaseCollection", query: Optional[dict]):
        self._collection = collection
        self._query = query
        self._sort_clauses: List[Tuple[str, int]] = []
        self._offset: int = 0
        self._limit: Optional[int] = None

    def sort(self, key_or_list: Any, direction: int = 1) -> "_SupabaseCursor":
        if isinstance(key_or_list, list):
            self._sort_clauses = [("id" if k == "_id" else k, d) for k, d in key_or_list]
        else:
            col = "id" if key_or_list == "_id" else key_or_list
            self._sort_clauses = [(col, direction)]
        return self

    def skip(self, n: int) -> "_SupabaseCursor":
        self._offset = max(0, n)
        return self

    def limit(self, n: int) -> "_SupabaseCursor":
        self._limit = max(0, n)
        return self

    async def to_list(self, length: Optional[int] = None) -> List[dict]:
        effective_limit = self._limit
        if length is not None:
            effective_limit = length if effective_limit is None else min(effective_limit, length)
        return await self._collection._fetch_rows(
            query=self._query,
            sort_clauses=self._sort_clauses,
            offset=self._offset,
            limit=effective_limit,
        )


class _SupabaseAggregateCursor:
    def __init__(self, collection: "SupabaseCollection", pipeline: List[dict]):
        self._collection = collection
        self._pipeline = pipeline

    async def to_list(self, length: Optional[int] = None) -> List[dict]:
        match_query: Optional[dict] = None
        group_spec: Optional[dict] = None
        for stage in self._pipeline:
            if "$match" in stage:
                match_query = stage["$match"]
            elif "$group" in stage:
                group_spec = stage["$group"]

        docs = await self._collection.find(match_query).to_list(1000)
        if not group_spec:
            return docs[:length] if length is not None else docs
        if not docs:
            return []

        grouped: Dict[str, Any] = {"_id": group_spec.get("_id")}
        for out_field, expr in group_spec.items():
            if out_field == "_id" or not isinstance(expr, dict):
                continue
            if "$avg" in expr:
                src_field = str(expr["$avg"]).lstrip("$")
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
        return [grouped]


class SupabaseCollection:
    """Async Motor-compatible table wrapper backed by Supabase PostgREST."""

    def __init__(self, table: str, db: "SupabaseDatabase"):
        self._table = table
        self._db = db

    async def _fetch_rows(
        self,
        query: Optional[dict] = None,
        sort_clauses: Optional[List[Tuple[str, int]]] = None,
        offset: int = 0,
        limit: Optional[int] = None,
    ) -> List[dict]:
        params = _build_postgrest_params(query)
        params.append(("select", "*"))
        if sort_clauses:
            order_str = ",".join(
                f"{'id' if col == '_id' else col}.{'desc' if d == -1 else 'asc'}"
                for col, d in sort_clauses
            )
            params.append(("order", order_str))
        if offset:
            params.append(("offset", str(offset)))
        if limit is not None:
            params.append(("limit", str(limit)))

        resp = await self._db.client.get(
            f"/rest/v1/{self._table}",
            params=params,
            headers=self._db.headers,
        )
        resp.raise_for_status()
        rows = resp.json()
        return [_hydrate_row(r) for r in rows] if isinstance(rows, list) else []

    async def find_one(self, query: Optional[dict] = None, sort: Optional[list] = None) -> Optional[dict]:
        rows = await self._fetch_rows(query=query, sort_clauses=sort, limit=1)
        return rows[0] if rows else None

    def find(self, query: Optional[dict] = None) -> _SupabaseCursor:
        return _SupabaseCursor(self, query)

    async def insert_one(self, doc: dict) -> _InsertOneResult:
        payload = _serialize_doc(doc)
        headers = {**self._db.headers, "Prefer": "return=representation"}
        resp = await self._db.client.post(
            f"/rest/v1/{self._table}",
            json=payload,
            headers=headers,
        )
        resp.raise_for_status()
        inserted_id = payload["id"]
        returned = ObjectId(inserted_id) if ObjectId.is_valid(inserted_id) else inserted_id
        return _InsertOneResult(returned)

    async def update_one(self, query: dict, update: dict, upsert: bool = False) -> _UpdateResult:
        params = _build_postgrest_params(query)
        existing = await self.find_one(query)
        if not existing:
            if upsert:
                new_doc = copy.deepcopy(query)
                if "$set" in update:
                    new_doc.update(copy.deepcopy(update["$set"]))
                await self.insert_one(new_doc)
                return _UpdateResult(1, 1)
            return _UpdateResult(0, 0)

        patch_body: Dict[str, Any] = {}
        if "$set" in update:
            for k, v in update["$set"].items():
                col = "id" if k == "_id" else k
                patch_body[col] = _json_safe(v)
        if "$push" in update:
            for k, v in update["$push"].items():
                col = "id" if k == "_id" else k
                current = list(existing.get(col) or [])
                current.append(_json_safe(v))
                patch_body[col] = current

        if not patch_body:
            return _UpdateResult(1, 0)

        headers = {**self._db.headers, "Prefer": "return=representation"}
        target_params = [("id", f"eq.{existing['_id']}")] if not params else params
        resp = await self._db.client.patch(
            f"/rest/v1/{self._table}",
            params=target_params,
            json=patch_body,
            headers=headers,
        )
        resp.raise_for_status()
        updated_rows = resp.json() if resp.content else []
        count = len(updated_rows) if isinstance(updated_rows, list) else 1
        return _UpdateResult(count, count)

    async def delete_one(self, query: dict) -> _DeleteResult:
        existing = await self.find_one(query)
        if not existing:
            return _DeleteResult(0)
        resp = await self._db.client.delete(
            f"/rest/v1/{self._table}",
            params=[("id", f"eq.{existing['_id']}")],
            headers=self._db.headers,
        )
        resp.raise_for_status()
        return _DeleteResult(1)

    async def delete_many(self, query: Optional[dict] = None) -> _DeleteResult:
        params = _build_postgrest_params(query)
        if not params:
            # PostgREST requires at least one filter for DELETE
            params = [("id", "not.is.null")]
        headers = {**self._db.headers, "Prefer": "return=representation"}
        resp = await self._db.client.delete(
            f"/rest/v1/{self._table}",
            params=params,
            headers=headers,
        )
        resp.raise_for_status()
        rows = resp.json() if resp.content else []
        return _DeleteResult(len(rows) if isinstance(rows, list) else 0)

    async def count_documents(self, query: Optional[dict] = None) -> int:
        params = _build_postgrest_params(query)
        params.append(("select", "id"))
        headers = {**self._db.headers, "Prefer": "count=exact", "Range": "0-0"}
        resp = await self._db.client.get(
            f"/rest/v1/{self._table}",
            params=params,
            headers=headers,
        )
        resp.raise_for_status()
        content_range = resp.headers.get("Content-Range", "")
        if "/" in content_range:
            total_part = content_range.split("/")[-1]
            if total_part.isdigit():
                return int(total_part)
        rows = resp.json() if resp.content else []
        return len(rows) if isinstance(rows, list) else 0

    def aggregate(self, pipeline: List[dict]) -> _SupabaseAggregateCursor:
        return _SupabaseAggregateCursor(self, pipeline)


class SupabaseDatabase:
    """Supabase PostgREST & Auth client bound to a hosted Supabase project."""

    def __init__(self, url: str, secret_key: str, publishable_key: str = ""):
        self.url = url.rstrip("/")
        self.secret_key = secret_key.strip()
        self.publishable_key = publishable_key.strip()
        self.client = httpx.AsyncClient(base_url=self.url, timeout=15.0)
        self.headers = {
            "apikey": self.secret_key,
            "Authorization": f"Bearer {self.secret_key}",
            "Content-Type": "application/json",
        }

    async def ping(self) -> None:
        resp = await self.client.get(
            "/rest/v1/users",
            params={"select": "id", "limit": "1"},
            headers=self.headers,
        )
        resp.raise_for_status()

    async def close(self) -> None:
        await self.client.aclose()

    async def create_auth_user(self, email: str, password: str, name: str, role: str) -> Optional[str]:
        """Register & confirm a user in Supabase Auth Admin API so Auth -> Users stays synced."""
        try:
            resp = await self.client.post(
                "/auth/v1/admin/users",
                json={
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {"name": name},
                    "app_metadata": {"role": role},
                },
                headers=self.headers,
            )
            if resp.status_code in (200, 201):
                data = resp.json()
                uid = data.get("id")
                return str(uid) if uid else None
            logger.warning(f"Supabase Auth Admin create user returned {resp.status_code}: {resp.text}")
        except Exception as exc:
            logger.warning(f"Supabase Auth Admin sync skipped: {exc}")
        return None

    async def verify_auth_password(self, email: str, password: str) -> Optional[dict]:
        """Fallback password verification against Supabase Auth token endpoint."""
        api_key = self.publishable_key or self.secret_key
        if not api_key:
            return None
        try:
            resp = await self.client.post(
                "/auth/v1/token",
                params={"grant_type": "password"},
                json={"email": email, "password": password},
                headers={"apikey": api_key, "Content-Type": "application/json"},
            )
            if resp.status_code == 200:
                return resp.json()
        except Exception as exc:
            logger.warning(f"Supabase Auth password grant check failed: {exc}")
        return None

    def __getattr__(self, name: str) -> SupabaseCollection:
        return SupabaseCollection(name, self)
