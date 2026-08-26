"""Disk-backed cache for sponsor profiles and classification predictions."""
from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)


def make_cache_key(sponsor: str, topic: str = "") -> str:
    return f"{(sponsor or '').strip().lower()}||{(topic or '').strip().lower()}"


def fingerprint_file(path: Path) -> str:
    """Content hash so any dictionary / context-rule edit invalidates predictions."""
    path = Path(path)
    if not path.exists():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint_dataframe(df: "pd.DataFrame") -> str:
    """Content hash of a dictionary DataFrame for cache invalidation."""
    import pandas as pd

    if df is None or not isinstance(df, pd.DataFrame):
        return ""
    h = hashlib.sha256()
    h.update(df.to_csv(index=False).encode("utf-8"))
    return h.hexdigest()


class PipelineCache:
    """In-memory + JSON disk cache for profiles and predictions."""

    def __init__(self, cache_path: Path):
        self.cache_path = Path(cache_path)
        self.profiles: Dict[str, Dict[str, Any]] = {}
        self.predictions: Dict[str, Dict[str, Any]] = {}
        self.dictionary_fingerprint: str = ""
        self.hits = {"profile": 0, "prediction": 0}
        self.misses = {"profile": 0, "prediction": 0}
        self._load()

    def _load(self) -> None:
        if not self.cache_path.exists():
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            self.profiles = data.get("profiles", {}) or {}
            self.predictions = data.get("predictions", {}) or {}
            self.dictionary_fingerprint = data.get("dictionary_fingerprint", "") or ""
            logger.debug(
                "Loaded pipeline cache from %s (%d profiles, %d predictions)",
                self.cache_path,
                len(self.profiles),
                len(self.predictions),
            )
        except Exception as e:
            logger.warning("Failed to load pipeline cache %s: %s", self.cache_path, e)

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "dictionary_fingerprint": self.dictionary_fingerprint,
            "profiles": self.profiles,
            "predictions": self.predictions,
        }
        text = json.dumps(payload, ensure_ascii=False, default=str)
        tmp_path = self.cache_path.with_suffix(self.cache_path.suffix + ".tmp")
        # Retry: OneDrive can briefly lock the JSON file
        last_err: Exception | None = None
        for attempt in range(5):
            try:
                tmp_path.write_text(text, encoding="utf-8")
                tmp_path.replace(self.cache_path)
                return
            except PermissionError as e:
                last_err = e
                time.sleep(0.4 * (attempt + 1))
            except Exception as e:
                last_err = e
                break
        logger.warning("Failed to save pipeline cache %s: %s", self.cache_path, last_err)

    def sync_with_dictionary(
        self,
        dictionary_path: Path | None = None,
        dictionary_df=None,
    ) -> bool:
        """Invalidate predictions when the dictionary fingerprint changes."""
        if dictionary_df is not None:
            current = fingerprint_dataframe(dictionary_df)
        elif dictionary_path is not None:
            current = fingerprint_file(Path(dictionary_path))
        else:
            logger.warning("Dictionary sync skipped: no path or DataFrame provided")
            return False

        if not current:
            logger.warning("Dictionary fingerprint empty; cache sync skipped")
            return False

        if self.dictionary_fingerprint and self.dictionary_fingerprint == current:
            logger.debug(
                "Dictionary unchanged (%s…); reusing %d predictions",
                current[:12],
                len(self.predictions),
            )
            return False

        # First bind: keep existing predictions and record the hash.
        if not self.dictionary_fingerprint:
            self.dictionary_fingerprint = current
            self.save()
            logger.debug(
                "Bound dictionary fingerprint %s…; keeping %d existing predictions",
                current[:12],
                len(self.predictions),
            )
            return False

        n_pred = len(self.predictions)
        self.predictions = {}
        self.dictionary_fingerprint = current
        self.save()
        logger.info(
            "Dictionary changed — cleared %d predictions (kept %d profiles). "
            "New fingerprint=%s…",
            n_pred,
            len(self.profiles),
            current[:12],
        )
        return True

    def get_profile(self, sponsor: str, topic: str) -> Optional[Tuple[dict, dict]]:
        key = make_cache_key(sponsor, topic)
        entry = self.profiles.get(key)
        if not entry or "profile" not in entry:
            self.misses["profile"] += 1
            return None
        self.hits["profile"] += 1
        trace = dict(entry.get("trace") or {})
        trace["cache_hit"] = True
        return entry["profile"], trace

    def set_profile(
        self, sponsor: str, topic: str, profile: dict, trace: Optional[dict] = None
    ) -> None:
        key = make_cache_key(sponsor, topic)
        self.profiles[key] = {
            "profile": profile,
            "trace": {"resolved_via": "cache_store", **(trace or {})},
        }

    def get_prediction(self, sponsor: str, topic: str) -> Optional[Tuple[dict, dict]]:
        key = make_cache_key(sponsor, topic)
        entry = self.predictions.get(key)
        if not entry or "row" not in entry:
            self.misses["prediction"] += 1
            return None
        self.hits["prediction"] += 1
        row = dict(entry["row"])
        trace = dict(entry.get("trace") or {})
        trace["prediction_cache_hit"] = True
        return row, trace

    def set_prediction(self, sponsor: str, topic: str, row: dict, trace: dict) -> None:
        key = make_cache_key(sponsor, topic)
        row_to_store = {k: v for k, v in row.items() if k != "Trace"}
        self.predictions[key] = {
            "row": row_to_store,
            "trace": {
                "final": (trace or {}).get("final"),
                "proposed": (trace or {}).get("proposed"),
                "stage1_match_type": ((trace or {}).get("stage1") or {}).get("match_type"),
                "context_rules": (trace or {}).get("context_rules"),
            },
        }

    def summary(self) -> str:
        return (
            f"cache hits/misses profiles={self.hits['profile']}/{self.misses['profile']}, "
            f"predictions={self.hits['prediction']}/{self.misses['prediction']}; "
            f"stored profiles={len(self.profiles)}, predictions={len(self.predictions)}"
        )
