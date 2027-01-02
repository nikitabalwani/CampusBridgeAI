"""CampusBridge AI - Flask Application Factory & Entrypoint."""

from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any

from flask import Flask, g, jsonify, render_template, url_for
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from config import BASE_DIR, get_config
from firebase_config import get_firebase_status, init_firebase
from routes.auth import auth_bp
from routes.communications import communications_bp
from routes.contacts import contacts_bp
from routes.dashboard import dashboard_bp
from routes.followups import followups_bp
from routes.institutions import institutions_bp
from routes.leads import leads_bp
from routes.meetings import meetings_bp
from services.auth_helpers import can_access_record, is_admin, load_logged_in_user
from services.firebase_service import get_data_store, init_data_store

csrf = CSRFProtect()


def _format_datetime(value: str | None, date_only: bool = False) -> str:
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.strftime("%d %b %Y") if date_only else dt.strftime("%d %b %Y, %H:%M UTC")
    except ValueError:
        return value


def create_app(
    config_name: str | None = None, overrides: dict[str, Any] | None = None
) -> Flask:
    """Create and configure the CampusBridge AI Flask application."""
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )

    cfg_obj = get_config(config_name)
    app.config.from_object(cfg_obj)
    if overrides:
        app.config.update(overrides)

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    logging.basicConfig(
        level=logging.INFO if not app.config.get("DEBUG") else logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    # Ensure instance & uploads directories exist
    Path(app.config["LOCAL_DEV_DB_PATH"]).parent.mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "uploads").mkdir(parents=True, exist_ok=True)

    # Initialize extensions & data backend
    csrf.init_app(app)
    init_firebase(app.config, BASE_DIR)
    init_data_store(app)

    # Register Jinja filters
    app.jinja_env.filters["format_dt"] = _format_datetime

    # Request lifecycle hooks
    @app.before_request
    def _attach_user():
        load_logged_in_user()

    @app.after_request
    def _apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        return response

    @app.context_processor
    def _inject_template_globals():
        user = getattr(g, "current_user", None)
        nav_alerts: list[dict[str, Any]] = []
        if user:
            today_str = date.today().isoformat()
            store = get_data_store()
            for fu in store.list_docs("followups"):
                if fu.get("status") == "Completed" or not can_access_record(fu, user):
                    continue
                due = fu.get("due_date", "")
                if due and due <= today_str:
                    nav_alerts.append(
                        {
                            "title": fu.get("title", "Follow-up"),
                            "subtitle": fu.get("institution_name") or fu.get("due_date"),
                            "due_date": due,
                            "is_overdue": due < today_str,
                            "url": url_for(
                                "followups.list_followups",
                                bucket="overdue" if due < today_str else "today",
                            ),
                        }
                    )
            nav_alerts.sort(key=lambda a: a["due_date"])

        return {
            "app_name": app.config["APP_NAME"],
            "app_tagline": app.config["APP_TAGLINE"],
            "current_user": user,
            "is_admin_user": is_admin(user),
            "nav_alerts": nav_alerts[:6],
            "nav_alert_count": len(nav_alerts),
            "backend_status": get_firebase_status(app.config),
            "institution_types": app.config["INSTITUTION_TYPES"],
            "contact_designations": app.config["CONTACT_DESIGNATIONS"],
            "lead_statuses": app.config["LEAD_STATUSES"],
            "lead_status_colors": app.config["LEAD_STATUS_COLORS"],
            "followup_priorities": app.config["FOLLOWUP_PRIORITIES"],
            "followup_priority_colors": app.config["FOLLOWUP_PRIORITY_COLORS"],
            "followup_statuses": app.config["FOLLOWUP_STATUSES"],
            "whatsapp_statuses": app.config["WHATSAPP_STATUSES"],
            "meeting_modes": app.config["MEETING_MODES"],
            "meeting_statuses": app.config["MEETING_STATUSES"],
            "roles_list": app.config["ROLES"],
        }

    # Register Phase 1 & Phase 2 Blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(institutions_bp)
    app.register_blueprint(contacts_bp)
    app.register_blueprint(leads_bp)
    app.register_blueprint(followups_bp)
    app.register_blueprint(communications_bp)
    app.register_blueprint(meetings_bp)

    # Health endpoint
    @app.route("/health")
    def health():
        status = get_firebase_status(app.config)
        return jsonify(
            {
                "status": "ok" if status["ready"] else "degraded",
                "app": app.config["APP_NAME"],
                "backend": status["backend"],
                "backend_ready": status["ready"],
            }
        ), (200 if status["ready"] else 503)

    # Error handlers
    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def server_error(_err):
        return render_template("errors/500.html"), 500

    return app


app = create_app()

if __name__ == "__main__":
    import os

    use_reloader = os.getenv("FLASK_USE_RELOADER", "false").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=app.config.get("DEBUG", False),
        use_reloader=use_reloader,
    )
