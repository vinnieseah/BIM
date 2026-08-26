# BIM System — Master Architecture, API, BigQuery & Data-Flow Engineering Reference

**Document Version**: 4.0 (Authoritative Production Reference & Master Data-Flow Architecture)  
**Verification Date**: 2026-08-26  
**GCP Project ID**: `asiaone-generative-ai`  
**GCP Region**: `asia-southeast1`  
**GitHub Repository**: [`https://github.com/vinnieseah/BIM.git`](https://github.com/vinnieseah/BIM.git)  
**Current Baseline Git Commit**: `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7`  
**Deployment Status**: **PRODUCTION BASELINE LOCKED / ALL TESTS PASS / 100% GITHUB SYNC**

---

## Table of Contents

1. [Full End-to-End Architecture](#1-full-end-to-end-architecture)
2. [Complete BigQuery Table & View Relationship Model](#2-complete-bigquery-table--view-relationship-model)
3. [Master API → Python Function → BigQuery Connection Reference](#3-master-api--python-function--bigquery-connection-reference)
4. [API Architecture & Component Relationship Diagrams](#4-api-architecture--component-relationship-diagrams)
5. [Normalisation & Classification Pipeline Flow](#5-normalisation--classification-pipeline-flow)
6. [Human-in-the-Loop (HITL) Full Data Flow & Resolution Architecture](#6-human-in-the-loop-hitl-full-data-flow--resolution-architecture)
7. [Serving Materialization & 30-Day Package Logic](#7-serving-materialization--30-day-package-logic)
8. [Scraping & Ingestion Channel Architecture](#8-scraping--ingestion-channel-architecture)
9. [Cloud Automation, Orchestration & Deployment Flow](#9-cloud-automation-orchestration--deployment-flow)
10. [Master Component & Infrastructure Inventory](#10-master-component--infrastructure-inventory)
11. [Master Field-Level Data Lineage](#11-master-field-level-data-lineage)
12. [Final "How BIM Works" Master Architecture Diagram](#12-final-how-bim-works-master-architecture-diagram)
13. [Milestone 3 Production Verification & Baseline Lock Record](#13-milestone-3-production-verification--baseline-lock-record)

---

## 1. Full End-to-End Architecture

The Brand Intelligence Monitoring (BIM) system continuously ingests, cleans, classifies, packages, reviews, and serves competitive branded content across Singapore's digital media ecosystem (News Websites, Meta Facebook/Instagram Ads, and Telegram Channels).

### 1.1 Architecture Flow

```mermaid
flowchart TD
    subgraph SOURCING["1. External Ingestion Sources"]
        W_SRC["9 Publisher Websites<br/>(Straits Times, CNA, Mothership, AsiaOne, etc.)"]
        M_SRC["Meta Ad Library<br/>(Facebook & Instagram Sponsored Ads)"]
        T_SRC["Publisher Telegram Channels<br/>(Sponsored Posts & Announcements)"]
    end

    subgraph SCRAPING["2. Apify Actor Scraping"]
        W_APIFY["Apify Scraper Tasks<br/>(9 Publisher Specific Actors)"]
        M_APIFY["Apify Meta Ad Library Actor<br/>(Task: BTfx84xdG8NwBy9q7)"]
        T_APIFY["Apify Telegram Scraper Actor<br/>(Task: 4i6f88h5pI1D20X8Z)"]
    end

    subgraph INGESTION["3. Weekly Ingestion Job (Cloud Run Job: bim-weekly-ingestion)"]
        W_PIPE["website_pipeline.py<br/>(process_website_item, clean_text)"]
        M_PIPE["meta_pipeline.py<br/>(meta_normalizer.py)"]
        T_PIPE["telegram_pipeline.py<br/>(telegram_normalizer.py)"]
        STABLE_ID["Deterministic Record ID<br/>SHA256(web / meta / telegram)"]
    end

    subgraph BQ_RAW["4. BigQuery Raw & Staging Tables"]
        BQ_SPONSORS[("branded_content.sponsors<br/>(Authoritative Raw Content)")]
        BQ_META[("branded_content.meta<br/>(Meta Ad Metadata & Lifecycle)")]
        BQ_TG_RAW[("raw_ingestion.telegram_posts<br/>(Telegram Raw Immutable Archive)")]
        BQ_INGEST_LOGS[("branded_content.ingestion_runs<br/>(Audit Run Logs)")]
    end

    subgraph CLASSIFIER["5. Industry Classifier & Normaliser (Cloud Run Job: bim-industry-classifier)"]
        ADAPTER["input_adapters.py<br/>(build_prelim_from_bigquery)"]
        STD_AGENT["StandardisationAgent<br/>(Dictionary & Alias Matching)"]
        TAXONOMY["IndustryClassificationAgent<br/>(22-Sector Strict Taxonomy)"]
        BQ_DICT[("branded_content.dictionary<br/>(Authoritative Sponsor Dictionary: 1,677 rows)")]
        BQ_IND_OUT[("branded_content.industry_output<br/>(Classification Decisions)")]
    end

    subgraph HITL["6. Human-in-the-Loop (HITL) Review"]
        BQ_REVIEW[("branded_content.dashboard_review<br/>(Review Queue & Tracking)")]
        REVIEW_UI["HITL Review Interface<br/>(/review, review.js, review.html)"]
        SAVE_RES["Multi-Job Coordinated DML<br/>(save_resolved_sponsors_review)"]
        DEL_TOMB["Soft-Delete & Tombstone<br/>(branded_content.deleted_records)"]
    end

    subgraph SERVING_LOGIC["7. Serving View & Package Engine"]
        SERV_VIEW["branded_content.v_dashboard_content<br/>(Multiplatform Unnest + 30-Day Package Clustering)"]
        SYNC_JOB["bim-serving-sync (Cloud Run Job)<br/>(serving_sync.py)"]
    end

    subgraph BQ_SERVING["8. Materialized Physical Serving Tables"]
        BQ_DC[("branded_content.dashboard_content<br/>(Analytics Serving Table)")]
        BQ_DCE[("branded_content.dashboard_content_explorer<br/>(Content Explorer Serving Table)")]
        BQ_DAD[("branded_content.dashboard_analysis_daily<br/>(Precomputed Daily Aggregates)")]
        BQ_DRW[("branded_content.dashboard_review_weekly<br/>(Weekly Review Aggregates)")]
    end

    subgraph BACKEND["9. FastAPI Backend Service (Cloud Run: bim-dashboard)"]
        API_APP["FastAPI Application<br/>(app.py - 24 Production Routes)"]
        BQ_SERVICE["BigQueryDataService<br/>(bigquery_client.py)"]
    end

    subgraph FRONTEND["10. Executive Web Client"]
        FE_DASH["Executive Dashboard<br/>(/dashboard, app.js, index.html)"]
        FE_CONT["Content Explorer<br/>(/content, content.js, content.html)"]
        FE_REV["HITL Review<br/>(/review, review.js, review.html)"]
    end

    subgraph ORCHESTRATION["11. Automation & Scheduling"]
        SCHEDULER["Cloud Scheduler<br/>(bim-weekly-pipeline-trigger: Monday 10:00 AM SGT)"]
        WORKFLOW["Cloud Workflows<br/>(bim-weekly-workflow: Sequential Orchestration)"]
    end

    %% Flow connections
    W_SRC --> W_APIFY
    M_SRC --> M_APIFY
    T_SRC --> T_APIFY

    W_APIFY --> W_PIPE
    M_APIFY --> M_PIPE
    T_APIFY --> T_PIPE

    W_PIPE --> STABLE_ID
    M_PIPE --> STABLE_ID
    T_PIPE --> STABLE_ID

    STABLE_ID --> BQ_SPONSORS
    M_PIPE --> BQ_META
    T_PIPE --> BQ_TG_RAW
    INGESTION --> BQ_INGEST_LOGS

    BQ_SPONSORS --> ADAPTER
    BQ_DICT <--> STD_AGENT
    ADAPTER --> STD_AGENT
    STD_AGENT --> TAXONOMY
    TAXONOMY --> BQ_IND_OUT
    TAXONOMY --> BQ_REVIEW

    BQ_REVIEW <--> REVIEW_UI
    REVIEW_UI --> SAVE_RES
    REVIEW_UI --> DEL_TOMB
    DEL_TOMB --> BQ_SPONSORS
    SAVE_RES --> BQ_DICT
    SAVE_RES --> BQ_IND_OUT
    SAVE_RES --> BQ_DC
    SAVE_RES --> BQ_DCE
    SAVE_RES --> BQ_REVIEW

    BQ_SPONSORS --> SERV_VIEW
    BQ_META --> SERV_VIEW
    BQ_IND_OUT --> SERV_VIEW
    SERV_VIEW --> SYNC_JOB

    SYNC_JOB --> BQ_DC
    SYNC_JOB --> BQ_DCE
    SYNC_JOB --> BQ_DAD
    SYNC_JOB --> BQ_DRW

    BQ_DC --> BQ_SERVICE
    BQ_DCE --> BQ_SERVICE
    BQ_DAD --> BQ_SERVICE
    BQ_DRW --> BQ_SERVICE
    BQ_REVIEW --> BQ_SERVICE
    BQ_DICT --> BQ_SERVICE

    BQ_SERVICE --> API_APP
    API_APP --> FE_DASH
    API_APP --> FE_CONT
    API_APP --> FE_REV

    SCHEDULER --> WORKFLOW
    WORKFLOW --> INGESTION
    WORKFLOW --> CLASSIFIER
    WORKFLOW --> SYNC_JOB
```

---

## 2. Complete BigQuery Table & View Relationship Model

The BIM BigQuery data warehouse is structured within the Google Cloud Project `asiaone-generative-ai`. The primary operational dataset is `branded_content`, supported by `raw_ingestion` for raw message payloads.

### 2.1 BigQuery Object Inventory

| BigQuery Object | Object Type | Written By | Reads From | Read By | Primary Key / Unique Granularity | Purpose | Production Role |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`branded_content.sponsors`** | TABLE | `bim-weekly-ingestion` (`main.py`) | Apify Scraping Datasets | `bim-industry-classifier`, `v_dashboard_content`, `BigQueryDataService` | `record_id` | Authoritative operational store for all ingested sponsored content items. | **Source of Truth: Raw Content** |
| **`branded_content.meta`** | TABLE | `bim-weekly-ingestion` (`meta_pipeline.py`) | Apify Meta Ad Library Dataset | `v_dashboard_content`, `serving_sync.py` | `meta_ad_id` | Stores full Meta ad metadata, lifecycle states (`ACTIVE`/`INACTIVE`), spend, and reach JSON. | **Source of Truth: Meta Ads Lifecycle** |
| **`raw_ingestion.telegram_posts`** | TABLE | `bim-weekly-ingestion` (`telegram_pipeline.py`) | Apify Telegram Dataset | None (Audited Staging Only) | `post_id` | Immutable raw storage of all scraped Telegram posts (sponsored & non-sponsored). | **Immutable Raw Archive** |
| **`branded_content.dictionary`** | TABLE | `bim-dashboard` (`create_new_sponsor`, `save_resolved_sponsors_review`) | Direct User Input / Seed Data | `bim-industry-classifier` (`StandardisationAgent`), `BigQueryDataService` (`get_dictionary_entries`, `get_filter_options`) | `sponsor_id` | Authoritative runtime registry of 1,677 canonical sponsor entities, aliases, and primary industries. | **Source of Truth: Sponsor Dictionary** |
| **`branded_content.industry_output`** | TABLE | `bim-industry-classifier` (`pipeline.py`), `bim-dashboard` (`save_resolved_sponsors_review`) | `sponsors`, `dictionary` | `v_dashboard_content`, `dashboard_review`, `serving_sync.py` | `output_id` (Unique per `record_id` + sponsor) | Classification output records containing resolved sponsor IDs, normalized sponsor names, final industry, confidence scores, and review flags. | **Source of Truth: Classification** |
| **`branded_content.dashboard_review`** | TABLE | `bim-serving-sync` (`serving_sync.py`), `bim-dashboard` (`save_resolved_sponsors_review`) | `sponsors`, `industry_output` | `bim-dashboard` (`get_review_summary`, `get_review_charts`, `get_review_queue`) | `review_item_key` (`record_id` \| sponsor) | Human-in-the-loop review queue tracking pending, critical, needs-check, and completed reviews. | **Source of Truth: Human Review State** |
| **`branded_content.deleted_records`** | TABLE | `bim-dashboard` (`delete_review_record`) | `sponsors`, `dashboard_review` | `v_dashboard_content`, `serving_sync.py`, `input_adapters.py` | `record_id` | Tombstone audit table of soft-deleted records excluded from all serving tables and classifiers. | **Source of Truth: Tombstones** |
| **`branded_content.publisher_config`** | TABLE | Database Administrator / Migrations | N/A | `v_dashboard_content`, `BigQueryDataService` (`get_filter_options`, `get_kpi_summary`) | `publisher_id` | Master configuration of 9 monitored publishers, platforms, and monitoring status. | **Configuration & Metadata** |
| **`branded_content.v_dashboard_content`** | VIEW | BigQuery SQL Engine | `sponsors`, `meta`, `industry_output`, `deleted_records` | `bim-serving-sync` (`serving_sync.py`) | `record_id` + `dashboard_platform` + `normalized_sponsor` | Unifies content, expands multiplatform channels, and computes 30-day multi-channel sponsored package clusters. | **Core Business Logic Engine** |
| **`branded_content.dashboard_content`** | TABLE | `bim-serving-sync` (`serving_sync.py`), `bim-dashboard` (`save_resolved_sponsors_review`) | `v_dashboard_content` | `BigQueryDataService` (KPI summary, weekly trend, publisher, industry, company spotlight, competitor signals) | `record_id` + `dashboard_platform` + `normalized_sponsor` | Materialized table for sub-second dashboard queries with full platform expansion and package IDs. | **Materialized Serving: Analytics** |
| **`branded_content.dashboard_content_explorer`** | TABLE | `bim-serving-sync` (`serving_sync.py`), `bim-dashboard` (`save_resolved_sponsors_review`) | `dashboard_content` | `BigQueryDataService` (`get_content_explorer`) | `record_id` | Collapsed record-level materialized table with array-aggregated platforms, sponsors, and industries. | **Materialized Serving: Content Explorer** |
| **`branded_content.dashboard_analysis_daily`** | TABLE | `bim-serving-sync` (`serving_sync.py`), `bim-dashboard` (`_refresh_daily_analysis_for_dates`) | `dashboard_content` | `BigQueryDataService` (`get_filter_options`, `get_freshness_status`) | `content_date` + `analysis_scope` + `primary_dimension` + `breakdown_type` + `breakdown_value` + `dashboard_platform` | Precomputed daily dimensional slice aggregates for ultra-fast multi-dimensional KPI lookups. | **Materialized Serving: Preaggregates** |
| **`branded_content.dashboard_review_weekly`** | TABLE | `bim-serving-sync` (`serving_sync.py`), `bim-dashboard` (`_refresh_weekly_review_aggregates`) | `dashboard_review` | `BigQueryDataService` (`get_review_charts`) | `week_start` | Precomputed weekly aggregate cohort volumes of new vs. completed HITL reviews. | **Materialized Serving: Review Trends** |
| **`branded_content.ingestion_runs`** | TABLE | `bim-weekly-ingestion` (`main.py`) | Ingestion Execution Logs | Engineering Monitoring | `pipeline_run_id` | Audit log of weekly ingestion job runs, counts, durations, and status. | **Operational Audit Log** |
| **`branded_content.serving_refresh_runs`** | TABLE | `bim-serving-sync` (`serving_sync.py`) | Serving Sync Logs | Engineering Monitoring | `run_id` | Audit log tracking physical serving table sync times and row counts. | **Operational Audit Log** |

---

### 2.2 BigQuery Data Lineage & Dependency Graph

```mermaid
flowchart TD
    subgraph INGESTION_LAYER["Ingestion & Raw Layer"]
        RAW_TG[("raw_ingestion.telegram_posts")]
        BQ_SPONSORS[("branded_content.sponsors")]
        BQ_META[("branded_content.meta")]
        BQ_INGEST_LOG[("branded_content.ingestion_runs")]
    end

    subgraph CONFIG_LAYER["Configuration & Dictionary Layer"]
        BQ_CONFIG[("branded_content.publisher_config")]
        BQ_DICT[("branded_content.dictionary")]
    end

    subgraph CLASSIFICATION_LAYER["Classification & Review Layer"]
        BQ_IND_OUT[("branded_content.industry_output")]
        BQ_REVIEW[("branded_content.dashboard_review")]
        BQ_DELETED[("branded_content.deleted_records")]
    end

    subgraph VIEW_LAYER["Unified Logical Business View Layer"]
        VIEW_CONTENT["branded_content.v_dashboard_content<br/>- Joins sponsors, meta, industry_output<br/>- Filters deleted_records<br/>- Normalizes platforms to Website/Facebook/Instagram/Telegram<br/>- Expands multiplatform records<br/>- Computes 30-Day Multi-Channel Package Clusters"]
    end

    subgraph MATERIALIZED_SERVING["Physical Serving Tables (Synchronized via bim-serving-sync)"]
        MAT_DC[("branded_content.dashboard_content")]
        MAT_DCE[("branded_content.dashboard_content_explorer")]
        MAT_DAD[("branded_content.dashboard_analysis_daily")]
        MAT_DRW[("branded_content.dashboard_review_weekly")]
        MAT_SYNC_LOG[("branded_content.serving_refresh_runs")]
    end

    subgraph API_SERVING["FastAPI Dashboard Serving (bim-dashboard)"]
        API_ANALYTICS["Executive Analytics APIs<br/>(/summary, /weekly-trend, /publishers, /industries, /company-spotlight, /cross-market, /competitors)"]
        API_EXPLORER["Content Explorer API<br/>(/content)"]
        API_HITL["HITL Review APIs<br/>(/review/summary, /review/charts, /review/queue, /review/save-resolution)"]
        API_META["Metadata & Status APIs<br/>(/filters, /health, /version)"]
    end

    %% Ingestion dependencies
    RAW_TG -.->|Filtered & Normalised| BQ_SPONSORS

    %% Classification dependencies
    BQ_SPONSORS -->|Prelim Rows| BQ_IND_OUT
    BQ_DICT <-->|Exact / Alias / Pool Match| BQ_IND_OUT
    BQ_IND_OUT -->|Sync Missing Pending Items| BQ_REVIEW

    %% View dependencies
    BQ_SPONSORS --> VIEW_CONTENT
    BQ_META --> VIEW_CONTENT
    BQ_IND_OUT --> VIEW_CONTENT
    BQ_CONFIG -.-> VIEW_CONTENT
    BQ_DELETED -.->|Exclusion Join| VIEW_CONTENT

    %% Materialization dependencies
    VIEW_CONTENT -->|Stage 1: TRUNCATE & INSERT| MAT_DC
    MAT_DC -->|Stage 2: Record Collapse ARRAY_AGG| MAT_DCE
    MAT_DC -->|Stage 3: Multi-Dimensional Slices| MAT_DAD
    BQ_REVIEW -->|Stage 4: Cohort Aggregation| MAT_DRW
    VIEW_CONTENT -.->|Audit Record| MAT_SYNC_LOG

    %% API Read Dependencies
    MAT_DC --> API_ANALYTICS
    MAT_DCE --> API_EXPLORER
    MAT_DAD --> API_META
    MAT_DRW --> API_HITL
    BQ_REVIEW --> API_HITL
    BQ_CONFIG --> API_META
    BQ_DICT --> API_HITL
    BQ_DICT --> API_META

    %% HITL Write-back Dependencies
    API_HITL ==>|Parallel Commit: UPDATE/INSERT| BQ_DICT
    API_HITL ==>|Parallel Commit: REPLACE| BQ_IND_OUT
    API_HITL ==>|Parallel Commit: SYNC| MAT_DC
    API_HITL ==>|Parallel Commit: SYNC| MAT_DCE
    API_HITL ==>|Parallel Commit: UPDATE| BQ_REVIEW
    API_HITL ==>|Soft-Delete Tombstone| BQ_DELETED
```

---

## 3. Master API → Python Function → BigQuery Connection Reference

Every production API route implemented in `bim-dashboard/app.py` is documented below.

| Method | API Endpoint | Python Function in `app.py` | Implementation in `bigquery_client.py` | Reads From (BigQuery Objects) | Writes To (BigQuery Objects) | Key Joins & Filters | Business Calculation & Transformations | Called By UI Frontend Component | Multi-Instance Cache Strategy | Endpoint Purpose |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **GET** | `/api/version` | `get_version()` | `bq_service.get_freshness_status()` | `dashboard_content`, `dashboard_analysis_daily` | *None* | Subqueries across serving tables | Extracts maximum `content_date`, `refreshed_at`, and Cloud Run `K_REVISION`. | Global Header (`app.js`, `review.js`, `content.js`) | `no-cache, no-store` | Returns deployment version, revision ID, and serving data freshness timestamp. |
| **GET** | `/api/health` | `get_health()` | `bq_service.get_freshness_status()` | `dashboard_content`, `dashboard_analysis_daily` | *None* | Subqueries across serving tables | Verifies BigQuery client connectivity and returns service status. | Cloud Run Health Check & Monitoring | `no-cache, no-store` | Kubernetes / Cloud Run readiness and liveness health probe. |
| **GET** | `/` | `serve_index()` | N/A (`FileResponse`) | *None* | *None* | N/A | Serves static file `static/index.html`. | Browser Navigation | `no-cache, no-store` | Serves Executive Analytics Dashboard single-page application. |
| **GET** | `/dashboard` | `serve_index()` | N/A (`FileResponse`) | *None* | *None* | N/A | Serves static file `static/index.html`. | Browser Navigation | `no-cache, no-store` | Serves Executive Analytics Dashboard route. |
| **GET** | `/review` | `serve_review()` | N/A (`FileResponse`) | *None* | *None* | N/A | Serves static file `static/review.html`. | Browser Navigation | `no-cache, no-store` | Serves Human-in-the-Loop Review single-page application. |
| **GET** | `/content` | `serve_content()` | N/A (`FileResponse`) | *None* | *None* | N/A | Serves static file `static/content.html`. | Browser Navigation | `no-cache, no-store` | Serves Content Explorer single-page application. |
| **GET** | `/api/filters` | `get_filters()` | `bq_service.get_filter_options()` | `dashboard_analysis_daily`, `publisher_config`, `dictionary` | *None* | 3 consolidated subqueries in 1 query job | Fetches minimum/maximum date boundaries, active monitored publishers, and canonical industry names. | Filter Bar (`app.js`, `content.js`, `dropdown.js`) | `no-cache, no-store` | Provides dropdown options for global publisher, industry, platform, and date pickers. |
| **POST** | `/api/dashboard/summary` | `get_summary(filters)` | `bq_service.get_kpi_summary(filters)` | `dashboard_content`, `publisher_config`, `dictionary` | *None* | Self-cross joins comparing current window vs. previous equivalent period | Computes Sponsored Content, Sponsored Packages, Unique Sponsors, Active Publishers, Active Industries, Multi-Publisher Sponsors, and WoW change percentages. | KPI Cards (`app.js` → `renderSummaryCards`) | `no-cache, no-store` | Calculates top-level headline KPI metrics with prior-period comparison deltas. |
| **POST** | `/api/dashboard/weekly-trend` | `get_weekly_trend(filters)` | `bq_service.get_weekly_trend(filters)` | `dashboard_content` | *None* | Date filtering partitioned by `week_start` | Aggregates distinct content item counts grouped by Monday week start over the filtered date window. | Weekly Trend Bar Chart (`app.js` → `renderWeeklyTrendChart`) | `no-cache, no-store` | Provides weekly time-series trend data of sponsored content volume. |
| **POST** | `/api/dashboard/publishers` | `get_publishers(filters)` | `bq_service.get_publisher_analysis(filters, selected_publisher)` | `dashboard_content` | *None* | CTE aggregation filtering by `@target_publisher` | Computes publisher market share (%), content count, package count, unique sponsors, Top 5 Industries, Top 5 Companies, and Format Mix (Article/Video/Image/Carousel/Post). | Publisher Share & Profile Modals (`app.js` → `renderPublishers`) | `no-cache, no-store` | Provides publisher market share ranking and deep-dive profile intelligence. |
| **POST** | `/api/dashboard/industries` | `get_industries(filters)` | `bq_service.get_industry_analysis(filters, selected_industry)` | `dashboard_content` | *None* | CTE aggregation filtering by `@target_industry` | Computes industry market share (%), content count, package count, unique sponsors, Top 5 Publishers used, Top 5 Companies, and Format Mix. | Industry Share & Profile Modals (`app.js` → `renderIndustries`) | `no-cache, no-store` | Provides industry sector distribution ranking and deep-dive profile intelligence. |
| **POST** | `/api/dashboard/company-spotlight` | `get_company_spotlight(payload)` | `bq_service.get_company_spotlight(filters, company_name, source_context)` | `dashboard_content` | *None* | Filtered by `normalized_sponsor`, ordered by `published_at DESC` | Computes company volume, packages, publisher footprint, format breakdown, and 5 most recent content items with direct external URLs / Meta Ad Library links. | Company Modal (`app.js` → `showCompanySpotlightModal`) | `no-cache, no-store` | Generates deep-dive company spotlight modal data for any clicked sponsor. |
| **POST** | `/api/dashboard/cross-market` | `get_cross_market(filters)` | `bq_service.get_cross_market(filters)` | `dashboard_content` | *None* | 2D grouping by `(final_industry, publisher)` and `(publisher, format)` | Builds 2D matrix grids: Industry × Publisher heatmap and Publisher × Format distribution share (%). | Cross-Market 2D Grid (`app.js` → `renderCrossMarket`) | `no-cache, no-store` | Delivers cross-market 2D comparative heatmaps across publishers and formats. |
| **POST** | `/api/dashboard/competitors` | `get_competitors(filters)` | `bq_service.get_competitor_signals(filters)` | `dashboard_content` | *None* | Window filtering with Meta lifecycle filtering (`lifecycle_state IN ('ACTIVE', 'INACTIVE')`) | Calculates Top 5 Spenders, Top 5 Longest-Running Meta Campaigns (with active duration in days), and creative positioning signals. | Competitor Intelligence Tab (`app.js` → `renderCompetitors`) | `no-cache, no-store` | Identifies competitor spending volume and long-running campaign duration signals. |
| **POST** | `/api/dashboard/content` | `get_content(payload)` | `bq_service.get_content_explorer(filters, page, limit)` | `dashboard_content_explorer` | *None* | Array matching across `platforms`, `sponsors`, `industries` | Paginated search, sorting by `published_date DESC`, extracting clean array platforms, active duration days, title, and media URL lists. | Content Explorer Grid (`content.js` → `loadContent`) | `no-cache, no-store` | Powers paginated, multi-filter Content Explorer grid with rich media previews. |
| **GET** | `/api/review/summary` | `get_review_summary()` | `bq_service.get_review_summary()` | `dashboard_review`, `dashboard_content` | *None* | `LEFT JOIN dashboard_content ON r.record_id = c.record_id` | Computes Total Queue, Left to Review, Resolve records, Needs Check records, Completed records, and latest completed week vs. prior week comparison badges. | HITL Review Summary Cards (`review.js` → `renderReviewSummary`) | `no-cache, no-store` | Delivers headline queue volume and completion KPIs for human reviewers. |
| **GET** | `/api/review/charts` | `get_review_charts()` | `bq_service.get_review_charts()` | `dashboard_review`, `dashboard_content` | *None* | `LEFT JOIN dashboard_content ON r.record_id = c.record_id` | Aggregates weekly cohorts of new incoming review records vs. completed reviews over the past 8 weeks. | HITL Weekly Review Chart (`review.js` → `renderReviewCharts`) | `no-cache, no-store` | Provides weekly review workload trends and reviewer throughput charts. |
| **GET** | `/api/review/queue` | `get_review_queue(...)` | `bq_service.get_review_queue(...)` | `dashboard_review`, `industry_output` | *None* | `LEFT JOIN industry_output io ON dr.record_id = io.record_id AND io.method LIKE 'human_review%'` | Paginated review item retrieval filtered by `status` (Outstanding / Completed), `review_flag` (Resolve / Needs Check), `industry`, or search keyword. | HITL Review Table (`review.js` → `loadReviewQueue`) | `no-cache, no-store` | Returns paginated review queue items with extracted title, text snippet, and previous decisions. |
| **POST** | `/api/review/queue` | `get_review_queue(...)` | `bq_service.get_review_queue(...)` | `dashboard_review`, `industry_output` | *None* | `LEFT JOIN industry_output io ON dr.record_id = io.record_id AND io.method LIKE 'human_review%'` | Exact same logic as GET `/api/review/queue` supporting JSON post body filters. | HITL Review Table (`review.js` → `fetchQueue`) | `no-cache, no-store` | Post-body alternative for review queue filtering. |
| **GET** | `/api/review/sponsors/search` | `search_sponsors(q)` | `bq_service.search_sponsors(q)` | `dictionary` | *None* | Memory/SQL search matching `true_name`, `aliases`, or `combined_name_pool` | Ranks exact match (1), prefix match (2), and substring match (3) across 1,677 dictionary entries. | Sponsor Autocomplete Dropdown (`review.js`) | `no-cache, no-store` | Provides instant typeahead suggestions for canonical sponsor names. |
| **POST** | `/api/review/sponsors/check-duplicate` | `check_duplicate_sponsors(payload)` | `bq_service.check_duplicate_sponsors(normalized_name)` | `dictionary` | *None* | Normalized case-insensitive lookup | Identifies potential existing duplicate sponsors before creating new dictionary entries. | New Sponsor Modal (`review.js` → `checkDuplicate`) | `no-cache, no-store` | Prevents accidental duplicate sponsor creation in the canonical dictionary. |
| **POST** | `/api/review/sponsors/create` | `create_new_sponsor(payload)` | `bq_service.create_new_sponsor(...)` | `dictionary` | `dictionary` | BigQuery lookup by `clean_name` | Upserts new sponsor or updates aliases with deduplication and combined name pool sync; generates deterministic `SPxxxxxx` ID. | Create Sponsor Modal (`review.js` → `submitNewSponsor`) | Invalidates local memory cache | Adds a new canonical sponsor entity or alias into BigQuery `dictionary`. |
| **POST** | `/api/review/delete-record` | `delete_review_record(payload)` | `bq_service.delete_review_record(...)` | `sponsors`, `dashboard_review` | `deleted_records`, `sponsors`, `industry_output`, `dashboard_content`, `dashboard_content_explorer`, `dashboard_review`, `dashboard_analysis_daily`, `dashboard_review_weekly` | Record lookup across `sponsors` and `dashboard_review` | Inserts tombstone row into `deleted_records`, purges record from all 5 operational tables, and refreshes daily/weekly aggregates. | Delete / Exclude Modal (`review.js` → `submitDelete`) | Bumps data version timestamp | Soft-deletes / tombstones an irrelevant record and synchronizes all downstream serving tables. |
| **POST** | `/api/review/save-resolution` | `save_resolved_sponsors(...)` | `bq_service.save_resolved_sponsors_review(...)` | `dictionary`, `dashboard_review`, `dashboard_content` | `dictionary`, `industry_output`, `dashboard_content`, `dashboard_content_explorer`, `dashboard_review`, `dashboard_analysis_daily`, `dashboard_review_weekly` | Multi-job coordinated parallel DML across 4 BigQuery tables | Upserts dictionary entity/aliases, replaces `industry_output` rows, updates `dashboard_content` (or split rows), updates `dashboard_content_explorer` arrays, marks `dashboard_review` status as `Final`, and triggers async aggregate refresh. | Save Review Modal (`review.js` → `saveResolution`) | Bumps data version timestamp | Authoritative single/split sponsor review resolution commit with immediate serving sync. |
| **POST** | `/api/review/action` | `apply_review_action(payload)` | `bq_service.apply_human_review_action(...)` | `industry_output`, `dashboard_content` | `industry_output`, `dashboard_content`, `dashboard_content_explorer`, `dashboard_review` | Record state lookup | Backwards-compatible wrapper that routes single-sponsor corrections to `save_resolved_sponsors_review`. | Legacy Review Actions (`review.js`) | Bumps data version timestamp | Legacy route for updating individual industry or sponsor classifications. |

---

## 4. API Architecture & Component Relationship Diagrams

### 4.1 Dashboard Analytics APIs

```mermaid
sequenceDiagram
    autonumber
    participant UI as Executive Dashboard (app.js)
    participant API as FastAPI (app.py)
    participant SVC as BigQueryDataService (bigquery_client.py)
    participant BQ_DC as BigQuery (dashboard_content)

    UI->>API: POST /api/dashboard/summary (filters)
    API->>SVC: get_kpi_summary(filters)
    SVC->>BQ_DC: Execute Consolidated KPI SQL (Current vs. Prior Period)
    BQ_DC-->>SVC: Total Content, Packages, Sponsors, Publishers, Industries
    SVC-->>API: Return Formatted Summary & WoW %
    API-->>UI: HTTP 200 OK (Render KPI Cards)

    UI->>API: POST /api/dashboard/weekly-trend (filters)
    API->>SVC: get_weekly_trend(filters)
    SVC->>BQ_DC: SELECT week_start, COUNT(DISTINCT record_id) GROUP BY week_start
    BQ_DC-->>SVC: Weekly Time-Series Rows
    SVC-->>API: Return Array of Weekly Counts
    API-->>UI: HTTP 200 OK (Render Trend Bar Chart)
```

---

### 4.2 Content Explorer API

```mermaid
sequenceDiagram
    autonumber
    participant UI as Content Explorer UI (content.js)
    participant API as FastAPI (app.py)
    participant SVC as BigQueryDataService (bigquery_client.py)
    participant BQ_DCE as BigQuery (dashboard_content_explorer)

    UI->>API: POST /api/dashboard/content (filters, page, limit)
    API->>SVC: get_content_explorer(filters, page=1, limit=50)
    SVC->>BQ_DCE: SELECT record_id, publisher, sponsors, industries, platforms, format, published_date, title, content_url, media_urls ... LIMIT 50 OFFSET 0
    BQ_DCE-->>SVC: Return Matched Content Explorer Rows + total_count
    SVC-->>API: Format Clean Platforms Array & Media Lists
    API-->>UI: HTTP 200 OK (Render Content Explorer Grid & Media Modal)
```

---

### 4.3 Publisher & Industry Analysis APIs

```mermaid
sequenceDiagram
    autonumber
    participant UI as Analytics UI (app.js)
    participant API as FastAPI (app.py)
    participant SVC as BigQueryDataService (bigquery_client.py)
    participant BQ_DC as BigQuery (dashboard_content)

    UI->>API: POST /api/dashboard/publishers (filters, selected_publisher)
    API->>SVC: get_publisher_analysis(filters, target_publisher)
    SVC->>BQ_DC: 1 Consolidated Query (Publisher Share + Profile KPIs + Top 5 Ind + Top 5 Comp + Format Mix)
    BQ_DC-->>SVC: Consolidated Struct Result
    SVC-->>API: Format Publishers Share & Profile Object
    API-->>UI: HTTP 200 OK (Render Publisher Distribution & Deep Dive)

    UI->>API: POST /api/dashboard/industries (filters, selected_industry)
    API->>SVC: get_industry_analysis(filters, target_industry)
    SVC->>BQ_DC: 1 Consolidated Query (Industry Share + Profile KPIs + Top 5 Pub + Top 5 Comp + Format Mix)
    BQ_DC-->>SVC: Consolidated Struct Result
    SVC-->>API: Format Industry Share & Profile Object
    API-->>UI: HTTP 200 OK (Render Industry Distribution & Deep Dive)
```

---

### 4.4 Company Spotlight, Cross-Market & Competitor APIs

```mermaid
sequenceDiagram
    autonumber
    participant UI as Analytics UI (app.js)
    participant API as FastAPI (app.py)
    participant SVC as BigQueryDataService (bigquery_client.py)
    participant BQ_DC as BigQuery (dashboard_content)

    UI->>API: POST /api/dashboard/company-spotlight (company_name: "DBS")
    API->>SVC: get_company_spotlight(filters, "DBS")
    SVC->>BQ_DC: Query Company KPIs, Publisher Breakdown, Format Mix, and 5 Recent Content Items
    BQ_DC-->>SVC: Company Metrics & Content URLs
    SVC-->>API: Format Direct Article / Meta Ad Click Links
    API-->>UI: HTTP 200 OK (Open Company Deep-Dive Modal)

    UI->>API: POST /api/dashboard/cross-market (filters)
    API->>SVC: get_cross_market(filters)
    SVC->>BQ_DC: 2D Aggregation: (Industry × Publisher) and (Publisher × Format)
    BQ_DC-->>SVC: 2D Matrix Counts & Percentages
    SVC-->>API: Return Structured Heatmap Arrays
    API-->>UI: HTTP 200 OK (Render 2D Matrix Grids)

    UI->>API: POST /api/dashboard/competitors (filters)
    API->>SVC: get_competitor_signals(filters)
    SVC->>BQ_DC: Query Top 5 Spenders + Meta Longest-Running Campaigns (campaign_duration_days)
    BQ_DC-->>SVC: Top Spenders & Active Campaign Details
    SVC-->>API: Return Ranked Competitor Intelligence
    API-->>UI: HTTP 200 OK (Render Competitor Signals Tab)
```

---

### 4.5 HITL Review & Save Resolution APIs

```mermaid
sequenceDiagram
    autonumber
    participant UI as HITL Review Interface (review.js)
    participant API as FastAPI (app.py)
    participant SVC as BigQueryDataService (bigquery_client.py)
    participant BQ as BigQuery Tables (dictionary, industry_output, dashboard_content, dashboard_content_explorer, dashboard_review)
    participant BG as BackgroundTasks (sync_downstream_aggregates)

    UI->>API: POST /api/review/save-resolution (record_id, sponsors_list, aliases)
    API->>SVC: save_resolved_sponsors_review(...)
    Note over SVC,BQ: T1 -> T2: Fast Dictionary Lookup & Upsert
    SVC->>BQ: INSERT / UPDATE branded_content.dictionary
    Note over SVC,BQ: T2 -> T6: High-Performance Parallel Coordinated DML (4 BigQuery Jobs)
    par Parallel Commit
        SVC->>BQ: Job 1: DELETE + INSERT branded_content.industry_output
    and
        SVC->>BQ: Job 2: UPDATE (or DELETE+INSERT) branded_content.dashboard_content
    and
        SVC->>BQ: Job 3: UPDATE branded_content.dashboard_content_explorer (sponsors & industries)
    and
        SVC->>BQ: Job 4: UPDATE branded_content.dashboard_review (human_review_status = 'Final')
    end
    SVC-->>API: Return Timing Dict & Success Status
    API->>BG: Schedule sync_downstream_aggregates(record_id)
    API-->>UI: HTTP 200 OK (Queue Item Marked Completed, Toast Displayed)

    Note over BG,BQ: Non-Blocking Async Background Refresh
    BG->>BQ: Recalculate 30-Day Package Windows for Affected Sponsor/Publisher Cluster
    BG->>BQ: Refresh branded_content.dashboard_analysis_daily for Affected Dates
    BG->>BQ: Refresh branded_content.dashboard_review_weekly
```

---

## 5. Normalisation & Classification Pipeline Flow

```mermaid
flowchart TD
    RAW_IN["Raw Scraped Record<br/>(Website JSON / Meta Ad JSON / Telegram Message)"]

    subgraph NORM["Stage 1: Ingestion Normalisation (bim-weekly-ingestion)"]
        PUB_MAP["Canonical Publisher Mapping<br/>(e.g., 'ST' -> 'The Straits Times', 'MS' -> 'Mothership')"]
        TIME_PARSE["Timestamp Normalisation<br/>(ISO 8601 UTC + SGT published_date)"]
        PLAT_NORM["Platform Identification<br/>(['Website'], ['Facebook', 'Instagram'], ['Telegram'])"]
        SPON_EXT["Raw Sponsor String Cleanup<br/>(Clean brackets, quotes, strip delimiters)"]
        DEDUP_ID["Deterministic Record ID<br/>SHA256(platform + publisher + url / ad_id / message_id)"]
    end

    RAW_IN --> PUB_MAP --> TIME_PARSE --> PLAT_NORM --> SPON_EXT --> DEDUP_ID
    DEDUP_ID --> BQ_SPON[("branded_content.sponsors")]

    subgraph ADAPT["Stage 2: Classifier Adapter (bim-industry-classifier)"]
        FETCH_BQ["Fetch Unclassified Content<br/>(input_adapters.py: fetch_content_items)"]
        SPLIT_MULTI["Sponsor Array Expansion<br/>(1 Prelim Row per Sponsor Element)"]
    end

    BQ_SPON --> FETCH_BQ --> SPLIT_MULTI

    subgraph MATCH["Stage 3: Standardisation & Dictionary Matching"]
        FETCH_DICT["Load Authoritative Dictionary<br/>(branded_content.dictionary: 1,677 rows)"]
        EXACT_MATCH{"Exact Name Match<br/>in true_name?"}
        ALIAS_MATCH{"Exact Alias Match<br/>in aliases list?"}
        POOL_MATCH{"Substring / Token Match<br/>in combined_name_pool?"}
        QDRANT_MATCH{"Vector Semantic Match<br/>in Qdrant Embeddings?"}
        RESOLVED["Canonical Sponsor ID & True Name Resolved<br/>(e.g., SP000124 -> 'DBS Bank')"]
        UNRESOLVED["Unmatched Sponsor<br/>(Flag for Industry Classifier & HITL Review)"]
    end

    SPLIT_MULTI --> FETCH_DICT
    FETCH_DICT --> EXACT_MATCH
    EXACT_MATCH -- Yes --> RESOLVED
    EXACT_MATCH -- No --> ALIAS_MATCH
    ALIAS_MATCH -- Yes --> RESOLVED
    ALIAS_MATCH -- No --> POOL_MATCH
    POOL_MATCH -- Yes --> RESOLVED
    POOL_MATCH -- No --> QDRANT_MATCH
    QDRANT_MATCH -- Score >= 0.82 --> RESOLVED
    QDRANT_MATCH -- Score < 0.82 --> UNRESOLVED

    subgraph TAXONOMY_ENGINE["Stage 4: 22-Sector Strict Industry Taxonomy"]
        DICT_IND["Inherit Master Industry<br/>from Dictionary"]
        CLASSIFY_AI["Classify Topic / Title / Text<br/>into 22 Strict BIM Sectors"]
        FLAG_DECISION{"Confidence & Review Flags"}
        FLAG_DONE["Review Flag = 'Done'<br/>(Confidence = 1.0)"]
        FLAG_CHECK["Review Flag = 'Needs Check'<br/>(Confidence >= 0.65)"]
        FLAG_CRITICAL["Review Flag = 'Resolve'<br/>(Confidence < 0.65 or Missing Sponsor)"]
    end

    RESOLVED --> DICT_IND --> FLAG_DONE
    UNRESOLVED --> CLASSIFY_AI --> FLAG_DECISION
    FLAG_DECISION -- High Confidence --> FLAG_CHECK
    FLAG_DECISION -- Low / Missing --> FLAG_CRITICAL

    subgraph OUT_WRITE["Stage 5: Output Persistence"]
        WRITE_IO[("branded_content.industry_output")]
        WRITE_DR[("branded_content.dashboard_review")]
    end

    FLAG_DONE --> WRITE_IO
    FLAG_CHECK --> WRITE_IO
    FLAG_CRITICAL --> WRITE_IO
    FLAG_CHECK --> WRITE_DR
    FLAG_CRITICAL --> WRITE_DR
```

---

### 5.1 Pipeline Transformation Stages

| Stage | Repository | Source File | Function / Class | Input Data | Core Transformation Logic | Output Data | Destination Table / Consumer |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Publisher Normalisation** | `bim-weekly-ingestion` | `config.py` | `canonical_publisher()` | Raw string publisher names from Apify | Case-insensitive dictionary mapping to 9 monitored publisher names (e.g. `"cna"` → `"CNA"`, `"st"` → `"The Straits Times"`). | Clean Canonical Publisher | `branded_content.sponsors.publisher` |
| **Timestamp Normalisation** | `bim-weekly-ingestion` | `config.py`, `date_windows.py` | `parse_timestamp()`, `to_utc_iso()` | Variable string, UNIX timestamp, ISO timestamps | Parses timezone-aware datetimes, converts to UTC ISO-8601 string, derives Asia/Singapore `published_date` (`YYYY-MM-DD`). | UTC ISO-8601 Timestamp & Date | `branded_content.sponsors.published_at` |
| **Platform Normalisation** | `bim-weekly-ingestion` | `meta_normalizer.py`, `telegram_normalizer.py` | `normalize_paid_meta_row()`, `normalize_row()` | Meta publisher platforms array, Telegram channel URLs | Normalizes platform strings to canonical set: `["Website"]`, `["Facebook"]`, `["Instagram"]`, or `["Telegram"]`. | `ARRAY<STRING>` of platforms | `branded_content.sponsors.source_platform` |
| **Deterministic Record ID** | `bim-weekly-ingestion` | `website_pipeline.py`, `telegram_normalizer.py` | `stable_website_record_id()`, `stable_record_id()` | `publisher`, `content_url`, `published_at` | Generates 16-digit deterministic SHA-256 numeric hash with platform prefix: `web_0123456789012345`, `meta_1234567890`, `telegram_1234567890`. | Stable Primary Key `record_id` | `branded_content.sponsors.record_id` |
| **Sponsor Array Expansion** | `bim-industry-classifier` | `agents/input_adapters.py` | `content_items_to_prelim()` | `sponsors.sponsors_raw` (`ARRAY<STRING>`) | Splits multi-sponsor content items into individual prelim rows (1 row per sponsor) while preserving single-sponsor items and empty arrays (flagged `Resolve`). | Pandas DataFrame with `Sponsor Index` | Classifier Agent Pipeline |
| **Dictionary Resolution** | `bim-industry-classifier` | `agents/standardisation_agent.py` | `StandardisationAgent.standardise()` | Extracted Sponsor string from Prelim | Sequential 4-tier matching: (1) Exact match in `true_name`, (2) Exact match in `aliases`, (3) Token match in `combined_name_pool`, (4) Qdrant vector embedding similarity. | `sponsor_id`, `canonical_name`, `primary_industry`, `is_matched` | Industry Classification Stage |
| **Industry Taxonomy Assignment** | `bim-industry-classifier` | `agents/industry_taxonomy.py` | `IndustryTaxonomy.match_or_classify()` | Standardised sponsor, topic, title, and content text | Maps to strict 22 BIM Industry Sectors defined in `Old_to_New_Sector_Mapping.xlsx`; assigns confidence score and review flag (`Done`, `Needs Check`, `Resolve`). | `final_industry`, `confidence_score`, `review_flag`, `method` | `branded_content.industry_output` |
| **Serving Materialization** | `bim-serving-sync` | `serving_sync.py` | `refresh_physical_serving_tables()` | `v_dashboard_content` view | Executes TRUNCATE + INSERT into `dashboard_content`, `dashboard_content_explorer`, `dashboard_analysis_daily`, and `dashboard_review_weekly`. | Synchronized Physical Tables | Serving Dashboard APIs |

---

## 6. Human-in-the-Loop (HITL) Full Data Flow & Resolution Architecture

```mermaid
sequenceDiagram
    autonumber
    participant REV as Reviewer (Web UI)
    participant API as FastAPI (/api/review/save-resolution)
    participant BQ_DICT as BigQuery (dictionary)
    participant BQ_IO as BigQuery (industry_output)
    participant BQ_DC as BigQuery (dashboard_content)
    participant BQ_DCE as BigQuery (dashboard_content_explorer)
    participant BQ_DR as BigQuery (dashboard_review)
    participant ASYNC as Async Worker (sync_downstream_aggregates)

    REV->>API: Submit Sponsor Review Resolution (Record ID + Sponsor + Industry + Aliases)
    
    Note over API,BQ_DICT: Stage 1 (T1 -> T2): Synchronous Dictionary Verification & Upsert
    API->>BQ_DICT: Upsert True Name, Industry, and Aliases into branded_content.dictionary
    BQ_DICT-->>API: Return Canonical sponsor_id

    Note over API,BQ_DR: Stage 2 (T2 -> T6): Coordinated Parallel BigQuery DML Execution
    par Parallel Subjobs (ThreadPoolExecutor)
        API->>BQ_IO: DELETE existing record_id + INSERT new resolved rows (confidence=1.0, method='human_review_resolved' / 'human_review_split')
    and
        API->>BQ_DC: UPDATE dashboard_content (or DELETE+INSERT for split sponsors)
    and
        API->>BQ_DCE: UPDATE dashboard_content_explorer (sponsors & industries array)
    and
        API->>BQ_DR: UPDATE dashboard_review (human_review_status='Final', human_decision='Approved')
    end
    BQ_IO-->>API: DML Completed
    BQ_DC-->>API: DML Completed
    BQ_DCE-->>API: DML Completed
    BQ_DR-->>API: DML Completed

    API-->>REV: HTTP 200 OK (Instant UI Confirmation & Timing Telemetry)

    Note over ASYNC,BQ_DC: Stage 3 (T6 -> T7): Non-Blocking Background Aggregate Synchronization
    API->>ASYNC: Dispatch Background Task
    ASYNC->>BQ_DC: Re-evaluate 30-Day Multi-Channel Package Windows for Affected Group
    ASYNC->>BQ_DC: Recompute branded_content.dashboard_analysis_daily for Affected Dates
    ASYNC->>BQ_DR: Recompute branded_content.dashboard_review_weekly
```

> [!IMPORTANT]
> **Authoritative Transaction Architecture Note**:
> The HITL review save path is executed as **coordinated parallel BigQuery DML jobs** across 4 distinct tables (`dictionary`, `industry_output`, `dashboard_content`, `dashboard_content_explorer`, `dashboard_review`), rather than a single database-level ACID transaction. Downstream package re-evaluations and aggregate table refreshes are processed asynchronously via non-blocking background workers to guarantee sub-second HTTP response times for human reviewers.

---

## 7. Serving Materialization & 30-Day Package Logic

### 7.1 The 30-Day Multi-Channel Sponsored Package Rule

BIM implements an algorithmic package-clustering rule to detect multi-channel corporate sponsorship campaigns:

1. **Partitioning & Ordering**: Content items are grouped by `(canonical_sponsor, publisher)` and ordered chronologically by `published_date, record_id`.
2. **Channel Group Mapping**: Platforms are classified into 3 distinct channel groups:
   - `ARTICLE`: Website articles / editorial sponsored content.
   - `SOCIAL`: Meta Facebook posts, Instagram reels, carousels, and ads.
   - `TELEGRAM`: Sponsored Telegram channel broadcasts.
3. **30-Day Gap Clustering**: Using SQL window functions, the system checks the publication gap between consecutive content items:
   $$\text{Gap} = \text{DateDiff}(\text{published\_date}, \text{prev\_date})$$
   A new package sequence number (`cluster_seq`) is started whenever $\text{Gap} > 30\text{ days}$ or on the first item of a sponsor-publisher group.
4. **Multi-Channel Qualification**: A package cluster is officially qualified **if and only if** the cluster spans **2 or more distinct channel groups** ($\ge 2$ out of Article, Social, Telegram):
   $$\text{Distinct Channel Groups} \ge 2$$
5. **Deterministic Package Identifier**: Every content item in a qualifying cluster is stamped with an immutable, deterministic package ID:
   $$\text{package\_id} = \text{"pkg\_"} \parallel \text{MD5}(\text{canonical\_sponsor} \parallel \text{"\|"} \parallel \text{publisher} \parallel \text{"\|"} \parallel \text{cluster\_start\_date})$$

---

### 7.2 Serving Objects Inventory

| Serving Object | Generated From | Transformation & Materialization Logic | Consumed By APIs | Business Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **`branded_content.v_dashboard_content`** | `sponsors`, `meta`, `industry_output`, `deleted_records` | Left joins content with latest Meta metadata and classification; normalizes platforms; performs `CROSS JOIN UNNEST(dashboard_platforms)` to expand multiplatform records; computes 30-day multi-channel package clusters; excludes `deleted_records`. | `bim-serving-sync` | Logical master view encapsulating all core business rules and package clustering logic. |
| **`branded_content.dashboard_content`** | `v_dashboard_content` | Physical materialization via `TRUNCATE TABLE` + `INSERT INTO ... SELECT ... FROM v_dashboard_content`. | `/api/dashboard/summary`, `/api/dashboard/weekly-trend`, `/api/dashboard/publishers`, `/api/dashboard/industries`, `/api/dashboard/company-spotlight`, `/api/dashboard/cross-market`, `/api/dashboard/competitors` | High-speed, indexed serving table powering all dashboard analytics, breakdowns, and company modals. |
| **`branded_content.dashboard_content_explorer`** | `dashboard_content` | Collapsed record-level materialization: `GROUP BY record_id` with `ARRAY_AGG(DISTINCT dashboard_platform)` for platforms, `ARRAY_AGG(DISTINCT normalized_sponsor)` for sponsors, and `ARRAY_AGG(DISTINCT final_industry)` for industries. | `/api/dashboard/content` | Powers the Content Explorer interface with single-row representations of multiplatform content items. |
| **`branded_content.dashboard_analysis_daily`** | `dashboard_content` | Multi-dimensional precomputation: aggregates daily content counts across 12 dimensional slices (Publisher × Industry, Publisher × Sponsor, Publisher × Format, Industry × Publisher, Industry × Sponsor, Industry × Format across individual platforms and 'ALL'). | `/api/filters`, `/api/version`, `/api/health` | Accelerates filter option population and date bounding queries from minutes to milliseconds. |
| **`branded_content.dashboard_review_weekly`** | `dashboard_review` | Precomputed weekly cohort aggregations of incoming review volume (`new_review_count`) vs. completed reviews (`completed_review_count`) based on publication week. | `/api/review/charts` | Provides instant weekly review workload trend charts in the HITL review interface. |

---

## 8. Scraping & Ingestion Channel Architecture

BIM monitors 3 distinct content channels with custom scraping, validation, and deduplication logic.

### 8.1 Website Ingestion Architecture

```mermaid
flowchart LR
    W_SITES["9 Publisher Websites<br/>(ST, CNA, Mothership, AsiaOne, etc.)"]
    W_APIFY["Apify Website Scraper Tasks<br/>(Bounded Concurrency = 3)"]
    W_PROC["process_website_item()<br/>- Canonical Publisher Mapping<br/>- Published Date Window Check<br/>- Media URL Formatting"]
    W_ID["stable_website_record_id()<br/>SHA256(web:pub:url:pub_at)"]
    W_BQ[("branded_content.sponsors")]

    W_SITES --> W_APIFY --> W_PROC --> W_ID --> W_BQ
```

- **Execution**: Concurrent execution across 9 publisher tasks with bounded concurrency (default: 3).
- **Date Window Enforcement**: Strict weekly reporting window filtering (`window_start <= published_at < window_end`).
- **Destination**: Direct MERGE into `branded_content.sponsors`.

---

### 8.2 Meta Ads Ingestion Architecture

```mermaid
flowchart LR
    M_SRC["Meta Ad Library<br/>(Facebook & Instagram Ads)"]
    M_APIFY["Apify Task: BTfx84xdG8NwBy9q7<br/>(activeStatus=ALL, URLAds Date Overrides)"]
    M_PROC["meta_normalizer.py<br/>(normalize_paid_meta_row)"]
    M_BQ_META[("branded_content.meta<br/>(Ad ID, Lifecycle, Spend, Reach)")]
    M_BQ_SPON[("branded_content.sponsors<br/>(Normalized Content Record)")]

    M_SRC --> M_APIFY --> M_PROC
    M_PROC -->|Full Ad Metadata| M_BQ_META
    M_PROC -->|Content Record| M_BQ_SPON
```

- **Execution**: Single unified Apify actor run covering monitored publisher pages with injected `start_date[min]` and `start_date[max]` query parameters.
- **Dual Table Write**:
  1. `branded_content.meta`: Stores raw ad IDs, active status (`is_active`), `lifecycle_state`, `effective_end_date`, `campaign_duration_days`, spend JSON, and reach JSON.
  2. `branded_content.sponsors`: Stores normalized content records for unified classification and dashboard serving.

---

### 8.3 Telegram Ingestion Architecture

```mermaid
flowchart LR
    T_SRC["Publisher Telegram Channels<br/>(e.g., @mothershipsg, @asiaone)"]
    T_APIFY["Apify Task: 4i6f88h5pI1D20X8Z<br/>(Single-Execution Channel Scraping)"]
    T_RAW[("raw_ingestion.telegram_posts<br/>(Immutable Raw Message Archive)")]
    T_FILTER["telegram_normalizer.py<br/>(classify_sponsored: Keyword & Hashtag Analysis)"]
    T_SPON[("branded_content.sponsors<br/>(Normalized Sponsored Items Only)")]

    T_SRC --> T_APIFY
    T_APIFY -->|Stage Raw Posts| T_RAW
    T_APIFY -->|In-Window Filter| T_FILTER
    T_FILTER -->|Sponsored Posts Only| T_SPON
```

- **Execution**: Executes Telegram channel scraping once per pipeline run.
- **Dual Ingestion Path**:
  1. `raw_ingestion.telegram_posts`: Stores 100% of all scraped Telegram posts as an immutable audit archive.
  2. `branded_content.sponsors`: Ingests **only in-window sponsored posts** identified by commercial disclosure keywords (`#sp`, `#sponsored`, `brought to you by`, `in partnership with`).

---

## 9. Cloud Automation, Orchestration & Deployment Flow

```mermaid
flowchart TD
    subgraph SCHEDULE["1. Trigger & Scheduling"]
        SCHED["Cloud Scheduler: bim-weekly-pipeline-trigger<br/>Cron: 0 10 * * 1 (Every Monday at 10:00 AM SGT)"]
        HTTP_POST["HTTP POST to Cloud Workflows"]
    end

    subgraph ORCHESTRATE["2. Workflow Orchestrator (Cloud Workflows: bim-weekly-workflow)"]
        WF_START["Workflow Execution Starts"]
        STEP1["Step 1: Execute Cloud Run Job bim-weekly-ingestion"]
        STEP2["Step 2: Execute Cloud Run Job bim-industry-classifier"]
        STEP3["Step 3: Execute Cloud Run Job bim-serving-sync"]
        WF_END["Workflow Completed Successfully (status: SUCCESS)"]
    end

    subgraph JOBS["3. Cloud Run Jobs (asia-southeast1)"]
        JOB_INGEST["bim-weekly-ingestion<br/>(Scrapes Website, Meta, Telegram -> BQ)"]
        JOB_CLASS["bim-industry-classifier<br/>(Classifies Unclassified Records -> industry_output)"]
        JOB_SYNC["bim-serving-sync<br/>(Materializes dashboard_content & Daily Aggregates)"]
    end

    SCHED --> HTTP_POST --> WF_START
    WF_START --> STEP1 --> JOB_INGEST
    JOB_INGEST --> STEP2 --> JOB_CLASS
    JOB_CLASS --> STEP3 --> JOB_SYNC
    JOB_SYNC --> WF_END
```

---

### 9.1 Deployed Container Registry & Cloud Run Mapping

| Component | Repository Path | Git SHA | Artifact Registry Image Digest | Cloud Run Resource | Execution Mode |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Executive Dashboard & HITL Review** | `bim-dashboard/` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:7586571e171986cd2c8b97735360baf1a975e5d434aa69c6cf0d7ee28f0e3b5b` | Service: `bim-dashboard` (Revision: `bim-dashboard-00048-k5c`) | Always-On HTTPS Service (Port 8000) |
| **Weekly Ingestion Pipeline** | `bim-weekly-ingestion/` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:d55ff5ea7b212fbc2561917f8a7fe7ddda8a1fb7b01b3b194d6c2ce597651a5c` | Job: `bim-weekly-ingestion` | On-Demand Scheduled Job |
| **Industry Classifier & Standardisation** | `bim-industry-classifier/` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:cfb66a5e197c3127dd0aee8018bf0aeb5bbbe5785055b854a8eef667856d5671` | Job: `bim-industry-classifier` | On-Demand Scheduled Job |
| **Serving Table Materializer** | `bim-serving-sync/` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:060d4ef47e62ba94a509ea8369cfba9dc92f2549a3c9b7e7811986f345c2ec33` | Job: `bim-serving-sync` | On-Demand Scheduled Job |
| **Cloud Workflows Orchestrator** | `bim-orchestration/` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | N/A (YAML Workflow Definition) | Workflow: `bim-weekly-workflow` | Serverless Workflow Engine |
| **Automated Pipeline Trigger** | `bim-orchestration/` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | N/A (Cloud Scheduler Trigger) | Scheduler: `bim-weekly-pipeline-trigger` | Automated Cron Trigger (`0 10 * * 1` SGT) |

---

## 10. Master Component & Infrastructure Inventory

| Layer | Component | Repository / File | Cloud Resource | Reads From | Writes To | Triggered By | Calls / Used By | Core Engineering Purpose |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Ingestion** | Ingestion Controller | `bim-weekly-ingestion/main.py` | Cloud Run Job: `bim-weekly-ingestion` | Apify Actor APIs | `sponsors`, `meta`, `raw_ingestion.telegram_posts`, `ingestion_runs` | Cloud Workflows / Manual CLI | Downstream Classifier Job | Coordinates multi-channel scraping, runs schema validation, and MERGEs clean content into BigQuery. |
| **Ingestion** | Website Pipeline | `bim-weekly-ingestion/website_pipeline.py` | Cloud Run Job Container | Apify Website Datasets | `sponsors` | `main.py` | `main.py` | Fetches, validates, deduplicates, and formats website articles across 9 monitored publishers. |
| **Ingestion** | Meta Ads Pipeline | `bim-weekly-ingestion/meta_pipeline.py` | Cloud Run Job Container | Apify Meta Actor (`BTfx84xdG8NwBy9q7`) | `sponsors`, `meta` | `main.py` | `main.py` | Ingests Facebook/Instagram sponsored ads, parses reach/spend metrics, and updates lifecycle state. |
| **Ingestion** | Telegram Pipeline | `bim-weekly-ingestion/telegram_pipeline.py` | Cloud Run Job Container | Apify Telegram Actor (`4i6f88h5pI1D20X8Z`) | `raw_ingestion.telegram_posts`, `sponsors` | `main.py` | `main.py` | Ingests raw channel posts, identifies sponsored disclosures, and maps to canonical schema. |
| **Classification** | Classifier Controller | `bim-industry-classifier/pipeline.py` | Cloud Run Job: `bim-industry-classifier` | `sponsors`, `dictionary` | `industry_output`, `dashboard_review` | Cloud Workflows / Manual CLI | Serving Sync Job | Drives batch & incremental classification of newly ingested content into 22 strict BIM industries. |
| **Classification** | Entity Standardisation | `bim-industry-classifier/agents/standardisation_agent.py` | Python Agent in Container | `dictionary`, Qdrant SQLite Cache | Resolved Sponsor Struct | `pipeline.py` | `pipeline.py` | Resolves extracted sponsor names to canonical dictionary sponsor IDs and standardized company names. |
| **Classification** | Taxonomy Classifier | `bim-industry-classifier/agents/industry_classification_agent.py` | Python Agent in Container | Prelim Sponsor Items | Classification Output Rows | `pipeline.py` | `pipeline.py` | Evaluates content context against 22 taxonomy sector definitions and assigns confidence scores. |
| **Serving Sync** | Serving Materializer | `bim-serving-sync/serving_sync.py` | Cloud Run Job: `bim-serving-sync` | `v_dashboard_content`, `dashboard_review` | `dashboard_content`, `dashboard_content_explorer`, `dashboard_analysis_daily`, `dashboard_review_weekly` | Cloud Workflows / Manual CLI | Dashboard Serving APIs | Materializes high-speed physical serving tables from the logical business view and precomputes aggregates. |
| **Backend API** | FastAPI Application | `bim-dashboard/app.py` | Cloud Run Service: `bim-dashboard` | Physical Serving Tables | `dictionary`, `industry_output`, `dashboard_content`, `dashboard_content_explorer`, `dashboard_review`, `deleted_records` | HTTP Requests from Web Clients | Frontend Browser SPA | Exposes 24 REST endpoints providing executive analytics, content explorer search, and HITL review workflows. |
| **Backend Data** | BigQuery Data Service | `bim-dashboard/bigquery_client.py` | Python Service in Container | All BigQuery Tables | Operational Tables (via HITL DML) | `app.py` | `app.py` | Executes optimized, consolidated BigQuery queries, parallel HITL DML commits, and background syncs. |
| **Frontend UI** | Analytics Dashboard | `bim-dashboard/static/app.js`, `index.html` | Browser Client | FastAPI Analytics Endpoints | None (Read-Only) | End-User Browser | End-Users | Renders KPI cards, weekly trend charts, publisher share, industry share, 2D heatmaps, and modals. |
| **Frontend UI** | Content Explorer | `bim-dashboard/static/content.js`, `content.html` | Browser Client | FastAPI `/api/dashboard/content` | None (Read-Only) | End-User Browser | End-Users | Provides paginated grid view of individual content items with rich media, active days, and links. |
| **Frontend UI** | HITL Review Interface | `bim-dashboard/static/review.js`, `review.html` | Browser Client | FastAPI HITL Review Endpoints | FastAPI Save / Delete APIs | Human Reviewers | Operations Team | Provides queue interface for resolving unclassified sponsors, creating aliases, or soft-deleting items. |
| **Orchestration** | Weekly Workflow | `bim-orchestration/workflow.yaml` | Cloud Workflows: `bim-weekly-workflow` | Workflow Parameters | Cloud Run Job Executions | Cloud Scheduler | Ingestion, Classifier, Sync Jobs | Executes weekly ingestion, classification, and serving sync jobs in strict sequential order. |
| **Scheduling** | Automated Cron Trigger | Cloud Scheduler Configuration | Cloud Scheduler: `bim-weekly-pipeline-trigger` | None | Cloud Workflows HTTP Endpoint | Automated Timer (`0 10 * * 1` SGT) | Cloud Workflows | Automatically kicks off the weekly production data pipeline every Monday morning at 10:00 AM SGT. |

---

## 11. Master Field-Level Data Lineage

| Field Name | Original Source Origin | Ingestion Normaliser | Classifier / Human Modifier | Final Serving Field in `dashboard_content` | Consumed By Endpoints & UI |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`record_id`** | Generated from Scraper Output | `stable_website_record_id()`, `stable_record_id()` | Preserved across entire lifecycle | `record_id` (STRING) | All APIs, Primary Key for joins and review actions |
| **`source_platform`** | Apify platform metadata / URL domain | `meta_normalizer.py`, `telegram_normalizer.py` | `v_dashboard_content` (unnests into `dashboard_platform`) | `dashboard_platform` (STRING: 'Website', 'Facebook', 'Instagram', 'Telegram') | Global Filters, Content Explorer, Cross-Market 2D Grid |
| **`publisher`** | Scraped publisher string | `canonical_publisher()` in `config.py` | Preserved canonical name | `publisher` (STRING) | All Analytics APIs, Publisher Dropdowns, Grouping Keys |
| **`content_type`** | Scraper post format | `clean_string()` in `config.py` | Mapped to Article / Video / Image / Carousel / Post | `content_type`, `display_format` (STRING) | Format Breakdown Mix, Content Explorer Format Badges |
| **`content_url`** | Scraped article / ad URL | `clean_string()` in `config.py` | Direct URL or formatted Meta Ad Library link | `content_url` (STRING) | Clickable Links in Content Explorer & Company Spotlight |
| **`title`** | Scraped post / article title | `clean_string()`, HTML entity unescape | Preserved clean text | `title` (STRING) | Content Explorer Cards, Review Queue Headlines |
| **`content_text`** | Scraped article body / post caption | `clean_string()`, whitespace collapsed | Extracted for taxonomy topic context | `content_text` (STRING) | Review Queue Context Snippet, Classifier Topic Adapter |
| **`published_at`** | Raw scraped publish timestamp | `parse_timestamp()` → UTC ISO-8601 string | Converted to Asia/Singapore Date in view | `published_at` (TIMESTAMP), `published_date` (DATE) | Date Window Filters, Weekly Trend Series, Sorting |
| **`sponsors_raw`** | Scraped sponsor tag / disclosure | `clean_string()`, raw list parsing | Split into individual prelim rows | `sponsors_raw` (`ARRAY<STRING>`) | Review Queue Raw Sponsor Badges, Audit Traceability |
| **`normalized_sponsor`** | Extracted from raw text / tags | Cleaned in ingestion pipeline | `StandardisationAgent` / `save_resolved_sponsors_review` | `normalized_sponsor`, `canonical_sponsor` (STRING) | Top Companies, Competitor Signals, Company Modals |
| **`sponsor_id`** | Assigned upon Dictionary Lookup | Generated deterministic `SPxxxxxx` in dictionary | Standardisation Agent / Dictionary Manager | `resolved_sponsor_id` (STRING) | Unique Sponsor Aggregations, Dictionary Sync |
| **`final_industry`** | Blank in production ingestion | Ingestion passes empty industry | `IndustryClassificationAgent` / Reviewer Decision | `final_industry`, `canonical_industry` (STRING) | Industry Share, Industry Filters, 2D Market Heatmaps |
| **`confidence_score`** | N/A | Set to NULL in ingestion | Set by AI Classifier (0.0–1.0) or HITL Review (1.0) | `confidence_score` (FLOAT64) | Review Flag Classification Thresholds |
| **`review_flag`** | N/A | Set to NULL in ingestion | Computed: `Done`, `Needs Check`, `Resolve` | `review_flag` (STRING) | HITL Review Queue Filter, Automation Health Metrics |
| **`package_id`** | N/A (Algorithmic Business Logic) | N/A | Computed in `v_dashboard_content` (30-Day Rule) | `package_id` (STRING: `pkg_<md5_hash>`) | Sponsored Packages KPI, Company Package Counts |
| **`lifecycle_state`** | Meta Ad Library API Status | `meta_normalizer.py` (`is_active`) | Evaluated in `v_dashboard_content` (`ACTIVE`/`INACTIVE`) | `lifecycle_state` (STRING), `campaign_duration_days` (INT64) | Competitor Long-Running Campaigns, Explorer Active Days |

---

## 12. Final "How BIM Works" Master Architecture Diagram

```mermaid
flowchart TD
    subgraph SOURCES["1. Data Sources"]
        SRC_WEB["9 Publisher Websites"]
        SRC_META["Meta Ad Library (FB & IG)"]
        SRC_TG["Publisher Telegram Channels"]
    end

    subgraph INGEST_CR["2. Cloud Run Job: bim-weekly-ingestion"]
        ING_MAIN["main.py (Pipeline Controller)"]
        ING_NORM["Normalisers & Adapters<br/>(meta_normalizer.py, telegram_normalizer.py)"]
        ING_DEDUP["SHA256 Deterministic Record IDs"]
    end

    subgraph BQ_INGEST["3. BigQuery Storage"]
        BQ_SPON[("branded_content.sponsors<br/>(2,937 Raw Rows)")]
        BQ_META[("branded_content.meta<br/>(49 Ad Records)")]
        BQ_TG[("raw_ingestion.telegram_posts<br/>(Raw Telegram Archive)")]
    end

    subgraph CLASS_CR["4. Cloud Run Job: bim-industry-classifier"]
        CLS_MAIN["pipeline.py (Incremental Classifier)"]
        CLS_STD["StandardisationAgent (Dictionary Matcher)"]
        CLS_TAX["IndustryClassificationAgent (22 Sectors)"]
    end

    subgraph BQ_CLASS["5. BigQuery Classification & Master Dictionary"]
        BQ_DICT[("branded_content.dictionary<br/>(1,677 Master Sponsors)")]
        BQ_IO[("branded_content.industry_output<br/>(3,000 Classification Rows)")]
        BQ_REV[("branded_content.dashboard_review<br/>(192 HITL Queue Items)")]
        BQ_DEL[("branded_content.deleted_records<br/>(0 Tombstones)")]
    end

    subgraph SYNC_CR["6. Cloud Run Job: bim-serving-sync"]
        VIEW_LOGIC["branded_content.v_dashboard_content<br/>- Multiplatform Expansion<br/>- 30-Day Multi-Channel Package Engine"]
        SYNC_EXEC["serving_sync.py<br/>(Physical Table Materialization)"]
    end

    subgraph BQ_SERV["7. BigQuery Physical Serving Tables"]
        SERV_DC[("branded_content.dashboard_content<br/>(3,007 Analytics Rows)")]
        SERV_DCE[("branded_content.dashboard_content_explorer<br/>(2,937 Explorer Rows)")]
        SERV_DAD[("branded_content.dashboard_analysis_daily<br/>(32,146 Precomputed Rows)")]
        SERV_DRW[("branded_content.dashboard_review_weekly<br/>(122 Weekly Aggregates)")]
    end

    subgraph API_CR["8. Cloud Run Service: bim-dashboard"]
        APP_FASTAPI["app.py (24 Production REST Routes)"]
        APP_BQSVC["bigquery_client.py (BigQueryDataService)"]
        APP_HITL_DML["Coordinated Multi-Job DML Commit<br/>(save_resolved_sponsors_review)"]
    end

    subgraph UI_CLIENT["9. Web Frontend (Static SPA)"]
        UI_DASH["Executive Dashboard (/dashboard)"]
        UI_CONT["Content Explorer (/content)"]
        UI_REV["HITL Review Interface (/review)"]
    end

    subgraph AUTOMATION["10. Production Automation"]
        AUTO_SCHED["Cloud Scheduler: bim-weekly-pipeline-trigger<br/>(Monday 10:00 AM SGT)"]
        AUTO_WF["Cloud Workflows: bim-weekly-workflow"]
    end

    %% Pipeline linkages
    SRC_WEB --> ING_MAIN
    SRC_META --> ING_MAIN
    SRC_TG --> ING_MAIN

    ING_MAIN --> ING_NORM --> ING_DEDUP
    ING_DEDUP --> BQ_SPON
    ING_NORM --> BQ_META
    ING_NORM --> BQ_TG

    BQ_SPON --> CLS_MAIN
    BQ_DICT <--> CLS_STD
    CLS_MAIN --> CLS_STD --> CLS_TAX
    CLS_TAX --> BQ_IO
    CLS_TAX --> BQ_REV

    BQ_SPON --> VIEW_LOGIC
    BQ_META --> VIEW_LOGIC
    BQ_IO --> VIEW_LOGIC
    BQ_DEL -.-> VIEW_LOGIC

    VIEW_LOGIC --> SYNC_EXEC
    SYNC_EXEC --> SERV_DC
    SYNC_EXEC --> SERV_DCE
    SYNC_EXEC --> SERV_DAD
    SYNC_EXEC --> SERV_DRW

    SERV_DC --> APP_BQSVC
    SERV_DCE --> APP_BQSVC
    SERV_DAD --> APP_BQSVC
    SERV_DRW --> APP_BQSVC
    BQ_REV --> APP_BQSVC
    BQ_DICT --> APP_BQSVC

    APP_BQSVC --> APP_FASTAPI
    APP_FASTAPI --> UI_DASH
    APP_FASTAPI --> UI_CONT
    APP_FASTAPI --> UI_REV

    UI_REV --> APP_HITL_DML
    APP_HITL_DML ==> BQ_DICT
    APP_HITL_DML ==> BQ_IO
    APP_HITL_DML ==> SERV_DC
    APP_HITL_DML ==> SERV_DCE
    APP_HITL_DML ==> BQ_REV
    APP_HITL_DML ==> BQ_DEL

    AUTO_SCHED --> AUTO_WF
    AUTO_WF --> INGEST_CR
    AUTO_WF --> CLASS_CR
    AUTO_WF --> SYNC_CR
```

---

## 13. Milestone 3 Production Verification & Baseline Lock Record

### 13.1 Master Deployment Chain & Verification Status

| Component | Git Branch | Commit SHA | Artifact Registry Image SHA256 | Cloud Run Revision / Job | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Executive Dashboard & HITL Review** | `main` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:7586571e171986cd2c8b97735360baf1a975e5d434aa69c6cf0d7ee28f0e3b5b` | Revision: `bim-dashboard-00048-k5c` | **ACTIVE (21/21 routes HTTP 200 OK)** |
| **Weekly Ingestion Pipeline** | `main` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:d55ff5ea7b212fbc2561917f8a7fe7ddda8a1fb7b01b3b194d6c2ce597651a5c` | Job: `bim-weekly-ingestion` | **DEPLOYED & VERIFIED** |
| **Industry Classifier & Entity Standardisation** | `main` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:cfb66a5e197c3127dd0aee8018bf0aeb5bbbe5785055b854a8eef667856d5671` | Job: `bim-industry-classifier` | **DEPLOYED & VERIFIED (Live Smoke Test PASS)** |
| **Serving Table Materializer** | `main` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | `sha256:060d4ef47e62ba94a509ea8369cfba9dc92f2549a3c9b7e7811986f345c2ec33` | Job: `bim-serving-sync` | **DEPLOYED & VERIFIED** |
| **Pipeline Orchestrator** | `main` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | N/A (Cloud Workflows YAML) | Workflows Revision: `000003-067` | **ACTIVE (Execution SUCCEEDED)** |
| **Automated Scheduler Trigger** | `main` | `3f9e3af0043d618358e3fde9afcbaf5b5f30c8d7` | N/A (Cloud Scheduler Trigger) | Job: `bim-weekly-pipeline-trigger` | **ENABLED (`0 10 * * 1` SGT)** |

---

### 13.2 Automated Regression & Parity Verification Results

```text
================================================================================
FINAL PRODUCTION INTEGRITY & REGRESSION AUDIT RESULTS
================================================================================

[SUITE 1] Automated Unit & Workflow Tests (53/53 PASSED):
  ✓ bim-weekly-ingestion unit tests: 12/12 PASSED
  ✓ bim-weekly-ingestion pipeline tests: 5/5 PASSED
  ✓ bim-industry-classifier tests: 27/27 PASSED
  ✓ bim-dashboard test_review_full_workflow: 5/5 PASSED
  ✓ bim-dashboard test_alias_persistence_workflow: 4/4 PASSED
  => ALL 53 AUTOMATED TESTS PASSED (100% SUCCESS)

[SUITE 2] Live Cloud Run API Endpoints (21/21 HTTP 200 OK):
  ✓ GET  /api/version                                    -> HTTP 200 OK
  ✓ GET  /api/health                                     -> HTTP 200 OK
  ✓ GET  /                                               -> HTTP 200 OK
  ✓ GET  /dashboard                                      -> HTTP 200 OK
  ✓ GET  /review                                         -> HTTP 200 OK
  ✓ GET  /content                                        -> HTTP 200 OK
  ✓ GET  /api/filters                                    -> HTTP 200 OK
  ✓ POST /api/dashboard/summary                          -> HTTP 200 OK
  ✓ POST /api/dashboard/weekly-trend                     -> HTTP 200 OK
  ✓ POST /api/dashboard/publishers                       -> HTTP 200 OK
  ✓ POST /api/dashboard/industries                       -> HTTP 200 OK
  ✓ POST /api/dashboard/company-spotlight                -> HTTP 200 OK
  ✓ POST /api/dashboard/cross-market                     -> HTTP 200 OK
  ✓ POST /api/dashboard/competitors                      -> HTTP 200 OK
  ✓ POST /api/dashboard/content                          -> HTTP 200 OK
  ✓ GET  /api/review/summary                             -> HTTP 200 OK
  ✓ GET  /api/review/charts                              -> HTTP 200 OK
  ✓ GET  /api/review/queue                               -> HTTP 200 OK
  ✓ POST /api/review/queue                               -> HTTP 200 OK
  ✓ GET  /api/review/sponsors/search                     -> HTTP 200 OK
  ✓ POST /api/review/sponsors/check-duplicate            -> HTTP 200 OK
  => ALL 21 LIVE ROUTES RESPONDED WITH HTTP 200 OK

[SUITE 3] Bit-for-Bit Parity (API vs. BigQuery Physical Tables):
  ✓ Sponsored Content  : API 116 == BigQuery 116  [MATCH]
  ✓ Sponsored Packages : API 12  == BigQuery 12   [MATCH]
  ✓ Unique Sponsors    : API 79  == BigQuery 79   [MATCH]
  ✓ Active Publishers  : API 9   == BigQuery 9    [MATCH]
  ✓ Active Industries  : API 19  == BigQuery 19   [MATCH]
  => 100% BIT-FOR-BIT BIGQUERY/API PARITY CONFIRMED

[SUITE 4] BigQuery Test Residue Audit:
  ✓ sponsors                  : 0 test residue rows
  ✓ industry_output           : 0 test residue rows
  ✓ dashboard_review          : 0 test residue rows
  ✓ deleted_records           : 0 test residue rows
  ✓ dashboard_content         : 0 test residue rows
  ✓ dashboard_content_explorer: 0 test residue rows
  ✓ dictionary                : 1,677 valid canonical rows (0 NULLs)
  => ZERO TEST RESIDUE CONFIRMED

================================================================================
FINAL VERIFICATION STATUS: PASS / PRODUCTION BASELINE LOCKED
================================================================================
```

---

### 13.3 Live Container Smoke Test Proof

Live execution in Cloud Run Job `bim-industry-classifier` using deployed image `sha256:7586571e171986cd2c8b97735360baf1a975e5d434aa69c6cf0d7ee28f0e3b5b`:

```text
Execution: bim-industry-classifier-82k48
Command:   gcloud run jobs execute bim-industry-classifier --args="--dry-run,--all-records,--limit=1" --wait
Result:    Exit Code 0 (SUCCESS)

Execution Logs:
 - Loading dictionary from BigQuery asiaone-generative-ai.branded_content.dictionary ...
 - Fetched 1677 dictionary rows from BigQuery
 - Fetched 1 prelim sponsor items for classification
 - Loaded 22 allowed industries from /app/data/reference/Old_to_New_Sector_Mapping.xlsx
 - Summary: 1 total rows | 1 passed (No Review) | 0 flagged for Review
 - DRY RUN enabled: Skipping BigQuery upload. Output saved to /app/output/...
 - Container called exit(0).
```

---

```text
========================================================================================
           BIM SYSTEM ARCHITECTURE & ENGINEERING REFERENCE IS COMPLETE
========================================================================================
 Cleaned Git repositories, container boundaries, BigQuery schemas, dictionary counts, 
 API endpoints, automated regression suites, and remote GitHub origin/main are 100% aligned.
========================================================================================
```
