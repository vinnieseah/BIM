import logging
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
import spacy
from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.types import HttpOptions
from zhon import hanzi

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
logger = logging.getLogger(__name__)

LABELS = {
    "project": "bim_industry_classifier",
    "requester": "Kelly Tan",
}


class Config:
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    GCLOUD_PROJECT = os.getenv("GCP_PROJECT") or os.getenv("GCLOUD_PROJECT") or "asiaone-generative-ai"

    @classmethod
    def validate(cls):
        """Validates configuration. ADC automatically resolves in Cloud Run."""
        pass


class StandardisationAgent:
    """Standardise sponsor names (full name, abbreviation, or Chinese) to a canonical form."""

    CORP_SUFFIXES = [
        r"\bpte\b",
        r"\bltd\b",
        r"\bpte ltd\b",
        r"\bprivate limited\b",
        r"\blimited\b",
        r"\bcorp\b",
        r"\binc\b",
        r"\bllc\b",
        r"\bplc\b",
        r"\bco\b",
        r"\bcompany\b",  # 'corporation' intentionally omitted — too often part of brand names
    ]
    CORP_SUFFIX_RE = re.compile("(" + "|".join(CORP_SUFFIXES) + r")", re.IGNORECASE)
    BRACKETS_RE = re.compile(r"\([^)]*\)")
    # Keep letters, numbers, whitespace, &, apostrophes (straight + curly)
    PUNCT_RE = re.compile(r"[^\w\s&'’]")

    def __init__(
        self,
        model_name: str = "en_core_web_md",
        gemini_model: str = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash",
        chi_dict_path: str = os.getenv("CHI_DICT_PATH") or str(
            ROOT / "data" / "reference" / "chi_translation_dict_250626_124000.xlsx"
        ),
    ):
        Config.validate()
        self.model_name = model_name
        self.gemini_model = gemini_model
        self.chi_dict_path = chi_dict_path
        self._nlp = None
        self._initialise()
        self.chi_dict_df = self.load_chinese_dictionary()

    def _initialise(self):
        self.client = genai.Client(
            http_options=HttpOptions(api_version="v1"),
            vertexai=True,
            project=Config.GCLOUD_PROJECT,
            location="global",
        )

    def get_nlp(self):
        if self._nlp is None:
            self._nlp = spacy.load(self.model_name)
        return self._nlp

    @classmethod
    def remove_bracketed_content(cls, s: str) -> str:
        return re.sub(r"\s+", " ", cls.BRACKETS_RE.sub(" ", s)).strip()

    def remove_gpe_tokens(self, text: str) -> Tuple[str, List[str]]:
        """Strip geo-political entity tokens; used only for abbreviation-routing decisions."""
        doc = self.get_nlp()(text)
        kept, removed = [], []
        for tok in doc:
            if tok.ent_type_ == "GPE":
                removed.append(tok.text)
            else:
                kept.append(tok.text)
        return re.sub(r"\s+", " ", " ".join(kept)).strip(), removed

    @staticmethod
    def is_abbreviation(name: str) -> bool:
        s = name.strip()
        if not s:
            return False
        tokens = s.split()
        if len(tokens) > 2:
            return False
        letters = [c for c in s if c.isalpha()]
        return letters and sum(c.isupper() for c in letters) / len(letters) >= 0.6

    def pre_standardise_name(self, raw_name: str) -> Tuple[str, Dict]:
        """Light clean used only to decide full-name vs abbreviation routing."""
        trace = {"original": raw_name}

        s = self.remove_bracketed_content(raw_name)
        trace["no_brackets"] = s

        s, gpe = self.remove_gpe_tokens(s)
        trace["no_gpe"] = s
        trace["gpe_tokens_removed"] = gpe

        s = self.PUNCT_RE.sub(" ", s)
        s = re.sub(r"\s+", " ", s).strip()
        trace["no_punct"] = s

        s = self.CORP_SUFFIX_RE.sub("", s)
        s = re.sub(r"\s+", " ", s).strip()
        trace["no_suffixes"] = s
        trace["pre_clean"] = s
        return s, trace

    def standardise_full_name(self, raw_name: str) -> Tuple[str, Dict]:
        trace = {"original": raw_name}

        s = self.remove_bracketed_content(raw_name)
        trace["no_brackets"] = s

        s = s.lower()
        trace["lowercase"] = s

        s = self.PUNCT_RE.sub(" ", s)
        s = re.sub(r"\s+", " ", s).strip()
        trace["no_punct"] = s

        s = self.CORP_SUFFIX_RE.sub("", s)
        s = re.sub(r"\s+", " ", s).strip()
        trace["no_suffixes"] = s

        canonical = s.strip()
        pretty = canonical.title() if canonical else raw_name.strip()
        trace["canonical_raw"] = canonical
        trace["canonical_pretty"] = pretty
        return pretty, trace

    @staticmethod
    def _parse_canonical_response(text: str) -> Tuple[Optional[str], List[str]]:
        canonical = None
        evidence: List[str] = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("CANONICAL_NAME:"):
                canonical = line.split("CANONICAL_NAME:", 1)[1].strip()
            elif line.startswith("- "):
                evidence.append(line[2:].strip())
        return canonical, evidence

    def _gemini_grounded_config(self) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0,
            max_output_tokens=800,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
            labels=LABELS,
        )

    def _resolve_canonical_with_gemini(self, abbr: str, topic: str) -> tuple[str, dict]:
        """Expand an abbreviation via Gemini + Google Search grounding."""
        trace = {"abbr": abbr, "topic": topic, "resolved_via": "gemini_google_search_grounding"}

        prompt = f"""
    Abbreviation mention: {abbr}
    Topic: {topic}

    You are finding out the answer to the question: 'What does {abbr} stand for?'. You should determine the canonical full organisation name that the abbreviation refers to. 
    Canonical name refers to the most basic form of the name, it can also be viewed as the shortest possible version of the expanded name. Canonical names should not be abbreviations. 
    An example would be: 
    abbr = 'MOH', topic = 'medicine'
    Canonical Name = 'Ministry of Health', instead of other options like 'Ministry of Health Singapore'. 
    You should not output 'MOH Singapore'. 
    If you do not find any expanded name, or if you are unsure or ambiguous, you can output "Unknown". 
    You should use evidence from Google Search grounding. Do not fabricate.
    Ignore portals/departments (e.g., Careers, Login, Support).

    You should decide on the predicted canonical name based on the Singapore context. 

    Return in the following format:
    CANONICAL_NAME: <single organisation name>
    EVIDENCE:
    - "<short quote or paraphrase from a search result>" (Source: <site or page title>)
    - "<short quote or paraphrase from a search result>" (Source: <site or page title>)
    EXPLANATION:
    <Short explanation of how you ended up with the final canonical name, given the evidence stated above> 

    """.strip()

        resp = self.client.models.generate_content(
            model=self.gemini_model,
            contents=prompt,
            config=self._gemini_grounded_config(),
        )
        text = resp.text or ""
        trace["raw_response"] = text
        trace["grounding_metadata"] = getattr(resp.candidates[0], "grounding_metadata", None)

        canonical, evidence = self._parse_canonical_response(text)
        trace["parsed_canonical_name"] = canonical
        trace["parsed_evidence"] = evidence
        if not canonical:
            canonical = abbr
        return canonical, trace

    def standardise_abbreviation(self, raw_name: str, topic: Optional[str]) -> Tuple[str, Dict]:
        topic = (topic or "").strip()
        trace: Dict = {"raw_name": raw_name, "topic": topic}

        try:
            canonical_raw, gem_trace = self._resolve_canonical_with_gemini(raw_name, topic)
            trace["gemini_trace"] = gem_trace
            trace["resolved_via"] = "gemini_google_search_grounding"

            if not canonical_raw or canonical_raw.strip().lower() == "unknown":
                canonical = raw_name.title()
                trace["resolved_via"] = "gemini_unknown_fallback"
                trace["canonical"] = canonical
                return canonical, trace

            clean_canonical, clean_trace = self.standardise_full_name(canonical_raw)
            trace["expanded_raw"] = canonical_raw
            trace["final_clean_trace"] = clean_trace
            trace["canonical"] = clean_canonical
            return clean_canonical, trace

        except Exception as e:
            canonical = raw_name.title()
            trace["resolved_via"] = "fallback_error"
            trace["error"] = str(e)
            trace["canonical"] = canonical
            return canonical, trace

    def contains_chinese(self, text: str) -> bool:
        return bool(re.findall(f"[{hanzi.characters}]", text))

    def standardise_chinese(self, raw_name: str, topic: Optional[str]) -> Tuple[str, Dict]:
        match = self.chi_dict_df[self.chi_dict_df["chi_name"] == raw_name]
        if not match.empty:
            eng_name = match.iloc[0]["eng_name"]
            logger.debug("Chinese dict exact match '%s' -> '%s'", raw_name, eng_name)
            return eng_name, {
                "resolved_via": "exact_match",
                "original": raw_name,
                "matched_eng_name": eng_name,
            }

        prompt = f"""
    Abbreviation mention: {raw_name}
    Topic: {topic}

    You are finding out the answer to the question: 'What does {raw_name} stand for?'. 

    You should determine the canonical full organisation name that the abbreviation refers to. 
    Canonical name refers to the most basic form of the name, it can also be viewed as the shortest possible version of the expanded name. Canonical names should not be abbreviations. 

    Also, find or extract the English name of the organisation where possible. If the organisation only has a Chinese name, you can output the Chinese name as the canonical name. Do not perform a simple translation of the Chinese name to English. The English name, if any, must be the official English name of the organisation.

    An example would be: 
    abbr = 'MOH', topic = 'medicine'
    Canonical Name = 'Ministry of Health', instead of other options like 'Ministry of Health Singapore'. 
    You should not output 'MOH Singapore'. 
    If you do not find any expanded name, or if you are unsure or ambiguous, you can output "Unknown". 
    You should use evidence from Google Search grounding. Do not fabricate.
    Ignore portals/departments (e.g., Careers, Login, Support).

    You should decide on the predicted canonical name based on the Singapore context. 

    Return in the following format:
    CANONICAL_NAME: <single organisation name>
    EVIDENCE:
    - "<short quote or paraphrase from a search result>" (Source: <site or page title>)
    - "<short quote or paraphrase from a search result>" (Source: <site or page title>)
    EXPLANATION:
    <Short explanation of how you ended up with the final canonical name, given the evidence stated above> 

    """.strip()

        trace = {
            "raw_name": raw_name,
            "topic": topic,
            "resolved_via": "gemini_google_search_grounding",
        }
        resp = self.client.models.generate_content(
            model=self.gemini_model,
            contents=prompt,
            config=self._gemini_grounded_config(),
        )
        text = resp.text or ""
        trace["raw_response"] = text
        trace["grounding_metadata"] = getattr(resp.candidates[0], "grounding_metadata", None)

        canonical, evidence = self._parse_canonical_response(text)
        trace["parsed_canonical_name"] = canonical
        trace["parsed_evidence"] = evidence
        if not canonical:
            canonical = raw_name
        return canonical, trace

    def load_chinese_dictionary(self):
        chi_dict_df = pd.read_excel(self.chi_dict_path)
        chi_dict_df["eng_name"] = chi_dict_df["eng_name"].str.strip()
        chi_dict_df["chi_name"] = chi_dict_df["chi_name"].str.strip()
        return chi_dict_df.drop_duplicates(subset=["chi_name"])

    def standardise(self, raw_name: str, topic: Optional[str] = None):
        raw_name = (raw_name or "").strip()
        topic = (topic or "").strip()

        if not raw_name:
            return "", {"case": "empty", "trace": {}}

        if self.contains_chinese(raw_name):
            canon, chi_trace = self.standardise_chinese(raw_name, topic)
            canon, full_trace = self.standardise_full_name(canon)
            return canon, {
                "case": "chinese",
                "trace": {
                    "chi": {
                        "trace": chi_trace,
                        "resolved_via": chi_trace.get("resolved_via"),
                    },
                    "full": full_trace,
                },
            }

        pre, pre_trace = self.pre_standardise_name(raw_name)

        if self.is_abbreviation(pre):
            canon, abbr_trace = self.standardise_abbreviation(raw_name, topic)
            return canon, {
                "case": "abbreviation",
                "trace": {
                    "pre": pre_trace,
                    "abbr": abbr_trace,
                    "resolved_via": abbr_trace.get("resolved_via"),
                },
            }

        canon, full_trace = self.standardise_full_name(raw_name)
        return canon, {
            "case": "full_name",
            "trace": {
                "pre": pre_trace,
                "full": full_trace,
                "resolved_via": "case1_rules",
            },
        }
