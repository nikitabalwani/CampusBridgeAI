"""Meeting Scheduler & .ics Calendar Invite Blueprint."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from flask import (
    Blueprint,
    Response,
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

meetings_bp = Blueprint("meetings", __name__, url_prefix="/meetings")

TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def _active_employees(store) -> list[dict[str, Any]]:
    return [u for u in store.list_docs("users") if u.get("is_active", True)]


def _ics_escape(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _extract_meeting_form(
    form_data, store, existing: dict[str, Any] | None = None
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    title = clean_str(form_data.get("title"))
    institution_id = clean_str(form_data.get("institution_id"))
    contact_id = clean_str(form_data.get("contact_id"))
    lead_id = clean_str(form_data.get("lead_id"))
    mode = clean_str(form_data.get("mode")) or current_app.config["MEETING_MODES"][0]
    status = clean_str(form_data.get("status")) or "Scheduled"
    location_or_link = clean_str(form_data.get("location_or_link"))
    agenda = clean_str(form_data.get("agenda"))
    meeting_time = clean_str(form_data.get("meeting_time")) or "11:00"

    if len(title) < 3:
        errors.append("Meeting title is required (minimum 3 characters).")

    meeting_date, date_err = validate_iso_date(
        form_data.get("meeting_date"), "Meeting date", required=True
    )
    if date_err:
        errors.append(date_err)

    if not TIME_RE.match(meeting_time):
        errors.append("Meeting time must be in HH:MM (24-hour) format.")

    try:
        duration_minutes = int(form_data.get("duration_minutes") or 45)
        if duration_minutes < 15 or duration_minutes > 480:
            errors.append("Duration must be between 15 and 480 minutes.")
    except ValueError:
        duration_minutes = 45
        errors.append("Duration must be a valid number of minutes.")

    if mode not in current_app.config["MEETING_MODES"]:
        errors.append("Invalid meeting mode.")
    if status not in current_app.config["MEETING_STATUSES"]:
        errors.append("Invalid meeting status.")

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

    return {
        "title": title,
        "institution_id": institution_id,
        "institution_name": institution_name,
        "contact_id": contact_id,
        "contact_name": contact_name,
        "lead_id": lead_id,
        "lead_title": lead_title,
        "meeting_date": meeting_date,
        "meeting_time": meeting_time,
        "duration_minutes": duration_minutes,
        "mode": mode,
        "location_or_link": location_or_link,
        "agenda": agenda,
        "status": status,
        "assigned_to": assigned_to,
        "assigned_to_name": assigned_to_name,
    }, errors


@meetings_bp.route("", methods=["GET"])
@login_required
def list_meetings():
    store = get_data_store()
    user = g.current_user
    admin_view = is_admin(user)

    q = clean_str(request.args.get("q")).lower()
    status_filter = clean_str(request.args.get("status"))

    all_meetings = [
        m for m in store.list_docs("meetings") if can_access_record(m, user)
    ]

    filtered = []
    for m in all_meetings:
        if status_filter and m.get("status") != status_filter:
            continue
        if q:
            hay = " ".join(
                [
                    m.get("title", ""),
                    m.get("institution_name", ""),
                    m.get("contact_name", ""),
                    m.get("agenda", ""),
                    m.get("assigned_to_name", ""),
                ]
            ).lower()
            if q not in hay:
                continue
        filtered.append(m)

    filtered.sort(
        key=lambda m: (
            1 if m.get("status") in {"Completed", "Cancelled"} else 0,
            m.get("meeting_date") or "9999-12-31",
            m.get("meeting_time") or "23:59",
        )
    )

    return render_template(
        "meetings/list.html",
        meetings=filtered,
        total_count=len(all_meetings),
        q=request.args.get("q", ""),
        status_filter=status_filter,
        admin_view=admin_view,
    )


@meetings_bp.route("/create", methods=["GET", "POST"])
@login_required
def create_meeting():
    store = get_data_store()
    user = g.current_user
    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    leads = [l for l in store.list_docs("leads") if can_access_lead(l, user)]
    employees = _active_employees(store)

    pre_inst = clean_str(request.args.get("institution_id"))
    pre_contact = clean_str(request.args.get("contact_id"))
    pre_lead = clean_str(request.args.get("lead_id"))
    if pre_lead and not pre_inst:
        ld = store.get_doc("leads", pre_lead)
        if ld and can_access_lead(ld, user):
            pre_inst = ld.get("institution_id", "")
            pre_contact = pre_contact or ld.get("contact_id", "")

    if request.method == "POST":
        payload, errors = _extract_meeting_form(request.form, store)
        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "meetings/form.html",
                    meeting=payload,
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
        created = store.create_doc("meetings", payload)

        if created.get("lead_id"):
            lead_doc = store.get_doc("leads", created["lead_id"])
            if lead_doc:
                history = list(lead_doc.get("history") or [])
                history.append(
                    {
                        "timestamp": utc_now_iso(),
                        "actor_uid": user["uid"],
                        "actor_name": user["full_name"],
                        "event_type": "meeting_scheduled",
                        "details": f"Scheduled meeting '{created['title']}' on {created['meeting_date']} at {created['meeting_time']}.",
                    }
                )
                updates: dict[str, Any] = {"history": history}
                if lead_doc.get("status") in {"New", "Contacted", "Interested"} and created["status"] in {"Scheduled", "Confirmed"}:
                    updates["status"] = "Meeting Scheduled"
                store.update_doc("leads", lead_doc["id"], updates)

        log_activity(
            actor=user,
            action="create",
            entity_type="meeting",
            entity_id=created["id"],
            summary=f"Scheduled meeting '{created['title']}' on {created['meeting_date']} {created['meeting_time']}.",
        )
        flash(f"Meeting '{created['title']}' scheduled.", "success")
        return redirect(url_for("meetings.list_meetings"))

    return render_template(
        "meetings/form.html",
        meeting={
            "institution_id": pre_inst,
            "contact_id": pre_contact,
            "lead_id": pre_lead,
            "meeting_date": date.today().isoformat(),
            "meeting_time": "11:00",
            "duration_minutes": 45,
            "status": "Scheduled",
            "assigned_to": user["uid"],
        },
        institutions=institutions,
        contacts=contacts,
        leads=leads,
        employees=employees,
        is_edit=False,
    )


@meetings_bp.route("/<meeting_id>/edit", methods=["GET", "POST"])
@login_required
def edit_meeting(meeting_id: str):
    store = get_data_store()
    meeting = store.get_doc("meetings", meeting_id)
    if not meeting:
        flash("Meeting not found.", "warning")
        return redirect(url_for("meetings.list_meetings"))
    if not can_access_record(meeting, g.current_user):
        abort(403)

    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    leads = [l for l in store.list_docs("leads") if can_access_lead(l, g.current_user)]
    employees = _active_employees(store)

    if request.method == "POST":
        payload, errors = _extract_meeting_form(
            request.form, store, existing=meeting
        )
        if errors:
            for err in errors:
                flash(err, "danger")
            payload["id"] = meeting_id
            return (
                render_template(
                    "meetings/form.html",
                    meeting=payload,
                    institutions=institutions,
                    contacts=contacts,
                    leads=leads,
                    employees=employees,
                    is_edit=True,
                ),
                400,
            )

        store.update_doc("meetings", meeting_id, payload)
        log_activity(
            actor=g.current_user,
            action="update",
            entity_type="meeting",
            entity_id=meeting_id,
            summary=f"Updated meeting '{payload['title']}' ({payload['status']}).",
        )
        flash(f"Meeting '{payload['title']}' updated.", "success")
        return redirect(url_for("meetings.list_meetings"))

    return render_template(
        "meetings/form.html",
        meeting=meeting,
        institutions=institutions,
        contacts=contacts,
        leads=leads,
        employees=employees,
        is_edit=True,
    )


@meetings_bp.route("/<meeting_id>/invite.ics", methods=["GET"])
@login_required
def download_meeting_ics(meeting_id: str):
    """Generate an RFC-5545 .ics calendar invite for the scheduled meeting."""
    store = get_data_store()
    meeting = store.get_doc("meetings", meeting_id)
    if not meeting:
        flash("Meeting not found.", "warning")
        return redirect(url_for("meetings.list_meetings"))
    if not can_access_record(meeting, g.current_user):
        abort(403)

    start_dt = datetime.strptime(
        f"{meeting['meeting_date']} {meeting.get('meeting_time') or '11:00'}",
        "%Y-%m-%d %H:%M",
    )
    end_dt = start_dt + timedelta(minutes=int(meeting.get("duration_minutes") or 45))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    summary = _ics_escape(meeting.get("title", "CampusBridge AI Meeting"))
    location = _ics_escape(
        meeting.get("location_or_link")
        or meeting.get("institution_name")
        or meeting.get("mode", "")
    )
    desc_parts = [
        f"Institution: {meeting.get('institution_name', 'N/A')}",
        f"Contact: {meeting.get('contact_name', 'N/A')}",
        f"Mode: {meeting.get('mode', '')}",
        f"Agenda: {meeting.get('agenda', '')}",
    ]
    description = _ics_escape("\n".join(desc_parts))

    ics_content = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//CampusBridge AI//Institutional CRM//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            f"UID:{meeting_id}@campusbridge.ai",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%S')}",
            f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}",
            f"SUMMARY:{summary}",
            f"LOCATION:{location}",
            f"DESCRIPTION:{description}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )

    return Response(
        ics_content,
        mimetype="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename=meeting_{meeting_id}.ics"
        },
    )


@meetings_bp.route("/<meeting_id>/delete", methods=["POST"])
@login_required
def delete_meeting(meeting_id: str):
    store = get_data_store()
    meeting = store.get_doc("meetings", meeting_id)
    if not meeting:
        flash("Meeting not found.", "warning")
        return redirect(url_for("meetings.list_meetings"))
    if (
        not is_admin(g.current_user)
        and meeting.get("created_by") != g.current_user["uid"]
    ):
        abort(403)

    title = meeting.get("title", "Meeting")
    store.delete_doc("meetings", meeting_id)
    log_activity(
        actor=g.current_user,
        action="delete",
        entity_type="meeting",
        entity_id=meeting_id,
        summary=f"Deleted meeting '{title}'.",
    )
    flash(f"Meeting '{title}' deleted.", "info")
    return redirect(url_for("meetings.list_meetings"))
