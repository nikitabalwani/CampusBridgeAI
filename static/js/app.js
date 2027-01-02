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

  if (sidebar) {
    sidebar.querySelectorAll("a.cb-nav-link").forEach(function (link) {
      link.addEventListener("click", closeSidebar);
    });
  }

  // Auto-dismiss non-error flash alerts smoothly after 5 seconds
  document.querySelectorAll(".alert.alert-dismissible.alert-success, .alert.alert-dismissible.alert-info").forEach(function (alertEl) {
    setTimeout(function () {
      if (window.bootstrap && window.bootstrap.Alert) {
        window.bootstrap.Alert.getOrCreateInstance(alertEl).close();
      }
    }, 5000);
  });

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

  // --- Shared JSON POST & Copy Helpers ---
  async function postJson(url, body) {
    const resp = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify(body),
    });
    const data = await resp.json();
    if (!resp.ok) {
      throw new Error(data.error || "Request failed.");
    }
    return data;
  }

  document.querySelectorAll(".cb-copy-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const targetId = btn.getAttribute("data-copy-target");
      const targetEl = targetId ? document.getElementById(targetId) : null;
      if (!targetEl) return;
      navigator.clipboard.writeText(targetEl.value || targetEl.textContent || "");
      const oldText = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(function () {
        btn.textContent = oldText;
      }, 1400);
    });
  });

  // --- Module 7: WhatsApp Composer & Preview ---
  const waInst = document.getElementById("waInstitution");
  const waContact = document.getElementById("waContact");
  const waLead = document.getElementById("waLead");
  const waPurpose = document.getElementById("waPurpose");
  const waPhone = document.getElementById("waPhone");
  const waMessage = document.getElementById("waMessage");
  const waPreviewBtn = document.getElementById("waPreviewBtn");
  const waAiBtn = document.getElementById("waAiGenerateBtn");
  const waAiStatus = document.getElementById("waAiStatus");
  const waOpenLink = document.getElementById("waOpenLink");
  const waPreviewText = document.getElementById("waPreviewText");
  const waPreviewUrl = document.getElementById("waPreviewUrl");

  function setWaLinkPreview(waUrl, messageText) {
    if (waPreviewText) {
      waPreviewText.textContent = messageText || "Empty message.";
    }
    if (waPreviewUrl) {
      waPreviewUrl.textContent = waUrl || "No valid link generated yet.";
    }
    if (waOpenLink) {
      if (waUrl) {
        waOpenLink.href = waUrl;
        waOpenLink.classList.remove("disabled");
        waOpenLink.setAttribute("aria-disabled", "false");
      } else {
        waOpenLink.href = "#";
        waOpenLink.classList.add("disabled");
        waOpenLink.setAttribute("aria-disabled", "true");
      }
    }
  }

  if (waContact && waPhone) {
    waContact.addEventListener("change", function () {
      const opt = waContact.options[waContact.selectedIndex];
      const phoneVal = opt ? opt.getAttribute("data-phone") : "";
      if (phoneVal) waPhone.value = phoneVal;
    });
  }

  if (waInst && waPhone) {
    waInst.addEventListener("change", function () {
      const opt = waInst.options[waInst.selectedIndex];
      const phoneVal = opt ? opt.getAttribute("data-phone") : "";
      if (phoneVal && !waPhone.value.trim()) waPhone.value = phoneVal;
    });
  }

  if (waPreviewBtn) {
    waPreviewBtn.addEventListener("click", async function () {
      const url = waPreviewBtn.getAttribute("data-url");
      try {
        const data = await postJson(url, {
          phone: waPhone ? waPhone.value.trim() : "",
          message: waMessage ? waMessage.value.trim() : "",
        });
        setWaLinkPreview(data.wa_me_url, waMessage.value.trim());
        if (waAiStatus) waAiStatus.classList.add("d-none");
      } catch (err) {
        setWaLinkPreview("", waMessage ? waMessage.value.trim() : "");
        showAiStatus(waAiStatus, err.message, "warning");
      }
    });
  }

  if (waAiBtn) {
    waAiBtn.addEventListener("click", async function () {
      const url = waAiBtn.getAttribute("data-url");
      setButtonLoading(waAiBtn, true);
      showAiStatus(waAiStatus, "Generating personalized WhatsApp message via Gemini...", "info");
      try {
        const data = await postJson(url, {
          institution_id: waInst ? waInst.value : "",
          contact_id: waContact ? waContact.value : "",
          lead_id: waLead ? waLead.value : "",
          purpose: waPurpose ? waPurpose.value : "Initial Outreach",
          phone: waPhone ? waPhone.value.trim() : "",
        });
        if (waMessage) waMessage.value = data.message || "";
        setWaLinkPreview(data.wa_me_url || "", data.message || "");
        showAiStatus(
          waAiStatus,
          "Draft generated. Review the message, click Open WhatsApp to send manually, and click Save Record.",
          "success"
        );
      } catch (err) {
        showAiStatus(waAiStatus, err.message, "danger");
      } finally {
        setButtonLoading(waAiBtn, false);
      }
    });
  }

  // --- Module 9: Gemini AI Assistant Tabs ---
  function setErr(el, msg) {
    if (!el) return;
    if (!msg) {
      el.classList.add("d-none");
      el.textContent = "";
    } else {
      el.classList.remove("d-none");
      el.textContent = msg;
    }
  }

  const aiGenEmailBtn = document.getElementById("aiGenEmailBtn");
  if (aiGenEmailBtn) {
    aiGenEmailBtn.addEventListener("click", async function () {
      const errEl = document.getElementById("aiEmailError");
      setErr(errEl, "");
      setButtonLoading(aiGenEmailBtn, true);
      try {
        const data = await postJson(aiGenEmailBtn.getAttribute("data-url"), {
          institution_id: document.getElementById("aiEmailInst").value,
          contact_id: document.getElementById("aiEmailContact").value,
          purpose: document.getElementById("aiEmailPurpose").value,
          key_points: document.getElementById("aiEmailPoints").value,
        });
        document.getElementById("aiEmailSubjectOut").value = data.subject || "";
        document.getElementById("aiEmailBodyOut").value = data.body || "";
      } catch (err) {
        setErr(errEl, err.message);
      } finally {
        setButtonLoading(aiGenEmailBtn, false);
      }
    });
  }

  const aiGenWaBtn = document.getElementById("aiGenWaBtn");
  if (aiGenWaBtn) {
    aiGenWaBtn.addEventListener("click", async function () {
      const errEl = document.getElementById("aiWaError");
      setErr(errEl, "");
      setButtonLoading(aiGenWaBtn, true);
      try {
        const instId = document.getElementById("aiWaInst").value;
        const contactId = document.getElementById("aiWaContact").value;
        const data = await postJson(aiGenWaBtn.getAttribute("data-url"), {
          institution_id: instId,
          contact_id: contactId,
          purpose: document.getElementById("aiWaPurpose").value,
          custom_context: document.getElementById("aiWaContext").value,
        });
        document.getElementById("aiWaOut").value = data.message || "";
        const sendLink = document.getElementById("aiSendToWaBtn");
        if (sendLink) {
          const baseHref = sendLink.getAttribute("href").split("?")[0];
          const params = new URLSearchParams();
          if (instId) params.set("institution_id", instId);
          if (contactId) params.set("contact_id", contactId);
          if (data.message) params.set("message", data.message);
          sendLink.href = baseHref + "?" + params.toString();
        }
      } catch (err) {
        setErr(errEl, err.message);
      } finally {
        setButtonLoading(aiGenWaBtn, false);
      }
    });
  }

  const aiGenPropBtn = document.getElementById("aiGenPropBtn");
  if (aiGenPropBtn) {
    aiGenPropBtn.addEventListener("click", async function () {
      const errEl = document.getElementById("aiPropError");
      setErr(errEl, "");
      setButtonLoading(aiGenPropBtn, true);
      try {
        const data = await postJson(aiGenPropBtn.getAttribute("data-url"), {
          institution_id: document.getElementById("aiPropInst").value,
          topic: document.getElementById("aiPropTopic").value,
          target_audience: document.getElementById("aiPropAudience").value,
          duration: document.getElementById("aiPropDuration").value,
          extra_notes: document.getElementById("aiPropNotes").value,
        });
        document.getElementById("aiPropTitleOut").value = data.title || "";
        document.getElementById("aiPropOut").value = data.proposal_text || "";
      } catch (err) {
        setErr(errEl, err.message);
      } finally {
        setButtonLoading(aiGenPropBtn, false);
      }
    });
  }

  const aiGenFollowupBtn = document.getElementById("aiGenFollowupBtn");
  if (aiGenFollowupBtn) {
    aiGenFollowupBtn.addEventListener("click", async function () {
      const errEl = document.getElementById("aiFollowupError");
      const outEl = document.getElementById("aiFollowupOut");
      setErr(errEl, "");
      setButtonLoading(aiGenFollowupBtn, true);
      try {
        const data = await postJson(aiGenFollowupBtn.getAttribute("data-url"), {
          lead_id: document.getElementById("aiFollowupLead").value,
        });
        outEl.textContent = "";
        const sumP = document.createElement("p");
        sumP.className = "text-dark fw-semibold mb-2";
        sumP.textContent = (data.summary || "") + " (Recommended follow-up in ~" + (data.recommended_next_days || 3) + " days)";
        outEl.appendChild(sumP);

        const list = document.createElement("div");
        list.className = "vstack gap-2";
        (data.suggestions || []).forEach(function (s) {
          const box = document.createElement("div");
          box.className = "border rounded p-3 bg-light-subtle";
          const title = document.createElement("div");
          title.className = "fw-semibold text-dark";
          title.textContent = "[" + (s.channel || "Outreach") + "] " + (s.action || "");
          const talk = document.createElement("div");
          talk.className = "text-muted mt-1";
          talk.textContent = s.talking_point || "";
          box.appendChild(title);
          box.appendChild(talk);
          list.appendChild(box);
        });
        outEl.appendChild(list);
      } catch (err) {
        setErr(errEl, err.message);
      } finally {
        setButtonLoading(aiGenFollowupBtn, false);
      }
    });
  }

  const aiAnalyzeLeadBtn = document.getElementById("aiAnalyzeLeadBtn");
  if (aiAnalyzeLeadBtn) {
    aiAnalyzeLeadBtn.addEventListener("click", async function () {
      const errEl = document.getElementById("aiAnalyzeError");
      const outEl = document.getElementById("aiAnalyzeOut");
      setErr(errEl, "");
      setButtonLoading(aiAnalyzeLeadBtn, true);
      try {
        const data = await postJson(aiAnalyzeLeadBtn.getAttribute("data-url"), {
          lead_id: document.getElementById("aiAnalyzeLead").value,
        });
        outEl.textContent = "";

        const top = document.createElement("div");
        top.className = "d-flex align-items-center gap-2 mb-2";
        const badge = document.createElement("span");
        badge.className = "badge bg-primary";
        badge.textContent = "Likelihood: " + data.conversion_likelihood + " (" + data.score + "/100)";
        top.appendChild(badge);
        outEl.appendChild(top);

        const summary = document.createElement("p");
        summary.className = "text-dark mb-3";
        summary.textContent = data.summary || "";
        outEl.appendChild(summary);

        function renderBullets(headingText, items) {
          const h = document.createElement("div");
          h.className = "fw-semibold text-dark mb-1";
          h.textContent = headingText;
          outEl.appendChild(h);
          const ul = document.createElement("ul");
          ul.className = "mb-2";
          (items || []).forEach(function (txt) {
            const li = document.createElement("li");
            li.textContent = txt;
            ul.appendChild(li);
          });
          outEl.appendChild(ul);
        }

        renderBullets("Strengths", data.strengths);
        renderBullets("Risks / Gaps", data.risks);

        const nextBox = document.createElement("div");
        nextBox.className = "alert alert-primary py-2 px-3 mb-0 mt-2";
        nextBox.textContent = "Recommended Next Action: " + (data.recommended_action || "");
        outEl.appendChild(nextBox);
      } catch (err) {
        setErr(errEl, err.message);
      } finally {
        setButtonLoading(aiAnalyzeLeadBtn, false);
      }
    });
  }

  const aiRewriteBtn = document.getElementById("aiRewriteBtn");
  if (aiRewriteBtn) {
    aiRewriteBtn.addEventListener("click", async function () {
      const errEl = document.getElementById("aiRewriteError");
      setErr(errEl, "");
      setButtonLoading(aiRewriteBtn, true);
      try {
        const data = await postJson(aiRewriteBtn.getAttribute("data-url"), {
          channel: document.getElementById("aiRewriteChannel").value,
          tone: document.getElementById("aiRewriteTone").value,
          original_text: document.getElementById("aiRewriteIn").value,
        });
        document.getElementById("aiRewriteOut").value = data.rewritten_text || "";
      } catch (err) {
        setErr(errEl, err.message);
      } finally {
        setButtonLoading(aiRewriteBtn, false);
      }
    });
  }

  // --- Global Quick Search (Ctrl+K / Cmd+K) ---
  const searchBtn = document.getElementById("cbGlobalSearchBtn");
  const searchModalEl = document.getElementById("cbGlobalSearchModal");
  const searchInput = document.getElementById("cbGlobalSearchInput");
  const searchResults = document.getElementById("cbGlobalSearchResults");

  if (searchBtn && searchModalEl && searchInput && searchResults) {
    const searchUrl = searchBtn.getAttribute("data-search-url");
    let searchTimer = null;

    document.addEventListener("keydown", function (e) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        if (window.bootstrap && window.bootstrap.Modal) {
          window.bootstrap.Modal.getOrCreateInstance(searchModalEl).show();
        }
      }
    });

    searchModalEl.addEventListener("shown.bs.modal", function () {
      searchInput.focus();
      searchInput.select();
    });

    searchInput.addEventListener("input", function () {
      clearTimeout(searchTimer);
      const q = searchInput.value.trim();
      if (q.length < 2) {
        searchResults.textContent = "";
        const hint = document.createElement("div");
        hint.className = "text-center text-muted small py-4";
        hint.textContent = "Type at least 2 characters to search across your workspace.";
        searchResults.appendChild(hint);
        return;
      }

      searchTimer = setTimeout(async function () {
        try {
          const resp = await fetch(searchUrl + "?q=" + encodeURIComponent(q));
          const data = await resp.json();
          const items = Array.isArray(data.results) ? data.results : [];
          searchResults.textContent = "";
          if (items.length === 0) {
            const empty = document.createElement("div");
            empty.className = "text-center text-muted small py-4";
            empty.textContent = "No matching records found.";
            searchResults.appendChild(empty);
            return;
          }
          const list = document.createElement("div");
          list.className = "list-group list-group-flush";
          items.forEach(function (item) {
            const a = document.createElement("a");
            a.href = item.url;
            a.className = "list-group-item list-group-item-action d-flex justify-content-between align-items-center";
            const left = document.createElement("div");
            const t = document.createElement("div");
            t.className = "fw-semibold small text-dark";
            t.textContent = item.title || "";
            const sub = document.createElement("div");
            sub.className = "text-muted";
            sub.style.fontSize = "0.75rem";
            sub.textContent = item.subtitle || "";
            left.appendChild(t);
            left.appendChild(sub);

            const badge = document.createElement("span");
            badge.className = "badge bg-primary-subtle text-primary";
            badge.textContent = item.type || "Item";

            a.appendChild(left);
            a.appendChild(badge);
            list.appendChild(a);
          });
          searchResults.appendChild(list);
        } catch (err) {
          // Ignore transient network cancel
        }
      }, 220);
    });
  }

  // --- Drag-and-Drop Lead Kanban Board ---
  const kanbanBoard = document.getElementById("cbKanbanBoard");
  if (kanbanBoard) {
    let draggedCard = null;
    const kanbanMsg = document.getElementById("cbKanbanStatusMsg");

    function refreshKanbanCounts() {
      kanbanBoard.querySelectorAll(".cb-kanban-column").forEach(function (col) {
        const cardsContainer = col.querySelector(".cb-kanban-cards");
        const countEl = col.querySelector(".cb-kanban-count");
        if (!cardsContainer || !countEl) return;
        const cards = cardsContainer.querySelectorAll(".cb-kanban-card");
        countEl.textContent = String(cards.length);
        const emptyHint = cardsContainer.querySelector(".cb-kanban-empty");
        if (cards.length === 0 && !emptyHint) {
          const hint = document.createElement("div");
          hint.className = "text-muted text-center small py-3 cb-kanban-empty";
          hint.textContent = "Drop lead here";
          cardsContainer.appendChild(hint);
        } else if (cards.length > 0 && emptyHint) {
          emptyHint.remove();
        }
      });
    }

    kanbanBoard.querySelectorAll(".cb-kanban-card").forEach(function (card) {
      card.addEventListener("dragstart", function () {
        draggedCard = card;
        card.classList.add("opacity-50");
      });
      card.addEventListener("dragend", function () {
        card.classList.remove("opacity-50");
        draggedCard = null;
      });
    });

    kanbanBoard.querySelectorAll(".cb-kanban-cards").forEach(function (zone) {
      zone.addEventListener("dragover", function (e) {
        e.preventDefault();
        zone.classList.add("cb-kanban-drop-hover");
      });
      zone.addEventListener("dragleave", function () {
        zone.classList.remove("cb-kanban-drop-hover");
      });
      zone.addEventListener("drop", async function (e) {
        e.preventDefault();
        zone.classList.remove("cb-kanban-drop-hover");
        if (!draggedCard) return;

        const targetStatus = zone.getAttribute("data-status");
        const moveUrl = draggedCard.getAttribute("data-move-url");
        const sourceZone = draggedCard.parentElement;
        if (!targetStatus || !moveUrl || sourceZone === zone) return;

        zone.appendChild(draggedCard);
        refreshKanbanCounts();

        try {
          await postJson(moveUrl, { status: targetStatus });
          if (kanbanMsg) {
            showAiStatus(kanbanMsg, "Lead moved to '" + targetStatus + "'.", "success");
          }
        } catch (err) {
          if (sourceZone) sourceZone.appendChild(draggedCard);
          refreshKanbanCounts();
          if (kanbanMsg) {
            showAiStatus(kanbanMsg, err.message || "Unable to move lead.", "danger");
          }
        }
      });
    });
  }

  // --- AI Meeting Notes -> Action Items on Lead Detail ---
  const extractMeetingBtn = document.getElementById("aiExtractMeetingBtn");
  if (extractMeetingBtn) {
    extractMeetingBtn.addEventListener("click", async function () {
      const inputEl = document.getElementById("aiMeetingNotesInput");
      const statusEl = document.getElementById("aiMeetingNotesStatus");
      const resultEl = document.getElementById("aiMeetingNotesResult");
      const notesText = inputEl ? inputEl.value.trim() : "";
      if (notesText.length < 10) {
        showAiStatus(statusEl, "Please enter at least 10 characters of meeting notes.", "warning");
        return;
      }

      const leadId = extractMeetingBtn.getAttribute("data-lead-id");
      const followupCreateUrl = extractMeetingBtn.getAttribute("data-followup-create-url");
      const csrfVal = extractMeetingBtn.getAttribute("data-csrf-token") || getCsrfToken();

      setButtonLoading(extractMeetingBtn, true);
      showAiStatus(statusEl, "Extracting summary and action items via Gemini AI...", "info");
      if (resultEl) resultEl.classList.add("d-none");

      try {
        const data = await postJson(extractMeetingBtn.getAttribute("data-url"), {
          lead_id: leadId,
          notes_text: notesText,
        });

        if (statusEl) statusEl.classList.add("d-none");
        if (resultEl) {
          resultEl.textContent = "";
          resultEl.classList.remove("d-none");

          const summaryBox = document.createElement("div");
          summaryBox.className = "border rounded p-3 bg-light-subtle mb-2";
          const sumTitle = document.createElement("div");
          sumTitle.className = "fw-semibold small text-dark mb-1";
          sumTitle.textContent = "Summary (Suggested Stage: " + (data.suggested_status || "New") + ")";
          const sumBody = document.createElement("div");
          sumBody.className = "small text-muted";
          sumBody.textContent = data.summary || "";
          summaryBox.appendChild(sumTitle);
          summaryBox.appendChild(sumBody);
          resultEl.appendChild(summaryBox);

          const items = Array.isArray(data.action_items) ? data.action_items : [];
          if (items.length > 0) {
            const list = document.createElement("div");
            list.className = "vstack gap-2";
            items.forEach(function (item) {
              const row = document.createElement("div");
              row.className = "border rounded p-2 d-flex flex-wrap justify-content-between align-items-center gap-2";

              const info = document.createElement("div");
              const t = document.createElement("div");
              t.className = "fw-semibold small text-dark";
              t.textContent = item.title || "Follow-up";
              const meta = document.createElement("div");
              meta.className = "text-muted";
              meta.style.fontSize = "0.75rem";
              meta.textContent = "Due: " + (item.due_date || "") + " • Priority: " + (item.priority || "Medium");
              info.appendChild(t);
              info.appendChild(meta);

              const form = document.createElement("form");
              form.method = "POST";
              form.action = followupCreateUrl;
              const fields = {
                csrf_token: csrfVal,
                title: item.title || "Follow-up",
                due_date: item.due_date || "",
                priority: item.priority || "Medium",
                status: "Pending",
                lead_id: leadId,
                reminder_note: item.reminder_note || data.summary || "",
              };
              Object.keys(fields).forEach(function (k) {
                const hidden = document.createElement("input");
                hidden.type = "hidden";
                hidden.name = k;
                hidden.value = fields[k];
                form.appendChild(hidden);
              });
              const saveBtn = document.createElement("button");
              saveBtn.type = "submit";
              saveBtn.className = "btn btn-sm btn-outline-primary";
              saveBtn.textContent = "+ Save as Follow-up";
              form.appendChild(saveBtn);

              row.appendChild(info);
              row.appendChild(form);
              list.appendChild(row);
            });
            resultEl.appendChild(list);
          }
        }
      } catch (err) {
        showAiStatus(statusEl, err.message, "danger");
      } finally {
        setButtonLoading(extractMeetingBtn, false);
      }
    });
  }
});
