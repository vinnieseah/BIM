# BIM (Branded Intelligence Monitor) — System Architecture & Operational Flow (V2.5)

## 1. System Overview & Production Baseline

- **GCP Project:** `asiaone-generative-ai` (`asia-southeast1`)
- **BigQuery Dataset:** `branded_content` (and `raw_ingestion.telegram_posts`)
- **Weekly Schedule:** Every **Monday at 00:00 SGT** (`Asia/Singapore`, `UTC+8`) via Cloud Scheduler `bim-weekly-pipeline-trigger`
- **Orchestrator:** Cloud Workflows `bim-weekly-orchestration`
- **Ingestion Job:** Cloud Run Job `bim-weekly-ingestion`
- **Classification Job:** Cloud Run Job `bim-industry-classifier` (`BIMV22Matcher`)
- **Dashboard & Pipeline Monitor:** Cloud Run Service `bim-dashboard` (`https://bim-dashboard-tloqb46lgq-as.a.run.app`)

All BIM production containers deploy using **immutable `@sha256` Artifact Registry digests** (`BIM_IMAGE_DIGEST`).

---

## 2. End-to-End Weekly Pipeline Flow

```text
Cloud Scheduler (Monday 00:00 SGT)
  └─► Cloud Workflows: bim-weekly-orchestration
        │  Assigns WORKFLOW_EXECUTION_ID & EXECUTION_TYPE ("scheduled")
        ▼
      Step 1: Cloud Run Job bim-weekly-ingestion
        ├─ Apify Preflight Check (/v2/users/me + 11 task checks, 0 paid runs)
        │    └─ Auth failure (401/403) aborts immediately with audit row (FAILED)
        ├─ Parallel Collection across 11 Sources (previous Mon 00:00 SGT -> Mon 00:00 SGT):
        │    • 9 Websites: AsiaOne, The Straits Times, CNA, Mothership,
        │      The Business Times, MustShareNews, Vulcan Post, RICE Media, 8days
        │    • Meta Ads Library (rolling refresh window since Jul 2026)
        │    • Telegram Sponsored Channels
        ├─ Stage 4 — Supplementary Huginn Discovery & URL Connector (huginn_discovery.py):
        │    • Executes automatically ONLY on scheduled Monday weekly runs (never auto-runs on manual
        │      backfills, classifier-only runs, preflight, dry-run, verification, or remediation)
        │    • Scoped strictly to the SGT weekly collection window (`lookback_days = 0`) against
        │      `huginn_social_monitoring.mastertable_articles` (joined with `articles_table`) and
        │      `huginn_social_monitoring.mastertable_posts` URL connector
        │    • Tier 1 explicit disclosure + Tier 2 live HTML verify + bounded Tier 3 Gemini verify
        │    • Respects `deleted_records` and stores clean commercial publisher/platform/format
        │      metadata without exposing internal Huginn provenance outside Pipeline Monitor
        ├─ Data Quality & Retention Gate (2026-onward SGT publication cutoff)
        ├─ Stage 5 — Atomic BigQuery MERGE -> branded_content.sponsors, branded_content.meta
        ├─ Writes branded_content.ingestion_runs audit row + telemetry_json
        │    (sources + ingestion + huginn_discovery + BigQuery bytes)
        └─ Status check in Workflow:
             • FAILED / PARTIAL_FAILURE with crash -> aborts before classifier (code 500)
             • PARTIAL_FAILURE (some sources ok) -> runs classifier on collected data, then fails Workflow loudly
        ▼
      Step 2: Cloud Run Job bim-industry-classifier (BIMV22Matcher)
        ├─ Passes PIPELINE_RUN_ID + WORKFLOW_EXECUTION_ID + EXECUTION_TYPE
        ├─ Loads authoritative dictionary (branded_content.dictionary) & target 2026+ records
        ├─ Skips previously classified records whose attribution has not changed
        ├─ Multi-tier V2.2 Matching:
        │    • Tier 1/2: Safe Exact & Contextual Disambiguation
        │    • Tier 3: Corporate/Country Stripped Match
        │    • Tier 4: Guarded RapidFuzz
        │    • Tier 5: Missing Sponsor Recovery (Gemini 2.5 Flash)
        │    • Tier 6: Grounded Gemini Dictionary / New Entity Research (Google Search Grounding)
        │    • Tier 7: Unresolved Fallback -> Human Review
        ├─ Atomic transactional update -> branded_content.industry_output
        ├─ Routes Resolve / Needs Check / Check rows -> branded_content.dashboard_review
        └─ Idempotently attaches telemetry_json.classifier onto branded_content.ingestion_runs
        ▼
      Step 3: Live Serving Layer (bim-dashboard)
        ├─ Dashboard (/) & Content Explorer (/content): live BigQuery views
        ├─ Human Review Workspace (/review): confirm, edit, add/merge sponsors, No Sponsor, Event flag (Yes/No)
        └─ Pipeline Monitor (/pipeline-monitor): read-only pipeline health, source metrics, and cost telemetry
```

---

## 3. Data Retention & Human Review Guarantees

- **2026-Onward Retention Cutoff:** Only records published at or after `2026-01-01 00:00:00 SGT` (`TIMESTAMP('2025-12-31 16:00:00+00')`) are retained and classified.
- **No Unnecessary Duplication:** Retired legacy `bim-serving-sync`, redundant local caches, and obsolete V2.1/V2.0 classifier agents are completely removed. `bim-dashboard` reads directly from authoritative BigQuery tables/views (`v_dashboard_content`, `sponsors`, `industry_output`, `dictionary`, `dashboard_review`).
- **Human Review Durability:** Records reviewed and completed (`human_review_status != 'Pending'`) are protected from accidental overwrite during routine weekly re-runs.

---

## 4. Pipeline Monitor & Operational Telemetry

- **Access Model:** Read-only `/pipeline-monitor` and `/api/monitor/overview` operate under the same standard BIM dashboard access model as `/` and `/review`, with permanent top navigation (`Dashboard | Review | Pipeline Monitor`).
- **Safety Guarantees:** Read-only operational endpoints enforce `Cache-Control: no-store, no-cache`, sanitize error responses, and never expose API keys, service credentials, Secret Manager payloads, or sensitive runtime configuration.
- **Operational & Cost Intelligence:**
  - **Apify Cost:** Actual `usageTotalUsd` reported per actor run (`Actual`, `Partial`, or `Unavailable` if older than Apify run retention — never fabricated).
  - **Vertex AI & Grounding:** Estimated from logged input, output, thinking, and cached tokens (`gemini-2.5-flash`) plus Search Grounding billed prompts (`$35 / 1,000` prompts above the shared `1,500/day` project free pool).
  - **BigQuery Scans (Consolidated Pipeline + Huginn):** BigQuery scan estimates derive from job `total_bytes_billed` (`$6.25/TiB` before monthly 1 TiB free tier), consolidating Huginn read-only queries into Pipeline BigQuery spend without double-counting; GCP billing assumptions live cleanly in Pipeline Monitor's expandable disclosure.
  - **UI & Typography Consistency:** All 4 routes (`/`, `/review`, `/content`, `/pipeline-monitor`) standardize on the Inter typography scale, consistent Lucide stroke widths (`2px`), compact asymmetric desktop Cross-market heatmaps (`~62% / ~38%`), and a valid `/favicon.ico` route.

---

## 5. Operational Recovery & Apify Token Configuration

- **Manual Backfills & Scoped Remediation:** Off-schedule recovery runs (such as `run_20261116_032125_96888c16` for Nov 9–15, 2026) are labeled `execution_type = 'manual_backfill'` and distinguished cleanly in the Pipeline Monitor from scheduled Monday `00:00 SGT` runs. On Nov 16, 2026, a scoped remediation refreshed all 105 pending review rows (101 records) plus 2 Home Team Festival records across `industry_output` and `dashboard_review` without altering completed human reviews or inserting unapproved dictionary entries, reducing pending review rows from 105 to 81.
- **Apify Runtime Credential Policy:** `bim-weekly-ingestion` retains its direct `APIFY_API_TOKEN` Cloud Run Job environment-variable configuration intentionally (`deploy/deploy.sh`). Secret Manager migration warnings have been retired.
