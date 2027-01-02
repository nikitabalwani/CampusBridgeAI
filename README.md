# CampusBridge AI

**Smarter Institutional Connections, Powered by AI**

CampusBridge AI is an enterprise Institutional Outreach & Partnership Management Platform designed for managing college partnerships, faculty contacts, outreach leads, workshops, communications, and follow-ups.

---

## Current Status: Phase 2 Complete

### Implemented in Phase 1
- **Modular Flask Architecture**: Application factory (`app.py`), environment-based config (`config.py`), Firebase initializer (`firebase_config.py`), Blueprints (`routes/`), repository layer (`services/firebase_service.py`), validation helpers (`services/validators.py`).
- **Module 1 — Authentication & RBAC**: Login, Registration, Forgot Password, Logout, Protected Routes, Admin and Employee roles, and an Admin Team & Role Management console (`/auth/users`).
- **Module 2 — Executive Dashboard**: Dynamic KPI cards (Total Institutions, Total Contacts, Total Leads, Interested Institutions, Meetings Scheduled, Workshops Conducted, Pending Follow-ups, Conversion Rate), Chart.js Lead Status & Monthly Outreach charts, Upcoming Follow-ups, Recent Institutions, and Recent Activities.
- **Module 3 — Institution Management**: Create, view, edit, delete (with confirmation), search, filter by city and state, bulk CSV import with duplicate detection, plus Gemini AI Institution & Contact Auto-Fill.
- **Module 4 — Contact Management**: Create, view, edit, delete (with confirmation), search, filter by institution and designation, bulk CSV import with duplicate detection, plus AI Faculty/TPO Contact Lookup.
- **Module 5 — Lead Management**: Full pipeline across all 8 statuses (`New`, `Contacted`, `Interested`, `Meeting Scheduled`, `Proposal Sent`, `Negotiation`, `Converted`, `Not Interested`), Table & drag-and-drop Kanban Board views, employee assignment, quick status updates, notes, chronological lead history, search, and filters.

### Implemented in Phase 2
- **Module 6 — Follow-up Management**: Schedule follow-ups with due dates, reminder times, priorities (`Low`, `Medium`, `High`, `Urgent`), employee assignment, overdue detection & filtering, topbar notification bell alerts, and one-click completion/reopen.
- **Meeting Scheduler & Calendar Invites**: Schedule online/in-person campus meetings (`/meetings`) with downloadable `.ics` calendar invites.
- **Module 7 — WhatsApp `wa.me` Integration**: Phone normalization, `https://wa.me/PHONE_NUMBER?text=ENCODED_MESSAGE` builder, Gemini message drafting, live message & link preview, click-to-chat opening, communication logging, and manual status updates (`Drafted`, `Opened in WhatsApp`, `Sent`, `Replied`, `No Response`).
- **Module 9 — Gemini AI Assistant**: Dedicated AI Outreach Studio (`/outreach/ai`) featuring AI Email Generator, AI WhatsApp Message Generator, Workshop Proposal Generator, Follow-up Suggestions, Lead Analysis, Message Rewriter, and AI Meeting Notes -> Action Items extractor on Lead details, plus global `Ctrl+K` quick search.

### Upcoming in Phase 3
- Module 8: PHP & PHPMailer Email Management
- Module 10: RAG Knowledge Assistant (PyMuPDF, python-docx, ChromaDB, Gemini Embeddings)
- Module 11: Workshop Management
- Module 12: Analytics & Excel/PDF Reports

---

## Project Structure

```text
CampusBridgeAi/
├── app.py
├── config.py
├── firebase_config.py
├── requirements.txt
├── .env.example
├── README.md
├── routes/
│   ├── auth.py
│   ├── dashboard.py
│   ├── institutions.py
│   ├── contacts.py
│   └── leads.py
├── services/
│   ├── auth_helpers.py
│   ├── firebase_service.py
│   └── validators.py
├── rag/                 # Reserved for Phase 2 RAG modules
├── php_mailer/          # Reserved for Phase 2 PHPMailer integration
├── templates/
├── static/
├── uploads/
└── tests/
    └── test_phase1.py
```

---

## Setup & Installation

### 1. Create and Activate Virtual Environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(On Linux/macOS: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`)*

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and update the settings:

```powershell
Copy-Item .env.example .env
```

---

## Firebase Configuration (Production / Live Firebase Mode)

To connect CampusBridge AI to real **Firebase Authentication** and **Cloud Firestore**:

1. Open the [Firebase Console](https://console.firebase.google.com/) and create (or select) a project.
2. **Enable Authentication**:
   - Go to **Build -> Authentication -> Sign-in method**.
   - Enable **Email/Password**.
3. **Create Cloud Firestore Database**:
   - Go to **Build -> Firestore Database -> Create database** (choose production mode and your region).
4. **Download Service Account Credentials**:
   - Go to **Project Settings -> Service accounts -> Generate new private key**.
   - Save the JSON file inside `credentials/firebase-adminsdk.json` (never commit this file to version control).
5. **Copy Web API Key**:
   - Go to **Project Settings -> General -> Web API Key**.
6. **Update `.env`**:
   ```env
   DATA_BACKEND=firebase
   FIREBASE_CREDENTIALS_PATH=credentials/firebase-adminsdk.json
   FIREBASE_PROJECT_ID=your-firebase-project-id
   FIREBASE_WEB_API_KEY=your-firebase-web-api-key
   ADMIN_EMAILS=admin@yourcompany.com
   ```

> **Local Development Fallback:** If Firebase credentials are not yet available locally, set `DATA_BACKEND=local_dev` in `.env` (only permitted when `FLASK_ENV=development`). This stores data locally in `instance/local_dev_db.json` with hashed passwords and the exact same repository API, clearly labeled in the UI as **Local Dev Store**. Production mode (`FLASK_ENV=production`) strictly requires `DATA_BACKEND=firebase`.

---

## Running Locally

```powershell
.\.venv\Scripts\python.exe app.py
```

Then open `http://127.0.0.1:5000` in your browser.

### Role Provisioning on First Launch
- Any email listed in `ADMIN_EMAILS` is provisioned as `admin` upon registration.
- Additionally, the very first registered user in an empty database is automatically provisioned as `admin` so you can immediately manage team roles via **Team & Roles** (`/auth/users`). Subsequent public registrations default to `employee`.

---

## Running Automated Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

---

## Production & Render Deployment

### One-Click Blueprint Deployment on Render
This repository includes [render.yaml](render.yaml) and [Procfile](Procfile) configured for Render:
1. Push your repository to GitHub (`.env` stays excluded).
2. On [Render](https://render.com), click **New -> Blueprint** (or **New -> Web Service**) and connect your GitHub repository.
3. Enter your `GEMINI_API_KEY` when prompted. Render automatically generates a strong `SECRET_KEY`, serves via Waitress (`waitress-serve --host=0.0.0.0 --port=$PORT app:app`), and health-checks `/health`.
4. By default, `render.yaml` uses `FLASK_ENV=demo` (`DEBUG=False`, HTTPS secure cookies, ephemeral local store). For persistent cloud data, switch `FLASK_ENV=production`, `DATA_BACKEND=firebase`, and add `FIREBASE_CREDENTIALS_JSON`, `FIREBASE_PROJECT_ID`, and `FIREBASE_WEB_API_KEY`.

### Manual Server Notes
- Set `FLASK_ENV=production`, a strong random `SECRET_KEY`, `SESSION_COOKIE_SECURE=true`, and `DATA_BACKEND=firebase`.
- Serve behind HTTPS with a WSGI server such as Waitress (`waitress-serve --listen=0.0.0.0:8000 app:app`) or Gunicorn on Linux (`gunicorn -w 4 -b 0.0.0.0:8000 app:app`).

---

## Pushing to GitHub Safely (Hiding API Keys & Credentials)

[.gitignore](.gitignore) is already configured to exclude `.env`, `.env.*` (while keeping `.env.example`), `credentials/`, `*firebase-adminsdk*.json`, `instance/`, `.venv/`, and `uploads/*`.

Before pushing to GitHub, run:

```powershell
git init
git status
```

Verify that `.env`, `instance/`, `credentials/`, and `.venv/` do **not** appear in `git status`, then commit and push:

```powershell
git add .
git commit -m "Initial CampusBridge AI setup"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo>.git
git push -u origin main
```

When someone clones your repository, they copy `.env.example` to `.env` and fill in their own `GEMINI_API_KEY` and Firebase credentials locally.
