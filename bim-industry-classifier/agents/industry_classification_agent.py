import os
import re
import json
import copy
import logging
import numpy as np
import pandas as pd
from typing import Tuple, List, Optional, Dict, Any, Type

from rapidfuzz import process, fuzz
from dotenv import load_dotenv
from pathlib import Path

from google import genai
from google.genai.types import HttpOptions
from google.genai import types

from agents.dictionary_manager import QdrantEmbeddingEngine
from agents.pipeline_cache import PipelineCache

from pydantic import BaseModel, Field

from agents.industry_taxonomy import IndustryTaxonomy, load_industry_taxonomy

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

VALIDATION_PROMPT_TEMPLATE = """Validate the proposed industry for a commercial sponsor.

Sponsor: {sponsor_name}
Topic: {topic}
Proposed industry: {proposed_industry}
Sponsor profile:
{target_sponsor_trace}
Reference sponsor: {reference_sponsor}
Reference profile:
{reference_sponsor_trace}

You MUST choose final_industry as exactly one label from this allowed list.
Copy the label character-for-character. Do not invent a new industry name.
Allowed industries:
{allowed_industries}

Industry examples:
{taxonomy}

Return JSON.
"""

ASSIGNMENT_PROMPT_TEMPLATE = """Assign an industry for a commercial sponsor.

Sponsor: {sponsor_name}
Topic: {topic}
Sponsor profile:
{target_sponsor_trace}

You MUST assign assigned_industry as exactly one label from this allowed list.
Copy the label character-for-character. Do not invent a new industry name.
Allowed industries:
{allowed_industries}

Industry examples:
{taxonomy}

Return JSON.
"""

LABELS = {
    "project": "bim_industry_classifier",
    "requester": "Kelly Tan"
}

class Config:
    """API keys and environment validation."""
    GCLOUD_PROJECT = os.getenv("GCP_PROJECT") or os.getenv("GCLOUD_PROJECT") or "asiaone-generative-ai"
    GOOGLE_APPLICATION_CREDENTIALS = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")

    @classmethod
    def validate(cls):
        """Validates configuration. ADC automatically resolves in Cloud Run."""
        pass

class EvaluationResult(BaseModel):
    validation_score: float = Field(
        ge=0, le=1,
        description="Probability that the proposed industry is correct, between 0 and 1"
    )
    final_industry: str = Field(
        description="The final industry assignment. Must be copied exactly from the allowed industry list."
    )
    final_confidence_score: float = Field(
        ge=0, le=1,
        description="Confidence score for the final industry assignment, between 0 and 1"
    )
    evidence: str = Field(
        description="Evidence supporting the final industry assignment, including quotes or paraphrases from sources. Leave empty if Google Search grounding is not used or if no relevant evidence is found. Each piece of evidence must be delimited by '|' character."
    )
    taxonomy_citation: str = Field(
        description="Relevant quotes from the industry taxonomy that support the final industry assignment. Delimited by '|' character if multiple quotes are present."
    )
    rationale: str = Field(
        description="Rationale for the final industry assignment, explaining the reasoning behind the choice"
    )

class AssignmentResult(BaseModel):
    assigned_industry: str = Field(
        description="The assigned industry. Must be copied exactly from the allowed industry list."
    )
    confidence_score: float = Field(
        ge=0, le=1,
        description="Confidence score for the assigned industry, between 0 and 1"
    )
    evidence: str = Field(
        description="Evidence supporting the assigned industry, including quotes or paraphrases from sources. Leave empty if Google Search grounding is not used or if no relevant evidence is found. Each piece of evidence must be delimited by '|' character."
    )
    taxonomy_citation: str = Field(
        description="Relevant quotes from the industry taxonomy that support the assigned industry. Delimited by '|' character if multiple quotes are present."
    )
    rationale: str = Field(
        description="Rationale for the assigned industry, explaining the reasoning behind the choice"
    )

class IndustryClassificationAgent:
    """
    Industry Classification Agent (Stage 1 + Stage 2 + Stage 3)

    Stage 1: string match (exact + fuzzy) against sponsor DB
    Stage 2: semantic retrieval (embeddings + cosine) to propose industry
    Stage 3: Gemini + Google Search grounding to validate or re-assign industry
    """

    def __init__(
        self,
        overall_db_path: str = os.getenv("DICTIONARY_EXCEL_PATH") or str(ROOT / "data" / "Dictionary.xlsx"),
        industry_definitions_path: str = os.getenv("INDUSTRY_DEFINITIONS_PATH") or str(
            ROOT
            / "data"
            / "reference"
            / "Old_to_New_Sector_Mapping.xlsx"
        ),
        gemini_model: str = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash",
        string_threshold: int = 90,
        top_k: int = 5,
        retrieval_threshold: float = 0.75,
        validation_threshold: float = 0.90,
        location: str = os.getenv("VERTEX_LOCATION") or "global",
        dictionary_sheet_name: str = "Sponsor Dictionary",
        context_rules_sheet_name: str = "Context Rules",
        cache_path: Optional[str] = None,
        enable_cache: bool = True,
        overall_db: Optional[pd.DataFrame] = None,
        context_rules_path: Optional[str] = None,
    ):
        Config.validate()

        self.overall_db_path = overall_db_path
        self.dictionary_sheet_name = dictionary_sheet_name
        self.context_rules_sheet_name = context_rules_sheet_name
        self.context_rules_path = context_rules_path or overall_db_path
        self.industry_definitions_path = industry_definitions_path
        self._overall_db_override = overall_db

        self.gemini_model = gemini_model
        self.string_threshold = string_threshold
        self.top_k = top_k
        self.retrieval_threshold = retrieval_threshold
        self.validation_threshold = validation_threshold
        self.location = location
        self.enable_cache = enable_cache

        self.overall_db: Optional[pd.DataFrame] = None
        self.industry_taxonomy: IndustryTaxonomy = IndustryTaxonomy()
        self.industry_records: List[dict] = []
        self.INDUSTRY_TITLES: List[str] = []
        self.TAXONOMY_TEXT: str = ""

        self.exact_lookup: Optional[pd.DataFrame] = None
        self.db_names: List[str] = []
        self.ambiguous_exact_keys: set = set()
        self._aliases_by_id: Dict[str, List[str]] = {}
        self.context_rules: Optional[pd.DataFrame] = None
        self._sponsor_primary_by_id: Dict[str, dict] = {}
        self._sponsor_primary_by_name: Dict[str, dict] = {}

        default_cache = ROOT / "data" / "runtime" / "pipeline_cache.json"
        self.cache = (
            PipelineCache(Path(cache_path) if cache_path else default_cache)
            if enable_cache
            else None
        )

        self.validation_prompt_template = VALIDATION_PROMPT_TEMPLATE
        self.assignment_prompt_template = ASSIGNMENT_PROMPT_TEMPLATE

        self._initialise()

    def _initialise(self):
        self.client = genai.Client(
            http_options=HttpOptions(api_version="v1"),
            vertexai=True,
            project=Config.GCLOUD_PROJECT,
            location=self.location,
        )

        self._load_data()
        self._build_stage1_index()
        self._build_taxonomy_prompt()
        # Stage 2 models load lazily on first use
        self.qdrant_engine = None

    @staticmethod
    def is_blank(x) -> bool:
        return pd.isna(x) or str(x).strip() == ""

    @staticmethod
    def strip_clean(series: pd.Series) -> pd.Series:
        return (
            series.fillna("")
            .astype(str)
            .str.replace("\xa0", " ", regex=False)
            .str.strip()
        )

    @staticmethod
    def _format_taxonomy_for_prompt(industry_records: List[dict]) -> str:
        parts = []
        for r in industry_records:
            title = r.get("title") or r.get("CSBG Industry") or ""
            examples = r.get("examples") or []
            definition = r.get("Proposed Definition", "")
            notes = r.get("Notes", "")
            extra = "; ".join(examples[:12]) if examples else definition or notes
            block = f"- {title}"
            if extra:
                block += f"\n  Examples: {extra}"
            parts.append(block)
        return "\n".join(parts)

    def _build_taxonomy_prompt(self):
        self.TAXONOMY_TEXT = (
            self.industry_taxonomy.format_prompt()
            if self.industry_taxonomy.records
            else self._format_taxonomy_for_prompt(self.industry_records)
        )

    def _normalize_dictionary_frame(self, database_db: pd.DataFrame) -> pd.DataFrame:
        database_db = database_db.copy()
        if "True Sponsor Name" not in database_db.columns:
            raise KeyError("Dictionary missing 'True Sponsor Name'")
        database_db["True Sponsor Name"] = (
            database_db["True Sponsor Name"].astype(str).str.strip()
        )

        if "Primary Industry" in database_db.columns:
            database_db["Primary Industry"] = (
                database_db["Primary Industry"].astype(str).str.strip()
            )
            database_db["Industry"] = database_db["Primary Industry"]
        elif "Industry" in database_db.columns:
            database_db["Industry"] = database_db["Industry"].astype(str).str.strip()
            if "Primary Industry" not in database_db.columns:
                database_db["Primary Industry"] = database_db["Industry"]
        else:
            raise KeyError(
                "Dictionary must contain 'Primary Industry' or 'Industry' column"
            )

        for col in [
            "Aliases",
            "Combined Name Pool",
            "Sponsor ID",
            "Subsumed Under ID",
            "Relationship Type",
            "Verification Status",
            "Verification Notes",
            "Verification Source URLs",
            "Source",
        ]:
            if col in database_db.columns:
                database_db[col] = database_db[col].where(
                    database_db[col].notna(), None
                )
        return database_db

    def canonicalize_industry(self, name: Optional[str]) -> str:
        """Snap an industry label to the dictionary New Sector list."""
        return self.industry_taxonomy.canonicalize(name)

    def _snap_industry(self, name: Optional[str], *, keep_if_unknown: bool = False) -> str:
        raw = "" if name is None else str(name).strip()
        mapped = self.canonicalize_industry(raw)
        if mapped:
            return mapped
        return raw if keep_if_unknown else ""

    def _industry_response_schema(self, model: Type[BaseModel], industry_field: str) -> dict:
        schema = copy.deepcopy(model.model_json_schema())
        props = schema.get("properties") or {}
        if industry_field in props and self.INDUSTRY_TITLES:
            props[industry_field]["enum"] = list(self.INDUSTRY_TITLES)
        return schema

    def _load_data(self):
        self.industry_taxonomy = load_industry_taxonomy(self.industry_definitions_path)
        self.industry_records = self.industry_taxonomy.records
        self.INDUSTRY_TITLES = list(self.industry_taxonomy.titles)
        if not self.INDUSTRY_TITLES:
            raise ValueError(
                f"No industries loaded from {self.industry_definitions_path}"
            )
        logger.info(
            "Loaded %d allowed industries from %s",
            len(self.INDUSTRY_TITLES),
            self.industry_definitions_path,
        )

        if self._overall_db_override is not None:
            database_db = self._normalize_dictionary_frame(self._overall_db_override)
        else:
            database_db = pd.read_excel(
                self.overall_db_path,
                sheet_name=self.dictionary_sheet_name,
            )
            database_db = self._normalize_dictionary_frame(database_db)

        for col in ("Primary Industry", "Industry"):
            if col in database_db.columns:
                database_db[col] = database_db[col].map(
                    lambda v: self._snap_industry(v, keep_if_unknown=True)
                )

        self.overall_db = database_db
        self._build_sponsor_primary_maps()
        self._load_context_rules()

    def _build_sponsor_primary_maps(self):
        self._sponsor_primary_by_id = {}
        self._sponsor_primary_by_name = {}
        for _, row in self.overall_db.iterrows():
            true_name = str(row["True Sponsor Name"]).strip()
            primary = str(row.get("Primary Industry") or row.get("Industry") or "").strip()
            sponsor_id = row.get("Sponsor ID")
            sponsor_id = None if self.is_blank(sponsor_id) else str(sponsor_id).strip()
            entry = {
                "Sponsor ID": sponsor_id,
                "True Sponsor Name": true_name,
                "Primary Industry": primary,
            }
            if sponsor_id:
                self._sponsor_primary_by_id[sponsor_id] = entry
            if true_name:
                self._sponsor_primary_by_name[true_name.lower()] = entry

    def resolve_dictionary_true_name(
        self,
        *,
        sponsor_id: Optional[str] = None,
        name: Optional[str] = None,
    ) -> str:
        """
        Return the dictionary True Sponsor Name when sponsor_id or name maps to an entry.
        Used for output casing (e.g. 'singapore management uni' -> 'Singapore Management University').
        """
        if sponsor_id and not self.is_blank(sponsor_id):
            entry = self._sponsor_primary_by_id.get(str(sponsor_id).strip())
            if entry:
                return str(entry["True Sponsor Name"]).strip()

        if not name or self.is_blank(name):
            return ""

        name = str(name).strip()
        entry = self._sponsor_primary_by_name.get(name.lower())
        if entry:
            return str(entry["True Sponsor Name"]).strip()

        s1 = self.stage1_string_match(name, allow_fuzzy=False)
        if s1.get("match_type") != "Exact":
            return ""

        ok, _ = self.validate_stage1_exact_match(name, s1)
        if not ok:
            return ""

        return str(s1.get("matched_name") or "").strip()

    def _load_context_rules(self):
        rules_source = self.context_rules_path or self.overall_db_path
        try:
            rules = pd.read_excel(
                rules_source,
                sheet_name=self.context_rules_sheet_name,
            )
        except (ValueError, FileNotFoundError, OSError):
            self.context_rules = pd.DataFrame()
            return

        if rules.empty:
            self.context_rules = rules
            return

        for col in [
            "Rule ID",
            "Sponsor ID",
            "True Sponsor Name",
            "Article Context",
            "Context Keywords",
            "Contextual Industry",
            "Rule Status",
        ]:
            if col in rules.columns:
                rules[col] = self.strip_clean(rules[col])

        if "Rule Priority" in rules.columns:
            rules["Rule Priority"] = pd.to_numeric(rules["Rule Priority"], errors="coerce").fillna(999)
        else:
            rules["Rule Priority"] = 999

        if "Rule Status" in rules.columns:
            rules = rules[rules["Rule Status"].str.lower() == "active"]

        self.context_rules = rules.reset_index(drop=True)

    @staticmethod
    def _split_keywords(value: Any) -> List[str]:
        if value is None or (isinstance(value, float) and pd.isna(value)) or pd.isna(value):
            return []
        return [p.strip().lower() for p in str(value).split("|") if p.strip()]

    def apply_context_rules(
        self,
        sponsor_id: Optional[str],
        sponsor_name: str,
        primary_industry: str,
        topic: str,
    ) -> Tuple[str, dict]:
        """
        If an active context rule matches this sponsor + article topic keywords,
        return the contextual industry; otherwise return the primary industry.
        """
        topic_text = (topic or "").strip().lower()
        sponsor_name = (sponsor_name or "").strip()
        sponsor_id = None if self.is_blank(sponsor_id) else str(sponsor_id).strip()
        primary_industry = self._snap_industry(
            primary_industry, keep_if_unknown=True
        )

        trace = {
            "applied": False,
            "primary_industry": primary_industry,
            "sponsor_id": sponsor_id,
            "sponsor_name": sponsor_name,
            "topic": topic,
            "matched_rule_id": None,
            "matched_keywords": [],
            "final_industry": primary_industry,
        }

        if self.context_rules is None or self.context_rules.empty or not topic_text:
            return primary_industry, trace

        candidates = self.context_rules
        if sponsor_id:
            by_id = candidates[candidates["Sponsor ID"].astype(str) == sponsor_id]
            if not by_id.empty:
                candidates = by_id
            elif sponsor_name:
                candidates = candidates[
                    candidates["True Sponsor Name"].str.lower() == sponsor_name.lower()
                ]
            else:
                return primary_industry, trace
        elif sponsor_name:
            candidates = candidates[
                candidates["True Sponsor Name"].str.lower() == sponsor_name.lower()
            ]
        else:
            return primary_industry, trace

        if candidates.empty:
            return primary_industry, trace

        candidates = candidates.sort_values("Rule Priority", ascending=True)
        for _, rule in candidates.iterrows():
            keywords = self._split_keywords(rule.get("Context Keywords"))
            matched = [kw for kw in keywords if kw and kw in topic_text]
            if not matched:
                # Fall back to Article Context phrase match
                article_ctx = str(rule.get("Article Context") or "").strip().lower()
                if article_ctx and article_ctx in topic_text:
                    matched = [article_ctx]
            if not matched:
                continue

            contextual = self._snap_industry(rule.get("Contextual Industry"))
            if not contextual:
                continue

            trace.update(
                {
                    "applied": True,
                    "matched_rule_id": rule.get("Rule ID"),
                    "matched_keywords": matched,
                    "article_context": rule.get("Article Context"),
                    "rule_priority": rule.get("Rule Priority"),
                    "final_industry": contextual,
                }
            )
            return contextual, trace

        return primary_industry, trace

    def resolve_industry_with_context(
        self,
        sponsor_name: str,
        topic: str,
        sponsor_id: Optional[str] = None,
        fallback_industry: Optional[str] = None,
    ) -> Tuple[str, dict]:
        """Look up primary industry from dictionary, then apply context rules."""
        entry = None
        if sponsor_id and sponsor_id in self._sponsor_primary_by_id:
            entry = self._sponsor_primary_by_id[sponsor_id]
        elif sponsor_name:
            entry = self._sponsor_primary_by_name.get(sponsor_name.strip().lower())

        if entry is None:
            industry = self._snap_industry(
                fallback_industry, keep_if_unknown=True
            )
            return industry, {
                "applied": False,
                "reason": "sponsor_not_in_dictionary",
                "primary_industry": industry,
                "final_industry": industry,
            }

        primary = self._snap_industry(
            entry["Primary Industry"], keep_if_unknown=True
        )
        sid = entry.get("Sponsor ID") or sponsor_id
        return self.apply_context_rules(
            sid, entry["True Sponsor Name"], primary, topic
        )

    def _ensure_qdrant(self):
        """Lazy-load Qdrant + embedding models only when Stage-2 runs."""
        if self.qdrant_engine is None:
            self.qdrant_engine = QdrantEmbeddingEngine()

    @staticmethod
    def normalize_sponsor_name(name: Any) -> str:
        """
        Consistent normalisation for exact sponsor matching:
        lowercase, trim, collapse spaces, strip harmless punctuation.
        """
        if name is None or (isinstance(name, float) and pd.isna(name)):
            return ""
        s = str(name).lower().strip()
        if not s:
            return ""
        # Apostrophes/quotes removed without spaces ("Baker's" -> "bakers")
        s = re.sub(r"[\"'`''""]", "", s)
        s = re.sub(r"[.,!?;:/\\|()\[\]{}+_*=~^%$#@<>]", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        return s

    @staticmethod
    def _split_name_pool(value) -> List[str]:
        """Split pipe-delimited alias / name-pool fields into clean name variants."""
        if value is None:
            return []
        if isinstance(value, float) and pd.isna(value):
            return []
        if isinstance(value, (list, tuple)):
            return [str(p).strip() for p in value if str(p).strip()]
        if hasattr(value, "tolist") and not isinstance(value, (str, bytes)):
            try:
                as_list = value.tolist()
            except (TypeError, ValueError):
                as_list = None
            if isinstance(as_list, list):
                return [str(p).strip() for p in as_list if str(p).strip()]
        text = str(value).strip()
        if not text or text.lower() in ("nan", "none"):
            return []
        parts = []
        for part in text.split("|"):
            name = part.strip()
            if name:
                parts.append(name)
        return parts

    def _build_stage1_index(self):
        """
        Exact-match index from True Sponsor Name + Aliases only.
        Combined Name Pool is intentionally excluded (retrieval only).
        """
        records = []
        key_owners: Dict[str, str] = {}
        ambiguous_keys: set = set()
        aliases_by_id: Dict[str, List[str]] = {}

        for _, row in self.overall_db.iterrows():
            true_name = str(row["True Sponsor Name"]).strip()
            industry = str(row["Industry"]).strip()
            sponsor_id = (
                str(row["Sponsor ID"]).strip()
                if "Sponsor ID" in self.overall_db.columns and pd.notna(row.get("Sponsor ID"))
                else ""
            )
            if not true_name:
                continue

            if sponsor_id:
                aliases_by_id.setdefault(sponsor_id, [])

            variants: List[Tuple[str, str]] = [(true_name, "true_name")]
            if "Aliases" in self.overall_db.columns:
                for alias in self._split_name_pool(row.get("Aliases")):
                    variants.append((alias, "alias"))
                    if sponsor_id:
                        aliases_by_id[sponsor_id].append(alias)

            for variant, source in variants:
                key = self.normalize_sponsor_name(variant)
                if not key:
                    continue
                owner = key_owners.get(key)
                if owner and owner != sponsor_id:
                    ambiguous_keys.add(key)
                    continue
                if key in key_owners:
                    continue
                key_owners[key] = sponsor_id
                records.append(
                    {
                        "key": key,
                        "True Sponsor Name": true_name,
                        "Industry": industry,
                        "Primary Industry": industry,
                        "Matched Variant": variant,
                        "Match Source": source,
                        "Sponsor ID": sponsor_id or None,
                    }
                )

        # Drop any keys that later proved ambiguous across sponsors
        records = [r for r in records if r["key"] not in ambiguous_keys]

        exact_lookup = pd.DataFrame(records)
        if exact_lookup.empty:
            exact_lookup = pd.DataFrame(
                columns=[
                    "key",
                    "True Sponsor Name",
                    "Industry",
                    "Primary Industry",
                    "Matched Variant",
                    "Match Source",
                    "Sponsor ID",
                ]
            ).set_index("key")
        else:
            exact_lookup = exact_lookup.drop_duplicates(subset=["key"], keep="first")
            exact_lookup = exact_lookup.set_index("key")

        self.exact_lookup = exact_lookup
        self.db_names = exact_lookup.index.tolist()  # used by optional fuzzy match
        self.ambiguous_exact_keys = ambiguous_keys
        self._aliases_by_id = {
            sid: sorted({a for a in aliases if a})
            for sid, aliases in aliases_by_id.items()
        }

    def validate_stage1_exact_match(self, raw_sponsor: str, s1: dict) -> Tuple[bool, str]:
        """
        stage1_exact is valid only when the normalised raw name equals the
        returned sponsor's True Sponsor Name or one of its Aliases.
        """
        if not s1 or s1.get("match_type") != "Exact":
            return False, "Not an exact Stage-1 match"

        raw_key = self.normalize_sponsor_name(raw_sponsor)
        if not raw_key:
            return False, "Blank raw sponsor"

        if raw_key in self.ambiguous_exact_keys:
            return False, "Ambiguous alias/true-name conflict"

        sponsor_id = str(s1.get("sponsor_id") or "").strip()
        true_name = str(s1.get("matched_name") or "").strip()
        candidates = []
        if true_name:
            candidates.append(true_name)
        if sponsor_id and sponsor_id in self._aliases_by_id:
            candidates.extend(self._aliases_by_id[sponsor_id])
        # Also accept the variant recorded on the lookup hit
        variant = (s1.get("trace") or {}).get("matched_variant")
        if variant:
            candidates.append(str(variant))

        for cand in candidates:
            if self.normalize_sponsor_name(cand) == raw_key:
                return True, "OK"

        return (
            False,
            f"Raw '{raw_sponsor}' is not an exact True Name/Alias of '{true_name}'",
        )

    def stage1_string_match(self, sponsor: str, allow_fuzzy: bool = False) -> dict:
        """
        Exact match against True Sponsor Name + Aliases.
        Fuzzy matching on raw names is disabled by default (allow_fuzzy=False).
        Combined Name Pool is never used here.
        """
        sponsor = "" if sponsor is None else str(sponsor)

        trace = {
            "input_sponsor": sponsor,
            "normalized": self.normalize_sponsor_name(sponsor),
            "route_taken": None,
            "exact_hit": False,
            "exact_validated": False,
            "fuzzy_attempted": False,
            "fuzzy_candidate": None,
            "fuzzy_score": None,
            "string_threshold": self.string_threshold,
            "allow_fuzzy": allow_fuzzy,
        }

        if self.is_blank(sponsor):
            trace["route_taken"] = "blank_input"
            return {
                "match_type": "No Match",
                "matched_name": "",
                "industry": "",
                "score": np.nan,
                "trace": trace,
            }

        sponsor_key = self.normalize_sponsor_name(sponsor)

        if sponsor_key in self.ambiguous_exact_keys:
            trace["route_taken"] = "ambiguous_key"
            return {
                "match_type": "Ambiguous",
                "matched_name": "",
                "industry": "",
                "sponsor_id": None,
                "score": np.nan,
                "trace": trace,
                "validation_failed": True,
                "validation_reason": "Duplicate alias/true-name conflict",
            }

        # Exact (True Name / Alias only)
        if self.exact_lookup is not None and sponsor_key in self.exact_lookup.index:
            row = self.exact_lookup.loc[sponsor_key]
            if isinstance(row, pd.DataFrame):
                row = row.iloc[0]

            matched_variant = row.get("Matched Variant", row["True Sponsor Name"])
            result = {
                "match_type": "Exact",
                "matched_name": row["True Sponsor Name"],
                "industry": row["Industry"],
                "primary_industry": row.get("Primary Industry", row["Industry"]),
                "sponsor_id": row.get("Sponsor ID"),
                "score": 100.0,
                "trace": trace,
            }
            ok, reason = self.validate_stage1_exact_match(sponsor, result)
            trace["route_taken"] = "exact" if ok else "exact_rejected"
            trace["exact_hit"] = bool(ok)
            trace["exact_validated"] = bool(ok)
            trace["matched_variant"] = matched_variant
            trace["matched_via_alias"] = (
                self.normalize_sponsor_name(matched_variant)
                != self.normalize_sponsor_name(row["True Sponsor Name"])
            )
            if not ok:
                result["match_type"] = "No Match"
                result["matched_name"] = ""
                result["industry"] = ""
                result["primary_industry"] = ""
                result["sponsor_id"] = None
                result["score"] = np.nan
                result["validation_failed"] = True
                result["validation_reason"] = reason
                return result

            result["validation_failed"] = False
            return result

        # Fuzzy is opt-in — never run on dictionary-first paths
        if not allow_fuzzy:
            trace["route_taken"] = "no_exact_fuzzy_disabled"
            return {
                "match_type": "No Match",
                "matched_name": "",
                "industry": "",
                "score": np.nan,
                "trace": trace,
            }

        trace["fuzzy_attempted"] = True
        best = process.extractOne(
            sponsor_key,
            self.db_names,
            scorer=fuzz.token_set_ratio,
        )

        if best is None:
            trace["route_taken"] = "fuzzy_none"
            return {
                "match_type": "No Match",
                "matched_name": "",
                "industry": "",
                "score": np.nan,
                "trace": trace,
            }

        best_key, score, _ = best
        trace["fuzzy_candidate"] = best_key
        trace["fuzzy_score"] = float(score)

        if score >= self.string_threshold:
            trace["route_taken"] = "fuzzy_accepted"
            row = self.exact_lookup.loc[best_key]
            if isinstance(row, pd.DataFrame):
                row = row.iloc[0]
            return {
                "match_type": "Partial",
                "matched_name": row["True Sponsor Name"],
                "industry": row["Industry"],
                "primary_industry": row.get("Primary Industry", row["Industry"]),
                "sponsor_id": row.get("Sponsor ID"),
                "score": float(score),
                "trace": trace,
            }

        trace["route_taken"] = "fuzzy_rejected"
        return {
            "match_type": "No Match",
            "matched_name": "",
            "industry": "",
            "score": float(score),
            "trace": trace,
        }

    def stage2_retrieve_profile(self, sponsor: str, topic: str) -> Tuple[dict, dict]:
        '''
        Use Google Search to retrieve a profile for the sponsor, including description and product/service keywords & capabilities.

        Returns:
            profile: dict with keys "Description" and "Product/Service Keywords & Capabilities"
            trace: dict with keys "sponsor", "topic", "raw_response", "parsed_response"
        '''

        trace = {
            "sponsor": sponsor,
            "topic": topic,
        }
        
        prompt = f"""
I have provided you with the name of a sponsor, and the topic of the article that the sponsor was featured in.

Use Google Search to find the following information about the sponsor:
1. Description
2. Product/Service Keywords & Capabilities

Note that the topic may not always be directly related to the sponsor's main business, so use it only as a secondary context.
If there are multiple candidates, always prefer:
- The candidate from Singapore, if available.
- The candidate with the closest match to the sponsor name.
- (Lowest Priority) The candidate that is most relevant to the topic of the article.
The description field should be a concise summary of the sponsor's business, and the product/service keywords & capabilities field should be a list of relevant keywords and capabilities.

Present your output as a JSON object.

Sponsor Name: {sponsor}
Article Topic: {topic}
"""
        if self.cache is not None:
            cached = self.cache.get_profile(sponsor, topic)
            if cached is not None:
                return cached

        grounding_tool = types.Tool(google_search=types.GoogleSearch())

        response_schema = {
            "type": "object",
            "properties": {
                "Description": {"type": "string"},
                "Product/Service Keywords & Capabilities": {"type": "string"},
            },
        }

        gen_config = types.GenerateContentConfig(
            tools=[grounding_tool],
            temperature=1,
            max_output_tokens=1000,
            thinking_config=types.ThinkingConfig(thinking_level='MINIMAL'),
            response_mime_type="application/json",
            response_json_schema=response_schema,
            labels=LABELS
        )

        resp = self.client.models.generate_content(
            model=self.gemini_model,
            contents=prompt,
            config=gen_config,
        )

        try:
            res = json.loads(resp.text)
        except json.JSONDecodeError as e:
            raise ValueError(
                f"Failed to parse profile response as JSON: {e}\nRaw: {resp.text}"
            )

        trace["raw_response"] = resp.text
        trace["parsed_response"] = res

        if self.cache is not None:
            self.cache.set_profile(sponsor, topic, res, {"cache_hit": False})
            self.cache.save()

        return res, trace

    def stage2_retrieve_top_k(self, 
                              query: str, 
                              profile: dict,
                              k: Optional[int] = None) -> pd.DataFrame:
        if k is None:
            k = self.top_k

        if self.is_blank(query):
            return pd.DataFrame(columns=["rank", "True Sponsor Name", "Industry", "reranker_score", "profile"])

        self._ensure_qdrant()
        try:
            results_df = self.qdrant_engine.rank_rerank_query(
                query_dict={
                    "True Sponsor Name": query,
                    "Description": profile.get("Description"),
                    "Product/Service Keywords & Capabilities": profile.get("Product/Service Keywords & Capabilities")
                }
            )
        except Exception as e:
            logger.error("Error during retrieval for query '%s': %s", query, e)
            return pd.DataFrame(columns=["rank", "True Sponsor Name", "Industry", "reranker_score", "profile"])
        
        return results_df.reset_index(drop=True)

    def stage3_validate(
        self,
        sponsor: str,
        target_payload: dict,
        proposed_industry: str,
        reference_sponsor: str,
        reference_payload: dict
    ) -> Tuple[dict, dict]:
        '''
        Validate the proposed industry assignment against the target company profile and reference company profile.

        Args:
            sponsor: The name of the target sponsor to validate.
            target_payload: The profile information of the target sponsor (i.e. description, product/service keywords).
            proposed_industry: The industry assignment to validate.
            reference_sponsor: The name of the reference sponsor for comparison.
            reference_payload: The profile information of the reference sponsor.

        Returns:
            result: dict containing validation_score, accept_existing, final_industry, final_confidence_score, rationale, search_evidence, taxonomy_quotes.
            trace: dict containing input parameters and raw Gemini response.
        '''
        trace = {
            "sponsor": sponsor,
            "proposed_industry": proposed_industry,
            "resolved_via": "gemini_google_search_grounding",
            "validation_threshold": self.validation_threshold,
            "gemini_model": self.gemini_model,
        }

        proposed_industry = self._snap_industry(
            proposed_industry, keep_if_unknown=True
        )
        for arg in [sponsor, proposed_industry, reference_sponsor]:
            if self.is_blank(arg):
                raise ValueError(f"Argument '{arg}' cannot be blank for stage3_validate.")
            
        prompt = self.validation_prompt_template.format(
            INDUSTRY_TITLES=self.INDUSTRY_TITLES,
            TAXONOMY_TEXT=self.TAXONOMY_TEXT,
            taxonomy=self.TAXONOMY_TEXT,
            allowed_industries=self.industry_taxonomy.allowed_list_text(),
            sponsor=sponsor,
            sponsor_name=sponsor,
            topic="",
            target_sponsor_trace=json.dumps(target_payload, indent=2),
            proposed_industry=proposed_industry,
            reference_sponsor=reference_sponsor,
            reference_sponsor_trace=json.dumps(reference_payload, indent=2),
            validation_threshold=self.validation_threshold,
        ) 

        grounding_tool = types.Tool(google_search=types.GoogleSearch())
        res = self.client.models.generate_content(
            model=self.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=self._industry_response_schema(
                    EvaluationResult, "final_industry"
                ),
                thinking_config=types.ThinkingConfig(
                    thinking_level='MINIMAL'
                ),
                tools=[grounding_tool]
            )
        )

        text = (res.text or "").strip()
        trace["raw_response"] = text

        gm = getattr(res.candidates[0], "grounding_metadata", None) if getattr(res, "candidates", None) else None
        trace["grounding_metadata"] = str(gm) if gm is not None else None

        validation_score = None
        accept_existing = None
        final_industry = ""
        final_conf = 0.0
        evidence = []
        taxonomy_quotes = []
        rationale = ""

        try:
            result = res.parsed

            validation_score = result['validation_score']
            accept_existing = validation_score >= self.validation_threshold
            final_industry = self._snap_industry(result['final_industry'])
            if not final_industry:
                accept_existing = False
            final_conf = result['final_confidence_score']
            evidence = result['evidence'].split('|')
            taxonomy_quotes = result['taxonomy_citation'].split('|')
            rationale = result['rationale']
            
            result_returned = {
                "validation_score": validation_score,
                "accept_existing": accept_existing,
                "final_industry": final_industry,
                "final_confidence_score": final_conf,
                "rationale": rationale,
                "search_evidence": evidence,
                "taxonomy_quotes": taxonomy_quotes,
            }

            trace['parsed'] = {
                "validation_score": validation_score,
                "accept_existing": accept_existing,
                "final_industry": final_industry,
                "final_confidence_score": final_conf,
                "evidence_count": len(evidence),
                "taxonomy_quote_count": len(taxonomy_quotes),
                "rationale_len": len(rationale or ""),
            }

            return result_returned, trace

        except Exception as e:
            raise ValueError(f"Failed to parse Gemini response: {e}\nRaw: {text}")
        
    def stage3_assign(
        self,
        sponsor: str,
        target_payload: dict
    ) -> Tuple[dict, dict]:
        '''
        Assign the proposed industry to the sponsor based on information from the target company profile.

        Args:
            sponsor: The name of the target sponsor to assign an industry to.
            target_payload: The profile information of the target sponsor (i.e. description, product/service keywords).
        
        Returns:
            result: dict containing assigned_industry, confidence_score, rationale, search_evidence, taxonomy_quotes.
            trace: dict containing input parameters and raw Gemini response.
        '''

        trace = {
            "sponsor": sponsor,
            "proposed_industry": None,
            "resolved_via": "gemini_google_search_grounding",
            "validation_threshold": None,
            "gemini_model": self.gemini_model,
        }

        if self.is_blank(sponsor):
            raise ValueError("Argument 'sponsor' cannot be blank for stage3_assign.")
        
        prompt = self.assignment_prompt_template.format(
            INDUSTRY_TITLES=self.INDUSTRY_TITLES,
            TAXONOMY_TEXT=self.TAXONOMY_TEXT,
            taxonomy=self.TAXONOMY_TEXT,
            allowed_industries=self.industry_taxonomy.allowed_list_text(),
            sponsor=sponsor,
            sponsor_name=sponsor,
            topic="",
            target_sponsor_trace=json.dumps(target_payload, indent=2),
        )

        grounding_tool = types.Tool(google_search=types.GoogleSearch())
        res = self.client.models.generate_content(
            model=self.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=self._industry_response_schema(
                    AssignmentResult, "assigned_industry"
                ),
                thinking_config=types.ThinkingConfig(
                    thinking_level='MINIMAL'
                ),
                tools=[grounding_tool]
            )
        )

        text = (res.text or "").strip()
        trace["raw_response"] = text
        gm = getattr(res.candidates[0], "grounding_metadata", None) if getattr(res, "candidates", None) else None
        trace["grounding_metadata"] = str(gm) if gm is not None else None

        final_industry = ""
        final_conf = 0.0
        evidence = []
        taxonomy_quotes = []

        try:
            result = res.parsed

            final_industry = self._snap_industry(result['assigned_industry'])
            final_conf = result['confidence_score']
            evidence = result['evidence'].split('|')
            taxonomy_quotes = result['taxonomy_citation'].split('|')
            rationale = result['rationale']
            
            result_returned = {
                "validation_score": None,
                "accept_existing": None,
                "final_industry": final_industry,
                "final_confidence_score": final_conf,
                "rationale": rationale,
                "search_evidence": evidence[:10],
                "taxonomy_quotes": taxonomy_quotes[:10],
            }

            trace['parsed'] = {
                "validation_score": None,
                "accept_existing": None,
                "final_industry": final_industry,
                "final_confidence_score": final_conf,
                "evidence_count": len(evidence),
                "taxonomy_quote_count": len(taxonomy_quotes),
                "rationale_len": len(rationale or ""),
            }

            return result_returned, trace
        
        except Exception as e:
            raise ValueError(f"Failed to parse Gemini response: {e}\nRaw: {text}")

    def classify(self, sponsor: str, topic: str) -> Tuple[dict, dict]:
        """
        Returns (row_dict, trace_dict) for a single sponsor.
        Stage 3 only runs if Stage 1 does not find a match.

        Args:
            sponsor: raw sponsor name to classify
            topic: topic of the article where the sponsor was mentioned (used for Stage 2 Google Search grounding)
        """
        sponsor = "" if sponsor is None else str(sponsor).strip()
        topic = "" if topic is None else str(topic).strip()

        if self.cache is not None:
            cached_pred = self.cache.get_prediction(sponsor, topic)
            if cached_pred is not None:
                row, trace = cached_pred
                row = dict(row)
                row["Final Industry"] = self._snap_industry(row.get("Final Industry"))
                row["Proposed Industry"] = self._snap_industry(
                    row.get("Proposed Industry"), keep_if_unknown=True
                )
                row["Trace"] = json.dumps(trace, ensure_ascii=False, default=str)
                return row, trace

        s1 = self.stage1_string_match(sponsor, allow_fuzzy=False)

        proposed_true_name = ""
        proposed_industry = ""
        proposed_similarity = np.nan
        proposed_source = None

        retrieval_topk_list = []
        top1_reranker_score = np.nan
        top1_name = ""

        profile_trace = None
        context_trace = {"applied": False}

        if s1["match_type"] == "Exact":
            ok, reason = self.validate_stage1_exact_match(sponsor, s1)
            if not ok:
                s1 = {
                    "match_type": "No Match",
                    "matched_name": "",
                    "industry": "",
                    "score": np.nan,
                    "validation_failed": True,
                    "validation_reason": reason,
                    "trace": s1.get("trace") or {},
                }

        if s1["match_type"] == "Exact":
            proposed_true_name = s1["matched_name"]
            proposed_industry = self._snap_industry(
                s1.get("primary_industry") or s1["industry"],
                keep_if_unknown=True,
            )
            proposed_similarity = 1.0
            proposed_source = "stage1_exact"

            final_industry, context_trace = self.resolve_industry_with_context(
                sponsor_name=proposed_true_name,
                topic=topic,
                sponsor_id=s1.get("sponsor_id"),
                fallback_industry=proposed_industry,
            )
            final_confidence = 1.0
            final_source = (
                "stage1_exact_context" if context_trace.get("applied") else "stage1_exact"
            )

            s3_result = {
                "validation_score": None,
                "accept_existing": False,
                "final_industry": "",
                "final_confidence_score": 0.0,
                "rationale": "Stage 3 not run because Stage 1 exact match succeeded.",
                "search_evidence": [],
                "taxonomy_quotes": [],
            }
            s3_trace = {"skipped": True, "reason": "stage1_exact"}

        elif s1["match_type"] == "Partial":
            proposed_true_name = s1["matched_name"]
            proposed_industry = self._snap_industry(
                s1.get("primary_industry") or s1["industry"],
                keep_if_unknown=True,
            )
            proposed_similarity = float(s1["score"]) / 100.0
            proposed_source = "stage1_partial"

            final_industry, context_trace = self.resolve_industry_with_context(
                sponsor_name=proposed_true_name,
                topic=topic,
                sponsor_id=s1.get("sponsor_id"),
                fallback_industry=proposed_industry,
            )
            final_confidence = float(s1["score"]) / 100.0
            final_source = (
                "stage1_partial_context" if context_trace.get("applied") else "stage1_partial"
            )

            s3_result = {
                "validation_score": None,
                "accept_existing": False,
                "final_industry": "",
                "final_confidence_score": 0.0,
                "rationale": "Stage 3 not run because Stage 1 fuzzy match succeeded.",
                "search_evidence": [],
                "taxonomy_quotes": [],
            }
            s3_trace = {"skipped": True, "reason": "stage1_partial"}

        else:
            try:
                sponsor_profile, profile_trace = self.stage2_retrieve_profile(sponsor, topic)
            except Exception as e:
                sponsor_profile = {"Description": None, "Product/Service Keywords & Capabilities": None}
                profile_trace = {"error": str(e)}

            topk_df = self.stage2_retrieve_top_k(sponsor, sponsor_profile, k=self.top_k)
            if topk_df is not None and not topk_df.empty:
                topk_df = topk_df.sort_values("reranker_score", ascending=False).reset_index(drop=True)
                retrieval_topk_list = topk_df[["rank", "True Sponsor Name", "Industry", "reranker_score", "profile"]].to_dict(orient="records")

                top1 = topk_df.iloc[0]
                top1_name = str(top1["True Sponsor Name"])
                top1_industry = self._snap_industry(str(top1["Industry"]))
                top1_reranker_score = float(top1["reranker_score"])
                top1_profile = top1["profile"]

                if top1_reranker_score >= self.retrieval_threshold and top1_industry:
                    proposed_industry = top1_industry
                    proposed_similarity = top1_reranker_score
                    proposed_source = "stage2_retrieval"
                else:
                    proposed_source = "none"
                    proposed_similarity = top1_reranker_score
            else:
                proposed_source = "none"

            if not proposed_industry:
                s3_result, s3_trace = self.stage3_assign(
                    sponsor=sponsor,
                    target_payload=sponsor_profile
                )
            else:
                s3_result, s3_trace = self.stage3_validate(
                    sponsor=sponsor,
                    target_payload=sponsor_profile,
                    proposed_industry=proposed_industry,
                    reference_sponsor=top1_name,
                    reference_payload=top1_profile
                )

            accept_existing = (
                pd.notna(s3_result['accept_existing'])
                and s3_result['accept_existing'] is True
            )

            if proposed_industry and accept_existing:
                proposed_true_name = top1_name
                final_industry, context_trace = self.resolve_industry_with_context(
                    sponsor_name=top1_name,
                    topic=topic,
                    fallback_industry=proposed_industry,
                )
                final_confidence = float(s3_result["final_confidence_score"])
                final_source = (
                    "stage3_accepted_context"
                    if context_trace.get("applied")
                    else "stage3_accepted_existing"
                )
            else:
                final_industry = s3_result["final_industry"]
                final_confidence = float(s3_result["final_confidence_score"])
                final_source = "stage3_assigned"

        proposed_industry = self._snap_industry(
            proposed_industry, keep_if_unknown=True
        )
        final_industry = self._snap_industry(final_industry)

        trace = {
            "stage1": s1,
            "stage2": {
                "k": self.top_k,
                "retrieval_threshold": self.retrieval_threshold,
                "top1_reranker_score": top1_reranker_score,
                "top_k": retrieval_topk_list,
                "profile_trace": profile_trace,
            },
            "stage3": {
                "validation_threshold": self.validation_threshold,
                "result": s3_result,
                "trace": s3_trace,
            },
            "context_rules": context_trace,
            "proposed": {
                "true_sponsor_name": proposed_true_name,
                "industry": proposed_industry,
                "source": proposed_source,
                "similarity": proposed_similarity,
            },
            "final": {
                "industry": final_industry,
                "confidence": final_confidence,
                "source": final_source,
            },
        }

        row = {
            "Sponsor Name": sponsor,
            "Proposed True Sponsor Name": proposed_true_name,
            "Proposed Industry": proposed_industry,
            "Proposed Source": proposed_source,
            "Proposed Similarity": proposed_similarity,
            "Final Industry": final_industry,
            "Final Confidence": final_confidence,
            "Final Source": final_source,
            "Stage3 Validation Score ": s3_result.get("validation_score", None),
            "Stage3 Accept Existing": s3_result.get("accept_existing", None),
            "Trace": json.dumps(trace, ensure_ascii=False),
        }


        if self.cache is not None:
            self.cache.set_prediction(sponsor, topic, row, trace)
            self.cache.save()

        return row, trace
