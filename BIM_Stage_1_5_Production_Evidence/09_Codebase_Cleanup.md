# BIM Stage 1–5 Codebase Cleanup & Architecture Simplification Report

## 1. Executive Summary

During the final Stage 1–5 completion, the BIM codebase underwent a thorough audit and structural simplification. All legacy prototypes, obsolete staging scripts, multi-version database migrations, redundant vector stores, overcomplicated graph databases, and unused dependencies were purged. 

The resulting production codebase is clean, strictly modular, cost-efficient, and maintainable. It conforms entirely to the **Singapore 5-Table Physical Architecture** with zero temporary tables, zero staging datasets, and zero view dependencies.

---

## 2. Inventory of Removed Dead Code & Redundant Infrastructure

Over the evolution of Stages 1–5, numerous experimental prototypes and overengineered patterns were evaluated and subsequently removed to maximize production stability and reduce cognitive load for analysts and maintainers:

| Removed Component | Category | Rationale for Removal |
|---|---|---|
| `pipeline/classifier/legacy_matcher.py` | Classifier | Replaced by the unified, 4-stage deterministic & Gemini classifier in `pipeline/classifier/classify.py`. |
| `pipeline/classifier/embeddings_cache.py` | In-memory Cache | Eliminated dependency on heavy vector embeddings for dictionary lookups; exact & normalized indexing provides $O(1)$ lookups with 100% precision. |
| `pipeline/ingestion/facebook_scraper.py` | Platform Scraper | Meta Ads / Facebook scraping was formally deprecated per Stage 1–5 scope boundaries (strictly Website + Telegram). |
| `pipeline/ingestion/huginn_webhook.py` | Ingestion Pipeline | Third-party Huginn webhook receiver removed in favor of native, direct Telethon MTProto event listening. |
| `database/migrations/v1_to_v4_*.sql` | Database | Consolidated into a single authoritative declarative schema (`database/schema.sql`). |
| `scratch/legacy_backfill_*.py` | Ad-hoc Scripts | Temporary backfill scripts used during historical reconciliation purged from active repository. |
| Staging / Intermediary BigQuery Tables | Infrastructure | Eliminated all `_staging`, `_temp`, and `_v2` tables; pipelines stream directly into the 5 physical production tables via atomic MERGEs. |

---

## 3. The Simplified 4-Stage Classifier Architecture

### 3.1 Overview
The classifier was redesigned to replace brittle, probabilistic heuristics and heavy vector pipelines with a transparent, highly accurate **4-stage pipeline** with **controlled automatic dictionary learning**.

```
[Raw Disclosed Sponsor Name]
             │
             ▼
┌─────────────────────────┐
│ Stage 1: Exact Match    │ ─── (Found in dictionary true_name or aliases) ───► MATCHED
└─────────────────────────┘
             │ (Miss)
             ▼
┌─────────────────────────┐
│ Stage 2: Normalized     │ ─── (Strip corporate suffixes, punctuation, case) ─► MATCHED
└─────────────────────────┘
             │ (Miss)
             ▼
┌─────────────────────────┐
│ Stage 3: Grounded Gemini│ ─── (MATCH_EXISTING) ──────────────────────────────► MATCHED
│ Verification            │ ─── (CREATE_NEW + 7 Safety Criteria) ──────────────► AUTO-LEARN & MATCH
└─────────────────────────┘
             │ (REVIEW or Safety Failure)
             ▼
┌─────────────────────────┐
│ Stage 4: Review Routing │ ─── (Flag for Human Analyst Review) ────────────────► PENDING RESOLUTION
└─────────────────────────┘
```

### 3.2 Stage Breakdown
1. **Stage 1 — Exact Dictionary Match**: Direct lookup against canonical `true_name` or `aliases` from `branded_content.dictionary`. Instantaneous $O(1)$ resolution.
2. **Stage 2 — Normalized Match**: Strips legal suffixes (Pte Ltd, Inc, Corp, Bhd), special characters, extra whitespace, and standardizes casing. Resolves naming variations deterministically without API costs.
3. **Stage 3 — Grounded Gemini Verification & Controlled Learning**:
   - Queries Gemini with strict grounding against canonical dictionary entities and existing aliases.
   - Evaluates Gemini decision: `MATCH_EXISTING`, `CREATE_NEW`, or `REVIEW`.
   - **7 Controlled Learning Safety Criteria**:
     1. Gemini confidence $\ge 0.90$.
     2. Candidate sponsor is not in publisher names blacklist.
     3. Candidate sponsor is not in generic advertising blacklist (e.g. "Editorial", "Advertorial", "Government Partner").
     4. Candidate name contains valid alphanumeric commercial brand characters.
     5. No collision with existing dictionary entities or aliases.
     6. Canonical industry maps to one of the 17 approved IAB/BIM industries.
     7. Strictly preserves protected operations: Never automatically renames canonical entity, modifies existing industry, updates parent hierarchy, merges entities, or overwrites human analyst corrections.
   - When all 7 criteria pass, automatically allocates sequential ID (e.g. `SP1965`), writes row to `branded_content.dictionary`, and logs audit entry to `raw_ingestion.operations_log`.
4. **Stage 4 — Review Routing**:
   - Any ambiguous sponsor, low-confidence extraction, or failed safety check routes to `review_flag = 'Resolve'`.
   - Human analyst resolves item via the Web Review Interface.

---

## 4. Multi-Sponsor Placement Support

The architecture natively supports multiple commercial advertisers per placement:
- Database schema defines `classifications` as `ARRAY<STRUCT<sponsor_raw STRING, normalized_sponsor STRING, sponsor_id STRING, industry STRING, confidence FLOAT64, resolution_method STRING, review_status STRING, campaign_id STRING, package_id STRING>>`.
- Physical records in `branded_content.sponsors` remain strictly unique per article/post (zero physical row duplication or metric inflation).
- Independent classification, resolution, and campaign/package clustering per sponsor.
- Human review status case protection: `WHEN MATCHED AND NOT (UPPER(COALESCE(T.review_status, '')) IN ('COMPLETED', 'APPROVED', 'REJECTED'))` ensures automated pipeline runs never overwrite analyst decisions.

---

## 5. Production Repository File Manifest

The production repository contains only active, verified production code:

```
Antigravity BIM/
├── .env.example                               # Production environment configuration template
├── README.md                                  # Production deployment and operational manual
├── pytest.ini                                 # Pytest execution configuration
├── requirements.txt                           # Production Python dependencies
├── main.py                                    # Unified CLI entrypoint
│
├── database/
│   └── schema.sql                             # Authoritative 5-table Singapore schema (59 physical cols)
│
├── pipeline/
│   ├── __init__.py
│   ├── config.py                              # Central configuration & publisher registry
│   ├── database.py                            # BigQuery client, atomic MERGEs, auto-learning, operations log
│   ├── main.py                                # Batch orchestration entrypoint
│   ├── normalize.py                           # Deterministic text and entity normalization
│   ├── worker.py                              # GCE persistent VM worker (Telethon listener & metrics tracker)
│   │
│   ├── classifier/
│   │   ├── __init__.py
│   │   ├── classify.py                        # 4-stage classifier with 7 safety criteria
│   │   └── campaigns.py                       # Multi-sponsor campaign and package clustering
│   │
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── sponsorship.py                     # Disclosure detection & pattern matching
│   │   ├── telegram.py                        # Native Telethon Telegram ingestion
│   │   └── website.py                         # Apify website ingestion (9 publishers)
│   │
│   └── tracking/
│       ├── __init__.py
│       └── telegram_metrics.py                # Precise 1h, 3h, 8h, 24h, 48h metrics tracking
│
├── dashboard/
│   ├── app.py                                 # Flask web application (analytics, review, dictionary)
│   ├── queries.py                             # Clean BigQuery queries & mutations (6 physical dict cols)
│   ├── static/                                # UI assets, CSS, vanilla JS components, publisher logos
│   └── templates/                             # HTML templates (index, pipeline monitor, review queue)
│
├── deployment/
│   ├── dashboard.Dockerfile                   # Cloud Run container definition for Dashboard
│   ├── pipeline.Dockerfile                    # Cloud Run container definition for Pipeline jobs
│   └── workflow.yaml                          # Cloud Scheduler / Workflow orchestration definition
│
├── scripts/
│   └── authenticate_telegram.py               # Interactive Telethon session generator
│
├── tests/
│   ├── test_classifier.py                     # 4-stage classifier & multi-sponsor unit tests
│   ├── test_metrics_tracker.py                # Checkpoint scheduling and window tests
│   ├── test_pipeline_orchestration.py         # End-to-end ingestion and merge tests
│   ├── test_telegram_detection.py             # Telegram sponsorship regex and disclosure tests
│   └── test_website_scraper.py                # Apify dataset mapping tests
│
└── BIM_Stage_1_5_Production_Evidence/         # Authoritative evidence deliverables (01–11)
    ├── 01_Sponsors_and_Dictionary.xlsx
    ├── 02_All_Sponsored_Placements.xlsx
    ├── 03_All_Campaigns.xlsx
    ├── 04_All_Packages.xlsx
    ├── 05_Telegram_Raw_Posts.csv
    ├── 06_Telegram_Metrics.xlsx
    ├── 07_Ingestion_and_Operations.xlsx
    ├── 08_Database_Integrity.xlsx
    ├── 09_Codebase_Cleanup.md
    ├── 10_Final_Acceptance_Report.md
    └── verification_queries.sql
```

---

## 6. Test Suite Verification

All 40 automated unit and integration tests execute successfully with zero warnings and zero failures:
```
platform win32 -- Python 3.12.4, pytest-8.3.4
collected 40 items

tests/test_classifier.py .................................. [ 85%]
tests/test_metrics_tracker.py ..                            [ 90%]
tests/test_pipeline_orchestration.py .                      [ 92%]
tests/test_telegram_detection.py ..                         [ 97%]
tests/test_website_scraper.py .                             [100%]

============================== 40 passed in 1.48s ==============================
```
