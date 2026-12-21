# BIM Sponsored-Content Ingestion Pipeline

Production-ready, fully automated Google Cloud pipeline for the BIM sponsored-content ingestion system.

## Architecture & Technology Stack

- **Container Environment**: Google Cloud Run Job (`bim-weekly-ingestion`)
- **Scheduler**: Google Cloud Scheduler (`bim-weekly-schedule`) executing every Monday at 00:00 SGT
- **Database**: Google BigQuery (`asiaone-generative-ai.branded_content`)
  - `sponsors`: Unified sponsored content table (9 websites + Telegram) with V3.0 social extensions
  - `ingestion_runs`: Historical execution audit & telemetry table
  - `meta_ads_archive`: Historical archive for preserved Meta Ads records
- **Scraper Provider**: Apify REST API v2
- **Language**: Python 3.11+
- **Normalisation Engine**: `BaseNormalizer` and `NormalizedContentItem` in `normalizers/base_normalizer.py` for extensible multi-source ingestion

## Supported Sources (10 Canonical Sources)

1. **AsiaOne** (Apify Actor)
2. **The Straits Times** (Apify Actor)
3. **CNA** (Apify Actor)
4. **Mothership** (Apify Actor)
5. **The Business Times** (Apify Actor)
6. **MustShareNews** (Apify Actor)
7. **Vulcan Post** (Apify Actor)
8. **RICE Media** (Apify Actor)
9. **8days** (Apify Actor)
10. **Telegram Sponsored Channels** (Apify Actor)

## Execution Modes

| Mode | Command Flag | Source Range | BigQuery MERGE |
| --- | --- | --- | --- |
| **Weekly (Production)** | `--mode weekly` | Previous Monday 00:00 SGT → Current Monday 00:00 SGT | Yes |
| **Dry Run** | `--dry-run` or `--mode dry-run` | Dynamic | No (Preview only) |

## CLI Usage Examples

```bash
# Production weekly run (default)
python main.py --mode weekly

# Specific execution date override (e.g. testing execution on 17 August 2026)
python main.py --mode weekly --exec-date 2026-08-17

# Safe dry-run preview (no BigQuery changes)
python main.py --mode dry-run
```

## Running Unit Tests

```bash
pytest tests/ -v
```

## Deployment Commands

### 1. Cloud Run Job Deployment

```bash
chmod +x deploy/deploy.sh
./deploy/deploy.sh
```

### 2. Cloud Scheduler Configuration

```bash
chmod +x deploy/cloud_scheduler_setup.sh
# Default: Every Monday at 00:00 SGT
./deploy/cloud_scheduler_setup.sh "0 0 * * 1"
```
