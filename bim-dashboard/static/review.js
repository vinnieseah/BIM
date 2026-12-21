/**
 * BIM Human-in-the-loop Review Dashboard Client JS
 * Handles interactive human-in-the-loop sponsor and industry review.
 */

document.addEventListener("DOMContentLoaded", () => {
    // Helper to extract raw sponsor safely from a record
  const KNOWN_PUBLISHERS = [
    "the straits times", "straits times", "cna", "channel newsasia",
    "mothership", "mothership.sg", "8 days", "8days", "rice media",
    "asiaone", "business times", "the business times", "msn", "today"
  ];

  function extractRawSponsor(rec) {
    if (!rec) return "";
    
    let candidates = [];
    if (Array.isArray(rec.sponsors_raw)) {
      candidates.push(...rec.sponsors_raw);
    } else if (typeof rec.sponsors_raw === "string") {
      candidates.push(rec.sponsors_raw);
    }

    const pub = (rec.publisher || "").trim().toLowerCase();

    for (let raw of candidates) {
      if (!raw || typeof raw !== "string") continue;
      raw = raw.trim();
      const rawLow = raw.toLowerCase();

      // 1. Filter out empty, null, none, undefined
      if (!raw || rawLow === "null" || rawLow === "none" || rawLow === "undefined" || rawLow === "--") continue;

      // 2. Filter out URLs (image or web links)
      if (rawLow.startsWith("http://") || rawLow.startsWith("https://")) continue;

      // 3. Filter out if matches publisher name or known publisher
      if (pub && rawLow === pub) continue;
      if (KNOWN_PUBLISHERS.includes(rawLow)) continue;

      return raw;
    }

    return "";
  }

  // Global State
  let currentPage = 1;
  let currentLimit = 10;
  let currentSearch = "";
  let currentReviewFlag = "All";
  let currentIndustry = "All";
  let currentStatus = "Outstanding";

  let allIndustries = [];
  let weeklyChart = null;
  let doneVsLeftChart = null;
  let activeQueueAbortController = null;

  // Staged client-side pending edits across records
  // Schema: pendingReviewEdits[recordId] = { normalizedSponsor, sponsorId, industry, aliases, createNewSponsor }
  const pendingReviewEdits = {};
  const currentRecordsMap = {};

  // DOM Elements
  const navReviewBadge = document.getElementById("nav-review-badge");
  const mainNavReviewBadge = document.getElementById("main-nav-review-badge");

  const kpiLeft = document.getElementById("kpi-rev-left");
  const kpiLeftDelta = document.getElementById("kpi-rev-left-delta") || document.getElementById("kpi-rev-left-sub");
  const kpiResolve = document.getElementById("kpi-rev-resolve") || document.getElementById("kpi-rev-critical");
  const kpiResolveDelta = document.getElementById("kpi-rev-resolve-delta") || document.getElementById("kpi-rev-resolve-sub") || document.getElementById("kpi-rev-critical-sub");
  const kpiCompleted = document.getElementById("kpi-rev-completed");
  const kpiCompletedDelta = document.getElementById("kpi-rev-completed-delta") || document.getElementById("kpi-rev-completed-sub");

  const queueHeaderCount = document.getElementById("queue-header-count");
  const searchInput = document.getElementById("queue-search-input");
  const filterFlagSelect = document.getElementById("filter-review-flag");
  const filterIndustrySelect = document.getElementById("filter-industry");
  const filterStatusSelect = document.getElementById("filter-status");

  const reviewTableBody = document.getElementById("review-table-body");
  const paginationInfo = document.getElementById("pagination-info-text");
  const paginationControls = document.getElementById("pagination-controls");
  const rowsPerPageSelect = document.getElementById("rows-per-page-select");

  // Confirm Modal (shared by Delete and Duplicate-Sponsor Confirmation)
  const confirmModal = document.getElementById("confirm-modal");

  // Initialize Icons
  if (window.lucide) {
    lucide.createIcons();
  }

  // Initialize Application
  initDashboard();

  // Tab Switching: Human Review vs Core Dictionary
  function initReviewTabs() {
    const tabReviewBtn = document.getElementById("tab-btn-review");
    const tabDictBtn = document.getElementById("tab-btn-dictionary");
    const panelReview = document.getElementById("panel-human-review");
    const panelDict = document.getElementById("panel-core-dictionary");

    function setTab(tab) {
      const isDict = (tab === "dictionary" || tab === "core-dictionary");
      if (tabReviewBtn) tabReviewBtn.classList.toggle("active", !isDict);
      if (tabDictBtn) tabDictBtn.classList.toggle("active", isDict);
      if (panelReview) panelReview.style.display = isDict ? "none" : "block";
      if (panelDict) panelDict.style.display = isDict ? "block" : "none";

      const url = new URL(window.location);
      if (isDict) {
        url.searchParams.set("tab", "dictionary");
        if (window.loadDictionaryTable) {
          window.loadDictionaryTable();
        }
      } else {
        url.searchParams.delete("tab");
      }
      history.replaceState(null, "", url.toString());
      if (window.lucide) lucide.createIcons();
    }

    if (tabReviewBtn) {
      tabReviewBtn.addEventListener("click", () => setTab("review"));
    }
    if (tabDictBtn) {
      tabDictBtn.addEventListener("click", () => setTab("dictionary"));
    }

    // Handle initial query param
    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get("tab") === "dictionary" || urlParams.get("tab") === "core-dictionary") {
      setTab("dictionary");
    }
  }

  async function initDashboard() {
    initReviewTabs();
    if (window.BimDropdown) {
      BimDropdown.init('filter-review-flag', { variant: 'queue' });
      BimDropdown.init('filter-industry', { variant: 'queue', searchable: true, searchPlaceholder: 'Search industry...' });
      BimDropdown.init('filter-status', { variant: 'queue' });
      BimDropdown.init('rows-per-page-select', { variant: 'rows-per-page' });
    }
    setupEventListeners();
    await fetchFilterIndustries();
    await Promise.all([
      fetchReviewSummary(),
      fetchReviewCharts(),
      fetchReviewQueue()
    ]);
  }

  // Utility: HTML Escaping
  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // Utility: Format Table Cell Values (handling NULL & Empty explicitly)
  function formatCellVal(val) {
    if (val === null || val === undefined) {
      return `<span class="val-null">NULL</span>`;
    }
    if (typeof val === "string" && val.trim() === "") {
      return `<span class="val-empty">Empty</span>`;
    }
    if (Array.isArray(val) && val.length === 0) {
      return `<span class="val-empty">Empty</span>`;
    }
    return escapeHtml(String(val));
  }

  // Utility: Format Date
  function formatDate(val) {
    if (!val) return "--";
    try {
      const d = new Date(val);
      if (isNaN(d.getTime())) {
        return String(val).split("T")[0] || String(val);
      }
      return d.toLocaleDateString("en-SG", {
        day: "numeric",
        month: "short",
        year: "numeric"
      });
    } catch (e) {
      return String(val);
    }
  }

  // Utility: Toast Notification
  function showToast(message, type = "success") {
    let toast = document.getElementById("global-toast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "global-toast";
      toast.className = "toast-notification";
      document.body.appendChild(toast);
    }
    const iconColor = type === "success" ? "#FF5A00" : "#DC2626";
    toast.style.borderLeftColor = iconColor;
    toast.innerHTML = `
      <i data-lucide="${type === 'success' ? 'check-circle' : 'alert-circle'}" class="toast-icon" style="color: ${iconColor}"></i>
      <span>${escapeHtml(message)}</span>
    `;
    toast.style.display = "flex";
    if (window.lucide) lucide.createIcons();
    setTimeout(() => {
      toast.style.display = "none";
    }, 4000);
  }

  // 1. FETCH INDUSTRIES FOR DROPDOWNS
  async function fetchFilterIndustries() {
    try {
      const res = await fetch("/api/filters");
      if (res.ok) {
        const data = await res.json();
        allIndustries = data.industries || [];

        filterIndustrySelect.innerHTML = '<option value="All">Industry: All</option>';
        const selectCorrectInd = document.getElementById("select-correct-industry");
        if (selectCorrectInd) selectCorrectInd.innerHTML = '';

        allIndustries.forEach(ind => {
          const opt1 = document.createElement("option");
          opt1.value = ind;
          opt1.textContent = ind;
          filterIndustrySelect.appendChild(opt1);

          if (selectCorrectInd) {
            const opt2 = document.createElement("option");
            opt2.value = ind;
            opt2.textContent = ind;
            selectCorrectInd.appendChild(opt2);
          }
        });

        if (window.BimDropdown) {
          BimDropdown.sync('filter-industry');
        }
      }
    } catch (e) {
      console.error("Error fetching filter industries:", e);
    }
  }

  // Build Options HTML for inline Industry Dropdowns with full 22 canonical taxonomy
  function buildIndustryOptions(selectedVal) {
    let html = '';
    const cleanVal = (selectedVal && typeof selectedVal === 'string' && selectedVal !== 'NULL' && selectedVal !== 'Empty')
      ? selectedVal.trim()
      : 'Unclassified';
    
    const isUnclassified = cleanVal.toLowerCase() === 'unclassified' || !cleanVal;
    const valInList = !isUnclassified && allIndustries.some(ind => ind.trim().toLowerCase() === cleanVal.toLowerCase());
    
    // Unclassified option at top
    html += `<option value="Unclassified" ${isUnclassified ? 'selected' : ''}>Unclassified</option>`;
    
    // If custom / legacy non-canonical value exists, preserve it as selected option
    if (!isUnclassified && !valInList) {
      html += `<option value="${escapeHtml(cleanVal)}" selected>${escapeHtml(cleanVal)}</option>`;
    }
    
    // All 22 canonical industries in sorted canonical order
    allIndustries.forEach(ind => {
      const isSel = (valInList && cleanVal.toLowerCase() === ind.trim().toLowerCase()) ? 'selected' : '';
      html += `<option value="${escapeHtml(ind)}" ${isSel}>${escapeHtml(ind)}</option>`;
    });
    return html;
  }

  function renderHighlightKpiDelta(elem, metric) {
    if (!elem) return;
    if (!metric) {
      elem.className = "kpi-delta neutral";
      elem.textContent = "— 0% vs last week";
      return;
    }
    const direction = metric.direction || "flat";
    const deltaText = metric.delta_label || metric.secondary_text || "— 0% vs last week";
    if (direction === "up") {
      elem.className = "kpi-delta positive";
    } else if (direction === "down") {
      elem.className = "kpi-delta negative";
    } else {
      elem.className = "kpi-delta neutral";
    }
    elem.textContent = deltaText;
  }

  function renderNeutralKpiSubtext(elem, metric, defaultText) {
    if (!elem) return;
    elem.className = "kpi-sub";
    const text = (metric && (metric.delta_label || metric.secondary_text)) ? (metric.delta_label || metric.secondary_text) : (defaultText || "");
    elem.textContent = text;
  }

  // 2. FETCH REVIEW SUMMARY KPIS
  async function fetchReviewSummary() {
    try {
      const res = await fetch("/api/review/summary");
      if (res.ok) {
        const data = await res.json();
        const leftObj = data.left_to_review || {};
        const resObj = data.resolve || data.critical || {};
        const compObj = data.completed || {};

        const leftVal = (typeof leftObj.count === 'number') ? leftObj.count : (typeof data.left_to_review === 'number' ? data.left_to_review : 0);
        const resVal = (typeof resObj.count === 'number') ? resObj.count : ((typeof data.resolve === 'number') ? data.resolve : 0);
        const compVal = (typeof compObj.count === 'number') ? compObj.count : ((typeof data.completed === 'number') ? data.completed : 0);

        if (kpiLeft) kpiLeft.textContent = leftVal.toLocaleString();
        if (kpiResolve) kpiResolve.textContent = resVal.toLocaleString();
        if (kpiCompleted) kpiCompleted.textContent = compVal.toLocaleString();

        // 1. Left to Review: Coloured highlight badge (Orange for increase)
        renderHighlightKpiDelta(kpiLeftDelta, leftObj);

        // 2, 3: Simple neutral grey text (no pills, no arrows)
        renderNeutralKpiSubtext(kpiResolveDelta, resObj, "100% of left to review");
        renderNeutralKpiSubtext(kpiCompletedDelta, compObj, "0 all-time reviewed");

        // Tooltip for weekly comparison context on the Left to Review pill
        const latestWeek = data.latest_completed_week || {};
        const prevWeek = data.previous_completed_week || {};
        if (kpiLeftDelta && latestWeek.label && prevWeek.label) {
          kpiLeftDelta.title = `New records ingested in latest completed week (${latestWeek.label}) vs previous completed week (${prevWeek.label})`;
        }

        // Update Nav Review Badges
        const allTimeLeft = (data.all_time_totals && typeof data.all_time_totals.left_to_review === 'number') ? data.all_time_totals.left_to_review : leftVal;
        if (navReviewBadge) navReviewBadge.textContent = allTimeLeft.toLocaleString();
        if (mainNavReviewBadge) mainNavReviewBadge.textContent = allTimeLeft.toLocaleString();
      }
    } catch (e) {
      console.error("Error fetching review summary:", e);
    }
  }

  // 3. FETCH & RENDER CHARTS
  async function fetchReviewCharts() {
    const weeklyWrapper = document.getElementById("weeklyNeededChartWrapper");
    const doneWrapper = document.getElementById("doneVsLeftChartWrapper");

    try {
      const res = await fetch("/api/review/charts");
      if (res.ok) {
        const data = await res.json();
        renderWeeklyChart(data.reviews_each_week || data.weekly_needed);
        renderDoneVsLeftChart(data.completed_vs_left || data.done_vs_left);
      } else {
        if (weeklyWrapper) weeklyWrapper.innerHTML = '<div class="chart-empty-msg">Error loading chart data</div>';
        if (doneWrapper) doneWrapper.innerHTML = '<div class="chart-empty-msg">Error loading chart data</div>';
      }
    } catch (e) {
      console.error("Error fetching review charts:", e);
      if (weeklyWrapper) weeklyWrapper.innerHTML = '<div class="chart-empty-msg">Error loading chart data</div>';
      if (doneWrapper) doneWrapper.innerHTML = '<div class="chart-empty-msg">Error loading chart data</div>';
    }
  }

  function renderWeeklyChart(weeklyData) {
    const canvas = document.getElementById("weeklyNeededChart");
    const wrapper = document.getElementById("weeklyNeededChartWrapper");
    if (!canvas || !wrapper) return;

    let labels = [];
    let values = [];

    // Limit to latest 8 weeks
    const dataList = Array.isArray(weeklyData) ? weeklyData.slice(-8) : [];

    if (dataList.length > 0) {
      labels = dataList.map(d => d.label || d.week_start);
      values = dataList.map(d => (d.count !== undefined ? d.count : (d.total_pushed !== undefined ? d.total_pushed : (d.new_reviews !== undefined ? d.new_reviews : 0))));
    } else if (weeklyData && weeklyData.labels) {
      const len = weeklyData.labels.length;
      const startIdx = Math.max(0, len - 8);
      labels = weeklyData.labels.slice(startIdx);
      values = (weeklyData.counts || weeklyData.total_pushed || weeklyData.total_needed || []).slice(startIdx);
    }

    if (!labels || labels.length === 0) {
      wrapper.innerHTML = '<div class="chart-empty-msg">No review data for the selected period</div>';
      return;
    }

    const ctx = canvas.getContext("2d");
    if (weeklyChart) {
      weeklyChart.destroy();
    }

    const gradient = ctx.createLinearGradient(0, 0, 0, 300);
    gradient.addColorStop(0, 'rgba(38, 38, 38, 0.22)');
    gradient.addColorStop(1, 'rgba(38, 38, 38, 0.02)');

    weeklyChart = new Chart(ctx, {
      type: 'line',
      data: {
        labels: labels,
        datasets: [{
          label: 'Reviews',
          data: values,
          borderColor: '#262626',
          backgroundColor: gradient,
          borderWidth: 2.5,
          pointBackgroundColor: '#262626',
          pointBorderColor: '#FFFFFF',
          pointBorderWidth: 2,
          pointRadius: 4,
          pointHoverRadius: 6,
          fill: true,
          tension: 0.2
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: '#0C0E1A',
            titleColor: '#FFFFFF',
            bodyColor: '#FF5A00',
            padding: 10,
            cornerRadius: 6,
            callbacks: {
              label: (context) => ` Reviews: ${context.raw}`
            }
          }
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: {
              color: '#667085',
              font: { family: 'Inter', size: 11 },
              callback: function(val, index) {
                const rawLabel = this.getLabelForValue(val);
                return rawLabel || '';
              }
            }
          },
          y: {
            min: 0,
            beginAtZero: true,
            grid: { color: '#F2F4F7' },
            ticks: {
              color: '#667085',
              font: { family: 'Inter', size: 11 },
              precision: 0
            }
          }
        }
      }
    });
  }

  function renderDoneVsLeftChart(dlData) {
    const canvas = document.getElementById("doneVsLeftChart");
    const wrapper = document.getElementById("doneVsLeftChartWrapper");
    if (!canvas || !wrapper) return;

    const completed = dlData ? (dlData.completed ?? dlData.done ?? 0) : 0;
    const left = dlData ? (dlData.left ?? dlData.left_to_review ?? 0) : 0;

    if (completed === 0 && left === 0) {
      wrapper.innerHTML = '<div class="chart-empty-msg">No review data for the selected period</div>';
      return;
    }

    const ctx = canvas.getContext("2d");
    if (doneVsLeftChart) {
      doneVsLeftChart.destroy();
    }

    doneVsLeftChart = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: ['Completed', 'Left to Review'],
        datasets: [{
          data: [completed, left],
          backgroundColor: ['#262626', '#FF5A00'],
          borderRadius: 4,
          maxBarThickness: 28
        }]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        layout: {
          padding: { left: 0, right: 16, top: 8, bottom: 0 }
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: '#0C0E1A',
            titleColor: '#FFFFFF',
            bodyColor: '#FFFFFF',
            bodyFont: { family: 'Inter', size: 12 },
            padding: 12,
            cornerRadius: 6,
            displayColors: false,
            callbacks: {
              label: function(context) {
                return ` ${context.label}: ${context.raw}`;
              }
            }
          }
        },
        scales: {
          x: {
            min: 0,
            beginAtZero: true,
            grid: { color: '#F2F4F7' },
            ticks: {
              font: { family: 'Inter', size: 12 },
              color: '#667085',
              precision: 0,
              beginAtZero: true
            }
          },
          y: {
            grid: { display: false },
            ticks: {
              font: { family: 'Inter', size: 12, weight: '600' },
              color: '#1E293B',
              padding: 8
            }
          }
        }
      }
    });
  }

  // 4. FETCH & RENDER REVIEW QUEUE TABLE (BUG-FREE ASYNC STATE MACHINE)
  async function fetchReviewQueue() {
    // Abort older pending requests to prevent stale overwrites
    if (activeQueueAbortController) {
      activeQueueAbortController.abort();
    }
    activeQueueAbortController = new AbortController();
    const signal = activeQueueAbortController.signal;

    if (!allIndustries || allIndustries.length === 0) {
      await fetchFilterIndustries();
    }

    reviewTableBody.innerHTML = `<tr><td colspan="11" class="text-center py-8">Loading review queue records...</td></tr>`;

    try {
      const res = await fetch("/api/review/queue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          page: currentPage,
          limit: currentLimit,
          search: currentSearch,
          review_flag: currentReviewFlag,
          industry: currentIndustry,
          status: currentStatus
        }),
        signal
      });

      if (signal.aborted) return;

      if (res.ok) {
        const data = await res.json();

        // Handle invalid/out-of-bounds page safely
        if (data.total_pages > 0 && currentPage > data.total_pages) {
          currentPage = data.total_pages;
          return fetchReviewQueue();
        }

        if (data.records && Array.isArray(data.records)) {
          data.records.forEach(r => {
            const k = getRowKey(r);
            if (r && k) currentRecordsMap[k] = r;
          });
        }

        if (!data.records || data.records.length === 0) {
          renderEmptyState();
        } else {
          renderQueueTable(data);
          renderPagination(data);
        }

        if (queueHeaderCount) {
          queueHeaderCount.textContent = (data.outstanding_count || 0).toLocaleString();
        }
      } else {
        renderErrorState();
      }
    } catch (e) {
      if (e.name === "AbortError") return; // Cleanly swallowed cancelled request
      console.error("Error fetching review queue:", e);
      renderErrorState();
    }
  }

  function renderEmptyState() {
    reviewTableBody.innerHTML = `
      <tr class="empty-row">
        <td colspan="8" class="empty-state-cell">
          <i data-lucide="inbox" class="empty-icon"></i>
          <h3>No reviews found</h3>
          <p>No records match the current filters.</p>
        </td>
      </tr>
    `;
    paginationInfo.textContent = "Showing 0 to 0 of 0 reviews";
    paginationControls.innerHTML = "";
    if (window.lucide) lucide.createIcons();
  }

  function renderErrorState() {
    reviewTableBody.innerHTML = `
      <tr class="error-row">
        <td colspan="8" class="error-state-cell">
          <i data-lucide="alert-triangle" class="error-icon"></i>
          <h3>Unable to load reviews</h3>
          <p>An error occurred while fetching review queue records.</p>
          <button class="btn-retry" id="btn-retry-queue">Retry</button>
        </td>
</tr>
    `;
    const btnRetry = document.getElementById("btn-retry-queue");
    if (btnRetry) {
      btnRetry.onclick = () => fetchReviewQueue();
    }
    if (window.lucide) lucide.createIcons();
  }

  function cleanRawString(rawVal) {
    if (!rawVal) return "";
    let s = "";
    if (Array.isArray(rawVal)) {
      s = rawVal.filter(Boolean).map(x => String(x).trim()).join(", ").trim();
    } else if (typeof rawVal === "string") {
      s = rawVal.trim();
    }
    s = s.replace(/^\[|\]$/g, '').replace(/^['"]|['"]$/g, '').trim();
    const low = s.toLowerCase();
    if (!s || low === "null" || low === "none" || low === "undefined" || low === "--" || low === "[]") {
      return "";
    }
    return s;
  }

  function getRowKey(rec) {
    if (!rec) return "";
    return String(rec.review_item_key || rec.record_id || "");
  }

  function normalizeAliasKey(str) {
    if (typeof str !== "string") return "";
    return str
      .normalize("NFKC")
      .toLowerCase()
      .replace(/&/g, " and ")
      .replace(/[^\w\s]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function isCompoundAliasStr(str) {
    return typeof str === "string" && (str.includes(";") || str.includes("|"));
  }

  function isAutoSuggestSafeAlias(rawStr, sponsorName, existingNormSet) {
    if (!rawStr || typeof rawStr !== "string") return false;
    const cleaned = rawStr.replace(/\s+/g, " ").trim();
    if (cleaned.length < 2 || cleaned.length > 60) return false;
    if (isCompoundAliasStr(cleaned)) return false;
    if (/^https?:\/\//i.test(cleaned)) return false;
    const low = cleaned.toLowerCase();
    if (["unknown", "unclassified", "n/a", "na", "nil", "none", "null", "various", "multiple"].includes(low)) {
      return false;
    }
    const rawNorm = normalizeAliasKey(cleaned);
    if (!rawNorm || rawNorm.length < 2) return false;
    // Handle ambiguous short abbreviations conservatively: never auto-stage <=3 char tokens
    // (e.g. "SEI", "MSC", "4S") as global dictionary aliases from a single contextual resolution;
    // reviewers can still add them explicitly via "+ Add Alias".
    if (rawNorm.replace(/\s+/g, "").length <= 3) return false;
    if (rawNorm === normalizeAliasKey(sponsorName || "")) return false;
    if (existingNormSet && existingNormSet.has(rawNorm)) return false;
    return true;
  }

  function syncSlotStagedAliases(slot) {
    if (!slot) return [];
    const dict = Array.isArray(slot.dictAliases) ? slot.dictAliases : [];
    const prop = Array.isArray(slot.proposedAliases) ? slot.proposedAliases : [];
    slot.stagedAliases = [...dict, ...prop];
    return slot.stagedAliases;
  }

  function getResolvedSponsorsForRecord(rec) {
    const rowKey = getRowKey(rec);
    const pending = pendingReviewEdits[rowKey];
    if (pending && Array.isArray(pending.resolvedSponsors) && pending.resolvedSponsors.length > 0) {
      const cloned = JSON.parse(JSON.stringify(pending.resolvedSponsors));
      cloned.forEach(s => {
        if (!Array.isArray(s.dictAliases)) s.dictAliases = [];
        if (!Array.isArray(s.proposedAliases)) {
          s.proposedAliases = Array.isArray(s.stagedAliases)
            ? s.stagedAliases.filter(a => !s.dictAliases.includes(a))
            : [];
        }
        syncSlotStagedAliases(s);
      });
      return cloned;
    }

    const rawStr = cleanRawString(rec.sponsors_raw);
    const hasCompoundRaw = isCompoundAliasStr(rawStr);

    if (rec.resolved_sponsors && Array.isArray(rec.resolved_sponsors) && rec.resolved_sponsors.length > 0) {
      const isSingleResolved = rec.resolved_sponsors.length === 1;
      return rec.resolved_sponsors.map(s => {
        const spName = (s.sponsor_name || "").trim();
        const dictAliases = [];
        const proposedAliases = [];
        const seenNorm = new Set();
        const spNorm = normalizeAliasKey(spName);
        if (spNorm) seenNorm.add(spNorm);

        if (Array.isArray(s.aliases) && s.aliases.length > 0) {
          s.aliases.forEach(a => {
            if (a && typeof a === "string") {
              const aClean = a.replace(/\s+/g, " ").trim();
              const aNorm = normalizeAliasKey(aClean);
              if (aClean && !isCompoundAliasStr(aClean) && (!aNorm || !seenNorm.has(aNorm))) {
                if (aNorm) seenNorm.add(aNorm);
                dictAliases.push(aClean);
              }
            }
          });
        }
        if (isSingleResolved && !hasCompoundRaw && isAutoSuggestSafeAlias(rawStr, spName, seenNorm)) {
          const rClean = rawStr.replace(/\s+/g, " ").trim();
          const rNorm = normalizeAliasKey(rClean);
          if (rNorm) seenNorm.add(rNorm);
          proposedAliases.push(rClean);
        }
        const spId = s.sponsor_id || null;
        const initEvt = spId
          ? ((typeof s.is_event === "boolean") ? s.is_event : null)
          : ((typeof s.is_event === "boolean") ? s.is_event : false);
        const initParents = Array.isArray(s.parents) && s.parents.length > 0
          ? s.parents.map(p => ({
              sponsor_id: p.sponsor_id || p.parent_sponsor_id || "",
              true_name: p.true_name || p.name || p.sponsor_id || "",
              relationship_type: p.relationship_type || (initEvt === true ? "ORGANISED_BY" : "OWNED_BY")
            })).filter(p => p.sponsor_id)
          : ((s.parent_sponsor_id || s.subsumed_under_id)
              ? [{
                  sponsor_id: s.parent_sponsor_id || s.subsumed_under_id,
                  true_name: s.parent_sponsor_name || s.parent_sponsor_id || s.subsumed_under_id,
                  relationship_type: initEvt === true ? "ORGANISED_BY" : "OWNED_BY"
                }]
              : []);
        const slot = {
          type: spId ? "existing" : (spName ? "new" : "empty"),
          sponsorId: spId,
          name: spName,
          industry: s.industry || rec.current_industry || "Unclassified",
          is_event: initEvt,
          isNullOrigin: Boolean(spId && s.is_event == null),
          confirmIsEvent: false,
          confirmDistinct: false,
          dictAliases,
          proposedAliases,
          rawAutoDismissed: false,
          aliasesToRemove: [],
          stagedAliases: [],
          isAddingAlias: false,
          parentsList: initParents,
          parentSponsorId: initParents[0]?.sponsor_id || null,
          parentSponsorName: initParents[0]?.true_name || "",
          hadParentsInitially: initParents.length > 0,
          parentCleared: false,
          isAddingHierarchy: false,
          isNew: !spId
        };
        syncSlotStagedAliases(slot);
        return slot;
      });
    }

    const fallbackName = (rec.current_match || rec.predicted_sponsor || "").trim();
    const proposedAliases = [];
    const seenFallbackNorm = new Set();
    const fbNorm = normalizeAliasKey(fallbackName);
    if (fbNorm) seenFallbackNorm.add(fbNorm);
    if (!hasCompoundRaw && isAutoSuggestSafeAlias(rawStr, fallbackName, seenFallbackNorm)) {
      proposedAliases.push(rawStr.replace(/\s+/g, " ").trim());
    }

    const slot = {
      type: fallbackName ? "new" : "empty",
      sponsorId: null,
      name: fallbackName,
      industry: rec.current_industry || "Unclassified",
      is_event: false,
      isNullOrigin: false,
      confirmIsEvent: true,
      confirmDistinct: false,
      dictAliases: [],
      proposedAliases,
      rawAutoDismissed: false,
      aliasesToRemove: [],
      stagedAliases: [],
      isAddingAlias: false,
      parentsList: [],
      parentSponsorId: null,
      parentSponsorName: "",
      hadParentsInitially: false,
      parentCleared: false,
      isAddingHierarchy: false,
      isNew: Boolean(fallbackName)
    };
    syncSlotStagedAliases(slot);
    return [slot];
  }

  // Global Popover State for Sponsor Search
  let activePopoverContext = null;

  function getOrCreateSponsorPopover() {
    let popover = document.getElementById("bim-sponsor-search-popover");
    if (!popover) {
      popover = document.createElement("div");
      popover.id = "bim-sponsor-search-popover";
      popover.className = "bim-sponsor-search-popover";
      popover.setAttribute("role", "listbox");
      document.body.appendChild(popover);
    }
    return popover;
  }

  const MAX_SPONSOR_LIST_HEIGHT = 240; // ~5-6 sponsor items max list height

  function updateSponsorPopoverPosition() {
    const popover = document.getElementById("bim-sponsor-search-popover");
    if (!popover || popover.style.display === "none" || !activePopoverContext || !activePopoverContext.input) {
      return null;
    }

    const input = activePopoverContext.input;
    if (!document.body.contains(input)) {
      closeSponsorPopover();
      return null;
    }

    const triggerRect = input.getBoundingClientRect();
    const viewportHeight = window.innerHeight || document.documentElement.clientHeight;
    const viewportWidth = window.innerWidth || document.documentElement.clientWidth;
    const safetyMargin = 12;

    // Use scrollHeight to inspect content height without modifying styles or resetting scrollTop
    const naturalHeight = popover.scrollHeight || MAX_SPONSOR_LIST_HEIGHT;
    const panelHeight = Math.min(naturalHeight, MAX_SPONSOR_LIST_HEIGHT);

    const spaceBelow = Math.max(0, viewportHeight - triggerRect.bottom - safetyMargin);
    const spaceAbove = Math.max(0, triggerRect.top - safetyMargin);

    let chosenPlacement = "bottom";
    let calculatedMaxHeight = MAX_SPONSOR_LIST_HEIGHT;

    if (panelHeight <= spaceBelow) {
      chosenPlacement = "bottom";
      calculatedMaxHeight = Math.min(MAX_SPONSOR_LIST_HEIGHT, spaceBelow);
    } else if (panelHeight <= spaceAbove) {
      chosenPlacement = "top";
      calculatedMaxHeight = Math.min(MAX_SPONSOR_LIST_HEIGHT, spaceAbove);
    } else {
      // Neither fits completely: pick the side with greater available space
      if (spaceAbove > spaceBelow) {
        chosenPlacement = "top";
        calculatedMaxHeight = Math.min(MAX_SPONSOR_LIST_HEIGHT, Math.max(90, spaceAbove));
      } else {
        chosenPlacement = "bottom";
        calculatedMaxHeight = Math.min(MAX_SPONSOR_LIST_HEIGHT, Math.max(90, spaceBelow));
      }
    }

    // Width alignment: match input width (min 280px or input width, clamped to viewport)
    const targetWidth = Math.max(280, triggerRect.width);
    let left = triggerRect.left;
    if (left + targetWidth > viewportWidth - safetyMargin) {
      left = Math.max(safetyMargin, viewportWidth - safetyMargin - targetWidth);
    }

    popover.style.width = `${targetWidth}px`;
    popover.style.left = `${left}px`;
    popover.style.maxHeight = `${calculatedMaxHeight}px`;

    if (chosenPlacement === "top") {
      popover.classList.remove("dropdown-placement-bottom");
      popover.classList.add("dropdown-placement-top");
      popover.style.top = "auto";
      popover.style.bottom = `${viewportHeight - triggerRect.top + 4}px`;
    } else {
      popover.classList.remove("dropdown-placement-top");
      popover.classList.add("dropdown-placement-bottom");
      popover.style.bottom = "auto";
      popover.style.top = `${triggerRect.bottom + 4}px`;
    }

    popover.style.visibility = "visible";

    const metrics = {
      triggerRectTop: Math.round(triggerRect.top),
      triggerRectBottom: Math.round(triggerRect.bottom),
      viewportHeight: Math.round(viewportHeight),
      spaceAbove: Math.round(spaceAbove),
      spaceBelow: Math.round(spaceBelow),
      panelHeight: Math.round(panelHeight),
      chosenPlacement: chosenPlacement,
      calculatedMaxHeight: Math.round(calculatedMaxHeight)
    };

    window.__lastDropdownPositionMetrics = metrics;
    return metrics;
  }

  function closeSponsorPopover() {
    const popover = document.getElementById("bim-sponsor-search-popover");
    if (popover) {
      popover.style.display = "none";
    }
    if (activePopoverContext) {
      if (activePopoverContext.slotRow) activePopoverContext.slotRow.classList.remove("active-combobox");
      if (activePopoverContext.tr) activePopoverContext.tr.classList.remove("row-active-combobox");
      activePopoverContext = null;
    }
  }

  function positionDropdown(input, menuElem) {
    updateSponsorPopoverPosition();
  }

  function syncSlotHeights(tr) {
    if (!tr) return;
    const sponsorSlots = tr.querySelectorAll(".sponsor-slot-row");
    const industrySlots = tr.querySelectorAll(".industry-slot-row");
    const eventSlots = tr.querySelectorAll(".event-slot-row");
    sponsorSlots.forEach((sSlot, idx) => {
      const iSlot = industrySlots[idx];
      const eSlot = eventSlots[idx];
      sSlot.style.minHeight = "";
      if (iSlot) iSlot.style.minHeight = "";
      if (eSlot) eSlot.style.minHeight = "";
      const maxH = Math.max(
        sSlot.offsetHeight || 0,
        iSlot ? (iSlot.offsetHeight || 0) : 0,
        eSlot ? (eSlot.offsetHeight || 0) : 0
      );
      if (maxH > 0) {
        sSlot.style.minHeight = `${maxH}px`;
        if (iSlot) iSlot.style.minHeight = `${maxH}px`;
        if (eSlot) eSlot.style.minHeight = `${maxH}px`;
      }
    });
  }

  function renderAliasLineHtml(spItem, rec, slotIndex) {
    if (!spItem || !spItem.name || !spItem.name.trim()) return "";
    const rowKey = getRowKey(rec);
    const dictAliases = Array.isArray(spItem.dictAliases) ? spItem.dictAliases : [];
    const proposedAliases = Array.isArray(spItem.proposedAliases) ? spItem.proposedAliases : [];
    const isAdding = !!spItem.isAddingAlias;
    const isAddingHierarchy = !!spItem.isAddingHierarchy;
    const parentsArr = Array.isArray(spItem.parentsList) && spItem.parentsList.length > 0
      ? spItem.parentsList
      : (spItem.parentSponsorId ? [{ sponsor_id: spItem.parentSponsorId, true_name: spItem.parentSponsorName || spItem.parentSponsorId }] : []);
    const parentId = spItem.parentSponsorId || (parentsArr[0]?.sponsor_id || "");
    const parentName = spItem.parentSponsorName || (parentsArr[0]?.true_name || "");

    const buildChip = (a, aIdx, kind) => {
      const cls = kind === "dict" ? "row-alias-dict" : "row-alias-proposed";
      const tag = kind === "dict" ? "Dict" : "New";
      const tip = kind === "dict" ? `Existing dictionary alias: ${a}` : `Proposed alias on save: ${a}`;
      return `
        <span class="row-alias-pill ${cls}" data-alias-kind="${kind}" title="${escapeHtml(tip)}">
          <span class="row-alias-kind-tag">${tag}</span>
          <span class="row-alias-text">${escapeHtml(a)}</span>
          <button type="button" class="btn-row-alias-remove" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" data-alias-kind="${kind}" data-alias-index="${aIdx}" data-alias-value="${escapeHtml(a)}" title="Remove alias">&times;</button>
        </span>
      `;
    };

    const chipsHtml =
      dictAliases.map((a, i) => buildChip(a, i, "dict")).join("") +
      proposedAliases.map((a, i) => buildChip(a, i, "proposed")).join("");

    let addControlHtml = "";
    if (isAdding) {
      addControlHtml = `
        <div class="inline-add-alias-box" onclick="event.stopPropagation();">
          <input type="text" class="inline-alias-input" placeholder="Type alias..." data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" />
          <button type="button" class="btn-inline-alias-confirm" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Add alias">+</button>
          <button type="button" class="btn-inline-alias-cancel" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Cancel">&times;</button>
        </div>
      `;
    } else {
      addControlHtml = `
        <button type="button" class="btn-show-add-alias" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Add another alias for this sponsor">+ Add Alias</button>
      `;
    }

    let hierarchyPillsHtml = parentsArr.map((p) => {
      const pid = p.sponsor_id || "";
      const displayParent = p.true_name || p.name || pid;
      return `
        <span class="row-hierarchy-pill" data-parent-id="${escapeHtml(pid)}" title="Direct parent: ${escapeHtml(displayParent)} (${escapeHtml(pid)})">
          <span class="row-hierarchy-label">Parent:</span>
          <button type="button" class="btn-row-hierarchy-change" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Add or change parent sponsor">${escapeHtml(displayParent)}</button>
          <button type="button" class="btn-row-hierarchy-remove" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" data-parent-id="${escapeHtml(pid)}" title="Remove parent link">&times;</button>
        </span>
      `;
    }).join("");

    let hierarchyControlHtml = hierarchyPillsHtml;
    if (isAddingHierarchy) {
      hierarchyControlHtml += `
        <div class="inline-add-hierarchy-box" onclick="event.stopPropagation();">
          <input type="text" class="inline-hierarchy-input" placeholder="Search parent sponsor..." value="" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" />
          <button type="button" class="btn-inline-alias-cancel btn-inline-hierarchy-cancel" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Cancel hierarchy selection">&times;</button>
        </div>
      `;
    } else {
      hierarchyControlHtml += `
        <button type="button" class="btn-show-add-hierarchy" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Assign existing parent sponsor for hierarchy reporting">+ Add Hierarchy</button>
      `;
    }

    return `
      <div class="row-alias-line" onclick="event.stopPropagation();">
        <div class="row-alias-chips-container">
          ${chipsHtml}
          ${addControlHtml}
          ${hierarchyControlHtml}
        </div>
      </div>
    `;
  }

  function renderResolvedSponsorsCell(rec) {
    const resolvedList = getResolvedSponsorsForRecord(rec);
    const rowKey = getRowKey(rec);

    const slotsHtml = resolvedList.map((sp, idx) => `
      <div class="sponsor-slot-row" data-slot-index="${idx}">
        <div class="sponsor-combobox-wrapper" onclick="event.stopPropagation();">
          <div class="sponsor-combobox-inner">
            <input type="text" class="row-input sponsor-combobox-input" 
                   placeholder="Search dictionary or type sponsor..." 
                   value="${escapeHtml(sp.name || '')}">
            ${resolvedList.length > 1 ? `<button type="button" class="btn-remove-sponsor-slot" title="Remove sponsor slot">&times;</button>` : ''}
            <button type="button" class="btn-add-inline-sponsor" title="Add another sponsor inline">+</button>
          </div>
          <div class="combobox-dropdown-menu"></div>
        </div>
        ${renderAliasLineHtml(sp, rec, idx)}
      </div>
    `).join("");

    return `
      <div class="resolved-sponsors-cell" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}">
        <div class="sponsor-slots-list">${slotsHtml}</div>
      </div>
    `;
  }

  function renderIndustryCell(rec) {
    const resolvedList = getResolvedSponsorsForRecord(rec);
    const rowKey = getRowKey(rec);
    const safeDomKey = rowKey.replace(/[^a-zA-Z0-9_-]/g, "_");

    const slotsHtml = resolvedList.map((sp, idx) => {
      const hasAliases = (sp.stagedAliases && sp.stagedAliases.length > 0) || !!sp.isAddingAlias || !!sp.parentSponsorId || !!sp.isAddingHierarchy;
      const aliasSpacerHtml = (hasAliases && sp.name && sp.name.trim()) ? `<div class="alias-spacer"></div>` : '';
      const selectedInd = sp.industry || rec.current_industry || "Unclassified";
      const isLockedExisting = !sp.isNew && !!sp.sponsorId && selectedInd !== "Unclassified";
      const selectId = `ind-select-${safeDomKey}-${idx}`;

      return `
        <div class="industry-slot-row" data-slot-index="${idx}">
          <select class="row-select row-industry-select${isLockedExisting ? ' is-locked-ind' : ''}" id="${selectId}" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${idx}" ${isLockedExisting ? 'disabled title="Authoritative dictionary industry is read-only"' : ''}>
            ${buildIndustryOptions(selectedInd)}
          </select>
          ${aliasSpacerHtml}
        </div>
      `;
    }).join("");

    return `
      <div class="resolved-industries-cell" data-row-key="${escapeHtml(rowKey)}" data-record-id="${escapeHtml(rec.record_id)}">
        <div class="industry-slots-list">${slotsHtml}</div>
      </div>
    `;
  }

  function renderEventCell(rec) {
    const resolvedList = getResolvedSponsorsForRecord(rec);

    const slotsHtml = resolvedList.map((sp, idx) => {
      const hasAliases = (sp.stagedAliases && sp.stagedAliases.length > 0) || !!sp.isAddingAlias || !!sp.parentSponsorId || !!sp.isAddingHierarchy;
      const aliasSpacerHtml = (hasAliases && sp.name && sp.name.trim()) ? `<div class="alias-spacer"></div>` : '';
      const isNewSponsor = !!sp.isNew || !sp.sponsorId;
      const evtVal = isNewSponsor ? (sp.is_event === true) : sp.is_event;
      const isIndeterminate = !isNewSponsor && evtVal === null;
      const isReadonly = !isNewSponsor && !sp.isNullOrigin && typeof evtVal === "boolean";
      const ariaChecked = isIndeterminate ? "mixed" : (evtVal === true ? "true" : "false");

      let titleText = "New sponsor Event classification (unchecked = false, checked = true)";
      if (isReadonly) {
        titleText = evtVal ? "Confirmed Event sponsor in dictionary" : "Confirmed non-event sponsor in dictionary";
      } else if (!isNewSponsor) {
        titleText = isIndeterminate
          ? "Unconfirmed Event status in dictionary (preserved if unchanged; click to set or clear)"
          : (evtVal ? "Click to mark non-event or restore unconfirmed status" : "Click to restore unconfirmed dictionary status");
      }

      return `
        <div class="event-slot-row" data-slot-index="${idx}">
          <div class="event-checkbox-wrap">
            <input type="checkbox"
                   class="event-checkbox ${isIndeterminate ? 'is-unconfirmed' : ''}"
                   data-slot-index="${idx}"
                   data-state="${isIndeterminate ? 'mixed' : (evtVal === true ? 'true' : 'false')}"
                   ${evtVal === true ? 'checked' : ''}
                   ${isReadonly ? 'disabled' : ''}
                   aria-label="Event"
                   aria-checked="${ariaChecked}"
                   title="${escapeHtml(titleText)}">
          </div>
          ${aliasSpacerHtml}
        </div>
      `;
    }).join("");

    return `
      <div class="resolved-events-cell" data-record-id="${escapeHtml(rec.record_id)}">
        <div class="event-slots-list">${slotsHtml}</div>
      </div>
    `;
  }

  function bindEventCell(tr, rec) {
    const cellWrapper = tr.querySelector(".resolved-events-cell");
    if (!cellWrapper) return;

    cellWrapper.querySelectorAll(".event-checkbox").forEach(cb => {
      const stateAttr = cb.dataset.state;
      cb.indeterminate = (stateAttr === "mixed");

      if (cb.disabled) return;

      cb.onclick = () => {
        const slotIndex = parseInt(cb.dataset.slotIndex, 10) || 0;
        const currentList = getResolvedSponsorsForRecord(rec);
        const sp = currentList[slotIndex];
        if (!sp) return;

        const isNewSp = !!sp.isNew || !sp.sponsorId;
        if (isNewSp) {
          const nextVal = !(sp.is_event === true);
          sp.is_event = nextVal;
          sp.confirmIsEvent = true;
        } else {
          // Existing unconfirmed sponsor cycles cleanly: mixed (null) -> true -> false -> mixed (null)
          if (sp.is_event === null || sp.is_event === undefined) {
            sp.is_event = true;
            sp.confirmIsEvent = true;
          } else if (sp.is_event === true) {
            sp.is_event = false;
            sp.confirmIsEvent = true;
          } else {
            sp.is_event = null;
            sp.confirmIsEvent = false;
          }
        }

        const rowKey = getRowKey(rec);
        pendingReviewEdits[rowKey] = {
          resolvedSponsors: currentList,
          dirty: true
        };

        const tdEvent = tr.querySelector(".td-event");
        if (tdEvent) {
          tdEvent.innerHTML = renderEventCell(rec);
          bindEventCell(tr, rec);
          syncSlotHeights(tr);
        }
      };
    });
  }

  function bindIndustryCell(tr, rec) {
    const indSelects = tr.querySelectorAll(".row-industry-select");
    const rowKey = getRowKey(rec);

    indSelects.forEach(select => {
      const slotIndex = parseInt(select.dataset.slotIndex, 10) || 0;
      select.onchange = (e) => {
        const newInd = e.target.value;
        const currentList = getResolvedSponsorsForRecord(rec);
        if (currentList[slotIndex]) {
          currentList[slotIndex].industry = newInd;
          pendingReviewEdits[rowKey] = {
            resolvedSponsors: currentList,
            dirty: true
          };
        }
      };

      if (window.BimDropdown && !select.disabled) {
        BimDropdown.init(select, {
          searchable: true,
          variant: 'row-industry',
          placeholder: 'Select industry...',
          portal: true
        });
      }
    });
  }

  function bindResolvedSponsorsCell(tr, rec) {
    const cellWrapper = tr.querySelector(".resolved-sponsors-cell");
    if (!cellWrapper) return;
    const rowKey = getRowKey(rec);

    const slotRows = cellWrapper.querySelectorAll(".sponsor-slot-row");

    slotRows.forEach(slotRow => {
      const slotIndex = parseInt(slotRow.dataset.slotIndex, 10) || 0;
      const input = slotRow.querySelector(".sponsor-combobox-input");
      const menu = slotRow.querySelector(".combobox-dropdown-menu");
      const removeBtn = slotRow.querySelector(".btn-remove-sponsor-slot");
      const removeAliasBtns = slotRow.querySelectorAll(".btn-row-alias-remove");
      const showAddAliasBtn = slotRow.querySelector(".btn-show-add-alias");
      const addInlineSponsorBtn = slotRow.querySelector(".btn-add-inline-sponsor");
      const inlineAliasInp = slotRow.querySelector(".inline-alias-input");
      const inlineAliasConfirm = slotRow.querySelector(".btn-inline-alias-confirm");
      const inlineAliasCancel = slotRow.querySelector(".btn-inline-alias-cancel");
      const showAddHierarchyBtn = slotRow.querySelector(".btn-show-add-hierarchy");
      const changeHierarchyBtn = slotRow.querySelector(".btn-row-hierarchy-change");
      const removeHierarchyBtn = slotRow.querySelector(".btn-row-hierarchy-remove");
      const inlineHierarchyInp = slotRow.querySelector(".inline-hierarchy-input");
      const inlineHierarchyCancel = slotRow.querySelector(".btn-inline-hierarchy-cancel");

      // Bind inline alias remove button (separates dict removal vs proposed dismissal)
      removeAliasBtns.forEach(btn => {
        btn.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          const aIdx = parseInt(btn.dataset.aliasIndex, 10);
          const kind = btn.dataset.aliasKind || "proposed";
          const currentList = getResolvedSponsorsForRecord(rec);
          const slot = currentList[slotIndex];
          if (slot) {
            if (kind === "dict" && Array.isArray(slot.dictAliases)) {
              const removed = slot.dictAliases.splice(aIdx, 1)[0];
              if (removed) {
                if (!Array.isArray(slot.aliasesToRemove)) slot.aliasesToRemove = [];
                if (!slot.aliasesToRemove.some(x => normalizeAliasKey(x) === normalizeAliasKey(removed))) {
                  slot.aliasesToRemove.push(removed);
                }
              }
            } else if (Array.isArray(slot.proposedAliases)) {
              slot.proposedAliases.splice(aIdx, 1);
              slot.rawAutoDismissed = true;
            }
            syncSlotStagedAliases(slot);
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: currentList,
              dirty: true
            };
            updateRowResolutionCells(rowKey);
          }
        };
      });

      // Bind Show Add Alias button
      if (showAddAliasBtn) {
        showAddAliasBtn.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          const currentList = getResolvedSponsorsForRecord(rec);
          if (currentList[slotIndex]) {
            currentList[slotIndex].isAddingAlias = true;
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: currentList,
              dirty: true
            };
            updateRowResolutionCells(rowKey, false, slotIndex);
          }
        };
      }

      // Inline alias add handlers
      const commitInlineAlias = () => {
        if (!inlineAliasInp) return;
        const rawVal = inlineAliasInp.value.replace(/\s+/g, ' ').trim();
        if (rawVal && isCompoundAliasStr(rawVal)) {
          showToast("Compound aliases containing ';' or '|' are not allowed. Map each sponsor separately.", "error");
          inlineAliasInp.focus();
          return;
        }
        const currentList = getResolvedSponsorsForRecord(rec);
        const slot = currentList[slotIndex];
        if (slot) {
          if (!Array.isArray(slot.dictAliases)) slot.dictAliases = [];
          if (!Array.isArray(slot.proposedAliases)) slot.proposedAliases = [];
          if (rawVal) {
            const valNorm = normalizeAliasKey(rawVal);
            const spNameNorm = normalizeAliasKey(slot.name || "");
            const dupInSlot =
              (valNorm && valNorm === spNameNorm) ||
              slot.dictAliases.some(x => x.toLowerCase() === rawVal.toLowerCase() || (valNorm && normalizeAliasKey(x) === valNorm)) ||
              slot.proposedAliases.some(x => x.toLowerCase() === rawVal.toLowerCase() || (valNorm && normalizeAliasKey(x) === valNorm));
            if (dupInSlot) {
              showToast(`Alias "${rawVal}" is already equivalent to an existing name/alias for this sponsor.`, "info");
            } else {
              if (Array.isArray(slot.aliasesToRemove)) {
                slot.aliasesToRemove = slot.aliasesToRemove.filter(x => normalizeAliasKey(x) !== valNorm);
              }
              slot.proposedAliases.push(rawVal);
            }
          }
          syncSlotStagedAliases(slot);
          slot.isAddingAlias = false;
          pendingReviewEdits[rowKey] = {
            resolvedSponsors: currentList,
            dirty: true
          };
          updateRowResolutionCells(rowKey);
        }
      };

      if (inlineAliasConfirm) {
        inlineAliasConfirm.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          commitInlineAlias();
        };
      }

      if (inlineAliasCancel) {
        inlineAliasCancel.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          const currentList = getResolvedSponsorsForRecord(rec);
          if (currentList[slotIndex]) {
            currentList[slotIndex].isAddingAlias = false;
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: currentList,
              dirty: true
            };
            updateRowResolutionCells(rowKey);
          }
        };
      }

      if (inlineAliasInp) {
        inlineAliasInp.addEventListener("blur", () => {
          setTimeout(() => {
            if (!inlineAliasInp || !document.body.contains(inlineAliasInp)) return;
            const val = inlineAliasInp.value.trim();
            if (val && !isCompoundAliasStr(val)) {
              commitInlineAlias();
            }
          }, 150);
        });

        inlineAliasInp.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            e.stopPropagation();
            commitInlineAlias();
          } else if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            const currentList = getResolvedSponsorsForRecord(rec);
            if (currentList[slotIndex]) {
              currentList[slotIndex].isAddingAlias = false;
              pendingReviewEdits[rowKey] = {
                resolvedSponsors: currentList,
                dirty: true
              };
              updateRowResolutionCells(rowKey);
            }
          }
        });
      }

      // Bind Show / Change / Remove / Inline Search for Hierarchy (subsumed_under_id)
      const openHierarchyPicker = (e) => {
        e.preventDefault();
        e.stopPropagation();
        const currentList = getResolvedSponsorsForRecord(rec);
        if (currentList[slotIndex]) {
          currentList[slotIndex].isAddingHierarchy = true;
          currentList[slotIndex].isAddingAlias = false;
          pendingReviewEdits[rowKey] = {
            resolvedSponsors: currentList,
            dirty: true
          };
          updateRowResolutionCells(rowKey, false, -1, slotIndex);
        }
      };
      if (showAddHierarchyBtn) showAddHierarchyBtn.onclick = openHierarchyPicker;
      slotRow.querySelectorAll(".btn-row-hierarchy-change").forEach(btn => {
        btn.onclick = openHierarchyPicker;
      });

      slotRow.querySelectorAll(".btn-row-hierarchy-remove").forEach(rmBtn => {
        rmBtn.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          closeSponsorPopover();
          const rmParentId = rmBtn.dataset.parentId || "";
          const currentList = getResolvedSponsorsForRecord(rec);
          const slot = currentList[slotIndex];
          if (slot) {
            const curParents = Array.isArray(slot.parentsList) ? slot.parentsList : [];
            const nextParents = rmParentId
              ? curParents.filter(p => p.sponsor_id !== rmParentId)
              : [];
            slot.parentsList = nextParents;
            slot.parentSponsorId = nextParents[0]?.sponsor_id || null;
            slot.parentSponsorName = nextParents[0]?.true_name || "";
            slot.parentCleared = nextParents.length === 0;
            slot.isAddingHierarchy = false;
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: currentList,
              dirty: true
            };
            updateRowResolutionCells(rowKey);
          }
        };
      });

      if (inlineHierarchyCancel) {
        inlineHierarchyCancel.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          closeSponsorPopover();
          const currentList = getResolvedSponsorsForRecord(rec);
          if (currentList[slotIndex]) {
            currentList[slotIndex].isAddingHierarchy = false;
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: currentList,
              dirty: true
            };
            updateRowResolutionCells(rowKey);
          }
        };
      }

      if (inlineHierarchyInp) {
        let hierDebounceTimer = null;
        inlineHierarchyInp.addEventListener("focus", () => {
          triggerHierarchySearch(inlineHierarchyInp.value.trim(), rec, slotIndex, inlineHierarchyInp, slotRow);
        });
        inlineHierarchyInp.addEventListener("input", (e) => {
          const val = e.target.value;
          clearTimeout(hierDebounceTimer);
          hierDebounceTimer = setTimeout(() => {
            triggerHierarchySearch(val.trim(), rec, slotIndex, inlineHierarchyInp, slotRow);
          }, 150);
        });
        inlineHierarchyInp.addEventListener("keydown", (e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            closeSponsorPopover();
            const currentList = getResolvedSponsorsForRecord(rec);
            if (currentList[slotIndex]) {
              currentList[slotIndex].isAddingHierarchy = false;
              pendingReviewEdits[rowKey] = {
                resolvedSponsors: currentList,
                dirty: true
              };
              updateRowResolutionCells(rowKey);
            }
          }
        });
      }

      // Bind inline orange + button to add another sponsor
      if (addInlineSponsorBtn) {
        addInlineSponsorBtn.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          const currentList = getResolvedSponsorsForRecord(rec);
          currentList.push({
            type: "empty",
            sponsorId: null,
            name: "",
            industry: "Unclassified",
            is_event: false,
            isNullOrigin: false,
            confirmIsEvent: true,
            confirmDistinct: false,
            dictAliases: [],
            proposedAliases: [],
            rawAutoDismissed: false,
            aliasesToRemove: [],
            stagedAliases: [],
            isAddingAlias: false,
            parentSponsorId: null,
            parentSponsorName: "",
            parentCleared: false,
            isAddingHierarchy: false,
            isNew: true
          });
          pendingReviewEdits[rowKey] = {
            resolvedSponsors: currentList,
            dirty: true
          };
          updateRowResolutionCells(rowKey, true);
        };
      }

      if (input) {
        let debounceTimer = null;
        input.addEventListener("focus", () => {
          triggerSponsorSearch(input.value.trim(), menu, rec, slotIndex, input, slotRow);
        });

        input.addEventListener("input", (e) => {
          const val = e.target.value;
          const currentList = getResolvedSponsorsForRecord(rec);
          let switchedToNew = false;
          if (currentList[slotIndex]) {
            const slot = currentList[slotIndex];
            const wasExisting = !slot.isNew && !!slot.sponsorId;
            slot.name = val;
            if (wasExisting || slot.type !== "new") {
              slot.sponsorId = null;
              slot.type = val.trim() ? "new" : "empty";
              slot.isNew = Boolean(val.trim());
              slot.is_event = false;
              slot.isNullOrigin = false;
              slot.confirmIsEvent = true;
              slot.confirmDistinct = false;
              if (wasExisting) {
                slot.dictAliases = [];
                slot.aliasesToRemove = [];
                slot.parentSponsorId = null;
                slot.parentSponsorName = "";
                slot.parentCleared = false;
                slot.isAddingHierarchy = false;
                const valNorm = normalizeAliasKey(val);
                if (Array.isArray(slot.proposedAliases)) {
                  slot.proposedAliases = slot.proposedAliases.filter(a => normalizeAliasKey(a) !== valNorm);
                }
                syncSlotStagedAliases(slot);
              }
              switchedToNew = true;
            }
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: currentList,
              dirty: true
            };
          }
          if (switchedToNew) {
            const aliasLine = slotRow.querySelector(".row-alias-line");
            if (aliasLine) {
              const tempDiv = document.createElement("div");
              tempDiv.innerHTML = renderAliasLineHtml(currentList[slotIndex], rec, slotIndex);
              const newAliasLine = tempDiv.querySelector(".row-alias-line");
              if (newAliasLine) {
                aliasLine.replaceWith(newAliasLine);
              } else {
                aliasLine.remove();
              }
            }
            const tdInd = tr.querySelector(".td-industry");
            const tdEvt = tr.querySelector(".td-event");
            if (tdInd) { tdInd.innerHTML = renderIndustryCell(rec); bindIndustryCell(tr, rec); }
            if (tdEvt) { tdEvt.innerHTML = renderEventCell(rec); bindEventCell(tr, rec); }
            syncSlotHeights(tr);
          }
          clearTimeout(debounceTimer);
          debounceTimer = setTimeout(() => {
            triggerSponsorSearch(val.trim(), menu, rec, slotIndex, input, slotRow);
          }, 150);
        });

        input.addEventListener("keydown", (e) => {
          if (e.key === "Escape") {
            closeSponsorPopover();
          }
        });
      }

      if (removeBtn) {
        removeBtn.onclick = (e) => {
          e.stopPropagation();
          const currentList = getResolvedSponsorsForRecord(rec);
          if (currentList.length <= 1) return;
          currentList.splice(slotIndex, 1);

          pendingReviewEdits[rowKey] = {
            resolvedSponsors: currentList,
            dirty: true
          };

          updateRowResolutionCells(rowKey);
        };
      }
    });
  }

  function updateRowResolutionCells(rowKey, focusLast = false, focusSlotAlias = -1, focusSlotHierarchy = -1) {
    const tr = Array.from(document.querySelectorAll("tr.table-row-item")).find(
      el => el.dataset.rowKey === rowKey || el.dataset.recordId === rowKey
    );
    if (!tr) return;
    const rec = currentRecordsMap[rowKey] || { record_id: tr.dataset.recordId || rowKey, review_item_key: rowKey };
    const tdResolved = tr.querySelector(".td-resolved-sponsor");
    const tdIndustry = tr.querySelector(".td-industry");
    const tdEvent = tr.querySelector(".td-event");

    if (tdResolved) tdResolved.innerHTML = renderResolvedSponsorsCell(rec);
    if (tdIndustry) tdIndustry.innerHTML = renderIndustryCell(rec);
    if (tdEvent) tdEvent.innerHTML = renderEventCell(rec);

    bindResolvedSponsorsCell(tr, rec);
    bindIndustryCell(tr, rec);
    bindEventCell(tr, rec);
    syncSlotHeights(tr);

    if (focusSlotHierarchy >= 0) {
      if (tdResolved) {
        const slotRows = tdResolved.querySelectorAll(".sponsor-slot-row");
        const targetSlotRow = slotRows[focusSlotHierarchy];
        if (targetSlotRow) {
          const hInp = targetSlotRow.querySelector(".inline-hierarchy-input");
          if (hInp) {
            hInp.focus();
            triggerHierarchySearch(hInp.value.trim(), rec, focusSlotHierarchy, hInp, targetSlotRow);
          }
        }
      }
    } else if (focusSlotAlias >= 0) {
      if (tdResolved) {
        const slotRows = tdResolved.querySelectorAll(".sponsor-slot-row");
        if (slotRows[focusSlotAlias]) {
          const inp = slotRows[focusSlotAlias].querySelector(".inline-alias-input");
          if (inp) inp.focus();
        }
      }
    } else if (focusLast) {
      if (tdResolved) {
        const inputs = tdResolved.querySelectorAll(".sponsor-combobox-input");
        if (inputs.length > 0) {
          const lastInput = inputs[inputs.length - 1];
          lastInput.focus();
        }
      }
    }
  }

  function syncCompatibleVisibleRowsAfterSave(savedList, excludedRowKey) {
    if (!Array.isArray(savedList) || savedList.length === 0 || !reviewTableBody) return;
    const savedById = new Map();
    const savedByNorm = new Map();
    const savedByAliasNorm = new Map();
    const ambiguousAliases = new Set();

    savedList.forEach(s => {
      if (!s || typeof s !== "object") return;
      if (s.sponsor_id) savedById.set(String(s.sponsor_id), s);
      const k = normalizeAliasKey(s.sponsor_name || "");
      if (k) savedByNorm.set(k, s);
      (Array.isArray(s.aliases) ? s.aliases : []).forEach(a => {
        const ak = normalizeAliasKey(a);
        if (!ak || ak.length <= 3) return;
        if (savedByAliasNorm.has(ak) && savedByAliasNorm.get(ak) !== s) {
          ambiguousAliases.add(ak);
        } else {
          savedByAliasNorm.set(ak, s);
        }
      });
    });
    ambiguousAliases.forEach(ak => savedByAliasNorm.delete(ak));
    if (savedById.size === 0 && savedByNorm.size === 0 && savedByAliasNorm.size === 0) return;

    const findSavedMatch = (candidateId, candidateName) => {
      if (candidateId && savedById.has(String(candidateId))) {
        return savedById.get(String(candidateId));
      }
      const k = normalizeAliasKey(candidateName || "");
      if (!k) return null;
      return savedByNorm.get(k) || savedByAliasNorm.get(k) || null;
    };

    const applySavedFields = (target, updated) => {
      if (updated.sponsor_id) target.sponsor_id = updated.sponsor_id;
      if (updated.sponsor_name) target.sponsor_name = updated.sponsor_name;
      if (updated.industry && updated.industry !== "Unclassified") {
        target.industry = updated.industry;
      }
      target.aliases = Array.isArray(updated.aliases) ? [...updated.aliases] : [];
      if (typeof updated.is_event === "boolean") {
        target.is_event = updated.is_event;
      }
      if ("parent_sponsor_id" in updated) {
        target.parent_sponsor_id = updated.parent_sponsor_id || null;
      }
      if ("parent_sponsor_name" in updated) {
        target.parent_sponsor_name = updated.parent_sponsor_name || null;
      }
      if (Array.isArray(updated.parents)) {
        target.parents = [...updated.parents];
        target.parent_ids = updated.parents.map(p => p.sponsor_id || p.parent_sponsor_id).filter(Boolean);
        target.parent_names = updated.parents.map(p => p.true_name || p.name).filter(Boolean);
      }
    };

    reviewTableBody.querySelectorAll("tr.table-row-item").forEach(rowEl => {
      const otherKey = rowEl.dataset.rowKey || rowEl.dataset.recordId;
      if (!otherKey || otherKey === excludedRowKey) return;
      if (pendingReviewEdits[otherKey]?.dirty) return;
      const otherRec = currentRecordsMap[otherKey];
      if (!otherRec) return;

      let changed = false;
      if (Array.isArray(otherRec.resolved_sponsors) && otherRec.resolved_sponsors.length > 0) {
        otherRec.resolved_sponsors.forEach(sp => {
          const updated = findSavedMatch(sp.sponsor_id, sp.sponsor_name);
          if (updated) {
            applySavedFields(sp, updated);
            changed = true;
          }
        });
      } else {
        const fallbackCandidate = (otherRec.current_match || otherRec.predicted_sponsor || "").trim();
        const updated = findSavedMatch(null, fallbackCandidate);
        if (updated) {
          const syncedObj = {
            sponsor_id: updated.sponsor_id || null,
            sponsor_name: updated.sponsor_name || fallbackCandidate,
            industry: updated.industry || otherRec.current_industry || "Unclassified",
            aliases: Array.isArray(updated.aliases) ? [...updated.aliases] : [],
            is_event: typeof updated.is_event === "boolean" ? updated.is_event : null,
            parent_sponsor_id: updated.parent_sponsor_id || null,
            parent_sponsor_name: updated.parent_sponsor_name || null,
          };
          otherRec.resolved_sponsors = [syncedObj];
          otherRec.current_match = syncedObj.sponsor_name;
          if (syncedObj.industry && syncedObj.industry !== "Unclassified") {
            otherRec.current_industry = syncedObj.industry;
          }
          changed = true;
        }
      }
      if (changed) {
        updateRowResolutionCells(otherKey);
      }
    });
  }

  function renderQueueTable(data) {
    const records = data.records || [];
    reviewTableBody.innerHTML = "";

    records.forEach((rec, idx) => {
      const tr = createQueueTableRow(rec, idx);
      reviewTableBody.appendChild(tr);
    });

    if (window.lucide) lucide.createIcons();
  }

  function createQueueTableRow(rec, idx) {
    const tr = document.createElement("tr");
    tr.className = "table-row-item";
    tr.dataset.recordId = rec.record_id;
    tr.dataset.rowKey = getRowKey(rec);

    // 1. # (Row sequence number)
    const tdSeq = document.createElement("td");
    tdSeq.className = "td-seq";
    const rowNum = (currentPage - 1) * currentLimit + idx + 1;
    tdSeq.textContent = rowNum;
    tr.appendChild(tdSeq);

    // 2. Review Flag (Pill chip: Resolve or Done)
    const tdFlag = document.createElement("td");
    tdFlag.className = "td-flag";
    const rawFlag = (rec.review_flag || "").trim();
    const flagLow = rawFlag.toLowerCase();
    const statusLow = (rec.human_review_status || rec.review_status || "").toLowerCase();
    let flagClass = "resolve";
    let flagLabel = "Resolve";
    if (flagLow.includes("done") || flagLow.includes("human") || flagLow.includes("complete") || statusLow.includes("human") || statusLow.includes("done") || statusLow.includes("complete") || statusLow === "final") {
      flagClass = "done";
      flagLabel = "Done";
    } else {
      flagClass = "resolve";
      flagLabel = "Resolve";
    }
    tdFlag.innerHTML = `
      <span class="flag-chip chip-${flagClass}">
        <span class="chip-dot"></span>
        ${escapeHtml(flagLabel)}
      </span>
    `;
    tr.appendChild(tdFlag);

    // 3. Sponsor Raw
    const tdRaw = document.createElement("td");
    tdRaw.className = "td-sponsor-raw";
    const rawDisplay = cleanRawString(rec.sponsors_raw) || "--";
    tdRaw.innerHTML = `<span class="sponsor-raw-val font-mono" title="${escapeHtml(rawDisplay)}">${escapeHtml(rawDisplay)}</span>`;
    tr.appendChild(tdRaw);

    // 4. Resolved Sponsor(s) (Unified Multi-Sponsor Resolution Column)
    const tdResolved = document.createElement("td");
    tdResolved.className = "td-resolved-sponsor";
    tdResolved.innerHTML = renderResolvedSponsorsCell(rec);
    tr.appendChild(tdResolved);

    // 5. Industry (Paired with Resolved Sponsors)
    const tdIndustry = document.createElement("td");
    tdIndustry.className = "td-industry";
    tdIndustry.innerHTML = renderIndustryCell(rec);
    tr.appendChild(tdIndustry);

    // 6. Event? (Paired with Resolved Sponsors)
    const tdEvent = document.createElement("td");
    tdEvent.className = "td-event";
    tdEvent.innerHTML = renderEventCell(rec);
    tr.appendChild(tdEvent);

    // 7. Content (View Content ↗ Link)
    const tdContent = document.createElement("td");
    tdContent.className = "td-content";
    if (rec.content_url && rec.content_url !== "#" && rec.content_url.startsWith("http")) {
      tdContent.innerHTML = `
        <a href="${escapeHtml(rec.content_url)}" target="_blank" rel="noopener noreferrer" class="view-content-link" title="Open source content">
          View Content ↗
        </a>
      `;
    } else {
      tdContent.innerHTML = `<span class="val-empty" style="color: #94A3B8;">--</span>`;
    }
    tr.appendChild(tdContent);

    // 8. Actions (Unified: [ Save ] 🗑)
    const tdActions = document.createElement("td");
    tdActions.className = "td-actions";
    tdActions.innerHTML = `
      <div class="action-btn-group">
        <button type="button" class="btn btn-primary btn-xs btn-row-save" data-record-id="${escapeHtml(rec.record_id)}">Save</button>
        <button type="button" class="btn-row-delete" data-record-id="${escapeHtml(rec.record_id)}" title="Delete record from BIM">
          <i data-lucide="trash-2" style="width: 16px; height: 16px;"></i>
        </button>
      </div>
    `;
    tr.appendChild(tdActions);

    // Bind interactive behaviors for this row
    bindResolvedSponsorsCell(tr, rec);
    bindIndustryCell(tr, rec);
    bindEventCell(tr, rec);
    syncSlotHeights(tr);

    // Delete Button listener
    const deleteBtn = tdActions.querySelector(".btn-row-delete");
    if (deleteBtn) {
      deleteBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        openDeleteConfirmModal(rec);
      });
    }

    async function performRowSave(forceConfirmDistinct = false) {
      if (saveBtn.disabled || tr.classList.contains("row-saving")) return;
      const rowKey = getRowKey(rec);

      // 1. Auto-commit any active inline alias inputs across this row before saving
      const activeAliasInputs = tr.querySelectorAll(".inline-alias-input");
      for (const inp of activeAliasInputs) {
        const sIdx = parseInt(inp.dataset.slotIndex, 10) || 0;
        const rawAlias = (inp.value || "").replace(/\s+/g, ' ').trim();
        if (rawAlias) {
          if (isCompoundAliasStr(rawAlias)) {
            showToast("Compound aliases with ';' or '|' are not allowed. Map each sponsor separately.", "error");
            inp.focus();
            return;
          }
          const cur = getResolvedSponsorsForRecord(rec);
          if (cur[sIdx]) {
            if (!Array.isArray(cur[sIdx].dictAliases)) cur[sIdx].dictAliases = [];
            if (!Array.isArray(cur[sIdx].proposedAliases)) cur[sIdx].proposedAliases = [];
            const valNorm = normalizeAliasKey(rawAlias);
            const spNameNorm = normalizeAliasKey(cur[sIdx].name || "");
            const dupInSlot =
              (valNorm && valNorm === spNameNorm) ||
              cur[sIdx].dictAliases.some(x => x.toLowerCase() === rawAlias.toLowerCase() || (valNorm && normalizeAliasKey(x) === valNorm)) ||
              cur[sIdx].proposedAliases.some(x => x.toLowerCase() === rawAlias.toLowerCase() || (valNorm && normalizeAliasKey(x) === valNorm));
            if (!dupInSlot) {
              if (Array.isArray(cur[sIdx].aliasesToRemove)) {
                cur[sIdx].aliasesToRemove = cur[sIdx].aliasesToRemove.filter(x => normalizeAliasKey(x) !== valNorm);
              }
              cur[sIdx].proposedAliases.push(rawAlias);
            }
            syncSlotStagedAliases(cur[sIdx]);
            cur[sIdx].isAddingAlias = false;
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: cur,
              dirty: true
            };
          }
        }
      }

      const currentList = getResolvedSponsorsForRecord(rec);

      // Validate non-empty sponsors and no compound aliases
      const invalidSlot = currentList.find(s => !s.name || !s.name.trim());
      if (invalidSlot) {
        showToast("Please enter or select a valid sponsor name before saving.", "error");
        return;
      }

      const badAliasSlot = currentList.find(s => syncSlotStagedAliases(s).some(isCompoundAliasStr));
      if (badAliasSlot) {
        showToast("Remove compound aliases containing ';' or '|' before saving.", "error");
        return;
      }

      const payload = {
        record_id: rec.record_id,
        review_item_key: rec.review_item_key || null,
        target_sponsor_name: rec.current_match != null ? rec.current_match : "",
        sponsors_list: currentList.map(s => {
          const isNewSp = !!s.isNew || !s.sponsorId;
          const resolvedEvt = isNewSp
            ? (typeof s.is_event === "boolean" ? s.is_event : false)
            : ((typeof s.is_event === "boolean") ? s.is_event : null);
          const parentsArr = Array.isArray(s.parentsList) ? s.parentsList : [];
          const pIds = parentsArr.map(p => p.sponsor_id).filter(Boolean);
          return {
            sponsor_id: s.sponsorId || null,
            sponsor_name: s.name.trim(),
            industry: (s.industry || rec.current_industry || "Unclassified").trim(),
            aliases: syncSlotStagedAliases(s).filter(a => !isCompoundAliasStr(a)),
            aliases_to_remove: s.aliasesToRemove || [],
            is_event: resolvedEvt,
            is_new: isNewSp,
            parent_sponsor_id: pIds[0] || s.parentSponsorId || null,
            parent_ids: pIds,
            parents: parentsArr.map(p => ({
              parent_sponsor_id: p.sponsor_id,
              relationship_type: p.relationship_type || (resolvedEvt ? "ORGANISED_BY" : "OWNED_BY")
            })),
            clear_parent: Boolean(s.parentCleared || (s.hadParentsInitially && pIds.length === 0)),
            confirm_is_event: isNewSp ? true : !!s.confirmIsEvent,
            confirm_distinct: !!(forceConfirmDistinct || s.confirmDistinct)
          };
        }),
        add_alias: true,
        raw_text: rec.sponsors_raw,
        human_review_status: "Final"
      };

      saveBtn.disabled = true;
      saveBtn.innerHTML = `<span class="spinner-sm"></span> Saving...`;
      tr.classList.add("row-saving");

      try {
        const res = await fetch("/api/review/save-resolution", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });

        if (res.status === 409) {
          const dupData = await res.json().catch(() => ({}));
          const topDup = (dupData.duplicates || [])[0];
          saveBtn.disabled = false;
          saveBtn.textContent = "Save";
          tr.classList.remove("row-saving");
          const msgElem = document.getElementById("confirm-modal-message");
          const proceedBtn = document.getElementById("btn-proceed-confirm");
          if (confirmModal && msgElem && proceedBtn && topDup) {
            msgElem.textContent = `${dupData.detail || "Possible duplicate sponsor found."} Closest match: "${topDup.true_name}" (${topDup.primary_industry || "Unclassified"}, ${topDup.match_type || "Similar"} ${topDup.similarity_score || ""}%). Create a separate sponsor anyway?`;
            confirmModal.style.display = "flex";
            proceedBtn.onclick = async () => {
              confirmModal.style.display = "none";
              await performRowSave(true);
            };
          } else {
            showToast(dupData.detail || "Possible duplicate sponsor detected.", "error");
          }
          return;
        }

        if (res.ok) {
          const resData = await res.json().catch(() => ({}));
          console.log("[ROW_SAVE] Success response:", resData);

          delete pendingReviewEdits[rowKey];
          const autoCnt = Number(resData.auto_resolved_count || 0);
          showToast(
            autoCnt > 0
              ? `Review saved! Auto-resolved ${autoCnt} matching record${autoCnt > 1 ? "s" : ""}.`
              : `Review saved!`,
            "success"
          );
          const savedPayloadSponsors = Array.isArray(resData.resolved_sponsors) && resData.resolved_sponsors.length > 0
            ? resData.resolved_sponsors
            : payload.sponsors_list;
          syncCompatibleVisibleRowsAfterSave(savedPayloadSponsors, rowKey);

          try {
            const currentFilterStatus = (filterStatusSelect ? filterStatusSelect.value : (currentStatus || "Outstanding")).trim();
            const autoIds = new Set(Array.isArray(resData.auto_resolved_record_ids) ? resData.auto_resolved_record_ids : []);

            if (currentFilterStatus === "Outstanding" || currentFilterStatus === "") {
              tr.style.transition = "all 0.3s ease";
              tr.style.opacity = "0";
              tr.style.transform = "translateX(20px)";
              setTimeout(async () => {
                tr.remove();
                if (autoIds.size > 0) {
                  reviewTableBody.querySelectorAll("tr.table-row-item").forEach(otherRow => {
                    if (autoIds.has(otherRow.dataset.recordId)) {
                      otherRow.remove();
                    }
                  });
                }
                const visibleRows = reviewTableBody.querySelectorAll("tr.table-row-item");
                visibleRows.forEach((r, i) => {
                  const tdSeq = r.querySelector(".td-seq");
                  if (tdSeq) tdSeq.textContent = (currentPage - 1) * currentLimit + i + 1;
                });
                if (autoIds.size > 0) {
                  await fetchReviewQueue();
                } else {
                  await backfillQueueRow();
                }
              }, 300);
            } else {
              saveBtn.disabled = false;
              saveBtn.innerHTML = `✓ Saved`;
              saveBtn.classList.remove("btn-primary");
              saveBtn.classList.add("btn-success");
              tr.classList.remove("row-saving");
              setTimeout(() => {
                saveBtn.textContent = "Save";
                saveBtn.classList.remove("btn-success");
                saveBtn.classList.add("btn-primary");
              }, 2000);
            }

            fetchReviewSummary();
            fetchReviewCharts();
          } catch (domErr) {
            console.error("[ROW_SAVE] Error in post-save DOM update:", domErr);
            tr.classList.remove("row-saving");
            saveBtn.disabled = false;
            saveBtn.textContent = "Save";
          }
        } else {
          const errData = await res.json().catch(() => ({}));
          const errMsg = errData.detail || "Server error while saving review";
          showToast(`Save failed: ${errMsg}. Staged edits preserved.`, "error");
          saveBtn.disabled = false;
          saveBtn.textContent = "Save";
          tr.classList.remove("row-saving");
        }
      } catch (err) {
        console.error("Save error:", err);
        showToast("Network or server error while saving. Staged edits preserved.", "error");
        saveBtn.disabled = false;
        saveBtn.textContent = "Save";
        tr.classList.remove("row-saving");
      }
    }

    // Save Button listener
    const saveBtn = tdActions.querySelector(".btn-row-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await performRowSave(false);
      });
    }

    return tr;
  }

  // Backfill Next Matching Queue Record Without Full Page Reload
  async function backfillQueueRow() {
    try {
      const res = await fetch("/api/review/queue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          page: currentPage,
          limit: currentLimit,
          search: currentSearch,
          review_flag: currentReviewFlag,
          industry: currentIndustry,
          status: currentStatus
        })
      });

      if (!res.ok) return;
      const data = await res.json();

      if (queueHeaderCount) {
        queueHeaderCount.textContent = (data.outstanding_count || 0).toLocaleString();
      }

      // Update pagination info & controls
      renderPagination(data);

      // If total records is 0, render empty state
      if (!data.records || data.records.length === 0) {
        if (currentPage > 1) {
          currentPage = Math.max(1, data.total_pages || 1);
          fetchReviewQueue();
        } else {
          renderEmptyState();
        }
        return;
      }

      // Register all fetched records
      data.records.forEach(r => {
        const k = getRowKey(r);
        if (r && k) currentRecordsMap[k] = r;
      });

      // Check which records need to be appended to maintain page size (currentLimit)
      const existingKeys = new Set();
      reviewTableBody.querySelectorAll("tr.table-row-item").forEach(r => {
        const k = r.dataset.rowKey || r.dataset.recordId;
        if (k) existingKeys.add(k);
      });

      const currentVisibleCount = existingKeys.size;
      if (currentVisibleCount < currentLimit) {
        const toAppend = data.records.filter(r => !existingKeys.has(getRowKey(r)));
        const slotsNeeded = currentLimit - currentVisibleCount;
        const recordsToAppend = toAppend.slice(0, slotsNeeded);

        recordsToAppend.forEach((newRec, i) => {
          const rowIdx = currentVisibleCount + i;
          const newTr = createQueueTableRow(newRec, rowIdx);
          newTr.style.opacity = "0";
          newTr.style.transition = "opacity 0.3s ease";
          reviewTableBody.appendChild(newTr);
          setTimeout(() => {
            newTr.style.opacity = "1";
          }, 50);
        });

        if (window.lucide) lucide.createIcons();
      }

      // Renumber all visible rows
      const visibleRows = reviewTableBody.querySelectorAll("tr.table-row-item");
      visibleRows.forEach((r, idx) => {
        const tdSeq = r.querySelector(".td-seq");
        if (tdSeq) tdSeq.textContent = (currentPage - 1) * currentLimit + idx + 1;
      });

    } catch (err) {
      console.error("[BACKFILL] Error during backfill:", err);
    }
  }

  let globalSearchSeqCounter = 0;

  // Helper for Combobox Autocomplete Dropdown with Viewport-Aware Portaled Popover Positioning
  async function triggerSponsorSearch(queryStr, menuElem = null, rec = null, slotIndex = 0, inputElem = null, slotRowElem = null) {
    if (!inputElem && menuElem && menuElem.previousElementSibling) {
      inputElem = menuElem.previousElementSibling.querySelector(".sponsor-combobox-input");
    }
    if (!inputElem) return;

    const seqId = ++globalSearchSeqCounter;
    const tr = slotRowElem ? slotRowElem.closest("tr") : (inputElem ? inputElem.closest("tr") : null);

    // Close previous active styles if switching inputs
    if (activePopoverContext && activePopoverContext.slotRow && activePopoverContext.slotRow !== slotRowElem) {
      activePopoverContext.slotRow.classList.remove("active-combobox");
      if (activePopoverContext.tr) activePopoverContext.tr.classList.remove("row-active-combobox");
    }

    if (slotRowElem) slotRowElem.classList.add("active-combobox");
    if (tr) tr.classList.add("row-active-combobox");

    activePopoverContext = {
      input: inputElem,
      rec: rec,
      slotIndex: slotIndex,
      slotRow: slotRowElem,
      tr: tr
    };

    const popover = getOrCreateSponsorPopover();
    popover.innerHTML = `
      <div class="combobox-loading p-2 text-sm text-slate-500 flex items-center gap-2" style="padding: 10px 14px; font-size: 13px; color: #64748B; display: flex; align-items: center; gap: 8px;">
        <span class="spinner-xs"></span> Searching dictionary...
      </div>
    `;
    popover.style.display = "block";
    updateSponsorPopoverPosition();

    try {
      const res = await fetch(`/api/review/sponsors/search?q=${encodeURIComponent(queryStr || "")}`);
      if (seqId !== globalSearchSeqCounter || activePopoverContext?.input !== inputElem) return;

      if (!res.ok) {
        closeSponsorPopover();
        return;
      }

      const matches = await res.json();
      if (seqId !== globalSearchSeqCounter || activePopoverContext?.input !== inputElem) return;

      let menuHtml = "";
      if (matches && matches.length > 0) {
        matches.forEach(m => {
          const indLabel = m.primary_industry ? `<span class="combobox-item-ind">(${escapeHtml(m.primary_industry)})</span>` : "";
          const matchBadge = m.match_type
            ? `<span class="combobox-match-badge match-${escapeHtml(m.match_type.toLowerCase().replace(/[^a-z0-9]+/g, '-'))}">${escapeHtml(m.match_type === 'Fuzzy' && m.match_score ? `Fuzzy ${Math.round(m.match_score)}%` : m.match_type)}</span>`
            : "";
          let subtitleHtml = "";
          if (m.matched_alias) {
            subtitleHtml = `<span class="combobox-matched-alias" style="display: block; font-size: 11px; color: #64748B; margin-top: 2px;">Matched alias: ${escapeHtml(m.matched_alias)}</span>`;
          } else if (m.aliases) {
            subtitleHtml = `<span class="combobox-matched-alias" style="display: block; font-size: 11px; color: #64748B; margin-top: 2px;">Aliases: ${escapeHtml(m.aliases)}</span>`;
          }
          let rawAliasesArr = [];
          if (Array.isArray(m.aliases_list)) {
            rawAliasesArr = m.aliases_list;
          } else if (typeof m.aliases === "string" && m.aliases.trim()) {
            rawAliasesArr = m.aliases.split("|").map(s => s.trim()).filter(Boolean);
          }
          const rawAliasesJson = JSON.stringify(rawAliasesArr);

          const rawParentsJson = JSON.stringify(Array.isArray(m.parents) ? m.parents : []);
          menuHtml += `
            <div class="combobox-item" data-sponsor-id="${escapeHtml(m.sponsor_id || '')}" 
                 data-sponsor-name="${escapeHtml(m.true_name)}" 
                 data-industry="${escapeHtml(m.primary_industry || '')}"
                 data-is-event="${m.is_event === true ? 'true' : (m.is_event === false ? 'false' : '')}"
                 data-parent-sponsor-id="${escapeHtml(m.parent_sponsor_id || m.subsumed_under_id || '')}"
                 data-parent-sponsor-name="${escapeHtml(m.parent_sponsor_name || '')}"
                 data-parents="${escapeHtml(rawParentsJson)}"
                 data-aliases="${escapeHtml(rawAliasesJson)}">
              <div class="combobox-item-title">${escapeHtml(m.true_name)} ${indLabel} ${matchBadge}</div>
              ${subtitleHtml}
            </div>
          `;
        });
      }
      const cleanQ = (queryStr || "").trim();
      const hasExactHit = (matches || []).some(m => m.match_type === "Exact" || m.match_type === "Alias");
      if (cleanQ.length >= 2 && !hasExactHit) {
        menuHtml += `
          <div class="combobox-create-item" data-new-name="${escapeHtml(cleanQ)}">
            <span class="combobox-create-plus">+</span> Create new sponsor: <strong>${escapeHtml(cleanQ)}</strong>
          </div>
        `;
      } else if (!menuHtml) {
        menuHtml = `
          <div class="combobox-empty-panel">
            <div class="combobox-empty-title">No dictionary matches</div>
            <div class="combobox-empty-desc">Type sponsor name (min 2 chars) to create on Save.</div>
          </div>
        `;
      }

      popover.innerHTML = menuHtml;
      popover.style.display = "block";
      updateSponsorPopoverPosition();

      const createNewOpt = popover.querySelector(".combobox-create-item");
      if (createNewOpt) {
        createNewOpt.addEventListener("click", (e) => {
          e.stopPropagation();
          const newName = createNewOpt.dataset.newName || cleanQ;
          closeSponsorPopover();
          if (!rec) return;
          const rowKey = getRowKey(rec);
          const currentList = getResolvedSponsorsForRecord(rec);
          const prevSlot = currentList[slotIndex] || {};
          const newNameNorm = normalizeAliasKey(newName);
          const seenNorm = new Set();
          if (newNameNorm) seenNorm.add(newNameNorm);
          const keptProposed = [];
          (prevSlot.proposedAliases || []).forEach(a => {
            if (a && typeof a === "string") {
              const aClean = a.replace(/\s+/g, " ").trim();
              const aNorm = normalizeAliasKey(aClean);
              if (aClean && !isCompoundAliasStr(aClean) && (!aNorm || !seenNorm.has(aNorm))) {
                if (aNorm) seenNorm.add(aNorm);
                keptProposed.push(aClean);
              }
            }
          });
          const newSlot = {
            ...prevSlot,
            type: "new",
            sponsorId: null,
            name: newName,
            industry: (prevSlot.industry && prevSlot.industry !== "Unclassified")
              ? prevSlot.industry
              : (rec.current_industry || "Unclassified"),
            is_event: false,
            isNullOrigin: false,
            confirmIsEvent: true,
            confirmDistinct: false,
            dictAliases: [],
            proposedAliases: keptProposed,
            aliasesToRemove: [],
            stagedAliases: [],
            isAddingAlias: false,
            parentSponsorId: null,
            parentSponsorName: "",
            parentCleared: false,
            isAddingHierarchy: false,
            isNew: true
          };
          syncSlotStagedAliases(newSlot);
          currentList[slotIndex] = newSlot;
          pendingReviewEdits[rowKey] = { resolvedSponsors: currentList, dirty: true };
          updateRowResolutionCells(rowKey);
        });
      }

      // Item selection listener inside popover
      const items = popover.querySelectorAll(".combobox-item");
      items.forEach(item => {
        item.addEventListener("click", (e) => {
          e.stopPropagation();
          const spName = item.dataset.sponsorName;
          const spInd = item.dataset.industry;
          const spId = item.dataset.sponsorId;
          const spParentId = item.dataset.parentSponsorId || null;
          const spParentName = item.dataset.parentSponsorName || "";
          let spParentsArr = [];
          try {
            spParentsArr = JSON.parse(item.dataset.parents || "[]");
          } catch (err) {
            spParentsArr = [];
          }
          if ((!Array.isArray(spParentsArr) || spParentsArr.length === 0) && spParentId) {
            spParentsArr = [{ sponsor_id: spParentId, true_name: spParentName || spParentId }];
          }
          const rawEvtAttr = item.dataset.isEvent;
          const spIsEvent = rawEvtAttr === "true" ? true : (rawEvtAttr === "false" ? false : null);
          let spAliases = [];
          try {
            spAliases = JSON.parse(item.dataset.aliases || "[]");
          } catch(err) {
            spAliases = [];
          }

          closeSponsorPopover();

          if (!rec) return;
          const rowKey = getRowKey(rec);
          const currentList = getResolvedSponsorsForRecord(rec);
          const prevSlot = currentList[slotIndex] || {};
          const prevSpId = prevSlot.sponsorId || null;

          // Keep dictionary alias removals only if re-selecting the exact same sponsor entity
          const keptRemovals = (prevSpId && spId && prevSpId === spId && Array.isArray(prevSlot.aliasesToRemove))
            ? [...prevSlot.aliasesToRemove]
            : [];
          const removedNorms = new Set(keptRemovals.map(x => normalizeAliasKey(x)).filter(Boolean));

          const newDictAliases = [];
          const newProposedAliases = [];
          const seenNorm = new Set();
          const spNameNorm = normalizeAliasKey(spName || "");
          if (spNameNorm) seenNorm.add(spNameNorm);

          (spAliases || []).forEach(a => {
            if (a && typeof a === "string") {
              const aClean = a.replace(/\s+/g, " ").trim();
              const aNorm = normalizeAliasKey(aClean);
              if (
                aClean &&
                !isCompoundAliasStr(aClean) &&
                (!aNorm || (!seenNorm.has(aNorm) && !removedNorms.has(aNorm)))
              ) {
                if (aNorm) seenNorm.add(aNorm);
                newDictAliases.push(aClean);
              }
            }
          });

          // Carry ONLY manually-proposed/slot-proposed aliases (never leak previous sponsor's dict aliases)
          (prevSlot.proposedAliases || []).forEach(a => {
            if (a && typeof a === "string") {
              const aClean = a.replace(/\s+/g, " ").trim();
              const aNorm = normalizeAliasKey(aClean);
              if (
                aClean &&
                !isCompoundAliasStr(aClean) &&
                (!aNorm || (!seenNorm.has(aNorm) && !removedNorms.has(aNorm)))
              ) {
                if (aNorm) seenNorm.add(aNorm);
                newProposedAliases.push(aClean);
              }
            }
          });

          // Auto-suggest raw string only if single-slot, not compound/noisy, and never dismissed
          if (!prevSlot.rawAutoDismissed && currentList.length === 1) {
            const rawStr = cleanRawString(rec.sponsors_raw);
            if (isAutoSuggestSafeAlias(rawStr, spName, seenNorm)) {
              const rClean = rawStr.replace(/\s+/g, " ").trim();
              const rNorm = normalizeAliasKey(rClean);
              if (rNorm && !removedNorms.has(rNorm)) {
                seenNorm.add(rNorm);
                newProposedAliases.push(rClean);
              }
            }
          }

          const newSlot = {
            type: "existing",
            sponsorId: spId || null,
            name: spName,
            industry: spInd || prevSlot.industry || rec.current_industry || "Unclassified",
            is_event: spIsEvent,
            isNullOrigin: spIsEvent === null,
            confirmIsEvent: false,
            confirmDistinct: false,
            dictAliases: newDictAliases,
            proposedAliases: newProposedAliases,
            rawAutoDismissed: Boolean(prevSlot.rawAutoDismissed),
            aliasesToRemove: keptRemovals,
            stagedAliases: [],
            isAddingAlias: false,
            parentsList: spParentsArr,
            parentSponsorId: spParentsArr[0]?.sponsor_id || spParentId,
            parentSponsorName: spParentsArr[0]?.true_name || spParentName,
            hadParentsInitially: spParentsArr.length > 0,
            parentCleared: false,
            isAddingHierarchy: false,
            isNew: false
          };
          syncSlotStagedAliases(newSlot);
          currentList[slotIndex] = newSlot;

          pendingReviewEdits[rowKey] = {
            resolvedSponsors: currentList,
            dirty: true
          };

          updateRowResolutionCells(rowKey);
        });
      });
    } catch (err) {
      if (seqId === globalSearchSeqCounter && activePopoverContext?.input === inputElem) {
        console.error("Error searching sponsors:", err);
        closeSponsorPopover();
      }
    }
  }

  // Hierarchy Parent Picker Search (existing dictionary sponsors only; excludes self, never creates new sponsor)
  async function triggerHierarchySearch(queryStr, rec = null, slotIndex = 0, inputElem = null, slotRowElem = null) {
    if (!inputElem) return;

    const seqId = ++globalSearchSeqCounter;
    const tr = slotRowElem ? slotRowElem.closest("tr") : inputElem.closest("tr");

    if (activePopoverContext && activePopoverContext.slotRow && activePopoverContext.slotRow !== slotRowElem) {
      activePopoverContext.slotRow.classList.remove("active-combobox");
      if (activePopoverContext.tr) activePopoverContext.tr.classList.remove("row-active-combobox");
    }

    if (slotRowElem) slotRowElem.classList.add("active-combobox");
    if (tr) tr.classList.add("row-active-combobox");

    activePopoverContext = {
      input: inputElem,
      rec: rec,
      slotIndex: slotIndex,
      slotRow: slotRowElem,
      tr: tr,
      mode: "hierarchy"
    };

    const popover = getOrCreateSponsorPopover();
    popover.innerHTML = `
      <div class="combobox-loading p-2 text-sm text-slate-500 flex items-center gap-2" style="padding: 10px 14px; font-size: 13px; color: #64748B; display: flex; align-items: center; gap: 8px;">
        <span class="spinner-xs"></span> Searching dictionary parent sponsors...
      </div>
    `;
    popover.style.display = "block";
    updateSponsorPopoverPosition();

    try {
      const res = await fetch(`/api/review/sponsors/search?q=${encodeURIComponent(queryStr || "")}`);
      if (seqId !== globalSearchSeqCounter || activePopoverContext?.input !== inputElem) return;

      if (!res.ok) {
        closeSponsorPopover();
        return;
      }

      const matches = await res.json();
      if (seqId !== globalSearchSeqCounter || activePopoverContext?.input !== inputElem) return;

      const currentSlots = rec ? getResolvedSponsorsForRecord(rec) : [];
      const childSlot = currentSlots[slotIndex] || {};
      const childSpId = childSlot.sponsorId || "";
      const childNameNorm = normalizeAliasKey(childSlot.name || "");

      let menuHtml = "";
      if (matches && matches.length > 0) {
        matches.forEach(m => {
          const isSelf = (childSpId && m.sponsor_id === childSpId) ||
                         (!childSpId && childNameNorm && normalizeAliasKey(m.true_name || "") === childNameNorm);
          const indLabel = m.primary_industry ? `<span class="combobox-item-ind">(${escapeHtml(m.primary_industry)})</span>` : "";
          const selfBadge = isSelf
            ? `<span class="combobox-match-badge match-alias">Self (invalid)</span>`
            : `<span class="combobox-match-badge match-exact">${escapeHtml(m.sponsor_id || "Dict")}</span>`;
          let subtitleHtml = "";
          if (m.matched_alias) {
            subtitleHtml = `<span class="combobox-matched-alias" style="display: block; font-size: 11px; color: #64748B; margin-top: 2px;">Matched alias: ${escapeHtml(m.matched_alias)}</span>`;
          } else if (m.aliases) {
            subtitleHtml = `<span class="combobox-matched-alias" style="display: block; font-size: 11px; color: #64748B; margin-top: 2px;">Aliases: ${escapeHtml(m.aliases)}</span>`;
          }
          menuHtml += `
            <div class="combobox-item ${isSelf ? 'bim-popover-item-disabled' : ''}"
                 data-is-self="${isSelf ? 'true' : 'false'}"
                 data-parent-id="${escapeHtml(m.sponsor_id || '')}"
                 data-parent-name="${escapeHtml(m.true_name || '')}">
              <div class="combobox-item-title">${escapeHtml(m.true_name)} ${indLabel} ${selfBadge}</div>
              ${subtitleHtml}
            </div>
          `;
        });
      }

      if (!menuHtml) {
        menuHtml = `
          <div class="combobox-empty-panel">
            <div class="combobox-empty-title">No existing dictionary sponsors found</div>
            <div class="combobox-empty-desc">Hierarchy parents must already exist in the sponsor dictionary.</div>
          </div>
        `;
      }

      popover.innerHTML = menuHtml;
      popover.style.display = "block";
      updateSponsorPopoverPosition();

      popover.querySelectorAll(".combobox-item").forEach(item => {
        if (item.dataset.isSelf === "true") return;
        item.addEventListener("click", (e) => {
          e.stopPropagation();
          const pId = item.dataset.parentId || "";
          const pName = item.dataset.parentName || "";
          closeSponsorPopover();
          if (!rec || !pId) return;
          const rowKey = getRowKey(rec);
          const list = getResolvedSponsorsForRecord(rec);
          const slot = list[slotIndex];
          if (slot) {
            const curParents = Array.isArray(slot.parentsList) ? [...slot.parentsList] : [];
            if (!curParents.some(p => p.sponsor_id === pId)) {
              curParents.push({
                sponsor_id: pId,
                true_name: pName || pId,
                relationship_type: slot.is_event ? "ORGANISED_BY" : "OWNED_BY"
              });
            }
            slot.parentsList = curParents;
            slot.parentSponsorId = curParents[0]?.sponsor_id || pId;
            slot.parentSponsorName = curParents[0]?.true_name || pName;
            slot.parentCleared = false;
            slot.isAddingHierarchy = false;
            pendingReviewEdits[rowKey] = {
              resolvedSponsors: list,
              dirty: true
            };
            updateRowResolutionCells(rowKey);
          }
        });
      });
    } catch (err) {
      if (seqId === globalSearchSeqCounter && activePopoverContext?.input === inputElem) {
        console.error("Error searching hierarchy sponsors:", err);
        closeSponsorPopover();
      }
    }
  }

  // DELETE BIM RECORD MODAL
  const deleteModal = document.getElementById("delete-confirm-modal");
  const btnCloseDelete = document.getElementById("btn-close-delete-modal");
  const btnCancelDelete = document.getElementById("btn-cancel-delete-modal");
  const btnConfirmDelete = document.getElementById("btn-confirm-delete-modal");
  let currentDeleteRecord = null;

  function openDeleteConfirmModal(rec) {
    currentDeleteRecord = rec;
    const defaultRadio = document.querySelector('input[name="delete_reason"][value="No sponsor identifiable"]');
    if (defaultRadio) defaultRadio.checked = true;
    if (deleteModal) deleteModal.style.display = "flex";
    if (window.lucide) lucide.createIcons();
  }

  function closeDeleteConfirmModal() {
    if (deleteModal) deleteModal.style.display = "none";
    currentDeleteRecord = null;
  }

  if (btnCloseDelete) btnCloseDelete.onclick = closeDeleteConfirmModal;
  if (btnCancelDelete) btnCancelDelete.onclick = closeDeleteConfirmModal;

  if (btnConfirmDelete) {
    btnConfirmDelete.onclick = async () => {
      if (!currentDeleteRecord || btnConfirmDelete.disabled) return;
      const checkedRadio = document.querySelector('input[name="delete_reason"]:checked');
      const reasonVal = checkedRadio ? checkedRadio.value : "No sponsor identifiable";

      btnConfirmDelete.disabled = true;
      btnConfirmDelete.innerHTML = `<span class="spinner-sm"></span> Deleting...`;

      try {
        const delRes = await fetch("/api/review/delete-record", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            record_id: currentDeleteRecord.record_id,
            reason: reasonVal,
            reviewer: "Sponsor Reviewer"
          })
        });

        if (delRes.ok) {
          showToast("Record removed from BIM and tombstoned successfully.", "success");
          closeDeleteConfirmModal();
          const matchingRows = reviewTableBody.querySelectorAll(`tr[data-record-id="${currentDeleteRecord.record_id}"]`);
          if (matchingRows && matchingRows.length > 0) {
            matchingRows.forEach(r => {
              r.style.transition = "all 0.3s ease";
              r.style.opacity = "0";
              r.style.transform = "translateX(20px)";
            });
            setTimeout(async () => {
              matchingRows.forEach(r => {
                if (r.dataset.rowKey) delete pendingReviewEdits[r.dataset.rowKey];
                r.remove();
              });
              const visibleRows = reviewTableBody.querySelectorAll("tr.table-row-item");
              visibleRows.forEach((r, i) => {
                const tdSeq = r.querySelector(".td-seq");
                if (tdSeq) tdSeq.textContent = (currentPage - 1) * currentLimit + i + 1;
              });
              await backfillQueueRow();
            }, 300);
          } else {
            fetchReviewQueue();
          }
          fetchReviewSummary();
          fetchReviewCharts();
        } else {
          const errData = await delRes.json();
          showToast(`Delete failed: ${errData.detail || "Server error"}`, "error");
        }
      } catch (err) {
        console.error("Delete error:", err);
        showToast("Error deleting record from BIM.", "error");
      } finally {
        btnConfirmDelete.disabled = false;
        btnConfirmDelete.textContent = "Delete Record";
      }
    };
  }

  function renderPagination(data) {
    const total = data.total_count || 0;
    const limit = data.limit || 10;
    const page = data.page || 1;
    const totalPages = data.total_pages || 1;

    const start = total === 0 ? 0 : (page - 1) * limit + 1;
    const end = Math.min(total, page * limit);

    paginationInfo.textContent = `Showing ${start} to ${end} of ${total.toLocaleString()} reviews`;

    paginationControls.innerHTML = "";

    // Prev
    const btnPrev = document.createElement("button");
    btnPrev.className = `page-btn ${page === 1 ? 'disabled' : ''}`;
    btnPrev.innerHTML = `&lt;`;
    btnPrev.disabled = page === 1;
    btnPrev.onclick = () => { if (currentPage > 1) { currentPage--; fetchReviewQueue(); } };
    paginationControls.appendChild(btnPrev);

    // Dynamic Page Buttons
    let pagesToDisplay = [];
    if (totalPages <= 5) {
      for (let i = 1; i <= totalPages; i++) pagesToDisplay.push(i);
    } else {
      pagesToDisplay = [1, 2, 3, '...', totalPages];
      if (page > 3 && page < totalPages - 2) {
        pagesToDisplay = [1, '...', page, '...', totalPages];
      }
    }

    pagesToDisplay.forEach(p => {
      if (p === '...') {
        const span = document.createElement("span");
        span.className = "page-ellipsis";
        span.textContent = "...";
        paginationControls.appendChild(span);
      } else {
        const btn = document.createElement("button");
        btn.className = `page-btn ${p === page ? 'active' : ''}`;
        btn.textContent = p;
        btn.onclick = () => { currentPage = p; fetchReviewQueue(); };
        paginationControls.appendChild(btn);
      }
    });

    // Next
    const btnNext = document.createElement("button");
    btnNext.className = `page-btn ${page === totalPages ? 'disabled' : ''}`;
    btnNext.innerHTML = `&gt;`;
    btnNext.disabled = page === totalPages || totalPages === 0;
    btnNext.onclick = () => { if (currentPage < totalPages) { currentPage++; fetchReviewQueue(); } };
    paginationControls.appendChild(btnNext);
  }

  // 5. EVENT LISTENERS SETUP
  function setupEventListeners() {
    // Search with debounce & page reset
    let searchDebounce = null;
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        clearTimeout(searchDebounce);
        searchDebounce = setTimeout(() => {
          currentSearch = e.target.value;
          currentPage = 1; // Always reset to page 1 on filter change
          fetchReviewQueue();
        }, 300);
      });
    }

    let suppressFilterSync = false;
    if (filterFlagSelect) {
      filterFlagSelect.addEventListener("change", (e) => {
        if (suppressFilterSync) return;
        currentReviewFlag = e.target.value;
        // Selecting "Done" while Status defaults to "Outstanding" would intersect Done with Pending (0 rows);
        // auto-switch Status to "Completed" (Human Reviewed) so Done items appear immediately.
        if ((currentReviewFlag === "Done" || currentReviewFlag === "Completed") && currentStatus === "Outstanding" && filterStatusSelect) {
          currentStatus = "Completed";
          filterStatusSelect.value = "Completed";
          if (window.BimDropdown) BimDropdown.sync("filter-status");
          suppressFilterSync = true;
          filterStatusSelect.dispatchEvent(new Event("change"));
          suppressFilterSync = false;
        } else if (currentReviewFlag === "Resolve" && (currentStatus === "Completed" || currentStatus === "Done" || currentStatus === "Final") && filterStatusSelect) {
          // Selecting "Resolve" while Status is "Completed" would intersect with Completed (0 rows);
          // auto-switch Status to "Outstanding" so pending items show up immediately.
          currentStatus = "Outstanding";
          filterStatusSelect.value = "Outstanding";
          if (window.BimDropdown) BimDropdown.sync("filter-status");
          suppressFilterSync = true;
          filterStatusSelect.dispatchEvent(new Event("change"));
          suppressFilterSync = false;
        }
        currentPage = 1; // Always reset to page 1 on filter change
        fetchReviewQueue();
      });
    }

    if (filterIndustrySelect) {
      filterIndustrySelect.addEventListener("change", (e) => {
        currentIndustry = e.target.value;
        currentPage = 1; // Always reset to page 1 on filter change
        fetchReviewQueue();
      });
    }

    if (filterStatusSelect) {
      filterStatusSelect.addEventListener("change", (e) => {
        if (suppressFilterSync) return;
        currentStatus = e.target.value;
        if ((currentStatus === "Outstanding" || currentStatus === "Pending") && (currentReviewFlag === "Done" || currentReviewFlag === "Completed") && filterFlagSelect) {
          currentReviewFlag = "All";
          filterFlagSelect.value = "All";
          if (window.BimDropdown) BimDropdown.sync("filter-review-flag");
          suppressFilterSync = true;
          filterFlagSelect.dispatchEvent(new Event("change"));
          suppressFilterSync = false;
        } else if ((currentStatus === "Completed" || currentStatus === "Done" || currentStatus === "Final") && currentReviewFlag === "Resolve" && filterFlagSelect) {
          currentReviewFlag = "All";
          filterFlagSelect.value = "All";
          if (window.BimDropdown) BimDropdown.sync("filter-review-flag");
          suppressFilterSync = true;
          filterFlagSelect.dispatchEvent(new Event("change"));
          suppressFilterSync = false;
        }
        currentPage = 1; // Always reset to page 1 on filter change
        fetchReviewQueue();
      });
    }

    if (rowsPerPageSelect) {
      rowsPerPageSelect.addEventListener("change", (e) => {
        currentLimit = parseInt(e.target.value);
        currentPage = 1; // Always reset to page 1 on filter change
        fetchReviewQueue();
      });
    }

    // Confirm Modal Close & Cancel Buttons + Backdrop Click
    const btnCloseConfirm = document.getElementById("btn-close-confirm");
    const btnCancelConfirm = document.getElementById("btn-cancel-confirm");
    if (btnCloseConfirm) btnCloseConfirm.onclick = closeConfirmModal;
    if (btnCancelConfirm) btnCancelConfirm.onclick = closeConfirmModal;
    if (confirmModal) {
      confirmModal.addEventListener("click", (e) => {
        if (e.target === confirmModal) closeConfirmModal();
      });
    }

    // Viewport-aware sponsor popover global listeners
    // Continuous reposition on window resize and any parent scroll container (capture phase)
    window.addEventListener("scroll", (e) => {
      const popover = document.getElementById("bim-sponsor-search-popover");
      if (popover && (e.target === popover || (popover.contains && popover.contains(e.target)))) {
        // User is scrolling inside the popover dropdown list itself -> do not reposition or touch styles
        return;
      }
      updateSponsorPopoverPosition();
    }, true);
    window.addEventListener("resize", updateSponsorPopoverPosition);

    // Click outside to dismiss popover
    document.addEventListener("mousedown", (e) => {
      const popover = document.getElementById("bim-sponsor-search-popover");
      if (!popover || popover.style.display === "none") return;
      if (activePopoverContext && activePopoverContext.input && (activePopoverContext.input === e.target || activePopoverContext.input.contains(e.target))) {
        return;
      }
      if (popover.contains(e.target)) {
        return;
      }
      closeSponsorPopover();
    });

    // Escape key to dismiss popover
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeSponsorPopover();
      }
    });
  }

  function closeConfirmModal() {
    if (confirmModal) confirmModal.style.display = "none";
  }
});
