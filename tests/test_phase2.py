"""Automated test suite for CampusBridge AI - Phase 2 modules (6, 7, 9)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app import create_app
from services.whatsapp_service import build_wa_me_url, normalize_whatsapp_phone


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "phase2_db.json"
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


def _seed_crm(client):
    """Register admin + two employees, and create 1 institution, 1 contact, 2 leads."""
    _register(client, "Admin User", "admin@example.com")
    _register(client, "Emp Alpha", "alpha@example.com")
    _register(client, "Emp Beta", "beta@example.com")

    store = client.application.extensions["campusbridge_store"]
    users = {u["email"]: u for u in store.list_docs("users")}
    alpha_uid = users["alpha@example.com"]["uid"]
    beta_uid = users["beta@example.com"]["uid"]

    _login(client, "admin@example.com")
    client.post(
        "/institutions/create",
        data={
            "name": "Sunrise Institute of Technology",
            "institution_type": "Engineering College",
            "city": "Pune",
            "state": "Maharashtra",
            "phone": "+91 20 2555 1234",
        },
    )
    inst_id = store.list_docs("institutions")[0]["id"]

    client.post(
        "/contacts/create",
        data={
            "full_name": "Prof. Rohan Kulkarni",
            "institution_id": inst_id,
            "designation": "Training and Placement Officer",
            "department": "Placement Cell",
            "email": "tpo@sunrise.edu",
            "phone": "+91 98765 43210",
        },
    )
    contact_id = store.list_docs("contacts")[0]["id"]

    client.post(
        "/leads/create",
        data={
            "title": "AI Placement Bootcamp",
            "institution_id": inst_id,
            "contact_id": contact_id,
            "status": "Interested",
            "assigned_to": alpha_uid,
            "notes": "Requested 2-day workshop outline.",
        },
    )
    client.post(
        "/leads/create",
        data={
            "title": "Cloud Certification Drive",
            "institution_id": inst_id,
            "contact_id": contact_id,
            "status": "Contacted",
            "assigned_to": beta_uid,
        },
    )
    leads = {l["title"]: l["id"] for l in store.list_docs("leads")}
    return {
        "store": store,
        "alpha_uid": alpha_uid,
        "beta_uid": beta_uid,
        "inst_id": inst_id,
        "contact_id": contact_id,
        "alpha_lead_id": leads["AI Placement Bootcamp"],
        "beta_lead_id": leads["Cloud Certification Drive"],
    }


def test_phase2_routes_require_login(client):
    for route in ["/followups", "/followups/create", "/outreach/whatsapp", "/outreach/ai"]:
        resp = client.get(route, follow_redirects=False)
        assert resp.status_code == 302
        assert "/auth/login" in resp.headers["Location"]


def test_followup_crud_overdue_completion_and_rbac(client):
    ctx = _seed_crm(client)
    store = ctx["store"]

    # Create overdue follow-up assigned to Alpha and upcoming follow-up assigned to Beta
    r1 = client.post(
        "/followups/create",
        data={
            "title": "Send workshop syllabus",
            "due_date": "2020-01-15",
            "reminder_time": "10:30",
            "priority": "Urgent",
            "status": "Pending",
            "lead_id": ctx["alpha_lead_id"],
            "assigned_to": ctx["alpha_uid"],
            "reminder_note": "Include hands-on lab schedule.",
        },
        follow_redirects=True,
    )
    assert r1.status_code == 200
    assert b"Send workshop syllabus" in r1.data

    r2 = client.post(
        "/followups/create",
        data={
            "title": "Confirm cloud lab slots",
            "due_date": "2099-06-20",
            "priority": "Medium",
            "status": "Pending",
            "lead_id": ctx["beta_lead_id"],
            "assigned_to": ctx["beta_uid"],
        },
        follow_redirects=True,
    )
    assert r2.status_code == 200

    followups = {f["title"]: f for f in store.list_docs("followups")}
    alpha_fu_id = followups["Send workshop syllabus"]["id"]
    beta_fu_id = followups["Confirm cloud lab slots"]["id"]

    # Verify lead next_followup_date synced
    alpha_lead = store.get_doc("leads", ctx["alpha_lead_id"])
    assert alpha_lead["next_followup_date"] == "2020-01-15"

    # Overdue filter shows Alpha's overdue task, not Beta's future task
    overdue_page = client.get("/followups?bucket=overdue")
    assert b"Send workshop syllabus" in overdue_page.data
    assert b"Confirm cloud lab slots" not in overdue_page.data

    # Dashboard reflects overdue follow-up & 2 pending follow-ups
    dash_html = client.get("/dashboard").data.decode("utf-8")
    assert "Overdue" in dash_html

    # Employee RBAC isolation: Alpha sees own follow-up, gets 403 on Beta's
    _logout(client)
    _login(client, "alpha@example.com")

    emp_list = client.get("/followups")
    assert b"Send workshop syllabus" in emp_list.data
    assert b"Confirm cloud lab slots" not in emp_list.data
    assert client.get(f"/followups/{beta_fu_id}/edit").status_code == 403
    assert client.post(f"/followups/{beta_fu_id}/complete").status_code == 403

    # Alpha completes own follow-up, then reopens
    comp = client.post(f"/followups/{alpha_fu_id}/complete", follow_redirects=True)
    assert comp.status_code == 200
    assert store.get_doc("followups", alpha_fu_id)["status"] == "Completed"
    assert len(store.get_doc("leads", ctx["alpha_lead_id"])["history"]) >= 3

    reopen = client.post(f"/followups/{alpha_fu_id}/reopen", follow_redirects=True)
    assert reopen.status_code == 200
    assert store.get_doc("followups", alpha_fu_id)["status"] == "Pending"

    # Admin can delete
    _logout(client)
    _login(client, "admin@example.com")
    client.post(f"/followups/{beta_fu_id}/delete", follow_redirects=True)
    assert store.get_doc("followups", beta_fu_id) is None


def test_whatsapp_phone_normalization_and_communication_flow(client):
    # Service unit checks
    digits, err = normalize_whatsapp_phone("98765-43210", "91")
    assert err is None
    assert digits == "919876543210"

    digits2, err2 = normalize_whatsapp_phone("09876543210", "91")
    assert err2 is None
    assert digits2 == "919876543210"

    wa_url, d3, err3 = build_wa_me_url("+91 98765 43210", "Hello Prof. Rohan!")
    assert err3 is None
    assert d3 == "919876543210"
    assert wa_url == "https://wa.me/919876543210?text=Hello%20Prof.%20Rohan%21"

    bad_url, _, bad_err = build_wa_me_url("123", "Hi")
    assert bad_url == ""
    assert bad_err is not None

    ctx = _seed_crm(client)
    store = ctx["store"]

    # Preview endpoint
    prev = client.post(
        "/outreach/whatsapp/preview",
        json={"phone": "+91 98765 43210", "message": "Workshop invite"},
    )
    assert prev.status_code == 200
    assert prev.get_json()["wa_me_url"] == "https://wa.me/919876543210?text=Workshop%20invite"

    # Save communication record
    saved = client.post(
        "/outreach/whatsapp/save",
        data={
            "institution_id": ctx["inst_id"],
            "contact_id": ctx["contact_id"],
            "lead_id": ctx["alpha_lead_id"],
            "purpose": "Workshop Invitation",
            "recipient_phone": "+91 98765 43210",
            "message": "Dear Prof. Rohan, sharing our AI workshop brochure.",
            "status": "Opened in WhatsApp",
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert b"WhatsApp communication record saved." in saved.data

    comm = store.list_docs("communications")[0]
    assert comm["channel"] == "whatsapp"
    assert comm["normalized_phone"] == "919876543210"
    assert comm["status"] == "Opened in WhatsApp"

    # Manual status update
    upd = client.post(
        f"/outreach/whatsapp/{comm['id']}/status",
        data={"status": "Replied"},
        follow_redirects=True,
    )
    assert upd.status_code == 200
    assert store.get_doc("communications", comm["id"])["status"] == "Replied"

    # Employee Beta cannot modify Admin's communication record
    _logout(client)
    _login(client, "beta@example.com")
    assert client.post(f"/outreach/whatsapp/{comm['id']}/status", data={"status": "Sent"}).status_code == 403
    assert client.post(f"/outreach/whatsapp/{comm['id']}/delete").status_code == 403


def test_gemini_ai_assistant_all_six_tools(client, monkeypatch):
    import services.gemini_service as gemini_mod

    ctx = _seed_crm(client)

    # Validation & missing key checks
    client.application.config["GEMINI_API_KEY"] = ""
    no_key = client.post(
        "/outreach/ai/email",
        json={"institution_id": ctx["inst_id"], "purpose": "Workshop Invitation"},
    )
    assert no_key.status_code == 503

    client.application.config["GEMINI_API_KEY"] = "test-phase2-key"
    assert client.post("/outreach/ai/proposal", json={"topic": "AI"}).status_code == 400
    assert client.post("/outreach/ai/rewrite", json={"original_text": "hi"}).status_code == 400
    assert client.post("/outreach/ai/lead-analysis", json={}).status_code == 400

    class _FakeResp:
        status_code = 200

        def __init__(self, payload_obj: dict):
            self._text = json.dumps(payload_obj)

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": self._text}]}}]}

    def _fake_post(url, headers=None, json=None, timeout=30):
        prompt = json["contents"][0]["parts"][0]["text"]
        if '"subject" and "body"' in prompt:
            return _FakeResp({"subject": "AI Workshop Proposal", "body": "Dear Prof. Rohan,\n\nLet us collaborate."})
        if '"message": "..."' in prompt:
            return _FakeResp({"message": "Hello Prof. Rohan, checking in on the AI Bootcamp at Sunrise Institute."})
        if '"proposal_text"' in prompt:
            return _FakeResp({"title": "Applied GenAI Workshop", "proposal_text": "1. Executive Overview\nHands-on training."})
        if '"suggestions"' in prompt:
            return _FakeResp(
                {
                    "summary": "High momentum; share syllabus now.",
                    "recommended_next_days": 2,
                    "suggestions": [
                        {
                            "action": "Send syllabus PDF on WhatsApp",
                            "channel": "WhatsApp",
                            "talking_point": "Highlight hands-on project portfolio.",
                        }
                    ],
                }
            )
        if '"conversion_likelihood"' in prompt:
            return _FakeResp(
                {
                    "conversion_likelihood": "High",
                    "score": 82,
                    "summary": "Strong engagement from TPO.",
                    "strengths": ["Direct TPO contact"],
                    "risks": ["Dates not locked"],
                    "recommended_action": "Propose two workshop dates this week.",
                }
            )
        return _FakeResp({"rewritten_text": "Dear Sir, following up on our institutional partnership discussion."})

    monkeypatch.setattr(gemini_mod.requests, "post", _fake_post)

    # 1. Email Generator
    r_email = client.post(
        "/outreach/ai/email",
        json={"institution_id": ctx["inst_id"], "contact_id": ctx["contact_id"], "purpose": "Workshop Invitation"},
    )
    assert r_email.status_code == 200
    assert r_email.get_json()["subject"] == "AI Workshop Proposal"

    # 2. WhatsApp Generator
    r_wa = client.post(
        "/outreach/whatsapp/generate",
        json={"institution_id": ctx["inst_id"], "contact_id": ctx["contact_id"], "lead_id": ctx["alpha_lead_id"]},
    )
    assert r_wa.status_code == 200
    assert r_wa.get_json()["wa_me_url"].startswith("https://wa.me/919876543210?text=")

    # 3. Workshop Proposal Generator
    r_prop = client.post(
        "/outreach/ai/proposal",
        json={"institution_id": ctx["inst_id"], "topic": "Generative AI Bootcamp"},
    )
    assert r_prop.status_code == 200
    assert r_prop.get_json()["title"] == "Applied GenAI Workshop"

    # 4. Follow-up Suggestions
    r_fu = client.post(
        "/outreach/ai/followup-suggestions",
        json={"lead_id": ctx["alpha_lead_id"]},
    )
    assert r_fu.status_code == 200
    assert r_fu.get_json()["recommended_next_days"] == 2

    # 5. Lead Analysis
    r_la = client.post(
        "/outreach/ai/lead-analysis",
        json={"lead_id": ctx["alpha_lead_id"]},
    )
    assert r_la.status_code == 200
    assert r_la.get_json()["conversion_likelihood"] == "High"
    assert r_la.get_json()["score"] == 82

    # 6. Message Rewriter
    r_rw = client.post(
        "/outreach/ai/rewrite",
        json={"original_text": "hey sir pls check workshop proposal", "tone": "Formal Academic", "channel": "Email"},
    )
    assert r_rw.status_code == 200
    assert "institutional partnership" in r_rw.get_json()["rewritten_text"]

    # RBAC: Employee Alpha cannot analyze Beta's lead
    _logout(client)
    _login(client, "alpha@example.com")
    assert client.post("/outreach/ai/lead-analysis", json={"lead_id": ctx["beta_lead_id"]}).status_code == 403
