document.addEventListener("DOMContentLoaded", function () {
  // Mobile sidebar toggle
  const sidebar = document.getElementById("cbSidebar");
  const backdrop = document.getElementById("cbSidebarBackdrop");
  const toggleBtn = document.getElementById("cbSidebarToggle");

  function closeSidebar() {
    if (sidebar) sidebar.classList.remove("open");
    if (backdrop) backdrop.classList.remove("open");
  }

  if (toggleBtn && sidebar) {
    toggleBtn.addEventListener("click", function () {
      sidebar.classList.toggle("open");
      if (backdrop) backdrop.classList.toggle("open");
    });
  }

  if (backdrop) {
    backdrop.addEventListener("click", closeSidebar);
  }

  // Reusable Delete Confirmation Modal wiring
  const deleteModalEl = document.getElementById("cbDeleteModal");
  if (deleteModalEl) {
    const deleteForm = document.getElementById("cbDeleteForm");
    const deleteTargetName = document.getElementById("cbDeleteTargetName");
    const deleteWarning = document.getElementById("cbDeleteWarning");

    deleteModalEl.addEventListener("show.bs.modal", function (event) {
      const trigger = event.relatedTarget;
      if (!trigger) return;

      const url = trigger.getAttribute("data-delete-url");
      const name = trigger.getAttribute("data-delete-name") || "this record";
      const warning =
        trigger.getAttribute("data-delete-warning") ||
        "This action cannot be undone.";

      if (deleteForm && url) deleteForm.setAttribute("action", url);
      if (deleteTargetName) deleteTargetName.textContent = name;
      if (deleteWarning) deleteWarning.textContent = warning;
    });
  }

  // Filter contact dropdown by institution on Lead create/edit form
  const instSelect = document.getElementById("leadInstitutionSelect");
  const contactSelect = document.getElementById("leadContactSelect");
  if (instSelect && contactSelect) {
    const allOptions = Array.from(contactSelect.options);

    function filterContactsByInstitution() {
      const selectedInstId = instSelect.value;
      const currentContact = contactSelect.value;

      allOptions.forEach(function (opt) {
        if (!opt.value) {
          opt.hidden = false;
          return;
        }
        const optInst = opt.getAttribute("data-institution-id") || "";
        const match = !selectedInstId || optInst === selectedInstId;
        opt.hidden = !match;
        if (!match && opt.value === currentContact) {
          contactSelect.value = "";
        }
      });
    }

    instSelect.addEventListener("change", filterContactsByInstitution);
    filterContactsByInstitution();
  }

  // --- Shared AI Auto-Fill Helpers ---
  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
  }

  function setButtonLoading(btn, loading) {
    if (!btn) return;
    btn.disabled = loading;
    const label = btn.querySelector(".ai-btn-label");
    const spinner = btn.querySelector(".ai-btn-spinner");
    if (label) label.classList.toggle("d-none", loading);
    if (spinner) spinner.classList.toggle("d-none", !loading);
  }

  function showAiStatus(el, message, level) {
    if (!el) return;
    el.className = "mt-2 small alert py-2 px-3 mb-0 alert-" + level;
    el.textContent = message;
  }

  function renderAiSources(container, sources) {
    if (!container) return;
    container.textContent = "";
    if (!Array.isArray(sources) || sources.length === 0) {
      container.classList.add("d-none");
      return;
    }
    container.classList.remove("d-none");
    const title = document.createElement("span");
    title.className = "text-muted fw-semibold me-2";
    title.textContent = "Verified Sources:";
    container.appendChild(title);

    sources.forEach(function (src, idx) {
      if (!src || !src.uri) return;
      const link = document.createElement("a");
      link.href = src.uri;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.className = "me-2 text-decoration-none";
      link.textContent = src.title || "Source " + (idx + 1);
      container.appendChild(link);
    });
  }

  function fillFieldIfPresent(id, value) {
    const el = document.getElementById(id);
    if (!el || value === undefined || value === null) return;
    if (String(value).trim() !== "") {
      el.value = value;
    }
  }

  // --- Institution AI Auto-Fill ---
  const aiInstBtn = document.getElementById("aiAutofillInstBtn");
  const aiInstStatus = document.getElementById("aiInstitutionStatus");
  const aiInstSources = document.getElementById("aiInstitutionSources");
  const aiContactsSection = document.getElementById("aiContactsSection");
  const aiContactsList = document.getElementById("aiContactsList");
  const instForm = document.getElementById("institutionForm");
  const contactsJsonInput = document.getElementById("contactsJsonInput");
  const autoBlurToggle = document.getElementById("aiAutoOnBlur");
  const instNameInput = document.getElementById("name");

  function buildDiscoveredContactCard(contact, index) {
    const card = document.createElement("div");
    card.className = "border rounded-3 p-3 bg-light-subtle ai-contact-card";

    const header = document.createElement("div");
    header.className = "form-check mb-2";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "form-check-input ai-contact-include";
    checkbox.id = "aiContactInclude_" + index;
    checkbox.checked = true;
    const label = document.createElement("label");
    label.className = "form-check-label fw-semibold small";
    label.htmlFor = checkbox.id;
    label.textContent = "Save this contact with institution";
    header.appendChild(checkbox);
    header.appendChild(label);
    card.appendChild(header);

    const grid = document.createElement("div");
    grid.className = "row g-2";

    function addInput(colClass, placeholder, fieldClass, value) {
      const col = document.createElement("div");
      col.className = colClass;
      const input = document.createElement("input");
      input.type = "text";
      input.className = "form-control form-control-sm " + fieldClass;
      input.placeholder = placeholder;
      input.value = value || "";
      col.appendChild(input);
      grid.appendChild(col);
    }

    addInput("col-md-4", "Full Name", "ai-c-name", contact.full_name);

    // Designation select
    const desigCol = document.createElement("div");
    desigCol.className = "col-md-4";
    const desigSelect = document.createElement("select");
    desigSelect.className = "form-select form-select-sm ai-c-designation";
    const allowed = Array.isArray(window.CB_CONTACT_DESIGNATIONS)
      ? window.CB_CONTACT_DESIGNATIONS
      : ["HOD", "Professor", "Placement Coordinator", "Training and Placement Officer", "College Director", "Principal", "Dean", "Other Institutional Representative"];
    allowed.forEach(function (d) {
      const opt = document.createElement("option");
      opt.value = d;
      opt.textContent = d;
      if (d === contact.designation) opt.selected = true;
      desigSelect.appendChild(opt);
    });
    desigCol.appendChild(desigSelect);
    grid.appendChild(desigCol);

    addInput("col-md-4", "Department", "ai-c-dept", contact.department);
    addInput("col-md-4", "Email", "ai-c-email", contact.email);
    addInput("col-md-4", "Phone / Office Number", "ai-c-phone", contact.phone);
    addInput("col-md-4", "LinkedIn URL", "ai-c-linkedin", contact.linkedin_url);

    const hiddenNotes = document.createElement("input");
    hiddenNotes.type = "hidden";
    hiddenNotes.className = "ai-c-notes";
    hiddenNotes.value = contact.notes || "";
    card.appendChild(grid);
    card.appendChild(hiddenNotes);

    return card;
  }

  async function runInstitutionAutofill() {
    if (!aiInstBtn || !instNameInput) return;
    const instName = instNameInput.value.trim();
    if (instName.length < 3) {
      showAiStatus(aiInstStatus, "Please enter at least 3 characters of the institution name first.", "warning");
      return;
    }

    const cityHintEl = document.getElementById("city");
    const url = aiInstBtn.getAttribute("data-autofill-url");
    setButtonLoading(aiInstBtn, true);
    showAiStatus(aiInstStatus, "Searching verified public sources via Gemini AI...", "info");
    renderAiSources(aiInstSources, []);

    try {
      const resp = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({
          institution_name: instName,
          city_hint: cityHintEl ? cityHintEl.value.trim() : "",
        }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        showAiStatus(aiInstStatus, data.error || "AI auto-fill failed.", "danger");
        return;
      }

      const inst = data.institution || {};
      fillFieldIfPresent("name", inst.name);
      fillFieldIfPresent("institution_type", inst.institution_type);
      fillFieldIfPresent("university_affiliation", inst.university_affiliation);
      fillFieldIfPresent("city", inst.city);
      fillFieldIfPresent("state", inst.state);
      fillFieldIfPresent("email", inst.email);
      fillFieldIfPresent("phone", inst.phone);
      fillFieldIfPresent("website", inst.website);
      fillFieldIfPresent("address", inst.address);
      fillFieldIfPresent("notes", inst.notes);

      if (aiContactsSection && aiContactsList) {
        aiContactsList.textContent = "";
        const contacts = Array.isArray(data.contacts) ? data.contacts : [];
        if (contacts.length > 0) {
          contacts.forEach(function (c, i) {
            aiContactsList.appendChild(buildDiscoveredContactCard(c, i));
          });
          aiContactsSection.classList.remove("d-none");
        } else {
          aiContactsSection.classList.add("d-none");
        }
      }

      let statusMsg = "Public institution details loaded. Please review all fields before saving.";
      if (data.existing_institution) {
        statusMsg = "Note: '" + data.existing_institution.name + "' already exists in your CRM directory. Public details loaded for reference.";
        showAiStatus(aiInstStatus, statusMsg, "warning");
      } else {
        showAiStatus(aiInstStatus, statusMsg, "success");
      }
      renderAiSources(aiInstSources, data.sources || []);
    } catch (err) {
      showAiStatus(aiInstStatus, "Network error while contacting AI service.", "danger");
    } finally {
      setButtonLoading(aiInstBtn, false);
    }
  }

  if (aiInstBtn) {
    aiInstBtn.addEventListener("click", runInstitutionAutofill);
  }
  if (instNameInput && autoBlurToggle) {
    instNameInput.addEventListener("blur", function () {
      if (autoBlurToggle.checked && instNameInput.value.trim().length >= 3) {
        runInstitutionAutofill();
      }
    });
  }
  if (instForm && contactsJsonInput && aiContactsList) {
    instForm.addEventListener("submit", function () {
      const cards = aiContactsList.querySelectorAll(".ai-contact-card");
      const selected = [];
      cards.forEach(function (card) {
        const include = card.querySelector(".ai-contact-include");
        if (!include || !include.checked) return;
        selected.push({
          include: true,
          full_name: (card.querySelector(".ai-c-name") || {}).value || "",
          designation: (card.querySelector(".ai-c-designation") || {}).value || "",
          department: (card.querySelector(".ai-c-dept") || {}).value || "",
          email: (card.querySelector(".ai-c-email") || {}).value || "",
          phone: (card.querySelector(".ai-c-phone") || {}).value || "",
          linkedin_url: (card.querySelector(".ai-c-linkedin") || {}).value || "",
          notes: (card.querySelector(".ai-c-notes") || {}).value || "",
        });
      });
      contactsJsonInput.value = JSON.stringify(selected);
    });
  }

  // --- Contact AI Auto-Fill ---
  const aiContactBtn = document.getElementById("aiAutofillContactBtn");
  const aiContactStatus = document.getElementById("aiContactStatus");
  const aiContactSources = document.getElementById("aiContactSources");
  const aiContactCandidates = document.getElementById("aiContactCandidates");

  function applyContactToForm(c) {
    if (!c) return;
    fillFieldIfPresent("full_name", c.full_name);
    fillFieldIfPresent("designation", c.designation);
    fillFieldIfPresent("department", c.department);
    fillFieldIfPresent("email", c.email);
    fillFieldIfPresent("phone", c.phone);
    fillFieldIfPresent("linkedin_url", c.linkedin_url);
    fillFieldIfPresent("notes", c.notes);
  }

  function renderContactCandidates(candidates, channels) {
    if (!aiContactCandidates) return;
    aiContactCandidates.textContent = "";
    const hasCandidates = Array.isArray(candidates) && candidates.length > 0;
    const emails = (channels && Array.isArray(channels.emails)) ? channels.emails : [];
    const phones = (channels && Array.isArray(channels.phones)) ? channels.phones : [];

    if (!hasCandidates && emails.length === 0 && phones.length === 0) {
      aiContactCandidates.classList.add("d-none");
      return;
    }
    aiContactCandidates.classList.remove("d-none");

    if (hasCandidates) {
      const heading = document.createElement("div");
      heading.className = "small fw-semibold text-muted mb-1";
      heading.textContent = "Publicly listed contacts found (click to fill):";
      aiContactCandidates.appendChild(heading);

      const wrap = document.createElement("div");
      wrap.className = "d-flex flex-wrap gap-2 mb-2";
      candidates.forEach(function (cand) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm btn-outline-primary";
        const summary = [cand.full_name, cand.designation].filter(Boolean).join(" — ");
        btn.textContent = summary || "Official Contact";
        if (cand.email || cand.phone) {
          btn.title = [cand.email, cand.phone].filter(Boolean).join(" | ");
        }
        btn.addEventListener("click", function () {
          applyContactToForm(cand);
        });
        wrap.appendChild(btn);
      });
      aiContactCandidates.appendChild(wrap);
    }

    if (emails.length > 0 || phones.length > 0) {
      const chHeading = document.createElement("div");
      chHeading.className = "small fw-semibold text-muted mb-1";
      chHeading.textContent = "Official emails & phones found on website (click to apply):";
      aiContactCandidates.appendChild(chHeading);

      const chWrap = document.createElement("div");
      chWrap.className = "d-flex flex-wrap gap-2";

      emails.forEach(function (item) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm btn-outline-secondary";
        btn.textContent = item.value;
        btn.title = item.context || item.source || "";
        btn.addEventListener("click", function () {
          fillFieldIfPresent("email", item.value);
        });
        chWrap.appendChild(btn);
      });

      phones.forEach(function (item) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm btn-outline-secondary";
        btn.textContent = item.value;
        btn.title = item.context || item.source || "";
        btn.addEventListener("click", function () {
          fillFieldIfPresent("phone", item.value);
        });
        chWrap.appendChild(btn);
      });

      aiContactCandidates.appendChild(chWrap);
    }
  }

  if (aiContactBtn) {
    aiContactBtn.addEventListener("click", async function () {
      const instField = document.getElementById("institution_id");
      const nameField = document.getElementById("full_name");
      const desigField = document.getElementById("designation");
      if (!instField || !instField.value) {
        showAiStatus(aiContactStatus, "Please select an institution first.", "warning");
        return;
      }

      const url = aiContactBtn.getAttribute("data-autofill-url");
      setButtonLoading(aiContactBtn, true);
      showAiStatus(aiContactStatus, "Crawling official website & public directories...", "info");
      renderAiSources(aiContactSources, []);
      renderContactCandidates([], null);

      try {
        const resp = await fetch(url, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": getCsrfToken(),
          },
          body: JSON.stringify({
            institution_id: instField.value,
            contact_name: nameField ? nameField.value.trim() : "",
            designation_hint: desigField ? desigField.value : "",
          }),
        });
        const data = await resp.json();
        if (!resp.ok) {
          showAiStatus(aiContactStatus, data.error || "Contact lookup failed.", "danger");
          return;
        }

        const c = data.contact || {};
        applyContactToForm(c);

        const candidates = Array.isArray(data.candidates) ? data.candidates : [];
        const channels = data.extracted_channels || {};
        renderContactCandidates(candidates, channels);

        const hasContactInfo = Boolean(c.email || c.phone || c.linkedin_url);
        const hasExtractedChannels =
          (channels.emails && channels.emails.length > 0) ||
          (channels.phones && channels.phones.length > 0);
        if (hasContactInfo) {
          showAiStatus(
            aiContactStatus,
            "Public contact fields populated. Review before saving.",
            "success"
          );
        } else if (candidates.length > 0 || hasExtractedChannels) {
          showAiStatus(
            aiContactStatus,
            "Discovered official contacts and website emails/phones below—click any item to fill the form.",
            "warning"
          );
        } else {
          showAiStatus(
            aiContactStatus,
            "No publicly listed email or phone number was found for this person/institution. Unverified details are never fabricated—enter manually or check the institution's official website.",
            "warning"
          );
        }
        renderAiSources(aiContactSources, data.sources || []);
      } catch (err) {
        showAiStatus(aiContactStatus, "Network error while contacting AI service.", "danger");
      } finally {
        setButtonLoading(aiContactBtn, false);
      }
    });
  }
});
