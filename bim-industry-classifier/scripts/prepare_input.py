"""Build BIM Prelim Data from BigQuery branded_content.sponsors."""
from __future__ import annotations

import argparse
import logging
import sys
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from agents.input_adapters import build_prelim_from_bigquery  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("prepare_input")


def _resolve(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="Override prelim workbook output path")
    parser.add_argument("--project", help="Override BigQuery project id")
    parser.add_argument("--dataset", help="Override BigQuery dataset")
    parser.add_argument("--table", help="Override sponsors table name")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit BQ rows (default: BQ_ROW_LIMIT from config; 0 = all)",
    )
    args = parser.parse_args(argv)

    with open(PROJECT_ROOT / "config" / "dictionary.toml", "rb") as f:
        cfg = tomllib.load(f)

    output = _resolve(PROJECT_ROOT, args.output or cfg["PRELIM_DATA_PATH"])
    row_limit = args.limit if args.limit is not None else int(cfg.get("BQ_ROW_LIMIT", 0) or 0)
    min_sponsors = int(cfg.get("BQ_MIN_SPONSORS", 0) or 0)
    prelim = build_prelim_from_bigquery(
        project_id=args.project or cfg["BQ_PROJECT_ID"],
        dataset=args.dataset or cfg["BQ_DATASET"],
        table=args.table or cfg["BQ_SPONSORS_TABLE"],
        output_path=output,
        credentials_path=None,
        row_limit=row_limit if row_limit > 0 else None,
        min_sponsors=min_sponsors if min_sponsors > 1 else None,
    )
    logger.info("Prelim Data workbook: %s (%d sponsor rows)", output, len(prelim))
    return output


if __name__ == "__main__":
    main()
