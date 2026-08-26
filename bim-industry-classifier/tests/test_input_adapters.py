"""Unit tests for BigQuery → Prelim / industry_output adapters."""
from __future__ import annotations

import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from agents.input_adapters import (  # noqa: E402
    INDUSTRY_OUTPUT_COLUMNS,
    PRELIM_COLUMNS,
    build_industry_output_rows,
    content_items_to_prelim,
    normalize_bq_dictionary,
    parse_sponsors_raw,
    write_industry_output_local,
)


def test_normalize_bq_dictionary_maps_columns():
    raw = pd.DataFrame(
        [
            {
                "sponsor_id": "SP0001",
                "true_name": "Visa",
                "aliases": "Visa Inc | VISA",
                "primary_industry": "Financial Services",
                "combined_name_pool": "Visa | Visa Inc | VISA",
                "subsumed_under_id": None,
            }
        ]
    )
    df = normalize_bq_dictionary(raw)
    assert "True Sponsor Name" in df.columns
    assert df.iloc[0]["True Sponsor Name"] == "Visa"
    assert df.iloc[0]["Sponsor ID"] == "SP0001"
    assert df.iloc[0]["Primary Industry"] == "Financial Services"
    assert df.iloc[0]["Industry"] == "Financial Services"
    assert df.iloc[0]["Aliases"] == "Visa Inc | VISA"


def test_normalize_bq_dictionary_array_aliases():
    import numpy as np

    raw = pd.DataFrame(
        [
            {
                "sponsor_id": "SP0001",
                "true_name": "Visa",
                "aliases": ["Visa Inc", "VISA"],
                "primary_industry": "Financial Services",
                "combined_name_pool": np.array(["Visa", "Visa Inc", "VISA"]),
                "subsumed_under_id": None,
            },
            {
                "sponsor_id": "SP0002",
                "true_name": "Sony",
                "aliases": None,
                "primary_industry": "Durables - Consumer Electronics, Furniture and Furnishing",
                "combined_name_pool": [],
                "subsumed_under_id": None,
            },
        ]
    )
    df = normalize_bq_dictionary(raw)
    assert df.iloc[0]["Aliases"] == "Visa Inc | VISA"
    assert df.iloc[0]["Combined Name Pool"] == "Visa | Visa Inc | VISA"
    assert df.iloc[1]["Aliases"] is None
    assert df.iloc[1]["Combined Name Pool"] is None


def test_parse_sponsors_raw_list_string():
    import numpy as np

    assert parse_sponsors_raw("['Visa', 'Sony']") == ["Visa", "Sony"]
    assert parse_sponsors_raw('["Visa"]') == ["Visa"]
    assert parse_sponsors_raw(["Visa", "Sony"]) == ["Visa", "Sony"]
    assert parse_sponsors_raw(np.array(["Visa", "Sony"])) == ["Visa", "Sony"]
    assert parse_sponsors_raw([]) == []
    assert parse_sponsors_raw("") == []
    assert parse_sponsors_raw("Solo Brand") == ["Solo Brand"]


def test_content_items_to_prelim_explodes_sponsors():
    raw = pd.DataFrame(
        [
            {
                "record_id": "rec-1",
                "source_platform": ["meta", "web"],
                "content_type": "ad",
                "publisher": "MustShareNews",
                "content_url": "https://example.com/a",
                "title": "Visa &#038; travel",
                "content_text": "body unused when title set",
                "published_at": datetime(2026, 7, 27, 8, 0, 0, tzinfo=timezone.utc),
                "sponsors_raw": ["Visa", "Sony"],
            },
            {
                "record_id": "rec-2",
                "source_platform": ["web"],
                "content_type": "article",
                "publisher": "TSL",
                "content_url": "https://example.com/b",
                "title": "",
                "content_text": "Fallback topic from body",
                "published_at": "2026-07-01T12:30:00+00:00",
                "sponsors_raw": "[]",
            },
            {
                "record_id": "rec-3",
                "source_platform": [],
                "content_type": "article",
                "publisher": "Pub",
                "content_url": "https://example.com/c",
                "title": "One sponsor",
                "content_text": "",
                "published_at": None,
                "sponsors_raw": "['BrandX']",
            },
            {
                "record_id": "rec-4",
                "source_platform": "legacy-string",
                "content_type": "ad",
                "publisher": "Pub2",
                "content_url": "https://example.com/d",
                "title": "Legacy platform type",
                "content_text": "",
                "published_at": None,
                "sponsors_raw": "['BrandY']",
            },
        ]
    )
    df = content_items_to_prelim(raw)
    assert set(PRELIM_COLUMNS).issubset(df.columns)
    assert len(df) == 5  # Visa, Sony, blank (rec-2), BrandX, BrandY
    assert list(df["Extracted Sponsor"]) == ["Visa", "Sony", "", "BrandX", "BrandY"]
    assert list(df["Record ID"]) == ["rec-1", "rec-1", "rec-2", "rec-3", "rec-4"]
    assert list(df["Sponsor Index"]) == [0, 1, 0, 0, 0]
    assert df.iloc[0]["Topic"] == "Visa & travel"
    assert df.loc[df["Record ID"] == "rec-2", "Topic"].iloc[0] == "Fallback topic from body"
    assert df.loc[df["Record ID"] == "rec-1", "Source Channel"].iloc[0] == "meta | web"
    assert df.loc[df["Record ID"] == "rec-2", "Source Channel"].iloc[0] == "web"
    # Empty array falls back to content_type
    assert df.loc[df["Record ID"] == "rec-3", "Source Channel"].iloc[0] == "article"
    assert df.loc[df["Record ID"] == "rec-4", "Source Channel"].iloc[0] == "legacy-string"


def test_build_industry_output_and_write_local(tmp_path: Path):
    articles = pd.DataFrame(
        [
            {
                "Record ID": "rec-1",
                "Sponsor Index": 0,
                "Extracted Sponsor": "Visa",
                "Topic": "Travel",
                "URL": "https://example.com/a",
                "Publisher": "MSN",
                "Source Channel": "meta",
                "Content Type": "ad",
            }
        ]
    )
    pipeline_df = pd.DataFrame(
        [
            {
                "Extracted Sponsor": "Visa",
                "Canonical Name": "Visa Inc",
                "Predicted Industry": "Financial Services",
                "Industry Confidence": 0.95,
                "Industry Source": "stage1_exact",
            }
        ]
    )
    review_rows = [
        {
            "Canonical Sponsor": "Visa Inc",
            "Predicted Industry": "Financial Services",
            "Confidence": 0.95,
            "Review Flag": "No Review",
            "Sponsor ID": "SP0001",
            "_prediction_source": "stage1_exact",
        }
    ]
    out_df = build_industry_output_rows(articles, pipeline_df, review_rows)
    assert list(out_df.columns) == INDUSTRY_OUTPUT_COLUMNS
    assert len(out_df) == 1
    row = out_df.iloc[0]
    assert row["record_id"] == "rec-1"
    assert row["resolved_sponsor_id"] == "SP0001"
    assert row["normalized_sponsor"] == "Visa Inc"
    assert row["final_industry"] == "Financial Services"
    assert row["confidence_score"] == 0.95
    assert row["review_flag"] == "No Review"
    assert row["method"] == "stage1_exact"
    uuid.UUID(str(row["output_id"]))  # must be a valid UUID


    path = write_industry_output_local(out_df, tmp_path / "industry_output.csv")
    assert path.exists()
    assert path.suffix == ".csv"
    assert not path.with_suffix(".xlsx").exists()
    loaded = pd.read_csv(path)
    assert len(loaded) == 1
    assert list(loaded.columns) == INDUSTRY_OUTPUT_COLUMNS


class _MockDictionaryAgent:
    """Minimal stand-in for resolve_dictionary_true_name tests."""

    def _snap_industry(self, name=None, *, keep_if_unknown=False):
        raw = "" if name is None else str(name).strip()
        return raw if raw else ""

    def resolve_dictionary_true_name(self, *, sponsor_id=None, name=None):
        if sponsor_id == "SP0042":
            return "Singapore Management University"
        if name and str(name).lower() == "singapore management uni":
            return "Singapore Management University"
        return ""


def test_build_industry_output_prefers_dictionary_true_name():
    articles = pd.DataFrame([{"Record ID": "rec-smu"}])
    pipeline_df = pd.DataFrame(
        [
            {
                "Canonical Name": "Singapore Management Uni",
                "Predicted Industry": "Education",
                "Industry Confidence": 0.95,
                "Industry Source": "stage1_exact",
            }
        ]
    )
    review_rows = [
        {
            "Canonical Sponsor": "Singapore Management Uni",
            "Predicted Industry": "Education",
            "Confidence": 0.95,
            "Review Flag": "No Review",
            "Sponsor ID": "SP0042",
            "_prediction_source": "stage1_exact",
        }
    ]
    agent = _MockDictionaryAgent()
    out_df = build_industry_output_rows(
        articles, pipeline_df, review_rows, industry_agent=agent
    )
    assert out_df.iloc[0]["normalized_sponsor"] == "Singapore Management University"
    assert out_df.iloc[0]["resolved_sponsor_id"] == "SP0042"


def test_build_industry_output_snaps_to_new_sector():
    from agents.industry_taxonomy import load_industry_taxonomy

    tax = load_industry_taxonomy(
        PROJECT_ROOT / "data" / "reference" / "Old_to_New_Sector_Mapping.xlsx"
    )

    class Agent:
        def resolve_dictionary_true_name(self, *, sponsor_id=None, name=None):
            return ""

        def _snap_industry(self, name=None, *, keep_if_unknown=False):
            mapped = tax.canonicalize(name)
            if mapped:
                return mapped
            raw = "" if name is None else str(name).strip()
            return raw if keep_if_unknown else ""

    articles = pd.DataFrame([{"Record ID": "rec-1"}])
    pipeline_df = pd.DataFrame(
        [{"Predicted Industry": "Education", "Industry Source": "stage3_assigned"}]
    )
    review_rows = [
        {
            "Canonical Sponsor": "SMU",
            "Predicted Industry": "Education",
            "Confidence": 0.9,
            "Review Flag": "Check",
            "Sponsor ID": None,
        }
    ]
    out_df = build_industry_output_rows(
        articles, pipeline_df, review_rows, industry_agent=Agent()
    )
    assert out_df.iloc[0]["final_industry"] == "Education & Training"
