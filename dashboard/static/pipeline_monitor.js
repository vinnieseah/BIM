/**
 * BIM Pipeline Monitor — Airflow DAG + Search & Curate controller.
 */
(function () {
  "use strict";

  const C = window.BIMMonitorComponents;
  const esc = C.esc;

  let monitorData = null;
  let activeTab = "graph";
  let selectedRunId = null;
  let selectedNode = { kind: "stage", id: null }; // For Graph tab ("stage" | "source")
  let gridSelectedRunId = null;
  let gridSelectedStageId = null; // null => Run-level summary inspected via column header
  let hasExplicitStageSelection = false;
  let sourceGroupExpanded = false;
  let hasExplicitGroupToggle = false;
  let showSourcesDrawer = false;
  let inspectorCollapsed = false;
  let gridInspectorCollapsed = false;
  let gridWorkflowFilter = "ingestion";
  let costBreakdownView = "sources";
  let wideDrawerState = null;
  const charts = {};

  function byId(id) {
    return document.getElementById(id);
  }

  function destroyChart(key) {
    if (charts[key]) {
      charts[key].destroy();
      charts[key] = null;
    }
  }

  function fmtCount(val) {
    return val === null || val === undefined ? "—" : String(val);
  }

  function formatExecLabel(etype) {
    const map = {
      scheduled: "Scheduled Weekly",
      manual_backfill: "Weekly Collection",
      huginn_backfill_recovery: "Huginn Recovery",
      manual_classifier: "Classifier Only",
      remediation: "Remediation",
      preflight_only: "Preflight Only",
      dry_run: "Dry Run",
      verification: "Verification",
    };
    return map[etype] || String(etype || "Unknown").replace(/_/g, " ");
  }

  function getActiveRun() {
    if (!monitorData || !Array.isArray(monitorData.runs)) return null;
    return (
      monitorData.runs.find((r) => r.pipeline_run_id === selectedRunId) ||
      monitorData.runs.find((r) => r.pipeline_run_id === (monitorData.overview && monitorData.overview.selected_run_id)) ||
      monitorData.runs[0] ||
      null
    );
  }

  function isLatestOperationalView(run) {
    const ov = (monitorData && monitorData.overview) || {};
    if (!run || !ov.latest_run_id) return true;
    return run.pipeline_run_id === ov.latest_run_id;
  }

  function getActiveStages(run) {
    if (monitorData && Array.isArray(monitorData.stages) && monitorData.stages.length) {
      const ovRunId = monitorData.overview && monitorData.overview.selected_run_id;
      if (!run || !ovRunId || run.pipeline_run_id === ovRunId) {
        return monitorData.stages;
      }
    }
    if (run && Array.isArray(run.stages) && run.stages.length) return run.stages;
    return (monitorData && monitorData.stages) || [];
  }

  function getActiveSources(run) {
    if (run && Array.isArray(run.sources) && run.sources.length) return run.sources;
    return (monitorData && monitorData.sources) || [];
  }

  function getActionableIssues() {
    const all = (monitorData && monitorData.issues) || [];
    return all.filter((i) => i && i.actionable !== false && i.severity !== "info");
  }

  async function fetchLogsApi(params) {
    const qs = new URLSearchParams();
    if (params.run_id) qs.set("run_id", params.run_id);
    if (params.stage) qs.set("stage", params.stage);
    if (params.severity) qs.set("severity", params.severity);
    if (params.workflow_execution_id) qs.set("workflow_execution_id", params.workflow_execution_id);
    if (params.started_at) qs.set("started_at", params.started_at);
    if (params.completed_at) qs.set("completed_at", params.completed_at);
    const resp = await fetch(`/api/monitor/logs?${qs.toString()}`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return await resp.json();
  }

  function resolveGraphStageId(stageId, run, stages) {
    if (stageId === "review_routing" && isLatestOperationalView(run)) {
      const rr = (stages || []).find((s) => s.stage_id === "review_routing");
      const m = (rr && rr.metrics) || {};
      if (m.live_backlog_warning && String(m.execution_status || "").toUpperCase() !== "FAIL") {
        return "review_queue_live";
      }
    }
    return stageId;
  }

  function renderWideLogEntries(entries, subtitle, note) {
    const list = Array.isArray(entries) ? entries : [];
    if (byId("pm-wide-log-sub")) {
      byId("pm-wide-log-sub").textContent = `${list.length} entries${subtitle ? ` · ${subtitle}` : ""}`;
    }
    const bodyEl = byId("pm-wide-log-body");
    if (!bodyEl) return;
    if (!list.length) {
      bodyEl.innerHTML = `<div class="pm-empty-state">${esc(note || "No matching Cloud Logging entries found in this window.")}</div>`;
      return;
    }
    const noteHtml = note ? `<p class="pm-inspector-summary" style="margin-bottom:10px;">${esc(note)}</p>` : "";
    bodyEl.innerHTML = `${noteHtml}<div class="pm-log-list">${C.formatLogEntriesHtml(list)}</div>`;
  }

  function openWideLogDrawer({ title, subtitle, scopeLabel, consoleUrl, entries, note, filterContext, fetchLogsFn }) {
    const modal = byId("pm-wide-log-modal");
    if (!modal) return;
    wideDrawerState = {
      title: title || "Execution Logs",
      subtitle: subtitle || "",
      scopeLabel: scopeLabel || "",
      consoleUrl: consoleUrl || "",
      note: note || "",
      filterContext: filterContext || null,
      fetchLogsFn: fetchLogsFn || fetchLogsApi,
    };

    if (byId("pm-wide-log-title")) byId("pm-wide-log-title").textContent = wideDrawerState.title;

    const scopeEl = byId("pm-wide-log-scope");
    if (scopeEl) {
      if (wideDrawerState.scopeLabel) {
        scopeEl.textContent = wideDrawerState.scopeLabel;
        scopeEl.style.display = "inline-flex";
      } else {
        scopeEl.style.display = "none";
      }
    }

    const sevEl = byId("pm-wide-log-severity");
    if (sevEl) {
      if (wideDrawerState.filterContext) {
        sevEl.value = String(wideDrawerState.filterContext.severity || "ALL").toUpperCase();
        sevEl.style.display = "inline-block";
      } else {
        sevEl.style.display = "none";
      }
    }

    const cLink = byId("pm-wide-log-console");
    if (cLink) {
      if (consoleUrl) {
        cLink.href = consoleUrl;
        cLink.style.display = "inline-flex";
      } else {
        cLink.style.display = "none";
      }
    }

    renderWideLogEntries(entries, subtitle, note);
    modal.classList.remove("is-hidden");
    C.refreshIcons();
  }

  function closeWideLogDrawer() {
    const modal = byId("pm-wide-log-modal");
    if (modal) modal.classList.add("is-hidden");
  }

  function switchTab(tabName) {
    activeTab = tabName;
    document.querySelectorAll(".pm-tab-btn").forEach((btn) => {
      const isMatch = btn.getAttribute("data-tab") === tabName;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-selected", isMatch ? "true" : "false");
    });
    document.querySelectorAll(".pm-tab-panel").forEach((panel) => {
      panel.classList.toggle("active", panel.id === `pm-panel-${tabName}`);
    });
    const runSel = byId("pm-run-select");
    if (runSel) runSel.style.display = tabName === "graph" ? "" : "none";

    renderActiveIssuesStrip();
    if (tabName === "grid") renderRunGridTab();
    if (tabName === "costs") renderCostsTab();
    if (tabName === "graph") renderGraphTab();
  }

  function setInspectorVisible(visible, shouldRefit) {
    inspectorCollapsed = !visible;
    const ws = byId("pm-graph-workspace");
    const showBtn = byId("pm-show-inspector-btn");
    if (ws) ws.classList.toggle("is-inspector-hidden", inspectorCollapsed);
    if (showBtn) showBtn.style.display = inspectorCollapsed ? "inline-flex" : "none";
    if (shouldRefit && activeTab === "graph" && monitorData) {
      window.requestAnimationFrame(() => renderGraphTab());
    }
  }

  function setGridInspectorVisible(visible) {
    gridInspectorCollapsed = !visible;
    const gl = byId("pm-grid-layout");
    const showBtn = byId("pm-grid-show-inspector");
    if (gl) gl.classList.toggle("is-inspector-hidden", gridInspectorCollapsed);
    if (showBtn) showBtn.style.display = gridInspectorCollapsed ? "inline-flex" : "none";
  }

  async function renderTopHeaderBadge() {
    try {
      const res = await fetch("/api/review/summary");
      if (res.ok) {
        const data = await res.json();
        const cnt = data.left_to_review?.count ?? data.total_pending ?? 0;
        const navBadge = byId("pm-nav-review-badge");
        if (navBadge) navBadge.textContent = String(cnt);
        return;
      }
    } catch (_) {}
    const ov = (monitorData && monitorData.overview) || {};
    const navBadge = byId("pm-nav-review-badge");
    if (navBadge) navBadge.textContent = String(ov.pending_review_count ?? 0);
  }

  function populateRunSelector() {
    const sel = byId("pm-run-select");
    if (!sel || !monitorData) return;
    const allRuns = monitorData.runs || [];
    const currentId = selectedRunId || (monitorData.overview && monitorData.overview.selected_run_id) || "";
    const selectorRuns = allRuns.filter((r) => r.show_in_selector !== false || r.pipeline_run_id === currentId);
    if (!selectorRuns.length) {
      sel.innerHTML = `<option value="">No executions available</option>`;
      return;
    }
    sel.innerHTML = selectorRuns
      .map((r) => {
        const rid = r.pipeline_run_id || "";
        const label = r.dropdown_label || `${C.formatCompactSgt(r.started_at_sgt)} · ${r.execution_label || formatExecLabel(r.execution_type)}`;
        return `<option value="${esc(rid)}" ${rid === currentId ? "selected" : ""}>${esc(label)}</option>`;
      })
      .join("");
  }

  function renderCompactStatusHeader() {
    const ov = (monitorData && monitorData.overview) || {};
    const inlineEl = byId("ov-health-inline");
    const labelEl = byId("ov-health-label");
    const lineEl = byId("ov-latest-line");

    const h = (ov.overall_health || "Unknown").toUpperCase();
    let displayHealth = "Unknown";
    let cls = "";
    if (h === "HEALTHY" || h === "PASS") {
      displayHealth = "Healthy";
      cls = "is-pass";
    } else if (h === "DEGRADED" || h === "WARN" || h === "WARNING") {
      displayHealth = "Needs Attention";
      cls = "is-warn";
    } else if (h === "CRITICAL" || h === "FAIL" || h === "FAILED") {
      displayHealth = "Failed";
      cls = "is-fail";
    }
    if (inlineEl) inlineEl.className = `pm-health-inline ${cls}`.trim();
    if (labelEl) labelEl.textContent = displayHealth;

    const activeRun = getActiveRun();
    if (lineEl) {
      if (activeRun) {
        const winLabel = activeRun.compact_window_label || ov.selected_run_window_compact || activeRun.window_sgt || "";
        const started = C.formatCompactSgt(activeRun.started_at_sgt);
        lineEl.textContent = winLabel
          ? `Collection window: ${winLabel} · Run ${started}`
          : `Executed ${started}`;
      } else {
        lineEl.textContent = ov.latest_run_started_sgt ? `Latest weekly: ${C.formatCompactSgt(ov.latest_run_started_sgt)}` : "No execution telemetry";
      }
    }
  }

  function renderActiveIssuesStrip() {
    const bar = byId("pm-issues-bar");
    if (!bar) return;
    if (activeTab !== "graph") {
      bar.style.display = "none";
      return;
    }
    const issues = getActionableIssues();
    if (!issues.length) {
      bar.style.display = "none";
      bar.innerHTML = "";
      return;
    }
    bar.style.display = "flex";
    bar.innerHTML = issues
      .map((iss) => {
        const isCrit = iss.severity === "critical";
        const labelMap = {
          review_routing: "Review Queue exceeds threshold",
          source_scrapers: iss.source ? `${iss.source} scraper issue` : "Source scraper alert",
          huginn_discovery: "Huginn Discovery issue",
          classifier: "Classifier issue",
          bigquery_ingestion: "BigQuery ingestion failure",
          apify_preflight: "Apify preflight failure",
          trigger: "Schedule missed",
          dashboard_availability: "Dashboard serving issue",
        };
        const chipTitle = iss.source ? labelMap.source_scrapers : (labelMap[iss.stage_id] || iss.category || iss.stage_name);
        return `
          <button type="button" class="pm-issue-chip ${isCrit ? "is-critical" : ""}" data-issue-stage="${esc(iss.stage_id)}" data-issue-source="${esc(iss.source || "")}">
            <span class="pm-issue-dot"></span>
            <span>${esc(chipTitle)}</span>
            <span class="pm-issue-chip-arrow">Inspect →</span>
          </button>
        `;
      })
      .join("");

    bar.querySelectorAll("[data-issue-stage]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sid = btn.getAttribute("data-issue-stage");
        const srcName = btn.getAttribute("data-issue-source");
        if (srcName) {
          sourceGroupExpanded = true;
          hasExplicitGroupToggle = true;
          selectedNode = { kind: "source", id: srcName };
        } else {
          const run = getActiveRun();
          selectedNode = { kind: "stage", id: resolveGraphStageId(sid, run, getActiveStages(run)) };
        }
        hasExplicitStageSelection = true;
        setInspectorVisible(true);
        renderGraphTab();
      });
    });
  }

  function sortSourcesProblematicFirst(sources) {
    function rank(s) {
      const st = String(s.status || "").toUpperCase();
      if (st === "FAILED") return 0;
      if (st === "SUCCEEDED_ZERO" && s.baseline_sufficient_history && (s.baseline_median_records || 0) >= 3) return 1;
      const elig = Number(s.eligible_sponsored || 0);
      const med = s.baseline_median_records;
      const dropWarn = st === "SUCCEEDED" && s.baseline_sufficient_history && med >= 4 && elig <= med * 0.5;
      if (dropWarn) return 2;
      if (st === "NOT_RUN") return 3;
      if (s.is_asiaone) return 4;
      if (st === "SUCCEEDED" || st === "SUCCEEDED_ZERO") return 5;
      if (st === "UNAVAILABLE") return 6;
      return 7; // SKIPPED
    }
    return [...sources].sort((a, b) => rank(a) - rank(b));
  }

  function _sourceDisplayState(s) {
    const rawSt = String(s.status || "UNKNOWN").toUpperCase();
    const unmeasured = rawSt === "SKIPPED" || rawSt === "NOT_RUN" || rawSt === "UNAVAILABLE";
    const isFail = rawSt === "FAILED";
    const isZeroWarn = rawSt === "SUCCEEDED_ZERO" && s.baseline_sufficient_history && (s.baseline_median_records || 0) >= 3;
    const isDropWarn = rawSt === "SUCCEEDED" && s.baseline_sufficient_history && s.baseline_median_records >= 4 && Number(s.eligible_sponsored || 0) <= s.baseline_median_records * 0.5;
    let code = "UNKNOWN";
    let label = rawSt;
    if (isFail) {
      code = "FAIL";
      label = "Failed";
    } else if (isZeroWarn) {
      code = "WARN";
      label = "0 Items";
    } else if (isDropWarn) {
      code = "WARN";
      label = "Low Volume";
    } else if (rawSt === "SUCCEEDED") {
      code = "PASS";
      label = "Success";
    } else if (rawSt === "SUCCEEDED_ZERO") {
      code = "PASS";
      label = "0 Eligible";
    } else if (rawSt === "SKIPPED") {
      code = "SKIPPED";
      label = "Not Required";
    } else if (rawSt === "NOT_RUN") {
      code = "NOT_RUN";
      label = "Not Run";
    } else if (rawSt === "UNAVAILABLE") {
      code = "UNAVAILABLE";
      label = "Unavailable";
    }
    return { rawSt, unmeasured, isFail, isZeroWarn, isDropWarn, code, label };
  }

  function renderSourcesDrawer(run) {
    const drawer = byId("pm-sources-drawer");
    const toggleBtn = byId("pm-toggle-sources-drawer");
    if (toggleBtn) {
      toggleBtn.innerHTML = `<i data-lucide="table" style="width:14px;height:14px;"></i><span>${showSourcesDrawer ? "Hide Source Table" : "Source Table"}</span>`;
    }
    if (!drawer) return;
    if (!showSourcesDrawer) {
      drawer.style.display = "none";
      return;
    }
    drawer.style.display = "block";
    const sources = sortSourcesProblematicFirst(getActiveSources(run));

    const newUpdCount = sources.filter((s) => s.new_records !== null && s.new_records !== undefined).length;
    const missSpCount = sources.filter((s) => Number(s.missing_original_sponsors || 0) > 0).length;
    const hasNewUpd = newUpdCount >= 3;
    const hasMissingSp = missSpCount > 0;
    const hasCost = sources.some((s) => s.usage_usd !== null && s.usage_usd !== undefined);

    const thead = byId("pm-sources-thead");
    if (thead) {
      thead.innerHTML = `
        <tr>
          <th>Source</th>
          <th>Type</th>
          <th>Status</th>
          <th>Raw</th>
          <th>Eligible</th>
          <th>Baseline Med</th>
          ${hasNewUpd ? "<th>New / Upd</th>" : ""}
          ${hasMissingSp ? "<th>Missing Sponsor</th>" : ""}
          <th>Duration</th>
          ${hasCost ? "<th>Apify Cost</th>" : ""}
        </tr>
      `;
    }

    const tbody = byId("pm-sources-tbody");
    if (tbody) {
      tbody.innerHTML = sources
        .map((s) => {
          const stInfo = _sourceDisplayState(s);
          const rowCls = stInfo.isFail ? "pm-row-failed" : (stInfo.isZeroWarn || stInfo.isDropWarn ? "pm-row-problem" : (s.is_asiaone ? "pm-row-asiaone" : ""));
          const stBadge = C.statusBadge(stInfo.code, stInfo.label);
          const rawVal = stInfo.unmeasured ? "—" : fmtCount(s.raw_items);
          const eligVal = stInfo.unmeasured ? "—" : fmtCount(s.eligible_sponsored);
          const missVal = stInfo.unmeasured ? "—" : fmtCount(s.missing_original_sponsors);
          return `
            <tr class="${rowCls}">
              <td><strong>${esc(s.publisher)}</strong></td>
              <td style="color:#667085;">${esc(s.source_type)}</td>
              <td>${stBadge}</td>
              <td>${esc(rawVal)}</td>
              <td>${esc(eligVal)}</td>
              <td>${s.baseline_median_records !== null && s.baseline_median_records !== undefined ? esc(s.baseline_median_records) : "—"}</td>
              ${hasNewUpd ? `<td>${s.new_records !== null && s.new_records !== undefined ? `+${esc(s.new_records)} / ${esc(s.updated_records ?? 0)}` : "—"}</td>` : ""}
              ${hasMissingSp ? `<td>${esc(missVal)}</td>` : ""}
              <td>${esc(stInfo.unmeasured ? "—" : C.formatDuration(s.duration_s))}</td>
              ${hasCost ? `<td>${esc(s.usage_usd !== null && s.usage_usd !== undefined ? C.formatUsd(s.usage_usd, 4) : "—")}</td>` : ""}
            </tr>
          `;
        })
        .join("");
    }
  }

  function renderSourceInspector(sourceName, run) {
    const sources = getActiveSources(run);
    const s = sources.find((x) => x.publisher === sourceName) || sources[0];
    if (!s) return;

    const stInfo = _sourceDisplayState(s);

    if (byId("insp-title")) byId("insp-title").textContent = s.publisher;
    if (byId("insp-scope")) byId("insp-scope").textContent = `Source Task · ${s.source_type || "website"}`;
    if (byId("insp-status-badge")) byId("insp-status-badge").innerHTML = C.statusInline(stInfo.code, stInfo.label);

    let summary = `${s.publisher} extracted ${fmtCount(s.eligible_sponsored)} eligible sponsored items (${fmtCount(s.raw_items)} raw).`;
    let problemBox = "";
    if (stInfo.isFail) {
      summary = `${s.publisher} scraper failed during execution.`;
      problemBox = `<div class="pm-diag-note is-fail"><strong>Reason:</strong> ${esc(s.error || "Apify task returned FAILED")}. Check Apify task run &amp; site feed.</div>`;
    } else if (stInfo.rawSt === "SKIPPED") {
      summary = `${s.publisher} was not required for this execution type (${(run && run.execution_type_label) || formatExecLabel(run && run.execution_type)}).`;
    } else if (stInfo.rawSt === "NOT_RUN") {
      summary = `${s.publisher} was expected for this execution but did not run.`;
      problemBox = `<div class="pm-diag-note is-warn">Source task did not record completion in telemetry.</div>`;
    } else if (stInfo.rawSt === "UNAVAILABLE") {
      summary = `${s.publisher} executed, but historical telemetry counts are unavailable.`;
    } else if (stInfo.isZeroWarn) {
      summary = `${s.publisher} returned 0 items against a ${s.baseline_median_records}-item historical median.`;
      problemBox = `<div class="pm-diag-note is-warn">Verify site selectors or feed availability.</div>`;
    } else if (stInfo.rawSt === "SUCCEEDED_ZERO") {
      summary = `${s.publisher} completed normally with 0 eligible sponsored items (${fmtCount(s.raw_items)} raw checked).`;
    } else if (stInfo.isDropWarn) {
      summary = `Volume (${s.eligible_sponsored}) dropped below 50% of baseline median (${s.baseline_median_records}).`;
      problemBox = `<div class="pm-diag-note is-warn">Check feed truncation or date filter.</div>`;
    }

    const kvPrimary = [];
    if (!stInfo.unmeasured) {
      kvPrimary.push(["Eligible Sponsored", fmtCount(s.eligible_sponsored)]);
      kvPrimary.push(["Raw Items", fmtCount(s.raw_items)]);
    }
    if (s.baseline_median_records !== null && s.baseline_median_records !== undefined) {
      kvPrimary.push(["Baseline Median", s.baseline_median_records]);
    }
    const kvSecondary = [];
    if (!stInfo.unmeasured && s.duration_s !== null && s.duration_s !== undefined) {
      kvSecondary.push(["Task Duration", C.formatDuration(s.duration_s)]);
    }
    if (s.usage_usd !== null && s.usage_usd !== undefined) {
      kvSecondary.push(["Apify Spend", C.formatUsd(s.usage_usd, 4)]);
    }

    const bodyEl = byId("insp-body");
    if (bodyEl) {
      const secDisc = kvSecondary.length
        ? `<details class="pm-meta-disclosure"><summary>Timing &amp; Cost</summary><div class="pm-kv-list">${kvSecondary.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}</div></details>`
        : "";
      bodyEl.innerHTML = `
        <div class="pm-inspector-body">
          <div class="pm-inspector-section" style="border-top:none;">
            <p class="pm-inspector-summary">${esc(summary)}</p>
            ${problemBox}
            <div class="pm-inspector-actions">
              <button type="button" class="pm-btn pm-btn-xs" id="insp-back-scrap-btn">← Back to Source Scrapers</button>
            </div>
          </div>
          ${kvPrimary.length || kvSecondary.length ? `
          <div class="pm-inspector-section">
            ${kvPrimary.length ? `<div class="pm-kv-list">${kvPrimary.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}</div>` : ""}
            ${secDisc}
          </div>
          ` : ""}
        </div>
      `;
      const backBtn = byId("insp-back-scrap-btn");
      if (backBtn) {
        backBtn.addEventListener("click", () => {
          selectedNode = { kind: "stage", id: "source_scrapers" };
          renderGraphTab();
        });
      }
    }
    C.refreshIcons();
  }

  function renderStageInspector(run, stages) {
    const ov = (monitorData && monitorData.overview) || {};
    const isLiveQueueNode = selectedNode.id === "review_queue_live";
    const stage = isLiveQueueNode
      ? stages.find((s) => s.stage_id === "review_routing") || stages[0]
      : stages.find((s) => s.stage_id === selectedNode.id) || stages[0];
    if (!stage) return;

    const m = stage.metrics || {};
    const bodyEl = byId("insp-body");
    if (!bodyEl) return;

    let displayTitle = stage.stage || stage.label || stage.name || "Pipeline Stage";
    let displayScope = stage.data_scope === "live_snapshot" ? "Live State" : formatExecLabel(run && run.execution_type);
    let badgeHtml = C.statusInline(stage.status);
    let summaryText = stage.detail || stage.summary || "";
    let diagAction = stage.recommended_action || "";
    let diagSeverity = stage.status === "FAIL" ? "fail" : "warn";
    let kvPrimary = [];
    let kvSecondary = [];
    let quickButtons = "";

    if (stage.stage_id === "website_ingestion") {
      displayTitle = stage.label || "Website Ingestion (9 Apify tasks)";
      summaryText = stage.summary || "9 active Apify tasks collecting sponsored website articles.";
      kvPrimary = [
        ["Active Apify Tasks", m.tasks ?? 9],
        ["Publishers Monitored", m.publishers ?? 9],
      ];
      kvSecondary = [
        ["Schedule", "Daily / Continuous"],
        ["Pipeline Target", "branded_content.sponsors"],
      ];
    } else if (stage.stage_id === "telegram_discovery") {
      displayTitle = stage.label || "Continuous Telegram Discovery (MTProto 24/7)";
      summaryText = stage.summary || "Authenticated MTProto session collecting all raw messages in real time.";
      kvPrimary = [
        ["Collected Messages", fmtCount(m.total_posts || 0)],
        ["Monitored Channels", m.channels ?? 9],
      ];
      kvSecondary = [
        ["Protocol", "MTProto (Telethon Session)"],
        ["Cadence", "Continuous 24/7 real-time event listener"],
      ];
    } else if (stage.stage_id === "telegram_metrics") {
      displayTitle = stage.label || "Telegram Checkpoint Tracking (1h, 3h, 8h, 24h, 48h)";
      summaryText = stage.summary || "Capturing engagement metrics at 1h, 3h, 8h, 24h, 48h.";
      kvPrimary = [
        ["Metric Checkpoints", fmtCount(m.total_checkpoints || 0)],
        ["Target Checkpoints", "1h, 3h, 8h, 24h, 48h"],
      ];
      kvSecondary = [
        ["Tracking Cadence", "Publication-relative priority queue"],
        ["Checkpoints", "Scheduled wakeups at +1h, +3h, +8h, +24h, +48h"],
      ];
    } else if (stage.stage_id === "social_ingestion") {
      displayTitle = stage.label || "Social Media Ingestion (FB, IG, TikTok)";
      summaryText = stage.summary || "Capturing canonical posts from Facebook, Instagram, and TikTok.";
      kvPrimary = [
        ["Canonical Posts", fmtCount(m.total_posts || 0)],
        ["Sponsored Placements", fmtCount(m.sponsored_posts || 0)],
      ];
      kvSecondary = [
        ["Platforms", "Facebook, Instagram, TikTok"],
        ["Target Table", "raw_ingestion.social_posts"],
      ];
    } else if (stage.stage_id === "social_metrics") {
      displayTitle = stage.label || "Social 15-Day Checkpoint Tracking";
      summaryText = stage.summary || "Capturing engagement metrics across 6 lifecycle checkpoints.";
      kvPrimary = [
        ["Total Observations", fmtCount(m.total_checkpoints || 0)],
        ["Captured Observations", fmtCount(m.captured || 0)],
      ];
      kvSecondary = [
        ["Checkpoints", "Baseline, Day 3, Day 5, Day 8, Day 11, Day 15"],
        ["Target Table", "raw_ingestion.social_metrics"],
      ];
    } else if (stage.stage_id === "bigquery_updates") {
      displayTitle = stage.label || "BigQuery Updates";
      summaryText = stage.summary || "Physical BigQuery tables and serving views updated.";
      kvPrimary = [
        ["Pending Review", m.pending_review ?? 0],
        ["Status", "Physical Tables Synced"],
      ];
      kvSecondary = [
        ["Dataset", "branded_content & raw_ingestion"],
        ["Region", "asia-southeast1 & US"],
      ];
    } else if (isLiveQueueNode) {
      const pendingCount = m.live_pending_count ?? ov.pending_review_count ?? 0;
      const hasBacklogWarn = Boolean(m.live_backlog_warning);
      displayTitle = "Review Queue";
      displayScope = "Live Service State";
      badgeHtml = C.statusInline(hasBacklogWarn ? "WARN" : "PASS", hasBacklogWarn ? "Action Required" : "Healthy");
      summaryText = `${pendingCount} items awaiting editorial approval in /review.`;
      diagAction = hasBacklogWarn ? (stage.recommended_action || "Review pending records at /review.") : "";
      diagSeverity = "warn";
      kvPrimary = [
        ["Awaiting Approval", pendingCount],
        ["Oldest Item", C.formatCompactSgt(m.oldest_pending_sgt || ov.oldest_pending_review_sgt) || "—"],
      ];
      quickButtons = `<a href="/review" class="pm-insp-link">Open Review Queue →</a>`;
    } else if (stage.stage_id === "review_routing") {
      const execStatus = m.execution_status || (isLatestOperationalView(run) ? "PASS" : stage.status);
      displayTitle = "Review Routing";
      displayScope = formatExecLabel(run && run.execution_type);
      badgeHtml = C.statusInline(execStatus);
      summaryText = m.execution_detail || m.execution_summary || (m.historical_routed != null ? `Routed ${m.historical_routed} flagged record(s) during this execution.` : stage.summary);
      diagAction = execStatus === "FAIL" ? (stage.recommended_action || "") : "";
      kvPrimary = [
        ["Routed This Run", m.historical_routed ?? "--"],
      ];
      quickButtons = `<a href="/review" class="pm-insp-link">Open Review Queue →</a>`;
    } else if (stage.stage_id === "trigger") {
      kvPrimary = [
        ["Trigger", formatExecLabel(m.execution_type || (run && run.execution_type))],
        ["Started", C.formatCompactSgt(run && run.started_at_sgt)],
      ];
      kvSecondary = [
        ["Data Window", m.window_sgt || "--"],
        ...(m.pipeline_run_id ? [["Run ID", m.pipeline_run_id]] : []),
        ...(m.workflow_execution_id ? [["Workflow ID", m.workflow_execution_id]] : []),
      ];
    } else if (stage.stage_id === "apify_preflight") {
      if (m.error) {
        diagAction = m.error;
        diagSeverity = "fail";
      }
      kvSecondary = [["Credential Check", m.preflight_ok === true ? "Verified" : (m.preflight_ok === false ? "Failed" : "Unrecorded")]];
    } else if (stage.stage_id === "source_scrapers") {
      const abnormal = getActiveSources(run).filter((s) => s.status === "FAILED" || (s.status === "SUCCEEDED_ZERO" && s.baseline_sufficient_history && (s.baseline_median_records || 0) >= 3)).length;
      if (stage.status === "SKIPPED" || m.execution_scope === "not_required") {
        kvPrimary = [
          ["Execution Scope", "Not Required"],
          ["Excluded Sources", `${m.skipped_sources ?? ov.sources_total ?? 11}`],
        ];
      } else {
        kvPrimary = [
          ["Succeeded Sources", m.succeeded_sources !== null && m.succeeded_sources !== undefined ? `${m.succeeded_sources} / ${ov.sources_total || 11}` : "—"],
          ["Eligible Records", fmtCount(m.total_eligible)],
        ];
      }
      if (abnormal > 0) kvPrimary.push(["Abnormal Sources", abnormal]);
      quickButtons = `
        <button type="button" class="pm-btn pm-btn-xs" id="insp-toggle-dag-sources">${sourceGroupExpanded ? "Collapse Group" : "Expand 11 Nodes"}</button>
        <button type="button" class="pm-btn pm-btn-xs" id="insp-expand-sources-btn">${showSourcesDrawer ? "Hide Table" : "Source Table"}</button>
      `;
    } else if (stage.stage_id === "bigquery_ingestion") {
      kvPrimary = [
        ["New Records", m.new_records !== null && m.new_records !== undefined ? `+${m.new_records}` : "—"],
        ["Updated Records", fmtCount(m.updated_records)],
        ["Eligible Input", fmtCount(m.total_eligible)],
      ];
    } else if (stage.stage_id === "classifier") {
      const attachedClf = run && run.classifier && run.classifier.available ? run.classifier : null;
      const assocClf = !attachedClf && monitorData && monitorData.classifier && monitorData.classifier.available ? monitorData.classifier : null;
      const activeClf = attachedClf || assocClf || null;
      const recs = (activeClf && activeClf.records) || {};
      const qual = (activeClf && activeClf.quality) || {};
      const autoMatched = (recs.no_review !== null && recs.no_review !== undefined)
        ? recs.no_review
        : ((recs.processed !== null && recs.processed !== undefined && recs.review_flagged !== null && recs.review_flagged !== undefined)
          ? Math.max(0, Number(recs.processed) - Number(recs.review_flagged))
          : m.no_review);
      const routedNew = recs.routed_to_dashboard_review ?? recs.review_flagged ?? m.review_flagged;
      if (activeClf) {
        kvPrimary = [
          ["Processed Records", fmtCount(recs.processed ?? m.processed)],
          ["Auto-Matched", autoMatched !== undefined ? fmtCount(autoMatched) : "—"],
          ["Routed to Review", fmtCount(routedNew)],
        ];
        if (m.estimated_cost_usd !== null && m.estimated_cost_usd !== undefined) {
          kvPrimary.push(["AI Cost (Est.)", C.formatUsd(m.estimated_cost_usd, 4)]);
        }
        if (m.classifier_run_id) kvSecondary.push(["Classifier Run ID", m.classifier_run_id]);
        kvSecondary.push(["Attribution", attachedClf ? "Attached weekly run" : "Matched batch execution"]);
        if (m.classifier_started_at_sgt) kvSecondary.push(["Executed", C.formatCompactSgt(m.classifier_started_at_sgt)]);
        if (qual.gemini_fallback_errors || m.fallback_errors) {
          kvSecondary.push(["Fallback Errors", `${qual.gemini_fallback_errors ?? m.fallback_errors}`]);
        } else if (qual.benchmark_accuracy !== null && qual.benchmark_accuracy !== undefined) {
          kvSecondary.push(["Quality Benchmark", `${Math.round(Number(qual.benchmark_accuracy) * 100)}%`]);
        }
        if (stage.duration_s) kvSecondary.push(["Duration", C.formatDuration(stage.duration_s)]);
      } else if (m.classified_items !== undefined) {
        kvPrimary = [
          ["Classified Items", fmtCount(m.classified_items)],
          ["Classification Engine", "Gemini + Rules"],
        ];
        kvSecondary = [
          ["Dictionary Matching", "Exact & Normalized Match"],
          ["Campaign Grouping", "Active"],
        ];
      } else {
        summaryText = stage.status === "SKIPPED"
          ? "Classifier did not run for this execution."
          : "Classifier telemetry is unavailable for this historical execution.";
        kvPrimary = [];
      }
    } else if (stage.stage_id === "dashboard_availability") {
      displayTitle = "Dashboard Serving";
      kvPrimary = [
        ["Retained Content", m.total_retained_records ?? 0],
        ["Latest Content", C.formatCompactSgt(m.latest_retained_sgt)],
      ];
      kvSecondary = [["Service State", m.service_status === "SERVING_LIVE" ? "Serving Live" : (m.service_status || "--")]];
    }

    if (byId("insp-title")) byId("insp-title").textContent = displayTitle;
    if (byId("insp-scope")) byId("insp-scope").textContent = displayScope;
    if (byId("insp-status-badge")) byId("insp-status-badge").innerHTML = badgeHtml;

    const actionBanner = diagAction
      ? `<div class="pm-diag-note is-${diagSeverity}">${esc(diagAction)}</div>`
      : "";

    const metaDisclosure = kvSecondary.length
      ? `
        <details class="pm-meta-disclosure">
          <summary>Technical details</summary>
          <div class="pm-kv-list">
            ${kvSecondary.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}
          </div>
        </details>
      `
      : "";

    const logsSection = (stage.stage_id === "classifier" && m.classifier_run_id)
      ? `
        <div class="pm-inspector-section">
          <div class="pm-logs-trigger-row">
            <button type="button" class="pm-btn pm-btn-xs" id="insp-view-clf-logs">
              <i data-lucide="file-text" style="width:13px;height:13px;"></i>
              <span>View Logs →</span>
            </button>
            <span class="pm-scope-label">Task-specific</span>
          </div>
        </div>
      `
      : "";

    bodyEl.innerHTML = `
      <div class="pm-inspector-body">
        <div class="pm-inspector-section" style="border-top:none;">
          <p class="pm-inspector-summary">${esc(summaryText)}</p>
          ${actionBanner}
          ${quickButtons ? `<div class="pm-inspector-actions">${quickButtons}</div>` : ""}
        </div>
        ${kvPrimary.length || kvSecondary.length ? `
          <div class="pm-inspector-section">
            ${kvPrimary.length ? `<div class="pm-kv-list">${kvPrimary.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}</div>` : ""}
            ${metaDisclosure}
          </div>
        ` : ""}
        ${logsSection}
      </div>
    `;

    const expandTableBtn = byId("insp-expand-sources-btn");
    if (expandTableBtn) {
      expandTableBtn.addEventListener("click", () => {
        showSourcesDrawer = !showSourcesDrawer;
        renderGraphTab();
      });
    }
    const toggleGrpBtn = byId("insp-toggle-dag-sources");
    if (toggleGrpBtn) {
      toggleGrpBtn.addEventListener("click", () => {
        sourceGroupExpanded = !sourceGroupExpanded;
        hasExplicitGroupToggle = true;
        renderGraphTab();
      });
    }
    const viewClfLogsBtn = byId("insp-view-clf-logs");
    if (viewClfLogsBtn) {
      viewClfLogsBtn.addEventListener("click", async () => {
        const lbl = viewClfLogsBtn.querySelector("span") || viewClfLogsBtn;
        viewClfLogsBtn.disabled = true;
        lbl.textContent = "Loading...";
        const filterCtx = {
          run_id: m.classifier_run_id || ov.latest_classifier_run_id || "",
          stage: "classifier",
          severity: "ALL",
          started_at: m.classifier_started_at_utc_iso || ov.latest_classifier_started_utc_iso || "",
          completed_at: m.classifier_completed_at_utc_iso || ov.latest_classifier_completed_utc_iso || "",
        };
        try {
          const res = await fetchLogsApi(filterCtx);
          openWideLogDrawer({
            title: "BIM V2.2 Classifier — Execution Logs",
            subtitle: res.resource_summary || "Cloud Run Job · bim-industry-classifier",
            scopeLabel: res.scope_label || "Task-specific logs",
            consoleUrl: res.console_url || "",
            entries: res.entries || [],
            note: res.note || "",
            filterContext: filterCtx,
            fetchLogsFn: fetchLogsApi,
          });
        } catch (err) {
          lbl.textContent = "Logs Unavailable";
        } finally {
          viewClfLogsBtn.disabled = false;
          if (lbl.textContent === "Loading...") {
            lbl.textContent = "View Logs →";
          }
        }
      });
    }
    C.refreshIcons();
  }

  function renderGraphTab() {
    if (!monitorData) return;
    const run = getActiveRun();
    const stages = getActiveStages(run);
    const sources = getActiveSources(run);
    const ov = monitorData.overview || {};
    const isLatest = isLatestOperationalView(run);
    const isStandaloneClf = Boolean(run && run.execution_type === "manual_classifier");

    // Collapsed by default unless user explicitly toggled or a critical source failure exists
    if (!hasExplicitGroupToggle) {
      const criticalSourceIssue = getActionableIssues().some((i) => i.stage_id === "source_scrapers" && i.severity === "critical");
      sourceGroupExpanded = criticalSourceIssue;
    }

    const validStageIds = new Set(stages.map((s) => s.stage_id));
    if (isLatest) validStageIds.add("review_queue_live");
    if (!selectedNode.id || (selectedNode.kind === "stage" && !validStageIds.has(selectedNode.id))) {
      const fallbackId = ov.default_focus_stage_id || (isStandaloneClf ? "classifier" : (validStageIds.has("website_ingestion") ? "website_ingestion" : "source_scrapers"));
      selectedNode = {
        kind: "stage",
        id: resolveGraphStageId(fallbackId, run, stages),
      };
    }

    const dagBtn = byId("pm-toggle-dag-sources");
    if (dagBtn) {
      dagBtn.style.display = isStandaloneClf ? "none" : "inline-flex";
      dagBtn.innerHTML = `<i data-lucide="network" style="width:14px;height:14px;"></i><span>${sourceGroupExpanded ? "Collapse Sources" : "Expand Sources"}</span>`;
    }

    const graphLbl = byId("pm-graph-run-label");
    if (graphLbl) {
      graphLbl.textContent = isLatest
        ? "Execution flow & BigQuery dependencies · Drag canvas to pan"
        : `${(run && run.compact_window_label) || formatExecLabel(run && run.execution_type)} · Drag canvas to pan`;
    }

    const selectedKey = `${selectedNode.kind}:${selectedNode.id}`;
    C.renderPipelineGraph(byId("pm-graph-canvas"), {
      stages,
      sources,
      executionType: run && run.execution_type,
      isLatestView: isLatest,
      isStandaloneClassifier: isStandaloneClf,
      classifierAttached: Boolean(run && run.classifier && run.classifier.available),
      ingestionGroupLabel: isStandaloneClf ? "" : `${formatExecLabel(run && run.execution_type)} Ingestion (${C.formatShortColDate(run && run.started_at_sgt)})`,
      selectedNodeKey: selectedKey,
      sourceGroupExpanded,
      onSelectNode: (sel) => {
        selectedNode = sel;
        hasExplicitStageSelection = true;
        setInspectorVisible(true);
        renderGraphTab();
      },
      onToggleSourceGroup: () => {
        sourceGroupExpanded = !sourceGroupExpanded;
        hasExplicitGroupToggle = true;
        if (!sourceGroupExpanded && selectedNode.kind === "source") {
          selectedNode = { kind: "stage", id: "source_scrapers" };
        }
        renderGraphTab();
      },
    });

    renderSourcesDrawer(run);
    if (selectedNode.kind === "source") {
      renderSourceInspector(selectedNode.id, run);
    } else {
      renderStageInspector(run, stages);
    }
  }

  function getFilteredGridConfig() {
    const runs = (monitorData && monitorData.runs) || [];
    const allDefs = monitorData.stage_defs || [];
    if (gridWorkflowFilter === "ingestion") {
      const filt = runs.filter((r) => r.execution_type !== "manual_classifier");
      return { title: "Production Pipeline Executions", runs: filt, stageDefs: allDefs };
    }
    if (gridWorkflowFilter === "classifier") {
      const filt = runs.filter((r) => r.execution_type === "manual_classifier");
      const clfStageIds = new Set(["classifier", "bigquery_updates", "review_routing"]);
      const defs = allDefs.filter((s) => clfStageIds.has(s.id));
      return { title: "Standalone Classifier Executions", runs: filt, stageDefs: defs.length ? defs : allDefs };
    }
    const defs = allDefs.filter((s) => s.id !== "dashboard_availability");
    const primaryRuns = runs.filter((r) => r.execution_type !== "manual_classifier");
    return { title: "Pipeline & Recovery Executions", runs: primaryRuns, stageDefs: defs.length ? defs : allDefs };
  }

  function renderGridInspector(run, stageId) {
    const bodyEl = byId("grid-insp-body");
    const logSec = byId("grid-logs-section");
    if (!run) {
      if (bodyEl) bodyEl.innerHTML = `<div class="pm-inspector-body"><div class="pm-inspector-section" style="border-top:none;"><div class="pm-empty-state">Select a run column or status cell to inspect details.</div></div></div>`;
      if (logSec) logSec.style.display = "none";
      return;
    }

    // Clicking execution column header (stageId === null) shows run-level summary cleanly
    if (!stageId) {
      if (byId("grid-insp-title")) byId("grid-insp-title").textContent = `${formatExecLabel(run.execution_type)} Run`;
      if (byId("grid-insp-sub")) byId("grid-insp-sub").textContent = C.formatCompactSgt(run.started_at_sgt);
      if (byId("grid-insp-badge")) {
        const badgeSt = run.status === "SUCCESS" ? "PASS" : (run.status === "PARTIAL_FAILURE" ? "WARN" : (run.status === "FAILED" ? "FAIL" : "UNKNOWN"));
        byId("grid-insp-badge").innerHTML = C.statusInline(badgeSt, run.status === "PARTIAL_FAILURE" ? "Partial Failure" : undefined);
      }

      const kvs = [
        ["Duration", C.formatDuration(run.duration_s)],
        ["Eligible / New", `${run.total_eligible ?? 0} / +${run.new_records ?? 0}`],
      ];
      if (typeof run.apify_usd === "number") kvs.push(["Actual Apify Cost", C.formatUsd(run.apify_usd, 2)]);
      const secKvs = run.window_sgt ? [["Data Window", run.window_sgt]] : [];

      if (bodyEl) {
        const errHtml = run.error_message
          ? `<div class="pm-diag-note is-fail">${esc(run.error_message)}</div>`
          : "";
        const metaDisc = secKvs.length
          ? `<details class="pm-meta-disclosure"><summary>Technical details</summary><div class="pm-kv-list">${secKvs.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}</div></details>`
          : "";
        bodyEl.innerHTML = `
          <div class="pm-inspector-body">
            <div class="pm-inspector-section" style="border-top:none;">
              ${errHtml}
              <div class="pm-kv-list">
                ${kvs.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}
              </div>
              ${metaDisc}
            </div>
          </div>
        `;
      }
      if (logSec) {
        const logHost = byId("pm-grid-logs");
        const logsApplicable = run.logs_applicable !== false;
        if (!logsApplicable) {
          logSec.style.display = "none";
          if (logHost) logHost.innerHTML = "";
        } else {
          logSec.style.display = "block";
          C.mountLogViewer(logHost, {
            runId: run.pipeline_run_id,
            stageId: "execution",
            stageLabel: `${formatExecLabel(run.execution_type)} Run`,
            workflowExecutionId: run.workflow_execution_id,
            startedAtIso: run.started_at_utc_iso,
            completedAtIso: run.completed_at_utc_iso,
            logsApplicable: true,
            autoLoad: false,
            compactDrawerOnly: true,
            fetchLogsFn: fetchLogsApi,
            onOpenWideDrawer: openWideLogDrawer,
          });
        }
      }
      return;
    }

    const stages = run.stages || [];
    const stage = stages.find((s) => s.stage_id === stageId) || stages[0];
    const m = (stage && stage.metrics) || {};
    let displayBadgeStatus = stage ? stage.status : run.status;
    if (stage && stage.stage_id === "review_routing" && m.execution_status) {
      displayBadgeStatus = m.execution_status;
    }
    if (stage && stage.stage_id === "trigger" && String(displayBadgeStatus).toUpperCase() === "INFO") {
      displayBadgeStatus = "PASS";
    }

    if (byId("grid-insp-title")) byId("grid-insp-title").textContent = stage ? stage.stage : "Execution Details";
    if (byId("grid-insp-sub")) byId("grid-insp-sub").textContent = `${C.formatCompactSgt(run.started_at_sgt)} · ${formatExecLabel(run.execution_type)}`;
    if (byId("grid-insp-badge")) byId("grid-insp-badge").innerHTML = C.statusInline(displayBadgeStatus);

    let taskKvs = [];
    let taskSecKvs = [];
    let taskErrHtml = "";

    if (stageId === "trigger") {
      taskKvs = [
        ["Trigger", formatExecLabel(run.execution_type)],
        ["Duration", C.formatDuration(run.duration_s)],
      ];
      if (m.window_sgt || run.window_sgt) taskSecKvs.push(["Data Window", m.window_sgt || run.window_sgt]);
    } else if (stageId === "apify_preflight") {
      taskKvs = [
        ["Credentials", m.preflight_ok === true ? "Verified" : (m.preflight_ok === false ? "Failed" : "Unrecorded")],
      ];
      if (m.error) taskErrHtml = `<div class="pm-diag-note is-fail">${esc(m.error)}</div>`;
    } else if (stageId === "website_ingestion" || stageId === "source_scrapers") {
      taskKvs = [
        ["Active Apify Tasks", `${m.tasks ?? m.succeeded_sources ?? 9} / 9`],
        ["Eligible Collected", m.total_eligible ?? 0],
      ];
      if (m.failed_sources_count) taskKvs.push(["Failed Sources", m.failed_sources_count]);
      if (typeof run.apify_usd === "number") taskSecKvs.push(["Apify Spend", C.formatUsd(run.apify_usd, 2)]);
      if (Array.isArray(m.failed_sources) && m.failed_sources.length) {
        taskErrHtml = `<div class="pm-diag-note is-fail">Failed: ${esc(m.failed_sources.join(", "))}</div>`;
      }
    } else if (stageId === "telegram_discovery") {
      taskKvs = [
        ["Collected Messages", fmtCount(m.total_posts || 0)],
        ["Monitored Channels", m.channels ?? 9],
      ];
      taskSecKvs.push(["Protocol", "MTProto (Telethon Session)"]);
    } else if (stageId === "telegram_metrics") {
      taskKvs = [
        ["Metric Checkpoints", fmtCount(m.total_checkpoints || 0)],
        ["Target Checkpoints", "1h, 3h, 8h, 24h, 48h"],
      ];
      taskSecKvs.push(["Cadence", "Publication-relative (1h-48h)"]);
    } else if (stageId === "social_ingestion") {
      taskKvs = [
        ["Canonical Posts", fmtCount(m.total_posts || 0)],
        ["Sponsored Placements", fmtCount(m.sponsored_posts || 0)],
      ];
      taskSecKvs.push(["Platforms", "Facebook, Instagram, TikTok"]);
    } else if (stageId === "social_metrics") {
      taskKvs = [
        ["Total Checkpoints", fmtCount(m.total_checkpoints || 0)],
        ["Captured Observations", fmtCount(m.captured || 0)],
      ];
      taskSecKvs.push(["Cadence", "Baseline, Day 3-15"]);
    } else if (stageId === "bigquery_updates" || stageId === "bigquery_ingestion") {
      taskKvs = [
        ["Pending Review", m.pending_review ?? 0],
        ["Physical Tables", "Synced"],
      ];
      taskSecKvs.push(["Datasets", "branded_content, raw_ingestion"]);
    } else if (stageId === "classifier") {
      taskKvs = [
        ["Processed", m.processed ?? "--"],
        ["Output Rows", m.output_rows ?? "--"],
        ["Review Flagged", m.review_flagged ?? "--"],
      ];
      if (stage && stage.duration_s) taskSecKvs.push(["Duration", C.formatDuration(stage.duration_s)]);
    } else if (stageId === "review_routing") {
      taskKvs = [
        ["Routed to Review", m.historical_routed ?? "--"],
      ];
    }

    if (run.error_message && stage && stage.status === "FAIL" && !taskErrHtml) {
      taskErrHtml = `<div class="pm-diag-note is-fail">${esc(run.error_message)}</div>`;
    }

    const summaryStr = stageId === "review_routing" && m.execution_detail
      ? m.execution_detail
      : (stage && (stage.detail || stage.summary)) || "";

    if (bodyEl) {
      const metaDisc = taskSecKvs.length
        ? `<details class="pm-meta-disclosure"><summary>Technical details</summary><div class="pm-kv-list">${taskSecKvs.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}</div></details>`
        : "";
      bodyEl.innerHTML = `
        <div class="pm-inspector-body">
          <div class="pm-inspector-section" style="border-top:none;">
            ${taskErrHtml}
            <p class="pm-inspector-summary">${esc(summaryStr)}</p>
            <div class="pm-kv-list">
              ${taskKvs.map(([k, v]) => `<span class="pm-kv-k">${esc(k)}</span><span class="pm-kv-v">${esc(v)}</span>`).join("")}
            </div>
            ${metaDisc}
          </div>
        </div>
      `;
    }

    if (logSec) {
      const logHost = byId("pm-grid-logs");
      const stCode = stage ? String(stageId === "review_routing" && m.execution_status ? m.execution_status : stage.status || "").toUpperCase() : "UNKNOWN";
      const isClfStage = stageId === "classifier" || stageId === "review_routing" || run.execution_type === "manual_classifier";
      const logsApplicable = isClfStage ? (Boolean(run.classifier && run.classifier.available) || run.logs_applicable !== false) : run.logs_applicable !== false;
      const hideCompletely = !logsApplicable || stCode === "SKIPPED" || stCode === "NA" || stCode === "UNKNOWN";
      if (hideCompletely) {
        logSec.style.display = "none";
        if (logHost) logHost.innerHTML = "";
      } else {
        logSec.style.display = "block";
        C.mountLogViewer(logHost, {
          runId: run.pipeline_run_id,
          stageId: stage ? stage.stage_id : "execution",
          stageLabel: `${(stage && stage.stage) || formatExecLabel(run.execution_type)}`,
          workflowExecutionId: run.workflow_execution_id,
          startedAtIso: run.started_at_utc_iso,
          completedAtIso: run.completed_at_utc_iso,
          logsApplicable: true,
          autoLoad: false,
          compactDrawerOnly: true,
          fetchLogsFn: fetchLogsApi,
          onOpenWideDrawer: openWideLogDrawer,
        });
      }
    }
  }

  function renderRunGridTab() {
    if (!monitorData) return;
    const bfWrap = byId("pm-backfill-wrap");
    if (bfWrap) bfWrap.style.display = gridWorkflowFilter === "classifier" ? "none" : "inline-flex";

    document.querySelectorAll("[data-wf]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-wf") === gridWorkflowFilter);
    });

    const cfg = getFilteredGridConfig();
    if (byId("pm-grid-heading")) byId("pm-grid-heading").textContent = cfg.title;

    const activeRun = cfg.runs.find((r) => r.pipeline_run_id === gridSelectedRunId) || cfg.runs[0] || null;
    if (activeRun) gridSelectedRunId = activeRun.pipeline_run_id;

    const defaultStage = gridWorkflowFilter === "classifier" ? "classifier" : (cfg.stageDefs[0] ? cfg.stageDefs[0].id : "website_ingestion");
    if (gridSelectedStageId !== null && !cfg.stageDefs.some((d) => d.id === gridSelectedStageId)) {
      gridSelectedStageId = defaultStage;
    }

    C.renderRunGridMatrix(byId("pm-run-grid-matrix"), {
      stageDefs: cfg.stageDefs,
      runs: cfg.runs,
      selectedRunId: activeRun ? activeRun.pipeline_run_id : null,
      selectedStageId: gridSelectedStageId,
      onSelectRun: (rid) => {
        gridSelectedRunId = rid;
        gridSelectedStageId = null; // Header click inspects Run Summary explicitly
        setGridInspectorVisible(true);
        renderRunGridTab();
      },
      onSelectCell: (rid, sid) => {
        gridSelectedRunId = rid;
        gridSelectedStageId = sid;
        setGridInspectorVisible(true);
        renderRunGridTab();
      },
    });

    renderGridInspector(activeRun, gridSelectedStageId);
    C.refreshIcons();
  }

  function renderCostsTab() {
    if (!monitorData || !monitorData.costs) return;
    const c = monitorData.costs;
    const mtd = c.mtd || {};
    const win = c.window || {};

    const daysEl = byId("pm-costs-days") || byId("pm-days");
    const days = Number((daysEl && daysEl.value) || 60);
    if (byId("cost-win-apify")) byId("cost-win-apify").textContent = C.formatUsd(win.apify_usd, 2);
    if (byId("cost-win-apify-sub")) {
      byId("cost-win-apify-sub").textContent = `Last ${days}d · ${win.runs_with_apify_cost ?? 0}/${win.total_runs_in_window ?? 0} runs with telemetry`;
    }
    if (byId("cost-mtd-apify")) byId("cost-mtd-apify").textContent = C.formatUsd(mtd.apify_actual_usd, 2);
    if (byId("cost-mtd-apify-sub")) {
      byId("cost-mtd-apify-sub").textContent = `${mtd.month_label_sgt || "Current Month"} · ${mtd.runs_with_apify_cost ?? 0} costed runs`;
    }
    if (byId("cost-win-gemini")) {
      byId("cost-win-gemini").textContent = typeof win.gemini_est_usd === "number" ? C.formatUsd(win.gemini_est_usd, 4) : "--";
    }
    if (byId("cost-win-gemini-sub")) {
      byId("cost-win-gemini-sub").textContent = `MTD: ${typeof mtd.gemini_est_usd === "number" ? C.formatUsd(mtd.gemini_est_usd, 4) : "--"}`;
    }
    if (byId("cost-win-bq")) {
      byId("cost-win-bq").textContent = typeof win.bigquery_est_usd === "number" ? C.formatUsd(win.bigquery_est_usd, 4) : "--";
    }
    if (byId("cost-win-bq-sub")) {
      byId("cost-win-bq-sub").textContent = `MTD: ${typeof mtd.bigquery_est_usd === "number" ? C.formatUsd(mtd.bigquery_est_usd, 4) : "--"} · Consolidated BigQuery`;
    }

    const notesEl = byId("pm-costs-notes-body");
    if (notesEl) {
      const pn = c.pricing_notes || {};
      const lines = [pn.gemini_assumption, pn.bigquery_assumption, pn.gcp_billing_note].filter(Boolean);
      notesEl.innerHTML = lines.map((line) => `<div style="margin-bottom:4px;">• ${esc(line)}</div>`).join("");
    }

    const svcTbody = byId("pm-service-cost-tbody");
    if (svcTbody) {
      const rows = c.service_breakdown || [];
      svcTbody.innerHTML = rows.length
        ? rows
            .map((r) => {
              const badgeCls = r.basis_type === "actual" ? "PASS" : r.basis_type === "estimated" ? "WARN" : "UNKNOWN";
              return `
                <tr>
                  <td><strong>${esc(r.service)}</strong></td>
                  <td>${C.statusBadge(badgeCls, r.basis || r.basis_type || "--")}</td>
                  <td>${r.latest_run_usd !== null && r.latest_run_usd !== undefined ? esc(C.formatUsd(r.latest_run_usd, 4)) : "--"}</td>
                  <td>${r.window_usd !== null && r.window_usd !== undefined ? esc(C.formatUsd(r.window_usd, 4)) : "--"}</td>
                  <td>${r.mtd_usd !== null && r.mtd_usd !== undefined ? esc(C.formatUsd(r.mtd_usd, 4)) : "--"}</td>
                  <td style="color:#667085;font-size:12px;">${esc(r.note || "")}</td>
                </tr>
              `;
            })
            .join("")
        : `<tr><td colspan="6" style="text-align:center;color:#667085;padding:18px;">No service billing data available.</td></tr>`;
    }

    const srcWrap = byId("pm-cost-sources-wrap");
    const runWrap = byId("pm-cost-runs-wrap");
    if (srcWrap) srcWrap.style.display = costBreakdownView === "sources" ? "block" : "none";
    if (runWrap) runWrap.style.display = costBreakdownView === "runs" ? "block" : "none";
    document.querySelectorAll("[data-cost-view]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-cost-view") === costBreakdownView);
    });

    const sortedSources = [...(c.by_source || [])].sort((a, b) => Number(b.window_actual_usd || 0) - Number(a.window_actual_usd || 0));

    if (byId("pm-cost-sources-tbody")) {
      byId("pm-cost-sources-tbody").innerHTML = sortedSources
        .map((s) => `
          <tr class="${s.is_asiaone ? "pm-row-asiaone" : ""}">
            <td><strong>${esc(s.publisher)}</strong></td>
            <td style="color:#667085;">${esc(s.source_type)}</td>
            <td><strong>${esc(C.formatUsd(s.window_actual_usd, 4))}</strong></td>
            <td>${esc(C.formatUsd(s.latest_run_usd, 4))}</td>
          </tr>
        `)
        .join("");
    }

    if (byId("pm-cost-runs-tbody")) {
      const costedRuns = (monitorData.runs || []).filter((r) => typeof r.apify_usd === "number");
      byId("pm-cost-runs-tbody").innerHTML = costedRuns.length
        ? costedRuns
            .map((r) => `
              <tr>
                <td>${esc(C.formatCompactSgt(r.started_at_sgt))}</td>
                <td>${esc(formatExecLabel(r.execution_type))}</td>
                <td>${esc(r.succeeded_sources_count ?? 0)} / 11</td>
                <td>${esc(C.formatDuration(r.duration_s))}</td>
                <td><strong>${esc(C.formatUsd(r.apify_usd, 2))}</strong></td>
              </tr>
            `)
            .join("")
        : `<tr><td colspan="5" style="text-align:center;color:#667085;padding:18px;">No costed ingestion runs recorded in this date range.</td></tr>`;
    }

    // Chart 1: Weekly Expenditure Trend
    const at = (monitorData.charts && monitorData.charts.apify_trend) || {};
    const trendCanvas = byId("chart-cost-trend");
    if (trendCanvas && window.Chart) {
      destroyChart("costTrend");
      charts.costTrend = new Chart(trendCanvas.getContext("2d"), {
        type: "bar",
        data: {
          labels: at.labels || [],
          datasets: [
            {
              label: "Actual Apify Spend (USD)",
              data: at.apify_actual_usd || [],
              backgroundColor: "#FF5A00",
              borderRadius: 5,
              maxBarThickness: 44,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { label: (ctx) => `$${Number(ctx.parsed.y || 0).toFixed(2)} USD` } },
          },
          scales: {
            y: { beginAtZero: true, grid: { color: "#F2F4F7" }, ticks: { font: { size: 11.5 }, callback: (v) => "$" + Number(v).toFixed(2) } },
            x: { grid: { display: false }, ticks: { font: { size: 11.5 } } },
          },
        },
      });
    }

    // Chart 2: Expenditure by Source (horizontal bar chart sorted descending)
    const srcCanvas = byId("chart-cost-sources");
    if (srcCanvas && window.Chart) {
      destroyChart("costSources");
      const costedSrc = sortedSources.filter((s) => Number(s.window_actual_usd || 0) > 0);
      const totalSrcUsd = costedSrc.reduce((acc, s) => acc + Number(s.window_actual_usd || 0), 0);
      charts.costSources = new Chart(srcCanvas.getContext("2d"), {
        type: "bar",
        data: {
          labels: costedSrc.map((s) => s.publisher),
          datasets: [
            {
              label: "Period Spend (USD)",
              data: costedSrc.map((s) => Number(s.window_actual_usd || 0)),
              backgroundColor: costedSrc.map((_, i) => (i === 0 ? "#FF5A00" : "#98A2B3")),
              borderRadius: 4,
              barThickness: 14,
            },
          ],
        },
        plugins: [
          {
            id: "pmSourceBarLabels",
            afterDatasetsDraw(chart) {
              const { ctx } = chart;
              const meta = chart.getDatasetMeta(0);
              if (!meta || !meta.data) return;
              ctx.save();
              ctx.font = "500 11.5px Inter, -apple-system, BlinkMacSystemFont, sans-serif";
              ctx.fillStyle = "#475467";
              ctx.textAlign = "left";
              ctx.textBaseline = "middle";
              meta.data.forEach((bar, idx) => {
                const val = Number(chart.data.datasets[0].data[idx] || 0);
                const pct = totalSrcUsd > 0 ? ((val / totalSrcUsd) * 100).toFixed(1) : "0.0";
                ctx.fillText(`${C.formatUsd(val, 2)} (${pct}%)`, bar.x + 8, bar.y);
              });
              ctx.restore();
            },
          },
        ],
        options: {
          indexAxis: "y",
          responsive: true,
          maintainAspectRatio: false,
          layout: { padding: { right: 100 } },
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: { label: (ctx) => `$${Number(ctx.parsed.x || 0).toFixed(4)} USD` } },
          },
          scales: {
            x: { beginAtZero: true, grid: { color: "#F2F4F7" }, ticks: { font: { size: 11 }, callback: (v) => "$" + Number(v).toFixed(2) } },
            y: { grid: { display: false }, ticks: { font: { size: 11.5 } } },
          },
        },
      });
    }
  }

  async function loadOverview(options) {
    const opts = options || {};
    const daysEl = activeTab === "costs" ? byId("pm-costs-days") : byId("pm-days");
    const days = Number((daysEl && daysEl.value) || 60);
    if (byId("pm-days")) byId("pm-days").value = String(days);
    if (byId("pm-costs-days")) byId("pm-costs-days").value = String(days);

    const incBf = byId("pm-include-backfill") ? byId("pm-include-backfill").checked : true;
    const qs = new URLSearchParams({
      days: String(days),
      include_backfill: incBf ? "true" : "false",
    });
    if (opts.runId) qs.set("run_id", opts.runId);
    if (opts.refresh) qs.set("refresh", "true");

    const refBtn = byId("pm-refresh-btn");
    if (refBtn) refBtn.disabled = true;
    try {
      const resp = await fetch(`/api/monitor/overview?${qs.toString()}`);
      if (!resp.ok) throw new Error(`Monitor HTTP ${resp.status}`);
      monitorData = await resp.json();
      selectedRunId = monitorData.overview ? monitorData.overview.selected_run_id : null;
      if (!gridSelectedRunId) {
        gridSelectedRunId = selectedRunId;
      }

      if (!hasExplicitStageSelection) {
        const activeRun = getActiveRun();
        const activeStages = getActiveStages(activeRun);
        const defaultId = (monitorData.overview && monitorData.overview.default_focus_stage_id) || "source_scrapers";
        selectedNode = {
          kind: "stage",
          id: resolveGraphStageId(defaultId, activeRun, activeStages),
        };
      }

      renderTopHeaderBadge();
      populateRunSelector();
      renderCompactStatusHeader();
      renderActiveIssuesStrip();
      if (activeTab === "graph") renderGraphTab();
      if (activeTab === "grid") renderRunGridTab();
      if (activeTab === "costs") renderCostsTab();
    } catch (err) {
      if (byId("ov-latest-line")) {
        byId("ov-latest-line").textContent = `Unable to load pipeline telemetry (${err && err.message ? err.message : "Network error"}).`;
      }
    } finally {
      if (refBtn) refBtn.disabled = false;
      C.refreshIcons();
    }
  }

  function wireEvents() {
    document.querySelectorAll(".pm-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.getAttribute("data-tab")));
    });

    if (byId("pm-run-select")) {
      byId("pm-run-select").addEventListener("change", (e) => {
        hasExplicitStageSelection = false;
        loadOverview({ runId: e.target.value });
      });
    }
    if (byId("pm-days")) {
      byId("pm-days").addEventListener("change", () => loadOverview({ runId: selectedRunId }));
    }
    if (byId("pm-costs-days")) {
      byId("pm-costs-days").addEventListener("change", () => loadOverview({ runId: selectedRunId }));
    }
    if (byId("pm-include-backfill")) {
      byId("pm-include-backfill").addEventListener("change", () => loadOverview({}));
    }
    document.querySelectorAll("[data-wf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        gridWorkflowFilter = btn.getAttribute("data-wf") || "ingestion";
        gridSelectedStageId = gridWorkflowFilter === "classifier" ? "classifier" : "source_scrapers";
        gridSelectedRunId = null;
        renderRunGridTab();
      });
    });
    document.querySelectorAll("[data-cost-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        costBreakdownView = btn.getAttribute("data-cost-view") || "sources";
        renderCostsTab();
      });
    });
    if (byId("pm-refresh-btn")) {
      byId("pm-refresh-btn").addEventListener("click", () => loadOverview({ runId: selectedRunId, refresh: true }));
    }
    if (byId("pm-toggle-dag-sources")) {
      byId("pm-toggle-dag-sources").addEventListener("click", () => {
        sourceGroupExpanded = !sourceGroupExpanded;
        hasExplicitGroupToggle = true;
        if (!sourceGroupExpanded && selectedNode.kind === "source") {
          selectedNode = { kind: "stage", id: "source_scrapers" };
        }
        renderGraphTab();
      });
    }
    if (byId("pm-toggle-sources-drawer")) {
      byId("pm-toggle-sources-drawer").addEventListener("click", () => {
        showSourcesDrawer = !showSourcesDrawer;
        renderGraphTab();
      });
    }
    if (byId("pm-close-sources-drawer")) {
      byId("pm-close-sources-drawer").addEventListener("click", () => {
        showSourcesDrawer = false;
        renderGraphTab();
      });
    }
    if (byId("pm-hide-inspector-btn")) {
      byId("pm-hide-inspector-btn").addEventListener("click", () => setInspectorVisible(false, true));
    }
    if (byId("pm-show-inspector-btn")) {
      byId("pm-show-inspector-btn").addEventListener("click", () => setInspectorVisible(true, true));
    }
    if (byId("pm-grid-hide-inspector")) {
      byId("pm-grid-hide-inspector").addEventListener("click", () => setGridInspectorVisible(false));
    }
    if (byId("pm-grid-show-inspector")) {
      byId("pm-grid-show-inspector").addEventListener("click", () => setGridInspectorVisible(true));
    }
    if (byId("pm-wide-log-close")) {
      byId("pm-wide-log-close").addEventListener("click", closeWideLogDrawer);
    }
    if (byId("pm-wide-log-modal")) {
      byId("pm-wide-log-modal").addEventListener("click", (e) => {
        if (e.target === byId("pm-wide-log-modal")) closeWideLogDrawer();
      });
    }
    if (byId("pm-wide-log-severity")) {
      byId("pm-wide-log-severity").addEventListener("change", async (e) => {
        if (!wideDrawerState || !wideDrawerState.filterContext || !wideDrawerState.fetchLogsFn) return;
        const sev = e.target.value || "ALL";
        const bodyEl = byId("pm-wide-log-body");
        if (bodyEl) bodyEl.innerHTML = `<div class="pm-empty-state">Loading ${esc(sev)} Cloud Logging entries...</div>`;
        try {
          const nextCtx = Object.assign({}, wideDrawerState.filterContext, { severity: sev });
          wideDrawerState.filterContext = nextCtx;
          const res = await wideDrawerState.fetchLogsFn(nextCtx);
          if (res.scope_label && byId("pm-wide-log-scope")) {
            byId("pm-wide-log-scope").textContent = res.scope_label;
            byId("pm-wide-log-scope").style.display = "inline-flex";
          }
          if (res.console_url && byId("pm-wide-log-console")) {
            byId("pm-wide-log-console").href = res.console_url;
          }
          renderWideLogEntries(res.entries || [], res.resource_summary || wideDrawerState.subtitle, res.note || "");
        } catch (err) {
          if (bodyEl) bodyEl.innerHTML = `<div class="pm-empty-state">Unable to reload logs: ${esc(err && err.message ? err.message : "Network error")}</div>`;
        }
      });
    }
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeWideLogDrawer();
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    wireEvents();
    loadOverview();
  });
})();
