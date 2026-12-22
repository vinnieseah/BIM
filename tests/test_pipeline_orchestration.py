"""Unit tests for pipeline configuration, CLI flags, and orchestration entry points."""
from __future__ import annotations

from pipeline import config
import pytest
from pipeline.main import parse_args


def test_config_publishers_and_channels():
    assert len(config.WEBSITE_PUBLISHERS) == 9
    assert "AsiaOne" in config.WEBSITE_PUBLISHERS
    assert "Mothership" in config.WEBSITE_PUBLISHERS
    assert "CNA" in config.WEBSITE_PUBLISHERS
    assert "The Straits Times" in config.WEBSITE_PUBLISHERS
    assert "The Business Times" in config.WEBSITE_PUBLISHERS
    assert "MustShareNews" in config.WEBSITE_PUBLISHERS
    assert "RICE Media" in config.WEBSITE_PUBLISHERS
    assert "Vulcan Post" in config.WEBSITE_PUBLISHERS
    assert "8days" in config.WEBSITE_PUBLISHERS

    assert len(config.CONFIGURED_TELEGRAM_CHANNELS) == 9
    assert config.CONFIGURED_TELEGRAM_CHANNELS["mothershipsg"] == "Mothership"
    assert config.CONFIGURED_TELEGRAM_CHANNELS["eight_days"] == "8days"


def test_config_tracking_intervals():
    assert config.TRACKING_INTERVALS == ["1h", "3h", "8h", "24h", "48h"]
    assert config.TRACKING_INTERVAL_HOURS["1h"] == 1
    assert config.TRACKING_INTERVAL_HOURS["48h"] == 48


def test_cli_parse_args_defaults(monkeypatch):
    monkeypatch.setattr("sys.argv", ["main.py"])
    args = parse_args()
    assert args.mode == "all"
    assert args.dry_run is False
    assert args.limit == 100
    assert args.publishers is None


def test_cli_parse_args_custom(monkeypatch):
    monkeypatch.setattr(
        "sys.argv",
        [
            "main.py",
            "--mode=website",
            "--start-date=2026-12-14",
            "--end-date=2026-12-21",
            "--publishers=AsiaOne,Mothership",
            "--dry-run",
            "--limit=50",
        ],
    )
    args = parse_args()
    assert args.mode == "website"
    assert args.start_date == "2026-12-14"
    assert args.end_date == "2026-12-21"
    assert args.publishers == "AsiaOne,Mothership"
    assert args.dry_run is True
    assert args.limit == 50
