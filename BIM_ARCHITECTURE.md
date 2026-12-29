# BIM V3.0 Authoritative Architecture & Requirements Specification

**Document Version:** 3.0.0  
**Last Updated:** December 29, 2026  
**Authoritative Environment:** `asiaone-generative-ai` (`asia-southeast1`)  
**Status:** Approved & Implemented

---

## 1. Executive Summary & Core Mission

The **Branded Content Intelligence & Monitoring (BIM)** system is an enterprise-grade competitive intelligence platform designed to monitor, detect, classify, cluster, and track commercial sponsored placements across Singapore's digital news ecosystem.

### Core Objectives:
1. **Accurate Publisher Monitoring:** Continuously monitor exactly nine canonical Singapore digital news publishers across **Website** and **Telegram** channels.
2. **Zero Hardcoding Guarantee:** Derive every dashboard statistic, graph, table, filter option, and operational health indicator from genuine production data stored in Google BigQuery.
3. **Lean & Understandable Architecture:** Eliminate architectural bloat, dead code, redundant frontend libraries, obsolete third-party discovery mechanisms (Huginn, Meta Ads), and unapproved feature expansions.
4. **Strict Stage 7 Suspension:** Maintain Facebook, Instagram, and TikTok integrations in a strictly suspended state (zero social records in active calculations or dashboard views).

---

## 2. Authoritative Production Environment

All production components operate in the Google Cloud Platform (GCP) project **`asiaone-generative-ai`** within the **`asia-southeast1`** region.

| Resource Type | Resource Identifier | Purpose & Active Configuration |
| :--- | :--- | :--- |
| **GCP Project** | `asiaone-generative-ai` | Authoritative single production project |
| **BigQuery Dataset** | `branded_content` | Clean serving and analytical tables (`asia-southeast1`) |
| **BigQuery Dataset** | `raw_ingestion` | Ingested post streams, metric observations, and operations logs |
| **Compute Engine VM** | `bim-monitoring-worker` | `e2-micro` (10 GB pd-standard boot disk, Debian 12 Bookworm), Static IPv4 `35.187.242.207`, Zone `asia-southeast1-a`, ~$7.51/month |
| **Systemd Service** | `bim-telegram-listener.service` | 24/7 continuous MTProto daemon on worker VM |
| **Cloud Run Service** | `bim-dashboard` | FastAPI analytical dashboard application (2 workers, Uvicorn) |
| **Cloud Scheduler** | `daily-website-ingestion` | Daily trigger at 01:00 SGT for Apify website scrapers |

### Authoritative BigQuery Data Assets:
- **`branded_content.sponsors`**: 1,097 active sponsored placements (714 Website, 383 Telegram), 4 soft-deleted duplicates (`deleted_at IS NOT NULL`), and 418 frozen Stage 7 social records (`deleted_at = 'STAGE_7_SUSPENDED'`).
- **`branded_content.dictionary`**: 1,890 verified entity-industry mapping entries spanning 22 canonical industries and 458 active sponsors.
- **`raw_ingestion.telegram_posts`**: 29,834 raw ingested Telegram messages (384 sponsored, 31 linked companion articles).
- **`raw_ingestion.telegram_metrics`**: Historical engagement metric observations across 5 checkpoints (retaining verified baselines).
- **`raw_ingestion.operations_log`**: Structured audit and telemetry log recording pipeline execution events and data updates.

---

## 3. The Nine Canonical Singapore News Publishers

BIM strictly monitors the following nine authorized Singapore publishers across both platforms:

| Publisher Name | Canonical Slug | Website Ingestion Method | Official Telegram Channel | Real-time Discovery |
| :--- | :--- | :--- | :--- | :--- |
| **Mothership** | `mothership` | Apify Daily Scraper | `@mothershipsg` | MTProto Event Stream |
| **The Straits Times** | `straitstimes` | Apify Daily Scraper | `@TheStraitsTimes` | MTProto Event Stream |
| **The Business Times** | `businesstimes` | Apify Daily Scraper | `@BusinessTimes` | MTProto Event Stream |
| **CNA** | `cna` | Apify Daily Scraper | `@caboradioradiocna` | MTProto Event Stream |
| **MustShareNews** | `mustsharenews` | Apify Daily Scraper | `@mustsharenews` | MTProto Event Stream |
| **Vulcan Post** | `vulcanpost` | Apify Daily Scraper | `@vulcanpost` | MTProto Event Stream |
| **AsiaOne** | `asiaone` | Apify Daily Scraper | `@asiaonecom` | MTProto Event Stream |
| **8days** | `8days` | Apify Daily Scraper | `@eightdayssg` | MTProto Event Stream |
| **RICE Media** | `ricemedia` | Apify Daily Scraper | `@ricemedia` | MTProto Event Stream |

---

## 4. End-to-End Pipeline Execution Flow

```mermaid
flowchart TD
    subgraph Stage1["Stage 1: Website Ingestion (01:00 SGT Daily)"]
        W1["Apify Scheduled Scrapers (9 Tasks)"] --> W2["Deduplication & Canonical URL Hashing"]
        W2 --> W3["Disclosure Tag Detection"]
    end

    subgraph Stage2["Stage 2: Telegram Discovery (24/7 Continuous MTProto)"]
        T1["Telegram Telethon Listener Daemon"] --> T2["Incoming Channel Event Handlers"]
        T2 --> T3["Native Message ID & Article Link Extraction"]
        T3 --> T4["Gap Recovery & Catch-Up on Restart"]
    end

    subgraph Stage3_4["Stages 3 & 4: Sponsorship Detection, Classification & Learning"]
        S1["Disclosure Pattern Matching"] --> S2["Multi-Sponsor Extraction"]
        S2 --> C1["Tier 1: Exact Dictionary Match"]
        C1 -->|No Match| C2["Tier 2: Corporate Suffix / Alias Match"]
        C2 -->|No Match| C3["Tier 3: Grounded Gemini 2.5 Flash"]
        C3 -->|Low Conf / Unresolved| Q1["Human Review Queue"]
        C3 -->|High Conf >= 0.85| D1["Safe Dictionary Learning (7 Criteria)"]
    end

    subgraph Stage5["Stage 5: Campaign & Package Clustering"]
        CL1["Canonical sponsor_id Resolution"] --> CL2["Semantic Initiative Clustering"]
        CL2 --> CL3["Package Grouping (72h Window / Linked Articles)"]
    end

    subgraph Stage6["Stage 6: Metrics Tracking Engine"]
        M1["5-Checkpoint Observation Schedule (1h, 3h, 8h, 24h, 48h)"] --> M2["MTProto Metrics Scraping (Views, Reactions, Forwards)"]
        M2 --> M3["Append Observations to raw_ingestion.telegram_metrics"]
    end

    subgraph StageServing["Stage Serving & Dashboard (Cloud Run)"]
        BQ1[("BigQuery: branded_content.sponsors")]
        BQ2[("BigQuery: branded_content.dictionary")]
        BQ3[("BigQuery: raw_ingestion.operations_log")]
        FAST["FastAPI Backend (dashboard/app.py)"]
        UI["BIM Analyst Dashboard & Pipeline Monitor"]
    end

    W3 --> S1
    T4 --> S1
    S2 --> M1
    CL3 --> BQ1
    D1 --> BQ2
    M3 --> BQ1
    BQ1 --> FAST
    BQ2 --> FAST
    BQ3 --> FAST
    FAST --> UI
```

---

## 5. Component Deep Dive & Architectural Standards

### 5.1 Website Ingestion Architecture (Stage 1)
- **Schedule:** Exactly one scheduled execution daily at 01:00 SGT.
- **Scraper Engine:** Dedicated Apify actor tasks configured for the 9 canonical news sites.
- **Canonical Record ID:** `web_` prefix followed by the first 16 characters of the SHA-256 hash of the canonical URL (`web_<sha256(canonical_url)[:16]>`).
- **Deduplication:** Historical placements verified against existing records; duplicate entries soft-deleted (`deleted_at` set).
- **Separation of Concerns:** Website ingestion never invokes Telegram ingestion or overwrites social media tables.

### 5.2 Telegram Real-Time Architecture (Stage 2)
- **Continuous MTProto Daemon:** Single Telethon session operating 24/7 on `bim-monitoring-worker` VM under systemd (`bim-telegram-listener.service`).
- **Full Channel Membership:** Authenticated service account joins and listens to all 9 official public channels.
- **Latency Performance:** Measured median discovery latency of **4.0 seconds** between Telegram publication and BigQuery raw ingestion.
- **Restart & Gap Catch-up:** On service restart or network interruption, the worker queries `MAX(message_id)` per channel and backfills any missed messages in reverse chronological order.
- **Article Link Preservation:** Companion Telegram posts sharing canonical publisher website URLs automatically populate `linked_articles` array in BigQuery (31 verified article links intact).

### 5.3 Sponsorship Detection & Multi-Sponsor Resolution (Stage 3)
- **Detection Patterns:** Rigorous regex patterns detecting disclosure tags: `#sp`, `#advertorial`, `#sponsored`, `Brought to you by`, `In partnership with`, `Sponsored by`, `Paid partnership`.
- **Multi-Sponsor Arrays:** Posts sponsored by joint initiatives (e.g. `[Ministry of Health, Health Promotion Board]`) are preserved as structured arrays with independent classification per sponsor entity.

### 5.4 Classification Engine & Safe Learning (Stage 4)
- **3-Tier Cascade:**
  1. **Tier 1 (Exact):** Normalized sponsor text exact match in `branded_content.dictionary`.
  2. **Tier 2 (Rules/Alias):** Stripped corporate entity markers (`Pte Ltd`, `LLC`, `Singapore`) and registered aliases.
  3. **Tier 3 (AI Assist):** Grounded Gemini 2.5 Flash classification constrained to the 22 canonical industry categories.
- **Safe Dictionary Learning:** Requires meeting 7 strict criteria before promoting a newly learned alias to the primary dictionary (minimum occurrences, consistent industry prediction, no editorial conflict, verified confidence >= 0.85).

### 5.5 Campaign & Package Clustering (Stage 5)
- **Sponsor Canonicalization:** All campaign and package groupings resolve to canonical `sponsor_id` (e.g. `SP0044`), preventing duplicated cards caused by display name variations (e.g. "Four Star" vs "Four Star Industries").
- **Semantic Campaign Clustering:** Groups placements by specific commercial initiative tokens and temporal windows, dissolving weak advertiser-wide buckets into precise campaigns.
- **Package Formation:** Bundles cross-platform placements (Website article + companion Telegram post) occurring within a strict 72-hour window or linked via explicit article URLs.

### 5.6 Engagement Metrics Tracking (Stage 6)
- **5-Checkpoint Tracking:** Telegram metrics are recorded at 5 authoritative discrete milestones:
  - **T+1h** (Immediate initial reach)
  - **T+3h** (Early velocity)
  - **T+8h** (Working-day momentum)
  - **T+24h** (24-hour baseline)
  - **T+48h** (Two-day campaign stabilization)
- **Telemetry Fields:** Total views, forwards, native reply counts, and full breakdown of emoji reactions.
- **Baseline Preservation:** Historical capture baselines (e.g. Vulcan Post Dec 25 posts 9984: 559 views, 9991: 384 views, 9993: 160 views) are preserved with original capture timestamps.

### 5.7 Analytical Dashboard & Pipeline Monitor
- **Default All-Time Unconstrained View:** API endpoints default to unconstrained date filtering, serving all 1,097 verified placements without artificial date caps.
- **Dynamic Filter Support:** Filtering by specific date range (e.g. 28 days) dynamically returns the exact subset (110 placements) and adjusts comparison baselines.
- **Dynamic Sales Opportunities:** Dynamically evaluates all 438 distinct non-AsiaOne advertisers across competitor publishers, displaying the true opportunity pool rather than an arbitrary 25-item UI query cap.
- **Dynamic Multi-Publisher Coverage:** Identifies 97 multi-publisher advertisers across the 9 canonical publishers, representing 21.2% of the 458 active sponsors.
- **Website vs. Telegram Segmentation:** Distinguishes 714 website placements from 383 Telegram placements, preventing total placement counts from being attributed solely to website articles.
- **Genuine Telemetry Reactions:** Channel-level emoji reactions display exact MTProto reaction counts (e.g. Mothership's 424 observed reactions) and true empty states (`—`) for channels with reactions disabled, without synthetic proportional weighting.
- **Dynamic Pipeline Telemetry:** Pipeline Monitor derives status from `raw_ingestion.operations_log`, displaying genuine run health, real publisher source timestamps, and dynamic prorated cost calculations.
- **Consolidated UI Components:** Eliminated redundant `apple_dropdown.js`; single consolidated custom select controller in `dashboard/static/dropdown.js`.

---

## 6. Deprecated & Retired Components

The following legacy components and abstractions have been audited, retired, and removed from production runtime:
1. **Huginn Discovery Integration:** Retired in favor of direct Apify scraping and MTProto real-time streaming; removed ~380 lines of dead sidebar code.
2. **Meta Ads & Third-Party Social Ingestion:** Retired from active pipelines; Stage 7 Facebook, Instagram, and TikTok ingestion strictly suspended.
3. **Redundant Custom Dropdowns:** Removed duplicate dropdown controllers; consolidated into single `dropdown.js`.
4. **Hardcoded August 2026 Fallbacks:** Removed artificial date filters and hardcoded KPI fallbacks (`|| 150`, `|| 79`, `|| 10`, `|| 25`).
5. **Static Cost Constants:** Replaced static $14.85 and $41.22 cost blocks with dynamic telemetry-derived formulas labeled `basis_type: "estimated"`.
6. **Docker Bloat:** Updated `.dockerignore` and Dockerfiles with selective layer copying to exclude all historical screenshots, workbooks, CSVs, and scratch scripts from production images.

---

## 7. Verification Standards & Acceptance Thresholds

Every deployment must satisfy the following automated verification suite:
- **Unit Test Suite:** 100% pass rate across 41 unit tests in `tests/`.
- **Authoritative Dashboard Audit:** 100% pass rate across 15 BigQuery integration tests in `scratch/run_full_dashboard_audit_tests.py`.
- **Dynamic Data Regression Suite:** 100% pass rate across all dynamic filter and telemetry tests in `scratch/test_dynamic_data_changes.py`.
