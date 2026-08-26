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
  let currentModalRecord = null;
  let pendingActionPayload = null;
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
  const kpiCheck = document.getElementById("kpi-rev-check");
  const kpiCheckDelta = document.getElementById("kpi-rev-check-delta") || document.getElementById("kpi-rev-check-sub");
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

  // Modals
  const detailModal = document.getElementById("detail-modal");
  const actionModal = document.getElementById("action-modal");
  const confirmModal = document.getElementById("confirm-modal");

  // Initialize Icons
  if (window.lucide) {
    lucide.createIcons();
  }

  // Initialize Application
  initDashboard();

  async function initDashboard() {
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
        const checkObj = data.needs_check || data.check || {};
        const compObj = data.completed || {};

        const leftVal = (typeof leftObj.count === 'number') ? leftObj.count : (typeof data.left_to_review === 'number' ? data.left_to_review : 0);
        const resVal = (typeof resObj.count === 'number') ? resObj.count : ((typeof data.resolve === 'number') ? data.resolve : 0);
        const checkVal = (typeof checkObj.count === 'number') ? checkObj.count : ((typeof data.needs_check === 'number') ? data.needs_check : 0);
        const compVal = (typeof compObj.count === 'number') ? compObj.count : ((typeof data.completed === 'number') ? data.completed : 0);

        if (kpiLeft) kpiLeft.textContent = leftVal.toLocaleString();
        if (kpiResolve) kpiResolve.textContent = resVal.toLocaleString();
        if (kpiCheck) kpiCheck.textContent = checkVal.toLocaleString();
        if (kpiCompleted) kpiCompleted.textContent = compVal.toLocaleString();

        // 1. Left to Review: Coloured highlight badge (Orange for increase)
        renderHighlightKpiDelta(kpiLeftDelta, leftObj);

        // 2, 3, 4: Simple neutral grey text (no pills, no arrows)
        renderNeutralKpiSubtext(kpiResolveDelta, resObj, "0% of left to review");
        renderNeutralKpiSubtext(kpiCheckDelta, checkObj, "0% of left to review");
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
    gradient.addColorStop(0, 'rgba(255, 90, 0, 0.25)');
    gradient.addColorStop(1, 'rgba(255, 90, 0, 0.0)');

    weeklyChart = new Chart(ctx, {
      type: 'line',
      data: {
        labels: labels,
        datasets: [{
          label: 'Reviews',
          data: values,
          borderColor: '#FF5A00',
          backgroundColor: gradient,
          borderWidth: 2.5,
          pointBackgroundColor: '#FF5A00',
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
          backgroundColor: ['#1E293B', '#FF5A00'],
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
            if (r && r.record_id) currentRecordsMap[r.record_id] = r;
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

  function getResolvedSponsorsForRecord(rec) {
    const recId = rec.record_id;
    const pending = pendingReviewEdits[recId];
    if (pending && Array.isArray(pending.resolvedSponsors) && pending.resolvedSponsors.length > 0) {
      return JSON.parse(JSON.stringify(pending.resolvedSponsors));
    }

    const rawStr = cleanRawString(rec.sponsors_raw);

    if (rec.resolved_sponsors && Array.isArray(rec.resolved_sponsors) && rec.resolved_sponsors.length > 0) {
      return rec.resolved_sponsors.map(s => {
        const spName = (s.sponsor_name || "").trim();
        const initialStagedAliases = [];
        const seenLower = new Set();
        if (spName) seenLower.add(spName.toLowerCase());

        if (Array.isArray(s.aliases) && s.aliases.length > 0) {
          s.aliases.forEach(a => {
            if (a && typeof a === "string") {
              const aClean = a.replace(/\s+/g, " ").trim();
              const aLow = aClean.toLowerCase();
              if (aClean && !seenLower.has(aLow)) {
                seenLower.add(aLow);
                initialStagedAliases.push(aClean);
              }
            }
          });
        }
        if (rawStr && !seenLower.has(rawStr.toLowerCase())) {
          seenLower.add(rawStr.toLowerCase());
          initialStagedAliases.push(rawStr);
        }
        return {
          type: "existing",
          sponsorId: s.sponsor_id || null,
          name: spName,
          industry: s.industry || rec.current_industry || "Unclassified",
          stagedAliases: initialStagedAliases,
          isAddingAlias: false,
          isNew: false
        };
      });
    }

    const fallbackName = (rec.current_match || rec.predicted_sponsor || "").trim();
    const initialStagedAliases = [];
    const seenFallbackLower = new Set();
    if (fallbackName) seenFallbackLower.add(fallbackName.toLowerCase());
    if (rawStr && !seenFallbackLower.has(rawStr.toLowerCase())) {
      initialStagedAliases.push(rawStr);
    }

    return [{
      type: fallbackName ? "existing" : "empty",
      sponsorId: null,
      name: fallbackName,
      industry: rec.current_industry || "Unclassified",
      stagedAliases: initialStagedAliases,
      isAddingAlias: false,
      isNew: false
    }];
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
    sponsorSlots.forEach((sSlot, idx) => {
      const iSlot = industrySlots[idx];
      if (iSlot) {
        sSlot.style.minHeight = "";
        iSlot.style.minHeight = "";
        const maxH = Math.max(sSlot.offsetHeight, iSlot.offsetHeight);
        if (maxH > 0) {
          sSlot.style.minHeight = `${maxH}px`;
          iSlot.style.minHeight = `${maxH}px`;
        }
      }
    });
  }

  function renderAliasLineHtml(spItem, rec, slotIndex) {
    if (!spItem || !spItem.name || !spItem.name.trim()) return "";
    const stagedAliases = spItem.stagedAliases || [];
    const isAdding = !!spItem.isAddingAlias;

    let chipsHtml = "";
    if (stagedAliases.length > 0) {
      chipsHtml = stagedAliases.map((a, aIdx) => `
        <span class="row-alias-pill" title="${escapeHtml(a)}">
          <span class="row-alias-text">${escapeHtml(a)}</span>
          <button type="button" class="btn-row-alias-remove" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" data-alias-index="${aIdx}" title="Remove alias">&times;</button>
        </span>
      `).join("");
    }

    let addControlHtml = "";
    if (isAdding) {
      addControlHtml = `
        <div class="inline-add-alias-box" onclick="event.stopPropagation();">
          <input type="text" class="inline-alias-input" placeholder="Type alias..." data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" />
          <button type="button" class="btn-inline-alias-confirm" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Add alias">+</button>
          <button type="button" class="btn-inline-alias-cancel" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Cancel">&times;</button>
        </div>
      `;
    } else {
      addControlHtml = `
        <button type="button" class="btn-show-add-alias" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${slotIndex}" title="Add another alias for this sponsor">+ Add Alias</button>
      `;
    }

    return `
      <div class="row-alias-line" onclick="event.stopPropagation();">
        <div class="row-alias-chips-container">
          ${chipsHtml}
          ${addControlHtml}
        </div>
      </div>
    `;
  }

  function renderResolvedSponsorsCell(rec) {
    const resolvedList = getResolvedSponsorsForRecord(rec);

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
      <div class="resolved-sponsors-cell" data-record-id="${escapeHtml(rec.record_id)}">
        <div class="sponsor-slots-list">${slotsHtml}</div>
      </div>
    `;
  }

  function renderIndustryCell(rec) {
    const resolvedList = getResolvedSponsorsForRecord(rec);

    const slotsHtml = resolvedList.map((sp, idx) => {
      const hasAliases = (sp.stagedAliases && sp.stagedAliases.length > 0) || !!sp.isAddingAlias;
      const aliasSpacerHtml = (hasAliases && sp.name && sp.name.trim()) ? `<div class="alias-spacer"></div>` : '';
      const selectedInd = sp.industry || rec.current_industry || "Unclassified";
      const selectId = `ind-select-${escapeHtml(rec.record_id)}-${idx}`;

      return `
        <div class="industry-slot-row" data-slot-index="${idx}">
          <select class="row-select row-industry-select" id="${selectId}" data-record-id="${escapeHtml(rec.record_id)}" data-slot-index="${idx}">
            ${buildIndustryOptions(selectedInd)}
          </select>
          ${aliasSpacerHtml}
        </div>
      `;
    }).join("");

    return `
      <div class="resolved-industries-cell" data-record-id="${escapeHtml(rec.record_id)}">
        <div class="industry-slots-list">${slotsHtml}</div>
      </div>
    `;
  }

  function bindIndustryCell(tr, rec) {
    const indSelects = tr.querySelectorAll(".row-industry-select");
    const notesInput = tr.querySelector(".row-notes-input");

    indSelects.forEach(select => {
      const slotIndex = parseInt(select.dataset.slotIndex, 10) || 0;
      select.onchange = (e) => {
        const newInd = e.target.value;
        const currentList = getResolvedSponsorsForRecord(rec);
        if (currentList[slotIndex]) {
          currentList[slotIndex].industry = newInd;
          pendingReviewEdits[rec.record_id] = {
            resolvedSponsors: currentList,
            notes: notesInput ? notesInput.value : (rec.notes || ""),
            dirty: true
          };
        }
      };

      if (window.BimDropdown) {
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

    const slotRows = cellWrapper.querySelectorAll(".sponsor-slot-row");
    const notesInput = tr.querySelector(".row-notes-input");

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

      // Bind inline alias remove button
      removeAliasBtns.forEach(btn => {
        btn.onclick = (e) => {
          e.preventDefault();
          e.stopPropagation();
          const aIdx = parseInt(btn.dataset.aliasIndex, 10);
          const currentList = getResolvedSponsorsForRecord(rec);
          if (currentList[slotIndex] && Array.isArray(currentList[slotIndex].stagedAliases)) {
            const removed = currentList[slotIndex].stagedAliases.splice(aIdx, 1)[0];
            if (removed) {
              if (!Array.isArray(currentList[slotIndex].aliasesToRemove)) {
                currentList[slotIndex].aliasesToRemove = [];
              }
              currentList[slotIndex].aliasesToRemove.push(removed);
            }
            pendingReviewEdits[rec.record_id] = {
              resolvedSponsors: currentList,
              notes: notesInput ? notesInput.value : (rec.notes || ""),
              dirty: true
            };
            updateRowResolutionCells(rec.record_id);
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
            pendingReviewEdits[rec.record_id] = {
              resolvedSponsors: currentList,
              notes: notesInput ? notesInput.value : (rec.notes || ""),
              dirty: true
            };
            updateRowResolutionCells(rec.record_id, false, slotIndex);
          }
        };
      }

      // Inline alias add handlers
      const commitInlineAlias = () => {
        if (!inlineAliasInp) return;
        const rawVal = inlineAliasInp.value.replace(/\s+/g, ' ').trim();
        const currentList = getResolvedSponsorsForRecord(rec);
        if (currentList[slotIndex]) {
          if (!Array.isArray(currentList[slotIndex].stagedAliases)) {
            currentList[slotIndex].stagedAliases = [];
          }
          if (rawVal) {
            const lowerVal = rawVal.toLowerCase();
            const spNameLower = (currentList[slotIndex].name || "").trim().toLowerCase();
            if (lowerVal !== spNameLower && !currentList[slotIndex].stagedAliases.some(x => x.toLowerCase() === lowerVal)) {
              currentList[slotIndex].stagedAliases.push(rawVal);
            }
          }
          currentList[slotIndex].isAddingAlias = false;
          pendingReviewEdits[rec.record_id] = {
            resolvedSponsors: currentList,
            notes: notesInput ? notesInput.value : (rec.notes || ""),
            dirty: true
          };
          updateRowResolutionCells(rec.record_id);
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
            pendingReviewEdits[rec.record_id] = {
              resolvedSponsors: currentList,
              notes: notesInput ? notesInput.value : (rec.notes || ""),
              dirty: true
            };
            updateRowResolutionCells(rec.record_id);
          }
        };
      }

      if (inlineAliasInp) {
        inlineAliasInp.addEventListener("blur", (e) => {
          setTimeout(() => {
            const val = inlineAliasInp ? inlineAliasInp.value.trim() : "";
            if (val) {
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
              pendingReviewEdits[rec.record_id] = {
                resolvedSponsors: currentList,
                notes: notesInput ? notesInput.value : (rec.notes || ""),
                dirty: true
              };
              updateRowResolutionCells(rec.record_id);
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
            stagedAliases: [],
            isAddingAlias: false,
            isNew: false
          });
          pendingReviewEdits[rec.record_id] = {
            resolvedSponsors: currentList,
            notes: notesInput ? notesInput.value : (rec.notes || ""),
            dirty: true
          };
          updateRowResolutionCells(rec.record_id, true);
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
          if (currentList[slotIndex]) {
            currentList[slotIndex].name = val;
            pendingReviewEdits[rec.record_id] = {
              resolvedSponsors: currentList,
              notes: notesInput ? notesInput.value : (rec.notes || ""),
              dirty: true
            };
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

          pendingReviewEdits[rec.record_id] = {
            resolvedSponsors: currentList,
            notes: notesInput ? notesInput.value : (rec.notes || ""),
            dirty: true
          };

          updateRowResolutionCells(rec.record_id);
        };
      }
    });
  }

  function updateRowResolutionCells(recordId, focusLast = false, focusSlotAlias = -1) {
    const tr = document.querySelector(`tr[data-record-id="${recordId}"]`);
    if (!tr) return;
    const rec = currentRecordsMap[recordId] || { record_id: recordId };
    const tdResolved = tr.querySelector(".td-resolved-sponsor");
    const tdIndustry = tr.querySelector(".td-industry");

    if (tdResolved) {
      tdResolved.innerHTML = renderResolvedSponsorsCell(rec);
    }
    if (tdIndustry) {
      tdIndustry.innerHTML = renderIndustryCell(rec);
    }

    bindResolvedSponsorsCell(tr, rec);
    bindIndustryCell(tr, rec);
    syncSlotHeights(tr);

    if (focusSlotAlias >= 0) {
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

    // 1. # (Row sequence number)
    const tdSeq = document.createElement("td");
    tdSeq.className = "td-seq";
    const rowNum = (currentPage - 1) * currentLimit + idx + 1;
    tdSeq.textContent = rowNum;
    tr.appendChild(tdSeq);

    // 2. Review Flag (Pill chip)
    const tdFlag = document.createElement("td");
    tdFlag.className = "td-flag";
    const rawFlag = (rec.review_flag || "Needs Check").trim();
    let flagClass = "check";
    let flagLabel = "Needs Check";
    const flagLow = rawFlag.toLowerCase();
    if (flagLow.includes("resolve") || flagLow.includes("critical")) {
      flagClass = "resolve";
      flagLabel = "Resolve";
    } else if (flagLow.includes("check")) {
      flagClass = "check";
      flagLabel = "Needs Check";
    } else if (flagLow.includes("human review") || flagLow.includes("human_review") || flagLow.includes("done") || flagLow.includes("final")) {
      flagClass = "done";
      flagLabel = "Human Review";
    } else if (flagLow.includes("no review") || flagLow.includes("noreview")) {
      flagClass = "noreview";
      flagLabel = "No Review";
    } else {
      flagLabel = rawFlag;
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

    // 6. Content (View Content ↗ Link)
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

    // 7. Notes
    const tdNotes = document.createElement("td");
    tdNotes.className = "td-notes";
    const pendingNote = pendingReviewEdits[rec.record_id] ? pendingReviewEdits[rec.record_id].notes : (rec.notes || "");
    tdNotes.innerHTML = `
      <input type="text" class="row-input row-notes-input" placeholder="Notes..." value="${escapeHtml(pendingNote || '')}">
    `;
    tr.appendChild(tdNotes);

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
    syncSlotHeights(tr);

    // Notes change listener
    const notesInput = tdNotes.querySelector(".row-notes-input");
    if (notesInput) {
      notesInput.addEventListener("input", (e) => {
        const currentList = getResolvedSponsorsForRecord(rec);
        pendingReviewEdits[rec.record_id] = {
          resolvedSponsors: currentList,
          notes: e.target.value,
          dirty: true
        };
      });
    }

    // Delete Button listener
    const deleteBtn = tdActions.querySelector(".btn-row-delete");
    if (deleteBtn) {
      deleteBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        openDeleteConfirmModal(rec);
      });
    }

    // Save Button listener
    const saveBtn = tdActions.querySelector(".btn-row-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", async (e) => {
        e.stopPropagation();

        // 1. Auto-commit any active inline alias inputs across this row before saving
        const activeAliasInputs = tr.querySelectorAll(".inline-alias-input");
        activeAliasInputs.forEach(inp => {
          const sIdx = parseInt(inp.dataset.slotIndex, 10) || 0;
          const rawAlias = (inp.value || "").replace(/\s+/g, ' ').trim();
          if (rawAlias) {
            const cur = getResolvedSponsorsForRecord(rec);
            if (cur[sIdx]) {
              if (!Array.isArray(cur[sIdx].stagedAliases)) cur[sIdx].stagedAliases = [];
              const low = rawAlias.toLowerCase();
              const spNameLow = (cur[sIdx].name || "").trim().toLowerCase();
              if (low !== spNameLow && !cur[sIdx].stagedAliases.some(x => x.toLowerCase() === low)) {
                cur[sIdx].stagedAliases.push(rawAlias);
              }
              cur[sIdx].isAddingAlias = false;
              pendingReviewEdits[rec.record_id] = {
                resolvedSponsors: cur,
                notes: notesInput ? notesInput.value : (rec.notes || ""),
                dirty: true
              };
            }
          }
        });

        const currentList = getResolvedSponsorsForRecord(rec);

        // Validate non-empty sponsors
        const invalidSlot = currentList.find(s => !s.name || !s.name.trim());
        if (invalidSlot) {
          showToast("Please enter or select a valid sponsor name before saving.", "error");
          return;
        }

        const notesVal = notesInput ? notesInput.value.trim() : "";

        const payload = {
          record_id: rec.record_id,
          sponsors_list: currentList.map(s => ({
            sponsor_name: s.name.trim(),
            industry: (s.industry || rec.current_industry || "Unclassified").trim(),
            aliases: s.stagedAliases || [],
            aliases_to_remove: s.aliasesToRemove || [],
            is_new: s.isNew || false
          })),
          add_alias: true,
          raw_text: rec.sponsors_raw,
          notes: notesVal,
          human_review_status: "Final"
        };

        console.log("[ROW_SAVE] Submitting review decision for record:", rec.record_id, payload);

        saveBtn.disabled = true;
        saveBtn.innerHTML = `<span class="spinner-sm"></span> Saving...`;
        tr.classList.add("row-saving");

        try {
          const res = await fetch("/api/review/save-resolution", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
          });

          if (res.ok) {
            const resData = await res.json().catch(() => ({}));
            console.log("[ROW_SAVE] Success response:", resData);

            delete pendingReviewEdits[rec.record_id];

            showToast(`Review saved!`, "success");

            try {
              const currentFilterStatus = (filterStatusSelect ? filterStatusSelect.value : (currentStatus || "Outstanding")).trim();

              if (currentFilterStatus === "Outstanding" || currentFilterStatus === "") {
                // Smoothly remove row locally without full table reload
                tr.style.transition = "all 0.3s ease";
                tr.style.opacity = "0";
                tr.style.transform = "translateX(20px)";
                setTimeout(async () => {
                  tr.remove();
                  // Renumber immediate remaining rows
                  const visibleRows = reviewTableBody.querySelectorAll("tr.table-row-item");
                  visibleRows.forEach((r, i) => {
                    const tdSeq = r.querySelector(".td-seq");
                    if (tdSeq) tdSeq.textContent = (currentPage - 1) * currentLimit + i + 1;
                  });
                  // Smoothly backfill next matching record to keep page full
                  await backfillQueueRow();
                }, 300);
              } else {
                // Keep row visible, show saved badge, update data locally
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

              // Background refresh KPI and charts WITHOUT full queue reload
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
        if (r && r.record_id) currentRecordsMap[r.record_id] = r;
      });

      // Check which records need to be appended to maintain page size (currentLimit)
      const existingIds = new Set();
      reviewTableBody.querySelectorAll("tr.table-row-item").forEach(r => {
        if (r.dataset.recordId) existingIds.add(r.dataset.recordId);
      });

      const currentVisibleCount = existingIds.size;
      if (currentVisibleCount < currentLimit) {
        const toAppend = data.records.filter(r => !existingIds.has(r.record_id));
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
            rawAliasesArr = m.aliases.split(",").map(s => s.trim()).filter(Boolean);
          }
          const rawAliasesJson = JSON.stringify(rawAliasesArr);

          menuHtml += `
            <div class="combobox-item" data-sponsor-id="${escapeHtml(m.sponsor_id || '')}" 
                 data-sponsor-name="${escapeHtml(m.true_name)}" 
                 data-industry="${escapeHtml(m.primary_industry || '')}"
                 data-aliases="${escapeHtml(rawAliasesJson)}">
              <div class="combobox-item-title">${escapeHtml(m.true_name)} ${indLabel}</div>
              ${subtitleHtml}
            </div>
          `;
        });
      } else {
        menuHtml += `
          <div class="combobox-empty-panel">
            <div class="combobox-empty-title">No dictionary matches</div>
            <div class="combobox-empty-desc">Type sponsor name to create on Save.</div>
          </div>
        `;
      }

      popover.innerHTML = menuHtml;
      popover.style.display = "block";
      updateSponsorPopoverPosition();

      // Item selection listener inside popover
      const items = popover.querySelectorAll(".combobox-item");
      items.forEach(item => {
        item.addEventListener("click", (e) => {
          e.stopPropagation();
          const spName = item.dataset.sponsorName;
          const spInd = item.dataset.industry;
          const spId = item.dataset.sponsorId;
          let spAliases = [];
          try {
            spAliases = JSON.parse(item.dataset.aliases || "[]");
          } catch(err) {
            spAliases = [];
          }

          closeSponsorPopover();

          if (!rec) return;

          const currentList = getResolvedSponsorsForRecord(rec);
          const existingStaged = (currentList[slotIndex] && Array.isArray(currentList[slotIndex].stagedAliases))
            ? currentList[slotIndex].stagedAliases
            : [];

          // Merge existing aliases from dictionary with existing staged aliases in this slot
          const mergedAliases = [];
          const seenLower = new Set();
          const spNameLow = (spName || "").trim().toLowerCase();
          seenLower.add(spNameLow);

          // 1. Add dictionary aliases
          (spAliases || []).forEach(a => {
            if (a && typeof a === "string") {
              const aClean = a.replace(/\s+/g, " ").trim();
              const aLow = aClean.toLowerCase();
              if (aClean && !seenLower.has(aLow)) {
                seenLower.add(aLow);
                mergedAliases.push(aClean);
              }
            }
          });

          // 2. Add previously staged aliases that the reviewer had added
          existingStaged.forEach(a => {
            if (a && typeof a === "string") {
              const aClean = a.replace(/\s+/g, " ").trim();
              const aLow = aClean.toLowerCase();
              if (aClean && !seenLower.has(aLow)) {
                seenLower.add(aLow);
                mergedAliases.push(aClean);
              }
            }
          });

          currentList[slotIndex] = {
            type: "existing",
            sponsorId: spId || null,
            name: spName,
            industry: spInd || currentList[slotIndex].industry || rec.current_industry || "Unclassified",
            stagedAliases: mergedAliases,
            isAddingAlias: false,
            isNew: false
          };

          const rowElem = document.querySelector(`tr[data-record-id="${rec.record_id}"]`);
          const notesInput = rowElem ? rowElem.querySelector(".row-notes-input") : null;

          pendingReviewEdits[rec.record_id] = {
            resolvedSponsors: currentList,
            notes: notesInput ? notesInput.value : (rec.notes || ""),
            dirty: true
          };

          updateRowResolutionCells(rec.record_id);
        });
      });
    } catch (err) {
      if (seqId === globalSearchSeqCounter && activePopoverContext?.input === inputElem) {
        console.error("Error searching sponsors:", err);
        closeSponsorPopover();
      }
    }
  }

  // DELETE BIM RECORD MODAL
  const deleteModal = document.getElementById("delete-confirm-modal");
  const btnCloseDelete = document.getElementById("btn-close-delete-modal");
  const btnCancelDelete = document.getElementById("btn-cancel-delete-modal");
  const btnConfirmDelete = document.getElementById("btn-confirm-delete-modal");
  const deleteNotesInput = document.getElementById("delete-record-notes");
  let currentDeleteRecord = null;

  function openDeleteConfirmModal(rec) {
    currentDeleteRecord = rec;
    if (deleteNotesInput) deleteNotesInput.value = "";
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
      if (!currentDeleteRecord) return;
      const checkedRadio = document.querySelector('input[name="delete_reason"]:checked');
      const reasonVal = checkedRadio ? checkedRadio.value : "No sponsor identifiable";
      const notesVal = deleteNotesInput ? deleteNotesInput.value.trim() : "";

      btnConfirmDelete.disabled = true;
      btnConfirmDelete.innerHTML = `<span class="spinner-sm"></span> Deleting...`;

      try {
        const delRes = await fetch("/api/review/delete-record", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            record_id: currentDeleteRecord.record_id,
            reason: reasonVal,
            notes: notesVal,
            reviewer: "Sponsor Reviewer"
          })
        });

        if (delRes.ok) {
          showToast("Record removed from BIM and tombstoned successfully.", "success");
          closeDeleteConfirmModal();
          const tr = reviewTableBody.querySelector(`tr[data-record-id="${currentDeleteRecord.record_id}"]`);
          if (tr) {
            tr.style.transition = "all 0.3s ease";
            tr.style.opacity = "0";
            tr.style.transform = "translateX(20px)";
            setTimeout(async () => {
              tr.remove();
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

    if (filterFlagSelect) {
      filterFlagSelect.addEventListener("change", (e) => {
        currentReviewFlag = e.target.value;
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
        currentStatus = e.target.value;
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

    // Detail Modal Buttons
    const btnCloseDetail = document.getElementById("btn-close-detail");
    const btnCancelDetail = document.getElementById("btn-cancel-detail");

    if (btnCloseDetail) btnCloseDetail.onclick = closeDetailModal;
    if (btnCancelDetail) btnCancelDetail.onclick = closeDetailModal;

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

  // MODAL FUNCTIONS
  function openDetailModal(rec) {
    currentModalRecord = rec;
    document.getElementById("modal-sponsor-raw").textContent = rec.sponsors_raw || "--";
    document.getElementById("modal-predicted-sponsor").textContent = rec.current_match || "--";
    document.getElementById("modal-predicted-industry").textContent = rec.current_industry || "--";
    document.getElementById("modal-confidence").textContent = `${(rec.confidence_score * 100).toFixed(0)}% (${rec.classification_method || 'N/A'})`;
    document.getElementById("modal-publisher-platform").textContent = `${rec.publisher || 'Unknown'} (${rec.source_platform || 'website'})`;
    document.getElementById("modal-record-id").textContent = rec.record_id || "--";
    document.getElementById("modal-content-title").textContent = rec.title || "Untitled Content";
    document.getElementById("modal-content-snippet").textContent = rec.full_text || "No snippet available.";

    const flagChip = document.getElementById("modal-flag-chip");
    if (flagChip) {
      flagChip.textContent = rec.review_flag || "Check";
      flagChip.className = `modal-badge chip-${(rec.review_flag || "check").toLowerCase().replace(" ", "")}`;
    }

    const urlLink = document.getElementById("modal-url-link");
    if (urlLink) {
      if (rec.content_url) {
        urlLink.href = rec.content_url;
        urlLink.style.display = "inline-flex";
      } else {
        urlLink.style.display = "none";
      }
    }

    detailModal.style.display = "flex";
  }

  function closeDetailModal() {
    detailModal.style.display = "none";
    currentModalRecord = null;
  }


  function openActionModal(rec, defaultAction = "Approve Existing Match") {
    currentModalRecord = rec;
    const actionSelect = document.getElementById("action-type-select");
    if (actionSelect) actionSelect.value = defaultAction;
    updateActionFormFields();
    if (actionModal) actionModal.style.display = "flex";
  }

  function closeActionModal() {
    if (actionModal) actionModal.style.display = "none";
    currentModalRecord = null;
  }

  function updateActionFormFields() {
    const actionSelect = document.getElementById("action-type-select");
    if (!actionSelect) return;
    const act = actionSelect.value;
    const grpSponsor = document.getElementById("group-correct-sponsor");
    const grpIndustry = document.getElementById("group-correct-industry");

    if (act === "Approve Existing Match" || act === "Not a Sponsor" || act === "Needs Further Review") {
      if (grpSponsor) grpSponsor.style.display = "none";
      if (grpIndustry) grpIndustry.style.display = "none";
    } else if (act === "Change Sponsor" || act === "Add as Alias") {
      if (grpSponsor) grpSponsor.style.display = "block";
      if (grpIndustry) grpIndustry.style.display = "none";
    } else if (act === "Change Industry") {
      if (grpSponsor) grpSponsor.style.display = "none";
      if (grpIndustry) grpIndustry.style.display = "block";
    } else {
      if (grpSponsor) grpSponsor.style.display = "block";
      if (grpIndustry) grpIndustry.style.display = "block";
    }
  }

  async function submitActionForm() {
    if (!currentModalRecord) return;
    const actionSelect = document.getElementById("action-type-select");
    const act = actionSelect ? actionSelect.value : "Approve Existing Match";

    const payload = {
      record_id: currentModalRecord.record_id,
      action: act,
      correct_sponsor: document.getElementById("input-correct-sponsor")?.value || null,
      correct_industry: document.getElementById("select-correct-industry")?.value || null,
      notes: document.getElementById("input-review-notes")?.value || null
    };

    closeActionModal();

    try {
      const res = await fetch("/api/review/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        showToast("Review action completed successfully!", "success");
        await Promise.all([
          fetchReviewSummary(),
          fetchReviewCharts(),
          fetchReviewQueue()
        ]);
      } else {
        const errData = await res.json();
        showToast(`Action failed: ${errData.detail || "Error"}`, "error");
      }
    } catch (e) {
      console.error("Action error:", e);
      showToast("Action failed due to network error.", "error");
    }
  }

  function closeConfirmModal() {
    if (confirmModal) confirmModal.style.display = "none";
    pendingActionPayload = null;
  }

  async function executePendingAction() {
    if (!pendingActionPayload) return;
    closeConfirmModal();
  }
});
