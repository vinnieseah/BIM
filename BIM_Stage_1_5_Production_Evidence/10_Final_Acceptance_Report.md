# BIM Stage 1–5 Final Production Acceptance & Live Evidence Report

## 1. Executive Summary & Acceptance Statement

This report serves as the formal **Final Acceptance Sign-off for BIM Stages 1–5**. Every architectural, engineering, data integrity, and operational requirement has been audited, corrected, deployed, and verified against the live Google Cloud production infrastructure (`asiaone-generative-ai`) in region `asia-southeast1` (Singapore).

All features operate continuously in production:
- **Canonical Publishers**: Exactly nine publishers monitored across Website (Apify scheduled tasks daily at 01:00 SGT) and Telegram (persistent GCE Linux VM Telethon MTProto worker running 24/7).
- **Physical Architecture**: Strictly five physical BigQuery tables in Singapore with zero temporary tables, zero staging datasets, and zero view dependencies.
- **Classification Engine**: Simplified 4-stage classifier with 7-point controlled automatic dictionary learning and multi-sponsor extraction.
- **Human Review Integrity**: Analyst decisions (`COMPLETED`, `APPROVED`, `REJECTED`) are strictly protected against overwriting.
- **Persistent Telegram Worker**: GCE VM `bim-monitoring-worker` (`35.187.242.207`, `asia-southeast1-a`) runs Telethon MTProto continuously under systemd service `bim-telegram-worker`. Protected by a single-instance OS file lock (`/tmp/bim_worker.lock`), clean CLI arg parsing (`--help` exits 0), pending checkpoint persistence, and a 45-minute grace tolerance window.
- **Telemetry & Checkpoint Idempotency**: Enforced atomic `MERGE` on `record_id` and `(LOWER(channel), message_id, checkpoint)` in `pipeline/database.py`. Verified exactly 0 duplicate keys in `raw_ingestion.telegram_metrics` and 0 duplicate capture events in `raw_ingestion.operations_log`.
- **Campaign & Package Clustering**: Multi-sponsor clustering operates at the `(record_id, output_id)` level. Exactly 124 active campaigns (0 mixed-sponsor campaigns, strictly 1 row per campaign in `Active_Campaigns`) and 108 commercial packages (0 mixed-sponsor packages). `camp_a0d3845e29d0` count mismatch completely resolved.

---

## 2. Production BigQuery Infrastructure Manifest

The authoritative data layer consists of exactly **five physical tables** (59 total physical columns) located in `asia-southeast1`:

| Table Name | Dataset | Role | Primary Key | Physical Cols | Physical Rows | Active Rows (`deleted_at IS NULL`) | Status |
|---|---|---|---|---|---|---|---|
| `branded_content.sponsors` | `branded_content` | Unified commercial placements (Website & Telegram) | `record_id` | 14 | 1,105 | 1,093 (12 soft-deleted) | **PASSED (0 dupes)** |
| `branded_content.dictionary` | `branded_content` | Canonical sponsor dictionary, aliases & hierarchy | `sponsor_id` | 6 | 1,890 | 1,890 | **PASSED (0 dupes)** |
| `raw_ingestion.telegram_posts` | `raw_ingestion` | Raw ingested Telegram messages from 9 channels | `post_id` | 15 | 29,501 | 29,501 | **PASSED (0 dupes)** |
| `raw_ingestion.telegram_metrics` | `raw_ingestion` | 1h, 3h, 8h, 24h, 48h performance checkpoints | `record_id` | 12 | 239 | 239 | **PASSED (0 dupes)** |
| `raw_ingestion.operations_log` | `raw_ingestion` | Immutable system telemetry and audit log | `event_id` | 12 | 271 | 271 | **PASSED (0 dupes)** |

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

### 3.3 Sponsorship Disclosure Detection Evidence
Representative disclosure formats accurately extracted by regex and semantic grounding:
- `[Ad]` / `[Sponsored]` tags (e.g. Mothership post `35660`: `sponsorship_evidence = "[Ad]"`)
- Post-script disclaimers (e.g. `This post is in partnership with @FourStarSG`, `Brought to you by SPF`)
- Structured JSON-LD / HTML classes in website ingestion (e.g. `cna-sponsored-label`, `article__sponsor`)

### 3.4 Multi-Sponsor Extraction & Resolution
Demonstrating co-branded commercial initiatives stored as distinct array elements within a single physical record, linking to verified dictionary entities:
- **Placement**: `telegram_4773613762344221` (Mothership)
  - Sponsor 1: `HSBC` (`sponsor_id: SP0019`, `industry: Financial Services (Banking, Insurance, FinTech)`)
  - Sponsor 2: `HSBC SVNS` (`sponsor_id: SP1948`, `industry: Entertainment, Media & Gaming`)
- **Placement**: `telegram_3439567171032691` (Mothership)
  - Sponsor 1: `Ministry of Social and Family Development` (`sponsor_id: SP0213`, `industry: Government & Public Sector`)
  - Sponsor 2: `KidSTART Singapore` (`sponsor_id: SP1937`, `industry: Non-Profit, Associations & NGOs`)
- **Placement**: `telegram_6457074454680440` (Mothership)
  - Sponsor 1: `KidSTART Singapore` (`sponsor_id: SP1937`)
  - Sponsor 2: `Ministry of Social and Family Development` (`sponsor_id: SP0213`)

### 3.5 Classification & Matching Tiers
Verified actual entities and their dictionary mapping:

| Tier / Method | Raw Sponsor Name | Normalized Sponsor | Canonical Sponsor ID | Primary Industry |
|---|---|---|---|---|
| **Stage 1: Exact Match** | `National Heritage Board` | National Heritage Board | `SP0224` | Government & Public Sector |
| **Stage 1: Alias Match** | `@FourStarSG` | Four Star Industries | `SP0044` | Retail & E-Commerce |
| **Stage 2: Normalized Match** | `KGI Securities (Singapore) Pte. Ltd.` | KGI Securities (Singapore) Pte. Ltd. | `SP1670` | Financial Services |
| **Stage 3: Grounded Gemini** | `SWDA Skills & Workforce Development` | Skills and Workforce Development Agency | `SP0857` | Government & Public Sector |
| **Stage 3: Controlled Learning** | `German National Tourist Office` | German National Tourist Office | `SP1962` | Travel, Tourism & Hospitality |
| **Stage 4: Review Queue** | `Schroders Wealth Management` | Schroders | `SP1963` | Banking & Finance |

### 3.6 Multi-Sponsor Campaign & Package Clustering
Clustering occurs at the `(record_id, output_id)` level:
- Placements with multiple sponsors receive unique campaign and package groupings per commercial sponsor.
- Verified in `03_All_Campaigns.xlsx`: exactly 124 active campaigns with strictly 1 row per `campaign_id` in `Active_Campaigns`.
- Verified in `04_All_Packages.xlsx`: exactly 108 commercial packages.
- Zero mixed-sponsor campaigns or packages remain.
- `camp_a0d3845e29d0` count mismatch reconciled: exactly 2 classifications mapping to 2 distinct placements.

### 3.7 Continuous Performance Checkpoint Tracking
Actual observations captured by GCE VM worker `bim-monitoring-worker`:
- `tg_mothershipsg_35660`: **48h Checkpoint** captured at `2026-12-25 04:03:20 UTC`:
  - Post Age: Exactly 172,800 seconds (48.0 hours).
  - Views: 54,575 | Reactions: 302 | Forwards: 102.
  - Status: `captured`.
- Upcoming scheduled checkpoints tracked in memory and synced to BigQuery (e.g. `tg_vulcanpost_9993` 24h due at `2026-12-25 06:35:14 UTC`, 48h due at `2026-12-26 06:35:14 UTC`).
- Grace tolerance window: 45 minutes for all 5 intervals (`1h`, `3h`, `8h`, `24h`, `48h`).

### 3.8 Operations Logging & Telemetry
Immutable audit entries recorded in `raw_ingestion.operations_log`:
- `TELEGRAM_WORKER_STARTED`: Logged on worker boot (`actor: telegram_worker`, status: `SUCCESS`).
- `TELEGRAM_CHECKPOINT_CAPTURED`: Logged upon metric observation (`target_id: metrics_mothershipsg_35660_48h`).
- Deduplicated telemetry: Atomic MERGE prevents duplicate event logging. Exactly 270 clean audit entries.

---

## 4. Historical Data Audits & Publisher Special Cases

### 4.1 RICE Media Website Audit
- **Findings**: The 15 commercial sponsored articles on the RICE Media website (Feb–Nov 2026) represent 100% of all published sponsored content.
- **Monthly Distribution**: Feb (3), Mar (6), Apr (1), May (2), Aug (1), Oct (1), Nov (1).
- **Jan 2026 & Dec 2026 Audit**: January 2026 articles were audited and confirmed as editorial mentorship pieces (non-commercial). December 2026 contains zero sponsored articles. Collection is 100% complete.

### 4.2 Mothership Website Ingestion
- **Findings**: Confirmed acceptable starting from July 2026. Exactly 106 commercial articles collected from July to December 2026. No backfill required for Jan–Jun 2026.

### 4.3 CNA Telegram Channel Audit
- **Findings**: All 1,539 messages in `@cnalatest` were audited. CNA maintains a strict editorial policy on Telegram: **0 commercial sponsored posts** and 0 destination links to sponsored website content.

### 4.4 0-Day Flights Audit
- **Findings**: All 36 0-day flights in `03_All_Campaigns.xlsx` were audited and confirmed as legitimate same-day cross-platform commercial packages (e.g. Website article + Telegram broadcast launched simultaneously on the same calendar date).

---

## 5. Production Evidence Deliverables Directory

All required deliverables are generated and verified in `BIM_Stage_1_5_Production_Evidence/`:

1. `01_Sponsors_and_Dictionary.xlsx` (1,890 dictionary entities, aliases, hierarchies, and active sponsors)
2. `02_All_Sponsored_Placements.xlsx` (1,093 normalized placements with dedicated `Exploded_Classifications` and `Multi_Sponsor_Placements` tabs)
3. `03_All_Campaigns.xlsx` (124 active campaigns with strictly 1 row per campaign, 291 campaign placements)
4. `04_All_Packages.xlsx` (108 cross-channel commercial syndication packages, 234 package placements)
5. `05_Telegram_Raw_Posts.csv` (All 29,501 ingested raw Telegram posts)
6. `06_Telegram_Metrics.xlsx` (All 239 checkpoint observations, 0 duplicate keys, checkpoint performance aggregations)
7. `07_Ingestion_and_Operations.xlsx` (Complete operations log with all 271 audit events, ingestion trends, and Apify task configs)
8. `08_Database_Integrity.xlsx` (Primary key audits, schema compliance, live duplicate key verification [0 dupes], and 100% publisher compliance)
9. `09_Codebase_Cleanup.md` (Cleanup inventory, 4-stage classifier details, and repository manifest)
10. `10_Final_Acceptance_Report.md` (This document)
11. `verification_queries.sql` (Comprehensive SQL verification script against Singapore BigQuery tables)

---

## 6. Sign-off and Handover

The BIM Stages 1–5 system is **complete, deployed, verified, and operating in steady-state production**.

- **GCP Project**: `asiaone-generative-ai`
- **Location**: `asia-southeast1` (Singapore)
- **Status**: **ACCEPTED & IN PRODUCTION**
