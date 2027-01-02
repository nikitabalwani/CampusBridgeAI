"""Institution Management Blueprint (Module 3)."""

from __future__ import annotations

import csv
import io
import json

from flask import (
    Blueprint,
    Response,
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

institutions_bp = Blueprint("institutions", __name__, url_prefix="/institutions")


def _extract_institution_form(form_data) -> tuple[dict[str, str], list[str]]:
    errors: list[str] = []
    name = clean_str(form_data.get("name"))
    institution_type = clean_str(form_data.get("institution_type"))
    university_affiliation = clean_str(form_data.get("university_affiliation"))
    city = clean_str(form_data.get("city"))
    state = clean_str(form_data.get("state"))
    address = clean_str(form_data.get("address"))
    notes = clean_str(form_data.get("notes"))

    if len(name) < 2:
        errors.append("Institution name is required (minimum 2 characters).")
    if institution_type not in current_app.config["INSTITUTION_TYPES"]:
        errors.append("Please select a valid institution type.")
    if not city:
        errors.append("City is required.")
    if not state:
        errors.append("State is required.")

    website, url_err = validate_http_url(form_data.get("website"), "Website")
    if url_err:
        errors.append(url_err)

    email, email_err = validate_email_field(
        form_data.get("email"), "Institution email", required=False
    )
    if email_err:
        errors.append(email_err)

    phone, phone_err = validate_phone_field(
        form_data.get("phone"), "Contact number", required=False
    )
    if phone_err:
        errors.append(phone_err)

    payload = {
        "name": name,
        "institution_type": institution_type,
        "university_affiliation": university_affiliation,
        "city": city,
        "state": state,
        "website": website,
        "address": address,
        "email": email,
        "phone": phone,
        "notes": notes,
    }
    return payload, errors


@institutions_bp.route("", methods=["GET"])
@login_required
def list_institutions():
    store = get_data_store()
    all_institutions = store.list_docs("institutions")

    q = clean_str(request.args.get("q")).lower()
    city_filter = clean_str(request.args.get("city"))
    state_filter = clean_str(request.args.get("state"))
    type_filter = clean_str(request.args.get("institution_type"))

    cities = sorted({i.get("city", "") for i in all_institutions if i.get("city")})
    states = sorted({i.get("state", "") for i in all_institutions if i.get("state")})

    filtered = []
    for inst in all_institutions:
        if city_filter and inst.get("city", "").lower() != city_filter.lower():
            continue
        if state_filter and inst.get("state", "").lower() != state_filter.lower():
            continue
        if type_filter and inst.get("institution_type", "") != type_filter:
            continue
        if q:
            haystack = " ".join(
                [
                    inst.get("name", ""),
                    inst.get("university_affiliation", ""),
                    inst.get("city", ""),
                    inst.get("state", ""),
                    inst.get("email", ""),
                    inst.get("institution_type", ""),
                ]
            ).lower()
            if q not in haystack:
                continue
        filtered.append(inst)

    return render_template(
        "institutions/list.html",
        institutions=filtered,
        cities=cities,
        states=states,
        q=request.args.get("q", ""),
        city_filter=city_filter,
        state_filter=state_filter,
        type_filter=type_filter,
        total_count=len(all_institutions),
    )


def _save_optional_contacts(
    raw_contacts_json: str, institution: dict, store
) -> int:
    """Create validated contacts submitted alongside a new institution."""
    if not raw_contacts_json:
        return 0
    try:
        items = json.loads(raw_contacts_json)
    except json.JSONDecodeError:
        return 0
    if not isinstance(items, list):
        return 0

    created_count = 0
    allowed_designations = current_app.config["CONTACT_DESIGNATIONS"]
    for item in items[:10]:
        if not isinstance(item, dict) or not item.get("include", True):
            continue
        full_name = clean_str(item.get("full_name"))
        if len(full_name) < 2:
            continue
        designation = clean_str(item.get("designation"))
        if designation not in allowed_designations:
            designation = "Other Institutional Representative"
        email, email_err = validate_email_field(item.get("email"), "Email", required=False)
        phone, phone_err = validate_phone_field(item.get("phone"), "Phone", required=False)
        linkedin_url, url_err = validate_http_url(item.get("linkedin_url"), "LinkedIn")

        contact_doc = store.create_doc(
            "contacts",
            {
                "full_name": full_name,
                "institution_id": institution["id"],
                "institution_name": institution["name"],
                "designation": designation,
                "department": clean_str(item.get("department")),
                "email": "" if email_err else email,
                "phone": "" if phone_err else phone,
                "linkedin_url": "" if url_err else linkedin_url,
                "notes": clean_str(item.get("notes")),
                "created_by": g.current_user["uid"],
                "created_by_name": g.current_user["full_name"],
            },
        )
        log_activity(
            actor=g.current_user,
            action="create",
            entity_type="contact",
            entity_id=contact_doc["id"],
            summary=f"Added contact '{contact_doc['full_name']}' ({contact_doc['designation']}) at {institution['name']}.",
        )
        created_count += 1
    return created_count


@institutions_bp.route("/ai-autofill", methods=["POST"])
@login_required
def ai_autofill_institution():
    data = request.get_json(silent=True) or {}
    institution_name = clean_str(data.get("institution_name"))
    city_hint = clean_str(data.get("city_hint"))

    if len(institution_name) < 3:
        return (
            jsonify(
                {"error": "Please enter at least 3 characters of the institution name."}
            ),
            400,
        )

    store = get_data_store()
    existing_match = next(
        (
            inst
            for inst in store.list_docs("institutions")
            if inst.get("name", "").strip().lower() == institution_name.lower()
        ),
        None,
    )

    try:
        gemini = GeminiService.from_app_config()
        result = gemini.lookup_institution_and_contacts(
            institution_name=institution_name,
            city_hint=city_hint,
            institution_types=current_app.config["INSTITUTION_TYPES"],
            contact_designations=current_app.config["CONTACT_DESIGNATIONS"],
        )
    except GeminiConfigError as exc:
        return jsonify({"error": str(exc), "config_missing": True}), 503
    except GeminiServiceError as exc:
        return jsonify({"error": str(exc)}), 502

    result["existing_institution"] = (
        {"id": existing_match["id"], "name": existing_match["name"]}
        if existing_match
        else None
    )
    return jsonify(result), 200


@institutions_bp.route("/create", methods=["GET", "POST"])
@login_required
def create_institution():
    if request.method == "POST":
        payload, errors = _extract_institution_form(request.form)
        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "institutions/form.html",
                    institution=payload,
                    is_edit=False,
                ),
                400,
            )

        store = get_data_store()
        payload["created_by"] = g.current_user["uid"]
        payload["created_by_name"] = g.current_user["full_name"]
        created = store.create_doc("institutions", payload)
        saved_contacts = _save_optional_contacts(
            request.form.get("contacts_json", ""), created, store
        )

        log_activity(
            actor=g.current_user,
            action="create",
            entity_type="institution",
            entity_id=created["id"],
            summary=f"Added institution '{created['name']}' ({created['city']}, {created['state']}).",
        )
        msg = f"Institution '{created['name']}' added successfully."
        if saved_contacts:
            msg += f" Saved {saved_contacts} linked contact(s)."
        flash(msg, "success")
        return redirect(url_for("institutions.detail_institution", inst_id=created["id"]))

    return render_template("institutions/form.html", institution={}, is_edit=False)


@institutions_bp.route("/<inst_id>", methods=["GET"])
@login_required
def detail_institution(inst_id: str):
    store = get_data_store()
    institution = store.get_doc("institutions", inst_id)
    if not institution:
        flash("Institution not found.", "warning")
        return redirect(url_for("institutions.list_institutions"))

    contacts = [
        c for c in store.list_docs("contacts") if c.get("institution_id") == inst_id
    ]
    leads = [
        l
        for l in store.list_docs("leads")
        if l.get("institution_id") == inst_id and can_access_lead(l, g.current_user)
    ]

    return render_template(
        "institutions/detail.html",
        institution=institution,
        contacts=contacts,
        leads=leads,
    )


@institutions_bp.route("/<inst_id>/edit", methods=["GET", "POST"])
@login_required
def edit_institution(inst_id: str):
    store = get_data_store()
    institution = store.get_doc("institutions", inst_id)
    if not institution:
        flash("Institution not found.", "warning")
        return redirect(url_for("institutions.list_institutions"))

    if request.method == "POST":
        payload, errors = _extract_institution_form(request.form)
        if errors:
            for err in errors:
                flash(err, "danger")
            payload["id"] = inst_id
            return (
                render_template(
                    "institutions/form.html",
                    institution=payload,
                    is_edit=True,
                ),
                400,
            )

        updated = store.update_doc("institutions", inst_id, payload)
        if updated and updated["name"] != institution.get("name"):
            for contact in store.list_docs("contacts"):
                if contact.get("institution_id") == inst_id:
                    store.update_doc(
                        "contacts", contact["id"], {"institution_name": updated["name"]}
                    )
            for lead in store.list_docs("leads"):
                if lead.get("institution_id") == inst_id:
                    store.update_doc(
                        "leads", lead["id"], {"institution_name": updated["name"]}
                    )

        log_activity(
            actor=g.current_user,
            action="update",
            entity_type="institution",
            entity_id=inst_id,
            summary=f"Updated institution '{payload['name']}'.",
        )
        flash(f"Institution '{payload['name']}' updated.", "success")
        return redirect(url_for("institutions.detail_institution", inst_id=inst_id))

    return render_template(
        "institutions/form.html", institution=institution, is_edit=True
    )


@institutions_bp.route("/<inst_id>/delete", methods=["POST"])
@login_required
def delete_institution(inst_id: str):
    store = get_data_store()
    institution = store.get_doc("institutions", inst_id)
    if not institution:
        flash("Institution not found.", "warning")
        return redirect(url_for("institutions.list_institutions"))

    inst_name = institution.get("name", "Institution")
    # Preserve referential integrity on linked records
    for contact in store.list_docs("contacts"):
        if contact.get("institution_id") == inst_id:
            store.update_doc(
                "contacts",
                contact["id"],
                {"institution_id": "", "institution_name": f"{inst_name} (Archived)"},
            )
    for lead in store.list_docs("leads"):
        if lead.get("institution_id") == inst_id:
            store.update_doc(
                "leads",
                lead["id"],
                {"institution_id": "", "institution_name": f"{inst_name} (Archived)"},
            )

    store.delete_doc("institutions", inst_id)
    log_activity(
        actor=g.current_user,
        action="delete",
        entity_type="institution",
        entity_id=inst_id,
        summary=f"Deleted institution '{inst_name}'.",
    )
    flash(f"Institution '{inst_name}' deleted.", "info")
    return redirect(url_for("institutions.list_institutions"))


@institutions_bp.route("/import/sample.csv", methods=["GET"])
@login_required
def download_sample_institutions_csv():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "name",
            "institution_type",
            "university_affiliation",
            "city",
            "state",
            "email",
            "phone",
            "website",
            "address",
            "notes",
        ]
    )
    writer.writerow(
        [
            "Example Engineering College",
            "Engineering College",
            "State Technical University",
            "Pune",
            "Maharashtra",
            "tpo@example.edu.in",
            "+91 20 12345678",
            "https://example.edu.in",
            "MG Road, Pune",
            "Strong CS & AI departments",
        ]
    )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=institutions_sample.csv"
        },
    )


@institutions_bp.route("/import", methods=["GET", "POST"])
@login_required
def import_institutions():
    summary = None
    if request.method == "POST":
        file = request.files.get("csv_file")
        if not file or not file.filename or not file.filename.lower().endswith(".csv"):
            flash("Please upload a valid .csv file.", "danger")
            return render_template("institutions/import.html", summary=None), 400

        try:
            raw_text = file.read(2 * 1024 * 1024).decode("utf-8-sig")
        except UnicodeDecodeError:
            flash("CSV file must be UTF-8 encoded.", "danger")
            return render_template("institutions/import.html", summary=None), 400

        reader = csv.DictReader(io.StringIO(raw_text))
        if not reader.fieldnames:
            flash("CSV file appears to be empty.", "danger")
            return render_template("institutions/import.html", summary=None), 400

        store = get_data_store()
        existing_keys = {
            (
                clean_str(i.get("name")).lower(),
                clean_str(i.get("city")).lower(),
            )
            for i in store.list_docs("institutions")
        }

        imported = 0
        duplicates = 0
        row_errors: list[str] = []

        for idx, row in enumerate(reader, start=2):
            if idx > 502:
                row_errors.append("Row limit (500 rows per import) reached.")
                break
            norm_row = {
                clean_str(k).lower(): clean_str(v)
                for k, v in row.items()
                if k is not None
            }
            payload, errors = _extract_institution_form(
                {
                    "name": norm_row.get("name") or norm_row.get("institution_name", ""),
                    "institution_type": norm_row.get("institution_type") or "Other",
                    "university_affiliation": norm_row.get("university_affiliation", ""),
                    "city": norm_row.get("city", ""),
                    "state": norm_row.get("state", ""),
                    "email": norm_row.get("email", ""),
                    "phone": norm_row.get("phone", ""),
                    "website": norm_row.get("website", ""),
                    "address": norm_row.get("address", ""),
                    "notes": norm_row.get("notes", ""),
                }
            )
            if errors:
                row_errors.append(f"Row {idx}: {' '.join(errors)}")
                continue

            dedup_key = (payload["name"].lower(), payload["city"].lower())
            if dedup_key in existing_keys:
                duplicates += 1
                continue

            existing_keys.add(dedup_key)
            payload["created_by"] = g.current_user["uid"]
            payload["created_by_name"] = g.current_user["full_name"]
            store.create_doc("institutions", payload)
            imported += 1

        if imported > 0:
            log_activity(
                actor=g.current_user,
                action="bulk_import",
                entity_type="institution",
                entity_id="csv",
                summary=f"Imported {imported} institution(s) from CSV ({duplicates} duplicates skipped).",
            )

        summary = {
            "imported": imported,
            "duplicates": duplicates,
            "errors": row_errors[:25],
        }
        flash(
            f"CSV import finished: {imported} imported, {duplicates} duplicate(s) skipped, {len(row_errors)} error(s).",
            "success" if imported > 0 else "info",
        )

    return render_template("institutions/import.html", summary=summary)
