"""Contact Management Blueprint (Module 4)."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from services.auth_helpers import can_access_lead, login_required
from services.firebase_service import get_data_store, log_activity
from services.gemini_service import (
    GeminiConfigError,
    GeminiService,
    GeminiServiceError,
)
from services.validators import (
    clean_str,
    validate_email_field,
    validate_http_url,
    validate_phone_field,
)

contacts_bp = Blueprint("contacts", __name__, url_prefix="/contacts")


def _extract_contact_form(form_data, store) -> tuple[dict[str, str], list[str]]:
    errors: list[str] = []
    full_name = clean_str(form_data.get("full_name"))
    institution_id = clean_str(form_data.get("institution_id"))
    designation = clean_str(form_data.get("designation"))
    department = clean_str(form_data.get("department"))
    notes = clean_str(form_data.get("notes"))

    if len(full_name) < 2:
        errors.append("Full name is required (minimum 2 characters).")

    institution_name = ""
    if not institution_id:
        errors.append("Please select an institution.")
    else:
        inst = store.get_doc("institutions", institution_id)
        if not inst:
            errors.append("Selected institution does not exist.")
        else:
            institution_name = inst.get("name", "")

    if designation not in current_app.config["CONTACT_DESIGNATIONS"]:
        errors.append("Please select a valid designation.")

    email, email_err = validate_email_field(
        form_data.get("email"), "Email address", required=False
    )
    if email_err:
        errors.append(email_err)

    phone, phone_err = validate_phone_field(
        form_data.get("phone"), "Phone number", required=False
    )
    if phone_err:
        errors.append(phone_err)

    linkedin_url, url_err = validate_http_url(
        form_data.get("linkedin_url"), "LinkedIn Profile"
    )
    if url_err:
        errors.append(url_err)

    payload = {
        "full_name": full_name,
        "institution_id": institution_id,
        "institution_name": institution_name,
        "designation": designation,
        "department": department,
        "email": email,
        "phone": phone,
        "linkedin_url": linkedin_url,
        "notes": notes,
    }
    return payload, errors


@contacts_bp.route("", methods=["GET"])
@login_required
def list_contacts():
    store = get_data_store()
    all_contacts = store.list_docs("contacts")
    institutions = store.list_docs("institutions")

    q = clean_str(request.args.get("q")).lower()
    institution_filter = clean_str(request.args.get("institution_id"))
    designation_filter = clean_str(request.args.get("designation"))

    filtered = []
    for contact in all_contacts:
        if institution_filter and contact.get("institution_id") != institution_filter:
            continue
        if designation_filter and contact.get("designation") != designation_filter:
            continue
        if q:
            haystack = " ".join(
                [
                    contact.get("full_name", ""),
                    contact.get("institution_name", ""),
                    contact.get("designation", ""),
                    contact.get("department", ""),
                    contact.get("email", ""),
                    contact.get("phone", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(contact)

    return render_template(
        "contacts/list.html",
        contacts=filtered,
        institutions=institutions,
        q=request.args.get("q", ""),
        institution_filter=institution_filter,
        designation_filter=designation_filter,
        total_count=len(all_contacts),
    )


@contacts_bp.route("/ai-autofill", methods=["POST"])
@login_required
def ai_autofill_contact():
    data = request.get_json(silent=True) or {}
    institution_id = clean_str(data.get("institution_id"))
    contact_name = clean_str(data.get("contact_name"))
    designation_hint = clean_str(data.get("designation_hint"))

    if not institution_id:
        return jsonify({"error": "Please select an institution first."}), 400

    store = get_data_store()
    institution = store.get_doc("institutions", institution_id)
    if not institution:
        return jsonify({"error": "Selected institution was not found."}), 404

    try:
        gemini = GeminiService.from_app_config()
        result = gemini.lookup_contact(
            institution_name=institution.get("name", ""),
            city=institution.get("city", ""),
            state=institution.get("state", ""),
            institution_website=institution.get("website", ""),
            contact_name=contact_name,
            designation_hint=designation_hint,
            contact_designations=current_app.config["CONTACT_DESIGNATIONS"],
        )
    except GeminiConfigError as exc:
        return jsonify({"error": str(exc), "config_missing": True}), 503
    except GeminiServiceError as exc:
        return jsonify({"error": str(exc)}), 502

    return jsonify(result), 200


@contacts_bp.route("/create", methods=["GET", "POST"])
@login_required
def create_contact():
    store = get_data_store()
    institutions = store.list_docs("institutions")
    preselected_inst = clean_str(request.args.get("institution_id"))

    if request.method == "POST":
        payload, errors = _extract_contact_form(request.form, store)
        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "contacts/form.html",
                    contact=payload,
                    institutions=institutions,
                    is_edit=False,
                ),
                400,
            )

        payload["created_by"] = g.current_user["uid"]
        payload["created_by_name"] = g.current_user["full_name"]
        created = store.create_doc("contacts", payload)

        log_activity(
            actor=g.current_user,
            action="create",
            entity_type="contact",
            entity_id=created["id"],
            summary=f"Added contact '{created['full_name']}' ({created['designation']}) at {created['institution_name']}.",
        )
        flash(f"Contact '{created['full_name']}' added successfully.", "success")
        return redirect(url_for("contacts.detail_contact", contact_id=created["id"]))

    return render_template(
        "contacts/form.html",
        contact={"institution_id": preselected_inst},
        institutions=institutions,
        is_edit=False,
    )


@contacts_bp.route("/<contact_id>", methods=["GET"])
@login_required
def detail_contact(contact_id: str):
    store = get_data_store()
    contact = store.get_doc("contacts", contact_id)
    if not contact:
        flash("Contact not found.", "warning")
        return redirect(url_for("contacts.list_contacts"))

    institution = (
        store.get_doc("institutions", contact["institution_id"])
        if contact.get("institution_id")
        else None
    )
    leads = [
        l
        for l in store.list_docs("leads")
        if l.get("contact_id") == contact_id and can_access_lead(l, g.current_user)
    ]

    return render_template(
        "contacts/detail.html",
        contact=contact,
        institution=institution,
        leads=leads,
    )


@contacts_bp.route("/<contact_id>/edit", methods=["GET", "POST"])
@login_required
def edit_contact(contact_id: str):
    store = get_data_store()
    contact = store.get_doc("contacts", contact_id)
    if not contact:
        flash("Contact not found.", "warning")
        return redirect(url_for("contacts.list_contacts"))

    institutions = store.list_docs("institutions")

    if request.method == "POST":
        payload, errors = _extract_contact_form(request.form, store)
        if errors:
            for err in errors:
                flash(err, "danger")
            payload["id"] = contact_id
            return (
                render_template(
                    "contacts/form.html",
                    contact=payload,
                    institutions=institutions,
                    is_edit=True,
                ),
                400,
            )

        updated = store.update_doc("contacts", contact_id, payload)
        if updated and updated["full_name"] != contact.get("full_name"):
            for lead in store.list_docs("leads"):
                if lead.get("contact_id") == contact_id:
                    store.update_doc(
                        "leads", lead["id"], {"contact_name": updated["full_name"]}
                    )

        log_activity(
            actor=g.current_user,
            action="update",
            entity_type="contact",
            entity_id=contact_id,
            summary=f"Updated contact '{payload['full_name']}'.",
        )
        flash(f"Contact '{payload['full_name']}' updated.", "success")
        return redirect(url_for("contacts.detail_contact", contact_id=contact_id))

    return render_template(
        "contacts/form.html",
        contact=contact,
        institutions=institutions,
        is_edit=True,
    )


@contacts_bp.route("/<contact_id>/delete", methods=["POST"])
@login_required
def delete_contact(contact_id: str):
    store = get_data_store()
    contact = store.get_doc("contacts", contact_id)
    if not contact:
        flash("Contact not found.", "warning")
        return redirect(url_for("contacts.list_contacts"))

    name = contact.get("full_name", "Contact")
    for lead in store.list_docs("leads"):
        if lead.get("contact_id") == contact_id:
            store.update_doc(
                "leads",
                lead["id"],
                {"contact_id": "", "contact_name": f"{name} (Removed)"},
            )

    store.delete_doc("contacts", contact_id)
    log_activity(
        actor=g.current_user,
        action="delete",
        entity_type="contact",
        entity_id=contact_id,
        summary=f"Deleted contact '{name}'.",
    )
    flash(f"Contact '{name}' deleted.", "info")
    return redirect(url_for("contacts.list_contacts"))
