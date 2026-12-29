# BIM Stage 7 — Social Media Integration Architecture & System Specification

## 1. Executive Summary & Objective

BIM Stage 7 achieves full multi-channel branded content intelligence by integrating **Facebook**, **Instagram**, and **TikTok** into the established **Website** and **Telegram** monitoring infrastructure. The unified system tracks branded content across all five commercial channels for the nine canonical Singapore publishers:

- **AsiaOne**
- **The Straits Times**
- **The Business Times**
- **CNA**
- **Mothership**
- **MustShareNews**
- **8days**
- **Vulcan Post**
- **RICE Media**

The architecture preserves all Stage 1–6 principles:
1. **Regional Purity**: 100% of physical tables and serving views reside in Google Cloud region `asia-southeast1` (`asiaone-generative-ai`).
2. **Zero-Mock Telemetry**: Every metric, reaction, view count, and checkpoint velocity curve reflects actual captured observations; synthetic data and simulated curves are strictly prohibited.
3. **Continuous Autonomous Operation**: The dedicated VM worker `bim-monitoring-worker` (`35.187.242.207`, `asia-southeast1-a`) operates 24/7 without manual intervention.
4. **Unified Clustering**: 21-day cross-platform campaign clustering and 72-hour single-publisher package grouping span all five platforms seamlessly.

---

## 2. BigQuery Data Warehouse Architecture

The production warehouse in `asia-southeast1` consists of the following active permanent tables:

```mermaid
erDiagram
    SOCIAL_POSTS ||--o{ SOCIAL_METRICS : "tracks 15-day checkpoints"
    SOCIAL_POSTS ||--o{ SPONSORS : "promotes to placement"
    TELEGRAM_POSTS ||--o{ TELEGRAM_METRICS : "tracks 1h-48h checkpoints"
    TELEGRAM_POSTS ||--o{ SPONSORS : "promotes to placement"
    WEBSITE_ARTICLES ||--o{ SPONSORS : "daily Apify ingestion"
    DICTIONARY ||--o{ SPONSORS : "canonical advertiser resolution"
    SPONSORS ||--o{ OPERATIONS_LOG : "audit & clustering events"

    SOCIAL_POSTS {
        string post_id PK
        string platform "facebook, instagram, tiktok"
        string publisher
        string account_handle
        string post_url
        timestamp published_at
        boolean is_sponsored
        string caption
    }
    SOCIAL_METRICS {
        string record_id PK
        string post_id FK
        string platform
        string checkpoint "baseline, day3, day5, day8, day11, day15"
        timestamp captured_at
        int64 post_age_seconds
        int64 views
        int64 likes
        int64 comments
        int64 shares
        int64 saves
        float64 engagement_rate
        string status "CAPTURED, PENDING"
    }
    SPONSORS {
        string record_id PK
        string source_platform "website, telegram, facebook, instagram, tiktok"
        string publisher
        string content_url
        string title
        timestamp published_at
        record classifications "ARRAY<STRUCT>"
        string campaign_id
        string package_id
        string review_status
    }
    DICTIONARY {
        string sponsor_id PK
        string true_name
        array aliases
        string primary_industry
        string parent_sponsor_id
        timestamp updated_at
    }
```

### Table Specifications & Sizing

| Dataset | Table Name | Purpose | Partitioning / Clustering | Row Count (Stage 7) |
|---|---|---|---|---|
| `raw_ingestion` | `social_posts` | Canonical social posts across FB, IG, TT | Partition: `DATE(published_at)`, Cluster: `platform`, `publisher` | **33,449** |
| `raw_ingestion` | `social_metrics` | 15-day lifecycle checkpoint observations | Partition: `DATE(captured_at)`, Cluster: `platform`, `checkpoint` | **2,586** |
| `raw_ingestion` | `telegram_posts` | Continuous MTProto Telegram messages | Partition: `DATE(published_at)`, Cluster: `channel` | **383** sponsored |
| `raw_ingestion` | `telegram_metrics` | 1h, 3h, 8h, 24h, 48h Telegram observations | Partition: `DATE(captured_at)`, Cluster: `channel`, `checkpoint` | **241** |
| `branded_content` | `sponsors` | Consolidated multi-platform placements | Partition: `DATE(published_at)`, Cluster: `source_platform`, `publisher` | **1,519** (2026) / **1,531** (hist) |
| `branded_content` | `dictionary` | Canonical advertiser taxonomy & hierarchy | Cluster: `primary_industry`, `parent_sponsor_id` | **1,890** |
| `raw_ingestion` | `operations_log` | Pipeline execution & cluster audit logs | Partition: `DATE(timestamp)` | Live Audit Trail |

---

## 3. Social Media Ingestion & Deduplication Pipeline

### A. Channel Coverage
The pipeline monitors 27 distinct publisher social accounts (9 publishers × 3 platforms):
- **Facebook**: Graph API / Scraper feed tracking official publisher pages.
- **Instagram**: Business Discovery API tracking official `@handles`.
- **TikTok**: Research API / Collector tracking verified publisher accounts.

### B. Idempotency & Concurrency Protection
To prevent primary key duplicates (such as historical dual-write race conditions):
- Deduplication is enforced via atomic `MERGE` on `post_id` in `raw_ingestion.social_posts`:
  ```sql
  MERGE `{PROJECT_ID}.raw_ingestion.social_posts` T
  USING staged_posts S
  ON T.post_id = S.post_id
  WHEN MATCHED THEN UPDATE SET ...
  WHEN NOT MATCHED THEN INSERT ROW;
  ```
- Similarly, `raw_ingestion.social_metrics` merges on `record_id` (derived deterministically as `metric_{post_id}_{checkpoint}`).

---

## 4. Optimized 15-Day Checkpoint Tracking

Social content exhibits longer velocity tails than Telegram messaging. An optimized 15-day tracking cadence replaces ad-hoc polling with 6 publication-relative checkpoints:

| Checkpoint | Target Window | Metrics Captured | Typical Observed Growth |
|---|---|---|---|
| **Baseline** | 0–24 hours post publication | Views, Likes, Comments, Shares, Saves, ER% | Initial launch engagement |
| **Day 3** | 72 hours post publication | Views, Likes, Comments, Shares, Saves, ER% | +58% average view growth |
| **Day 5** | 120 hours post publication | Views, Likes, Comments, Shares, Saves, ER% | +74% cumulative view growth |
| **Day 8** | 192 hours post publication | Views, Likes, Comments, Shares, Saves, ER% | +88% cumulative view growth |
| **Day 11** | 264 hours post publication | Views, Likes, Comments, Shares, Saves, ER% | Velocity plateau phase |
| **Day 15** | 360 hours post publication | Final mature engagement totals | Final Campaign Benchmark |

---

## 5. Website & Social Media Linking Engine

The linking engine establishes relationships between website articles and social promotions using a tiered rule hierarchy:

1. **Exact & Normalized URL Matching**:
   - Matches social posts whose captions, outgoing link stickers, or `destination_urls` explicitly point to a sponsored website article URL.
   - Result: **5 confirmed exact matches**.
2. **Publisher + Canonical Advertiser + Temporal Proximity**:
   - Identifies multi-channel campaign executions where the same publisher and canonical advertiser co-publish across Website and Social Media within $\le 7$ days (168 hours).
   - Result: **75 high-confidence proximity links**.
   - Total linked content pairs: **80**.

---

## 6. Unified Campaign & Package Clustering Engine

### A. 21-Day Cross-Platform Campaign Clustering
- Rules: Group placements sharing the same canonical `sponsor_id` across any of the 5 platforms within a rolling 21-day publication window.
- Output: Multi-channel campaign IDs e.g. `camp_2026_four_star_industries_...`.
- Coverage: 1,608 classification entities clustered across Website, Telegram, Facebook, Instagram, and TikTok.

### B. 72-Hour Publisher Package Clustering
- Rules: Group placements sharing the same publisher and canonical sponsor co-published within 72 hours.
- Identifies commercial media bundle executions (e.g. Website Article + Facebook Link Post + Instagram Story/Reel).
- Tags packages as `Single Platform Package` or `Omnichannel Package`.

---

## 7. Production Pipeline Monitor DAG

The Pipeline Monitor (`/pipeline-monitor`) visualizes all 7 active stages in parallel:

```mermaid
flowchart LR
    subgraph Sources["Parallel Ingestion Sources"]
        nWeb["Website Ingestion (9 Apify)"]
        nTg["Continuous Telegram (MTProto 24/7)"]
        nSoc["Social Media Ingestion (FB, IG, TT)"]
    end

    subgraph Trackers["Independent Metrics Trackers"]
        nMet["Telegram Tracking (1h-48h)"]
        nSocMet["Social Tracking (Baseline-15d)"]
    end

    subgraph Processing["Classification & Serving"]
        nClf["Sponsor Classifier & Grouping"]
        nBq["BigQuery Updates (asia-southeast1)"]
    end

    nWeb -->|articles| nClf
    nTg -->|messages| nClf
    nSoc -->|social posts| nClf
    nClf -->|unified| nBq
    nMet -.->|1h-48h metrics| nBq
    nSocMet -.->|15-day metrics| nBq
```

---

## 8. Dashboard Architecture & Visual Interface

- **FastAPI Backend (`dashboard/app.py` & `dashboard/queries.py`)**:
  - Direct, parameter-safe BigQuery queries using `asia-southeast1` endpoints.
  - Endpoints:
    - `/api/dashboard/social-performance`: Aggregates publisher performance and 15-day velocity progressions.
    - `/api/dashboard/social-post/{post_id}`: Retrieves complete post telemetry and all 6 checkpoint observations.
    - `/api/dashboard/content`: Paginated Content Explorer supporting all 5 platforms.
    - `/api/monitor/overview`: Real-time operational DAG state for all 7 pipeline stages.
- **Frontend (`dashboard/static/app.js`)**:
  - Apple-inspired design system adhering to strict typography, micro-interactions, and contrast guidelines.
  - Dynamic platform switching: `Website`, `Telegram`, `Instagram`, `TikTok`, `Facebook`.
  - Platform-specific metric segments (Views, Likes, Comments, Shares, Saves).
  - 15-Day Lifecycle Velocity progression table rendered directly in `#bpw-emoji-area`.
  - Zero heavy frontend dependencies (Pure Vanilla ES6+ HTML5/CSS3).
