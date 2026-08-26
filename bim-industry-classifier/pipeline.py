"""
BIM Industry Classifier - Root Production Pipeline Entrypoint.
Can be executed locally or as a Google Cloud Run Job.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.dictionary_manager import (
    RESULT_COLUMNS,
    REVIEW_CHECK,
    REVIEW_CRITICAL,
    build_review_row,
)
from agents.industry_classification_agent import IndustryClassificationAgent
from agents.input_adapters import (
    build_industry_output_rows,
    build_prelim_from_bigquery,
    fetch_dictionary_from_bigquery,
    upload_industry_output_to_bigquery,
    write_industry_output_local,
)
from agents.standardisation_agent import StandardisationAgent
from scripts.run_pipeline import run_pipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("bim_industry_classifier")


def load_config(root: Path) -> dict[str, Any]:
    """Load configuration from dictionary.toml with fallback defaults."""
    cfg: dict[str, Any] = {
        "BQ_PROJECT_ID": "asiaone-generative-ai",
        "BQ_DATASET": "branded_content",
        "BQ_SPONSORS_TABLE": "sponsors",
        "BQ_INDUSTRY_OUTPUT_TABLE": "industry_output",
        "BQ_DICTIONARY_TABLE": "sponsor_dictionary",
        "BQ_REVIEW_TABLE": "dashboard_review",
        "DICTIONARY_EXCEL_PATH": "data/overall_db.xlsx",
        "INDUSTRY_DEFINITIONS_PATH": "data/industry_definitions.json",
        "CHI_DICT_PATH": "data/chinese_dictionary.json",
        "DICTIONARY_SHEET_NAME": "Dictionary",
        "CONTEXT_RULES_SHEET_NAME": "Context Rules",
        "CACHE_PATH": "cache/industry_cache.json",
        "STRING_THRESHOLD": 88,
        "RETRIEVAL_THRESHOLD": 0.82,
        "VALIDATION_THRESHOLD": 0.85,
        "TOP_K": 3,
        "CONTEXT_AUDIT_RATE": 0.05,
    }
    config_file = root / "config" / "dictionary.toml"
    if config_file.exists():
        try:
            import tomllib
            with open(config_file, "rb") as f:
                loaded = tomllib.load(f)
                cfg.update(loaded)
        except Exception as e:
            logger.warning("Could not parse config/dictionary.toml: %s; using defaults", e)

    # Environment variable overrides
    env_project = os.getenv("GCP_PROJECT") or os.getenv("GCLOUD_PROJECT") or os.getenv("BQ_PROJECT_ID")
    if env_project:
        cfg["BQ_PROJECT_ID"] = env_project
    if os.getenv("BQ_DATASET"):
        cfg["BQ_DATASET"] = os.getenv("BQ_DATASET")
    if os.getenv("BQ_SPONSORS_TABLE"):
        cfg["BQ_SPONSORS_TABLE"] = os.getenv("BQ_SPONSORS_TABLE")
    if os.getenv("BQ_INDUSTRY_OUTPUT_TABLE"):
        cfg["BQ_INDUSTRY_OUTPUT_TABLE"] = os.getenv("BQ_INDUSTRY_OUTPUT_TABLE")
    if os.getenv("BQ_DICTIONARY_TABLE"):
        cfg["BQ_DICTIONARY_TABLE"] = os.getenv("BQ_DICTIONARY_TABLE")
    if os.getenv("BQ_REVIEW_TABLE"):
        cfg["BQ_REVIEW_TABLE"] = os.getenv("BQ_REVIEW_TABLE")

    return cfg


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BIM Industry Classifier - Batch / Incremental Cloud Run Pipeline"
    )
    parser.add_argument(
        "--only-unclassified",
        action="store_true",
        default=os.getenv("ONLY_UNCLASSIFIED", "true").lower() in ("true", "1", "yes"),
        help="Process only records that have not been classified yet or reviewed by humans",
    )
    parser.add_argument(
        "--all-records",
        action="store_true",
        help="Classify all records (overrides --only-unclassified)",
    )
    parser.add_argument(
        "--record-ids",
        type=str,
        default=os.getenv("RECORD_IDS", ""),
        help="Comma-separated list of record_ids to process specifically",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default=os.getenv("START_DATE", ""),
        help="Filter published_at >= start_date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default=os.getenv("END_DATE", ""),
        help="Filter published_at <= end_date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=int(os.getenv("ROW_LIMIT", 0) or 0),
        help="Limit number of content items to process",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=os.getenv("DRY_RUN", "false").lower() in ("true", "1", "yes"),
        help="Run classification and write local output without modifying BigQuery",
    )
    parser.add_argument(
        "--gcp-project",
        type=str,
        default="",
        help="GCP Project ID (overrides config/env)",
    )
    parser.add_argument(
        "--dataset",
        type=str,
        default="",
        help="BigQuery dataset name (overrides config/env)",
    )
    return parser.parse_args()


def main() -> int:
    # Clear invalid GOOGLE_APPLICATION_CREDENTIALS if file does not exist on disk (e.g. Windows path in container)
    gac = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if gac and not os.path.exists(gac):
        os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

    args = parse_args()
    root = PROJECT_ROOT
    cfg = load_config(root)

    if args.gcp_project:
        cfg["BQ_PROJECT_ID"] = args.gcp_project
    if args.dataset:
        cfg["BQ_DATASET"] = args.dataset

    only_unclassified = False if args.all_records else args.only_unclassified
    record_ids = [r.strip() for r in args.record_ids.split(",") if r.strip()] if args.record_ids else None
    start_date = args.start_date.strip() or None
    end_date = args.end_date.strip() or None
    row_limit = args.limit if args.limit > 0 else None

    logger.info("=" * 60)
    logger.info("Starting BIM Industry Classifier Pipeline")
    logger.info("Project: %s | Dataset: %s", cfg["BQ_PROJECT_ID"], cfg["BQ_DATASET"])
    logger.info("Incremental Mode (only_unclassified): %s", only_unclassified)
    if record_ids:
        logger.info("Target record_ids (%d items): %s", len(record_ids), record_ids[:5])
    if start_date or end_date:
        logger.info("Date filter: %s to %s", start_date or "any", end_date or "any")
    if row_limit:
        logger.info("Row limit: %d", row_limit)
    logger.info("Dry Run: %s", args.dry_run)
    logger.info("=" * 60)

    # 1. Load Dictionary from BigQuery or local fallback
    dictionary_df = None
    try:
        logger.info(
            "Loading dictionary from BigQuery %s.%s.%s ...",
            cfg["BQ_PROJECT_ID"],
            cfg["BQ_DATASET"],
            cfg["BQ_DICTIONARY_TABLE"],
        )
        dictionary_df = fetch_dictionary_from_bigquery(
            project_id=cfg["BQ_PROJECT_ID"],
            dataset=cfg["BQ_DATASET"],
            table=cfg["BQ_DICTIONARY_TABLE"],
        )
    except Exception as e:
        logger.warning("Could not fetch dictionary from BigQuery: %s; falling back to local file", e)

    dictionary_excel_path = root / cfg["DICTIONARY_EXCEL_PATH"]
    industry_defs_path = root / cfg["INDUSTRY_DEFINITIONS_PATH"]
    chi_dict_path = root / cfg["CHI_DICT_PATH"]
    cache_path = root / cfg["CACHE_PATH"]

    # 2. Fetch target articles / sponsors
    articles = build_prelim_from_bigquery(
        project_id=cfg["BQ_PROJECT_ID"],
        dataset=cfg["BQ_DATASET"],
        table=cfg["BQ_SPONSORS_TABLE"],
        output_path=None,
        row_limit=row_limit,
        only_unclassified=only_unclassified,
        record_ids=record_ids,
        start_date=start_date,
        end_date=end_date,
    )

    if articles.empty:
        logger.info("No unclassified or matching content items found. Pipeline completed successfully.")
        return 0

    logger.info("Fetched %d prelim sponsor items for classification", len(articles))

    # 3. Initialize Classification & Standardisation Agents
    std_agent = StandardisationAgent(chi_dict_path=chi_dict_path)
    industry_agent = IndustryClassificationAgent(
        overall_db_path=dictionary_excel_path,
        overall_db=dictionary_df,
        context_rules_path=dictionary_excel_path,
        industry_definitions_path=industry_defs_path,
        dictionary_sheet_name=cfg["DICTIONARY_SHEET_NAME"],
        context_rules_sheet_name=cfg["CONTEXT_RULES_SHEET_NAME"],
        cache_path=cache_path,
        enable_cache=True,
        string_threshold=int(cfg["STRING_THRESHOLD"]),
        retrieval_threshold=float(cfg["RETRIEVAL_THRESHOLD"]),
        validation_threshold=float(cfg["VALIDATION_THRESHOLD"]),
        top_k=int(cfg["TOP_K"]),
    )
    if industry_agent.cache is not None and dictionary_df is not None:
        industry_agent.cache.sync_with_dictionary(dictionary_df=dictionary_df)

    # 4. Run pipeline
    t0 = time.perf_counter()
    pipeline_df = run_pipeline(articles, std_agent, industry_agent)
    elapsed = time.perf_counter() - t0
    logger.info("Classification finished in %.2f seconds (%.2f items/sec)", elapsed, len(articles) / max(elapsed, 0.001))

    # 5. Build review rows
    review_rows = [
        build_review_row(
            industry_agent,
            articles.iloc[i].to_dict(),
            pipeline_df.iloc[i].to_dict(),
            context_audit_rate=float(cfg["CONTEXT_AUDIT_RATE"]),
        )
        for i in range(len(articles))
    ]

    # 6. Assemble industry_output DataFrame
    industry_df = build_industry_output_rows(
        articles, pipeline_df, review_rows, industry_agent=industry_agent
    )

    needs_review_count = sum(
        1 for r in review_rows if r.get("Review Flag") in (REVIEW_CHECK, REVIEW_CRITICAL)
    )
    logger.info(
        "Summary: %d total rows | %d passed (No Review) | %d flagged for Review (Check/Resolve)",
        len(industry_df),
        len(industry_df) - needs_review_count,
        needs_review_count,
    )

    # 7. Local export and BigQuery upload
    local_output_path = root / "output" / f"industry_output_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    write_industry_output_local(industry_df, local_output_path)

    if args.dry_run:
        logger.info("DRY RUN enabled: Skipping BigQuery upload. Output saved to %s", local_output_path)
    else:
        logger.info("Uploading and merging results to BigQuery ...")
        upload_industry_output_to_bigquery(
            industry_df,
            project_id=cfg["BQ_PROJECT_ID"],
            dataset=cfg["BQ_DATASET"],
            table=cfg["BQ_INDUSTRY_OUTPUT_TABLE"],
            review_table=cfg["BQ_REVIEW_TABLE"],
        )
        logger.info("Successfully merged %d rows into BigQuery %s.%s.%s", len(industry_df), cfg["BQ_PROJECT_ID"], cfg["BQ_DATASET"], cfg["BQ_INDUSTRY_OUTPUT_TABLE"])

    logger.info("Pipeline execution completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
