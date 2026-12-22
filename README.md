# BIM V3.0 — Sponsored Content Intelligence System

A lightweight, high-performance, and maintainable sponsored content intelligence system designed for Google Cloud Platform (BigQuery, Cloud Run Jobs, Cloud Run Services, Cloud Workflows). Refactored from the BIM V2.5 baseline (`8d09cecd505df51e8ff2ef68b3c5df2b601d0dbd`), V3.0 consolidates repository architecture into clean, decoupled modules with official Apify website task execution, self-hosted Telegram MTProto collection, deterministic performance tracking, and a unified 5-tier dictionary/AI classifier.

---

## 1. System Architecture

```mermaid
flowchart TD
    subgraph Ingestion["Ingestion Layer"]
        WS["Website Ingestion (Weekly)<br/>9 Publisher Apify Tasks<br/>Deterministic Record IDs"] --> NORM["Shared Normalization & Deduplication"]
        TG["Telegram MTProto Ingestion (Hourly)<br/>Telethon API (Session String)<br/>Incremental collection"] --> DET["Sponsor Disclosure Detection<br/>& Multi-Sponsor Extraction"]
        DET --> NORM
    end

    NORM -->|Atomic MERGE| BQ_SPONSORS[("BigQuery: branded_content.sponsors<br/>Unified Source of Truth")]

    subgraph Intelligence["Classification & Metrics Intelligence"]
        BQ_SPONSORS -->|Pending Records| CLASS["Unified Classifier Engine<br/>Tier 1: Safe Exact Match (1.0)<br/>Tier 2: Candidate Stripped Single Match (0.95)<br/>Tier 3: RapidFuzz Match ≥ 85 + AI Context (0.90)<br/>Tier 4: Gemini 2.5 Flash Grounded Entity (0.85)<br/>Tier 5: HITL Review (Resolve)"]
        DICT[("BigQuery:<br/>branded_content.dictionary")] --> CLASS
        CLASS -->|Atomic MERGE| BQ_IO[("BigQuery: branded_content.industry_output")]

        BQ_SPONSORS -->|Due Posts| TRACK["Telegram Metrics Tracker<br/>Checkpoints: 1h, 3h, 8h, 24h, 48h<br/>Views, Forwards, Reactions"]
        TRACK -->|Atomic MERGE| BQ_METRICS[("BigQuery: branded_content.sponsored_post_metrics<br/>Clustered: post_id, checkpoint_interval")]

        BQ_SPONSORS --> CAMP["Campaign & Package Clustering<br/>Rolling 14-day sponsor window<br/>Multi-format cross-channel packages"]
        CAMP -->|Update IDs| BQ_SPONSORS
    end

    subgraph Presentation["Analytics & Presentation"]
        BQ_SPONSORS --> V1["v_dashboard_content View"]
        BQ_IO --> V1
        DICT --> V1
        V1 --> DASH["BIM Fast Unified Dashboard<br/>FastAPI + BigQuery Queries Service"]
        
        V1 --> V2["v_sponsored_performance View"]
        BQ_METRICS --> V2
        V2 --> DASH
    end
```

---

## 2. Target Repository Structure

```
BIM/
├── pipeline/
│   ├── __init__.py
│   ├── main.py                         # Unified single CLI orchestrator
│   ├── config.py                       # Central configuration & canonical mappings
│   ├── database.py                     # Atomic BigQuery MERGE client
│   ├── normalize.py                    # Deterministic URL, ID & sponsor normalization
│   ├── ingestion/
│   │   ├── __init__.py
│   │   ├── website.py                  # 9 Apify website tasks execution & adapters
│   │   ├── telegram.py                 # Telethon MTProto client & raw message processor
│   │   └── sponsor_detection.py        # Commercial disclosure & entity extraction
│   ├── classifier/
│   │   ├── __init__.py
│   │   ├── classify.py                 # 5-tier dictionary, fuzzy & AI classification
│   │   └── campaigns.py                # Campaign clustering & package detection
│   └── tracking/
│       ├── __init__.py
│       └── telegram.py                 # 1h, 3h, 8h, 24h, 48h metrics tracking
├── dashboard/
│   ├── app.py                          # FastAPI dashboard web service
│   ├── queries.py                      # Production BigQuery queries & data service
│   ├── templates/                      # UI templates (index, content, review, monitor)
│   └── static/                         # Static CSS, JS, logos, and icons
├── database/
│   └── schema.sql                      # Complete BigQuery schema DDL & views
├── deployment/
│   ├── pipeline.Dockerfile             # Cloud Run Job container specification
│   ├── dashboard.Dockerfile            # Cloud Run Service container specification
│   └── workflow.yaml                   # Cloud Workflows weekly pipeline orchestrator
├── tests/                              # Automated unit & regression test suite
├── requirements.txt                    # Consolidated production dependencies
├── README.md                           # System documentation
└── .gitignore                          # Repository hygiene & credential exclusion
```

---

## 3. Command-Line Orchestrator Usage

The unified entry point `pipeline/main.py` (and root `main.py`) supports all execution modes:

```bash
# 1. Run full end-to-end pipeline (Website -> Telegram -> Classify -> Campaigns -> Track Metrics)
python -m pipeline.main --mode=all

# 2. Ingest website sponsored content for a reporting window
python -m pipeline.main --mode=website --start-date=2026-12-14 --end-date=2026-12-21

# 3. Ingest incremental Telegram messages from configured public channels
python -m pipeline.main --mode=telegram

# 4. Classify pending unclassified records from BigQuery
python -m pipeline.main --mode=classify --limit=100

# 5. Run cross-channel campaign and commercial package clustering
python -m pipeline.main --mode=campaigns

# 6. Evaluate and capture Telegram performance metric checkpoints
python -m pipeline.main --mode=track-telegram

# 7. Execute historical Telegram accuracy audit (Read-Only)
python -m pipeline.main --mode=audit-telegram --start-date=2026-01-01 --end-date=2026-12-21
```

---

## 4. BigQuery Data Model

The database architecture consists of four core tables and two presentation views:

1. **`branded_content.sponsors`**: Core sponsored placements table partitioned by `DATE(published_at)` and clustered on `(publisher, review_status)`. Supports V3.0 fields: `native_post_id`, `native_url`, `author_id`, `author_name`, `sponsorship_evidence`, `disclosure_type`, `campaign_id`, `package_id`.
2. **`branded_content.industry_output`**: Authoritative classification outcomes, 22-industry taxonomy, confidence scores, and analyst review flags (`No Review` / `Resolve`).
3. **`branded_content.sponsored_post_metrics`**: Observation metrics clustered by `(post_id, checkpoint_interval)` tracking views, forwards, reactions, and view velocity.
4. **`branded_content.dictionary`**: Authoritative sponsor identities, aliases, combined token pool, parent brand relationships, and verification status.
5. **`v_dashboard_content`**: Main serving view joining content placements, parent hierarchies, and verified industry classifications.
6. **`v_sponsored_performance`**: Real-time view joining social posts with their latest engagement checkpoints.

---

## 5. Automated Testing

All automated regression and unit tests run with zero external network calls using mocked fixtures:

```bash
pytest tests -v
```
