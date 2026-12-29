"""WhatsApp click-to-chat (wa.me) phone normalization and link builder (Module 7)."""

from __future__ import annotations

import re
from urllib.parse import quote

from services.validators import clean_str


def normalize_whatsapp_phone(
    raw_phone: str | None, default_country_code: str = "91"
) -> tuple[str, str | None]:
    """Normalize a phone number to international digits without '+' for wa.me links."""
    raw = clean_str(raw_phone)
    if not raw:
        return ("", "Recipient phone number is required for WhatsApp links.")

    digits = re.sub(r"\D", "", raw)
    if raw.startswith("00") and len(digits) > 10:
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = f"{re.sub(r'\\D', '', default_country_code)}{digits[1:]}"
    elif len(digits) == 10:
        cc = re.sub(r"\D", "", default_country_code) or "91"
        digits = f"{cc}{digits}"

    if len(digits) < 10 or len(digits) > 15:
        return (
            digits,
            "Phone number must contain 10 to 15 digits (with country code) for WhatsApp.",
        )
    return (digits, None)


def build_wa_me_url(
    raw_phone: str | None,
    message: str | None,
    default_country_code: str = "91",
) -> tuple[str, str, str | None]:
    """Build a standard https://wa.me/PHONE_NUMBER?text=ENCODED_MESSAGE link.

    Note: wa.me click-to-chat opens WhatsApp with a pre-filled draft; the user
    sends the message manually inside WhatsApp.
    """
    digits, phone_err = normalize_whatsapp_phone(raw_phone, default_country_code)
    if phone_err:
        return ("", digits, phone_err)

    text = clean_str(message)
    if not text:
        return ("", digits, "Message text is required to generate a WhatsApp link.")

    encoded = quote(text, safe="")
    return (f"https://wa.me/{digits}?text={encoded}", digits, None)
