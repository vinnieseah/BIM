/**
 * Reusable Observability UI Components (Apache Airflow Graph & Grid inspired)
 * Domain-agnostic vanilla JS components aligned with Content Discovery Hub / BIM tokens.
 * Exposed via `window.BIMMonitorComponents`.
 */
(function (global) {
  "use strict";

  function esc(val) {
    return String(val ?? "").replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function statusMeta(status) {
    const s = String(status || "UNKNOWN").toUpperCase();
    const map = {
      PASS: { label: "Success", badgeClass: "pm-badge-pass", tileClass: "pm-tile-PASS" },
      WARN: { label: "Warning", badgeClass: "pm-badge-warn", tileClass: "pm-tile-WARN" },
      FAIL: { label: "Failed", badgeClass: "pm-badge-fail", tileClass: "pm-tile-FAIL" },
      RUNNING: { label: "Running", badgeClass: "pm-badge-running", tileClass: "pm-tile-RUNNING" },
      BLOCKED: { label: "Blocked", badgeClass: "pm-badge-blocked", tileClass: "pm-tile-BLOCKED" },
      SKIPPED: { label: "Not Required", badgeClass: "pm-badge-skipped", tileClass: "pm-tile-SKIPPED" },
      NOT_RUN: { label: "Not Run", badgeClass: "pm-badge-notrun", tileClass: "pm-tile-NOT_RUN" },
      UNAVAILABLE: { label: "Unavailable", badgeClass: "pm-badge-muted", tileClass: "pm-tile-UNKNOWN" },
      NA: { label: "Not Applicable", badgeClass: "pm-badge-na", tileClass: "pm-tile-NA" },
      INFO: { label: "Manual", badgeClass: "pm-badge-info", tileClass: "pm-tile-INFO" },
      UNKNOWN: { label: "Unknown", badgeClass: "pm-badge-muted", tileClass: "pm-tile-UNKNOWN" },
    };
    return map[s] || map.UNKNOWN;
  }

  function statusBadge(status, customLabel) {
    const meta = statusMeta(status);
    const s = String(status || "UNKNOWN").toUpperCase();
    return `<span class="pm-badge ${meta.badgeClass} pm-status-${esc(s)}"><span class="pm-badge-dot"></span>${esc(customLabel || meta.label)}</span>`;
  }

  function statusInline(status, customLabel) {
    const meta = statusMeta(status);
    const s = String(status || "UNKNOWN").toUpperCase();
    const stCls = s === "INFO" ? "PASS" : s;
    return `<span class="pm-status-inline st-${esc(stCls)}"><span class="pm-status-dot"></span><span>${esc(customLabel || meta.label)}</span></span>`;
  }

  function formatLogEntriesHtml(entries) {
    const list = Array.isArray(entries) ? entries : [];
    return list.map(function (e, idx) {
      const sevCls = esc(String(e.severity || "DEFAULT").toUpperCase());
      const traceHtml = e.stack_trace
        ? `<details style="margin-top:6px;"><summary class="pm-log-toggle">Show detail</summary><pre class="pm-log-trace">${esc(e.stack_trace)}</pre></details>`
        : "";
      const rawJsonHtml = e.raw_payload
        ? `<details style="margin-top:6px;"><summary class="pm-log-toggle is-raw">Raw JSON</summary><pre class="pm-log-trace">${esc(e.raw_payload)}</pre></details>`
        : "";
      return `
        <div class="pm-log-entry" data-log-idx="${idx}">
          <div class="pm-log-entry-head">
            <span class="pm-log-sev ${sevCls}">${sevCls}</span>
            <span>${esc(e.timestamp_sgt || "")}</span>
            ${e.source ? `<span>· ${esc(e.source)}</span>` : ""}
          </div>
          <div class="pm-log-msg">${esc(e.message || "")}</div>
          ${traceHtml}
          ${rawJsonHtml}
        </div>
      `;
    }).join("");
  }

  function formatUsd(val, digits) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "--";
    const d = typeof digits === "number" ? digits : 2;
    return "$" + Number(val).toFixed(d);
  }

  function formatDuration(sec) {
    if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "--";
    const s = Number(sec);
    if (s < 60) return s.toFixed(0) + "s";
    const mins = Math.floor(s / 60);
    const rem = Math.round(s % 60);
    return mins + "m " + String(rem).padStart(2, "0") + "s";
  }

  function formatCompactSgt(sgtStr) {
    if (!sgtStr) return "--";
    const m = String(sgtStr).match(/^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}:\d{2})/);
    if (!m) return String(sgtStr);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const mon = months[Math.max(0, Math.min(11, Number(m[2]) - 1))] || m[2];
    const day = Number(m[3]);
    return `${mon} ${day}, ${m[4]} SGT`;
  }

  function formatShortColDate(sgtStr) {
    if (!sgtStr) return "--";
    const m = String(sgtStr).match(/^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}:\d{2})/);
    if (!m) return String(sgtStr).slice(0, 10);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const mon = months[Math.max(0, Math.min(11, Number(m[2]) - 1))] || m[2];
    return `${mon} ${Number(m[3])} ${m[4]}`;
  }

  function refreshIcons() {
    if (global.lucide && typeof global.lucide.createIcons === "function") {
      global.lucide.createIcons();
    }
  }

  /**
   * Compute clean source node display status + one concise operational note.
   */
  function _sourceNodePresentation(src) {
    const rawSt = String(src.status || "UNKNOWN").toUpperCase();
    if (rawSt === "SKIPPED") {
      return { statusCode: "SKIPPED", sub: "Not Required" };
    }
    if (rawSt === "NOT_RUN") {
      return { statusCode: "NOT_RUN", sub: "Not Run" };
    }
    if (rawSt === "UNAVAILABLE") {
      return { statusCode: "UNAVAILABLE", sub: "Telemetry N/A" };
    }
    const elig = src.eligible_sponsored !== null && src.eligible_sponsored !== undefined ? Number(src.eligible_sponsored) : null;
    const med = src.baseline_median_records;
    const suff = Boolean(src.baseline_sufficient_history);
    const zeroAnomaly = rawSt === "SUCCEEDED_ZERO" && suff && med !== null && med >= 3;
    const dropWarn = rawSt === "SUCCEEDED" && elig !== null && suff && med !== null && med >= 4 && elig <= med * 0.5;
    let statusCode = "PASS";
    let sub = elig !== null ? `${elig} eligible` : "--";
    if (rawSt === "FAILED") {
      statusCode = "FAIL";
      sub = "Failed";
    } else if (zeroAnomaly) {
      statusCode = "WARN";
      sub = `0 items (med ${med})`;
    } else if (dropWarn) {
      statusCode = "WARN";
      sub = `${elig} items (med ${med})`;
    } else if (rawSt === "SUCCEEDED_ZERO") {
      statusCode = "PASS";
      sub = "0 items";
    } else if (!rawSt.startsWith("SUCCEEDED")) {
      statusCode = "UNKNOWN";
      sub = rawSt;
    }
    return { statusCode: statusCode, sub: sub };
  }

  /**
   * Interactive Layered DAG Canvas Renderer (Pan, Zoom, Fit-to-View, Task Groups, SVG Edges).
   * @param {HTMLElement} container
   * @param {Object} options - {
   *   stages, sources, executionType, isLatestView, isStandaloneClassifier,
   *   classifierAttached, selectedNodeKey ("stage:id"|"source:pub"),
   *   sourceGroupExpanded, onSelectNode, onToggleSourceGroup
   * }
   */
  function renderPipelineGraph(container, options) {
    if (!container) return;
    const stages = Array.isArray(options && options.stages) ? options.stages : [];
    const sources = Array.isArray(options && options.sources) ? options.sources : [];
    const isLatestView = options && options.isLatestView !== false;
    const isStandaloneClf = Boolean(options && options.isStandaloneClassifier);
    const classifierAttached = Boolean(options && options.classifierAttached);
    const sourceExpanded = Boolean(options && options.sourceGroupExpanded) && !isStandaloneClf;
    const selectedKey = (options && options.selectedNodeKey) || "";

    if (!stages.length) {
      container.innerHTML = `<div class="pm-empty-state" style="margin:24px;">No stage telemetry available for this execution.</div>`;
      return;
    }

    const byId = {};
    stages.forEach(function (s) { byId[s.stage_id] = s; });

    // Build deterministic compact DAG world geometry (~90–96% initial desktop fit)
    const NW = 156;
    const NH = 50;
    const SW = 142;
    const SH = 44;

    const groups = [];
    const nodes = [];
    const edges = [];

    function addStageNode(stageId, labelOverride, x, y, extra) {
      const st = byId[stageId];
      if (!st) return null;
      const nodeStatus = String((extra && extra.statusOverride) || st.status || "UNKNOWN").toUpperCase();
      const nodeSub = (extra && extra.subOverride) || st.summary || "--";
      const node = {
        key: "stage:" + stageId,
        kind: "stage",
        id: stageId,
        label: labelOverride || st.stage || stageId,
        status: nodeStatus,
        sub: nodeSub,
        x: x,
        y: y,
        w: (extra && extra.w) || NW,
        h: (extra && extra.h) || NH,
        dimmed: Boolean(extra && extra.dimmed) || nodeStatus === "SKIPPED",
        expandableGroup: Boolean(extra && extra.expandableGroup),
      };
      nodes.push(node);
      return node;
    }

    if (byId.website_ingestion || byId.telegram_discovery) {
      // Production Ingestion & Serving Pipeline (Parallel Execution DAG)
      const X0 = 24;
      const X1 = 280;
      const X2 = 560;
      
      const Y_web = 36;
      const Y_tg = 96;
      const Y_clf = 66;
      const Y_bq = 66;
      const Y_met = 156;

      groups.push({
        id: "g_ing",
        label: "Production Ingestion & Serving Pipeline (Parallel Sources & Independent Tracking)",
        x: 12,
        y: 14,
        w: 800,
        h: 218,
        cls: ""
      });

      const nWeb = addStageNode("website_ingestion", "Website Ingestion (9 Apify)", X0, Y_web, { w: 220 });
      const nTg = addStageNode("telegram_discovery", "Hourly Telegram (MTProto)", X0, Y_tg, { w: 220 });
      const nClf = addStageNode("classifier", "Sponsor Classification & Grouping", X1, Y_clf, { w: 240 });
      const nBq = addStageNode("bigquery_updates", "BigQuery Updates", X2, Y_bq, { w: 190 });
      const nMet = addStageNode("telegram_metrics", "Telegram Checkpoint Tracking (10m)", X0, Y_met, { w: 220 });

      if (nWeb && nClf) edges.push({ from: nWeb, to: nClf, type: "solid", label: "articles" });
      if (nTg && nClf) edges.push({ from: nTg, to: nClf, type: "solid", label: "messages" });
      if (nClf && nBq) edges.push({ from: nClf, to: nBq, type: "solid", label: "unified" });
      if (nMet && nBq) edges.push({ from: nMet, to: nBq, type: "dashed", label: "1h-48h" });
    } else if (isStandaloneClf) {
      // Standalone Classifier Execution Workflow DAG (no fabricated ingestion path)
      groups.push({ id: "g_clf", label: "BIM V2.2 Classifier Execution", x: 18, y: 18, w: 562, h: 112, cls: "" });
      const nTrig = addStageNode("trigger", "Trigger", 34, 54, { w: 152 });
      const nClf = addStageNode("classifier", "BIM V2.2 Classifier", 214, 54, { w: 168 });
      const revSt = byId.review_routing;
      const revExecStatus = (revSt && revSt.metrics && revSt.metrics.execution_status) || (revSt && revSt.status) || "UNKNOWN";
      const revExecSub = (revSt && revSt.metrics && revSt.metrics.execution_summary) || (revSt && revSt.summary) || "--";
      const nRev = addStageNode("review_routing", "Review Routing", 410, 54, {
        w: 154,
        statusOverride: revExecStatus,
        subOverride: revExecSub,
      });
      if (nTrig && nClf) edges.push({ from: nTrig, to: nClf, type: "solid" });
      if (nClf && nRev) edges.push({ from: nClf, to: nRev, type: "solid" });

      if (isLatestView) {
        const liveX = 696;
        const liveW = 168;
        groups.push({ id: "g_live", label: "Live Operational State", x: liveX - 14, y: 18, w: liveW + 28, h: 186, cls: "is-live" });
        const pendingCnt = revSt && revSt.metrics ? revSt.metrics.live_pending_count : null;
        const liveWarn = Boolean(revSt && revSt.metrics && revSt.metrics.live_backlog_warning);
        const nDash = addStageNode("dashboard_availability", "Dashboard Serving", liveX, 54, { w: liveW });
        const nQueue = {
          key: "stage:review_queue_live",
          kind: "stage",
          id: "review_queue_live",
          label: "Review Queue (Live)",
          status: liveWarn ? "WARN" : "PASS",
          sub: pendingCnt !== null && pendingCnt !== undefined ? `${pendingCnt} pending` : "Queue clear",
          x: liveX,
          y: 132,
          w: liveW,
          h: NH,
        };
        nodes.push(nQueue);
        if (nRev) edges.push({ from: nRev, to: nQueue, type: "dashed", label: "dashboard_review", labelT: 0.54 });
        if (nRev && nDash) edges.push({ from: nRev, to: nDash, type: "dashed", label: "industry_output", labelT: 0.46 });
      }
    } else {
      // Sequential Ingestion Workflow DAG with explicit Huginn Discovery stage
      const X0 = 22;
      const X1 = 176;
      const X2 = 330;
      let XHug = 538;
      let X3 = 724;
      let grpW = 890;
      let grpH = 92;

      let sourceNodesAdded = [];
      let tgFrame = null;

      if (sourceExpanded && sources.length) {
        const websites = sources.filter(function (s) { return s.source_type === "website"; });
        const metaSrc = sources.filter(function (s) { return s.source_type === "meta"; });
        const tgSrc = sources.filter(function (s) { return s.source_type === "telegram"; });

        const gx = X2;
        const gy = 30;
        const webCols = 3;
        const webRows = Math.max(1, Math.ceil(websites.length / webCols));
        const colGap = 10;
        const rowGap = 8;
        const innerPadX = 14;
        const webGridH = webRows * SH + (webRows - 1) * rowGap;
        const gw = innerPadX * 2 + webCols * SW + (webCols - 1) * colGap;
        const metaRowY = gy + 22 + webGridH + 12;
        const gh = 22 + webGridH + 12 + SH + 14;

        tgFrame = {
          id: "g_sources",
          label: `Source Scrapers (${sources.length} parallel tasks)`,
          x: gx,
          y: gy,
          w: gw,
          h: gh,
          cls: "is-taskgroup",
          toggleAction: "collapse",
        };
        XHug = gx + gw + 26;
        X3 = XHug + 166 + 24;
        grpW = (X3 + 166 + 16) - 12;
        grpH = Math.max(114, gh + 32);

        websites.forEach(function (s, idx) {
          const rIdx = Math.floor(idx / webCols);
          const cIdx = idx % webCols;
          const pres = _sourceNodePresentation(s);
          const sn = {
            key: "source:" + s.publisher,
            kind: "source",
            id: s.publisher,
            label: s.publisher,
            status: pres.statusCode,
            sub: pres.sub,
            x: gx + innerPadX + cIdx * (SW + colGap),
            y: gy + 22 + rIdx * (SH + rowGap),
            w: SW,
            h: SH,
            dimmed: pres.statusCode === "SKIPPED",
            isSourceNode: true,
          };
          nodes.push(sn);
          sourceNodesAdded.push({ node: sn, track: "website" });
        });

        metaSrc.forEach(function (s, idx) {
          const pres = _sourceNodePresentation(s);
          const sn = {
            key: "source:" + s.publisher,
            kind: "source",
            id: s.publisher,
            label: s.publisher,
            status: pres.statusCode,
            sub: pres.sub,
            x: gx + innerPadX + idx * (SW + colGap),
            y: metaRowY,
            w: SW,
            h: SH,
            dimmed: pres.statusCode === "SKIPPED",
            isSourceNode: true,
          };
          nodes.push(sn);
          sourceNodesAdded.push({ node: sn, track: "meta" });
        });

        tgSrc.forEach(function (s, idx) {
          const pres = _sourceNodePresentation(s);
          const sn = {
            key: "source:" + s.publisher,
            kind: "source",
            id: s.publisher,
            label: s.publisher,
            status: pres.statusCode,
            sub: pres.sub,
            x: gx + innerPadX + (metaSrc.length + idx) * (SW + colGap),
            y: metaRowY,
            w: SW,
            h: SH,
            dimmed: pres.statusCode === "SKIPPED",
            isSourceNode: true,
          };
          nodes.push(sn);
          sourceNodesAdded.push({ node: sn, track: "telegram" });
        });
      }

      const rowY = sourceExpanded && tgFrame ? Math.round(tgFrame.y + tgFrame.h / 2 - NH / 2) : 42;
      const g1Label = (options && options.ingestionGroupLabel) || "Weekly Ingestion Workflow";
      groups.push({ id: "g_ing", label: g1Label, x: 12, y: 16, w: grpW, h: grpH, cls: "" });
      if (tgFrame) groups.push(tgFrame);

      const nTrig = addStageNode("trigger", "Trigger", X0, rowY, { w: 134 });
      const nPre = addStageNode("apify_preflight", "Apify Preflight", X1, rowY, { w: 134 });
      const nHug = addStageNode("huginn_discovery", "Website Discovery", XHug, rowY, { w: 164 });
      const nBq = addStageNode("bigquery_ingestion", "BigQuery Ingestion", X3, rowY, { w: 166 });

      if (nTrig && nPre) edges.push({ from: nTrig, to: nPre, type: nPre.status === "SKIPPED" ? "dim" : "solid" });

      const postScrapTarget = nHug || nBq;
      if (sourceExpanded && sourceNodesAdded.length && nPre && postScrapTarget) {
        const midLeftTargets = sourceNodesAdded.filter(function (item) {
          return item.node.x === sourceNodesAdded[0].node.x;
        });
        midLeftTargets.forEach(function (item) {
          edges.push({ from: nPre, to: item.node, type: item.node.status === "SKIPPED" ? "dim" : "solid" });
        });
        const rightEdgeX = Math.max.apply(null, sourceNodesAdded.map(function (i) { return i.node.x; }));
        sourceNodesAdded.forEach(function (item) {
          if (item.node.x === rightEdgeX || item.track === "meta" || item.track === "telegram") {
            edges.push({ from: item.node, to: postScrapTarget, type: item.node.status === "SKIPPED" ? "dim" : "solid" });
          }
        });
      } else {
        const nScrap = addStageNode("source_scrapers", "Source Scrapers", X2, rowY, { w: 186, expandableGroup: true });
        if (nPre && nScrap) edges.push({ from: nPre, to: nScrap, type: nScrap.status === "SKIPPED" ? "dim" : "solid" });
        if (nScrap && postScrapTarget) edges.push({ from: nScrap, to: postScrapTarget, type: nScrap.status === "SKIPPED" ? "dim" : "solid" });
      }
      if (nHug && nBq) edges.push({ from: nHug, to: nBq, type: nHug.status === "SKIPPED" ? "dim" : "solid" });

      // Workflow B: BIM V2.2 Classifier placed cleanly underneath Huginn + BigQuery Ingestion
      const clfY = groups[0].y + groups[0].h + 64;
      const clfX = XHug;
      const revX = X3;
      const clfW = 162;
      const clfStatusObj = byId.classifier;
      const clfLabel = (isLatestView && classifierAttached === false && clfStatusObj && clfStatusObj.status !== "UNKNOWN")
        ? "BIM V2.2 Classifier (Latest Run)"
        : "BIM V2.2 Classifier Workflow";

      const gClfW = (revX + 166 + 14) - (clfX - 14);
      groups.push({ id: "g_clf", label: clfLabel, x: clfX - 14, y: clfY - 24, w: gClfW, h: 88, cls: "" });
      const nClf = addStageNode("classifier", "BIM V2.2 Classifier", clfX, clfY, { w: 164 });

      // Review Routing node strictly shows routing execution status, separate from live backlog queue node
      const revSt = byId.review_routing;
      const revExecStatus = (revSt && revSt.metrics && revSt.metrics.execution_status) || (revSt && revSt.status) || "UNKNOWN";
      const revExecSub = (revSt && revSt.metrics && revSt.metrics.execution_summary) || (revSt && revSt.summary) || "--";
      const nRev = addStageNode("review_routing", "Review Routing", revX, clfY, {
        w: 166,
        statusOverride: revExecStatus,
        subOverride: revExecSub,
      });
      if (nClf && nRev) edges.push({ from: nClf, to: nRev, type: "solid" });

      if (nBq && nClf) {
        edges.push({
          from: nBq,
          to: nClf,
          mode: "vertical",
          type: classifierAttached ? "solid" : "dashed",
          label: classifierAttached ? "workflow handoff" : "sponsors",
          labelT: 0.30,
        });
      }

      // Group C: Live Operational State — ONLY shown on the Latest Operational Graph view
      if (isLatestView) {
        const anchorRight = Math.max(X3 + 166, revX + 166);
        const liveX = anchorRight + 116;
        const liveW = 168;
        groups.push({ id: "g_live", label: "Live Operational State", x: liveX - 14, y: 16, w: liveW + 28, h: (clfY + NH + 14) - 16, cls: "is-live" });
        const nDash = addStageNode("dashboard_availability", "Dashboard Serving", liveX, rowY, { w: liveW });
        const pendingCnt = revSt && revSt.metrics ? revSt.metrics.live_pending_count : null;
        const liveWarn = Boolean(revSt && revSt.metrics && revSt.metrics.live_backlog_warning);
        const nQueue = {
          key: "stage:review_queue_live",
          kind: "stage",
          id: "review_queue_live",
          label: "Review Queue (Live)",
          status: liveWarn ? "WARN" : "PASS",
          sub: pendingCnt !== null && pendingCnt !== undefined
            ? `${pendingCnt} pending`
            : "Queue clear",
          x: liveX,
          y: clfY,
          w: liveW,
          h: NH,
        };
        nodes.push(nQueue);

        if (nBq && nDash) edges.push({ from: nBq, to: nDash, type: "dashed", label: "sponsors", labelT: 0.56 });
        if (nRev && nDash) edges.push({ from: nRev, to: nDash, type: "dashed", label: "industry_output", labelT: 0.44 });
        if (nRev && nQueue) edges.push({ from: nRev, to: nQueue, type: "dashed", label: "dashboard_review", labelT: 0.55 });
      }
    }

    // Compute tight world bounding box
    let maxX = 400;
    let maxY = 200;
    groups.forEach(function (g) {
      maxX = Math.max(maxX, g.x + g.w + 18);
      maxY = Math.max(maxY, g.y + g.h + 18);
    });
    nodes.forEach(function (n) {
      maxX = Math.max(maxX, n.x + n.w + 18);
      maxY = Math.max(maxY, n.y + n.h + 18);
    });

    // Build SVG edges + pill labels
    const edgePathsHtml = [];
    const edgePillsHtml = [];

    edges.forEach(function (e) {
      const isVertical = e.mode === "vertical";
      let x1, y1, x2, y2, d;
      if (isVertical) {
        x1 = e.from.x + e.from.w / 2;
        y1 = e.from.y + e.from.h;
        x2 = e.to.x + e.to.w / 2;
        y2 = e.to.y;
        const cy = (y1 + y2) / 2;
        d = `M ${x1} ${y1} C ${x1} ${cy}, ${x2} ${cy}, ${x2} ${y2}`;
      } else {
        x1 = e.from.x + e.from.w;
        y1 = e.from.y + e.from.h / 2;
        x2 = e.to.x;
        y2 = e.to.y + e.to.h / 2;
        const dx = Math.max(24, Math.abs(x2 - x1) * 0.45);
        d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
      }
      const cls = e.type === "dashed" ? "pm-dag-edge-dashed" : (e.type === "dim" ? "pm-dag-edge-dim" : "pm-dag-edge-solid");
      const marker = e.type === "dashed" ? "url(#pm-arrow-dashed)" : "url(#pm-arrow-solid)";
      edgePathsHtml.push(`<path class="${cls}" d="${d}" marker-end="${marker}" />`);
      if (e.label) {
        const t = typeof e.labelT === "number" ? e.labelT : 0.5;
        const lx = x1 + (x2 - x1) * t;
        const ly = y1 + (y2 - y1) * t;
        edgePillsHtml.push(`<span class="pm-dag-edge-pill" style="left:${lx}px;top:${ly}px;">${esc(e.label)}</span>`);
      }
    });

    const groupsHtml = groups.map(function (g) {
      const toggleBtn = g.toggleAction === "collapse"
        ? `<button type="button" class="pm-dag-group-toggle" data-dag-toggle-sources="1">− Collapse</button>`
        : "";
      return `
        <div class="pm-dag-group ${esc(g.cls || "")}" style="left:${g.x}px;top:${g.y}px;width:${g.w}px;height:${g.h}px;">
          <div class="pm-dag-group-label">
            <span>${esc(g.label)}</span>
            ${toggleBtn}
          </div>
        </div>
      `;
    }).join("");

    const nodesHtml = nodes.map(function (n) {
      const realSelected = selectedKey === n.key;
      const expandPill = n.expandableGroup
        ? `<span class="pm-dag-expand-pill" role="button" tabindex="0" data-dag-toggle-sources="1" title="Expand individual source tasks">+ ${sources.length || 11}</span>`
        : "";
      return `
        <button type="button"
                class="pm-dag-node ${n.isSourceNode ? "pm-dag-source-node" : ""} st-${esc(n.status)} ${n.dimmed ? "is-dimmed" : ""} ${realSelected ? "selected" : ""}"
                style="left:${n.x}px;top:${n.y}px;width:${n.w}px;height:${n.h}px;"
                data-dag-node-kind="${esc(n.kind)}"
                data-dag-node-id="${esc(n.id)}"
                title="${esc(n.label)} — ${esc(n.sub)}">
          <div class="pm-dag-node-top">
            <span class="pm-dag-node-title">
              <span class="pm-dag-node-dot st-${esc(n.status)}"></span>
              <span class="pm-dag-name-txt">${esc(n.label)}</span>
            </span>
            ${expandPill}
          </div>
          <div class="pm-dag-node-sub">${esc(n.sub)}</div>
        </button>
      `;
    }).join("");

    container.innerHTML = `
      <div class="pm-dag-viewport ${sourceExpanded ? "is-expanded" : ""}" data-dag-viewport>
        <div class="pm-dag-controls">
          <button type="button" class="pm-dag-ctrl-btn" data-dag-zoom-out title="Zoom out" aria-label="Zoom out">
            <i data-lucide="minus" style="width:14px;height:14px;"></i>
          </button>
          <span class="pm-dag-zoom-val" data-dag-zoom-label>100%</span>
          <button type="button" class="pm-dag-ctrl-btn" data-dag-zoom-in title="Zoom in" aria-label="Zoom in">
            <i data-lucide="plus" style="width:14px;height:14px;"></i>
          </button>
          <button type="button" class="pm-dag-ctrl-btn" data-dag-fit title="Fit graph to view">
            <i data-lucide="maximize-2" style="width:13px;height:13px;"></i>
            <span>Fit</span>
          </button>
        </div>
        <div class="pm-dag-stage" data-dag-stage style="width:${maxX}px;height:${maxY}px;">
          <svg class="pm-dag-svg" width="${maxX}" height="${maxY}" viewBox="0 0 ${maxX} ${maxY}">
            <defs>
              <marker id="pm-arrow-solid" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#667085" />
              </marker>
              <marker id="pm-arrow-dashed" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#475467" />
              </marker>
            </defs>
            ${edgePathsHtml.join("")}
          </svg>
          ${groupsHtml}
          ${edgePillsHtml.join("")}
          ${nodesHtml}
        </div>
      </div>
    `;

    // Interactive Pan, Zoom & Fit-to-View state
    const vpEl = container.querySelector("[data-dag-viewport]");
    const stageEl = container.querySelector("[data-dag-stage]");
    const zoomLbl = container.querySelector("[data-dag-zoom-label]");

    const viewState = { scale: 1, tx: 16, ty: 20 };

    function applyTransform() {
      if (!stageEl) return;
      stageEl.style.transform = `translate(${viewState.tx}px, ${viewState.ty}px) scale(${viewState.scale})`;
      if (zoomLbl) zoomLbl.textContent = Math.round(viewState.scale * 100) + "%";
    }

    function fitToView() {
      if (!vpEl) return;
      const vw = vpEl.clientWidth || 960;
      const vh = vpEl.clientHeight || 330;
      const pad = 14;
      const sx = (vw - pad * 2) / maxX;
      const sy = (vh - pad * 2) / maxY;
      const fitScale = Math.max(0.45, Math.min(1.0, Math.min(sx, sy)));
      viewState.scale = fitScale;
      viewState.tx = Math.max(12, Math.round((vw - maxX * fitScale) / 2));
      viewState.ty = Math.max(18, Math.round((vh - maxY * fitScale) / 2));
      applyTransform();
    }

    fitToView();

    const zIn = container.querySelector("[data-dag-zoom-in]");
    const zOut = container.querySelector("[data-dag-zoom-out]");
    const fitBtn = container.querySelector("[data-dag-fit]");

    function zoomAroundCenter(factor) {
      if (!vpEl) return;
      const vw = vpEl.clientWidth || 900;
      const vh = vpEl.clientHeight || 480;
      const cx = vw / 2;
      const cy = vh / 2;
      const prev = viewState.scale;
      const next = Math.max(0.4, Math.min(1.75, Number((prev * factor).toFixed(3))));
      const ratio = next / prev;
      viewState.tx = cx - (cx - viewState.tx) * ratio;
      viewState.ty = cy - (cy - viewState.ty) * ratio;
      viewState.scale = next;
      applyTransform();
    }

    if (zIn) zIn.addEventListener("click", function (e) { e.stopPropagation(); zoomAroundCenter(1.18); });
    if (zOut) zOut.addEventListener("click", function (e) { e.stopPropagation(); zoomAroundCenter(0.84); });
    if (fitBtn) fitBtn.addEventListener("click", function (e) { e.stopPropagation(); fitToView(); });

    // Smooth drag-to-pan (distinguishes click < 5px from pan drag)
    if (vpEl) {
      let dragging = false;
      let startX = 0;
      let startY = 0;
      let origTx = 0;
      let origTy = 0;
      let movedDist = 0;

      vpEl.addEventListener("pointerdown", function (e) {
        if (e.target.closest(".pm-dag-controls") || e.target.closest("[data-dag-toggle-sources]")) return;
        dragging = true;
        movedDist = 0;
        startX = e.clientX;
        startY = e.clientY;
        origTx = viewState.tx;
        origTy = viewState.ty;
        vpEl.classList.add("is-panning");
      });

      global.addEventListener("pointermove", function (e) {
        if (!dragging) return;
        const dx = e.clientX - startX;
        const dy = e.clientY - startY;
        movedDist = Math.max(movedDist, Math.hypot(dx, dy));
        if (movedDist > 3) {
          viewState.tx = origTx + dx;
          viewState.ty = origTy + dy;
          applyTransform();
        }
      });

      global.addEventListener("pointerup", function () {
        if (dragging) {
          dragging = false;
          vpEl.classList.remove("is-panning");
        }
      });

      // Ctrl/Trackpad pinch zoom inside canvas
      vpEl.addEventListener("wheel", function (e) {
        if (e.ctrlKey || e.metaKey) {
          e.preventDefault();
          zoomAroundCenter(e.deltaY < 0 ? 1.1 : 0.9);
        }
      }, { passive: false });
    }

    // Wire node click & group toggle actions
    container.querySelectorAll("[data-dag-toggle-sources]").forEach(function (el) {
      el.addEventListener("click", function (e) {
        e.stopPropagation();
        if (options && typeof options.onToggleSourceGroup === "function") {
          options.onToggleSourceGroup();
        }
      });
    });

    container.querySelectorAll("[data-dag-node-id]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        if (e.target.closest("[data-dag-toggle-sources]")) return;
        const kind = btn.getAttribute("data-dag-node-kind");
        const id = btn.getAttribute("data-dag-node-id");
        if (options && typeof options.onSelectNode === "function") {
          options.onSelectNode({ kind: kind, id: id });
        }
      });
    });

    refreshIcons();
  }

  /**
   * Airflow-style Run Grid Matrix (Stage rows x Execution columns).
   * @param {HTMLElement} container
   * @param {Object} options - { stageDefs, runs, selectedRunId, selectedStageId, onSelectCell, onSelectRun }
   */
  function renderRunGridMatrix(container, options) {
    if (!container) return;
    const stageDefs = Array.isArray(options && options.stageDefs) ? options.stageDefs : [];
    const runs = Array.isArray(options && options.runs) ? options.runs : [];
    const selectedRunId = options && options.selectedRunId;
    const selectedStageId = options && options.selectedStageId;

    if (!runs.length || !stageDefs.length) {
      container.innerHTML = `<div class="pm-empty-state">No executions matched the active workflow filter and lookback range.</div>`;
      return;
    }

    const maxDuration = runs.reduce(function (acc, r) {
      return Math.max(acc, Number(r.duration_s || 0));
    }, 10);

    let html = '<div class="pm-matrix-scroll"><table class="pm-grid-table"><thead><tr>';
    html += '<th class="pm-grid-stage-col">Pipeline Task</th>';

    runs.forEach(function (r) {
      const rid = r.pipeline_run_id;
      const isRunSel = rid === selectedRunId;
      const etype = r.execution_type || "unknown";
      const tagLabel = etype === "scheduled" ? "Scheduled" : (etype === "manual_backfill" ? "Backfill" : (etype === "huginn_backfill_recovery" ? "Recovery" : (etype === "manual_classifier" ? "Classifier" : "Manual")));
      const rawDur = Number(r.duration_s || 0);
      const durPct = rawDur > 0 ? Math.max(8, Math.min(100, Math.round((rawDur / maxDuration) * 100))) : 6;
      const durText = formatDuration(r.duration_s);
      const dateShort = formatShortColDate(r.started_at_sgt);
      const tip = `${formatCompactSgt(r.started_at_sgt)} · ${tagLabel} (${r.status || ""}) · Duration: ${durText} · Window: ${r.window_sgt || "--"}`;
      html += `
        <th>
          <button type="button" class="pm-grid-run-head ${isRunSel ? "selected" : ""}" data-grid-run="${esc(rid)}" title="${esc(tip)}">
            <span class="pm-dur-track"><span class="pm-dur-bar" style="height:${durPct}%"></span></span>
            <span class="pm-run-dur-lbl">${esc(durText)}</span>
            <span class="pm-run-type-tag">${esc(tagLabel)}</span>
            <span class="pm-run-date-lbl">${esc(dateShort)}</span>
          </button>
        </th>
      `;
    });
    html += "</tr></thead><tbody>";

    stageDefs.forEach(function (sdef) {
      const sid = sdef.id;
      html += `<tr><td class="pm-grid-stage-col">${esc(sdef.name)}</td>`;
      runs.forEach(function (r) {
        const rid = r.pipeline_run_id;
        const stObj = (r.stages || []).find(function (x) { return x.stage_id === sid; }) || { status: "UNKNOWN", summary: "Unrecorded" };
        // For Trigger row, show execution launch outcome cleanly as PASS when started (trigger type is already separated into column header!)
        let displayStatus = stObj.status;
        if (sid === "trigger" && String(displayStatus).toUpperCase() === "INFO") {
          displayStatus = "PASS";
        }
        const stMeta = statusMeta(displayStatus);
        const isCellSel = rid === selectedRunId && sid === selectedStageId;
        html += `
          <td class="pm-grid-cell-td">
            <button type="button"
                    class="pm-grid-tile ${stMeta.tileClass} ${isCellSel ? "selected" : ""}"
                    data-grid-cell-run="${esc(rid)}"
                    data-grid-cell-stage="${esc(sid)}"
                    title="${esc(sdef.name)} · ${esc(stMeta.label)} (${esc(stObj.summary || "")})">
            </button>
          </td>
        `;
      });
      html += "</tr>";
    });
    html += "</tbody></table></div>";
    container.innerHTML = html;

    container.querySelectorAll("[data-grid-run]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (options && typeof options.onSelectRun === "function") {
          options.onSelectRun(btn.getAttribute("data-grid-run"));
        }
      });
    });

    container.querySelectorAll("[data-grid-cell-run]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (options && typeof options.onSelectCell === "function") {
          options.onSelectCell(btn.getAttribute("data-grid-cell-run"), btn.getAttribute("data-grid-cell-stage"));
        }
      });
    });
  }

  /**
   * Reusable Cloud Logging Launcher & Viewer supporting wide drawer expansion & auto-hiding unavailable logs.
   */
  function mountLogViewer(container, options) {
    if (!container) return;
    const runId = options.runId || "";
    const stageId = options.stageId || "execution";
    const stageLabel = options.stageLabel || "Execution";
    const scopeHint = stageId === "trigger"
      ? "Workflow-level"
      : (stageId === "execution" || stageId === "all" ? "Execution-level" : "Task-specific");

    if (options.logsApplicable === false) {
      container.innerHTML = `<div style="font-size:12px;color:var(--pm-text-muted);">${esc(options.unavailableReason || "Executed locally — runtime Cloud Logging does not apply.")}</div>`;
      return;
    }

    // Compact property-panel mode: launch full wide drawer instead of squeezing logs inside ~292px inspector
    if (options.compactDrawerOnly && typeof options.onOpenWideDrawer === "function") {
      container.innerHTML = `
        <div class="pm-logs-trigger-row">
          <button type="button" class="pm-btn pm-btn-xs" data-log-open-drawer>
            <i data-lucide="file-text" style="width:13px;height:13px;"></i>
            <span>View Logs →</span>
          </button>
          <span class="pm-scope-label">${esc(scopeHint)}</span>
        </div>
        <div data-log-note style="display:none;margin-top:6px;font-size:12px;color:var(--pm-text-muted);"></div>
      `;
      refreshIcons();

      const openBtn = container.querySelector("[data-log-open-drawer]");
      const noteEl = container.querySelector("[data-log-note]");
      if (openBtn) {
        openBtn.addEventListener("click", async function () {
          openBtn.disabled = true;
          const lbl = openBtn.querySelector("span");
          if (lbl) lbl.textContent = "Loading...";
          try {
            const res = await options.fetchLogsFn({
              run_id: runId,
              stage: stageId,
              severity: "ALL",
              workflow_execution_id: options.workflowExecutionId || "",
              started_at: options.startedAtIso || "",
              completed_at: options.completedAtIso || "",
            });
            options.onOpenWideDrawer({
              title: `${stageLabel} — Cloud Logs`,
              subtitle: res.resource_summary || "",
              scopeLabel: res.scope_label || `${scopeHint} logs`,
              consoleUrl: res.console_url || "",
              entries: res.entries || [],
              note: res.available === false ? res.note : (!((res.entries || []).length) ? "No stored Cloud Logging entries in this execution window." : ""),
              filterContext: {
                runId: runId,
                stageId: stageId,
                workflowExecutionId: options.workflowExecutionId || "",
                startedAtIso: options.startedAtIso || "",
                completedAtIso: options.completedAtIso || "",
              },
              fetchLogsFn: options.fetchLogsFn,
            });
          } catch (err) {
            if (noteEl) {
              noteEl.style.display = "block";
              noteEl.textContent = `Unable to load logs (${err && err.message ? err.message : "Network error"}).`;
            }
          } finally {
            openBtn.disabled = false;
            if (lbl) lbl.textContent = "View Logs →";
          }
        });
      }
      return;
    }

    container.innerHTML = `
      <div class="pm-log-controls">
        <select class="pm-select" style="height:30px;font-size:12px;" data-log-severity>
          <option value="ALL">All Severity</option>
          <option value="WARNING">Warning+</option>
          <option value="ERROR">Errors Only</option>
        </select>
        <div style="display:flex;align-items:center;gap:6px;">
          <button type="button" class="pm-btn pm-btn-xs" data-log-load>
            <i data-lucide="file-text" style="width:13px;height:13px;"></i>
            <span>Load Logs</span>
          </button>
        </div>
      </div>
      <div data-log-output></div>
    `;
    refreshIcons();

    const controlsEl = container.querySelector(".pm-log-controls");
    const sevEl = container.querySelector("[data-log-severity]");
    const loadBtn = container.querySelector("[data-log-load]");
    const outEl = container.querySelector("[data-log-output]");

    async function doFetch() {
      const severity = sevEl ? sevEl.value : "ALL";
      outEl.innerHTML = `<div style="font-size:12px;color:var(--pm-text-muted);padding-top:4px;">Loading Cloud Logging entries...</div>`;
      try {
        const res = await options.fetchLogsFn({
          run_id: runId,
          stage: stageId,
          severity: severity,
          workflow_execution_id: options.workflowExecutionId || "",
          started_at: options.startedAtIso || "",
          completed_at: options.completedAtIso || "",
        });
        if (!res.available) {
          if (controlsEl && severity === "ALL") controlsEl.style.display = "none";
          outEl.innerHTML = `<div style="font-size:12px;color:var(--pm-text-muted);">${esc(res.note || "No runtime Cloud Logging entries available for this execution.")}</div>`;
          return;
        }
        const entries = Array.isArray(res.entries) ? res.entries : [];
        if (!entries.length) {
          if (severity === "ALL") {
            if (controlsEl) controlsEl.style.display = "none";
            outEl.innerHTML = `<div style="font-size:12px;color:var(--pm-text-muted);">No stored Cloud Logging entries for this execution window.</div>`;
          } else {
            outEl.innerHTML = `<div style="font-size:12px;color:var(--pm-text-muted);">No entries matching ${esc(severity)} severity in this window.</div>`;
          }
          return;
        }
        const rowsHtml = formatLogEntriesHtml(entries);

        const expandBtnHtml = typeof options.onOpenWideDrawer === "function"
          ? `<button type="button" class="pm-btn pm-btn-xs" data-log-expand><i data-lucide="maximize-2" style="width:12px;height:12px;"></i><span>Expand</span></button>`
          : "";
        const consoleLinkHtml = res.console_url
          ? `<a href="${esc(res.console_url)}" target="_blank" rel="noopener" style="color:var(--pm-orange);font-weight:600;text-decoration:none;white-space:nowrap;">Cloud Console ↗</a>`
          : "";

        outEl.innerHTML = `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin:6px 0 8px;font-size:12px;color:var(--pm-text-muted);">
            <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${entries.length} entries · ${esc(res.scope_label || res.resource_summary || stageLabel)}</span>
            <div style="display:flex;align-items:center;gap:10px;flex-shrink:0;">
              ${expandBtnHtml}
              ${consoleLinkHtml}
            </div>
          </div>
          <div class="pm-log-list">${rowsHtml}</div>
        `;
        const expandBtn = outEl.querySelector("[data-log-expand]");
        if (expandBtn && typeof options.onOpenWideDrawer === "function") {
          expandBtn.addEventListener("click", function () {
            options.onOpenWideDrawer({
              title: `${stageLabel} — Execution Logs`,
              subtitle: res.resource_summary || "",
              scopeLabel: res.scope_label || `${scopeHint} logs`,
              consoleUrl: res.console_url || "",
              entries: entries,
              filterContext: {
                runId: runId,
                stageId: stageId,
                workflowExecutionId: options.workflowExecutionId || "",
                startedAtIso: options.startedAtIso || "",
                completedAtIso: options.completedAtIso || "",
              },
              fetchLogsFn: options.fetchLogsFn,
            });
          });
        }
        refreshIcons();
      } catch (err) {
        outEl.innerHTML = `<div style="font-size:12px;color:#B42318;">Failed to load logs (${esc(err && err.message ? err.message : "Network error")}).</div>`;
      }
    }

    if (loadBtn) loadBtn.addEventListener("click", doFetch);
    if (sevEl) {
      sevEl.addEventListener("change", function () {
        if (outEl.querySelector(".pm-log-list") || outEl.textContent.indexOf("severity") !== -1) doFetch();
      });
    }
    if (options.autoLoad) doFetch();
  }

  global.BIMMonitorComponents = {
    esc: esc,
    statusMeta: statusMeta,
    statusBadge: statusBadge,
    statusInline: statusInline,
    formatLogEntriesHtml: formatLogEntriesHtml,
    formatUsd: formatUsd,
    formatDuration: formatDuration,
    formatCompactSgt: formatCompactSgt,
    formatShortColDate: formatShortColDate,
    refreshIcons: refreshIcons,
    renderPipelineGraph: renderPipelineGraph,
    renderRunGridMatrix: renderRunGridMatrix,
    mountLogViewer: mountLogViewer,
  };
})(window);
