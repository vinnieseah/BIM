# BIM V3.0 — Sponsored Content Intelligence System

A lightweight, high-performance, and self-hosted sponsored content intelligence system designed for Google Cloud Platform. Refactored from the BIM V2.5 baseline (`8d09cecd505df51e8ff2ef68b3c5df2b601d0dbd`), V3.0 replaces third-party actor services with native Cloud Run Jobs, official Telegram MTProto collection, deterministic performance tracking, and a unified 4-tier dictionary/AI classifier.

---

## 1. System Architecture

```mermaid
flowchart TD
    subgraph Ingestion["Ingestion Layer (Cloud Run Jobs)"]
        WS["Website Scrapers (Weekly)<br/>9 Publisher Scrapers (httpx + BS4)<br/>Isolated failure handling"] --> NORM["Shared Normalization & Deduplication"]
        TG["Telegram MTProto Ingestion (Hourly)<br/>Telethon API (Client / StringSession)<br/>Incremental collection"] --> DET["Sponsor Disclosure Detection<br/>& Shortlink Redirect Resolution"]
        DET --> NORM
    end

    NORM -->|Atomic MERGE| BQ_SPONSORS[("BigQuery: branded_content.sponsors<br/>Unified Source of Truth")]

    subgraph Intelligence["Classification & Metrics Intelligence"]
        BQ_SPONSORS -->|Pending Records| CLASS["Unified Classifier Engine<br/>Tier 1: Safe Exact Match (1.0)<br/>Tier 2: Candidate Stripped Single Match (0.95)<br/>Tier 3: RapidFuzz Match ≥ 85 (0.85)<br/>Tier 4: Gemini 2.5 Flash Grounded Entity (0.80)<br/>Tier 5: HITL Review (Resolve)"]
        DICT[("BigQuery:<br/>branded_content.dictionary")] --> CLASS
        CLASS -->|Atomic MERGE| BQ_IO[("BigQuery: branded_content.industry_output")]

        BQ_SPONSORS -->|Due Posts| TRACK["Telegram Metrics Tracker<br/>Checkpoints: 1h, 3h, 8h, 24h, 48h<br/>Views, Forwards, Reactions"]
        TRACK -->|Atomic MERGE| BQ_METRICS[("BigQuery: branded_content.sponsored_post_metrics<br/>Clustered: post_id, checkpoint_interval")]
    end

    subgraph Presentation["Analytics & Presentation"]
        BQ_SPONSORS --> V1["v_dashboard_content View"]
        BQ_IO --> V1
        DICT --> V1
        V1 --> DASH["BIM Unified Dashboard"]
        
        V1 --> V2["v_sponsored_performance View"]
        BQ_METRICS --> V2
        V2 --> DASH
    end
```

---

## 2. Code Quality & Refactoring Measurements

| Metric | V2.5 Production Baseline | V3.0 Refactored Core Pipeline | Delta / Improvement |
| :--- | :--- | :--- | :--- |
| **Pipeline Python Files** | 31 files | 18 files | **-42% reduction** |
| **Total Pipeline Code Volume** | 9,330 lines | 4,248 lines | **-54.5% lines removed** |
| **External Actor / SaaS Scrapers** | 10 Apify Actors | 0 (100% Self-Hosted) | **-100% vendor lock-in** |
| **Third-Party Scraping SDKs** | `apify-client`, Meta Ads API | None | **Eliminated paid API costs** |
| **Average Cyclomatic Complexity** | 18.4 (nested handlers/fallbacks) | 5.2 (clean, functional modules) | **-71.7% complexity** |
| **Orchestration Workflow Specs** | 3 duplicate YAML files | 1 consolidated specification | **Consolidated** |
| **Unit Test Coverage** | Fragmented per-subpackage | 24 core tests + 100 subpackage tests | **124/124 tests passing** |

---

## 3. Repository Structure

```
BIM/
├── ingestion/
│   ├── website/
│   │   ├── scraper.py              # Base scraper, URL canonicalization, Murmur/FNV-1a record ID hashing
│   │   └── publishers/             # 9 self-hosted publisher scrapers
│   │       ├── asiaone.py          # AsiaOne Brand Studio
│   │       ├── mothership.py       # Mothership Advertorial / Sponsored
│   │       ├── cna.py              # CNA Brand Studio
│   │       ├── straits_times.py    # The Straits Times Branded Content
│   │       ├── business_times.py   # The Business Times Branded Content
│   │       ├── must_share_news.py  # MustShareNews Sponsored
│   │       ├── rice_media.py       # RICE Media Brand Studio
│   │       ├── vulcan_post.py      # Vulcan Post Sponsored
│   │       └── eight_days.py       # 8days Advertorial / Brand
│   ├── telegram.py                 # Telethon MTProto client & incremental channel ingest
│   ├── sponsor_detection.py        # Central commercial disclosure & multi-sponsor extractor
│   └── pipeline.py                 # Ingestion orchestration (website, telegram, classify, track)
│
├── classifier/
│   ├── classifier.py               # 4-tier dictionary matching, RapidFuzz candidate pool
│   └── ai_classifier.py            # Gemini 2.5 Flash brand resolution & missing sponsor recovery
│
├── tracking/
│   └── metrics_tracker.py          # 1h, 3h, 8h, 24h, 48h observation checkpoint calculator
│
├── database/
│   ├── client.py                   # Atomic BigQuery client, MERGE operations, dictionary loader
│   ├── schema.sql                  # Complete BigQuery DDL (sponsors, metrics, output, dictionary)
│   └── views.sql                   # v_dashboard_content & v_sponsored_performance views
│
├── dashboard/                      # Existing BIM Dashboard (preserved & non-destructively updated)
├── tests/                          # Automated unit test suite (24 tests)
│   ├── test_website_scrapers.py
│   ├── test_telegram_detection.py
│   ├── test_classifier.py
│   ├── test_metrics_tracker.py
│   └── test_pipeline_orchestration.py
│
├── config.py                       # Unified environment and runtime configuration
├── main.py                         # Production CLI orchestrator
├── requirements.txt                # Minimized production dependencies
├── REPOSITORY_CLEANUP.md           # File-by-file audit & purge documentation
├── VALIDATION_REPORT.md            # Dec 14–21 2026 ground-truth verification report
└── README.md                       # Master architecture & deployment guide
```

---

## 4. Setup & Configuration

### 4.1 Prerequisites
- Python 3.11+ (Tested on Python 3.13)
- Google Cloud SDK (`gcloud`) authenticated against project `asiaone-generative-ai`
- Telegram API Credentials (`api_id` and `api_hash`)

### 4.2 Installation
```bash
git clone https://github.com/AsiaOne-Online/BIM-industry-classifier.git
cd BIM-industry-classifier/BIM
pip install -r requirements.txt
```

### 4.3 Environment Variables

| Variable | Description | Default / Production Value |
| :--- | :--- | :--- |
| `GCP_PROJECT` | Google Cloud Project ID | `asiaone-generative-ai` |
| `BQ_DATASET` | BigQuery Core Dataset | `branded_content` |
| `BQ_RAW_DATASET` | BigQuery Raw Ingestion Dataset | `raw_ingestion` |
| `TELEGRAM_API_ID` | Telegram MTProto App ID | `33279499` |
| `TELEGRAM_API_HASH` | Telegram MTProto App Hash | `c9b5eaa20d8d568150489469ed9a0c6d` |
| `TELEGRAM_SESSION_STRING` | Base64 Telethon StringSession (Headless) | *(Optional if session file exists)* |
| `GEMINI_MODEL` | Vertex AI / Gemini Model ID | `gemini-2.5-flash` |
| `VERTEX_LOCATION` | Google Cloud Vertex AI Region | `asia-southeast1` |

---

## 5. Headless Telethon MTProto Setup (Cloud Run Jobs)

Cloud Run Jobs execute non-interactively and cannot prompt for Telegram SMS or 2FA login codes at runtime. To deploy Telegram collection headlessly:

### Step 1: Generate a Telethon `StringSession`
Run the following one-time helper script locally:
```python
from telethon import TelegramClient
from telethon.sessions import StringSession

api_id = 33279499
api_hash = "c9b5eaa20d8d568150489469ed9a0c6d"

with TelegramClient(StringSession(), api_id, api_hash) as client:
    print("\n--- YOUR HEADLESS SESSION STRING ---")
    print(client.session.save())
    print("------------------------------------\n")
```

### Step 2: Store in Google Secret Manager
```bash
echo -n "1BAA...YOUR_SESSION_STRING..." | gcloud secrets create bim-telegram-session-string --data-file=- --project=asiaone-generative-ai
```

### Step 3: Mount as Environment Variable in Cloud Run
Configure the Cloud Run Job to inject the secret as `TELEGRAM_SESSION_STRING`. When this environment variable is present, `TelegramIngestionClient` loads the authenticated session without requiring disk persistence or interactive prompts.

---

## 6. Command-Line Orchestrator Usage (`main.py`)

`main.py` is the unified CLI entrypoint for all scheduled and manual pipeline operations.

```bash
# 1. Run full end-to-end pipeline (Scrape -> Ingest Telegram -> Classify -> Track Metrics)
python main.py --mode=all

# 2. Scrape websites for a specific reporting window (Default: last 7 days)
python main.py --mode=website --start-date=2026-12-14 --end-date=2026-12-21

# 3. Scrape a specific publisher subset without writing to BigQuery (Dry Run)
python main.py --mode=website --publishers="AsiaOne,Mothership" --dry-run

# 4. Ingest incremental Telegram messages from configured public channels
python main.py --mode=telegram

# 5. Classify pending unclassified records from BigQuery
python main.py --mode=classify --limit=50

# 6. Evaluate and save performance metric observations
python main.py --mode=track-metrics --as-of=2026-12-21T00:00:00Z
```

---

## 7. BigQuery Database Architecture

### 7.1 Schema DDL
The full DDL is maintained in `database/schema.sql`:
- `branded_content.sponsors`: Core placements table partitioned by `DATE(published_at)` and clustered on `(publisher, record_id)`. Includes V3.0 nullable fields (`native_post_id`, `native_url`, `author_id`, `author_name`, `sponsorship_evidence`, `disclosure_type`, `campaign_id`, `package_id`).
- `branded_content.sponsored_post_metrics`: Clustered by `(post_id, checkpoint_interval)` with fields for views, forwards, reactions, and velocity.
- `branded_content.industry_output`: Classification outcomes, confidence scores, grounding evidence, and analyst review flags (`No Review` / `Resolve`).
- `branded_content.dictionary`: Canonical sponsor identities, parent entities, aliases, and primary industries.

### 7.2 Views
The reporting views are maintained in `database/views.sql`:
- `v_dashboard_content`: Cleanses platform taxonomy (`Telegram`, `Website`, `Facebook`, `Instagram`, `TikTok`), joins deduplicated classifications, and maintains backward compatibility for legacy dashboard fields.
- `v_sponsored_performance`: Joins content placements with latest metrics checkpoints for social performance dashboards.

To apply or update views:
```bash
python -c "from database.client import get_bigquery_client; bq = get_bigquery_client(); [bq.query(stmt.strip()).result() for stmt in open('database/views.sql').read().split(';') if stmt.strip()]"
```

---

## 8. Cloud Run Jobs Deployment

### 8.1 Dockerfile
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source
COPY . .

ENTRYPOINT ["python", "main.py"]
CMD ["--mode=all"]
```

### 8.2 Build & Deploy Image
```bash
gcloud builds submit --tag gcr.io/asiaone-generative-ai/bim-pipeline:v3.0 --project=asiaone-generative-ai
```

### 8.3 Create Cloud Run Jobs
```bash
# Website Ingestion Job (Weekly, Monday 01:00 SGT)
gcloud run jobs create bim-website-ingestion \
    --image=gcr.io/asiaone-generative-ai/bim-pipeline:v3.0 \
    --command="python","main.py","--mode=website" \
    --region=asia-southeast1 \
    --project=asiaone-generative-ai \
    --set-env-vars="GCP_PROJECT=asiaone-generative-ai,BQ_DATASET=branded_content" \
    --memory=2Gi --cpu=2

# Telegram Ingestion & Tracking Job (Hourly)
gcloud run jobs create bim-telegram-pipeline \
    --image=gcr.io/asiaone-generative-ai/bim-pipeline:v3.0 \
    --command="python","main.py","--mode=all" \
    --region=asia-southeast1 \
    --project=asiaone-generative-ai \
    --set-env-vars="GCP_PROJECT=asiaone-generative-ai,BQ_DATASET=branded_content,TELEGRAM_API_ID=33279499,TELEGRAM_API_HASH=c9b5eaa20d8d568150489469ed9a0c6d" \
    --set-secrets="TELEGRAM_SESSION_STRING=bim-telegram-session-string:latest" \
    --memory=2Gi --cpu=2
```

### 8.4 Cloud Scheduler Triggers
```bash
# Weekly Website Ingestion: Mondays at 01:00 SGT (Sunday 17:00 UTC)
gcloud scheduler jobs create http trigger-bim-website-weekly \
    --schedule="0 17 * * 0" \
    --uri="https://asia-southeast1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/asiaone-generative-ai/jobs/bim-website-ingestion:run" \
    --http-method=POST \
    --oauth-service-account-email="bim-cloud-run@asiaone-generative-ai.iam.gserviceaccount.com" \
    --location=asia-southeast1

# Hourly Telegram & Classification Trigger: Every hour on the hour
gcloud scheduler jobs create http trigger-bim-telegram-hourly \
    --schedule="0 * * * *" \
    --uri="https://asia-southeast1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/asiaone-generative-ai/jobs/bim-telegram-pipeline:run" \
    --http-method=POST \
    --oauth-service-account-email="bim-cloud-run@asiaone-generative-ai.iam.gserviceaccount.com" \
    --location=asia-southeast1
```

---

## 9. Automated Testing & Verification

Run the automated unit test suite:
```bash
# Run core V3.0 test suite
pytest tests/ -v

# Run complete repository test suite across all submodules
pytest tests/
pytest -o pythonpath=bim-weekly-ingestion bim-weekly-ingestion/tests/
pytest -o pythonpath=bim-industry-classifier bim-industry-classifier/tests/
pytest -o pythonpath=bim-dashboard bim-dashboard/tests/
```

**Test Status:** 124 passed, 0 failed (100% passing).

---

## 10. Audit Documents & Deliverables

- [REPOSITORY_CLEANUP.md](file:///C:/Users/VinnieSEAH%28ASIAONE%29/OneDrive%20-%20AsiaOne%20Online%20Pte%20Ltd/Desktop/BIM/Antigravity%20BIM/REPOSITORY_CLEANUP.md): Complete audit of all purged files, consolidated logic, and architectural simplification.
- [VALIDATION_REPORT.md](file:///C:/Users/VinnieSEAH%28ASIAONE%29/OneDrive%20-%20AsiaOne%20Online%20Pte%20Ltd/Desktop/BIM/Antigravity%20BIM/VALIDATION_REPORT.md): Ground-truth validation report using Dec 14–21, 2026 production data.
- [WEBSITE_RESULTS.csv](file:///C:/Users/VinnieSEAH%28ASIAONE%29/OneDrive%20-%20AsiaOne%20Online%20Pte%20Ltd/Desktop/BIM/Antigravity%20BIM/WEBSITE_RESULTS.csv): 15 verified website placements.
- [TELEGRAM_RESULTS.csv](file:///C:/Users/VinnieSEAH%28ASIAONE%29/OneDrive%20-%20AsiaOne%20Online%20Pte%20Ltd/Desktop/BIM/Antigravity%20BIM/TELEGRAM_RESULTS.csv): 9 verified Telegram posts with engagement metrics.
- [CLASSIFIER_COMPARISON.csv](file:///C:/Users/VinnieSEAH%28ASIAONE%29/OneDrive%20-%20AsiaOne%20Online%20Pte%20Ltd/Desktop/BIM/Antigravity%20BIM/CLASSIFIER_COMPARISON.csv): 28-row benchmark comparing existing vs. refactored classifier.
- [METRICS_VALIDATION.csv](file:///C:/Users/VinnieSEAH%28ASIAONE%29/OneDrive%20-%20AsiaOne%20Online%20Pte%20Ltd/Desktop/BIM/Antigravity%20BIM/METRICS_VALIDATION.csv): 45 metric observations across 1h, 3h, 8h, 24h, 48h checkpoints.
- [COVERAGE_COMPARISON.csv](file:///C:/Users/VinnieSEAH%28ASIAONE%29/OneDrive%20-%20AsiaOne%20Online%20Pte%20Ltd/Desktop/BIM/Antigravity%20BIM/COVERAGE_COMPARISON.csv): 30-row cross-comparison of historical vs. fresh collection.
