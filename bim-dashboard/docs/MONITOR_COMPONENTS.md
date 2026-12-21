# BIM Pipeline Monitor & Reusable Observability Components

## 1. Overview
The BIM Pipeline Monitor (`/pipeline-monitor`) provides an Apache Airflow-inspired observability interface (`Graph`, `Run Grid`, `Costs`) built on top of the Search & Curate / BIM design system (`#FF5A00` accent, `#EAECF0` card borders, `#1D2939` / `#667085` Inter typography, Lucide outline icons).

It connects directly to live BIM execution telemetry in `asiaone-generative-ai.branded_content`:
- **Graph tab (default)**: Interactive SVG-and-node DAG on a dotted canvas with pan, zoom (`+`/`-`/`Fit`), collapsible Stage Inspector, expandable `Source Scrapers` task group (displaying the 9 Website publishers and Telegram as 10 individual clickable nodes), solid execution edges vs. dashed BigQuery data-dependency edges (`sponsors`, `industry_output`, `dashboard_review`), and optional on-demand Source Table & Wide Log Drawer.
- **Run Grid tab**: Workflow-clean matrix (`Weekly Ingestion` displays the simplified 4-stage pipeline: `Trigger`, `Apify Preflight`, `Source Scrapers`, `BigQuery Ingestion`; `Classifier` isolates `Trigger`, `BIM V2.2 Classifier`, `Review Routing`; `All` shows execution stages without live N/A clutter), proportional duration bars with readable timing labels, task-specific metrics on cell click vs. run summary on header click, and Cloud Logging with wide modal expansion (auto-hiding empty log controls for local runs).
- **Costs tab**: Actual Apify spend only (`Actual Apify scraper spend only — excludes GCP Cloud Run, BigQuery and Vertex AI`), two summary KPIs (Period & Month-to-Date), two side-by-side compact charts (Weekly Expenditure Trend + Expenditure by Source sorted descending), and a descending-sorted By Source / By Execution breakdown across the 10 active sources.

## 2. Reusable Frontend Modules (Content Discovery Hub Ready)
To support future reuse in Content Discovery Hub without cross-service runtime coupling:
- **`static/monitor.css`**: Search & Curate / Airflow-inspired neutral tokens (`#FFFFFF`, `#F7F8FA`, `#EAECF0`, `#FF5A00` accent reserved for selected/primary actions), DAG canvas/group/node/edge styles, wide log drawer modal, Run Grid tiles, and responsive Costs chart grid.
- **`static/monitor_components.js`** (`window.BIMMonitorComponents`): Contains zero BIM-specific copy or dataset logic:
  - `renderPipelineGraph(container, { stages, sources, isLatestView, selectedNodeKey, sourceGroupExpanded, onSelectNode, onToggleSourceGroup })`
  - `renderRunGridMatrix(container, { stageDefs, runs, selectedRunId, selectedStageId, onSelectRun, onSelectCell })`
  - `mountLogViewer(container, { runId, stageId, stageLabel, logsApplicable, workflowExecutionId, startedAtIso, completedAtIso, fetchLogsFn, onOpenWideDrawer })`
  - `statusMeta(status)`, `statusBadge(status, customLabel)`, `formatUsd(val, digits)`, `formatDuration(sec)`, `formatCompactSgt(sgtStr)`, `esc(val)`

A peer service (e.g., Content Discovery Hub) can copy or serve `monitor.css` and `monitor_components.js` and supply its own stage array and `/api/monitor/logs` adapter.

## 3. Telemetry Honesty & Attribution Rules
- **Classifier Execution vs. Quality Benchmark**: On the default Latest Operational Graph view, BIM V2.2 Classifier independently resolves the latest classifier run (`latest_classifier_run_id`) so its real execution status and Cloud Logging entries are visible, while keeping benchmark precision/recall marked `Unevaluated`. Historical ingestion runs retain `Unknown` when no classifier run was attached to that historical execution.
- **Historical vs. Live Queue Separation**: `Review Routing` reports per-run `historical_routed` counts on historical rows without repeating the current live `dashboard_review` backlog; `Dashboard Availability` is evaluated live on the Graph tab and shown as `NA` (`Live check only`) on historical Run Grid rows.
- **Cloud Logging**: `GET /api/monitor/logs` queries `logging.googleapis.com/v2/entries:list` on demand with a 60s `TTLCache`, excludes `cloudaudit.googleapis.com` admin audit noise, scopes `execution` and stage queries by resource (`bim-weekly-orchestration`, `bim-weekly-ingestion`, `bim-industry-classifier`, `bim-dashboard`) and timestamps, and redacts bearer/API token patterns before returning entries.
- **Cloud Billing BigQuery Export**: Project `asiaone-generative-ai` (Billing Account `017F5E-B01248-BB07B5`) currently has no Cloud Billing BigQuery export dataset provisioned, so the Costs tab scopes cleanly to verified actual Apify spend only.
