"""Firestore and Local Development data store + Firebase Auth service layer.

Provides a unified repository API over the core collections:
- users
- institutions
- contacts
- leads
- followups (queried for dashboard metrics in Phase 1; full CRUD in Phase 2)
- workshops (queried for dashboard metrics in Phase 1; full CRUD in Phase 2)
- meetings (queried for dashboard metrics in Phase 1; full CRUD in Phase 2)
- activities
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash

from firebase_config import get_firebase_auth, get_firestore_client

logger = logging.getLogger(__name__)

COLLECTIONS = (
    "users",
    "institutions",
    "contacts",
    "leads",
    "followups",
    "communications",
    "workshops",
    "meetings",
    "activities",
    "documents",
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _normalize_email(email: str) -> str:
    return (email or "").strip().lower()


class AuthError(Exception):
    """Domain error raised for authentication or authorization failures."""


class DataValidationError(Exception):
    """Domain error raised for invalid entity references or input."""


class BaseDataStore:
    """Abstract interface implemented by FirestoreDataStore and LocalDevDataStore."""

    backend_name: str = "base"

    # --- Generic document helpers ---
    def list_docs(self, collection: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_doc(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def create_doc(
        self, collection: str, data: dict[str, Any], doc_id: str | None = None
    ) -> dict[str, Any]:
        raise NotImplementedError

    def update_doc(
        self, collection: str, doc_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def delete_doc(self, collection: str, doc_id: str) -> bool:
        raise NotImplementedError

    # --- Auth operations ---
    def register_user(
        self, full_name: str, email: str, password: str, role: str = "employee"
    ) -> dict[str, Any]:
        raise NotImplementedError

    def authenticate_user(self, email: str, password: str) -> dict[str, Any]:
        raise NotImplementedError

    def send_password_reset(self, email: str) -> str:
        raise NotImplementedError

    def update_user_role(self, uid: str, role: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def set_user_active(self, uid: str, is_active: bool) -> dict[str, Any] | None:
        raise NotImplementedError


class LocalDevDataStore(BaseDataStore):
    """Thread-safe JSON-backed repository for local development without Firebase."""

    backend_name = "local_dev"
    _lock = threading.Lock()

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.db_path.exists():
            self._write_all({col: {} for col in COLLECTIONS})

    def _read_all(self) -> dict[str, dict[str, dict[str, Any]]]:
        with self._lock:
            if not self.db_path.exists():
                return {col: {} for col in COLLECTIONS}
            try:
                raw = self.db_path.read_text(encoding="utf-8")
                data = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                data = {}
            for col in COLLECTIONS:
                data.setdefault(col, {})
            return data

    def _write_all(self, data: dict[str, dict[str, dict[str, Any]]]) -> None:
        with self._lock:
            tmp_path = self.db_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp_path.replace(self.db_path)

    def list_docs(self, collection: str) -> list[dict[str, Any]]:
        data = self._read_all()
        docs = list(data.get(collection, {}).values())
        docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
        return docs

    def get_doc(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        data = self._read_all()
        doc = data.get(collection, {}).get(doc_id)
        return dict(doc) if doc else None

    def create_doc(
        self, collection: str, data: dict[str, Any], doc_id: str | None = None
    ) -> dict[str, Any]:
        store = self._read_all()
        new_id = doc_id or uuid.uuid4().hex[:20]
        now = utc_now_iso()
        record = {
            **data,
            "id": new_id,
            "created_at": data.get("created_at") or now,
            "updated_at": data.get("updated_at") or now,
        }
        store.setdefault(collection, {})[new_id] = record
        self._write_all(store)
        return dict(record)

    def update_doc(
        self, collection: str, doc_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        store = self._read_all()
        existing = store.get(collection, {}).get(doc_id)
        if not existing:
            return None
        updated = {
            **existing,
            **updates,
            "id": doc_id,
            "updated_at": utc_now_iso(),
        }
        store[collection][doc_id] = updated
        self._write_all(store)
        return dict(updated)

    def delete_doc(self, collection: str, doc_id: str) -> bool:
        store = self._read_all()
        if doc_id not in store.get(collection, {}):
            return False
        del store[collection][doc_id]
        self._write_all(store)
        return True

    def _find_user_by_email(self, email: str) -> dict[str, Any] | None:
        target = _normalize_email(email)
        for user in self.list_docs("users"):
            if _normalize_email(user.get("email", "")) == target:
                return user
        return None

    def register_user(
        self, full_name: str, email: str, password: str, role: str = "employee"
    ) -> dict[str, Any]:
        norm_email = _normalize_email(email)
        if self._find_user_by_email(norm_email):
            raise AuthError("An account with this email already exists.")

        uid = uuid.uuid4().hex[:20]
        user_record = {
            "uid": uid,
            "full_name": full_name.strip(),
            "email": norm_email,
            "role": role,
            "is_active": True,
            "password_hash": generate_password_hash(password),
            "auth_provider": "local_dev",
        }
        created = self.create_doc("users", user_record, doc_id=uid)
        created.pop("password_hash", None)
        return created

    def authenticate_user(self, email: str, password: str) -> dict[str, Any]:
        user = self._find_user_by_email(email)
        if not user or not check_password_hash(user.get("password_hash", ""), password):
            raise AuthError("Invalid email or password.")
        if not user.get("is_active", True):
            raise AuthError("Your account has been deactivated. Contact an administrator.")
        safe_user = dict(user)
        safe_user.pop("password_hash", None)
        return safe_user

    def send_password_reset(self, email: str) -> str:
        user = self._find_user_by_email(email)
        if not user:
            return (
                "If an account matches that email, password reset instructions have been issued."
            )
        return (
            "Local Development Mode: Password reset emails require Firebase Authentication. "
            "Configure Firebase credentials in .env to send live reset emails."
        )

    def update_user_role(self, uid: str, role: str) -> dict[str, Any] | None:
        updated = self.update_doc("users", uid, {"role": role})
        if updated:
            updated.pop("password_hash", None)
        return updated

    def set_user_active(self, uid: str, is_active: bool) -> dict[str, Any] | None:
        updated = self.update_doc("users", uid, {"is_active": is_active})
        if updated:
            updated.pop("password_hash", None)
        return updated


class FirestoreDataStore(BaseDataStore):
    """Production data store backed by Cloud Firestore & Firebase Authentication."""

    backend_name = "firebase"
    IDENTITY_TOOLKIT_BASE = "https://identitytoolkit.googleapis.com/v1"

    def __init__(self, web_api_key: str) -> None:
        self.web_api_key = web_api_key
        self.db = get_firestore_client()
        self.fb_auth = get_firebase_auth()

    def _serialize(self, doc_snapshot) -> dict[str, Any]:
        payload = doc_snapshot.to_dict() or {}
        payload["id"] = doc_snapshot.id
        return payload

    def list_docs(self, collection: str) -> list[dict[str, Any]]:
        docs = [self._serialize(snap) for snap in self.db.collection(collection).stream()]
        docs.sort(key=lambda d: d.get("created_at", ""), reverse=True)
        return docs

    def get_doc(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        snap = self.db.collection(collection).document(doc_id).get()
        if not snap.exists:
            return None
        return self._serialize(snap)

    def create_doc(
        self, collection: str, data: dict[str, Any], doc_id: str | None = None
    ) -> dict[str, Any]:
        now = utc_now_iso()
        payload = {
            **data,
            "created_at": data.get("created_at") or now,
            "updated_at": data.get("updated_at") or now,
        }
        col_ref = self.db.collection(collection)
        if doc_id:
            doc_ref = col_ref.document(doc_id)
            doc_ref.set(payload)
        else:
            doc_ref = col_ref.document()
            doc_ref.set(payload)
        payload["id"] = doc_ref.id
        return payload

    def update_doc(
        self, collection: str, doc_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        doc_ref = self.db.collection(collection).document(doc_id)
        snap = doc_ref.get()
        if not snap.exists:
            return None
        payload = {**updates, "updated_at": utc_now_iso()}
        doc_ref.update(payload)
        merged = {**(snap.to_dict() or {}), **payload, "id": doc_id}
        return merged

    def delete_doc(self, collection: str, doc_id: str) -> bool:
        doc_ref = self.db.collection(collection).document(doc_id)
        snap = doc_ref.get()
        if not snap.exists:
            return False
        doc_ref.delete()
        return True

    def register_user(
        self, full_name: str, email: str, password: str, role: str = "employee"
    ) -> dict[str, Any]:
        norm_email = _normalize_email(email)
        try:
            fb_user = self.fb_auth.create_user(
                email=norm_email,
                password=password,
                display_name=full_name.strip(),
            )
            self.fb_auth.set_custom_user_claims(fb_user.uid, {"role": role})
        except Exception as exc:
            msg = str(exc)
            if "EMAIL_EXISTS" in msg or "already exists" in msg.lower():
                raise AuthError("An account with this email already exists.") from exc
            raise AuthError(f"Registration failed: {msg}") from exc

        profile = {
            "uid": fb_user.uid,
            "full_name": full_name.strip(),
            "email": norm_email,
            "role": role,
            "is_active": True,
            "auth_provider": "firebase",
        }
        return self.create_doc("users", profile, doc_id=fb_user.uid)

    def authenticate_user(self, email: str, password: str) -> dict[str, Any]:
        if not self.web_api_key:
            raise AuthError(
                "FIREBASE_WEB_API_KEY is not configured. Add it to .env to enable Firebase sign-in."
            )
        norm_email = _normalize_email(email)
        endpoint = f"{self.IDENTITY_TOOLKIT_BASE}/accounts:signInWithPassword?key={self.web_api_key}"
        try:
            resp = requests.post(
                endpoint,
                json={
                    "email": norm_email,
                    "password": password,
                    "returnSecureToken": True,
                },
                timeout=10,
            )
        except requests.RequestException as exc:
            raise AuthError("Unable to reach Firebase Authentication service.") from exc

        payload = resp.json()
        if resp.status_code != 200:
            error_msg = payload.get("error", {}).get("message", "")
            if error_msg in {"EMAIL_NOT_FOUND", "INVALID_PASSWORD", "INVALID_LOGIN_CREDENTIALS"}:
                raise AuthError("Invalid email or password.")
            if error_msg == "USER_DISABLED":
                raise AuthError("Your account has been disabled in Firebase.")
            raise AuthError(f"Authentication failed: {error_msg or 'Unknown error'}")

        id_token = payload.get("idToken", "")
        try:
            decoded = self.fb_auth.verify_id_token(id_token)
        except Exception as exc:
            raise AuthError("Failed to verify Firebase ID token.") from exc

        uid = decoded["uid"]
        user_doc = self.get_doc("users", uid)
        if not user_doc:
            fb_record = self.fb_auth.get_user(uid)
            role = (decoded.get("role") or "employee").lower()
            user_doc = self.create_doc(
                "users",
                {
                    "uid": uid,
                    "full_name": fb_record.display_name or norm_email.split("@")[0],
                    "email": norm_email,
                    "role": role if role in {"admin", "employee"} else "employee",
                    "is_active": not fb_record.disabled,
                    "auth_provider": "firebase",
                },
                doc_id=uid,
            )

        if not user_doc.get("is_active", True):
            raise AuthError("Your account has been deactivated. Contact an administrator.")
        return user_doc

    def send_password_reset(self, email: str) -> str:
        if not self.web_api_key:
            raise AuthError("FIREBASE_WEB_API_KEY is required to send password reset emails.")
        norm_email = _normalize_email(email)
        endpoint = f"{self.IDENTITY_TOOLKIT_BASE}/accounts:sendOobCode?key={self.web_api_key}"
        try:
            resp = requests.post(
                endpoint,
                json={"requestType": "PASSWORD_RESET", "email": norm_email},
                timeout=10,
            )
            if resp.status_code == 200:
                return "Password reset link sent to your email address."
            err = resp.json().get("error", {}).get("message", "")
            if err == "EMAIL_NOT_FOUND":
                return "If an account matches that email, a password reset link has been sent."
            raise AuthError(f"Unable to send reset email: {err or 'Request failed'}")
        except requests.RequestException as exc:
            raise AuthError("Unable to reach Firebase Authentication service.") from exc

    def update_user_role(self, uid: str, role: str) -> dict[str, Any] | None:
        self.fb_auth.set_custom_user_claims(uid, {"role": role})
        return self.update_doc("users", uid, {"role": role})

    def set_user_active(self, uid: str, is_active: bool) -> dict[str, Any] | None:
        self.fb_auth.update_user(uid, disabled=not is_active)
        return self.update_doc("users", uid, {"is_active": is_active})


def get_data_store() -> BaseDataStore:
    """Return the active DataStore instance cached on the Flask app."""
    store = current_app.extensions.get("campusbridge_store")
    if store is None:
        raise RuntimeError("CampusBridge data store is not initialized on Flask app.")
    return store


def init_data_store(app) -> BaseDataStore:
    """Initialize and attach the appropriate DataStore to the Flask app."""
    backend = str(app.config.get("DATA_BACKEND", "local_dev")).lower()
    if backend == "firebase":
        store: BaseDataStore = FirestoreDataStore(
            web_api_key=app.config.get("FIREBASE_WEB_API_KEY", "")
        )
    else:
        store = LocalDevDataStore(db_path=app.config["LOCAL_DEV_DB_PATH"])
    app.extensions["campusbridge_store"] = store
    return store


def log_activity(
    actor: dict[str, Any] | None,
    action: str,
    entity_type: str,
    entity_id: str,
    summary: str,
) -> dict[str, Any]:
    """Record an audit/activity event in the activities collection."""
    store = get_data_store()
    actor = actor or {}
    return store.create_doc(
        "activities",
        {
            "actor_uid": actor.get("uid", "system"),
            "actor_name": actor.get("full_name", "System"),
            "actor_role": actor.get("role", "system"),
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "summary": summary,
        },
    )
