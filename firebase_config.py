"""Firebase Admin SDK initialization and Firestore/Auth client accessors."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import firebase_admin
from firebase_admin import auth as firebase_auth
from firebase_admin import credentials, firestore

logger = logging.getLogger(__name__)

_firebase_app: firebase_admin.App | None = None
_firestore_client: Any | None = None
_init_error: str | None = None


def _resolve_credentials_path(cred_path: str, base_dir: Path) -> Path:
    path = Path(cred_path)
    if not path.is_absolute():
        path = base_dir / path
    return path


def init_firebase(app_config: dict[str, Any], base_dir: Path) -> bool:
    """Initialize Firebase Admin SDK when DATA_BACKEND == 'firebase'.

    Returns True if Firebase is initialized and ready, False otherwise.
    """
    global _firebase_app, _firestore_client, _init_error

    backend = str(app_config.get("DATA_BACKEND", "local_dev")).lower()
    if backend != "firebase":
        _init_error = None
        return False

    if _firebase_app is not None and _firestore_client is not None:
        return True

    cred_json = (app_config.get("FIREBASE_CREDENTIALS_JSON") or "").strip()
    cred_path_raw = (app_config.get("FIREBASE_CREDENTIALS_PATH") or "").strip()
    project_id = (app_config.get("FIREBASE_PROJECT_ID") or "").strip() or None

    try:
        cred_obj = None
        if cred_json:
            cred_data = json.loads(cred_json)
            cred_obj = credentials.Certificate(cred_data)
        elif cred_path_raw:
            resolved_path = _resolve_credentials_path(cred_path_raw, base_dir)
            if not resolved_path.is_file():
                _init_error = (
                    f"Firebase credentials file not found at '{resolved_path}'. "
                    "Place your service account JSON there or switch DATA_BACKEND=local_dev for local development."
                )
                logger.error(_init_error)
                return False
            cred_obj = credentials.Certificate(str(resolved_path))
        else:
            _init_error = (
                "Missing FIREBASE_CREDENTIALS_PATH or FIREBASE_CREDENTIALS_JSON in environment."
            )
            logger.error(_init_error)
            return False

        options = {"projectId": project_id} if project_id else None
        if not firebase_admin._apps:
            _firebase_app = firebase_admin.initialize_app(cred_obj, options=options)
        else:
            _firebase_app = firebase_admin.get_app()

        _firestore_client = firestore.client(app=_firebase_app)
        _init_error = None
        logger.info("Firebase Admin SDK and Cloud Firestore initialized successfully.")
        return True
    except Exception as exc:  # pragma: no cover - defensive runtime handling
        _init_error = f"Failed to initialize Firebase: {exc}"
        logger.exception(_init_error)
        return False


def get_firestore_client():
    """Return the active Firestore client or raise RuntimeError if unavailable."""
    if _firestore_client is None:
        raise RuntimeError(
            _init_error
            or "Firestore client is not initialized. Check DATA_BACKEND and Firebase credentials."
        )
    return _firestore_client


def get_firebase_auth():
    """Return the Firebase Admin Auth module when initialized."""
    if _firebase_app is None:
        raise RuntimeError(
            _init_error
            or "Firebase Admin SDK is not initialized. Check DATA_BACKEND and Firebase credentials."
        )
    return firebase_auth


def get_firebase_status(app_config: dict[str, Any]) -> dict[str, Any]:
    """Return human-readable backend connectivity metadata."""
    backend = str(app_config.get("DATA_BACKEND", "local_dev")).lower()
    if backend == "firebase":
        ready = _firebase_app is not None and _firestore_client is not None
        return {
            "backend": "firebase",
            "ready": ready,
            "label": "Firebase Auth + Cloud Firestore" if ready else "Firebase (Misconfigured)",
            "error": _init_error,
        }
    return {
        "backend": "local_dev",
        "ready": True,
        "label": "Local Development Mode (JSON Store)",
        "error": None,
    }
