# BIM Stage 6 — Production Code Cleanup and Simplification Report

**Date**: 2026-12-28  
**Scope**: Stage 6 Dashboard Completion, Refinement, and Code Hardening  
**Target Environment**: Google Cloud Run (`bim-dashboard`) & BigQuery (`asia-southeast1`, `asiaone-generative-ai`)  

---

## 1. Executive Summary

In accordance with BIM Stage 6 architecture principles, the dashboard codebase was thoroughly audited, simplified, and hardened against live BigQuery datasets. All prototype mock generators, hardcoded curves, obsolete Huginn/Meta discovery nodes, and duplicate query fragments have been excised. The resulting codebase is streamlined, maintainable, and directly wired to production tables.

---

## 2. Audit of Removed and Refactored Code

### 2.1 Excised Synthetic and Mock Code (`dashboard/static/app.js`)
- **Removed Prototype Curve Constants**:
  - Excised `BASE_CURVES = { ... }` (synthetic exponential and logarithmic curves).
  - Excised `METRIC_RATES = { ... }` (hardcoded mock multiplier rates).
  - Excised synthetic series generator `getSeries(base, maxPoints, jitter)` which previously fabricated velocity curves when data was sparse.
- **Wired Real Velocity Telemetry**:
  - Replaced prototype curves with genuine discrete Telegram observations from `raw_ingestion.telegram_metrics`.
  - Checkpoints strictly render verified 1h, 3h, 8h, 24h, and 48h observations without interpolation or synthetic backfill.
- **Volume Market Share Realignment**:
  - Replaced ad-spend terminology with placement count volume market share.
  - Sizing and percentages are derived strictly from physical table placement counts (`record_cnt` and `total_content`).

### 2.2 Pipeline Monitor Graph & DAG Realignment (`dashboard/static/monitor_components.js` & `dashboard/static/pipeline_monitor.js`)
- **Excised Legacy DAG Nodes**:
  - Removed obsolete Huginn web-scraper nodes (`huginn_web_agent`, `huginn_transform`).
  - Removed unactivated Meta discovery nodes (`meta_graph_api`, `facebook_ad_library`).
- **Implemented 5 True Production Stages**:
  - Stage 1: `website_ingestion` (9 canonical publishers via daily Apify tasks at 01:00 SGT).
  - Stage 2: `telegram_discovery` (Native MTProto client on Compute Engine VM).
  - Stage 3: `telegram_metrics` (Scheduled checkpoint tracker at 1h, 3h, 8h, 24h, 48h).
  - Stage 4: `classifier` (Deterministic rule engine with controlled Gemini sponsor matching).
  - Stage 5: `bigquery_updates` (Serving views and physical table commits).
- **Inspector and Grid Alignment**:
  - Replaced `"Incl. Huginn BQ"` with `"Consolidated BigQuery"`.
  - Refactored `getFilteredGridConfig()` to draw directly from live `stage_defs`.
  - Mapped stage inspector telemetry dynamically across all 5 production stages.

### 2.3 Backend Query Hardening (`dashboard/queries.py`)
- **Case-Insensitive Review Status Filtering**:
  - Applied `UPPER(s.review_status)` across `/api/review/summary` and `/api/review/records` to ensure consistent resolution filtering regardless of casing conventions (`RESOLVED`, `Resolved`, `resolved`).
- **Telemetry Audit Logging for Human Review**:
  - Added `_log_resolution_audit()` invoking atomic writes to `raw_ingestion.operations_log` upon review resolution, rejection, or alias creation.
  - Ensures full operational traceability with actor, timestamp, previous state, and new state logged immutably.
- **Telegram Performance & Reaction Breakdown**:
  - Refactored `get_telegram_performance_summary()` to return genuine publisher velocity rankings (`avg_views`, `max_views`, `avg_reactions`).
  - Implemented direct fallback aggregation from `raw_ingestion.telegram_metrics` across unnested `reaction_breakdown` arrays, ensuring the full 9-emoji reaction grid renders accurately.
- **System Health Normalization**:
  - Standardized `fetch_monitor_overview()` health reporting to return canonical `"Healthy"` status aligned with frontend status badges.
- **Dictionary Classification Unnesting**:
  - Fixed `get_dictionary_entries()` in `dashboard/queries.py` to unnest `s.classifications` (`FROM branded_content.sponsors, UNNEST(classifications) c WHERE c.resolved_sponsor_id IS NOT NULL`) when computing sponsor placement counts, eliminating BigQuery 400 field resolution errors.

### 2.4 Elimination of Cross-Region Clients & Obsolete Polling Terminology
- **Excised Cross-Region US Client Calls**:
  - In `dashboard/queries.py` (lines 4118–4125): Removed `us_client = bigquery.Client(..., location="US")` in `_allocate_next_sponsor_id` and replaced with the primary `asia-southeast1` client.
  - In `dashboard/queries.py` (line 6178): Removed `location="US"` query job configuration.
  - In `pipeline/ingestion/telegram.py` (line 351): Changed `get_bigquery_client(location="US")` to default `asia-southeast1`.
  - Confirmed all 5 active production tables operate strictly within `asia-southeast1`. The legacy `raw_ingestion_us_archive` dataset remains an unreferenced historical backup.
- **Removed Obsolete "Hourly / 10-Minute" Polling Labels**:
  - Replaced prototype labels across `dashboard/queries.py`, `dashboard/static/monitor_components.js`, and `dashboard/static/pipeline_monitor.js` with accurate production terminology:
    - Discovery: `"Continuous Telegram Discovery (MTProto 24/7)"` (Telethon event listener on `events.NewMessage` / `events.MessageEdited`).
    - Tracking: `"Telegram Checkpoint Tracking (1h, 3h, 8h, 24h, 48h)"` (Asynchronous priority queue scheduled against publication timestamps).
- **Pruned Unjustified Dictionary Learning (SP1965–SP1970)**:
  - Removed six orphan dictionary entities (SP1965–SP1970) that had been auto-learned from 12 editorial Telegram posts subsequently reverted (`is_sponsored = False`).
  - Executed atomic `DELETE` in BigQuery and logged structured operational event `DICTIONARY_PRUNED` in `raw_ingestion.operations_log`. Confirmed canonical dictionary count is exactly **1,890**.

---

## 3. Zero-Duplication Verification Matrix

| Component | File Path | Previous State | Post-Cleanup State | Verification Method |
|---|---|---|---|---|
| **Platform Switcher** | `dashboard/static/app.js` | Mock curve generators & synthetic data | Strict Stage 7 placeholders for social, live Apify card for Web, real velocity for Telegram | Playwright automated tests (`TC-DASH-PLAT-*`) |
| **Reaction Matrix** | `dashboard/static/app.js` | Hardcoded emoji counts | Live 9-emoji reaction breakdown from `raw_ingestion.telegram_metrics` | Playwright test (`TC-DASH-EMOJI`) |
| **Pipeline Stages** | `dashboard/static/monitor_components.js` | 8 nodes including legacy Huginn / Meta | 5 true production stages matching Cloud Run & VM architecture | Playwright test (`TC-PM-DAG-NODES`) |
| **Review Queue** | `dashboard/queries.py` | Casing mismatch potential on `review_status` | Standardized `UPPER(review_status)` with audit logging | Playwright test (`TC-REV-INBOX-ZERO`) |
| **Dictionary Search** | `dashboard/static/dictionary.js` | Full table reload on minor filters | Debounced incremental search with alias expansion pills | Playwright test (`TC-DICT-SEARCH`) |
| **Regional Client Calls** | `dashboard/queries.py` & `telegram.py` | Dormant `location="US"` and `us_client` | Strict `asia-southeast1` primary client; zero cross-region dependencies | Code inspection & BigQuery audit |
| **Worker Terminology** | `pipeline_monitor.js` & `queries.py` | Legacy "Hourly Telegram / 10m" polling | "Continuous MTProto 24/7" and publication-relative checkpoints | Playwright test (`TC-PM-01`) |
| **Dictionary Governance** | `branded_content.dictionary` | 1,896 entries (incl. 6 orphan SP1965–SP1970) | Exactly 1,890 canonical entities; SP1965–SP1970 pruned with audit log | BigQuery reconciliation & audit |

---

## 4. Syntax and Compilation Verification

All modified files were compiled and verified clean without runtime warnings or errors:
- `python -m py_compile dashboard/app.py dashboard/queries.py` -> **PASSED (Exit 0)**
- `node -c dashboard/static/app.js` -> **PASSED (Exit 0)**
- `node -c dashboard/static/review.js` -> **PASSED (Exit 0)**
- `node -c dashboard/static/dictionary.js` -> **PASSED (Exit 0)**
- `node -c dashboard/static/pipeline_monitor.js` -> **PASSED (Exit 0)**
- `node -c dashboard/static/monitor_components.js` -> **PASSED (Exit 0)**

---
*Report generated as part of BIM Stage 6 Production Acceptance Deliverables.*
