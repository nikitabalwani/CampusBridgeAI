"""Follow-up Management Blueprint (Module 6)."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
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
from services.validators import clean_str, validate_iso_date

followups_bp = Blueprint("followups", __name__, url_prefix="/followups")

TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def _today_iso() -> str:
    return date.today().isoformat()


def _active_employees(store) -> list[dict[str, Any]]:
    return [u for u in store.list_docs("users") if u.get("is_active", True)]


def _annotate_followup(item: dict[str, Any], today_str: str) -> dict[str, Any]:
    copy = dict(item)
    due = copy.get("due_date", "")
    is_completed = copy.get("status") == "Completed"
    copy["is_overdue"] = bool(not is_completed and due and due < today_str)
    copy["is_due_today"] = bool(not is_completed and due and due == today_str)
    return copy


def _extract_followup_form(
    form_data, store, existing: dict[str, Any] | None = None
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    title = clean_str(form_data.get("title"))
    institution_id = clean_str(form_data.get("institution_id"))
    contact_id = clean_str(form_data.get("contact_id"))
    lead_id = clean_str(form_data.get("lead_id"))
    priority = clean_str(form_data.get("priority")) or "Medium"
    status = clean_str(form_data.get("status")) or "Pending"
    reminder_time = clean_str(form_data.get("reminder_time"))
    reminder_note = clean_str(form_data.get("reminder_note"))

    if len(title) < 3:
        errors.append("Follow-up title is required (minimum 3 characters).")

    due_date, date_err = validate_iso_date(
        form_data.get("due_date"), "Follow-up date", required=True
    )
    if date_err:
        errors.append(date_err)

    if reminder_time and not TIME_RE.match(reminder_time):
        errors.append("Reminder time must be in HH:MM (24-hour) format.")

    if priority not in current_app.config["FOLLOWUP_PRIORITIES"]:
        errors.append("Please select a valid priority.")

    if status not in current_app.config["FOLLOWUP_STATUSES"]:
        errors.append("Please select a valid follow-up status.")

    lead_title = ""
    if lead_id:
        lead = store.get_doc("leads", lead_id)
        if not lead:
            errors.append("Selected lead does not exist.")
        elif not can_access_lead(lead, g.current_user):
            abort(403)
        else:
            lead_title = lead.get("title", "")
            if not institution_id:
                institution_id = lead.get("institution_id", "")
            if not contact_id:
                contact_id = lead.get("contact_id", "")

    institution_name = ""
    if institution_id:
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

    if is_admin(g.current_user):
        assigned_to = clean_str(form_data.get("assigned_to")) or g.current_user["uid"]
    else:
        assigned_to = (
            existing.get("assigned_to") if existing else g.current_user["uid"]
        ) or g.current_user["uid"]

    assignee_doc = store.get_doc("users", assigned_to)
    if not assignee_doc:
        errors.append("Assigned employee could not be found.")
        assigned_to_name = ""
    else:
        assigned_to_name = assignee_doc.get("full_name", "")

    payload: dict[str, Any] = {
        "title": title,
        "institution_id": institution_id,
        "institution_name": institution_name,
        "contact_id": contact_id,
        "contact_name": contact_name,
        "lead_id": lead_id,
        "lead_title": lead_title,
        "due_date": due_date,
        "reminder_time": reminder_time,
        "reminder_note": reminder_note,
        "priority": priority,
        "status": status,
        "assigned_to": assigned_to,
        "assigned_to_name": assigned_to_name,
    }
    if status == "Completed" and (not existing or existing.get("status") != "Completed"):
        payload["completed_at"] = utc_now_iso()
        payload["completed_by_name"] = g.current_user["full_name"]
    elif status != "Completed":
        payload["completed_at"] = ""
        payload["completed_by_name"] = ""

    return payload, errors


@followups_bp.route("", methods=["GET"])
@login_required
def list_followups():
    store = get_data_store()
    user = g.current_user
    admin_view = is_admin(user)
    today_str = _today_iso()

    all_followups = [
        _annotate_followup(f, today_str)
        for f in store.list_docs("followups")
        if can_access_record(f, user)
    ]

    summary = {
        "total": len(all_followups),
        "overdue": sum(1 for f in all_followups if f["is_overdue"]),
        "due_today": sum(1 for f in all_followups if f["is_due_today"]),
        "pending": sum(1 for f in all_followups if f.get("status") != "Completed"),
        "completed": sum(1 for f in all_followups if f.get("status") == "Completed"),
    }

    q = clean_str(request.args.get("q")).lower()
    bucket = clean_str(request.args.get("bucket")) or "all"
    priority_filter = clean_str(request.args.get("priority"))
    assignee_filter = clean_str(request.args.get("assigned_to"))

    filtered = []
    for f in all_followups:
        if bucket == "overdue" and not f["is_overdue"]:
            continue
        elif bucket == "today" and not f["is_due_today"]:
            continue
        elif bucket == "upcoming" and (
            f.get("status") == "Completed" or f.get("due_date", "") <= today_str
        ):
            continue
        elif bucket == "completed" and f.get("status") != "Completed":
            continue

        if priority_filter and f.get("priority") != priority_filter:
            continue
        if assignee_filter and f.get("assigned_to") != assignee_filter:
            continue
        if q:
            haystack = " ".join(
                [
                    f.get("title", ""),
                    f.get("institution_name", ""),
                    f.get("contact_name", ""),
                    f.get("lead_title", ""),
                    f.get("reminder_note", ""),
                    f.get("assigned_to_name", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(f)

    # Sort: active (overdue first, earliest due date) then completed
    filtered.sort(
        key=lambda item: (
            1 if item.get("status") == "Completed" else 0,
            0 if item.get("is_overdue") else 1,
            item.get("due_date") or "9999-12-31",
        )
    )

    return render_template(
        "followups/list.html",
        followups=filtered,
        summary=summary,
        employees=_active_employees(store),
        admin_view=admin_view,
        q=request.args.get("q", ""),
        bucket=bucket,
        priority_filter=priority_filter,
        assignee_filter=assignee_filter,
        today_str=today_str,
    )


@followups_bp.route("/create", methods=["GET", "POST"])
@login_required
def create_followup():
    store = get_data_store()
    user = g.current_user
    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    leads = [l for l in store.list_docs("leads") if can_access_lead(l, user)]
    employees = _active_employees(store)

    preselected_inst = clean_str(request.args.get("institution_id"))
    preselected_contact = clean_str(request.args.get("contact_id"))
    preselected_lead = clean_str(request.args.get("lead_id"))

    if preselected_lead and not preselected_inst:
        lead_doc = store.get_doc("leads", preselected_lead)
        if lead_doc and can_access_lead(lead_doc, user):
            preselected_inst = lead_doc.get("institution_id", "")
            preselected_contact = preselected_contact or lead_doc.get("contact_id", "")

    if request.method == "POST":
        payload, errors = _extract_followup_form(request.form, store)
        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "followups/form.html",
                    followup=payload,
                    institutions=institutions,
                    contacts=contacts,
                    leads=leads,
                    employees=employees,
                    is_edit=False,
                ),
                400,
            )

        payload["created_by"] = user["uid"]
        payload["created_by_name"] = user["full_name"]
        created = store.create_doc("followups", payload)

        # Keep linked lead's next_followup_date aligned when active
        if created.get("lead_id") and created.get("status") != "Completed":
            lead_doc = store.get_doc("leads", created["lead_id"])
            if lead_doc:
                history = list(lead_doc.get("history") or [])
                history.append(
                    {
                        "timestamp": utc_now_iso(),
                        "actor_uid": user["uid"],
                        "actor_name": user["full_name"],
                        "event_type": "followup_scheduled",
                        "details": f"Scheduled {created['priority']} follow-up '{created['title']}' for {created['due_date']}.",
                    }
                )
                store.update_doc(
                    "leads",
                    lead_doc["id"],
                    {
                        "next_followup_date": created["due_date"],
                        "history": history,
                    },
                )

        log_activity(
            actor=user,
            action="create",
            entity_type="followup",
            entity_id=created["id"],
            summary=f"Scheduled {created['priority']} follow-up '{created['title']}' for {created['due_date']}.",
        )
        flash(f"Follow-up '{created['title']}' scheduled for {created['due_date']}.", "success")
        return redirect(url_for("followups.list_followups"))

    return render_template(
        "followups/form.html",
        followup={
            "institution_id": preselected_inst,
            "contact_id": preselected_contact,
            "lead_id": preselected_lead,
            "priority": "Medium",
            "status": "Pending",
            "due_date": _today_iso(),
            "assigned_to": user["uid"],
        },
        institutions=institutions,
        contacts=contacts,
        leads=leads,
        employees=employees,
        is_edit=False,
    )


@followups_bp.route("/<followup_id>/edit", methods=["GET", "POST"])
@login_required
def edit_followup(followup_id: str):
    store = get_data_store()
    followup = store.get_doc("followups", followup_id)
    if not followup:
        flash("Follow-up not found.", "warning")
        return redirect(url_for("followups.list_followups"))
    if not can_access_record(followup, g.current_user):
        abort(403)

    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    leads = [l for l in store.list_docs("leads") if can_access_lead(l, g.current_user)]
    employees = _active_employees(store)

    if request.method == "POST":
        payload, errors = _extract_followup_form(
            request.form, store, existing=followup
        )
        if errors:
            for err in errors:
                flash(err, "danger")
            payload["id"] = followup_id
            return (
                render_template(
                    "followups/form.html",
                    followup=payload,
                    institutions=institutions,
                    contacts=contacts,
                    leads=leads,
                    employees=employees,
                    is_edit=True,
                ),
                400,
            )

        store.update_doc("followups", followup_id, payload)
        log_activity(
            actor=g.current_user,
            action="update",
            entity_type="followup",
            entity_id=followup_id,
            summary=f"Updated follow-up '{payload['title']}' ({payload['status']}, due {payload['due_date']}).",
        )
        flash(f"Follow-up '{payload['title']}' updated.", "success")
        return redirect(url_for("followups.list_followups"))

    return render_template(
        "followups/form.html",
        followup=followup,
        institutions=institutions,
        contacts=contacts,
        leads=leads,
        employees=employees,
        is_edit=True,
    )


@followups_bp.route("/<followup_id>/complete", methods=["POST"])
@login_required
def complete_followup(followup_id: str):
    store = get_data_store()
    followup = store.get_doc("followups", followup_id)
    if not followup:
        flash("Follow-up not found.", "warning")
        return redirect(url_for("followups.list_followups"))
    if not can_access_record(followup, g.current_user):
        abort(403)

    now = utc_now_iso()
    store.update_doc(
        "followups",
        followup_id,
        {
            "status": "Completed",
            "completed_at": now,
            "completed_by_name": g.current_user["full_name"],
        },
    )

    if followup.get("lead_id"):
        lead_doc = store.get_doc("leads", followup["lead_id"])
        if lead_doc:
            history = list(lead_doc.get("history") or [])
            history.append(
                {
                    "timestamp": now,
                    "actor_uid": g.current_user["uid"],
                    "actor_name": g.current_user["full_name"],
                    "event_type": "followup_completed",
                    "details": f"Completed follow-up '{followup['title']}'.",
                }
            )
            store.update_doc("leads", lead_doc["id"], {"history": history})

    log_activity(
        actor=g.current_user,
        action="complete",
        entity_type="followup",
        entity_id=followup_id,
        summary=f"Marked follow-up '{followup['title']}' as completed.",
    )
    flash(f"Follow-up '{followup['title']}' marked as completed.", "success")
    return redirect(url_for("followups.list_followups"))


@followups_bp.route("/<followup_id>/reopen", methods=["POST"])
@login_required
def reopen_followup(followup_id: str):
    store = get_data_store()
    followup = store.get_doc("followups", followup_id)
    if not followup:
        flash("Follow-up not found.", "warning")
        return redirect(url_for("followups.list_followups"))
    if not can_access_record(followup, g.current_user):
        abort(403)

    store.update_doc(
        "followups",
        followup_id,
        {"status": "Pending", "completed_at": "", "completed_by_name": ""},
    )
    log_activity(
        actor=g.current_user,
        action="reopen",
        entity_type="followup",
        entity_id=followup_id,
        summary=f"Reopened follow-up '{followup['title']}'.",
    )
    flash(f"Follow-up '{followup['title']}' reopened.", "info")
    return redirect(url_for("followups.list_followups"))


@followups_bp.route("/<followup_id>/delete", methods=["POST"])
@login_required
def delete_followup(followup_id: str):
    store = get_data_store()
    followup = store.get_doc("followups", followup_id)
    if not followup:
        flash("Follow-up not found.", "warning")
        return redirect(url_for("followups.list_followups"))
    if (
        not is_admin(g.current_user)
        and followup.get("created_by") != g.current_user["uid"]
    ):
        abort(403)

    title = followup.get("title", "Follow-up")
    store.delete_doc("followups", followup_id)
    log_activity(
        actor=g.current_user,
        action="delete",
        entity_type="followup",
        entity_id=followup_id,
        summary=f"Deleted follow-up '{title}'.",
    )
    flash(f"Follow-up '{title}' deleted.", "info")
    return redirect(url_for("followups.list_followups"))
