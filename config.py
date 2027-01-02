"""Application configuration classes and domain constants for CampusBridge AI."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class BaseConfig:
    """Shared baseline configuration."""

    APP_NAME: str = os.getenv("APP_NAME", "CampusBridge AI")
    APP_TAGLINE: str = os.getenv(
        "APP_TAGLINE", "Smarter Institutional Connections, Powered by AI"
    )

    SECRET_KEY: str = os.getenv("SECRET_KEY", "")
    DATA_BACKEND: str = os.getenv("DATA_BACKEND", "local_dev").strip().lower()
    LOCAL_DEV_DB_PATH: str = os.getenv(
        "LOCAL_DEV_DB_PATH", str(BASE_DIR / "instance" / "local_dev_db.json")
    )

    # Firebase configuration
    FIREBASE_CREDENTIALS_PATH: str = os.getenv("FIREBASE_CREDENTIALS_PATH", "")
    FIREBASE_CREDENTIALS_JSON: str = os.getenv("FIREBASE_CREDENTIALS_JSON", "")
    FIREBASE_PROJECT_ID: str = os.getenv("FIREBASE_PROJECT_ID", "")
    FIREBASE_WEB_API_KEY: str = os.getenv("FIREBASE_WEB_API_KEY", "")

    # Google Gemini AI configuration
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    GEMINI_USE_SEARCH_GROUNDING: str = (
        os.getenv("GEMINI_USE_SEARCH_GROUNDING", "auto").strip().lower()
    )

    # Admin provisioning via email allowlist (comma-separated)
    ADMIN_EMAILS: set[str] = {
        email.strip().lower()
        for email in os.getenv("ADMIN_EMAILS", "").split(",")
        if email.strip()
    }

    # Security & session hardening
    SESSION_COOKIE_HTTPONLY: bool = _as_bool(os.getenv("SESSION_COOKIE_HTTPONLY"), True)
    SESSION_COOKIE_SAMESITE: str = os.getenv("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE: bool = _as_bool(os.getenv("SESSION_COOKIE_SECURE"), False)
    PERMANENT_SESSION_LIFETIME: timedelta = timedelta(hours=8)
    WTF_CSRF_ENABLED: bool = _as_bool(os.getenv("WTF_CSRF_ENABLED"), True)
    MAX_CONTENT_LENGTH: int = 16 * 1024 * 1024  # 16 MB

    # Domain constants
    ROLES: tuple[str, ...] = ("admin", "employee")
    INSTITUTION_TYPES: tuple[str, ...] = (
        "University",
        "Engineering College",
        "Degree College",
        "Management Institute",
        "Polytechnic",
        "Autonomous Institute",
        "Research Institute",
        "Other",
    )
    CONTACT_DESIGNATIONS: tuple[str, ...] = (
        "HOD",
        "Professor",
        "Placement Coordinator",
        "Training and Placement Officer",
        "College Director",
        "Principal",
        "Dean",
        "Other Institutional Representative",
    )
    LEAD_STATUSES: tuple[str, ...] = (
        "New",
        "Contacted",
        "Interested",
        "Meeting Scheduled",
        "Proposal Sent",
        "Negotiation",
        "Converted",
        "Not Interested",
    )
    LEAD_STATUS_COLORS: dict[str, str] = {
        "New": "secondary",
        "Contacted": "info",
        "Interested": "primary",
        "Meeting Scheduled": "indigo",
        "Proposal Sent": "warning",
        "Negotiation": "orange",
        "Converted": "success",
        "Not Interested": "danger",
    }
    FOLLOWUP_PRIORITIES: tuple[str, ...] = ("Low", "Medium", "High", "Urgent")
    FOLLOWUP_PRIORITY_COLORS: dict[str, str] = {
        "Low": "secondary",
        "Medium": "info",
        "High": "warning",
        "Urgent": "danger",
    }
    FOLLOWUP_STATUSES: tuple[str, ...] = ("Pending", "In Progress", "Completed")
    WHATSAPP_STATUSES: tuple[str, ...] = (
        "Drafted",
        "Opened in WhatsApp",
        "Sent",
        "Replied",
        "No Response",
    )
    MEETING_MODES: tuple[str, ...] = (
        "Online (Video Call)",
        "In-Person Campus Visit",
        "Phone Call",
    )
    MEETING_STATUSES: tuple[str, ...] = (
        "Scheduled",
        "Confirmed",
        "Completed",
        "Cancelled",
    )
    DEFAULT_COUNTRY_CODE: str = os.getenv("DEFAULT_COUNTRY_CODE", "91").strip()


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG: bool = True
    TESTING: bool = False
    SECRET_KEY: str = BaseConfig.SECRET_KEY or "dev-only-insecure-key-change-in-env"


class DemoConfig(BaseConfig):
    """Hosted demo configuration (e.g. Render preview) with debug disabled and HTTPS cookies."""

    DEBUG: bool = False
    TESTING: bool = False
    SESSION_COOKIE_SECURE: bool = _as_bool(os.getenv("SESSION_COOKIE_SECURE"), True)

    @classmethod
    def validate(cls) -> None:
        secret = os.getenv("SECRET_KEY", cls.SECRET_KEY)
        if not secret or "replace-with" in secret:
            raise RuntimeError(
                "SECRET_KEY must be set to a strong random value in demo mode."
            )
        cls.SECRET_KEY = secret


class ProductionConfig(BaseConfig):
    """Production configuration with strict security validation."""

    DEBUG: bool = False
    TESTING: bool = False
    SESSION_COOKIE_SECURE: bool = _as_bool(os.getenv("SESSION_COOKIE_SECURE"), True)

    @classmethod
    def validate(cls) -> None:
        if not cls.SECRET_KEY or "replace-with" in cls.SECRET_KEY:
            raise RuntimeError(
                "SECRET_KEY must be set to a strong random value in production."
            )
        if cls.DATA_BACKEND != "firebase":
            raise RuntimeError(
                "Production requires DATA_BACKEND=firebase. Local dev store is forbidden in production."
            )
        if not cls.FIREBASE_WEB_API_KEY:
            raise RuntimeError(
                "FIREBASE_WEB_API_KEY is required in production for Firebase Authentication."
            )
        if not cls.FIREBASE_CREDENTIALS_PATH and not cls.FIREBASE_CREDENTIALS_JSON:
            raise RuntimeError(
                "FIREBASE_CREDENTIALS_PATH or FIREBASE_CREDENTIALS_JSON is required in production."
            )


class TestingConfig(BaseConfig):
    """Automated test suite configuration."""

    DEBUG: bool = False
    TESTING: bool = True
    WTF_CSRF_ENABLED: bool = False
    DATA_BACKEND: str = "local_dev"
    SECRET_KEY: str = "test-suite-secret-key"


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "demo": DemoConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
}


def get_config(env_name: str | None = None):
    env = (env_name or os.getenv("FLASK_ENV", "development")).strip().lower()
    cfg = CONFIG_MAP.get(env, DevelopmentConfig)
    if cfg in (ProductionConfig, DemoConfig):
        cfg.validate()
    return cfg
