"""Tests for dictionary New Sector industry taxonomy."""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from agents.industry_taxonomy import load_industry_taxonomy  # noqa: E402

MAPPING_PATH = PROJECT_ROOT / "data" / "reference" / "Old_to_New_Sector_Mapping.xlsx"


def test_load_new_sector_mapping():
    tax = load_industry_taxonomy(MAPPING_PATH)
    assert len(tax.titles) == 22
    assert "Education & Training" in tax.titles
    assert "Financial Services (Banking, Insurance, FinTech)" in tax.titles
    assert "BFI (Banking, Finance & Insurance)" not in tax.titles
    prompt = tax.format_prompt()
    assert "Singapore Management University" in prompt
    assert tax.allowed_list_text().startswith("- ")


def test_canonicalize_new_and_old_labels():
    tax = load_industry_taxonomy(MAPPING_PATH)
    assert (
        tax.canonicalize("education & training")
        == "Education & Training"
    )
    # Unique old CSBG mapping
    assert tax.canonicalize("Education") == "Education & Training"
    assert tax.canonicalize("Motoring") == "Automotive"
    # Ambiguous old CSBG mapping must not pick a New Sector at random
    assert tax.canonicalize("Beauty") == ""
    assert tax.canonicalize("Services & Others") == ""
    assert tax.canonicalize("Totally Fake Industry") == ""
    assert tax.canonicalize("") == ""
