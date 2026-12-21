# BIM (Branded Intelligence Monitor) — System Architecture & Operational Flow (V3.0 Baseline)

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
        ├─ Apify Preflight Check (/v2/users/me + 10 task checks, 0 paid runs)
        │    └─ Auth failure (401/403) aborts immediately with audit row (FAILED)
        ├─ Parallel Collection across 10 Canonical Sources (previous Mon 00:00 SGT -> Mon 00:00 SGT):
        │    • 9 Websites: AsiaOne, The Straits Times, CNA, Mothership,
        │      The Business Times, MustShareNews, Vulcan Post, RICE Media, 8days
        │    • Telegram Sponsored Channels
        ├─ Data Quality & Retention Gate (2026-onward SGT publication cutoff)
        ├─ Atomic BigQuery MERGE -> branded_content.sponsors
        │    • Enforces unified schema with V3.0 social extensions (nullable native post identities,
        │      sponsorship evidence, disclosure type, campaign_id, package_id)
        ├─ Writes branded_content.ingestion_runs audit row + telemetry_json
        │    (sources + ingestion + BigQuery bytes)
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
        │    • Tier 5: Canonical URL / Domain Extraction & Missing Sponsor Recovery (Gemini 2.5 Flash)
        │    • Tier 6: Grounded Gemini Dictionary / New Entity Research (Google Search Grounding)
        │    • Tier 7: Unresolved Fallback -> Human Review
        ├─ Atomic transactional update -> branded_content.industry_output
        ├─ Routes Resolve / Needs Check / Check rows -> branded_content.dashboard_review
        └─ Idempotently attaches telemetry_json.classifier onto branded_content.ingestion_runs
        ▼
      Step 3: Live Serving Layer (bim-dashboard)
        ├─ Dashboard (/) & Content Explorer (/content): live BigQuery view (v_dashboard_content)
        │    • Multi-sponsor partition fix: io_deduped partitions by record_id and resolved_sponsor_id
        │    • Package counting fix: COUNT(DISTINCT NULLIF(TRIM(package_id), '')) with nullable package_id
        │    • Platform classification: 'Website', 'Telegram', 'Facebook', 'Instagram', 'TikTok'
        │    • Format classification: 'Article', 'Post', 'Video', 'Image', 'Carousel'
        │    • Historical Meta Ads excluded from live view (archived in branded_content.meta_ads_archive)
        ├─ Human Review Workspace (/review): confirm, edit, add/merge sponsors, No Sponsor, Event flag (Yes/No)
        └─ Pipeline Monitor (/pipeline-monitor): read-only pipeline health, source metrics, and cost telemetry
```

---

## 3. Data Retention & Human Review Guarantees

- **2026-Onward Retention Cutoff:** Only records published at or after `2026-01-01 00:00:00 SGT` (`TIMESTAMP('2025-12-31 16:00:00+00')`) are retained and classified.
- **Authoritative Core Data Model:** Consists of 3 core tables plus audit/archive tables:
  - `branded_content.sponsors`: Canonical scraped content records with V3.0 social extensions.
  - `branded_content.industry_output`: Classifier & human-reviewed resolutions.
  - `branded_content.dictionary`: Authoritative sponsor master dictionary.
  - `branded_content.dashboard_review`: Operational human review queue.
  - `branded_content.deleted_records`: Tombstone table for human deletions.
  - `branded_content.meta_ads_archive`: Historical archive for retired Meta Ads records.
- **Historical Data Preservation:** Historical Meta Ads data is archived; verified website and Telegram records, sponsor identities, industry classifications, human review corrections, and deletion records are strictly preserved.
- **No Unnecessary Duplication:** Retired legacy sync scripts, Huginn discovery integrations, and obsolete classifier agents are completely removed. `bim-dashboard` reads directly from authoritative BigQuery views and tables.
- **Human Review Durability:** Records reviewed and completed (`human_review_status != 'Pending'`) are protected from accidental overwrite during routine weekly re-runs.

---

## 4. Pipeline Monitor & Operational Telemetry

- **Access Model:** Read-only `/pipeline-monitor` and `/api/monitor/overview` operate under the standard BIM dashboard access model, with permanent top navigation (`Dashboard | Review | Pipeline Monitor`).
- **4-Stage Simplified Ingestion Pipeline:**
  1. `trigger`: Workflow orchestration init
  2. `apify_preflight`: Apify credential and task availability check
  3. `source_scrapers`: Parallel execution across 10 canonical sources (9 websites + Telegram)
  4. `bigquery_ingestion`: Normalization and atomic BigQuery MERGE
- **Safety Guarantees:** Read-only operational endpoints enforce `Cache-Control: no-store, no-cache`, sanitize error responses, and never expose API keys, service credentials, Secret Manager payloads, or sensitive runtime configuration.
- **Operational & Cost Intelligence:**
  - **Apify Cost:** Actual `usageTotalUsd` reported per actor run (`Actual`, `Partial`, or `Unavailable` if older than Apify run retention).
  - **Vertex AI & Grounding:** Estimated from logged input, output, thinking, and cached tokens (`gemini-2.5-flash`) plus Search Grounding billed prompts (`$35 / 1,000` prompts above shared free pool).
  - **BigQuery Scans:** Derived from job `total_bytes_billed` (`$6.25/TiB` before monthly 1 TiB free tier).
  - **UI & Typography Consistency:** Standardized on Inter typography scale, consistent Lucide stroke widths (`2px`), and compact layout.

---

## 5. Operational Recovery & Deployment

- **Execution Types:** Scheduled Monday `00:00 SGT` runs are labeled `execution_type = 'scheduled'`. Off-schedule recovery runs are labeled `execution_type = 'manual_backfill'`.
- **Standardized Deployment:** Deployment scripts are consolidated into standard `deploy/deploy.sh` across all modules:
  - `bim-weekly-ingestion/deploy/deploy.sh`
  - `bim-industry-classifier/deploy/deploy.sh`
  - `bim-dashboard/deploy/deploy.sh`
  (obsolete root scripts `deploy_v2_2.sh` and `deploy_classifier.bat` have been removed).
