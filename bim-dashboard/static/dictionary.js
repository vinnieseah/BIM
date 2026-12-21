document.addEventListener("DOMContentLoaded", () => {
  const DEFAULT_INDUSTRIES = [
    "Automotive",
    "Beauty & Personal Care",
    "Education & Enrichment",
    "Electronics & Technology",
    "Entertainment, Media & Gaming",
    "F&B & Dining",
    "Fashion & Apparel",
    "Financial Services (Banking, Insurance, FinTech)",
    "Government, Public Sector & Non-Profit",
    "Healthcare & Wellness",
    "Home, Living & Furnishings",
    "Luxury, Watches & Jewellery",
    "Real Estate & Property",
    "Retail & E-Commerce",
    "Sports & Fitness",
    "Telecommunications",
    "Transport & Logistics",
    "Travel & Hospitality",
    "B2B, Industrial & Enterprise Services",
    "Energy, Utilities & Sustainability",
    "Pets & Animal Care",
    "Others"
  ];

  const RELATIONSHIP_TYPES = [
    "OWNED_BY",
    "OPERATED_BY",
    "ORGANISED_BY",
    "DEVELOPED_BY",
    "SUPERVISED_BY",
    "PART_OF"
  ];

  function formatRelType(rel) {
    if (!rel) return "Owned by";
    const clean = String(rel).replace(/_/g, " ").toLowerCase();
    return clean.charAt(0).toUpperCase() + clean.slice(1);
  }

  const state = {
    activeTab: "dictionary",
    page: 1,
    limit: 50,
    search: "",
    entityType: "",
    industry: "",
    parentStatus: "",
    industries: [...DEFAULT_INDUSTRIES],
    resolvedPage: 1,
    resolvedLimit: 50,
    resolvedSearch: "",
    resolvedIndustry: "",
    hierEntityId: "",
    editingEntityId: null,
    modalAliases: [],
    modalParents: [],
    deletingEntityId: null,
  };

  function escapeHtml(str) {
    if (str == null) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(msg, kind = "info") {
    const container = document.getElementById("dict-toast-container");
    if (!container) return;
    const div = document.createElement("div");
    const bg = kind === "error" ? "#B42318" : (kind === "success" ? "#027A48" : "#101828");
    div.style.cssText = `background:${bg}; color:#fff; padding:10px 16px; border-radius:8px; font-size:13px; font-weight:600; box-shadow:0 10px 25px rgba(0,0,0,0.2); max-width:420px;`;
    div.textContent = msg;
    container.appendChild(div);
    setTimeout(() => div.remove(), 4200);
  }

  function populateIndustrySelect(selectEl, industries, includeAll = false, allLabel = "All Industries") {
    if (!selectEl) return;
    const cur = selectEl.value;
    let html = includeAll ? `<option value="">${escapeHtml(allLabel)}</option>` : "";
    const merged = Array.from(new Set([...(industries || []), ...DEFAULT_INDUSTRIES])).filter(Boolean).sort();
    merged.forEach(ind => {
      html += `<option value="${escapeHtml(ind)}">${escapeHtml(ind)}</option>`;
    });
    selectEl.innerHTML = html;
    if (cur) selectEl.value = cur;
  }

  async function refreshNavBadge() {
    try {
      const res = await fetch("/api/review/summary");
      if (!res.ok) return;
      const data = await res.json();
      const badge = document.getElementById("dict-nav-review-badge") || document.getElementById("nav-review-badge") || document.getElementById("main-nav-review-badge");
      if (badge) {
        const cnt = Number(data.left_to_review?.count ?? data.total_pending ?? data.pending_count ?? 0);
        badge.textContent = Number.isFinite(cnt) ? String(cnt) : "0";
      }
    } catch (_) {}
  }

  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".dict-tab-btn").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.tab === tabName);
    });
    document.querySelectorAll(".dict-tab-panel").forEach(p => {
      p.style.display = p.id === `tab-panel-${tabName}` ? "block" : "none";
    });
    if (tabName === "dictionary") loadDictionaryTable();
    if (tabName === "resolved") loadResolvedTable();
    if (tabName === "hierarchy" && state.hierEntityId) loadHierarchyDetail(state.hierEntityId);
  }

  document.querySelectorAll(".dict-tab-btn").forEach(btn => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // More Actions Dropdown & Navigation
  const moreActionsBtn = document.getElementById("btn-dict-more-actions");
  const moreActionsMenu = document.getElementById("dict-more-actions-menu");
  if (moreActionsBtn && moreActionsMenu) {
    moreActionsBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const isShown = moreActionsMenu.style.display === "block";
      document.querySelectorAll(".dict-row-dropdown-menu").forEach(m => m.style.display = "none");
      moreActionsMenu.style.display = isShown ? "none" : "block";
    });
    document.getElementById("menu-browse-hierarchy")?.addEventListener("click", () => {
      moreActionsMenu.style.display = "none";
      switchTab("hierarchy");
    });
    document.getElementById("menu-view-resolved")?.addEventListener("click", () => {
      moreActionsMenu.style.display = "none";
      switchTab("resolved");
    });
  }

  document.querySelectorAll(".btn-back-to-dict").forEach(btn => {
    btn.addEventListener("click", () => switchTab("dictionary"));
  });

  document.addEventListener("click", () => {
    if (moreActionsMenu) moreActionsMenu.style.display = "none";
    document.querySelectorAll(".dict-row-dropdown-menu").forEach(m => m.style.display = "none");
  });

  // =========================================================
  // TAB 1: CORE DICTIONARY TABLE
  // =========================================================
  async function loadDictionaryTable() {
    const tbody = document.getElementById("dict-table-body");
    const summaryEl = document.getElementById("dict-summary-line");
    if (!tbody) return;
    const params = new URLSearchParams({
      search: state.search,
      entity_type: state.entityType,
      industry: state.industry,
      parent_status: state.parentStatus,
      page: String(state.page),
      limit: String(state.limit),
    });
    try {
      const res = await fetch(`/api/dictionary?${params.toString()}`);
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      if (Array.isArray(data.industries) && data.industries.length > 0) {
        state.industries = data.industries;
        populateIndustrySelect(document.getElementById("dict-filter-industry"), state.industries, true, "All Industries");
        populateIndustrySelect(document.getElementById("resolved-filter-industry"), state.industries, true, "All Industries");
      }
      const typeFilter = document.getElementById("dict-filter-type");
      if (typeFilter && typeFilter.options.length <= 1 && Array.isArray(data.entity_types)) {
        const curT = typeFilter.value;
        typeFilter.innerHTML = `<option value="">All Entity Types</option>` +
          data.entity_types.map(t => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join("");
        if (curT) typeFilter.value = curT;
      }

      const items = data.items || [];
      const totalCountBadge = document.getElementById("dict-total-count-badge");
      if (totalCountBadge) {
        totalCountBadge.textContent = (data.total || items.length || 0).toLocaleString();
      }
      if (summaryEl) {
        summaryEl.textContent = `Showing ${items.length} of ${data.total || 0} entities (Page ${data.page || 1} of ${data.total_pages || 1})`;
      }

      if (items.length === 0) {
        tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding:32px; color:#667085;">No matching entities found in Core Dictionary.</td></tr>`;
      } else {
        tbody.innerHTML = items.map(item => {
          const pIds = Array.isArray(item.parent_ids) ? item.parent_ids : [];
          const parentsArr = Array.isArray(item.parents) ? item.parents : [];
          const aliasesArr = Array.isArray(item.aliases_list) ? item.aliases_list : [];
          const entType = item.entity_type || (item.is_event ? "EVENT" : "COMPANY");
          const isEvt = Boolean(item.is_event);

          let aliasesHtml = `<span style="color:#98A2B3; font-size:12px;">None</span>`;
          if (aliasesArr.length > 0) {
            if (aliasesArr.length <= 2) {
              aliasesHtml = aliasesArr.map(a => `<span class="dict-alias-chip">${escapeHtml(a)}</span>`).join("");
            } else {
              const shown = aliasesArr.slice(0, 2).map(a => `<span class="dict-alias-chip">${escapeHtml(a)}</span>`).join("");
              const moreCount = aliasesArr.length - 2;
              const moreTitle = aliasesArr.slice(2).join(", ");
              aliasesHtml = `${shown} <span class="dict-alias-chip" style="background:#F2F4F7; color:#475467; font-weight:600;" title="${escapeHtml(moreTitle)}">+${moreCount} more</span>`;
            }
          }

          const parentChipsHtml = parentsArr.map(p => {
            const relLabel = formatRelType(p.relationship_type || "OWNED_BY");
            const pid = p.sponsor_id || "";
            const pName = p.true_name || p.name || pid;
            return `
              <div class="dict-parent-entry" style="margin-bottom: 6px;">
                <button type="button" class="dict-parent-name-btn btn-jump-hier" data-entity-id="${escapeHtml(pid)}" title="Jump to parent hierarchy">
                  ${escapeHtml(pName)}
                </button>
                <div class="dict-parent-meta" style="display: flex; align-items: center; gap: 6px; margin-top: 2px;">
                  <span class="dict-parent-rel-type">${escapeHtml(relLabel)}</span>
                  ${pid ? `<span class="dict-parent-id-chip">${escapeHtml(pid)}</span>` : ""}
                </div>
              </div>
            `;
          }).join("");

          return `
            <tr data-sponsor-id="${escapeHtml(item.sponsor_id)}">
              <td>
                <div style="font-weight:700; color:#101828;">${escapeHtml(item.true_name)}</div>
                <div style="font-size:11px; font-family:monospace; color:#667085; margin-top:2px;">ID: <span class="dict-id-badge">${escapeHtml(item.sponsor_id)}</span></div>
                ${item.legal_name ? `<div style="font-size:11px; color:#667085;">Legal: ${escapeHtml(item.legal_name)}</div>` : ""}
                <div style="font-size:10px; color:#667085; margin-top:2px;">Status: ${escapeHtml(item.verification_status || "VERIFIED")}</div>
              </td>
              <td>
                <span class="dict-type-pill ${isEvt ? "is-event" : ""}">${escapeHtml(entType)}</span>
                ${isEvt ? `<div style="font-size:10px; color:#D97706; margin-top:2px; font-weight:600;">Event</div>` : ""}
              </td>
              <td>
                <div style="font-weight:500;">${escapeHtml(item.primary_industry || "Unclassified")}</div>
                ${item.sub_industry ? `<div style="font-size:11px; color:#667085;">Sub: ${escapeHtml(item.sub_industry)}</div>` : ""}
              </td>
              <td style="max-width:200px;">${aliasesHtml}</td>
              <td style="min-width:180px;">
                ${parentChipsHtml || `<span style="color:#98A2B3; font-size:11px;">None</span>`}
              </td>
              <td>
                <div style="font-weight:700;">${item.linked_content_count || 0} record(s)</div>
                ${item.children_count ? `<div style="font-size:11px; color:#027A48;">${item.children_count} child entit${item.children_count > 1 ? "ies" : "y"}</div>` : ""}
              </td>
              <td style="white-space:nowrap; text-align:right;">
                <div class="dict-row-actions-wrapper" style="position:relative; display:inline-block;">
                  <button type="button" class="dict-btn-sm btn-dict-row-actions" style="display:inline-flex; align-items:center; gap:4px; padding:4px 10px; font-weight:600; cursor:pointer; background:#FFFFFF; border:1px solid #D0D5DD; border-radius:4px; color:#344054;">
                    Actions <i data-lucide="chevron-down" style="width:12px;height:12px;"></i>
                  </button>
                  <div class="dict-row-dropdown-menu" style="display:none; position:absolute; right:0; top:100%; margin-top:3px; z-index:50; min-width:140px; background:#FFFFFF; border:1px solid #EAECF0; border-radius:6px; box-shadow:0 4px 12px rgba(16,24,40,0.1); padding:4px 0; text-align:left;">
                    <button type="button" class="dict-row-menu-item btn-edit-entity" data-id="${escapeHtml(item.sponsor_id)}" style="display:flex; align-items:center; gap:6px; width:100%; padding:6px 12px; font-size:12px; border:none; background:none; cursor:pointer; color:#101828;">
                      <i data-lucide="edit-3" style="width:12px;height:12px;"></i> Edit
                    </button>
                    <button type="button" class="dict-row-menu-item btn-hier-entity" data-id="${escapeHtml(item.sponsor_id)}" style="display:flex; align-items:center; gap:6px; width:100%; padding:6px 12px; font-size:12px; border:none; background:none; cursor:pointer; color:#101828;">
                      <i data-lucide="git-fork" style="width:12px;height:12px;"></i> Hierarchy
                    </button>
                    <button type="button" class="dict-row-menu-item btn-merge-from" data-id="${escapeHtml(item.sponsor_id)}" style="display:flex; align-items:center; gap:6px; width:100%; padding:6px 12px; font-size:12px; border:none; background:none; cursor:pointer; color:#101828;">
                      <i data-lucide="git-merge" style="width:12px;height:12px;"></i> Merge
                    </button>
                    <div style="height:1px; background:#EAECF0; margin:3px 0;"></div>
                    <button type="button" class="dict-row-menu-item btn-del-entity" data-id="${escapeHtml(item.sponsor_id)}" data-name="${escapeHtml(item.true_name)}" data-cnt="${item.linked_content_count || 0}" style="display:flex; align-items:center; gap:6px; width:100%; padding:6px 12px; font-size:12px; border:none; background:none; cursor:pointer; color:#D92D20;">
                      <i data-lucide="trash-2" style="width:12px;height:12px;"></i> Delete
                    </button>
                  </div>
                </div>
              </td>
            </tr>
          `;
        }).join("");

        tbody.querySelectorAll(".btn-dict-row-actions").forEach(btn => {
          btn.addEventListener("click", (e) => {
            e.stopPropagation();
            const menu = btn.nextElementSibling;
            const isOpen = menu.style.display === "block";
            document.querySelectorAll(".dict-row-dropdown-menu").forEach(m => m.style.display = "none");
            menu.style.display = isOpen ? "none" : "block";
          });
        });

        tbody.querySelectorAll(".btn-edit-entity").forEach(b => {
          b.addEventListener("click", () => {
            document.querySelectorAll(".dict-row-dropdown-menu").forEach(m => m.style.display = "none");
            openEntityModal(b.dataset.id);
          });
        });
        tbody.querySelectorAll(".btn-hier-entity, .btn-jump-hier").forEach(b => {
          b.addEventListener("click", () => {
            document.querySelectorAll(".dict-row-dropdown-menu").forEach(m => m.style.display = "none");
            const targetId = b.dataset.id || b.dataset.entityId;
            state.hierEntityId = targetId;
            switchTab("hierarchy");
          });
        });
        tbody.querySelectorAll(".btn-merge-from").forEach(b => {
          b.addEventListener("click", () => {
            document.querySelectorAll(".dict-row-dropdown-menu").forEach(m => m.style.display = "none");
            document.getElementById("merge-source-ids").value = b.dataset.id;
            document.getElementById("merge-target-id").value = "";
            document.getElementById("merge-modal-error").style.display = "none";
            document.getElementById("merge-modal").style.display = "flex";
          });
        });
        tbody.querySelectorAll(".btn-del-entity").forEach(b => {
          b.addEventListener("click", () => {
            document.querySelectorAll(".dict-row-dropdown-menu").forEach(m => m.style.display = "none");
            openDeleteModal(b.dataset.id, b.dataset.name, Number(b.dataset.cnt || 0));
          });
        });

        if (window.lucide) lucide.createIcons();
      }

      renderPagination("dict-pagination", data.page || 1, data.total_pages || 1, (newPage) => {
        state.page = newPage;
        loadDictionaryTable();
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="8" style="color:#B42318; padding:20px;">Error loading dictionary: ${escapeHtml(err.message)}</td></tr>`;
    }
  }

  function renderPagination(elId, page, totalPages, onPageChange) {
    const el = document.getElementById(elId);
    if (!el) return;
    el.innerHTML = `
      <span>Page ${page} of ${totalPages}</span>
      <div style="display:flex; gap:8px;">
        <button type="button" class="dict-btn-sm" ${page <= 1 ? "disabled" : ""} id="${elId}-prev">Previous</button>
        <button type="button" class="dict-btn-sm" ${page >= totalPages ? "disabled" : ""} id="${elId}-next">Next</button>
      </div>
    `;
    const prevBtn = document.getElementById(`${elId}-prev`);
    const nextBtn = document.getElementById(`${elId}-next`);
    if (prevBtn && page > 1) prevBtn.onclick = () => onPageChange(page - 1);
    if (nextBtn && page < totalPages) nextBtn.onclick = () => onPageChange(page + 1);
  }

  let searchDebounce = null;
  document.getElementById("dict-search-input")?.addEventListener("input", (e) => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => {
      state.search = e.target.value.trim();
      state.page = 1;
      loadDictionaryTable();
    }, 250);
  });
  document.getElementById("dict-filter-type")?.addEventListener("change", (e) => {
    state.entityType = e.target.value;
    state.page = 1;
    loadDictionaryTable();
  });
  document.getElementById("dict-filter-industry")?.addEventListener("change", (e) => {
    state.industry = e.target.value;
    state.page = 1;
    loadDictionaryTable();
  });
  document.getElementById("dict-filter-parent-status")?.addEventListener("change", (e) => {
    state.parentStatus = e.target.value;
    state.page = 1;
    loadDictionaryTable();
  });

  // =========================================================
  // ENTITY CREATE / EDIT MODAL + MULTI-PARENT PICKER
  // =========================================================
  function renderModalAliases() {
    const box = document.getElementById("ent-aliases-chips");
    if (!box) return;
    if (state.modalAliases.length === 0) {
      box.innerHTML = `<span style="font-size:12px; color:#98A2B3;">No aliases added.</span>`;
      return;
    }
    box.innerHTML = state.modalAliases.map((a, idx) =>
      `<span class="dict-alias-chip">${escapeHtml(a)} <button type="button" class="dict-chip-rm" data-idx="${idx}">&times;</button></span>`
    ).join("");
    box.querySelectorAll(".dict-chip-rm").forEach(btn => {
      btn.addEventListener("click", () => {
        state.modalAliases.splice(Number(btn.dataset.idx), 1);
        renderModalAliases();
      });
    });
  }

  function renderModalParents() {
    const box = document.getElementById("ent-parents-list");
    if (!box) return;
    if (state.modalParents.length === 0) {
      box.innerHTML = `<div style="font-size:12px; color:#667085; padding:6px 10px; background:#F9FAFB; border-radius:6px;">No direct parents assigned (<code>parent_ids: []</code>).</div>`;
      return;
    }
    box.innerHTML = state.modalParents.map((p, idx) => {
      const relOpts = RELATIONSHIP_TYPES.map(rt =>
        `<option value="${rt}" ${p.relationship_type === rt ? "selected" : ""}>${rt}</option>`
      ).join("");
      return `
        <div style="display:flex; align-items:center; justify-content:space-between; gap:8px; padding:7px 10px; background:#ECFDF3; border:1px solid #ABEFC6; border-radius:8px;">
          <div style="font-size:12px; font-weight:600; color:#027A48;">
            <span class="dict-id-badge">${escapeHtml(p.parent_sponsor_id)}</span>
            ${escapeHtml(p.true_name || p.parent_sponsor_id)}
          </div>
          <div style="display:flex; align-items:center; gap:6px;">
            <select class="dict-select ent-parent-rel-select" data-idx="${idx}" style="padding:4px 8px; font-size:11px;">${relOpts}</select>
            <button type="button" class="dict-btn-sm dict-btn-danger ent-parent-rm-btn" data-idx="${idx}" style="padding:3px 8px;">Remove</button>
          </div>
        </div>
      `;
    }).join("");
    box.querySelectorAll(".ent-parent-rel-select").forEach(sel => {
      sel.addEventListener("change", () => {
        state.modalParents[Number(sel.dataset.idx)].relationship_type = sel.value;
      });
    });
    box.querySelectorAll(".ent-parent-rm-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        state.modalParents.splice(Number(btn.dataset.idx), 1);
        renderModalParents();
      });
    });
  }

  async function openEntityModal(sponsorId = null) {
    state.editingEntityId = sponsorId;
    const modal = document.getElementById("entity-modal");
    const errEl = document.getElementById("entity-modal-error");
    errEl.style.display = "none";
    populateIndustrySelect(document.getElementById("ent-primary-industry"), state.industries, false);
    populateIndustrySelect(document.getElementById("inline-parent-industry"), state.industries, false);
    document.getElementById("ent-inline-parent-box").style.display = "none";
    document.getElementById("ent-parent-search").value = "";
    document.getElementById("ent-parent-dropdown").style.display = "none";

    if (!sponsorId) {
      document.getElementById("entity-modal-title").textContent = "Create New Core Dictionary Entity";
      document.getElementById("entity-modal-id-label").textContent = "A new SPxxxx Entity ID will be generated";
      document.getElementById("ent-true-name").value = "";
      document.getElementById("ent-legal-name").value = "";
      document.getElementById("ent-entity-type").value = "COMPANY";
      document.getElementById("ent-is-event").checked = false;
      document.getElementById("ent-primary-industry").value = "Entertainment, Media & Gaming";
      document.getElementById("ent-sub-industry").value = "";
      document.getElementById("ent-verification-status").value = "VERIFIED";
      document.getElementById("ent-evidence").value = "";
      state.modalAliases = [];
      state.modalParents = [];
      renderModalAliases();
      renderModalParents();
      modal.style.display = "flex";
      return;
    }

    try {
      const res = await fetch(`/api/dictionary/${encodeURIComponent(sponsorId)}`);
      if (!res.ok) throw new Error(await res.text());
      const ent = await res.json();
      document.getElementById("entity-modal-title").textContent = `Edit Entity: ${ent.true_name}`;
      document.getElementById("entity-modal-id-label").textContent = `Entity ID: ${ent.sponsor_id} · Linked content: ${ent.linked_content_count || 0}`;
      document.getElementById("ent-true-name").value = ent.true_name || "";
      document.getElementById("ent-legal-name").value = ent.legal_name || "";
      const entType = ent.entity_type || (ent.is_event ? "EVENT" : "COMPANY");
      document.getElementById("ent-entity-type").value = entType;
      document.getElementById("ent-is-event").checked = Boolean(ent.is_event || entType === "EVENT");
      document.getElementById("ent-primary-industry").value = ent.primary_industry || "Others";
      document.getElementById("ent-sub-industry").value = ent.sub_industry || "";
      document.getElementById("ent-verification-status").value = ent.verification_status || "VERIFIED";
      document.getElementById("ent-evidence").value = ent.supporting_evidence || "";
      state.modalAliases = Array.isArray(ent.aliases_list) ? [...ent.aliases_list] : [];
      state.modalParents = (Array.isArray(ent.parents) ? ent.parents : []).map(p => ({
        parent_sponsor_id: p.sponsor_id || p.parent_sponsor_id,
        true_name: p.true_name || p.name || p.sponsor_id,
        relationship_type: p.relationship_type || ((ent.is_event || entType === "EVENT") ? "ORGANISED_BY" : "OWNED_BY"),
        verification_status: p.verification_status || "VERIFIED",
        supporting_evidence: p.supporting_evidence || ""
      }));
      renderModalAliases();
      renderModalParents();
      modal.style.display = "flex";
    } catch (err) {
      showToast(`Failed to load entity: ${err.message}`, "error");
    }
  }

  document.getElementById("btn-new-entity")?.addEventListener("click", () => openEntityModal(null));
  document.getElementById("btn-close-entity-modal")?.addEventListener("click", () => {
    document.getElementById("entity-modal").style.display = "none";
  });
  document.getElementById("btn-cancel-entity-modal")?.addEventListener("click", () => {
    document.getElementById("entity-modal").style.display = "none";
  });

  // Sync entity_type <-> is_event checkbox
  document.getElementById("ent-entity-type")?.addEventListener("change", (e) => {
    if (e.target.value === "EVENT") {
      document.getElementById("ent-is-event").checked = true;
    } else {
      document.getElementById("ent-is-event").checked = false;
    }
  });
  document.getElementById("ent-is-event")?.addEventListener("change", (e) => {
    if (e.target.checked) {
      document.getElementById("ent-entity-type").value = "EVENT";
    } else if (document.getElementById("ent-entity-type").value === "EVENT") {
      document.getElementById("ent-entity-type").value = "COMPANY";
    }
  });

  // Alias add controls in modal
  function addAliasFromInput() {
    const inp = document.getElementById("ent-new-alias-input");
    const val = (inp.value || "").replace(/\s+/g, " ").trim();
    if (!val) return;
    if (val.includes(";") || val.includes("|")) {
      showToast("Aliases cannot contain ';' or '|'.", "error");
      return;
    }
    if (!state.modalAliases.some(a => a.toLowerCase() === val.toLowerCase())) {
      state.modalAliases.push(val);
      renderModalAliases();
    }
    inp.value = "";
  }
  document.getElementById("btn-add-ent-alias")?.addEventListener("click", addAliasFromInput);
  document.getElementById("ent-new-alias-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      addAliasFromInput();
    }
  });

  // Searchable Multi-Parent Picker inside modal
  let parentSearchTimer = null;
  const parentSearchInp = document.getElementById("ent-parent-search");
  const parentDropdown = document.getElementById("ent-parent-dropdown");
  parentSearchInp?.addEventListener("input", () => {
    clearTimeout(parentSearchTimer);
    parentSearchTimer = setTimeout(async () => {
      const q = parentSearchInp.value.trim();
      const res = await fetch(`/api/review/sponsors/search?q=${encodeURIComponent(q)}`);
      if (!res.ok) return;
      const matches = (await res.json()) || [];
      const filtered = matches.filter(m => m.sponsor_id && m.sponsor_id !== state.editingEntityId);
      if (filtered.length === 0) {
        parentDropdown.innerHTML = `<div class="dict-dropdown-item" style="color:#667085;">No matching entities found. Use "+ Create New Parent".</div>`;
      } else {
        parentDropdown.innerHTML = filtered.slice(0, 15).map(m =>
          `<div class="dict-dropdown-item" data-id="${escapeHtml(m.sponsor_id)}" data-name="${escapeHtml(m.true_name)}">
            <strong>${escapeHtml(m.true_name)}</strong> <span class="dict-id-badge">${escapeHtml(m.sponsor_id)}</span>
            <span style="color:#667085;"> · ${escapeHtml(m.primary_industry || "")}</span>
          </div>`
        ).join("");
        parentDropdown.querySelectorAll(".dict-dropdown-item[data-id]").forEach(item => {
          item.addEventListener("click", () => {
            const pid = item.dataset.id;
            const pname = item.dataset.name;
            if (state.modalParents.some(p => p.parent_sponsor_id === pid)) {
              showToast(`${pname} is already added as a direct parent.`, "error");
            } else {
              const isEvt = document.getElementById("ent-is-event").checked;
              state.modalParents.push({
                parent_sponsor_id: pid,
                true_name: pname,
                relationship_type: isEvt ? "ORGANISED_BY" : "OWNED_BY",
                verification_status: "VERIFIED",
                supporting_evidence: ""
              });
              renderModalParents();
            }
            parentSearchInp.value = "";
            parentDropdown.style.display = "none";
          });
        });
      }
      parentDropdown.style.display = "block";
    }, 180);
  });

  // Inline parent creation
  document.getElementById("btn-toggle-inline-parent")?.addEventListener("click", () => {
    const box = document.getElementById("ent-inline-parent-box");
    box.style.display = box.style.display === "none" ? "block" : "none";
    document.getElementById("inline-parent-industry").value = document.getElementById("ent-primary-industry").value || "Entertainment, Media & Gaming";
  });
  document.getElementById("btn-cancel-inline-parent")?.addEventListener("click", () => {
    document.getElementById("ent-inline-parent-box").style.display = "none";
  });
  document.getElementById("btn-create-inline-parent")?.addEventListener("click", async () => {
    const pName = document.getElementById("inline-parent-name").value.trim();
    const pType = document.getElementById("inline-parent-type").value;
    const pInd = document.getElementById("inline-parent-industry").value;
    const pRel = document.getElementById("inline-parent-rel").value;
    if (!pName) {
      showToast("Parent entity name is required.", "error");
      return;
    }
    try {
      const res = await fetch("/api/dictionary", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          true_name: pName,
          entity_type: pType,
          is_event: pType === "EVENT",
          primary_industry: pInd,
          confirm_distinct: true,
          run_auto_resolve: false
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to create parent entity");
      if (!state.modalParents.some(p => p.parent_sponsor_id === data.sponsor_id)) {
        state.modalParents.push({
          parent_sponsor_id: data.sponsor_id,
          true_name: data.true_name || pName,
          relationship_type: pRel,
          verification_status: "VERIFIED",
          supporting_evidence: ""
        });
        renderModalParents();
      }
      document.getElementById("inline-parent-name").value = "";
      document.getElementById("ent-inline-parent-box").style.display = "none";
      showToast(`Created & linked parent "${data.true_name}" (${data.sponsor_id}).`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Save Entity Submit
  document.getElementById("entity-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("entity-modal-error");
    errEl.style.display = "none";

    const payload = {
      true_name: document.getElementById("ent-true-name").value.trim(),
      legal_name: document.getElementById("ent-legal-name").value.trim(),
      entity_type: document.getElementById("ent-entity-type").value,
      is_event: document.getElementById("ent-is-event").checked,
      primary_industry: document.getElementById("ent-primary-industry").value,
      sub_industry: document.getElementById("ent-sub-industry").value.trim(),
      verification_status: document.getElementById("ent-verification-status").value,
      supporting_evidence: document.getElementById("ent-evidence").value.trim(),
      aliases: [...state.modalAliases],
      parents: state.modalParents.map(p => ({
        parent_sponsor_id: p.parent_sponsor_id,
        relationship_type: p.relationship_type,
        verification_status: p.verification_status || "VERIFIED",
        supporting_evidence: p.supporting_evidence || ""
      })),
      parent_ids: state.modalParents.map(p => p.parent_sponsor_id),
      propagate_metadata: document.getElementById("ent-propagate-metadata").checked,
      run_auto_resolve: document.getElementById("ent-run-auto-resolve").checked,
    };

    try {
      const isEdit = Boolean(state.editingEntityId);
      const url = isEdit ? `/api/dictionary/${encodeURIComponent(state.editingEntityId)}` : "/api/dictionary";
      const method = isEdit ? "PUT" : "POST";
      if (!isEdit) payload.confirm_distinct = true;
      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Save failed");
      document.getElementById("entity-modal").style.display = "none";
      const autoMsg = data.auto_resolved_count > 0 ? ` Auto-resolved ${data.auto_resolved_count} matching record(s)!` : "";
      showToast(`${isEdit ? "Updated" : "Created"} ${data.true_name} (${data.sponsor_id}).${autoMsg}`, "success");
      await Promise.all([loadDictionaryTable(), refreshNavBadge()]);
      if (state.hierEntityId && state.hierEntityId === data.sponsor_id) {
        loadHierarchyDetail(state.hierEntityId);
      }
    } catch (err) {
      errEl.textContent = err.message;
      errEl.style.display = "block";
    }
  });

  // =========================================================
  // MERGE & DELETE MODALS + AUTO-RESOLVE SWEEP
  // =========================================================
  document.getElementById("btn-open-merge-modal")?.addEventListener("click", () => {
    document.getElementById("merge-modal-error").style.display = "none";
    document.getElementById("merge-modal").style.display = "flex";
  });
  document.getElementById("btn-close-merge-modal")?.addEventListener("click", () => {
    document.getElementById("merge-modal").style.display = "none";
  });
  document.getElementById("btn-cancel-merge")?.addEventListener("click", () => {
    document.getElementById("merge-modal").style.display = "none";
  });
  document.getElementById("btn-confirm-merge")?.addEventListener("click", async () => {
    const srcRaw = document.getElementById("merge-source-ids").value;
    const targetId = document.getElementById("merge-target-id").value.trim();
    const errEl = document.getElementById("merge-modal-error");
    errEl.style.display = "none";
    const sourceIds = srcRaw.split(",").map(s => s.trim()).filter(Boolean);
    try {
      const res = await fetch("/api/dictionary/merge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_ids: sourceIds, target_id: targetId, propagate_metadata: true, run_auto_resolve: true })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Merge failed");
      document.getElementById("merge-modal").style.display = "none";
      showToast(`Merged ${sourceIds.join(", ")} into ${data.sponsor_id}.`, "success");
      loadDictionaryTable();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.style.display = "block";
    }
  });

  function openDeleteModal(spId, spName, linkedCnt) {
    state.deletingEntityId = spId;
    document.getElementById("delete-entity-summary").textContent =
      `Entity "${spName}" (${spId}) currently has ${linkedCnt} linked content record(s). Raw articles and posts will remain preserved.`;
    document.getElementById("delete-entity-error").style.display = "none";
    document.getElementById("delete-replacement-id").value = "";
    document.getElementById("delete-replacement-id").style.display = "none";
    document.querySelector('input[name="delete-mode"][value="unresolve"]').checked = true;
    document.getElementById("delete-entity-modal").style.display = "flex";
  }
  document.querySelectorAll('input[name="delete-mode"]').forEach(r => {
    r.addEventListener("change", () => {
      document.getElementById("delete-replacement-id").style.display = r.value === "reassign" && r.checked ? "block" : "none";
    });
  });
  document.getElementById("btn-close-delete-entity")?.addEventListener("click", () => {
    document.getElementById("delete-entity-modal").style.display = "none";
  });
  document.getElementById("btn-cancel-delete-entity")?.addEventListener("click", () => {
    document.getElementById("delete-entity-modal").style.display = "none";
  });
  document.getElementById("btn-confirm-delete-entity")?.addEventListener("click", async () => {
    const mode = document.querySelector('input[name="delete-mode"]:checked')?.value || "unresolve";
    const repId = document.getElementById("delete-replacement-id").value.trim();
    const errEl = document.getElementById("delete-entity-error");
    errEl.style.display = "none";
    try {
      const qs = new URLSearchParams({ mode });
      if (repId) qs.set("replacement_sponsor_id", repId);
      const res = await fetch(`/api/dictionary/${encodeURIComponent(state.deletingEntityId)}?${qs.toString()}`, { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Delete failed");
      document.getElementById("delete-entity-modal").style.display = "none";
      showToast(`Deleted entity ${state.deletingEntityId} (mode: ${mode}).`, "success");
      await Promise.all([loadDictionaryTable(), refreshNavBadge()]);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.style.display = "block";
    }
  });

  document.getElementById("btn-run-auto-resolve")?.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/dictionary/auto-resolve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({})
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Auto-resolve failed");
      showToast(`Auto-resolve sweep complete: ${data.auto_resolved_count || 0} record(s) resolved, ${data.flagged_ambiguous_count || 0} ambiguous skipped.`, "success");
      await Promise.all([loadDictionaryTable(), refreshNavBadge()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // =========================================================
  // TAB 2: SIMPLE 1-LEVEL HIERARCHY VIEW
  // =========================================================
  let hierSearchTimer = null;
  const hierSearchInp = document.getElementById("hier-entity-search");
  const hierDropdown = document.getElementById("hier-entity-dropdown");
  hierSearchInp?.addEventListener("input", () => {
    clearTimeout(hierSearchTimer);
    hierSearchTimer = setTimeout(async () => {
      const q = hierSearchInp.value.trim();
      const res = await fetch(`/api/review/sponsors/search?q=${encodeURIComponent(q)}`);
      if (!res.ok) return;
      const matches = (await res.json()) || [];
      hierDropdown.innerHTML = matches.slice(0, 15).map(m =>
        `<div class="dict-dropdown-item" data-id="${escapeHtml(m.sponsor_id)}">
          <strong>${escapeHtml(m.true_name)}</strong> <span class="dict-id-badge">${escapeHtml(m.sponsor_id)}</span>
          <span style="color:#667085;"> · ${(m.parent_ids || []).length} parent(s)</span>
        </div>`
      ).join("");
      hierDropdown.querySelectorAll(".dict-dropdown-item[data-id]").forEach(item => {
        item.addEventListener("click", () => {
          state.hierEntityId = item.dataset.id;
          hierDropdown.style.display = "none";
          hierSearchInp.value = "";
          loadHierarchyDetail(state.hierEntityId);
        });
      });
      hierDropdown.style.display = matches.length ? "block" : "none";
    }, 180);
  });

  async function loadHierarchyDetail(sponsorId) {
    const container = document.getElementById("hier-detail-container");
    if (!container || !sponsorId) return;
    try {
      const res = await fetch(`/api/dictionary/${encodeURIComponent(sponsorId)}`);
      if (!res.ok) throw new Error(await res.text());
      const ent = await res.json();
      const parents = Array.isArray(ent.parents) ? ent.parents : [];
      const children = Array.isArray(ent.children) ? ent.children : [];

      const parentsHtml = parents.length > 0
        ? parents.map(p => `
            <div style="display:flex; justify-content:space-between; align-items:center; padding:10px 12px; border:1px solid #EAECF0; background:#FFFFFF; border-radius:8px; margin-bottom:8px;">
              <div>
                <span class="dict-id-badge">${escapeHtml(p.sponsor_id)}</span>
                <button type="button" class="btn-hier-jump" data-id="${escapeHtml(p.sponsor_id)}" style="background:none; border:none; font-weight:700; color:#16181B; cursor:pointer; text-decoration:underline;">${escapeHtml(p.true_name || p.name)}</button>
                <span class="hierarchy-rel-badge">${escapeHtml(formatRelType(p.relationship_type || "OWNED_BY"))}</span>
              </div>
              <button type="button" class="dict-btn-sm dict-btn-danger btn-hier-rm-parent" data-pid="${escapeHtml(p.sponsor_id)}">Remove Link</button>
            </div>
          `).join("")
        : `<div style="font-size:13px; color:#667085; padding:10px; background:#F9FAFB; border-radius:8px;">No direct parent entities (<code>parent_ids: []</code>).</div>`;

      const childrenHtml = children.length > 0
        ? children.map(c => `
            <div style="display:flex; justify-content:space-between; align-items:center; padding:8px 12px; border:1px solid #EAECF0; border-radius:8px; margin-bottom:8px;">
              <div>
                <span class="dict-id-badge">${escapeHtml(c.sponsor_id)}</span>
                <button type="button" class="btn-hier-jump" data-id="${escapeHtml(c.sponsor_id)}" style="background:none; border:none; font-weight:600; color:#16181B; cursor:pointer; text-decoration:underline;">${escapeHtml(c.true_name)}</button>
                <span class="hierarchy-rel-badge">${escapeHtml(formatRelType(c.relationship_type || "OWNED_BY"))}</span>
              </div>
              <span style="font-size:11px; color:#667085;">${escapeHtml(c.primary_industry || "")}</span>
            </div>
          `).join("")
        : `<div style="font-size:13px; color:#667085; padding:10px; background:#F9FAFB; border-radius:8px;">No direct child entities.</div>`;

      container.innerHTML = `
        <div class="dict-hier-card">
          <div style="display:flex; justify-content:space-between; align-items:flex-start; flex-wrap:wrap; gap:12px;">
            <div>
              <span class="dict-id-badge">${escapeHtml(ent.sponsor_id)}</span>
              <span class="dict-type-pill ${ent.is_event ? "is-event" : ""}">${escapeHtml(ent.entity_type || "COMPANY")}</span>
              <h3 style="margin:8px 0 4px; font-size:20px;">${escapeHtml(ent.true_name)}</h3>
              <div style="font-size:12px; color:#475467;">
                Industry: <strong>${escapeHtml(ent.primary_industry || "Unclassified")}</strong>
                ${ent.sub_industry ? ` · Sub-industry: ${escapeHtml(ent.sub_industry)}` : ""}
                · Linked content: <strong>${ent.linked_content_count || 0}</strong>
              </div>
              <div style="margin-top:8px;">
                <span class="dict-parent-ids-code">parent_ids: ${escapeHtml(JSON.stringify(ent.parent_ids || []))}</span>
              </div>
            </div>
            <button type="button" class="dict-btn-sm" id="btn-hier-open-edit">Edit Entity &amp; Parents</button>
          </div>
        </div>
        <div class="dict-hierarchy-grid">
          <div class="dict-hier-card">
            <h4 style="margin:0 0 12px; font-size:14px;">Immediate Direct Parents (${parents.length})</h4>
            ${parentsHtml}
            <div style="margin-top:12px; display:flex; gap:8px; align-items:center;">
              <div class="dict-search-dropdown" style="flex:1;">
                <input type="text" id="hier-add-parent-search" class="dict-input" style="width:100%;" placeholder="Add direct parent...">
                <div id="hier-add-parent-dropdown" class="dict-dropdown-list" style="display:none;"></div>
              </div>
              <select id="hier-add-parent-rel" class="dict-select" style="font-size:12px;">
                ${RELATIONSHIP_TYPES.map(rt => `<option value="${rt}" ${(ent.is_event && rt === "ORGANISED_BY") ? "selected" : ""}>${rt}</option>`).join("")}
              </select>
            </div>
          </div>
          <div class="dict-hier-card">
            <h4 style="margin:0 0 12px; font-size:14px;">Immediate Direct Children (${children.length})</h4>
            ${childrenHtml}
          </div>
        </div>
      `;

      document.getElementById("btn-hier-open-edit")?.addEventListener("click", () => openEntityModal(ent.sponsor_id));
      container.querySelectorAll(".btn-hier-jump").forEach(btn => {
        btn.addEventListener("click", () => {
          state.hierEntityId = btn.dataset.id;
          loadHierarchyDetail(btn.dataset.id);
        });
      });
      container.querySelectorAll(".btn-hier-rm-parent").forEach(btn => {
        btn.addEventListener("click", async () => {
          const pid = btn.dataset.pid;
          try {
            const r = await fetch(`/api/dictionary/${encodeURIComponent(ent.sponsor_id)}/parents/${encodeURIComponent(pid)}`, { method: "DELETE" });
            const d = await r.json();
            if (!r.ok) throw new Error(d.detail || "Failed to remove parent link");
            showToast(`Removed direct parent ${pid}.`, "success");
            loadHierarchyDetail(ent.sponsor_id);
          } catch (err) {
            showToast(err.message, "error");
          }
        });
      });

      let addPTimer = null;
      const addPInp = document.getElementById("hier-add-parent-search");
      const addPDrop = document.getElementById("hier-add-parent-dropdown");
      addPInp?.addEventListener("input", () => {
        clearTimeout(addPTimer);
        addPTimer = setTimeout(async () => {
          const r = await fetch(`/api/review/sponsors/search?q=${encodeURIComponent(addPInp.value.trim())}`);
          if (!r.ok) return;
          const matches = (await r.json() || []).filter(m => m.sponsor_id && m.sponsor_id !== ent.sponsor_id);
          addPDrop.innerHTML = matches.slice(0, 12).map(m =>
            `<div class="dict-dropdown-item" data-id="${escapeHtml(m.sponsor_id)}"><strong>${escapeHtml(m.true_name)}</strong> <span class="dict-id-badge">${escapeHtml(m.sponsor_id)}</span></div>`
          ).join("");
          addPDrop.querySelectorAll(".dict-dropdown-item[data-id]").forEach(item => {
            item.addEventListener("click", async () => {
              const pid = item.dataset.id;
              const relType = document.getElementById("hier-add-parent-rel").value;
              addPDrop.style.display = "none";
              try {
                const pr = await fetch(`/api/dictionary/${encodeURIComponent(ent.sponsor_id)}/parents`, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ parent_sponsor_id: pid, relationship_type: relType })
                });
                const pd = await pr.json();
                if (!pr.ok) throw new Error(pd.detail || "Failed to add parent");
                showToast(`Added direct parent ${pid}.`, "success");
                loadHierarchyDetail(ent.sponsor_id);
              } catch (err) {
                showToast(err.message, "error");
              }
            });
          });
          addPDrop.style.display = matches.length ? "block" : "none";
        }, 180);
      });
    } catch (err) {
      container.innerHTML = `<div class="dict-hier-card" style="color:#B42318;">Error: ${escapeHtml(err.message)}</div>`;
    }
  }

  // =========================================================
  // TAB 3: RESOLVED SPONSORS
  // =========================================================
  async function loadResolvedTable() {
    const tbody = document.getElementById("resolved-table-body");
    const summaryEl = document.getElementById("resolved-summary-line");
    if (!tbody) return;
    const params = new URLSearchParams({
      search: state.resolvedSearch,
      industry: state.resolvedIndustry,
      page: String(state.resolvedPage),
      limit: String(state.resolvedLimit),
    });
    try {
      const res = await fetch(`/api/review/resolved?${params.toString()}`);
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      const items = data.items || [];
      if (summaryEl) {
        summaryEl.textContent = `Showing ${items.length} of ${data.total || 0} resolved records (Page ${data.page || 1} of ${data.total_pages || 1})`;
      }
      if (items.length === 0) {
        tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding:32px; color:#667085;">No resolved records match the current filters.</td></tr>`;
      } else {
        tbody.innerHTML = items.map(item => {
          const pIds = Array.isArray(item.parent_ids) ? item.parent_ids : [];
          const pNames = Array.isArray(item.parent_names) ? item.parent_names : [];
          return `
            <tr data-record-id="${escapeHtml(item.record_id)}">
              <td style="max-width:300px;">
                <div style="font-weight:600; color:#101828;">${escapeHtml(item.title)}</div>
                <div style="font-size:11px; color:#667085;">${escapeHtml(item.publisher)} · ${escapeHtml(item.published_date)}</div>
                <div><span class="dict-id-badge">${escapeHtml(item.record_id)}</span></div>
              </td>
              <td>
                <div style="font-weight:700;">${escapeHtml(item.canonical_name)}</div>
                <span class="dict-id-badge">${escapeHtml(item.sponsor_id)}</span>
              </td>
              <td>
                <span class="dict-type-pill ${item.is_event ? "is-event" : ""}">${escapeHtml(item.entity_type || "COMPANY")}</span>
              </td>
              <td>${escapeHtml(item.industry)}</td>
              <td>
                <div class="dict-parent-ids-code">${escapeHtml(JSON.stringify(pIds))}</div>
                <div style="font-size:12px; color:#027A48;">${pNames.length ? escapeHtml(pNames.join(", ")) : `<span style="color:#98A2B3;">None</span>`}</div>
              </td>
              <td><span class="dict-alias-chip">${escapeHtml(item.method || "resolved")}</span></td>
              <td style="white-space:nowrap;">
                <button type="button" class="dict-btn-sm dict-btn-danger btn-reset-record" data-record-id="${escapeHtml(item.record_id)}">Reset to Queue</button>
              </td>
            </tr>
          `;
        }).join("");

        tbody.querySelectorAll(".btn-reset-record").forEach(btn => {
          btn.addEventListener("click", async () => {
            const recId = btn.dataset.recordId;
            try {
              const r = await fetch("/api/review/reset-resolution", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ record_ids: [recId], reason: "Manual reset from Resolved Sponsors tab" })
              });
              const d = await r.json();
              if (!r.ok) throw new Error(d.detail || "Reset failed");
              showToast(`Returned record ${recId} to unresolved review queue.`, "success");
              await Promise.all([loadResolvedTable(), refreshNavBadge()]);
            } catch (err) {
              showToast(err.message, "error");
            }
          });
        });
      }
      renderPagination("resolved-pagination", data.page || 1, data.total_pages || 1, (np) => {
        state.resolvedPage = np;
        loadResolvedTable();
      });
    } catch (err) {
      tbody.innerHTML = `<tr><td colspan="7" style="color:#B42318; padding:20px;">Error: ${escapeHtml(err.message)}</td></tr>`;
    }
  }

  let resSearchDebounce = null;
  document.getElementById("resolved-search-input")?.addEventListener("input", (e) => {
    clearTimeout(resSearchDebounce);
    resSearchDebounce = setTimeout(() => {
      state.resolvedSearch = e.target.value.trim();
      state.resolvedPage = 1;
      loadResolvedTable();
    }, 250);
  });
  document.getElementById("resolved-filter-industry")?.addEventListener("change", (e) => {
    state.resolvedIndustry = e.target.value;
    state.resolvedPage = 1;
    loadResolvedTable();
  });
  document.getElementById("btn-refresh-resolved")?.addEventListener("click", loadResolvedTable);

  // Initial load
  populateIndustrySelect(document.getElementById("dict-filter-industry"), DEFAULT_INDUSTRIES, true, "All Industries");
  populateIndustrySelect(document.getElementById("resolved-filter-industry"), DEFAULT_INDUSTRIES, true, "All Industries");
  refreshNavBadge();
  loadDictionaryTable();

  // Expose for external tab switching
  window.loadDictionaryTable = loadDictionaryTable;
});
