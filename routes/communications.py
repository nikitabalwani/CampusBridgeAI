"""WhatsApp Integration (Module 7) & Gemini AI Assistant (Module 9) Blueprint."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from services.auth_helpers import (
    can_access_lead,
    can_access_record,
    is_admin,
    login_required,
)
from services.firebase_service import get_data_store, log_activity, utc_now_iso
from services.gemini_service import (
    GeminiConfigError,
    GeminiService,
    GeminiServiceError,
)
from services.validators import clean_str
from services.whatsapp_service import build_wa_me_url

communications_bp = Blueprint("communications", __name__, url_prefix="/outreach")


def _load_crm_context(
    store,
    user: dict[str, Any],
    institution_id: str = "",
    contact_id: str = "",
    lead_id: str = "",
) -> tuple[dict | None, dict | None, dict | None]:
    lead = None
    if lead_id:
        lead_doc = store.get_doc("leads", lead_id)
        if lead_doc:
            if not can_access_lead(lead_doc, user):
                abort(403)
            lead = lead_doc
            institution_id = institution_id or lead.get("institution_id", "")
            contact_id = contact_id or lead.get("contact_id", "")

    contact = store.get_doc("contacts", contact_id) if contact_id else None
    if contact and not institution_id:
        institution_id = contact.get("institution_id", "")
    institution = store.get_doc("institutions", institution_id) if institution_id else None
    return institution, contact, lead


def _handle_gemini_error(exc: Exception):
    if isinstance(exc, GeminiConfigError):
        return jsonify({"error": str(exc), "config_missing": True}), 503
    return jsonify({"error": str(exc)}), 502


# ==========================================================
# MODULE 7: WHATSAPP CLICK-TO-CHAT INTEGRATION
# ==========================================================


@communications_bp.route("/whatsapp", methods=["GET"])
@login_required
def whatsapp_hub():
    store = get_data_store()
    user = g.current_user
    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    leads = [l for l in store.list_docs("leads") if can_access_lead(l, user)]

    q = clean_str(request.args.get("q")).lower()
    status_filter = clean_str(request.args.get("status"))

    records = [
        c
        for c in store.list_docs("communications")
        if c.get("channel") == "whatsapp" and can_access_record(c, user)
    ]

    filtered = []
    for rec in records:
        if status_filter and rec.get("status") != status_filter:
            continue
        if q:
            haystack = " ".join(
                [
                    rec.get("institution_name", ""),
                    rec.get("contact_name", ""),
                    rec.get("recipient_phone", ""),
                    rec.get("message", ""),
                    rec.get("status", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(rec)

    pre_inst_id = clean_str(request.args.get("institution_id"))
    pre_contact_id = clean_str(request.args.get("contact_id"))
    pre_lead_id = clean_str(request.args.get("lead_id"))
    pre_message = clean_str(request.args.get("message"))

    inst, contact, lead = _load_crm_context(
        store, user, pre_inst_id, pre_contact_id, pre_lead_id
    )
    pre_phone = (contact or {}).get("phone") or (inst or {}).get("phone") or ""

    return render_template(
        "communications/whatsapp.html",
        records=filtered,
        total_count=len(records),
        institutions=institutions,
        contacts=contacts,
        leads=leads,
        pre_institution_id=inst["id"] if inst else "",
        pre_contact_id=contact["id"] if contact else "",
        pre_lead_id=lead["id"] if lead else "",
        pre_phone=pre_phone,
        pre_message=pre_message,
        q=request.args.get("q", ""),
        status_filter=status_filter,
    )


@communications_bp.route("/whatsapp/preview", methods=["POST"])
@login_required
def whatsapp_preview():
    data = request.get_json(silent=True) or {}
    phone = clean_str(data.get("phone"))
    message = clean_str(data.get("message"))
    wa_url, digits, err = build_wa_me_url(
        phone, message, current_app.config["DEFAULT_COUNTRY_CODE"]
    )
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"wa_me_url": wa_url, "normalized_phone": digits}), 200


@communications_bp.route("/whatsapp/generate", methods=["POST"])
@login_required
def whatsapp_generate():
    data = request.get_json(silent=True) or {}
    store = get_data_store()
    inst, contact, lead = _load_crm_context(
        store,
        g.current_user,
        clean_str(data.get("institution_id")),
        clean_str(data.get("contact_id")),
        clean_str(data.get("lead_id")),
    )

    inst_name = (inst or {}).get("name") or clean_str(data.get("institution_name")) or "your institution"
    contact_name = (contact or {}).get("full_name") or clean_str(data.get("contact_name"))
    designation = (contact or {}).get("designation") or ""
    purpose = clean_str(data.get("purpose")) or "Initial Outreach"
    custom_context = clean_str(data.get("custom_context"))
    lead_status = (lead or {}).get("status", "")

    try:
        gemini = GeminiService.from_app_config()
        res = gemini.generate_whatsapp_message(
            institution_name=inst_name,
            contact_name=contact_name,
            designation=designation,
            purpose=purpose,
            lead_status=lead_status,
            custom_context=custom_context,
            sender_name=g.current_user["full_name"],
        )
    except (GeminiConfigError, GeminiServiceError) as exc:
        return _handle_gemini_error(exc)

    phone = clean_str(data.get("phone")) or (contact or {}).get("phone") or (inst or {}).get("phone") or ""
    wa_url = ""
    normalized_phone = ""
    if phone and res.get("message"):
        built, digits, err = build_wa_me_url(
            phone, res["message"], current_app.config["DEFAULT_COUNTRY_CODE"]
        )
        if not err:
            wa_url = built
            normalized_phone = digits

    return (
        jsonify(
            {
                "message": res["message"],
                "wa_me_url": wa_url,
                "normalized_phone": normalized_phone,
            }
        ),
        200,
    )


@communications_bp.route("/whatsapp/save", methods=["POST"])
@login_required
def whatsapp_save():
    store = get_data_store()
    user = g.current_user

    inst_id = clean_str(request.form.get("institution_id"))
    contact_id = clean_str(request.form.get("contact_id"))
    lead_id = clean_str(request.form.get("lead_id"))
    recipient_phone = clean_str(request.form.get("recipient_phone"))
    message = clean_str(request.form.get("message"))
    status = clean_str(request.form.get("status")) or "Drafted"
    purpose = clean_str(request.form.get("purpose")) or "Outreach"

    if status not in current_app.config["WHATSAPP_STATUSES"]:
        flash("Invalid WhatsApp communication status.", "danger")
        return redirect(url_for("communications.whatsapp_hub"))

    wa_url, digits, err = build_wa_me_url(
        recipient_phone, message, current_app.config["DEFAULT_COUNTRY_CODE"]
    )
    if err:
        flash(err, "danger")
        return redirect(url_for("communications.whatsapp_hub"))

    inst, contact, lead = _load_crm_context(store, user, inst_id, contact_id, lead_id)

    record = store.create_doc(
        "communications",
        {
            "channel": "whatsapp",
            "institution_id": inst["id"] if inst else "",
            "institution_name": inst.get("name", "") if inst else "",
            "contact_id": contact["id"] if contact else "",
            "contact_name": contact.get("full_name", "") if contact else "",
            "lead_id": lead["id"] if lead else "",
            "lead_title": lead.get("title", "") if lead else "",
            "purpose": purpose,
            "recipient_phone": recipient_phone,
            "normalized_phone": digits,
            "message": message,
            "wa_me_url": wa_url,
            "status": status,
            "assigned_to": user["uid"],
            "assigned_to_name": user["full_name"],
            "created_by": user["uid"],
            "created_by_name": user["full_name"],
        },
    )

    if lead:
        history = list(lead.get("history") or [])
        history.append(
            {
                "timestamp": utc_now_iso(),
                "actor_uid": user["uid"],
                "actor_name": user["full_name"],
                "event_type": "whatsapp_logged",
                "details": f"Saved WhatsApp outreach ({status}) to {digits}.",
            }
        )
        store.update_doc("leads", lead["id"], {"history": history})

    log_activity(
        actor=user,
        action="whatsapp_log",
        entity_type="communication",
        entity_id=record["id"],
        summary=f"Saved WhatsApp communication ({status}) for {record['contact_name'] or digits}.",
    )
    flash("WhatsApp communication record saved.", "success")
    return redirect(url_for("communications.whatsapp_hub"))


@communications_bp.route("/whatsapp/<comm_id>/status", methods=["POST"])
@login_required
def whatsapp_update_status(comm_id: str):
    store = get_data_store()
    record = store.get_doc("communications", comm_id)
    if not record or record.get("channel") != "whatsapp":
        flash("Communication record not found.", "warning")
        return redirect(url_for("communications.whatsapp_hub"))
    if not can_access_record(record, g.current_user):
        abort(403)

    new_status = clean_str(request.form.get("status"))
    if new_status not in current_app.config["WHATSAPP_STATUSES"]:
        flash("Invalid status selected.", "danger")
        return redirect(url_for("communications.whatsapp_hub"))

    store.update_doc("communications", comm_id, {"status": new_status})
    log_activity(
        actor=g.current_user,
        action="whatsapp_status",
        entity_type="communication",
        entity_id=comm_id,
        summary=f"Updated WhatsApp message status to '{new_status}'.",
    )
    flash(f"WhatsApp record status updated to '{new_status}'.", "success")
    return redirect(url_for("communications.whatsapp_hub"))


@communications_bp.route("/whatsapp/<comm_id>/delete", methods=["POST"])
@login_required
def whatsapp_delete(comm_id: str):
    store = get_data_store()
    record = store.get_doc("communications", comm_id)
    if not record or record.get("channel") != "whatsapp":
        flash("Communication record not found.", "warning")
        return redirect(url_for("communications.whatsapp_hub"))
    if (
        not is_admin(g.current_user)
        and record.get("created_by") != g.current_user["uid"]
    ):
        abort(403)

    store.delete_doc("communications", comm_id)
    log_activity(
        actor=g.current_user,
        action="delete",
        entity_type="communication",
        entity_id=comm_id,
        summary="Deleted WhatsApp communication record.",
    )
    flash("Communication record deleted.", "info")
    return redirect(url_for("communications.whatsapp_hub"))


# ==========================================================
# MODULE 9: GEMINI AI ASSISTANT WORKSPACE & APIs
# ==========================================================


@communications_bp.route("/ai", methods=["GET"])
@login_required
def ai_assistant():
    store = get_data_store()
    user = g.current_user
    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    leads = [l for l in store.list_docs("leads") if can_access_lead(l, user)]

    return render_template(
        "communications/ai_assistant.html",
        institutions=institutions,
        contacts=contacts,
        leads=leads,
        pre_lead_id=clean_str(request.args.get("lead_id")),
        pre_tab=clean_str(request.args.get("tab")) or "email",
    )


@communications_bp.route("/ai/email", methods=["POST"])
@login_required
def ai_generate_email():
    data = request.get_json(silent=True) or {}
    store = get_data_store()
    inst, contact, _ = _load_crm_context(
        store,
        g.current_user,
        clean_str(data.get("institution_id")),
        clean_str(data.get("contact_id")),
        clean_str(data.get("lead_id")),
    )
    inst_name = (inst or {}).get("name") or clean_str(data.get("institution_name")) or "Partner Institution"
    try:
        gemini = GeminiService.from_app_config()
        result = gemini.generate_email(
            institution_name=inst_name,
            contact_name=(contact or {}).get("full_name") or clean_str(data.get("contact_name")),
            designation=(contact or {}).get("designation", ""),
            purpose=clean_str(data.get("purpose")) or "Workshop Invitation",
            key_points=clean_str(data.get("key_points")),
            sender_name=g.current_user["full_name"],
        )
        return jsonify(result), 200
    except (GeminiConfigError, GeminiServiceError) as exc:
        return _handle_gemini_error(exc)


@communications_bp.route("/ai/whatsapp", methods=["POST"])
@login_required
def ai_generate_whatsapp():
    return whatsapp_generate()


@communications_bp.route("/ai/proposal", methods=["POST"])
@login_required
def ai_generate_proposal():
    data = request.get_json(silent=True) or {}
    topic = clean_str(data.get("topic"))
    if len(topic) < 3:
        return jsonify({"error": "Please enter a workshop topic (minimum 3 characters)."}), 400

    store = get_data_store()
    inst, _, _ = _load_crm_context(
        store, g.current_user, clean_str(data.get("institution_id"))
    )
    inst_name = (inst or {}).get("name") or clean_str(data.get("institution_name")) or "Partner Institution"

    try:
        gemini = GeminiService.from_app_config()
        result = gemini.generate_workshop_proposal(
            institution_name=inst_name,
            topic=topic,
            target_audience=clean_str(data.get("target_audience")) or "Undergraduate Engineering & Degree Students",
            duration=clean_str(data.get("duration")) or "1 Day (6 Hours)",
            extra_notes=clean_str(data.get("extra_notes")),
        )
        return jsonify(result), 200
    except (GeminiConfigError, GeminiServiceError) as exc:
        return _handle_gemini_error(exc)


@communications_bp.route("/ai/followup-suggestions", methods=["POST"])
@login_required
def ai_followup_suggestions():
    data = request.get_json(silent=True) or {}
    lead_id = clean_str(data.get("lead_id"))
    if not lead_id:
        return jsonify({"error": "Please select a lead first."}), 400

    store = get_data_store()
    inst, contact, lead = _load_crm_context(store, g.current_user, lead_id=lead_id)
    if not lead:
        return jsonify({"error": "Lead not found."}), 404

    try:
        gemini = GeminiService.from_app_config()
        result = gemini.generate_followup_suggestions(lead, inst, contact)
        return jsonify(result), 200
    except (GeminiConfigError, GeminiServiceError) as exc:
        return _handle_gemini_error(exc)


@communications_bp.route("/ai/lead-analysis", methods=["POST"])
@login_required
def ai_lead_analysis():
    data = request.get_json(silent=True) or {}
    lead_id = clean_str(data.get("lead_id"))
    if not lead_id:
        return jsonify({"error": "Please select a lead first."}), 400

    store = get_data_store()
    inst, contact, lead = _load_crm_context(store, g.current_user, lead_id=lead_id)
    if not lead:
        return jsonify({"error": "Lead not found."}), 404

    try:
        gemini = GeminiService.from_app_config()
        result = gemini.analyze_lead(lead, inst, contact)
        return jsonify(result), 200
    except (GeminiConfigError, GeminiServiceError) as exc:
        return _handle_gemini_error(exc)


@communications_bp.route("/ai/rewrite", methods=["POST"])
@login_required
def ai_rewrite_message():
    data = request.get_json(silent=True) or {}
    original_text = clean_str(data.get("original_text"))
    if len(original_text) < 5:
        return jsonify({"error": "Please enter a message to rewrite (minimum 5 characters)."}), 400

    try:
        gemini = GeminiService.from_app_config()
        result = gemini.rewrite_message(
            original_text=original_text,
            tone=clean_str(data.get("tone")) or "Formal Academic",
            channel=clean_str(data.get("channel")) or "Email",
        )
        return jsonify(result), 200
    except (GeminiConfigError, GeminiServiceError) as exc:
        return _handle_gemini_error(exc)


@communications_bp.route("/ai/meeting-notes", methods=["POST"])
@login_required
def ai_extract_meeting_notes():
    data = request.get_json(silent=True) or {}
    notes_text = clean_str(data.get("notes_text"))
    if len(notes_text) < 10:
        return (
            jsonify(
                {"error": "Please enter at least 10 characters of call or meeting notes."}
            ),
            400,
        )

    lead_id = clean_str(data.get("lead_id"))
    store = get_data_store()
    _, _, lead = _load_crm_context(store, g.current_user, lead_id=lead_id)

    try:
        gemini = GeminiService.from_app_config()
        result = gemini.extract_meeting_actions(
            notes_text=notes_text,
            lead=lead,
            allowed_statuses=current_app.config["LEAD_STATUSES"],
            allowed_priorities=current_app.config["FOLLOWUP_PRIORITIES"],
        )
    except (GeminiConfigError, GeminiServiceError) as exc:
        return _handle_gemini_error(exc)

    today = date.today()
    for item in result.get("action_items") or []:
        offset = int(item.get("days_from_today") or 2)
        item["due_date"] = (today + timedelta(days=offset)).isoformat()

    return jsonify(result), 200
