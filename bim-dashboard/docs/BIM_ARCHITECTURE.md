# Brand Intelligence Monitor (BIM) — Full Architecture, Serving Layer, Synchronization & Performance Audit

**Date of Audit:** August 20, 2026  
**Audited Target:** Google Cloud Platform (BigQuery) Project `asiaone-generative-ai`, Datasets `branded_content` & `raw_ingestion`, FastAPI Backend (`app.py`, `bigquery_client.py`), and Frontend Dashboard/Review UIs (`app.js`, `review.js`, `content.js`).  
**Auditor:** Antigravity Advanced Coding Agent (Google DeepMind)

---

## 1. Executive Summary & Audit Context

The Brand Intelligence Monitor (BIM) is an enterprise intelligence system monitoring sponsored and branded content across 9 leading Singapore publishers (The Straits Times, CNA, The Business Times, Mothership, AsiaOne, Rice Media, MustShareNews, 8 Days, Vulcan Post) across 4 primary media channels (Website, Facebook, Instagram, Telegram).

Over several iterations, multiple data tables, incremental synchronization scripts, review queues, and in-memory caches have been introduced. This comprehensive architectural audit was commissioned to establish ground truth across the entire system prior to any broad refactoring.

### Key Audit Findings:
1. **0 BigQuery Views Exist (100% Physical Storage):** Contrary to legacy code nomenclature referencing `VIEW_NAME`, all 15 BigQuery objects are physical tables (`TABLE`). No standard or materialized views currently exist.
2. **Dual-Table Split Brain in Review Queue:** The system concurrently maintains two physical review queue tables: `branded_content.dashboard_review` (178 rows) and `branded_content.dashboard_review_queue` (178 rows). In production, record `telegram_4004177012278795` was found in a desynchronized state (`Final` in `dashboard_review` but unreviewed in `dashboard_review_queue`).
3. **Severe Query Waterfalls on Dashboard Profiles:** Profile endpoints (`/api/dashboard/publishers` and `/api/dashboard/industries`) execute **7 separate BigQuery queries sequentially**, resulting in un-cached cold response latencies of **11.6s to 13.5s**.
4. **Pre-aggregation Serving Layer Bypasses:**
   - `dashboard_content_explorer` (2,917 rows collapsed 1:1) is populated and synced during HITL save, but the explorer endpoint `/api/dashboard/content` queries the expanded table `dashboard_content` (2,990 rows) and performs live deduplication `GROUP BY record_id` on every request.
   - `dashboard_analysis_daily` (31,756 rows) holds precomputed daily aggregates for both publishers and industries, but `/api/dashboard/industries` scans raw `dashboard_content` live.
   - `dashboard_review_weekly` (121 rows) holds precomputed weekly review metrics, but `/api/review/charts` queries `dashboard_review` live.
5. **Process-Local Caching Flaw in Multi-Instance Cloud Run:** The in-memory `TTLCache` in `app.py` relies on a Python process-local integer `GLOBAL_DATA_VERSION = 1`. In a horizontally scaled Cloud Run deployment, a HITL save on Instance A increments its local version, leaving Instances B and C serving stale cached data for up to 60 minutes.
6. **Robust HITL Precedence & Tombstone Safety:** The HITL resolution logic in `bigquery_client.py` strictly enforces human precedence over automated ML predictions (`method LIKE 'human_review%'` eliminates machine classifications for that `record_id`). Record deletion correctly tombstones metadata into `branded_content.deleted_records` while keeping raw evidence in `raw_ingestion.telegram_posts` intact.

---

## 2. End-to-End System Pipeline Overview

```
 +----------------------------------------------------------------------------------------------------+
 |                                      1. DATA INGESTION STAGE                                       |
 +----------------------------------------------------------------------------------------------------+
 |  Apify Scrapers (Website 9 Publishers)  |  Apify Meta Ad Library Actor  |  Apify Telegram Scraper  |
 +-----------------------------------------+-------------------------------+--------------------------+
                                              |
                                              v
 +----------------------------------------------------------------------------------------------------+
 |                                  2. RAW INGESTION EVIDENCE LAYER                                   |
 +----------------------------------------------------------------------------------------------------+
 |  `raw_ingestion.telegram_posts` (Physical Table: 17,563 rows)                                      |
 |  - Raw unstructured Telegram message payload, views, forwards, media URLs, audit metadata          |
 |  - IMMUTABLE: Never deleted by operational deletes or HITL actions                                |
 +----------------------------------------------------------------------------------------------------+
                                              |
                                              v
 +----------------------------------------------------------------------------------------------------+
 |                                  3. BIM AUTHORITATIVE CORE LAYER                                   |
 +----------------------------------------------------------------------------------------------------+
 |  `branded_content.sponsors` (2,918 rows)                                                           |
 |  - Canonical scraped content records (URL, title, text, published_at, raw sponsors, media)         |
 |                                                                                                    |
 |  `branded_content.meta` (54 rows)                                                                  |
 |  - Meta Ad Library metadata (ad_id, spend, reach, format, publisher platforms)                     |
 |                                                                                                    |
 |  `branded_content.dictionary` (1,675 rows)                                                         |
 |  - Canonical sponsor master dictionary (`true_name`, `aliases`, `combined_name_pool`, industry)    |
 |                                                                                                    |
 |  `branded_content.industry_output` (2,981 rows)                                                    |
 |  - Model & HITL classifications (`resolved_sponsor_id`, `final_industry`, `confidence`, `method`)  |
 |                                                                                                    |
 |  `branded_content.publisher_config` (9 rows)                                                       |
 |  - Monitored publisher definitions, domain patterns, and operational status                        |
 +----------------------------------------------------------------------------------------------------+
                                              |
                                              v
 +----------------------------------------------------------------------------------------------------+
 |                                 4. DERIVED PHYSICAL SERVING LAYER                                  |
 +----------------------------------------------------------------------------------------------------+
 |  `branded_content.dashboard_content` (2,990 rows)                                                  |
 |  - Platform-expanded serving table (Website, Facebook, Instagram, Telegram) + Package IDs         |
 |                                                                                                    |
 |  `branded_content.dashboard_content_explorer` (2,917 rows)                                         |
 |  - 1:1 Content-level deduplicated table with aggregated platform/sponsor arrays                   |
 |                                                                                                    |
 |  `branded_content.dashboard_analysis_daily` (31,756 rows)                                          |
 |  - Pre-aggregated daily rollup by publisher, industry, sponsor, format, platform                  |
 |                                                                                                    |
 |  `branded_content.dashboard_review` (178 rows)                                                     |
 |  - Operational review queue holding review flags and human approval status (`human_review_status`) |
 |                                                                                                    |
 |  `branded_content.dashboard_review_weekly` (121 rows)                                              |
 |  - Pre-aggregated weekly review metrics (new vs completed)                                        |
 |                                                                                                    |
 |  `branded_content.deleted_records` (0 rows)                                                        |
 |  - Tombstone table storing metadata for records removed by human reviewers                         |
 +----------------------------------------------------------------------------------------------------+
                                              |
                                              v
 +----------------------------------------------------------------------------------------------------+
 |                                 5. APPLICATION & SERVING BACKEND                                   |
 +----------------------------------------------------------------------------------------------------+
 |  FastAPI (`app.py`) + BigQuery Data Service (`bigquery_client.py`)                                  |
 |  - In-Memory TTLCache with process-local versioning                                                |
 |  - Review API Endpoints (`/api/review/*`) & Dashboard API Endpoints (`/api/dashboard/*`)           |
 +----------------------------------------------------------------------------------------------------+
                                              |
                                              v
 +----------------------------------------------------------------------------------------------------+
 |                                     6. USER INTERFACE LAYER                                        |
 +----------------------------------------------------------------------------------------------------+
 |  Main Intelligence Dashboard (`app.js`)  |  Review & HITL Workspace (`review.js`, `content.js`)    |
 +----------------------------------------------------------------------------------------------------+
```

---

## 3. BigQuery Physical & Logical Inventory

A comprehensive live inspection of the BigQuery project `asiaone-generative-ai` verified that **no BigQuery Views or Materialized Views exist**. All 15 objects are physical tables (`TABLE`).

| Dataset | Table Name | Type | Rows | Total Bytes | Partitioning | Clustering Keys | Authoritative vs Derived | Writers | Readers | Active Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `raw_ingestion` | `telegram_posts` | TABLE | 17,563 | 24.8 MB | None | None | **Authoritative (Raw)** | `bim-weekly-ingestion` | Ingestion deduplication, forensic audit | Active |
| `branded_content` | `sponsors` | TABLE | 2,918 | 19.4 MB | `published_at` (Day) | `['publisher']` | **Authoritative (Core)** | `bim-weekly-ingestion`, HITL Delete | Serving refresh, sync scripts | Active |
| `branded_content` | `meta` | TABLE | 54 | 393 KB | `loaded_at` (Day) | `['page_name', 'display_format']` | **Authoritative (Core)** | `bim-weekly-ingestion` | Serving refresh, sync scripts | Active |
| `branded_content` | `dictionary` | TABLE | 1,675 | 145 KB | None | `['primary_industry', 'true_name']` | **Authoritative (Core)** | HITL Create Sponsor, Admin scripts | Backend sponsor search, sync, filters | Active |
| `branded_content` | `industry_output` | TABLE | 2,981 | 481 KB | `processed_at` (Day) | `['record_id', 'resolved_sponsor_id', 'final_industry', 'review_flag']` | **Authoritative (Core)** | Classification Pipeline, HITL Save Resolution | Serving refresh, sync scripts | Active |
| `branded_content` | `publisher_config` | TABLE | 9 | 122 B | None | None | **Authoritative (Config)** | Manual / Config scripts | `/api/filters`, KPI calculations | Active |
| `branded_content` | `dashboard_content` | TABLE | 2,990 | 20.5 MB | `published_at` (Day) | `['publisher', 'final_industry', 'normalized_sponsor', 'dashboard_platform']` | **Derived (Serving)** | `sync_record_to_dashboard_content`, serving rebuild | Dashboard APIs, Content Explorer | **Core Serving Table** |
| `branded_content` | `dashboard_content_explorer` | TABLE | 2,917 | 19.5 MB | None | None | **Derived (Serving)** | `sync_record_to_dashboard_content` | Currently bypassed (should serve `/api/dashboard/content`) | Underutilized Serving Table |
| `branded_content` | `dashboard_analysis_daily` | TABLE | 31,756 | 2.8 MB | None | `['primary_dimension', 'analysis_scope', 'dashboard_platform', 'content_date']` | **Derived (Serving)** | `_refresh_daily_analysis_for_dates`, full rebuild | `/api/dashboard/publishers` | Active Serving Table |
| `branded_content` | `dashboard_review` | TABLE | 178 | 1.0 MB | None | None | **Derived (Serving)** | Ingestion/Review pipeline, HITL Save, HITL Delete | Review APIs (`/api/review/*`) | **Core Review Table** |
| `branded_content` | `dashboard_review_queue` | TABLE | 178 | 924 KB | None | None | **Derived (Legacy)** | HITL Save, HITL Delete | Left joined in `get_review_queue` for `sponsors_raw` | **Redundant Dual Table** |
| `branded_content` | `dashboard_review_weekly` | TABLE | 121 | 2.9 KB | None | None | **Derived (Serving)** | `_refresh_weekly_review_aggregates` | Precomputed review metrics (currently bypassed by live query) | Underutilized Serving Table |
| `branded_content` | `deleted_records` | TABLE | 0 | 0 B | None | None | **Authoritative (Tombstone)** | HITL `delete_review_record` | Ingestion filter, Audit compliance | Active Tombstone Table |
| `branded_content` | `ingestion_runs` | TABLE | 4 | 17.9 KB | None | None | **Audit Log** | `bim-weekly-ingestion` | Monitoring, pipeline audit | Active Audit Table |
| `branded_content` | `review_events` | TABLE | 0 | 0 B | `reviewed_at` (Day) | None | **Audit Log** | HITL actions (schema defined, write not active) | Review history & accountability | Schema Ready |

---

## 4. Explicit Dependency DAG

```mermaid
graph TD
    subgraph Ingestion["Ingestion & Raw Layer"]
        A1[Apify Website Scrapers] --> T1[raw_ingestion.telegram_posts]
        A2[Apify Meta Ad Library] --> B1[branded_content.sponsors]
        A3[Apify Telegram Scraper] --> B1
        A1 --> B1
        A2 --> B2[branded_content.meta]
        A1 & A2 & A3 --> LOG1[branded_content.ingestion_runs]
    end

    subgraph Authoritative["Authoritative Master Layer"]
        B1 & B2 --> IO[branded_content.industry_output]
        DICT[branded_content.dictionary] --> IO
        CFG[branded_content.publisher_config]
    end

    subgraph Serving["Derived Physical Serving Layer"]
        B1 & B2 & IO --> DC[branded_content.dashboard_content]
        DC --> DCE[branded_content.dashboard_content_explorer]
        DC --> DAD[branded_content.dashboard_analysis_daily]
        IO & B1 --> DR[branded_content.dashboard_review]
        IO & B1 --> DRQ[branded_content.dashboard_review_queue]
        DR --> DRW[branded_content.dashboard_review_weekly]
    end

    subgraph Tombstone["Tombstone Layer"]
        HITL_DEL[HITL Delete Action] --> DEL[branded_content.deleted_records]
        DEL -.->|Excludes records during refresh| DC
        DEL -.->|Excludes records during refresh| DR
    end

    subgraph HITL["Human-in-the-Loop Feedback Loop"]
        HITL_SAVE[HITL Save Resolution] -->|1. Inserts/Updates Sponsor| DICT
        HITL_SAVE -->|2. Inserts Resolution Method='human_review%'| IO
        HITL_SAVE -->|3. Syncs Record| DC
        HITL_SAVE -->|4. Syncs Explorer| DCE
        HITL_SAVE -->|5. Recalculates Packages| DC
        HITL_SAVE -->|6. Updates Review Row| DR
        HITL_SAVE -->|7. Updates Queue Row| DRQ
        HITL_SAVE -->|8. Refreshes Daily Aggs| DAD
        HITL_SAVE -->|9. Refreshes Weekly Aggs| DRW
    end

    subgraph Backend["FastAPI Backend APIs"]
        DC --> API_DASH[/api/dashboard/*]
        DAD --> API_PUB[/api/dashboard/publishers]
        DR --> API_REV[/api/review/*]
        DICT --> API_SPON[/api/review/sponsors/*]
    end
```

### Dependency Matrix

| Source Table / Event | Dependent Downstream Tables | Update Propagation Mechanism | SLA / Frequency |
| :--- | :--- | :--- | :--- |
| `raw_ingestion.telegram_posts` | `branded_content.sponsors` | Batch MERGE (`bim-weekly-ingestion`) | Weekly / On-Demand Ingestion |
| `branded_content.sponsors` + `meta` | `industry_output` | ML Classification Batch Script | Post-Ingestion |
| `industry_output` + `sponsors` + `meta` | `dashboard_content` | SQL Rebuild / Incremental Record Sync | Post-Ingestion / Immediate on HITL |
| `dashboard_content` | `dashboard_content_explorer` | Aggregation INSERT (`GROUP BY record_id`) | Immediate on Sync |
| `dashboard_content` | `dashboard_analysis_daily` | Incremental Date Partition Delete + Insert | Immediate on Sync |
| `industry_output` + `sponsors` | `dashboard_review` | Sync script / Immediate UPDATE | Immediate on HITL Save |
| `dashboard_review` | `dashboard_review_weekly` | TRUNCATE + INSERT aggregation | Immediate on HITL Save |
| HITL Save Resolution | `dictionary` -> `industry_output` -> `dashboard_content` -> `dashboard_analysis_daily` -> `dashboard_review` | `save_resolved_sponsors_review` + `sync_record_to_dashboard_content` | Real-time (< 3s total latency) |
| HITL Delete Record | `deleted_records` (Insert) -> `sponsors`, `industry_output`, `dashboard_content`, `dashboard_review` (Delete) | `delete_review_record` | Real-time (< 2s total latency) |

---

## 5. Dashboard Serving-Layer Audit

The table below maps every UI component to its API endpoint, backend method, underlying BigQuery queries, query count, caching configuration, and latency profile.

| UI Component | API Endpoint | Backend Function | Tables Queried in BigQuery | BQ Queries per Request | Caching Mechanism | Baseline Latency | Optimization Findings & Bottlenecks |
| :--- | :--- | :--- | :--- | :---: | :--- | :---: | :--- |
| **Filter Bar (Global)** | `GET /api/filters` | `get_filter_options` | `dashboard_content`, `publisher_config`, `dictionary` | 3 | In-Memory `TTLCache` (TTL: 3600s) | 4,345 ms (cold) / < 1 ms (cached) | Runs 3 sequential queries (`MIN/MAX date`, `publisher_config`, `dictionary`). Can be consolidated into 1 query or cached indefinitely until data version bump. |
| **KPI Summary Cards** | `POST /api/dashboard/summary` | `get_kpi_summary` | `publisher_config`, `dictionary`, `dashboard_content` | 1 | `TTLCache` (keyed by filter params + data_version) | 2,383 ms (cold) / < 1 ms (cached) | Well-architected single query with CTEs (`universe`, `curr_period`, `curr_multi_sponsors`, `prev_period`). |
| **Weekly Trend Chart** | `POST /api/dashboard/weekly-trend` | `get_weekly_trend` | `dashboard_content` | 1 | `TTLCache` (keyed by filter params + data_version) | 2,152 ms (cold) / < 1 ms (cached) | Efficient single query grouped by `week_start`. |
| **Publisher Analysis Profile** | `POST /api/dashboard/publishers` | `get_publisher_analysis` | `dashboard_analysis_daily`, `dashboard_content` | **7** | `TTLCache` (keyed by filter params + data_version) | **13,505 ms (cold)** / < 1 ms (cached) | **CRITICAL BOTTLENECK:** Top publishers query uses `dashboard_analysis_daily`, but selected publisher breakdown runs **6 separate sequential queries** against `dashboard_content` (content count, package count, unique sponsors, top industries, top sponsors, format mix). |
| **Industry Analysis Profile** | `POST /api/dashboard/industries` | `get_industry_analysis` | `dashboard_content` | **7** | `TTLCache` (keyed by filter params + data_version) | **11,642 ms (cold)** / < 1 ms (cached) | **CRITICAL BOTTLENECK:** Scans raw `dashboard_content` across **7 separate sequential queries** instead of reading precomputed metrics from `dashboard_analysis_daily`. |
| **Company Spotlight** | `POST /api/dashboard/company-spotlight` | `get_company_spotlight` | `dashboard_content` | **4** | `TTLCache` (keyed by filter params + data_version) | 6,354 ms (cold) / < 1 ms (cached) | Runs 4 sequential queries (KPIs, publishers breakdown, format mix, recent content). Can be consolidated into a single multi-aggregation query. |
| **Cross-Market Heatmap** | `POST /api/dashboard/cross-market` | `get_cross_market` | `dashboard_content` | 2 | `TTLCache` (keyed by filter params + data_version) | 3,532 ms (cold) | Runs 2 queries (Industry x Publisher, Publisher x Format). |
| **Competitor Signals** | `POST /api/dashboard/competitors` | `get_competitor_signals` | `dashboard_content` | 3 | `TTLCache` (keyed by filter params + data_version) | 3,528 ms (cold) | Runs 3 queries (Top companies, longest Meta campaigns, AI market count). |
| **Content Explorer Table** | `POST /api/dashboard/content` | `get_content_explorer` | `dashboard_content` (bypasses `dashboard_content_explorer`!) | 2 | `TTLCache` (TTL: 300s) | 3,156 ms (cold) | **BYPASS:** Queries expanded table `dashboard_content` and performs live `GROUP BY record_id` and `ARRAY_AGG` instead of querying physical table `dashboard_content_explorer` (2,917 rows). |
| **Review Summary KPIs** | `GET /api/review/summary` | `get_review_summary` | `dashboard_review` | 1 | `TTLCache` (TTL: 60s) | 763 ms (cold) / < 1 ms (cached) | Single fast query scanning `dashboard_review` (178 rows). |
| **Review Charts** | `GET /api/review/charts` | `get_review_charts` | `dashboard_review` (bypasses `dashboard_review_weekly`!) | 2 | `TTLCache` (TTL: 60s) | 1,228 ms (cold) | Runs 2 queries against `dashboard_review` live instead of reading precomputed table `dashboard_review_weekly`. |
| **Review Queue Table** | `GET /api/review/queue` | `get_review_queue` | `dashboard_review`, `dashboard_review_queue`, `dictionary` (in-memory) | 3 | `TTLCache` (TTL: 60s) | 3,046 ms (cold) | Joins `dashboard_review` with `dashboard_review_queue` solely to fetch `sponsors_raw`. Loads dictionary in-memory. |
| **Sponsor Search / Duplicate Check** | `GET /api/review/sponsors/search` | `search_sponsors` | `dictionary` (Cached in-memory) | 0 (after cache warm) | In-Memory Array Cache (TTL: 3600s) | **< 1 ms** | High-performance in-memory search with exact/prefix/contains priority ranking. |

---

## 6. Identification of Serving Layer Bypasses

| Endpoint / Method | Current Target Table | Expected / Existing Optimized Serving Table | Architectural Classification | Impact & Root Cause |
| :--- | :--- | :--- | :--- | :--- |
| `get_content_explorer` (`/api/dashboard/content`) | `branded_content.dashboard_content` (2,990 rows expanded) | `branded_content.dashboard_content_explorer` (2,917 rows deduplicated) | **Incorrect Bypass** | High CPU & Latency. Performs redundant `GROUP BY record_id` and string array aggregations on every page request when `dashboard_content_explorer` already contains pre-aggregated arrays. |
| `get_industry_analysis` (`/api/dashboard/industries`) | `branded_content.dashboard_content` (7 separate queries) | `branded_content.dashboard_analysis_daily` (for top industries & share) | **Incorrect Bypass** | Severe Latency (11.6s). Scans raw content 7 times in serial when industry daily rollups already exist in `dashboard_analysis_daily`. |
| `get_review_charts` (`/api/review/charts`) | `branded_content.dashboard_review` (live aggregation) | `branded_content.dashboard_review_weekly` (pre-aggregated) | **Incorrect Bypass** | Bypasses physical pre-aggregate table `dashboard_review_weekly` which is kept up-to-date on every HITL save. |
| `get_review_queue` (`/api/review/queue`) | `dashboard_review` LEFT JOIN `dashboard_review_queue` | Single unified `dashboard_review` table | **Dual-Table Redundancy** | Dual-table dependency caused by missing `sponsors_raw` in `dashboard_review`. |

---

## 7. Serving Table Synchronization & Refresh Audit

### 7.1 Lifecycle of a HITL Save (`save_resolved_sponsors_review`)

When a reviewer saves a single or split sponsor resolution, the synchronization sequence is strictly serialized and audited:

```
[User clicks Save Resolution]
       │
       ▼
1. Dictionary Mutation (`create_new_sponsor`)
   - Checks if canonical sponsor exists (case-insensitive `true_name` or `combined_name_pool`).
   - Deduplicates and appends new aliases to `aliases` array.
   - Synchronizes `combined_name_pool` array.
   - Executes DML UPDATE or INSERT on `branded_content.dictionary`.
   - Flushes in-memory dictionary cache (`invalidate_dictionary_cache()`).
       │
       ▼
2. Authoritative Classification Mutation (`industry_output`)
   - Deletes old machine/stale rows for `record_id` from `branded_content.industry_output`.
   - Inserts 1 or more human-resolved rows with:
     * `confidence_score = 1.0`
     * `review_flag = 'Human Review'`
     * `method = 'human_review_resolved'` (or `'human_review_split'`)
     * `processed_at = CURRENT_TIMESTAMP()`
       │
       ▼
3. Targeted Serving Layer Refresh (`sync_record_to_dashboard_content`)
   - Stage 1: Deletes `record_id` from `dashboard_content` and re-inserts derived rows from `sponsors` + `meta` + `industry_output` enforcing **Absolute Human Precedence** (`NOT has_human_review OR method LIKE 'human_review%'`).
   - Stage 2: Recalculates 30-day sliding package windows for all affected `(publisher, sponsor_key)` groups.
   - Stage 3: Deletes and re-inserts aggregated row in `dashboard_content_explorer`.
   - Stage 4: Updates `dashboard_review` (`human_review_status = 'Final'`, `current_review_flag = 'Human Review'`, `human_decision = 'Approved'`).
   - Stage 5: Updates `dashboard_review_queue` (`human_reviewed = TRUE`).
   - Stage 6: Refreshes affected date partitions in `dashboard_analysis_daily`.
   - Stage 7: Refreshes `dashboard_review_weekly`.
       │
       ▼
4. Cache Invalidation
   - Calls `bump_data_version()` to invalidate in-memory `TTLCache`.
```

### 7.2 Absolute Human Precedence CTE

A critical architectural safeguard verified in `sync_record_to_dashboard_content` is the **Absolute Human Precedence** rule:
```sql
human_checked AS (
  SELECT io.*,
    LOGICAL_OR(io.method LIKE 'human_review%') OVER (PARTITION BY io.record_id) AS has_human_review
  FROM `asiaone-generative-ai.branded_content.industry_output` io
  WHERE io.record_id = @rec_id
),
industry_latest AS (
  SELECT * EXCEPT(has_human_review, row_number)
  FROM (
    SELECT *, ROW_NUMBER() OVER (
      PARTITION BY record_id, COALESCE(resolved_sponsor_id, normalized_sponsor, '')
      ORDER BY processed_at DESC
    ) AS row_number
    FROM human_checked
    WHERE NOT has_human_review OR method LIKE 'human_review%'
  ) WHERE row_number = 1
)
```
*Rationale:* If a human reviewer has resolved a record (or split it into multiple sponsors), this CTE strictly drops all automated machine predictions for that `record_id`, ensuring zero legacy/hallucinated machine output leaks into the serving layer.

---

## 8. Dual-Table Split Brain Audit: `dashboard_review` vs `dashboard_review_queue`

### Direct Comparison

| Dimension | `branded_content.dashboard_review` | `branded_content.dashboard_review_queue` |
| :--- | :--- | :--- |
| **Row Count** | 178 rows | 178 rows |
| **Primary Key** | `record_id` | `record_id` |
| **Status Column** | `human_review_status` ('Pending', 'Final') | `human_reviewed` (BOOLEAN) |
| **Flag Column** | `original_review_flag`, `current_review_flag` | `review_flag` |
| **Completed Count** | **22 rows** | **21 rows** |
| **Missing Column in other table** | Has `original_review_flag`, `human_review_status`, `human_decision`, `human_reviewed_at` | Has `sponsors_raw` (ARRAY<STRING>), `source_platform` |
| **Active Reader in Backend** | Primary source for all `/api/review/*` endpoints | Left-joined in `get_review_queue` solely for `sponsors_raw` |

### The Root Cause of Discrepancy
Record `telegram_4004177012278795` was updated in `dashboard_review` directly during an earlier migration script without an accompanying update to `dashboard_review_queue`.
**Architectural Recommendation:** Eliminate `dashboard_review_queue` entirely. Add `sponsors_raw ARRAY<STRING>` to `dashboard_review`, and migrate all readers to the single canonical table `dashboard_review`.

---

## 9. HITL Review Lifecycle & Review UI Audit

### 9.1 Canonical Review Completion Rule
The authoritative definition of a completed review across all backend APIs and frontend badge counters is:
$$	ext{Status} = \mathbf{Final} \quad \iff \quad 	ext{human\_review\_status} = 	ext{'Final'} \quad \lor \quad 	ext{current\_review\_flag} = 	ext{'Human Review'}$$

Records are categorized into three operational states:
1. **Outstanding (Needs Action):** `human_review_status != 'Final' AND current_review_flag != 'Human Review'`
2. **Resolve (Critical Action):** `original_review_flag IN ('Resolve sponsor', 'Resolve', 'Split sponsor')`
3. **Needs Check (Secondary Verification):** `original_review_flag IN ('Needs Check', 'Check')`

### 9.2 Staged Pending-State UI Behavior
The Review UI (`review.js`) implements a non-destructive staged pending state:
- When an operator matches an existing sponsor or creates an alias in the row dropdown, edits are held in memory (`pendingReviewEdits[recordId]`).
- The row displays an inline pending chip: `The Kallang Group Pte. Ltd. · Kallang +1`.
- **No extra columns are inserted, and row height remains strictly unchanged.**
- The record does **NOT** transition to `Final` or `Human Review` until the operator clicks the main **Save Resolution** button, preventing premature completion states.

---

## 10. Delete & Tombstoning Architecture

Operational content deletion follows a strict soft-delete/tombstone pattern:

```
[Operator clicks Delete on Review Record]
                   │
                   ▼
1. Extract metadata from `sponsors` and `dashboard_review` (URL, platform, publisher, date)
                   │
                   ▼
2. INSERT Tombstone into `branded_content.deleted_records`
   (record_id, content_url, source_platform, source_key, deleted_at, deleted_by, reason, notes)
                   │
                   ▼
3. DELETE from Operational Tables:
   - `branded_content.sponsors`
   - `branded_content.industry_output`
   - `branded_content.dashboard_content`
   - `branded_content.dashboard_content_explorer`
   - `branded_content.dashboard_review`
   - `branded_content.dashboard_review_queue`
                   │
                   ▼
4. PRESERVE RAW EVIDENCE:
   - `raw_ingestion.telegram_posts` is NEVER touched or deleted.
                   │
                   ▼
5. Refresh Aggregates:
   - `_refresh_daily_analysis_for_dates`
   - `_refresh_weekly_review_aggregates`
   - `bump_data_version()`
```

---

## 11. Sponsored Package Business Logic & Sliding Window Algorithm

A **Sponsored Package** represents an integrated cross-platform campaign by a sponsor with a publisher across $\ge 2$ distinct media channels (e.g. Website + Facebook/Instagram).

### The Anchored 30-Day Sliding Window Algorithm:
1. Group records by `(publisher, sponsor_key)`.
2. Filter for records spanning at least 2 distinct platforms in `('Website', 'Facebook', 'Instagram', 'Telegram')` within 30 days of each other.
3. Apply JavaScript UDF `compute_anchored_windows` in BigQuery:
   - Anchor the first window at the earliest published date $T_0$.
   - Any content published between $T_0$ and $T_0 + 30	ext{ days}$ belongs to package window $W_0$.
   - The first content item appearing at $T_1 > T_0 + 30	ext{ days}$ anchors the next package window $W_1$.
4. Generate deterministic, collision-free Package ID:
   $$	ext{package\_id} = 	ext{'pkg\_'} + 	ext{MD5}(	ext{sponsor\_key} \,\|\, 	ext{publisher} \,\|\, W_{	ext{start}})$$

---

## 12. Distributed Caching & Multi-Instance Consistency Audit

### Current Implementation Flaw:
```python
# app.py
GLOBAL_DATA_VERSION = 1

def get_data_version() -> int:
    global GLOBAL_DATA_VERSION
    return GLOBAL_DATA_VERSION

cache_key = f"{endpoint}_{hash(params)}_{get_data_version()}"
```

### Risk on Cloud Run / Kubernetes:
When deployed to multi-container environments:
1. Container A receives a HITL Save request and calls `bump_data_version()`, updating its local memory to `GLOBAL_DATA_VERSION = 2`.
2. Container B and Container C still retain `GLOBAL_DATA_VERSION = 1`.
3. Subsequent requests routed to Container B serve stale dashboard data from Container B's local cache for the remainder of its 60-minute TTL.

### Architectural Solution:
Store the global data version in a lightweight BigQuery metadata table or distributed Redis/Firestore key, or attach an `ETag` / `Last-Modified` timestamp check to invalidate all instances synchronously.

---

## 13. Auditability & Observability Architecture

The system has physical audit logging infrastructure:
1. `branded_content.ingestion_runs`: Consolidates pipeline runs, Apify task IDs, run IDs, dataset IDs, and ingested/updated/skipped stats.
2. `branded_content.deleted_records`: Captures all tombstoned records with reviewer name, timestamp, reason, and notes.
3. `branded_content.review_events` (Schema Ready): Table created with schema `(event_id, record_id, action, previous_state, new_state, reviewer, reviewed_at, notes)`.
   *Action:* Activate logging in `save_resolved_sponsors_review` to record all HITL actions for audit compliance.
4. **Proposed** `branded_content.serving_refresh_runs`: Log serving refresh runs with execution duration, affected row counts, triggering source (ingestion vs HITL), and status.

---

## 14. Performance Profiling & Root Cause Analysis

### Latency Benchmark Summary

```
Endpoint Latencies (Cold BigQuery Execution):
├─ /api/dashboard/publishers:     13,505 ms (7 sequential queries)
├─ /api/dashboard/industries:     11,642 ms (7 sequential queries)
├─ /api/dashboard/company-spotlight: 6,354 ms (4 sequential queries)
├─ /api/filters:                  4,345 ms (3 sequential queries)
├─ /api/dashboard/cross-market:    3,532 ms (2 sequential queries)
├─ /api/dashboard/competitors:     3,528 ms (3 sequential queries)
├─ /api/dashboard/content:         3,156 ms (2 sequential queries + live deduplication)
├─ /api/review/queue:              3,046 ms (3 sequential queries + dual-table join)
├─ /api/dashboard/summary:         2,383 ms (1 consolidated query)
├─ /api/dashboard/weekly-trend:    2,152 ms (1 consolidated query)
├─ /api/review/charts:             1,228 ms (2 sequential queries)
└─ /api/review/summary:              763 ms (1 query)
```

### Root Cause Analysis:
1. **Sequential Network Waterfalls:** Google Cloud BigQuery API queries take between 800ms and 1,800ms per roundtrip. Executing 7 queries sequentially in Python creates a cumulative floor of $7 	imes 1.6	ext{s} pprox 11.2	ext{s}$.
2. **Missing Pre-Aggregation Utilization:** Profile endpoints repeatedly recalculate top industries, top sponsors, and format mixes on raw rows instead of querying pre-aggregated rollups in `dashboard_analysis_daily`.

---

## 15. Target Architecture & Refactoring Roadmap

### Phase 1: Review Layer Consolidation (Zero Destructive Risk)
1. Add `sponsors_raw ARRAY<STRING>` to `branded_content.dashboard_review`.
2. Backfill `sponsors_raw` from `dashboard_review_queue` and `sponsors`.
3. Eliminate `dashboard_review_queue` from backend queries, pointing all review endpoints to `dashboard_review`.
4. Fix discrepancy for record `telegram_4004177012278795`.

### Phase 2: Serving Query Consolidation & Optimization
1. **Consolidate `/api/dashboard/publishers`:** Merge the 6 profile breakdown queries into a single consolidated CTE query returning all breakdowns in one roundtrip. Target latency: **< 1.8s**.
2. **Consolidate `/api/dashboard/industries`:** Route top industries query to `dashboard_analysis_daily` and consolidate profile breakdowns into a single query. Target latency: **< 1.8s**.
3. **Consolidate `/api/dashboard/company-spotlight`:** Merge 4 queries into 1 multi-CTE query. Target latency: **< 1.5s**.
4. **Point `/api/dashboard/content` to `dashboard_content_explorer`:** Query the pre-aggregated table directly rather than scanning `dashboard_content` with live `GROUP BY`. Target latency: **< 1.2s**.
5. **Point `/api/review/charts` to `dashboard_review_weekly`:** Direct read from the pre-aggregated weekly metrics table. Target latency: **< 400ms**.

### Phase 3: Centralized Distributed Refresh & Auditability
1. Create unified `refresh_serving_layer(record_id=None, dates=None, full_rebuild=False)`.
2. Activate `branded_content.review_events` logging on all HITL saves and deletions.
3. Create `branded_content.serving_refresh_runs` audit log table.
4. Implement distributed cache versioning (BigQuery metadata / Redis).

---

## 16. Verification & Test Protocols

Before and after executing any refactoring, run the following automated test suites:
1. **Table Consistency Suite:** `C:\ProgramDatanaconda3\python.exe test_full_audit_matrix.py`
2. **HITL Workflow & Precedence Suite:** `C:\ProgramDatanaconda3\python.exe test_review_full_workflow.py`
3. **Alias Persistence Suite:** `C:\ProgramDatanaconda3\python.exe test_alias_persistence_workflow.py`
4. **Package Calculation Verification:** `C:\ProgramDatanaconda3\python.exe validate_packages.py`
5. **Endpoint Latency Benchmark:** `C:\ProgramDatanaconda3\python.exe scratch/audit_all_endpoints.py`
