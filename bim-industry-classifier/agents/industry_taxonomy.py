"""Load the allowed industry list from the dictionary sector mapping workbook."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from rapidfuzz import fuzz, process

FUZZY_INDUSTRY_THRESHOLD = 92


def _clean(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).replace("\xa0", " ").strip()
    if not text or text.lower() in ("nan", "none"):
        return ""
    return text


def _split_examples(value: Any) -> List[str]:
    text = _clean(value)
    if not text:
        return []
    parts = []
    for chunk in text.replace("|", ";").split(";"):
        name = chunk.strip()
        if name:
            parts.append(name)
    return parts


@dataclass
class IndustryTaxonomy:
    titles: List[str] = field(default_factory=list)
    records: List[dict] = field(default_factory=list)
    by_lower: Dict[str, str] = field(default_factory=dict)
    unique_old_to_new: Dict[str, str] = field(default_factory=dict)
    old_sector_keys: set = field(default_factory=set)

    def canonicalize(self, name: Optional[str]) -> str:
        """Return the canonical New Sector label, or '' if it cannot be mapped uniquely."""
        raw = _clean(name)
        if not raw:
            return ""
        hit = self.by_lower.get(raw.lower())
        if hit:
            return hit
        unique = self.unique_old_to_new.get(raw.lower())
        if unique:
            return unique
        # Ambiguous old CSBG labels must not be guessed via fuzzy match
        if raw.lower() in self.old_sector_keys:
            return ""
        if not self.titles:
            return ""
        best = process.extractOne(
            raw,
            self.titles,
            scorer=fuzz.token_set_ratio,
        )
        if best is not None and float(best[1]) >= FUZZY_INDUSTRY_THRESHOLD:
            return str(best[0])
        return ""

    def is_allowed(self, name: Optional[str]) -> bool:
        return bool(self.canonicalize(name))

    def format_prompt(self) -> str:
        parts = []
        for rec in self.records:
            title = rec["title"]
            examples = rec.get("examples") or []
            example_text = "; ".join(examples[:12]) if examples else ""
            block = f"- {title}"
            if example_text:
                block += f"\n  Examples: {example_text}"
            parts.append(block)
        return "\n".join(parts)

    def allowed_list_text(self) -> str:
        return "\n".join(f"- {title}" for title in self.titles)


def load_industry_taxonomy(path: str | Path) -> IndustryTaxonomy:
    """
    Load allowed industries from Old_to_New_Sector_Mapping.xlsx
    (columns: Old Sector, New Sector, Examples) or the legacy CSBG workbook.
    """
    path = Path(path)
    df = pd.read_excel(path)
    columns = {str(c).strip(): c for c in df.columns}

    if "New Sector" in columns:
        return _load_new_sector_mapping(df)
    if "CSBG Industry" in columns:
        return _load_csbg_definitions(df)
    raise KeyError(
        f"Industry taxonomy at {path} must contain 'New Sector' or 'CSBG Industry'"
    )


def _load_new_sector_mapping(df: pd.DataFrame) -> IndustryTaxonomy:
    grouped: Dict[str, dict] = {}
    old_to_news: Dict[str, set] = {}

    for _, row in df.iterrows():
        new_name = _clean(row.get("New Sector"))
        if not new_name:
            continue
        rec = grouped.setdefault(
            new_name,
            {"title": new_name, "examples": [], "old_sectors": []},
        )
        for example in _split_examples(row.get("Examples")):
            if example not in rec["examples"]:
                rec["examples"].append(example)
        old_name = _clean(row.get("Old Sector"))
        if old_name:
            if old_name not in rec["old_sectors"]:
                rec["old_sectors"].append(old_name)
            old_to_news.setdefault(old_name.lower(), set()).add(new_name)

    titles = sorted(grouped.keys())
    unique_old_to_new = {
        old: next(iter(news))
        for old, news in old_to_news.items()
        if len(news) == 1
    }
    return IndustryTaxonomy(
        titles=titles,
        records=[grouped[t] for t in titles],
        by_lower={t.lower(): t for t in titles},
        unique_old_to_new=unique_old_to_new,
        old_sector_keys=set(old_to_news.keys()),
    )


def _load_csbg_definitions(df: pd.DataFrame) -> IndustryTaxonomy:
    titles: List[str] = []
    records: List[dict] = []
    seen = set()
    for _, row in df.iterrows():
        title = _clean(row.get("CSBG Industry"))
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        titles.append(title)
        notes = _clean(row.get("Proposed Definition") or row.get("Notes"))
        records.append({"title": title, "examples": [notes] if notes else [], "old_sectors": []})
    return IndustryTaxonomy(
        titles=titles,
        records=records,
        by_lower={t.lower(): t for t in titles},
        unique_old_to_new={},
        old_sector_keys=set(),
    )
