from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd
import pytest

from pipeline import load_config, parse_args, main


def test_load_config_defaults(monkeypatch):
    monkeypatch.delenv("GCP_PROJECT", raising=False)
    monkeypatch.delenv("BQ_DATASET", raising=False)
    root = Path(__file__).resolve().parents[1]
    cfg = load_config(root)
    assert cfg["BQ_PROJECT_ID"] == "asiaone-generative-ai"
    assert cfg["BQ_DATASET"] == "branded_content"
    assert cfg["BQ_SPONSORS_TABLE"] == "sponsors"
    assert cfg["BQ_INDUSTRY_OUTPUT_TABLE"] == "industry_output"


def test_load_config_env_overrides(monkeypatch):
    monkeypatch.setenv("GCP_PROJECT", "custom-gcp-project")
    monkeypatch.setenv("BQ_DATASET", "custom_dataset")
    monkeypatch.setenv("BQ_SPONSORS_TABLE", "custom_sponsors")
    monkeypatch.setenv("BQ_INDUSTRY_OUTPUT_TABLE", "custom_industry_output")

    root = Path(__file__).resolve().parents[1]
    cfg = load_config(root)
    assert cfg["BQ_PROJECT_ID"] == "custom-gcp-project"
    assert cfg["BQ_DATASET"] == "custom_dataset"
    assert cfg["BQ_SPONSORS_TABLE"] == "custom_sponsors"
    assert cfg["BQ_INDUSTRY_OUTPUT_TABLE"] == "custom_industry_output"


def test_parse_args(monkeypatch):
    test_args = [
        "pipeline.py",
        "--only-unclassified",
        "--record-ids", "rec1,rec2",
        "--start-date", "2026-08-01",
        "--end-date", "2026-08-15",
        "--limit", "50",
        "--dry-run",
        "--gcp-project", "override-project",
        "--dataset", "override-dataset",
    ]
    monkeypatch.setattr("sys.argv", test_args)
    args = parse_args()
    assert args.only_unclassified is True
    assert args.record_ids == "rec1,rec2"
    assert args.start_date == "2026-08-01"
    assert args.end_date == "2026-08-15"
    assert args.limit == 50
    assert args.dry_run is True
    assert args.gcp_project == "override-project"
    assert args.dataset == "override-dataset"


@patch("pipeline.build_prelim_from_bigquery")
@patch("pipeline.fetch_dictionary_from_bigquery")
def test_main_empty_records_exits_0(mock_fetch_dict, mock_build_prelim, monkeypatch):
    mock_fetch_dict.return_value = pd.DataFrame()
    mock_build_prelim.return_value = pd.DataFrame()

    test_args = ["pipeline.py", "--dry-run"]
    monkeypatch.setattr("sys.argv", test_args)

    exit_code = main()
    assert exit_code == 0
