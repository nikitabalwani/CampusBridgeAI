"""Shared input validation and sanitization helpers."""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[+\d][\d\s\-()]{6,20}$")


def clean_str(value: str | None) -> str:
    return (value or "").strip()


def validate_email_field(
    value: str | None, field_label: str = "Email", required: bool = False
) -> tuple[str, str | None]:
    cleaned = clean_str(value).lower()
    if not cleaned:
        return ("", f"{field_label} is required." if required else None)
    if not EMAIL_RE.match(cleaned):
        return (cleaned, f"Please enter a valid {field_label.lower()}.")
    return (cleaned, None)


def validate_phone_field(
    value: str | None, field_label: str = "Phone number", required: bool = False
) -> tuple[str, str | None]:
    cleaned = clean_str(value)
    if not cleaned:
        return ("", f"{field_label} is required." if required else None)
    if not PHONE_RE.match(cleaned):
        return (cleaned, f"{field_label} format is invalid.")
    return (cleaned, None)


def validate_http_url(
    value: str | None, field_label: str = "URL"
) -> tuple[str, str | None]:
    cleaned = clean_str(value)
    if not cleaned:
        return ("", None)

    if "://" not in cleaned and ":" not in cleaned:
        cleaned = f"https://{cleaned}"

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return (
            cleaned,
            f"{field_label} must be a valid http:// or https:// web address.",
        )
    return (cleaned, None)


def validate_iso_date(
    value: str | None, field_label: str = "Date", required: bool = False
) -> tuple[str, str | None]:
    cleaned = clean_str(value)
    if not cleaned:
        return ("", f"{field_label} is required." if required else None)
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
        return (cleaned, None)
    except ValueError:
        return (cleaned, f"{field_label} must be in YYYY-MM-DD format.")
