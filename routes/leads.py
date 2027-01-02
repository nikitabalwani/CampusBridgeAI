"""Lead Management Blueprint (Module 5)."""

from __future__ import annotations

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

from services.auth_helpers import can_access_lead, is_admin, login_required
from services.firebase_service import get_data_store, log_activity, utc_now_iso
from services.validators import clean_str, validate_iso_date

leads_bp = Blueprint("leads", __name__, url_prefix="/leads")


def _active_employees(store) -> list[dict[str, Any]]:
    return [u for u in store.list_docs("users") if u.get("is_active", True)]


def _history_entry(event_type: str, details: str) -> dict[str, str]:
    user = g.current_user
    return {
        "timestamp": utc_now_iso(),
        "actor_uid": user["uid"],
        "actor_name": user["full_name"],
        "event_type": event_type,
        "details": details,
    }


def _extract_lead_form(
    form_data, store, existing_lead: dict[str, Any] | None = None
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    title = clean_str(form_data.get("title"))
    institution_id = clean_str(form_data.get("institution_id"))
    contact_id = clean_str(form_data.get("contact_id"))
    status = clean_str(form_data.get("status")) or "New"
    notes = clean_str(form_data.get("notes"))

    if len(title) < 3:
        errors.append("Lead title is required (minimum 3 characters).")

    institution_name = ""
    if not institution_id:
        errors.append("Please select an institution.")
    else:
        inst = store.get_doc("institutions", institution_id)
        if not inst:
            errors.append("Selected institution does not exist.")
        else:
            institution_name = inst.get("name", "")

    contact_name = ""
    if contact_id:
        contact = store.get_doc("contacts", contact_id)
        if not contact:
            errors.append("Selected contact does not exist.")
        else:
            contact_name = contact.get("full_name", "")

    if status not in current_app.config["LEAD_STATUSES"]:
        errors.append("Invalid lead status selected.")

    next_followup_date, date_err = validate_iso_date(
        form_data.get("next_followup_date"), "Next follow-up date", required=False
    )
    if date_err:
        errors.append(date_err)

    # Role-based assignment control
    if is_admin(g.current_user):
        assigned_to = clean_str(form_data.get("assigned_to")) or g.current_user["uid"]
    else:
        assigned_to = (
            existing_lead.get("assigned_to")
            if existing_lead
            else g.current_user["uid"]
        ) or g.current_user["uid"]

    assignee_doc = store.get_doc("users", assigned_to)
    if not assignee_doc:
        errors.append("Assigned employee could not be found.")
        assigned_to_name = ""
    else:
        assigned_to_name = assignee_doc.get("full_name", "")

    payload = {
        "title": title,
        "institution_id": institution_id,
        "institution_name": institution_name,
        "contact_id": contact_id,
        "contact_name": contact_name,
        "status": status,
        "assigned_to": assigned_to,
        "assigned_to_name": assigned_to_name,
        "next_followup_date": next_followup_date,
        "notes": notes,
    }
    return payload, errors


@leads_bp.route("", methods=["GET"])
@login_required
def list_leads():
    store = get_data_store()
    user = g.current_user
    admin_view = is_admin(user)

    all_leads = store.list_docs("leads")
    scoped_leads = [l for l in all_leads if can_access_lead(l, user)]
    employees = _active_employees(store)

    q = clean_str(request.args.get("q")).lower()
    status_filter = clean_str(request.args.get("status"))
    assignee_filter = clean_str(request.args.get("assigned_to"))

    filtered = []
    for lead in scoped_leads:
        if status_filter and lead.get("status") != status_filter:
            continue
        if assignee_filter and lead.get("assigned_to") != assignee_filter:
            continue
        if q:
            haystack = " ".join(
                [
                    lead.get("title", ""),
                    lead.get("institution_name", ""),
                    lead.get("contact_name", ""),
                    lead.get("assigned_to_name", ""),
                    lead.get("status", ""),
                    lead.get("notes", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(lead)

    view_mode = clean_str(request.args.get("view")).lower()
    if view_mode not in {"table", "kanban"}:
        view_mode = "table"

    kanban_columns: dict[str, list[dict[str, Any]]] = {
        status: [] for status in current_app.config["LEAD_STATUSES"]
    }
    for lead in filtered:
        st = lead.get("status", "New")
        kanban_columns.setdefault(st, []).append(lead)

    return render_template(
        "leads/list.html",
        leads=filtered,
        kanban_columns=kanban_columns,
        view_mode=view_mode,
        employees=employees,
        admin_view=admin_view,
        q=request.args.get("q", ""),
        status_filter=status_filter,
        assignee_filter=assignee_filter,
        total_count=len(scoped_leads),
    )


@leads_bp.route("/create", methods=["GET", "POST"])
@login_required
def create_lead():
    store = get_data_store()
    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    employees = _active_employees(store)

    preselected_inst = clean_str(request.args.get("institution_id"))
    preselected_contact = clean_str(request.args.get("contact_id"))

    if request.method == "POST":
        payload, errors = _extract_lead_form(request.form, store)
        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "leads/form.html",
                    lead=payload,
                    institutions=institutions,
                    contacts=contacts,
                    employees=employees,
                    is_edit=False,
                ),
                400,
            )

        payload["created_by"] = g.current_user["uid"]
        payload["created_by_name"] = g.current_user["full_name"]
        payload["history"] = [
            _history_entry(
                "created",
                f"Lead created with status '{payload['status']}', assigned to {payload['assigned_to_name']}.",
            )
        ]

        created = store.create_doc("leads", payload)
        log_activity(
            actor=g.current_user,
            action="create",
            entity_type="lead",
            entity_id=created["id"],
            summary=f"Created lead '{created['title']}' for {created['institution_name']}.",
        )
        flash(f"Lead '{created['title']}' created successfully.", "success")
        return redirect(url_for("leads.detail_lead", lead_id=created["id"]))

    return render_template(
        "leads/form.html",
        lead={
            "institution_id": preselected_inst,
            "contact_id": preselected_contact,
            "status": "New",
            "assigned_to": g.current_user["uid"],
        },
        institutions=institutions,
        contacts=contacts,
        employees=employees,
        is_edit=False,
    )


@leads_bp.route("/<lead_id>", methods=["GET"])
@login_required
def detail_lead(lead_id: str):
    store = get_data_store()
    lead = store.get_doc("leads", lead_id)
    if not lead:
        flash("Lead not found.", "warning")
        return redirect(url_for("leads.list_leads"))
    if not can_access_lead(lead, g.current_user):
        abort(403)

    institution = (
        store.get_doc("institutions", lead["institution_id"])
        if lead.get("institution_id")
        else None
    )
    contact = (
        store.get_doc("contacts", lead["contact_id"])
        if lead.get("contact_id")
        else None
    )
    history = list(reversed(lead.get("history") or []))

    return render_template(
        "leads/detail.html",
        lead=lead,
        institution=institution,
        contact=contact,
        history=history,
    )


@leads_bp.route("/<lead_id>/edit", methods=["GET", "POST"])
@login_required
def edit_lead(lead_id: str):
    store = get_data_store()
    lead = store.get_doc("leads", lead_id)
    if not lead:
        flash("Lead not found.", "warning")
        return redirect(url_for("leads.list_leads"))
    if not can_access_lead(lead, g.current_user):
        abort(403)

    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    employees = _active_employees(store)

    if request.method == "POST":
        payload, errors = _extract_lead_form(request.form, store, existing_lead=lead)
        if errors:
            for err in errors:
                flash(err, "danger")
            payload["id"] = lead_id
            return (
                render_template(
                    "leads/form.html",
                    lead=payload,
                    institutions=institutions,
                    contacts=contacts,
                    employees=employees,
                    is_edit=True,
                ),
                400,
            )

        changes: list[str] = []
        if payload["status"] != lead.get("status"):
            changes.append(f"Status changed from '{lead.get('status')}' to '{payload['status']}'")
        if payload["assigned_to"] != lead.get("assigned_to"):
            changes.append(
                f"Reassigned from {lead.get('assigned_to_name')} to {payload['assigned_to_name']}"
            )
        if payload["next_followup_date"] != lead.get("next_followup_date"):
            changes.append(
                f"Next follow-up set to {payload['next_followup_date'] or 'None'}"
            )
        if not changes:
            changes.append("Updated lead details")

        history = list(lead.get("history") or [])
        history.append(_history_entry("updated", "; ".join(changes) + "."))
        payload["history"] = history

        store.update_doc("leads", lead_id, payload)
        log_activity(
            actor=g.current_user,
            action="update",
            entity_type="lead",
            entity_id=lead_id,
            summary=f"Updated lead '{payload['title']}': {'; '.join(changes)}.",
        )
        flash(f"Lead '{payload['title']}' updated.", "success")
        return redirect(url_for("leads.detail_lead", lead_id=lead_id))

    return render_template(
        "leads/form.html",
        lead=lead,
        institutions=institutions,
        contacts=contacts,
        employees=employees,
        is_edit=True,
    )


@leads_bp.route("/<lead_id>/status", methods=["POST"])
@login_required
def update_lead_status(lead_id: str):
    store = get_data_store()
    lead = store.get_doc("leads", lead_id)
    if not lead:
        flash("Lead not found.", "warning")
        return redirect(url_for("leads.list_leads"))
    if not can_access_lead(lead, g.current_user):
        abort(403)

    new_status = clean_str(request.form.get("status"))
    next_followup_date, date_err = validate_iso_date(
        request.form.get("next_followup_date"), "Next follow-up date", required=False
    )
    status_note = clean_str(request.form.get("status_note"))

    if new_status not in current_app.config["LEAD_STATUSES"]:
        flash("Invalid lead status.", "danger")
        return redirect(url_for("leads.detail_lead", lead_id=lead_id))
    if date_err:
        flash(date_err, "danger")
        return redirect(url_for("leads.detail_lead", lead_id=lead_id))

    old_status = lead.get("status", "New")
    details = f"Status changed from '{old_status}' to '{new_status}'."
    if next_followup_date:
        details += f" Follow-up: {next_followup_date}."
    if status_note:
        details += f" Note: {status_note}"

    history = list(lead.get("history") or [])
    history.append(_history_entry("status_change", details))

    updates: dict[str, Any] = {"status": new_status, "history": history}
    if "next_followup_date" in request.form:
        updates["next_followup_date"] = next_followup_date

    store.update_doc("leads", lead_id, updates)
    log_activity(
        actor=g.current_user,
        action="status_change",
        entity_type="lead",
        entity_id=lead_id,
        summary=f"Lead '{lead['title']}' moved from {old_status} to {new_status}.",
    )
    flash(f"Lead status updated to '{new_status}'.", "success")
    return redirect(url_for("leads.detail_lead", lead_id=lead_id))


@leads_bp.route("/<lead_id>/quick-move", methods=["POST"])
@login_required
def quick_move_lead(lead_id: str):
    """JSON endpoint used by the Kanban board to transition a lead's status."""
    store = get_data_store()
    lead = store.get_doc("leads", lead_id)
    if not lead:
        return jsonify({"error": "Lead not found."}), 404
    if not can_access_lead(lead, g.current_user):
        abort(403)

    data = request.get_json(silent=True) or {}
    new_status = clean_str(data.get("status"))
    if new_status not in current_app.config["LEAD_STATUSES"]:
        return jsonify({"error": "Invalid lead status."}), 400

    old_status = lead.get("status", "New")
    if old_status == new_status:
        return jsonify({"ok": True, "status": new_status}), 200

    history = list(lead.get("history") or [])
    history.append(
        _history_entry(
            "status_change", f"Kanban moved status from '{old_status}' to '{new_status}'."
        )
    )
    store.update_doc("leads", lead_id, {"status": new_status, "history": history})
    log_activity(
        actor=g.current_user,
        action="status_change",
        entity_type="lead",
        entity_id=lead_id,
        summary=f"Lead '{lead['title']}' moved from {old_status} to {new_status}.",
    )
    return jsonify({"ok": True, "status": new_status}), 200


@leads_bp.route("/<lead_id>/notes", methods=["POST"])
@login_required
def add_lead_note(lead_id: str):
    store = get_data_store()
    lead = store.get_doc("leads", lead_id)
    if not lead:
        flash("Lead not found.", "warning")
        return redirect(url_for("leads.list_leads"))
    if not can_access_lead(lead, g.current_user):
        abort(403)

    note_text = clean_str(request.form.get("note"))
    if not note_text:
        flash("Note content cannot be empty.", "warning")
        return redirect(url_for("leads.detail_lead", lead_id=lead_id))

    history = list(lead.get("history") or [])
    history.append(_history_entry("note", note_text))

    store.update_doc("leads", lead_id, {"history": history})
    log_activity(
        actor=g.current_user,
        action="add_note",
        entity_type="lead",
        entity_id=lead_id,
        summary=f"Added note to lead '{lead['title']}'.",
    )
    flash("Note added to lead timeline.", "success")
    return redirect(url_for("leads.detail_lead", lead_id=lead_id))


@leads_bp.route("/<lead_id>/delete", methods=["POST"])
@login_required
def delete_lead(lead_id: str):
    store = get_data_store()
    lead = store.get_doc("leads", lead_id)
    if not lead:
        flash("Lead not found.", "warning")
        return redirect(url_for("leads.list_leads"))

    if not is_admin(g.current_user) and lead.get("created_by") != g.current_user["uid"]:
        abort(403)

    title = lead.get("title", "Lead")
    store.delete_doc("leads", lead_id)
    log_activity(
        actor=g.current_user,
        action="delete",
        entity_type="lead",
        entity_id=lead_id,
        summary=f"Deleted lead '{title}'.",
    )
    flash(f"Lead '{title}' deleted.", "info")
    return redirect(url_for("leads.list_leads"))
