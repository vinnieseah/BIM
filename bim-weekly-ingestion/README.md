# BIM Sponsored-Content Ingestion Pipeline

Production-ready, fully automated Google Cloud pipeline for the BIM sponsored-content ingestion system.

## Architecture & Technology Stack

- **Container Environment**: Google Cloud Run Job (`bim-weekly-ingestion`)
- **Scheduler**: Google Cloud Scheduler (`bim-weekly-schedule`) executing every Monday
- **Database**: Google BigQuery (`asiaone-generative-ai.branded_content`)
  - `sponsors`: Unified sponsored content table (Website + Meta Ads)
  - `meta`: Meta Ads-specific fields
  - `ingestion_run_log`: Historical execution audit table
- **Secrets Management**: Google Secret Manager (`APIFY_API_TOKEN`)
- **Scraper Provider**: Apify REST API v2
- **Language**: Python 3.11+

## Execution Modes

| Mode | Command Flag | Website Range | Meta Range | BigQuery MERGE |
| --- | --- | --- | --- | --- |
| **Weekly (Production)** | `--mode weekly` | Previous Monday → Sunday | Previous Monday → Sunday | Yes |
| **Trial Week** | `--mode trial-week` | 2026-07-27 → 2026-08-02 | 2026-07-27 → 2026-08-02 | Yes |
| **Trial Meta Active Backfill** | `--mode trial-meta-active-backfill` | Skipped | `min(2026-07-27, longest_active_start)` → 2026-08-02 | Yes |
| **Dry Run** | `--dry-run` or `--mode dry-run` | Dynamic | Dynamic | No (Preview only) |

## CLI Usage Examples

```bash
# Production weekly run (default)
python main.py --mode weekly

# Specific execution date override (e.g. testing execution on 17 August 2026)
python main.py --mode weekly --exec-date 2026-08-17

# Exact 27 July → 2 August full trial run
python main.py --mode trial-week

# Longest-active Meta backfill trial run
python main.py --mode trial-meta-active-backfill

# Safe dry-run preview (no BigQuery changes)
python main.py --mode dry-run
```

## Running Unit Tests

```bash
python -m pytest tests/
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
# Default: Every Monday at 08:00 AM SGT
./deploy/cloud_scheduler_setup.sh "0 8 * * 1"
```
