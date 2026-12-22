"""Automated test suite for CampusBridge AI - Phase 1 modules."""

from __future__ import annotations

from pathlib import Path

import pytest

from app import create_app


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_db.json"
    app = create_app(
        "testing",
        overrides={
            "LOCAL_DEV_DB_PATH": str(db_file),
            "DATA_BACKEND": "local_dev",
            "ADMIN_EMAILS": {"director@campusbridge.ai"},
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
        follow_redirects=False,
    )


def _login(client, email: str, password: str = "StrongPass123!"):
    return client.post(
        "/auth/login",
        data={"email": email, "password": password},
        follow_redirects=False,
    )


def _logout(client):
    return client.post("/auth/logout", follow_redirects=False)


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["status"] == "ok"
    assert payload["backend"] == "local_dev"


def test_protected_routes_require_login(client):
    for route in ["/dashboard", "/institutions", "/contacts", "/leads", "/auth/users"]:
        resp = client.get(route, follow_redirects=False)
        assert resp.status_code == 302
        assert "/auth/login" in resp.headers["Location"]


def test_registration_login_logout_and_role_assignment(client):
    # First user becomes admin
    r1 = _register(client, "Admin User", "admin@example.com")
    assert r1.status_code == 302

    # Second user becomes employee
    r2 = _register(client, "Employee One", "emp1@example.com")
    assert r2.status_code == 302

    # Duplicate email rejected
    r_dup = _register(client, "Dup", "emp1@example.com")
    assert r_dup.status_code == 400

    # Wrong password rejected
    bad_login = _login(client, "admin@example.com", "WrongPassword")
    assert bad_login.status_code == 401

    # Admin login succeeds & can access /auth/users
    ok_login = _login(client, "admin@example.com")
    assert ok_login.status_code == 302
    users_page = client.get("/auth/users")
    assert users_page.status_code == 200
    assert b"Employee One" in users_page.data

    # Logout clears session
    _logout(client)
    assert client.get("/dashboard").status_code == 302

    # Employee login succeeds but is blocked from /auth/users
    _login(client, "emp1@example.com")
    assert client.get("/auth/users").status_code == 403


def test_forgot_password_validation_and_submission(client):
    _register(client, "User One", "user1@example.com")
    bad = client.post("/auth/forgot-password", data={"email": "not-an-email"})
    assert bad.status_code == 400

    ok = client.post(
        "/auth/forgot-password",
        data={"email": "user1@example.com"},
        follow_redirects=True,
    )
    assert ok.status_code == 200
    assert b"Local Development Mode" in ok.data


def test_institution_crud_search_and_filters(client):
    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")

    # Reject dangerous javascript: URL
    bad_url = client.post(
        "/institutions/create",
        data={
            "name": "Test Institute",
            "institution_type": "Engineering College",
            "city": "Pune",
            "state": "Maharashtra",
            "website": "javascript:alert(1)",
        },
    )
    assert bad_url.status_code == 400

    # Create two institutions
    c1 = client.post(
        "/institutions/create",
        data={
            "name": "Apex Institute of Technology",
            "institution_type": "Engineering College",
            "university_affiliation": "Savitribai Phule Pune University",
            "city": "Pune",
            "state": "Maharashtra",
            "website": "https://apex.edu.in",
            "email": "placements@apex.edu.in",
            "phone": "+91 9876543210",
            "address": "Shivaji Nagar, Pune",
            "notes": "Interested in AI workshops.",
        },
        follow_redirects=True,
    )
    assert c1.status_code == 200
    assert b"Apex Institute of Technology" in c1.data

    client.post(
        "/institutions/create",
        data={
            "name": "Southern Management Academy",
            "institution_type": "Management Institute",
            "city": "Chennai",
            "state": "Tamil Nadu",
        },
        follow_redirects=True,
    )

    # Filter by city & search
    res_pune = client.get("/institutions?city=Pune")
    assert b"Apex Institute of Technology" in res_pune.data
    assert b"Southern Management Academy" not in res_pune.data

    res_search = client.get("/institutions?q=Southern")
    assert b"Southern Management Academy" in res_search.data
    assert b"Apex Institute of Technology" not in res_search.data

    # Edit & Delete
    store = client.application.extensions["campusbridge_store"]
    apex_id = next(
        i["id"]
        for i in store.list_docs("institutions")
        if i["name"] == "Apex Institute of Technology"
    )
    edit_resp = client.post(
        f"/institutions/{apex_id}/edit",
        data={
            "name": "Apex Engineering University",
            "institution_type": "University",
            "city": "Pune",
            "state": "Maharashtra",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert b"Apex Engineering University" in edit_resp.data

    del_resp = client.post(f"/institutions/{apex_id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert store.get_doc("institutions", apex_id) is None


def test_contact_and_lead_workflow_rbac_and_dashboard_metrics(client):
    # Setup admin & two employees
    _register(client, "Admin Lead", "admin@example.com")
    _register(client, "Emp Alpha", "alpha@example.com")
    _register(client, "Emp Beta", "beta@example.com")

    store = client.application.extensions["campusbridge_store"]
    users_by_email = {u["email"]: u for u in store.list_docs("users")}
    alpha_uid = users_by_email["alpha@example.com"]["uid"]
    beta_uid = users_by_email["beta@example.com"]["uid"]

    # Admin creates an institution and contact
    _login(client, "admin@example.com")
    client.post(
        "/institutions/create",
        data={
            "name": "National College of Engineering",
            "institution_type": "Engineering College",
            "city": "Bengaluru",
            "state": "Karnataka",
        },
    )
    inst_id = store.list_docs("institutions")[0]["id"]

    client.post(
        "/contacts/create",
        data={
            "full_name": "Dr. Meera Nair",
            "institution_id": inst_id,
            "designation": "Training and Placement Officer",
            "department": "Placement Cell",
            "email": "tpo@nce.edu.in",
            "phone": "+91 9988776655",
            "linkedin_url": "https://linkedin.com/in/meeranair",
            "notes": "Key decision maker.",
        },
    )
    contact_id = store.list_docs("contacts")[0]["id"]

    # Admin creates two leads: one assigned to Alpha, one assigned to Beta
    client.post(
        "/leads/create",
        data={
            "title": "GenAI Bootcamp 2027",
            "institution_id": inst_id,
            "contact_id": contact_id,
            "status": "Interested",
            "assigned_to": alpha_uid,
            "next_followup_date": "2027-01-15",
            "notes": "Needs proposal deck.",
        },
    )
    client.post(
        "/leads/create",
        data={
            "title": "Cloud Architecture Workshop",
            "institution_id": inst_id,
            "contact_id": contact_id,
            "status": "Converted",
            "assigned_to": beta_uid,
            "next_followup_date": "",
        },
    )

    leads = {l["title"]: l for l in store.list_docs("leads")}
    alpha_lead_id = leads["GenAI Bootcamp 2027"]["id"]
    beta_lead_id = leads["Cloud Architecture Workshop"]["id"]

    # Admin updates status and adds note on Alpha's lead
    client.post(
        f"/leads/{alpha_lead_id}/status",
        data={
            "status": "Meeting Scheduled",
            "next_followup_date": "2027-01-20",
            "status_note": "Confirmed Zoom call with TPO.",
        },
    )
    client.post(
        f"/leads/{alpha_lead_id}/notes",
        data={"note": "Shared syllabus PDF ahead of meeting."},
    )

    updated_lead = store.get_doc("leads", alpha_lead_id)
    assert updated_lead["status"] == "Meeting Scheduled"
    assert len(updated_lead["history"]) == 3

    # Verify Admin Dashboard displays exact dynamic metrics
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    html = dash.data.decode("utf-8")
    assert "50.0%" in html  # 1 Converted out of 2 leads
    assert "National College of Engineering" in html

    # Verify Employee isolation: Alpha sees own lead, gets 403 on Beta's lead
    _logout(client)
    _login(client, "alpha@example.com")

    leads_page = client.get("/leads")
    assert b"GenAI Bootcamp 2027" in leads_page.data
    assert b"Cloud Architecture Workshop" not in leads_page.data

    assert client.get(f"/leads/{alpha_lead_id}").status_code == 200
    assert client.get(f"/leads/{beta_lead_id}").status_code == 403

    # Alpha's dashboard shows 0.0% conversion (only 1 accessible lead in Meeting Scheduled)
    alpha_dash = client.get("/dashboard").data.decode("utf-8")
    assert "0.0%" in alpha_dash


def test_admin_user_management_and_deactivation(client):
    _register(client, "Super Admin", "admin@example.com")
    _register(client, "Staff Member", "staff@example.com")

    store = client.application.extensions["campusbridge_store"]
    staff_uid = next(
        u["uid"] for u in store.list_docs("users") if u["email"] == "staff@example.com"
    )

    _login(client, "admin@example.com")

    # Promote staff member to admin
    promote = client.post(
        f"/auth/users/{staff_uid}/role",
        data={"role": "admin"},
        follow_redirects=True,
    )
    assert promote.status_code == 200
    assert store.get_doc("users", staff_uid)["role"] == "admin"

    # Deactivate staff member
    toggle = client.post(
        f"/auth/users/{staff_uid}/toggle-active",
        follow_redirects=True,
    )
    assert toggle.status_code == 200
    assert store.get_doc("users", staff_uid)["is_active"] is False

    # Deactivated user cannot sign in
    _logout(client)
    blocked = _login(client, "staff@example.com")
    assert blocked.status_code == 401


def test_contact_search_filter_edit_and_delete(client):
    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")

    client.post(
        "/institutions/create",
        data={
            "name": "Metro Engineering College",
            "institution_type": "Engineering College",
            "city": "Hyderabad",
            "state": "Telangana",
        },
    )
    store = client.application.extensions["campusbridge_store"]
    inst_id = store.list_docs("institutions")[0]["id"]

    client.post(
        "/contacts/create",
        data={
            "full_name": "Prof. Kiran Rao",
            "institution_id": inst_id,
            "designation": "HOD",
            "department": "AI & Data Science",
            "email": "kiran@metro.edu",
        },
    )
    contact_id = store.list_docs("contacts")[0]["id"]

    # Filter by designation
    filtered = client.get("/contacts?designation=HOD&q=Kiran")
    assert filtered.status_code == 200
    assert b"Prof. Kiran Rao" in filtered.data

    # Edit contact
    edited = client.post(
        f"/contacts/{contact_id}/edit",
        data={
            "full_name": "Dr. Kiran Rao",
            "institution_id": inst_id,
            "designation": "College Director",
            "department": "Administration",
            "email": "director@metro.edu",
        },
        follow_redirects=True,
    )
    assert edited.status_code == 200
    assert b"Dr. Kiran Rao" in edited.data

    # Delete contact
    deleted = client.post(f"/contacts/{contact_id}/delete", follow_redirects=True)
    assert deleted.status_code == 200
    assert store.get_doc("contacts", contact_id) is None


def test_csrf_protection_enforced_when_enabled(tmp_path: Path):
    app = create_app(
        "development",
        overrides={
            "LOCAL_DEV_DB_PATH": str(tmp_path / "csrf_db.json"),
            "DATA_BACKEND": "local_dev",
            "WTF_CSRF_ENABLED": True,
        },
    )
    with app.test_client() as csrf_client:
        login_page = csrf_client.get("/auth/login")
        assert login_page.status_code == 200
        assert b"csrf_token" in login_page.data

        # POST without CSRF token must fail with 400
        no_csrf_post = csrf_client.post(
            "/auth/login",
            data={"email": "x@example.com", "password": "Password123!"},
        )
        assert no_csrf_post.status_code == 400


def test_production_config_requires_firebase_and_secret():
    from config import ProductionConfig

    with pytest.raises(RuntimeError):
        ProductionConfig.validate()


def test_ai_autofill_requires_gemini_key_and_validates_input(client):
    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")
    client.application.config["GEMINI_API_KEY"] = ""

    short_resp = client.post(
        "/institutions/ai-autofill",
        json={"institution_name": "AB"},
    )
    assert short_resp.status_code == 400

    missing_key_resp = client.post(
        "/institutions/ai-autofill",
        json={"institution_name": "COEP Technological University"},
    )
    assert missing_key_resp.status_code == 503
    assert missing_key_resp.get_json()["config_missing"] is True


def test_ai_autofill_institution_and_contact_with_mocked_gemini(client, monkeypatch):
    import json as py_json
    import services.gemini_service as gemini_mod

    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")
    client.application.config["GEMINI_API_KEY"] = "test-gemini-key"

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    def _fake_post(url, headers=None, json=None, timeout=30):
        prompt_text = json["contents"][0]["parts"][0]["text"]
        if "contacts" in prompt_text and '"institution"' in prompt_text:
            body_json = {
                "institution": {
                    "name": "COEP Technological University",
                    "institution_type": "University",
                    "university_affiliation": "Public Unitary University",
                    "city": "Pune",
                    "state": "Maharashtra",
                    "website": "https://www.coeptech.ac.in",
                    "address": "Wellesley Road, Shivajinagar, Pune",
                    "email": "registrar@coeptech.ac.in",
                    "phone": "+91 20 2550 7000",
                    "notes": "Autonomous public technological university in Pune.",
                },
                "contacts": [
                    {
                        "full_name": "Dr. Sandeep Meshram",
                        "designation": "Training and Placement Officer",
                        "department": "Training & Placement Cell",
                        "email": "tpo@coeptech.ac.in",
                        "phone": "+91 20 2550 7022",
                        "linkedin_url": "javascript:alert(1)",
                        "notes": "Official Placement Cell contact.",
                    }
                ],
            }
        else:
            body_json = {
                "contact": {
                    "full_name": "Prof. Anita Deshmukh",
                    "designation": "HOD",
                    "department": "Computer Engineering",
                    "email": "hod.comp@coeptech.ac.in",
                    "phone": "+91 20 2550 7100",
                    "linkedin_url": "https://www.linkedin.com/in/anita-deshmukh",
                    "notes": "Head of Computer Engineering.",
                }
            }

        return _FakeResp(
            200,
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": f"```json\n{py_json.dumps(body_json)}\n```"}]},
                        "groundingMetadata": {
                            "groundingChunks": [
                                {
                                    "web": {
                                        "uri": "https://www.coeptech.ac.in",
                                        "title": "COEP Tech Official Website",
                                    }
                                },
                                {
                                    "web": {
                                        "uri": "javascript:evil()",
                                        "title": "Blocked XSS Source",
                                    }
                                },
                            ]
                        },
                    }
                ]
            },
        )

    monkeypatch.setattr(gemini_mod.requests, "post", _fake_post)

    # 1. Test Institution AI Auto-Fill endpoint
    ai_resp = client.post(
        "/institutions/ai-autofill",
        json={"institution_name": "COEP Tech Pune"},
    )
    assert ai_resp.status_code == 200
    data = ai_resp.get_json()
    assert data["institution"]["city"] == "Pune"
    assert data["institution"]["state"] == "Maharashtra"
    assert data["institution"]["phone"] == "+91 20 2550 7000"
    assert len(data["contacts"]) == 1
    assert data["contacts"][0]["full_name"] == "Dr. Sandeep Meshram"
    assert data["contacts"][0]["linkedin_url"] == ""  # javascript: URL sanitized
    assert len(data["sources"]) == 1  # javascript: source filtered out
    assert data["sources"][0]["uri"] == "https://www.coeptech.ac.in"

    # 2. Saving institution with contacts_json saves institution + included contact only
    create_resp = client.post(
        "/institutions/create",
        data={
            **data["institution"],
            "contacts_json": py_json.dumps(
                [
                    {**data["contacts"][0], "include": True},
                    {
                        "full_name": "Ignored Contact",
                        "designation": "Professor",
                        "include": False,
                    },
                ]
            ),
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"Saved 1 linked contact(s)" in create_resp.data

    store = client.application.extensions["campusbridge_store"]
    insts = store.list_docs("institutions")
    contacts = store.list_docs("contacts")
    assert len(insts) == 1
    assert len(contacts) == 1
    assert contacts[0]["full_name"] == "Dr. Sandeep Meshram"
    assert contacts[0]["phone"] == "+91 20 2550 7022"
    assert contacts[0]["institution_id"] == insts[0]["id"]

    # 3. Test Contact AI Auto-Fill endpoint
    contact_ai_resp = client.post(
        "/contacts/ai-autofill",
        json={
            "institution_id": insts[0]["id"],
            "contact_name": "Prof. Anita Deshmukh",
        },
    )
    assert contact_ai_resp.status_code == 200
    c_data = contact_ai_resp.get_json()
    assert c_data["contact"]["designation"] == "HOD"
    assert c_data["contact"]["phone"] == "+91 20 2550 7100"


def test_ai_autofill_falls_back_when_search_grounding_returns_429(client, monkeypatch):
    import json as py_json
    import services.gemini_service as gemini_mod
    from services.web_lookup import is_safe_public_url

    # SSRF protection checks
    assert is_safe_public_url("http://127.0.0.1/secret") is False
    assert is_safe_public_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_safe_public_url("javascript:alert(1)") is False

    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")
    client.application.config["GEMINI_API_KEY"] = "test-free-tier-key"
    client.application.config["GEMINI_USE_SEARCH_GROUNDING"] = "auto"

    class _FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.setattr(
        gemini_mod,
        "gather_public_web_context",
        lambda q, **kwargs: {
            "context_text": "Fetched Page (https://paruluniversity.ac.in): Vadodara, Gujarat. info@paruluniversity.ac.in",
            "sources": [{"title": "Parul University", "uri": "https://paruluniversity.ac.in"}],
        },
    )

    calls = []

    def _fake_post(url, headers=None, json=None, timeout=30):
        calls.append(json)
        if "tools" in json:
            return _FakeResp(429, {"error": {"message": "You exceeded your current quota"}})
        body_json = {
            "institution": {
                "name": "Parul University",
                "institution_type": "University",
                "university_affiliation": "Private University",
                "city": "Vadodara",
                "state": "Gujarat",
                "website": "https://paruluniversity.ac.in",
                "address": "P.O. Limda, Tal. Waghodia, Vadodara",
                "email": "info@paruluniversity.ac.in",
                "phone": "+91 2668 260300",
                "notes": "Multidisciplinary private university in Vadodara, Gujarat.",
            },
            "contacts": [],
        }
        return _FakeResp(
            200,
            {"candidates": [{"content": {"parts": [{"text": py_json.dumps(body_json)}]}}]},
        )

    monkeypatch.setattr(gemini_mod.requests, "post", _fake_post)

    resp = client.post(
        "/institutions/ai-autofill",
        json={"institution_name": "Parul University"},
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["institution"]["city"] == "Vadodara"
    assert payload["institution"]["state"] == "Gujarat"
    assert payload["sources"][0]["uri"] == "https://paruluniversity.ac.in"
    assert len(calls) == 2
    assert "tools" in calls[0]
    assert "tools" not in calls[1]


def test_full_page_footer_contact_extraction_and_channels(client, monkeypatch):
    import services.web_lookup as wl
    import services.gemini_service as gemini_mod

    long_padding = "Academic excellence and research programs. " * 200
    fake_html = (
        f"<html><body><header>Welcome</header><main>{long_padding}</main>"
        "<footer>Training &amp; Placement Cell Contact: +91 2668 260300 "
        "Email: placement@paruluniversity.ac.in</footer></body></html>"
    )

    class _FakePageResp:
        status_code = 200
        headers = {"Content-Type": "text/html; charset=utf-8"}
        encoding = "utf-8"

        def iter_content(self, chunk_size=16384):
            yield fake_html.encode("utf-8")

    monkeypatch.setattr(wl, "is_safe_public_url", lambda u: True)
    monkeypatch.setattr(wl.requests, "get", lambda *a, **kw: _FakePageResp())

    page = wl._fetch_page_summary("https://paruluniversity.ac.in/placements")
    assert page is not None
    assert any(e["value"] == "placement@paruluniversity.ac.in" for e in page["emails"])
    assert any("2668 260300" in p["value"] for p in page["phones"])

    # Also verify /contacts/ai-autofill returns extracted_channels when website is stored
    _register(client, "Admin User", "admin@example.com")
    _login(client, "admin@example.com")
    client.application.config["GEMINI_API_KEY"] = "test-free-key"
    client.application.config["GEMINI_USE_SEARCH_GROUNDING"] = "false"

    client.post(
        "/institutions/create",
        data={
            "name": "Parul University",
            "institution_type": "University",
            "city": "Vadodara",
            "state": "Gujarat",
            "website": "https://paruluniversity.ac.in",
        },
    )
    store = client.application.extensions["campusbridge_store"]
    inst_id = store.list_docs("institutions")[0]["id"]

    monkeypatch.setattr(
        gemini_mod,
        "gather_public_web_context",
        lambda q, website_url="", contact_name="": {
            "context_text": "Training & Placement Cell placement@paruluniversity.ac.in +91 2668 260300",
            "sources": [{"title": "Official Website", "uri": "https://paruluniversity.ac.in"}],
            "extracted_emails": page["emails"],
            "extracted_phones": page["phones"],
            "openalex_faculty": [{"full_name": "Dr. Devendra Patel", "designation": "Professor", "department": "Computer Science"}],
            "resolved_website": "https://paruluniversity.ac.in",
        },
    )

    class _FakeGeminiResp:
        status_code = 200

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"contact": {"full_name": "", "designation": "Training and Placement Officer", "department": "Training & Placement", "email": "", "phone": "", "linkedin_url": "", "notes": ""}, "candidates": []}'
                                }
                            ]
                        }
                    }
                ]
            }

    monkeypatch.setattr(gemini_mod.requests, "post", lambda *a, **kw: _FakeGeminiResp())

    res = client.post("/contacts/ai-autofill", json={"institution_id": inst_id})
    assert res.status_code == 200
    body = res.get_json()
    assert len(body["extracted_channels"]["emails"]) >= 1
    assert len(body["extracted_channels"]["phones"]) >= 1
    assert any(c["full_name"] == "Official Placement / Contact Office" for c in body["candidates"])
    assert any(c["full_name"] == "Dr. Devendra Patel" for c in body["candidates"])


def test_demo_config_requires_strong_secret_and_disables_debug(monkeypatch):
    from config import DemoConfig, get_config

    monkeypatch.setenv("SECRET_KEY", "")
    monkeypatch.setattr(DemoConfig, "SECRET_KEY", "")
    with pytest.raises(RuntimeError):
        get_config("demo")

    monkeypatch.setenv("SECRET_KEY", "a-very-strong-render-generated-secret-12345")
    cfg = get_config("demo")
    assert cfg is DemoConfig
    assert cfg.DEBUG is False
    assert cfg.SECRET_KEY == "a-very-strong-render-generated-secret-12345"





