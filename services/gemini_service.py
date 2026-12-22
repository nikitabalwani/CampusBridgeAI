"""Google Gemini AI service with Google Search Grounding for CampusBridge AI."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import requests
from dotenv import dotenv_values
from flask import current_app

from config import BASE_DIR
from services.validators import (
    clean_str,
    validate_email_field,
    validate_http_url,
    validate_phone_field,
)
from services.web_lookup import gather_public_web_context

logger = logging.getLogger(__name__)

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiConfigError(Exception):
    """Raised when GEMINI_API_KEY is missing or unconfigured."""


class GeminiServiceError(Exception):
    """Raised when the Gemini API request fails or returns invalid data."""


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract and parse a JSON object from a Gemini text response."""
    text = (raw_text or "").strip()
    if not text:
        raise GeminiServiceError("Gemini returned an empty response.")

    # Strip markdown code fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse Gemini JSON payload: %s", text[:300])
        raise GeminiServiceError(
            "AI response could not be parsed into structured fields. Please try again."
        ) from exc

    if not isinstance(parsed, dict):
        raise GeminiServiceError("AI response did not return a JSON object.")
    return parsed


def _extract_grounding_sources(response_json: dict[str, Any]) -> list[dict[str, str]]:
    """Extract verified web source citations from Gemini groundingMetadata."""
    sources: list[dict[str, str]] = []
    seen_uris: set[str] = set()

    candidates = response_json.get("candidates") or []
    if not candidates:
        return sources

    metadata = candidates[0].get("groundingMetadata") or {}
    for chunk in metadata.get("groundingChunks") or []:
        web = chunk.get("web") or {}
        uri = clean_str(web.get("uri"))
        title = clean_str(web.get("title")) or uri
        if not uri or uri in seen_uris:
            continue
        safe_uri, err = validate_http_url(uri, "Source URL")
        if not err and safe_uri:
            seen_uris.add(safe_uri)
            sources.append({"title": title, "uri": safe_uri})
    return sources[:6]


def _normalize_enum(value: str, allowed: tuple[str, ...], fallback: str) -> str:
    cleaned = clean_str(value)
    for item in allowed:
        if item.lower() == cleaned.lower():
            return item
    for item in allowed:
        if cleaned and (cleaned.lower() in item.lower() or item.lower() in cleaned.lower()):
            return item
    return fallback


class GeminiService:
    """Client for Gemini API institutional enrichment and outreach intelligence."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        use_search_grounding: str = "auto",
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.model = (model or "gemini-3.5-flash-lite").strip()
        self.use_search_grounding = (use_search_grounding or "auto").strip().lower()

    @classmethod
    def from_app_config(cls) -> "GeminiService":
        api_key = (current_app.config.get("GEMINI_API_KEY") or "").strip()
        model = (current_app.config.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
        grounding = (
            current_app.config.get("GEMINI_USE_SEARCH_GROUNDING") or "auto"
        ).strip().lower()

        # In local development, pick up .env edits without requiring a manual restart
        if not api_key and current_app.debug and not current_app.testing:
            env_values = dotenv_values(BASE_DIR / ".env")
            api_key = (env_values.get("GEMINI_API_KEY") or "").strip()
            if env_values.get("GEMINI_MODEL"):
                model = (env_values.get("GEMINI_MODEL") or model).strip()
            if env_values.get("GEMINI_USE_SEARCH_GROUNDING"):
                grounding = (
                    env_values.get("GEMINI_USE_SEARCH_GROUNDING") or grounding
                ).strip().lower()

        if not api_key:
            raise GeminiConfigError(
                "GEMINI_API_KEY is not configured. Add your Google Gemini API key to .env to enable AI Auto-Fill."
            )
        return cls(api_key=api_key, model=model, use_search_grounding=grounding)

    def _call_gemini(
        self,
        prompt: str,
        model_name: str,
        attach_search_tool: bool,
        timeout: int = 30,
    ) -> tuple[dict[str, Any], list[dict[str, str]], int]:
        url = f"{GEMINI_API_BASE}/{model_name}:generateContent"
        gen_config: dict[str, Any] = {"temperature": 0.1}
        body: dict[str, Any] = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": gen_config,
        }
        if attach_search_tool:
            body["tools"] = [{"google_search": {}}]
        else:
            gen_config["responseMimeType"] = "application/json"

        try:
            resp = requests.post(
                url,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.api_key,
                },
                json=body,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise GeminiServiceError(
                "Unable to reach Google Gemini API. Check your internet connection."
            ) from exc

        try:
            payload = resp.json()
        except ValueError as exc:
            raise GeminiServiceError("Invalid response received from Gemini API.") from exc

        if resp.status_code != 200:
            err_msg = payload.get("error", {}).get("message") or f"HTTP {resp.status_code}"
            return {"_error": err_msg}, [], resp.status_code

        candidates = payload.get("candidates") or []
        if not candidates:
            raise GeminiServiceError("No results returned by Gemini AI.")

        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "\n".join(p.get("text", "") for p in parts if p.get("text"))
        parsed = _extract_json_object(text)
        sources = _extract_grounding_sources(payload)
        return parsed, sources, 200

    def _generate_grounded(
        self,
        prompt: str,
        web_query: str = "",
        website_url: str = "",
        contact_name: str = "",
        timeout: int = 30,
    ) -> tuple[dict[str, Any], list[dict[str, str]], dict[str, Any]]:
        empty_ctx: dict[str, Any] = {
            "context_text": "",
            "sources": [],
            "extracted_emails": [],
            "extracted_phones": [],
            "openalex_faculty": [],
            "resolved_website": "",
        }
        if self.use_search_grounding in {"auto", "true"}:
            parsed, sources, status = self._call_gemini(
                prompt, self.model, attach_search_tool=True, timeout=timeout
            )
            if status == 200:
                return parsed, sources, empty_ctx
            if self.use_search_grounding == "true" or status not in {400, 403, 404, 429}:
                raise GeminiServiceError(f"Gemini API error: {parsed.get('_error')}")
            logger.info(
                "Gemini search grounding returned HTTP %s; falling back to public web lookup + standard Gemini.",
                status,
            )

        # Free-tier / fallback path: gather live public web context & extract via standard Gemini
        web_ctx = (
            gather_public_web_context(
                web_query, website_url=website_url, contact_name=contact_name
            )
            if (web_query or website_url)
            else empty_ctx
        )
        context_block = web_ctx.get("context_text", "")
        enriched_prompt = prompt
        if context_block:
            enriched_prompt = (
                f"{prompt}\n\n"
                'RETRIEVED PUBLIC WEB CONTEXT (extract verified details from this context; leave unverified fields as ""):\n'
                f"{context_block}"
            )

        candidate_models = []
        for m in (
            self.model,
            "gemini-3.5-flash-lite",
            "gemini-3.6-flash",
            "gemini-3.1-flash-lite",
        ):
            if m and m not in candidate_models:
                candidate_models.append(m)

        last_err = "Unknown Gemini error"
        for m_name in candidate_models:
            parsed, _, status = self._call_gemini(
                enriched_prompt, m_name, attach_search_tool=False, timeout=timeout
            )
            if status == 200:
                return parsed, web_ctx.get("sources", []), web_ctx
            last_err = parsed.get("_error", f"HTTP {status}")
            if status not in {404, 429}:
                break

        raise GeminiServiceError(f"Gemini API error: {last_err}")

    def _sanitize_contact(
        self, raw: dict[str, Any], allowed_designations: tuple[str, ...]
    ) -> dict[str, str] | None:
        full_name = clean_str(raw.get("full_name"))
        if len(full_name) < 2:
            return None

        email, email_err = validate_email_field(raw.get("email"), "Email", required=False)
        phone, phone_err = validate_phone_field(raw.get("phone"), "Phone", required=False)
        linkedin_url, url_err = validate_http_url(raw.get("linkedin_url"), "LinkedIn")

        return {
            "full_name": full_name,
            "designation": _normalize_enum(
                raw.get("designation", ""),
                allowed_designations,
                "Other Institutional Representative",
            ),
            "department": clean_str(raw.get("department")),
            "email": "" if email_err else email,
            "phone": "" if phone_err else phone,
            "linkedin_url": "" if url_err else linkedin_url,
            "notes": clean_str(raw.get("notes")),
        }

    def lookup_institution_and_contacts(
        self,
        institution_name: str,
        city_hint: str = "",
        institution_types: tuple[str, ...] = (),
        contact_designations: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """Look up public institutional details and publicly listed faculty/TPO contacts."""
        query_name = clean_str(institution_name)
        hint = f" (Location hint: {clean_str(city_hint)})" if clean_str(city_hint) else ""

        prompt = f"""You are an accurate institutional research assistant for an educational outreach CRM.
Use Google Search to find ONLY verified, publicly available information for the institution:
"{query_name}"{hint}

CRITICAL RULES:
1. NEVER guess, invent, or fabricate any phone number, email address, website, address, or person's name.
2. If a field cannot be verified from public search results, return an empty string "".
3. For contacts, include ONLY publicly listed officials such as Training & Placement Officer (TPO), Placement Coordinator, Principal, College Director, Dean, HOD, or Professor found on official public pages. Leave their phone/email as "" if not publicly published.
4. Map "institution_type" strictly to one of: {", ".join(institution_types)}.
5. Map each contact's "designation" strictly to one of: {", ".join(contact_designations)}.

Return ONLY a valid JSON object (no markdown commentary outside JSON) with this exact schema:
{{
  "institution": {{
    "name": "Official full institution name",
    "institution_type": "One of the allowed institution types",
    "university_affiliation": "Affiliating university or Autonomous/Deemed status, or empty string",
    "city": "City name",
    "state": "State/Province name",
    "website": "Official https:// website URL or empty string",
    "address": "Official campus street address or empty string",
    "email": "Official public institution/admissions/placement email or empty string",
    "phone": "Official public campus/office phone number or empty string",
    "notes": "Brief 1-2 sentence verified summary (accreditation, notable programs, established year)"
  }},
  "contacts": [
    {{
      "full_name": "Publicly listed official/professor full name",
      "designation": "One of the allowed designations",
      "department": "Department or Placement Cell",
      "email": "Official published email or empty string",
      "phone": "Official published office/TPO phone or empty string",
      "linkedin_url": "Public LinkedIn URL if verified or empty string",
      "notes": "Role context from public source"
    }}
  ]
}}"""

        web_query = f"{query_name} {clean_str(city_hint)}".strip()
        raw, sources, web_ctx = self._generate_grounded(prompt, web_query=web_query)
        raw_inst = raw.get("institution") if isinstance(raw.get("institution"), dict) else raw

        website, url_err = validate_http_url(
            raw_inst.get("website") or web_ctx.get("resolved_website"), "Website"
        )
        extracted_emails = web_ctx.get("extracted_emails") or []
        extracted_phones = web_ctx.get("extracted_phones") or []

        raw_email = raw_inst.get("email") or (
            extracted_emails[0]["value"] if extracted_emails else ""
        )
        raw_phone = raw_inst.get("phone") or (
            extracted_phones[0]["value"] if extracted_phones else ""
        )
        email, email_err = validate_email_field(raw_email, "Email", required=False)
        phone, phone_err = validate_phone_field(raw_phone, "Phone", required=False)

        institution = {
            "name": clean_str(raw_inst.get("name")) or query_name,
            "institution_type": _normalize_enum(
                raw_inst.get("institution_type", ""),
                institution_types,
                "Other",
            ),
            "university_affiliation": clean_str(raw_inst.get("university_affiliation")),
            "city": clean_str(raw_inst.get("city")),
            "state": clean_str(raw_inst.get("state")),
            "website": "" if url_err else website,
            "address": clean_str(raw_inst.get("address")),
            "email": "" if email_err else email,
            "phone": "" if phone_err else phone,
            "notes": clean_str(raw_inst.get("notes")),
        }

        contacts: list[dict[str, str]] = []
        raw_contacts = raw.get("contacts")
        if isinstance(raw_contacts, list):
            for item in raw_contacts[:5]:
                if isinstance(item, dict):
                    cleaned = self._sanitize_contact(item, contact_designations)
                    if cleaned:
                        contacts.append(cleaned)

        seen_names = {c["full_name"].lower() for c in contacts}

        # Supplement with verified official placement/contact desk if extracted from website
        placement_email = next(
            (
                e["value"]
                for e in extracted_emails
                if any(k in (e["value"] + " " + e["context"]).lower() for k in ("placement", "tpo", "career"))
            ),
            "",
        )
        placement_phone = next(
            (
                p["value"]
                for p in extracted_phones
                if any(k in p["context"].lower() for k in ("placement", "tpo", "career"))
            ),
            "",
        )
        if (placement_email or placement_phone) and "training & placement cell" not in seen_names:
            desk = self._sanitize_contact(
                {
                    "full_name": "Training & Placement Cell",
                    "designation": "Training and Placement Officer",
                    "department": "Training & Placement Cell",
                    "email": placement_email,
                    "phone": placement_phone,
                    "notes": "Extracted from official institution website.",
                },
                contact_designations,
            )
            if desk:
                contacts.append(desk)
                seen_names.add(desk["full_name"].lower())

        # Supplement with verified OpenAlex affiliated faculty if fewer than 3 contacts found
        for fac in web_ctx.get("openalex_faculty") or []:
            if len(contacts) >= 5:
                break
            fname = clean_str(fac.get("full_name"))
            if fname and fname.lower() not in seen_names:
                sanitized_fac = self._sanitize_contact(
                    {
                        "full_name": fname,
                        "designation": fac.get("designation", "Professor"),
                        "department": fac.get("department", ""),
                        "notes": "Affiliated faculty verified via OpenAlex.",
                    },
                    contact_designations,
                )
                if sanitized_fac:
                    contacts.append(sanitized_fac)
                    seen_names.add(fname.lower())

        return {
            "institution": institution,
            "contacts": contacts[:5],
            "sources": sources,
        }

    def lookup_contact(
        self,
        institution_name: str,
        city: str = "",
        state: str = "",
        institution_website: str = "",
        contact_name: str = "",
        designation_hint: str = "",
        contact_designations: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        """Look up a specific or primary publicly listed faculty/TPO contact at an institution."""
        location = ", ".join(p for p in [clean_str(city), clean_str(state)] if p)
        target_person = clean_str(contact_name)
        desig_hint = clean_str(designation_hint)

        prompt = f"""You are an institutional contact researcher for an educational outreach CRM.
Find publicly listed official contact information at:
Institution: "{clean_str(institution_name)}" ({location or "India/Global"})
Official website: "{clean_str(institution_website) or 'Unknown'}"
Target person name (if provided): "{target_person or "Primary Training & Placement Officer, Principal, Director, or HOD"}"
Target designation hint: "{desig_hint or "Any key academic or placement official"}"

CRITICAL RULES:
1. NEVER fabricate or guess personal phone numbers or emails.
2. Extract ONLY publicly listed official contact details (official faculty page, placement cell page, contact page, or public directory in the retrieved context). Leave unverified fields as "".
3. In "contact", return the best match for the target person/designation (if an official placement/contact email or office phone is published on the college's pages for that office/person, include it).
4. In "candidates", list up to 5 publicly listed officials (TPO, Placement Coordinator, Director, Principal, Dean, HOD, or Professor) found in the retrieved context, even if the target person was not found.
5. Map "designation" strictly to one of: {", ".join(contact_designations)}.

Return ONLY a valid JSON object:
{{
  "contact": {{
    "full_name": "Verified full name or empty string",
    "designation": "One of the allowed designations",
    "department": "Department or office name",
    "email": "Official published email or empty string",
    "phone": "Official published phone number or empty string",
    "linkedin_url": "Public LinkedIn URL or empty string",
    "notes": "Brief verified profile note"
  }},
  "candidates": [
    {{
      "full_name": "Publicly listed official full name",
      "designation": "One of the allowed designations",
      "department": "Department or office name",
      "email": "Official published email or empty string",
      "phone": "Official published phone number or empty string",
      "linkedin_url": "Public LinkedIn URL or empty string",
      "notes": "Role context"
    }}
  ]
}}"""

        web_query = f"{clean_str(institution_name)} {location} {target_person or 'TPO Placement Officer Principal'}".strip()
        raw, sources, web_ctx = self._generate_grounded(
            prompt,
            web_query=web_query,
            website_url=institution_website,
            contact_name=target_person,
        )
        raw_contact = raw.get("contact") if isinstance(raw.get("contact"), dict) else raw
        sanitized = self._sanitize_contact(raw_contact, contact_designations) or {
            "full_name": target_person,
            "designation": _normalize_enum(
                desig_hint, contact_designations, "Other Institutional Representative"
            ),
            "department": "",
            "email": "",
            "phone": "",
            "linkedin_url": "",
            "notes": clean_str(raw_contact.get("notes")) if isinstance(raw_contact, dict) else "",
        }

        candidates: list[dict[str, str]] = []
        seen_cand: set[str] = set()
        if isinstance(raw.get("candidates"), list):
            for item in raw["candidates"][:5]:
                if isinstance(item, dict):
                    cleaned = self._sanitize_contact(item, contact_designations)
                    if cleaned and cleaned["full_name"].lower() not in seen_cand:
                        candidates.append(cleaned)
                        seen_cand.add(cleaned["full_name"].lower())

        extracted_emails = web_ctx.get("extracted_emails") or []
        extracted_phones = web_ctx.get("extracted_phones") or []

        # Supplement candidates with official Placement/Contact office & OpenAlex faculty if sparse
        if (extracted_emails or extracted_phones) and "official placement / contact office" not in seen_cand:
            pref_email = next(
                (
                    e["value"]
                    for e in extracted_emails
                    if any(k in (e["value"] + " " + e["context"]).lower() for k in ("placement", "tpo", "dean", "hod"))
                ),
                extracted_emails[0]["value"] if extracted_emails else "",
            )
            pref_phone = next(
                (
                    p["value"]
                    for p in extracted_phones
                    if any(k in p["context"].lower() for k in ("placement", "tpo", "dean", "hod"))
                ),
                extracted_phones[0]["value"] if extracted_phones else "",
            )
            office_cand = self._sanitize_contact(
                {
                    "full_name": "Official Placement / Contact Office",
                    "designation": "Training and Placement Officer",
                    "department": "Training & Placement / Administration",
                    "email": pref_email,
                    "phone": pref_phone,
                    "notes": "Extracted directly from the institution's public website.",
                },
                contact_designations,
            )
            if office_cand:
                candidates.append(office_cand)
                seen_cand.add(office_cand["full_name"].lower())

        for fac in web_ctx.get("openalex_faculty") or []:
            if len(candidates) >= 6:
                break
            fname = clean_str(fac.get("full_name"))
            if fname and fname.lower() not in seen_cand:
                sanitized_fac = self._sanitize_contact(
                    {
                        "full_name": fname,
                        "designation": fac.get("designation", "Professor"),
                        "department": fac.get("department", ""),
                        "notes": "Affiliated professor/researcher listed on OpenAlex.",
                    },
                    contact_designations,
                )
                if sanitized_fac:
                    candidates.append(sanitized_fac)
                    seen_cand.add(fname.lower())

        return {
            "contact": sanitized,
            "candidates": candidates[:6],
            "extracted_channels": {
                "emails": extracted_emails[:6],
                "phones": extracted_phones[:6],
            },
            "sources": sources,
        }
