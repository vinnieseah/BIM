# BIM V3.0 — Sponsored Content Intelligence System

A lightweight, high-performance, and maintainable sponsored content intelligence system designed for Google Cloud Platform (BigQuery, Cloud Run Jobs, Cloud Run Services, Cloud Workflows). Refactored from the BIM V2.5 baseline (`8d09cecd505df51e8ff2ef68b3c5df2b601d0dbd`), V3.0 consolidates repository architecture into clean, decoupled modules with official Apify website task execution, self-hosted Telegram MTProto collection, deterministic performance tracking, and a unified 5-tier dictionary/AI classifier.

---

## 1. System Architecture

```mermaid
flowchart TD
    subgraph Ingestion["Ingestion Layer"]
        WS["Website Ingestion (Daily)<br/>9 Publisher Apify Tasks<br/>Deterministic Record IDs"] --> NORM["Shared Normalization & Deduplication"]
        TG["Telegram MTProto Ingestion (Hourly)<br/>Telethon API (Session String)<br/>Incremental collection"] --> DET["Sponsor Disclosure Detection<br/>& Multi-Sponsor Extraction"]
        DET --> NORM
    end

    NORM -->|Atomic MERGE| BQ_SPONSORS[("BigQuery: branded_content.sponsors<br/>Unified Source of Truth (asia-southeast1)")]

    subgraph Intelligence["Classification & Metrics Intelligence"]
        BQ_SPONSORS -->|Pending Records| CLASS["Unified Classifier Engine<br/>Tier 1: Safe Exact Match (1.0)<br/>Tier 2: Candidate Stripped Single Match (0.95)<br/>Tier 3: RapidFuzz Match >= 85 + AI Context (0.90)<br/>Tier 4: Gemini 2.5 Flash Grounded Entity (0.85)<br/>Tier 5: HITL Review (Resolve)"]
        DICT[("BigQuery:<br/>branded_content.dictionary<br/>(asia-southeast1)")] --> CLASS
        CLASS -->|Atomic MERGE| BQ_SPONSORS

        BQ_SPONSORS -->|Due Posts| TRACK["Telegram Metrics Tracker<br/>Checkpoints: 1h, 3h, 8h, 24h, 48h<br/>Views, Forwards, Reactions"]
        TRACK -->|Atomic MERGE| BQ_METRICS[("BigQuery: raw_ingestion.telegram_metrics<br/>Clustered: channel, checkpoint (US)")]

        BQ_SPONSORS --> CAMP["Campaign & Package Clustering<br/>Rolling 14-day sponsor window<br/>Multi-format cross-channel packages"]
        CAMP -->|Update IDs| BQ_SPONSORS
    end

    subgraph Presentation["Analytics & Presentation"]
        BQ_SPONSORS --> DASH["BIM Fast Unified Dashboard<br/>FastAPI + Direct BigQuery Service"]
        DICT --> DASH
        BQ_METRICS --> DASH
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

## 4. BigQuery Physical Data Model

The database architecture consists strictly of **five physical tables** across two datasets (`branded_content` in `asia-southeast1` and `raw_ingestion` in `US`). All views, materialized views, staging tables, and separate classification/audit tables (`industry_output`, `ingestion_runs`, `resolution_audit_log`, `v_dashboard_content`) have been eliminated:

### branded_content (asia-southeast1)
1. **`sponsors`**: Master unified sponsored placements table for website and Telegram, containing sponsorship evidence, resolved sponsor identities, 22-category industry classifications, review flags, campaign IDs, package IDs, and a `classifications` STRUCT array preserving multi-sponsor placements. Partitioned by `DATE(published_at)` and clustered on `(publisher, review_status)`.
2. **`dictionary`**: Authoritative sponsor identities, aliases, combined token pool, corporate hierarchy (parent_ids), entity types, and verification status. Clustered on `(sponsor_id, primary_industry)`.

### raw_ingestion (US)
3. **`telegram_posts`**: Master raw Telegram messages partitioned by `DATE(published_at)` and clustered by `(channel, is_sponsored)`.
4. **`telegram_metrics`**: Checkpoint observation metrics (1h, 3h, 8h, 24h, 48h) partitioned by `DATE(captured_at)` and clustered by `(channel, checkpoint)`.
5. **`operations_log`**: Unified operational events, pipeline executions, Apify run telemetry, human-in-the-loop review actions, and dictionary audit trail. Partitioned by `DATE(timestamp)` and clustered by `(event_type, status)`.

---

## 5. Canonical Publishers

The system strictly tracks nine Singapore news publishers:
1. **MustShareNews** (Canonical name; alias: `mustsharenews`, `ms news`, `msnews`)
2. **CNA**
3. **RICE Media**
4. **Vulcan Post**
5. **Mothership**
6. **8days**
7. **AsiaOne**
8. **The Business Times**
9. **The Straits Times**

---

## 5. Automated Testing

All automated regression and unit tests run with zero external network calls using mocked fixtures:

```bash
pytest tests -v
```
