"""Authentication and Admin User Management Blueprint (Module 1)."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from services.auth_helpers import login_required, role_required
from services.firebase_service import AuthError, get_data_store, log_activity

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_safe_next_url(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/")


def _determine_registration_role(email: str, existing_users: list[dict]) -> str:
    """Assign 'admin' only to configured ADMIN_EMAILS or the initial bootstrap user."""
    admin_emails = current_app.config.get("ADMIN_EMAILS", set())
    if email.lower() in admin_emails:
        return "admin"
    if len(existing_users) == 0:
        return "admin"
    return "employee"


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if getattr(g, "current_user", None):
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        remember = request.form.get("remember") == "on"
        next_url = request.form.get("next") or request.args.get("next")

        if not email or not password:
            flash("Email and password are required.", "danger")
            return render_template("auth/login.html", email=email, next_url=next_url), 400

        store = get_data_store()
        try:
            user = store.authenticate_user(email=email, password=password)
        except AuthError as exc:
            flash(str(exc), "danger")
            return render_template("auth/login.html", email=email, next_url=next_url), 401

        session.clear()
        session["user_uid"] = user["uid"]
        session["user_role"] = user["role"]
        session.permanent = remember

        log_activity(
            actor=user,
            action="login",
            entity_type="user",
            entity_id=user["uid"],
            summary=f"{user['full_name']} signed in.",
        )

        flash(f"Welcome back, {user['full_name']}.", "success")
        if _is_safe_next_url(next_url):
            return redirect(next_url)
        return redirect(url_for("dashboard.index"))

    return render_template("auth/login.html", next_url=request.args.get("next"))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if getattr(g, "current_user", None):
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        errors: list[str] = []
        if len(full_name) < 2:
            errors.append("Full name must be at least 2 characters.")
        if not EMAIL_REGEX.match(email):
            errors.append("Please enter a valid email address.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template("auth/register.html", full_name=full_name, email=email),
                400,
            )

        store = get_data_store()
        existing_users = store.list_docs("users")
        assigned_role = _determine_registration_role(email, existing_users)

        try:
            user = store.register_user(
                full_name=full_name,
                email=email,
                password=password,
                role=assigned_role,
            )
        except AuthError as exc:
            flash(str(exc), "danger")
            return (
                render_template("auth/register.html", full_name=full_name, email=email),
                400,
            )

        log_activity(
            actor=user,
            action="register",
            entity_type="user",
            entity_id=user["uid"],
            summary=f"Registered new {assigned_role} account for {user['full_name']}.",
        )

        role_note = (
            "Your account has been provisioned with Admin privileges."
            if assigned_role == "admin"
            else "Your account has been created with the Employee role."
        )
        flash(f"Registration successful. {role_note} Please sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if getattr(g, "current_user", None):
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not EMAIL_REGEX.match(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("auth/forgot_password.html", email=email), 400

        store = get_data_store()
        try:
            message = store.send_password_reset(email)
            flash(message, "info")
        except AuthError as exc:
            flash(str(exc), "danger")
            return render_template("auth/forgot_password.html", email=email), 400

        return redirect(url_for("auth.login"))

    return render_template("auth/forgot_password.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    user = g.current_user
    log_activity(
        actor=user,
        action="logout",
        entity_type="user",
        entity_id=user["uid"],
        summary=f"{user['full_name']} signed out.",
    )
    session.clear()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/users", methods=["GET"])
@login_required
@role_required("admin")
def manage_users():
    store = get_data_store()
    users = store.list_docs("users")
    for u in users:
        u.pop("password_hash", None)
    return render_template("auth/users.html", users=users)


@auth_bp.route("/users/<uid>/role", methods=["POST"])
@login_required
@role_required("admin")
def update_user_role(uid: str):
    new_role = (request.form.get("role") or "").strip().lower()
    if new_role not in current_app.config["ROLES"]:
        flash("Invalid role selected.", "danger")
        return redirect(url_for("auth.manage_users"))

    if uid == g.current_user["uid"] and new_role != "admin":
        flash("You cannot demote your own active admin account.", "warning")
        return redirect(url_for("auth.manage_users"))

    store = get_data_store()
    updated = store.update_user_role(uid, new_role)
    if not updated:
        flash("User not found.", "danger")
        return redirect(url_for("auth.manage_users"))

    log_activity(
        actor=g.current_user,
        action="update_role",
        entity_type="user",
        entity_id=uid,
        summary=f"Changed role of {updated['full_name']} to {new_role}.",
    )
    flash(f"Updated role for {updated['full_name']} to {new_role.title()}.", "success")
    return redirect(url_for("auth.manage_users"))


@auth_bp.route("/users/<uid>/toggle-active", methods=["POST"])
@login_required
@role_required("admin")
def toggle_user_active(uid: str):
    if uid == g.current_user["uid"]:
        flash("You cannot deactivate your own active account.", "warning")
        return redirect(url_for("auth.manage_users"))

    store = get_data_store()
    target = store.get_doc("users", uid)
    if not target:
        flash("User not found.", "danger")
        return redirect(url_for("auth.manage_users"))

    next_state = not bool(target.get("is_active", True))
    updated = store.set_user_active(uid, next_state)
    state_label = "activated" if next_state else "deactivated"

    log_activity(
        actor=g.current_user,
        action="toggle_user_status",
        entity_type="user",
        entity_id=uid,
        summary=f"{updated['full_name']} account {state_label}.",
    )
    flash(f"Account for {updated['full_name']} has been {state_label}.", "success")
    return redirect(url_for("auth.manage_users"))
