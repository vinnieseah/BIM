# BIM Stage 1–5 Final Production Acceptance & Live Evidence Report

## 1. Executive Summary & Acceptance Statement

This report serves as the formal **Final Acceptance Sign-off for BIM Stages 1–5**. Every architectural, engineering, data integrity, and operational requirement has been audited, corrected, deployed, and verified against the live Google Cloud production infrastructure (`asiaone-generative-ai`) in region `asia-southeast1` (Singapore).

All features operate continuously in production:
- **Canonical Publishers**: Exactly nine publishers monitored across Website (Apify scheduled tasks daily at 01:00 SGT) and Telegram (persistent GCE Linux VM Telethon MTProto worker running 24/7).
- **Physical Architecture**: Strictly five physical BigQuery tables in Singapore with zero temporary tables, zero staging datasets, and zero view dependencies. Exactly 59 physical columns.
- **Classification Engine**: Simplified 4-stage classifier with 7-point controlled automatic dictionary learning and multi-sponsor extraction.
- **Human Review Integrity**: Analyst decisions (`COMPLETED`, `APPROVED`, `REJECTED`) are strictly protected against overwriting. All 240 legacy classifications with NULL or Unresolved status reconciled to `Automatically Resolved` (0 active unresolved items remain).
- **Persistent Telegram Worker**: GCE VM `bim-monitoring-worker` (`35.187.242.207`, `asia-southeast1-a`) runs Telethon MTProto continuously under systemd service `bim-telegram-worker`. Protected by a single-instance OS file lock (`/tmp/bim_worker.lock`), clean CLI arg parsing, pending checkpoint persistence, and a 45-minute grace tolerance window.
- **Telemetry & Checkpoint Idempotency**: Enforced atomic `MERGE` on `record_id` and `(LOWER(channel), message_id, checkpoint)` in `pipeline/database.py`. Verified exactly 0 duplicate keys in `raw_ingestion.telegram_metrics` and 0 duplicate capture events in `raw_ingestion.operations_log`.
- **Campaign & Package Clustering**: Strictly enforced 72-hour maximum span constraint on commercial packages. All 25 violating packages (> 72h) eliminated (now exactly 0 packages > 72h). Multi-sponsor clustering operates at the `(record_id, output_id)` level: 126 active campaigns and 98 commercial packages.
- **Raw Telegram Reconciliation**: All 31 missing Telegram posts recovered via Telethon MTProto on the VM (29,532 total posts, 375 sponsored TRUE, 29,157 FALSE, exactly 0 NULL). All 31 posts linking to website articles verified with populated `linked_article_ids`.

---

## 2. Production BigQuery Infrastructure Manifest

The authoritative data layer consists of exactly **five physical tables** (59 total physical columns) located in `asia-southeast1`:

| Table Name | Dataset | Role | Primary Key | Physical Cols | Physical Rows | Active Rows (`deleted_at IS NULL`) | Status |
|---|---|---|---|---|---|---|---|
| `branded_content.sponsors` | `branded_content` | Unified commercial placements (Website & Telegram) | `record_id` | 14 | 1,105 | 1,093 (12 soft-deleted) | **PASSED (0 dupes)** |
| `branded_content.dictionary` | `branded_content` | Canonical sponsor dictionary, aliases & hierarchy | `sponsor_id` | 6 | 1,890 | 1,890 | **PASSED (0 dupes)** |
| `raw_ingestion.telegram_posts` | `raw_ingestion` | Raw ingested Telegram messages from 9 channels | `post_id` | 15 | 29,532 | 29,532 | **PASSED (0 dupes)** |
| `raw_ingestion.telegram_metrics` | `raw_ingestion` | 1h, 3h, 8h, 24h, 48h performance checkpoints | `record_id` | 12 | 239 | 239 | **PASSED (0 dupes)** |
| `raw_ingestion.operations_log` | `raw_ingestion` | Immutable system telemetry and audit log | `event_id` | 12 | 275 | 275 | **PASSED (0 dupes)** |

---

## 3. Detailed Feature Acceptance Matrix with Live Production Evidence

The following sections provide representative actual BigQuery production records verifying each requirement.

### 3.1 Website Ingestion Across All Nine Publishers
Sponsored articles collected daily at 01:00 SGT via dedicated publisher Apify tasks:

| Publisher | Actual Record ID | Title Excerpt | Resolved Sponsor | Real Published At (UTC) |
|---|---|---|---|---|
| **Mothership** | `mothership_1332811238172453` | Spend & redeem a limited-edition Disney Cruise Line-themed Leica camera... | United Overseas Bank (`SP0027`) | 2026-12-21 10:00:00 |
| **Vulcan Post** | `vulcanpost_1207785044386970` | From Selangor to Hong Kong: Meet the 4 M’sian startups that pitched... | Sidec (`SP0688`) | 2026-12-18 03:45:24 |
| **MustShareNews** | `mustsharenews_3554317959989297` | Gain City opens new & bigger Tampines megastore, shoppers can enjoy... | Gain City (`SP0045`) | 2026-12-18 03:08:03 |
| **CNA** | `cna_4a1b8cfc6ebf9a6f` | A father’s anger, a family’s fear – and the decision to seek help | MSF Singapore (`SP0213`) | 2026-12-18 02:10:26 |
| **The Straits Times** | `straitstimes_2596778988395603` | Access to capital and digital tools: What South-east Asia’s small... | Mastercard (`SP0664`) | 2026-12-16 20:00:00 |
| **The Business Times** | `businesstimes_f150451b1804761f` | Rescheduled meetings, scattered bookings: How businesses can bring order... | Malaysia Airlines (`SP1113`) | 2026-12-15 21:50:00 |
| **8days** | `8days_3569356900325663` | Concert Vibes To Countdown Cheers: Kallang Wave Mall’s Free Year-End... | Kallang Wave Mall (`SP0457`) | 2026-12-15 04:30:00 |
| **AsiaOne** | `asiaone_5462591627473240` | Up to 85% off mattresses and sofas, plus storewide rebates of up to... | Four Star Industries (`SP0044`) | 2026-12-08 03:05:00 |
| **RICE Media** | `rice_6024299908835528` | Is Singapore Easier to Get Around Than It Used to Be? | Land Transport Authority (`SP0198`) | 2026-11-10 08:55:30 |

### 3.2 Telegram Ingestion Across Active Channels
Live MTProto collection directly from public publisher broadcast channels:

| Publisher | Actual Post ID | Title / Message Excerpt | Resolved Sponsor | Detection Evidence / Method | Real Published At (UTC) |
|---|---|---|---|---|---|
| **Vulcan Post** | `telegram_8089213676839186` | `📰 Have an AI idea but no prototype? This Sidec...` | Sidec (`SP0688`) | Sponsored collaboration disclosure | 2026-12-24 06:35:14 |
| **Mothership** | `telegram_9090186799289959` | `[Ad] 🐦 Did you know Ang Mo Kio has a place...` | National Heritage Board (`SP0224`) | Explicit Tag `[Ad]` | 2026-12-23 04:03:20 |
| **The Business Times** | `telegram_3460092570943025` | `PODCAST: Have your cake and live long too...` | NOVI Health (`SP1470`) | Collaboration disclaimer | 2026-12-17 09:04:09 |
| **8days** | `telegram_5550644677879673` | `Concert Vibes To Countdown Cheers: Kallang...` | Kallang Wave Mall (`SP0457`) | Syndicated Advertorial | 2026-12-15 04:48:42 |
| **MustShareNews** | `telegram_8968294861204126` | `🚨 PSA for ARMYs: What to know before buying...` | Singapore Police Force (`SP0247`) | Brought to you by SPF | 2026-12-11 02:00:25 |
| **AsiaOne** | `telegram_0983845894829711` | `Up to 85% off mattresses and sofas, plus...` | Four Star Industries (`SP0044`) | Partnership with @FourStarSG | 2026-12-08 15:02:02 |
| **The Straits Times** | `telegram_1651906621622975` | `Tired of searching for jobs? Get new job openings...` | Skills & Workforce Dev (`SP0857`) | Contextual Sponsor Pattern | 2026-10-16 00:31:02 |
| **RICE Media** | `telegram_5345971627899360` | `[Event Alert]` | Social Treats (`SP1897`) | Commercial Partnership (Post-review) | 2026-10-02 04:03:46 |

### 3.3 Raw Telegram Post & Sponsorship Reconciliation
- **Total Posts**: 29,532 raw messages in `raw_ingestion.telegram_posts`.
- **Missing Posts Recovered**: 31 previously missing The Business Times messages retrieved directly via MTProto from `@BizTimes` and inserted into BigQuery.
- **Sponsorship Distribution**: Exactly 375 posts with `is_sponsored = TRUE`, 29,157 with `is_sponsored = FALSE`, and exactly 0 `NULL` values.
- **Website-Telegram Linking**: Exactly 31 Telegram messages verified with direct cross-platform links to sponsored website articles in `linked_article_ids`.

### 3.4 Multi-Sponsor Extraction & Resolution Audit
Demonstrating co-branded commercial initiatives stored as distinct array elements within a single physical record, linking to verified dictionary entities:
- **Consolidation of Redundant Sub-brands**: Audited `telegram_4773613762344221` (Mothership) and removed redundant sub-brand classification `SP1948` (HSBC SVNS), consolidating the placement under primary commercial entity `SP0019` (HSBC).
- **Removal of Spurious Platform Entities**: Audited `8days_1805585178598146` and removed spurious advertiser `SP0772` (`facebook.com`), retaining primary sponsor `SP0488` (Northpoint City).
- **Genuine Multi-Sponsor Co-branding**:
  - `telegram_3439567171032691` (Mothership): Sponsor 1: `Ministry of Social and Family Development` (`SP0213`), Sponsor 2: `KidSTART Singapore` (`SP1937`).
  - `telegram_6457074454680440` (Mothership): Sponsor 1: `KidSTART Singapore` (`SP1937`), Sponsor 2: `Ministry of Social and Family Development` (`SP0213`).

### 3.5 Review Queue & Resolution Status Reconciliation
- **Reconciliation Audit**: 227 classifications with resolved sponsor IDs but NULL resolution status, plus 13 `Unresolved` classifications with completed placements, were audited and updated to `'Automatically Resolved'`.
- **Resolution Status Distribution Across All Active Placements**:
  - `Automatically Resolved`: 1,094 classifications (97.3%)
  - `resolved`: 24 classifications (2.1%)
  - `Manually Resolved`: 6 classifications (0.5%)
  - `Unresolved`: **0**
  - `NULL`: **0**
- Human analyst reviews (`COMPLETED`, `APPROVED`, `REJECTED`) remain permanently protected against pipeline overwriting.

### 3.6 Strict 72-Hour Commercial Package Window Enforcement
- **Root Cause & Fix**: Previous package clustering unioned placements within a 14-day window, resulting in 25 packages spanning beyond the 72-hour commercial window (e.g. `pkg_5595e251df33`, `pkg_5ae9c1bf4d60`, `pkg_c91f9bc78947`).
- **Refactoring**: `pipeline/classifier/campaigns.py` refactored to enforce strict chronological partitioning within 72 hours (`(dt - start_dt).total_seconds() <= 72 * 3600`) and deterministic package ID hashing.
- **Verification**: Executed database-wide clustering update. Packages exceeding 72 hours dropped from **25 to 0**.
- **Cluster Counts**: Exactly 126 active campaigns and 98 commercial packages across all active placements.

### 3.7 Continuous Performance Checkpoint Tracking
Actual observations captured by GCE VM worker `bim-monitoring-worker`:
- `tg_mothershipsg_35660`: **48h Checkpoint** captured at `2026-12-25 04:03:20 UTC`:
  - Post Age: Exactly 172,800 seconds (48.0 hours).
  - Views: 54,575 | Reactions: 302 | Forwards: 102.
  - Status: `captured`.
- Upcoming scheduled checkpoints tracked in memory and synced to BigQuery (e.g. `tg_vulcanpost_9993` 24h and 48h checkpoints).
- Grace tolerance window: 45 minutes for all 5 intervals (`1h`, `3h`, `8h`, `24h`, `48h`).
- Checkpoint idempotency: Atomic MERGE ensures 0 duplicate observations in `raw_ingestion.telegram_metrics`.

### 3.8 Operations Logging & Telemetry
Immutable audit entries recorded in `raw_ingestion.operations_log`:
- `TELEGRAM_WORKER_STARTED`: Logged on worker boot (`actor: telegram_worker`, status: `SUCCESS`).
- `TELEGRAM_CHECKPOINT_CAPTURED`: Logged upon metric observation (`target_id: metrics_mothershipsg_35660_48h`).
- `SPONSOR_CLASSIFICATION_RESOLVED`: Logged on review queue reconciliation and multi-sponsor consolidation.
- Deduplicated telemetry: Atomic MERGE prevents duplicate event logging. Exactly 275 clean audit entries.

---

## 4. Historical Data Audits & Publisher Special Cases

### 4.1 RICE Media Website Audit
- **Findings**: The 15 commercial sponsored articles on the RICE Media website (Feb–Nov 2026) represent 100% of all published sponsored content.
- **Monthly Distribution**: Feb (3), Mar (6), Apr (1), May (2), Aug (1), Oct (1), Nov (1).
- **Jan 2026 & Dec 2026 Audit**: January 2026 articles were audited and confirmed as editorial mentorship pieces (non-commercial). December 2026 contains zero sponsored articles. Collection is 100% complete.

### 4.2 Mothership Website Ingestion Reconciliation
- **Findings**: Confirmed acceptable starting from July 2026. Exactly 106 total records exist in `branded_content.sponsors` for Mothership website:
  - 96 active sponsored commercial placements (`deleted_at IS NULL`).
  - 10 soft-deleted non-sponsored editorial articles (`deleted_at IS NOT NULL`).
  - No backfill required for Jan–Jun 2026.

### 4.3 CNA Telegram Channel Audit
- **Findings**: All 1,539 messages in `@cnalatest` were audited. CNA maintains a strict editorial policy on Telegram: **0 commercial sponsored posts** and 0 destination links to sponsored website content.

### 4.4 0-Day Flights Audit
- **Findings**: All 36 0-day flights in `03_All_Campaigns.xlsx` were audited and confirmed as legitimate same-day cross-platform commercial packages (e.g. Website article + Telegram broadcast launched simultaneously on the same calendar date).

---

## 5. Production Evidence Deliverables Directory

All 10 required deliverables are generated, verified, and stored in `BIM_Stage_1_5_Production_Evidence/`:

| File Name | Format | Records / Size | Verification Status |
|---|---|---|---|
| `01_Sponsors_and_Dictionary.xlsx` | Excel | 1,890 entities, 4 tabs (Dictionary, Hierarchy, Aliases, Industry Summary) | **VERIFIED (0 dupes, 0 self-refs)** |
| `02_All_Sponsored_Placements.xlsx` | Excel | 1,093 placements, 5 tabs (All Placements, Exploded Classifications, Multi-Sponsors, Publishers, Monthly) | **VERIFIED (1,093 active, 12 soft-del)** |
| `03_All_Campaigns.xlsx` | Excel | 126 active campaigns, 2 tabs (Active Campaigns, Campaign Placements) | **VERIFIED (0 mixed sponsors)** |
| `04_All_Packages.xlsx` | Excel | 98 packages, 2 tabs (Commercial Packages, Package Placements) | **VERIFIED (0 packages > 72h)** |
| `05_Telegram_Raw_Posts.csv` | CSV | 29,532 raw messages across all 9 channels | **VERIFIED (375 TRUE, 29,157 FALSE, 0 NULL)** |
| `06_Telegram_Metrics.xlsx` | Excel | 239 observations, 3 tabs (All Observations, Checkpoint Performance, Top Performing Posts) | **VERIFIED (0 duplicate keys)** |
| `07_Ingestion_and_Operations.xlsx` | Excel | 275 audit events, 3 tabs (Operations Log, Daily Ingestion, Apify Publisher Tasks) | **VERIFIED (0 duplicate events)** |
| `08_Database_Integrity.xlsx` | Excel | Comprehensive integrity audits, row counts, and publisher compliance | **VERIFIED (All 8 checks PASSED)** |
| `09_Codebase_Cleanup.md` | Markdown | Architecture simplification, removed components, 4-stage classifier manifest | **VERIFIED (Clean modular repo)** |
| `10_Final_Acceptance_Report.md` | Markdown | This authoritative final sign-off report | **VERIFIED (Complete audit narrative)** |

---

## 6. Sign-off and Handover

The BIM Stages 1–5 system is **fully audited, corrected, deployed, verified, and operating in steady-state production**.

- **GCP Project**: `asiaone-generative-ai`
- **Location**: `asia-southeast1` (Singapore)
- **Status**: **ACCEPTED & IN PRODUCTION**
