"""Dashboard Blueprint (Module 2) - Live KPIs, Charts, and Activity Feed."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from typing import Any

from flask import Blueprint, current_app, g, jsonify, redirect, render_template, request, url_for

from services.auth_helpers import (
    can_access_lead,
    can_access_record,
    is_admin,
    login_required,
)
from services.firebase_service import get_data_store
from services.validators import clean_str

dashboard_bp = Blueprint("dashboard", __name__)


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _last_n_month_keys(n: int = 6) -> list[tuple[str, str]]:
    """Return ordered list of (YYYY-MM, 'Mon YYYY') for the last n months."""
    now = datetime.now(timezone.utc)
    year = now.year
    month = now.month
    keys: list[tuple[str, str]] = []
    for _ in range(n):
        dt = datetime(year, month, 1, tzinfo=timezone.utc)
        keys.append((dt.strftime("%Y-%m"), dt.strftime("%b %Y")))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    keys.reverse()
    return keys


@dashboard_bp.route("/")
def root_redirect():
    if getattr(g, "current_user", None):
        return redirect(url_for("dashboard.index"))
    return redirect(url_for("auth.login"))


@dashboard_bp.route("/dashboard")
@login_required
def index():
    store = get_data_store()
    user = g.current_user
    admin_view = is_admin(user)

    institutions = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    all_leads = store.list_docs("leads")
    followups_col = store.list_docs("followups")
    workshops_col = store.list_docs("workshops")
    meetings_col = store.list_docs("meetings")
    activities = store.list_docs("activities")

    scoped_leads = [l for l in all_leads if can_access_lead(l, user)]
    if not admin_view:
        uid = user.get("uid")
        scoped_activities = [
            a
            for a in activities
            if a.get("actor_uid") == uid
            or a.get("entity_type") in {"institution", "contact"}
        ]
    else:
        scoped_activities = activities

    # Core KPI calculations directly from Firestore / LocalDevStore
    total_institutions = len(institutions)
    total_contacts = len(contacts)
    total_leads = len(scoped_leads)

    interested_statuses = {
        "Interested",
        "Meeting Scheduled",
        "Proposal Sent",
        "Negotiation",
        "Converted",
    }
    interested_inst_ids = {
        l.get("institution_id")
        for l in scoped_leads
        if l.get("status") in interested_statuses and l.get("institution_id")
    }
    interested_institutions = len(interested_inst_ids)

    if meetings_col:
        meetings_scheduled = sum(
            1
            for m in meetings_col
            if m.get("status", "").lower() in {"scheduled", "confirmed", "upcoming"}
            and can_access_record(m, user)
        )
    else:
        meetings_scheduled = sum(
            1 for l in scoped_leads if l.get("status") == "Meeting Scheduled"
        )

    workshops_conducted = sum(
        1 for w in workshops_col if w.get("status", "").lower() == "completed"
    )

    today_str = date.today().isoformat()
    if followups_col:
        pending_followups_list = [
            {
                **f,
                "is_overdue": bool(f.get("due_date") and f["due_date"] < today_str),
            }
            for f in followups_col
            if f.get("status", "").lower() != "completed"
            and can_access_record(f, user)
        ]
        pending_followups = len(pending_followups_list)
    else:
        pending_followups_list = [
            {
                "id": l["id"],
                "title": l.get("title") or l.get("institution_name") or "Lead Follow-up",
                "institution_name": l.get("institution_name", ""),
                "due_date": l.get("next_followup_date", ""),
                "status": l.get("status", "New"),
                "lead_id": l["id"],
                "is_overdue": bool(
                    l.get("next_followup_date")
                    and l["next_followup_date"] < today_str
                ),
            }
            for l in scoped_leads
            if l.get("next_followup_date")
            and l.get("status") not in {"Converted", "Not Interested"}
        ]
        pending_followups = len(pending_followups_list)

    converted_count = sum(1 for l in scoped_leads if l.get("status") == "Converted")
    conversion_rate = (
        round((converted_count / total_leads) * 100, 1) if total_leads > 0 else 0.0
    )

    # Lead status breakdown for Chart.js
    statuses = list(current_app.config["LEAD_STATUSES"])
    status_counter = Counter(l.get("status", "New") for l in scoped_leads)
    lead_status_chart = {
        "labels": statuses,
        "values": [status_counter.get(s, 0) for s in statuses],
    }

    # Monthly outreach breakdown (last 6 months from real created_at dates)
    month_keys = _last_n_month_keys(6)
    inst_by_month: Counter[str] = Counter()
    leads_by_month: Counter[str] = Counter()

    for inst in institutions:
        dt = _parse_iso_dt(inst.get("created_at"))
        if dt:
            inst_by_month[dt.strftime("%Y-%m")] += 1

    for lead in scoped_leads:
        dt = _parse_iso_dt(lead.get("created_at"))
        if dt:
            leads_by_month[dt.strftime("%Y-%m")] += 1

    monthly_outreach_chart = {
        "labels": [label for _, label in month_keys],
        "institutions": [inst_by_month.get(key, 0) for key, _ in month_keys],
        "leads": [leads_by_month.get(key, 0) for key, _ in month_keys],
    }

    upcoming_followups = sorted(
        pending_followups_list,
        key=lambda item: item.get("due_date") or "9999-12-31",
    )[:6]

    recent_institutions = institutions[:5]
    recent_activities = scoped_activities[:8]

    kpis: dict[str, Any] = {
        "total_institutions": total_institutions,
        "total_contacts": total_contacts,
        "total_leads": total_leads,
        "interested_institutions": interested_institutions,
        "meetings_scheduled": meetings_scheduled,
        "workshops_conducted": workshops_conducted,
        "pending_followups": pending_followups,
        "conversion_rate": conversion_rate,
    }

    return render_template(
        "dashboard/index.html",
        kpis=kpis,
        lead_status_chart=lead_status_chart,
        monthly_outreach_chart=monthly_outreach_chart,
        upcoming_followups=upcoming_followups,
        recent_institutions=recent_institutions,
        recent_activities=recent_activities,
        admin_view=admin_view,
    )


@dashboard_bp.route("/api/search", methods=["GET"])
@login_required
def global_search():
    """Search across institutions, contacts, accessible leads, and follow-ups."""
    q = clean_str(request.args.get("q")).lower()
    if len(q) < 2:
        return jsonify({"results": []}), 200

    store = get_data_store()
    user = g.current_user
    results: list[dict[str, str]] = []

    for inst in store.list_docs("institutions"):
        hay = f"{inst.get('name', '')} {inst.get('city', '')} {inst.get('state', '')} {inst.get('institution_type', '')}".lower()
        if q in hay:
            results.append(
                {
                    "type": "Institution",
                    "title": inst.get("name", ""),
                    "subtitle": f"{inst.get('city', '')}, {inst.get('state', '')}",
                    "url": url_for("institutions.detail_institution", inst_id=inst["id"]),
                }
            )
            if len([r for r in results if r["type"] == "Institution"]) >= 4:
                break

    for contact in store.list_docs("contacts"):
        hay = f"{contact.get('full_name', '')} {contact.get('designation', '')} {contact.get('institution_name', '')} {contact.get('email', '')}".lower()
        if q in hay:
            results.append(
                {
                    "type": "Contact",
                    "title": contact.get("full_name", ""),
                    "subtitle": f"{contact.get('designation', '')} • {contact.get('institution_name', '')}",
                    "url": url_for("contacts.detail_contact", contact_id=contact["id"]),
                }
            )
            if len([r for r in results if r["type"] == "Contact"]) >= 4:
                break

    for lead in store.list_docs("leads"):
        if not can_access_lead(lead, user):
            continue
        hay = f"{lead.get('title', '')} {lead.get('institution_name', '')} {lead.get('status', '')} {lead.get('assigned_to_name', '')}".lower()
        if q in hay:
            results.append(
                {
                    "type": "Lead",
                    "title": lead.get("title", ""),
                    "subtitle": f"{lead.get('institution_name', '')} • {lead.get('status', '')}",
                    "url": url_for("leads.detail_lead", lead_id=lead["id"]),
                }
            )
            if len([r for r in results if r["type"] == "Lead"]) >= 4:
                break

    for fu in store.list_docs("followups"):
        if not can_access_record(fu, user):
            continue
        hay = f"{fu.get('title', '')} {fu.get('institution_name', '')} {fu.get('due_date', '')}".lower()
        if q in hay:
            results.append(
                {
                    "type": "Follow-up",
                    "title": fu.get("title", ""),
                    "subtitle": f"Due {fu.get('due_date', '')} • {fu.get('priority', '')}",
                    "url": url_for("followups.list_followups"),
                }
            )
            if len([r for r in results if r["type"] == "Follow-up"]) >= 4:
                break

    return jsonify({"results": results[:14]}), 200
