"""Authentication, session, and RBAC helpers for CampusBridge AI."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import abort, flash, g, redirect, request, session, url_for

from services.firebase_service import get_data_store


def load_logged_in_user() -> dict[str, Any] | None:
    """Refresh and attach the current authenticated user to flask.g."""
    uid = session.get("user_uid")
    if not uid:
        g.current_user = None
        return None

    store = get_data_store()
    user = store.get_doc("users", uid)
    if not user or not user.get("is_active", True):
        session.clear()
        g.current_user = None
        return None

    user.pop("password_hash", None)
    g.current_user = user
    return user


def login_required(view: Callable) -> Callable:
    """Ensure the request comes from an authenticated active user."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not getattr(g, "current_user", None):
            flash("Please sign in to access CampusBridge AI.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles: str) -> Callable:
    """Restrict access to users possessing one of the allowed roles."""

    normalized = {r.lower() for r in allowed_roles}

    def decorator(view: Callable) -> Callable:
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if not user:
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("auth.login", next=request.path))
            if user.get("role", "").lower() not in normalized:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def is_admin(user: dict[str, Any] | None = None) -> bool:
    target = user if user is not None else getattr(g, "current_user", None)
    return bool(target and target.get("role", "").lower() == "admin")


def can_access_lead(lead: dict[str, Any], user: dict[str, Any] | None = None) -> bool:
    """Admins can access all leads; employees can access assigned or self-created leads."""
    target = user if user is not None else getattr(g, "current_user", None)
    if not target:
        return False
    if is_admin(target):
        return True
    uid = target.get("uid")
    return uid in {lead.get("assigned_to"), lead.get("created_by")}


def can_access_record(record: dict[str, Any], user: dict[str, Any] | None = None) -> bool:
    """Shared RBAC check for follow-ups and communication logs."""
    return can_access_lead(record, user)
