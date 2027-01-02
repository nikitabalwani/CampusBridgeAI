"""Automated tests for Phase 1 & 2 Advanced SaaS Features."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from app import create_app


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "adv_db.json"
    app = create_app(
        "testing",
        overrides={
            "LOCAL_DEV_DB_PATH": str(db_file),
            "DATA_BACKEND": "local_dev",
        },
    )
    with app.test_client() as test_client:
        yield test_client


def _register(client, full_name: str, email: str, password: str = "StrongPass123!"):
    return client.post(
        "/auth/register",
        data={
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )


def _login(client, email: str, password: str = "StrongPass123!"):
    return client.post("/auth/login", data={"email": email, "password": password})


def _logout(client):
    return client.post("/auth/logout")


def test_global_search_and_notification_bell_rbac(client):
    _register(client, "Admin User", "admin@example.com")
    _register(client, "Emp One", "emp1@example.com")
    _register(client, "Emp Two", "emp2@example.com")

    store = client.application.extensions["campusbridge_store"]
    users = {u["email"]: u["uid"] for u in store.list_docs("users")}

    _login(client, "admin@example.com")
    client.post(
        "/institutions/create",
        data={
            "name": "Quantum Tech Institute",
            "institution_type": "Engineering College",
            "city": "Pune",
            "state": "Maharashtra",
        },
    )
    inst_id = store.list_docs("institutions")[0]["id"]

    client.post(
        "/leads/create",
        data={
            "title": "Quantum AI Lab Deal",
            "institution_id": inst_id,
            "status": "New",
            "assigned_to": users["emp1@example.com"],
        },
    )
    client.post(
        "/leads/create",
        data={
            "title": "Quantum Private Emp2 Deal",
            "institution_id": inst_id,
            "status": "New",
            "assigned_to": users["emp2@example.com"],
        },
    )
    client.post(
        "/followups/create",
        data={
            "title": "Overdue Quantum Call",
            "due_date": "2020-05-01",
            "priority": "Urgent",
            "status": "Pending",
            "institution_id": inst_id,
            "assigned_to": users["emp1@example.com"],
        },
    )

    # Emp1 sees notification alert badge and only accessible search results
    _logout(client)
    _login(client, "emp1@example.com")

    dash = client.get("/dashboard").data.decode("utf-8")
    assert "Overdue Quantum Call" in dash

    search_res = client.get("/api/search?q=Quantum").get_json()["results"]
    titles = [r["title"] for r in search_res]
    assert "Quantum Tech Institute" in titles
    assert "Quantum AI Lab Deal" in titles
    assert "Overdue Quantum Call" in titles
    assert "Quantum Private Emp2 Deal" not in titles


def test_lead_kanban_board_and_quick_move_rbac(client):
    _register(client, "Admin User", "admin@example.com")
    _register(client, "Emp Two", "emp2@example.com")
    store = client.application.extensions["campusbridge_store"]
    emp2_uid = next(
        u["uid"] for u in store.list_docs("users") if u["email"] == "emp2@example.com"
    )

    _login(client, "admin@example.com")
    client.post(
        "/institutions/create",
        data={
            "name": "Kanban College",
            "institution_type": "Engineering College",
            "city": "Delhi",
            "state": "Delhi",
        },
    )
    inst_id = store.list_docs("institutions")[0]["id"]
    client.post(
        "/leads/create",
        data={
            "title": "Kanban Test Lead",
            "institution_id": inst_id,
            "status": "New",
            "assigned_to": emp2_uid,
        },
    )
    lead_id = store.list_docs("leads")[0]["id"]

    # Kanban view renders
    kanban_page = client.get("/leads?view=kanban")
    assert kanban_page.status_code == 200
    assert b"cbKanbanBoard" in kanban_page.data
    assert b"Kanban Test Lead" in kanban_page.data

    # Invalid status rejected
    bad_move = client.post(
        f"/leads/{lead_id}/quick-move",
        json={"status": "NonExistent"},
    )
    assert bad_move.status_code == 400

    # Valid quick move updates status and logs history
    good_move = client.post(
        f"/leads/{lead_id}/quick-move",
        json={"status": "Proposal Sent"},
    )
    assert good_move.status_code == 200
    updated = store.get_doc("leads", lead_id)
    assert updated["status"] == "Proposal Sent"
    assert len(updated["history"]) == 2

    # Emp2 can move assigned lead
    _logout(client)
    _login(client, "emp2@example.com")
    emp_move = client.post(
        f"/leads/{lead_id}/quick-move",
        json={"status": "Converted"},
    )
    assert emp_move.status_code == 200


def test_csv_bulk_import_with_deduplication(client):
    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")

    # Download sample CSVs
    assert client.get("/institutions/import/sample.csv").status_code == 200
    assert client.get("/contacts/import/sample.csv").status_code == 200

    # Import institutions CSV containing a duplicate row and an invalid row
    inst_csv = (
        "name,institution_type,city,state,email,website\n"
        "Alpha Tech College,Engineering College,Mumbai,Maharashtra,info@alphatech.edu,https://alphatech.edu\n"
        "Alpha Tech College,Engineering College,Mumbai,Maharashtra,dup@alphatech.edu,https://alphatech.edu\n"
        "Beta Management School,Management Institute,Jaipur,Rajasthan,dean@beta.edu,beta.edu\n"
        "Bad Row,Engineering College,,Maharashtra,,\n"
    )
    res_inst = client.post(
        "/institutions/import",
        data={"csv_file": (io.BytesIO(inst_csv.encode("utf-8")), "insts.csv")},
        content_type="multipart/form-data",
    )
    assert res_inst.status_code == 200
    assert b"Imported: 2" in res_inst.data
    assert b"Duplicates Skipped: 1" in res_inst.data

    # Import contacts CSV linking to imported institutions + deduplication
    contacts_csv = (
        "full_name,institution_name,designation,department,email,phone\n"
        "Dr. Neha Verma,Alpha Tech College,Training and Placement Officer,Placement,tpo@alphatech.edu,+91 9811111111\n"
        "Dr. Neha Duplicate,Alpha Tech College,Professor,CSE,tpo@alphatech.edu,+91 9811111111\n"
        "Prof. Raj Mehta,Unknown College,HOD,CSE,raj@unknown.edu,+91 9822222222\n"
    )
    res_contacts = client.post(
        "/contacts/import",
        data={"csv_file": (io.BytesIO(contacts_csv.encode("utf-8")), "contacts.csv")},
        content_type="multipart/form-data",
    )
    assert res_contacts.status_code == 200
    assert b"Imported: 1" in res_contacts.data
    assert b"Duplicates Skipped: 1" in res_contacts.data


def test_meeting_scheduler_ics_download_and_ai_meeting_notes(client, monkeypatch):
    import services.gemini_service as gemini_mod

    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")

    store = client.application.extensions["campusbridge_store"]
    client.post(
        "/institutions/create",
        data={
            "name": "Horizon Engineering Institute",
            "institution_type": "Engineering College",
            "city": "Surat",
            "state": "Gujarat",
        },
    )
    inst_id = store.list_docs("institutions")[0]["id"]
    client.post(
        "/leads/create",
        data={
            "title": "Horizon Campus Partnership",
            "institution_id": inst_id,
            "status": "Interested",
        },
    )
    lead_id = store.list_docs("leads")[0]["id"]

    # Schedule meeting linked to lead -> auto-moves lead to Meeting Scheduled
    m_res = client.post(
        "/meetings/create",
        data={
            "title": "MoU & Workshop Alignment Call",
            "meeting_date": "2027-02-15",
            "meeting_time": "14:30",
            "duration_minutes": "60",
            "mode": "Online (Video Call)",
            "location_or_link": "https://meet.google.com/abc-defg-hij",
            "lead_id": lead_id,
            "status": "Confirmed",
            "agenda": "Finalize 2-day workshop dates.",
        },
        follow_redirects=True,
    )
    assert m_res.status_code == 200
    assert b"MoU &amp; Workshop Alignment Call" in m_res.data
    assert store.get_doc("leads", lead_id)["status"] == "Meeting Scheduled"

    meeting_id = store.list_docs("meetings")[0]["id"]

    # Download .ics calendar invite
    ics_res = client.get(f"/meetings/{meeting_id}/invite.ics")
    assert ics_res.status_code == 200
    assert "text/calendar" in ics_res.content_type
    ics_body = ics_res.data.decode("utf-8")
    assert "BEGIN:VEVENT" in ics_body
    assert "DTSTART:20270215T143000" in ics_body
    assert "SUMMARY:MoU & Workshop Alignment Call" in ics_body

    # Test AI Meeting Notes -> Action Items Extractor
    client.application.config["GEMINI_API_KEY"] = "test-key"
    assert (
        client.post("/outreach/ai/meeting-notes", json={"notes_text": "short"}).status_code
        == 400
    )

    class _FakeResp:
        status_code = 200

        def json(self):
            payload = {
                "summary": "TPO approved workshop concept; requested formal proposal by Friday.",
                "suggested_status": "Proposal Sent",
                "action_items": [
                    {
                        "title": "Email formal AI workshop proposal",
                        "priority": "High",
                        "days_from_today": 2,
                        "reminder_note": "Attach syllabus and pricing.",
                    }
                ],
            }
            return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}

    monkeypatch.setattr(gemini_mod.requests, "post", lambda *a, **kw: _FakeResp())

    ai_notes_res = client.post(
        "/outreach/ai/meeting-notes",
        json={
            "lead_id": lead_id,
            "notes_text": "Had a productive 30-min call with TPO. They want formal syllabus and budget proposal.",
        },
    )
    assert ai_notes_res.status_code == 200
    notes_json = ai_notes_res.get_json()
    assert notes_json["suggested_status"] == "Proposal Sent"
    assert len(notes_json["action_items"]) == 1
    assert notes_json["action_items"][0]["due_date"]
