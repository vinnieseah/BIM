import sys
from pathlib import Path
import logging
import time

logging.basicConfig(level=logging.INFO)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import json
import pandas as pd
from sklearn.metrics import precision_recall_fscore_support

from agents.standardisation_agent import StandardisationAgent
from agents.industry_classification_agent import IndustryClassificationAgent


def _dictionary_canonical_name(industry_agent, name: str | None) -> str | None:
    """Prefer dictionary True Sponsor Name casing when name maps to a dictionary entry."""
    if not name or not str(name).strip():
        return name
    resolved = industry_agent.resolve_dictionary_true_name(name=str(name).strip())
    return resolved or str(name).strip()


def _row_from_stage1(sponsor: str, s1: dict, topic: str, industry_agent) -> tuple[dict, dict]:
    """Build a classification row/trace from a Stage 1 dictionary hit + context rules."""
    match_type = s1["match_type"]
    if match_type == "Exact":
        base_source = "stage1_exact"
        final_confidence = 1.0
        proposed_similarity = 1.0
        reason = "stage1_exact"
    else:
        base_source = "stage1_partial"
        final_confidence = float(s1["score"]) / 100.0
        proposed_similarity = final_confidence
        reason = "stage1_partial"

    primary = industry_agent._snap_industry(
        s1.get("primary_industry") or s1["industry"],
        keep_if_unknown=True,
    )
    final_industry, context_trace = industry_agent.resolve_industry_with_context(
        sponsor_name=s1["matched_name"],
        topic=topic,
        sponsor_id=s1.get("sponsor_id"),
        fallback_industry=primary,
    )
    final_source = f"{base_source}_context" if context_trace.get("applied") else base_source

    s3_result = {
        "validation_score": None,
        "accept_existing": False,
        "final_industry": "",
        "final_confidence_score": 0.0,
        "rationale": "Stage 3 not run because Stage 1 match succeeded before standardisation.",
        "search_evidence": [],
        "taxonomy_quotes": [],
    }
    trace = {
        "stage1": s1,
        "stage2": {"skipped": True, "reason": reason},
        "stage3": {
            "skipped": True,
            "reason": reason,
            "result": s3_result,
        },
        "context_rules": context_trace,
        "proposed": {
            "true_sponsor_name": s1["matched_name"],
            "industry": primary,
            "source": base_source,
            "similarity": proposed_similarity,
        },
        "final": {
            "industry": final_industry,
            "confidence": final_confidence,
            "source": final_source,
        },
        "dictionary_first": True,
    }
    row = {
        "Sponsor Name": sponsor,
        "Proposed True Sponsor Name": s1["matched_name"],
        "Proposed Industry": primary,
        "Proposed Source": base_source,
        "Proposed Similarity": proposed_similarity,
        "Final Industry": final_industry,
        "Final Confidence": final_confidence,
        "Final Source": final_source,
        "Stage3 Validation Score ": None,
        "Stage3 Accept Existing": None,
        "Trace": json.dumps(trace, ensure_ascii=False, default=str),
    }
    return row, trace


def run_pipeline(df: pd.DataFrame, std_agent, industry_agent) -> pd.DataFrame:
    industries = []
    industry_confidences = []
    industry_sources = []
    canonical_names = []
    cases = []
    traces = []

    dict_first_hits = 0
    gemini_std_calls = 0
    prediction_cache_skips = 0

    for raw_name, topic in zip(
        df["Extracted Sponsor"].fillna(""),
        df["Topic"].fillna("")
    ):
        trace = {}
        raw_name = "" if raw_name is None else str(raw_name)
        topic = "" if topic is None else str(topic)

        if not raw_name.strip():
            logging.debug("Blank Extracted Sponsor kept for Resolve review (topic='%s')", topic)
            canonical_names.append("")
            cases.append("blank_sponsor")
            industries.append("")
            industry_confidences.append(0.0)
            industry_sources.append("blank_sponsor")
            traces.append(
                {
                    "standardisation": {"skipped": True, "reason": "blank_sponsor"},
                    "classification": {
                        "skipped": True,
                        "reason": "blank_sponsor",
                        "review_hint": "Resolve — missing sponsor name",
                    },
                }
            )
            continue

        # Dictionary-first: exact match only; raw must be True Name or Alias.
        s1_raw = industry_agent.stage1_string_match(raw_name, allow_fuzzy=False)
        if s1_raw["match_type"] == "Exact":
            ok, reason = industry_agent.validate_stage1_exact_match(raw_name, s1_raw)
            if not ok:
                logging.debug(
                    "Rejected false Stage-1 exact for '%s' -> '%s': %s",
                    raw_name,
                    s1_raw.get("matched_name"),
                    reason,
                )
                s1_raw = {
                    "match_type": "No Match",
                    "matched_name": "",
                    "industry": "",
                    "score": float("nan"),
                    "validation_failed": True,
                    "validation_reason": reason,
                    "trace": s1_raw.get("trace") or {},
                }

        if s1_raw["match_type"] == "Exact":
            dict_first_hits += 1
            canonical = s1_raw["matched_name"]
            std_info = {
                "case": "dictionary_hit",
                "trace": {
                    "resolved_via": "dictionary_before_standardisation",
                    "stage1": s1_raw,
                },
            }
            logging.debug(
                "Dictionary hit for '%s' -> '%s' (%s); skipping Gemini standardisation",
                raw_name,
                canonical,
                s1_raw["match_type"],
            )
            canonical_names.append(canonical)
            cases.append(std_info["case"])
            trace["standardisation"] = std_info

            row, cls_trace = _row_from_stage1(raw_name, s1_raw, topic, industry_agent)
            if industry_agent.cache is not None:
                industry_agent.cache.set_prediction(raw_name, topic, row, cls_trace)
                industry_agent.cache.set_prediction(canonical, topic, row, cls_trace)

            industries.append(row.get("Final Industry"))
            industry_confidences.append(row.get("Final Confidence"))
            industry_sources.append(row.get("Final Source"))
            trace["classification"] = cls_trace
            traces.append(trace)
            continue

        # Reuse cached prediction when dictionary did not hit.
        if industry_agent.cache is not None:
            cached = industry_agent.cache.get_prediction(raw_name, topic)
            if cached is not None:
                row, cls_trace = cached
                row = dict(row)
                src = str(row.get("Final Source") or "")
                # Reject stale fuzzy / invalid exact cache entries
                reject_cache = False
                if src.startswith("stage1_partial"):
                    reject_cache = True
                elif src.startswith("stage1_exact"):
                    s1_check = industry_agent.stage1_string_match(
                        raw_name, allow_fuzzy=False
                    )
                    ok, _ = industry_agent.validate_stage1_exact_match(
                        raw_name, s1_check
                    ) if s1_check.get("match_type") == "Exact" else (False, "")
                    if not ok:
                        reject_cache = True
                if reject_cache:
                    logging.info(
                        "Ignoring stale cache for '%s' (source=%s); reclassifying",
                        raw_name,
                        src,
                    )
                    cached = None

            if cached is not None:
                prediction_cache_skips += 1
                row, cls_trace = cached
                row = dict(row)
                row["Trace"] = json.dumps(cls_trace, ensure_ascii=False, default=str)
                canonical = _dictionary_canonical_name(
                    industry_agent,
                    row.get("Proposed True Sponsor Name")
                    or row.get("Sponsor Name")
                    or raw_name,
                )
                logging.debug(
                    "Prediction cache hit for '%s' (topic='%s'); skipping Gemini std+classify",
                    raw_name,
                    topic,
                )
                canonical_names.append(canonical)
                cases.append("prediction_cache")
                trace["standardisation"] = {
                    "case": "prediction_cache",
                    "trace": {"resolved_via": "prediction_cache", "skipped": True},
                }
                industries.append(
                    industry_agent._snap_industry(row.get("Final Industry"))
                )
                industry_confidences.append(row.get("Final Confidence"))
                industry_sources.append(row.get("Final Source"))
                trace["classification"] = cls_trace
                traces.append(trace)
                continue

        logging.debug("Standardising: '%s' (Topic: '%s')", raw_name, topic)
        try:
            gemini_std_calls += 1
            canonical, std_info = std_agent.standardise(raw_name, topic)
            canonical = _dictionary_canonical_name(industry_agent, canonical)

            canonical_names.append(canonical)
            cases.append(std_info.get("case"))

            trace["standardisation"] = std_info

        except Exception as e:
            logging.error("Standardisation error for '%s': %s", raw_name, e)
            canonical = None
            canonical_names.append(None)
            cases.append(None)

            trace["standardisation"] = {
                "status": "error",
                "input_name": raw_name,
                "topic": topic,
                "error_message": str(e)
            }

        logging.debug(
            "Classifying industry for: '%s' (Canonical: '%s')",
            raw_name,
            canonical,
        )
        try:
            classify_input = canonical if canonical else raw_name
            row, cls_trace = industry_agent.classify(classify_input, topic)

            proposed = str(row.get("Proposed True Sponsor Name") or "").strip()
            if proposed:
                canonical_names[-1] = _dictionary_canonical_name(
                    industry_agent, proposed
                )
            elif canonical_names[-1]:
                canonical_names[-1] = _dictionary_canonical_name(
                    industry_agent, canonical_names[-1]
                )

            industries.append(row.get("Final Industry"))
            industry_confidences.append(row.get("Final Confidence"))
            industry_sources.append(row.get("Final Source"))

            trace["classification"] = cls_trace

            if industry_agent.cache is not None:
                industry_agent.cache.set_prediction(raw_name, topic, row, cls_trace)
                if canonical and canonical != raw_name:
                    industry_agent.cache.set_prediction(canonical, topic, row, cls_trace)

        except Exception as e:
            logging.error("Classification error for '%s': %s", raw_name, e)
            industries.append(None)
            industry_confidences.append(None)
            industry_sources.append(None)

            trace["classification"] = {
                "status": "error",
                "input_name": canonical if canonical else raw_name,
                "error_message": str(e)
            }

        traces.append(trace)

    logging.info(
        "Pipeline routing: dictionary_first_hits=%d, prediction_cache_skips=%d, standardisation_calls=%d",
        dict_first_hits,
        prediction_cache_skips,
        gemini_std_calls,
    )
    if industry_agent.cache is not None:
        industry_agent.cache.save()
        logging.info(industry_agent.cache.summary())

    df = df.copy()
    df["Canonical Name"] = canonical_names
    df["Std Case"] = cases
    df["Predicted Industry"] = industries
    df["Industry Confidence"] = industry_confidences
    df["Industry Source"] = industry_sources

    df["Trace"] = [
        json.dumps(t, ensure_ascii=False, default=str) if not isinstance(t, str) else t
        for t in traces
    ]

    return df


def calculate_metrics(df: pd.DataFrame,
                      actual_col: str = "Extracted Industry",
                      pred_col: str = "Predicted Industry"):
    df = df.copy()

    df[pred_col] = df[pred_col].fillna("").astype(str).str.strip()

    actual = df[actual_col]
    normalised = actual.map(
        lambda v: pd.NA
        if pd.isna(v) or str(v).strip() == ""
        else str(v).strip()
    )
    df[actual_col] = normalised

    df["is_correct"] = None
    mask = df[actual_col].notna()
    df.loc[mask, "is_correct"] = df.loc[mask, actual_col] == df.loc[mask, pred_col]

    eval_df = df[mask].copy()

    correct_predictions = int(eval_df["is_correct"].sum()) if len(eval_df) else 0
    total_predictions = len(eval_df)
    overall_accuracy = correct_predictions / total_predictions if total_predictions > 0 else 0

    overall_metrics_df = pd.DataFrame({
        "Metric": ["Correct Predictions", "Total Predictions", "Overall Accuracy"],
        "Value": [correct_predictions, total_predictions, f"{overall_accuracy:.2%}"]
    })

    if total_predictions == 0:
        industry_metrics_df = pd.DataFrame(
            columns=["Industry", "Precision", "Recall", "F1 Score", "Support", "Correct", "Accuracy"]
        )
        incorrect_df = eval_df.copy()
        return df, overall_metrics_df, industry_metrics_df, incorrect_df, overall_accuracy

    labels = sorted(eval_df[actual_col].astype(str).unique())

    precision, recall, f1, support = precision_recall_fscore_support(
        eval_df[actual_col],
        eval_df[pred_col],
        labels=labels,
        zero_division=0
    )

    industry_metrics_df = pd.DataFrame({
        "Industry": labels,
        "Precision": precision,
        "Recall": recall,
        "F1 Score": f1,
        "Support": support
    })

    per_industry_acc = (
        eval_df.assign(_ok=eval_df["is_correct"].astype(bool).astype(int))
        .groupby(actual_col)["_ok"]
        .agg(Support="count", Correct="sum")
        .reset_index()
        .rename(columns={actual_col: "Industry"})
    )
    per_industry_acc["Accuracy"] = per_industry_acc["Correct"] / per_industry_acc["Support"]
    industry_metrics_df = industry_metrics_df.merge(
        per_industry_acc[["Industry", "Correct", "Accuracy"]],
        on="Industry",
        how="left",
    )

    incorrect_df = eval_df.loc[~eval_df["is_correct"].astype(bool)].copy()

    return df, overall_metrics_df, industry_metrics_df, incorrect_df, overall_accuracy


def _resolve_path(root: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else root / path


def _resolve_input_path(root: Path, cfg: dict, argv: list[str] | None = None) -> Path:
    """Resolve BIM input workbook (eval / override only).

    Priority:
    1. --input <path>
    2. config/pipeline_input.path (optional pointer file)
    3. PRELIM_DATA_PATH from dictionary.toml (BQ cache)
    """
    args = list(argv if argv is not None else sys.argv[1:])
    if "--input" in args:
        idx = args.index("--input")
        if idx + 1 >= len(args):
            raise SystemExit("Usage: python scripts/run_pipeline.py --input <workbook.xlsx>")
        candidate = Path(args[idx + 1])
        return candidate if candidate.is_absolute() else root / candidate

    pointer = root / "config" / "pipeline_input.path"
    if pointer.exists():
        rel = pointer.read_text(encoding="utf-8").strip()
        if rel:
            candidate = root / rel
            if candidate.exists():
                logging.info("Using active pipeline input from %s -> %s", pointer, candidate)
                return candidate
            logging.warning("pipeline_input.path points to missing file: %s", candidate)

    return _resolve_path(root, cfg["PRELIM_DATA_PATH"])


def _load_articles_from_bigquery(root: Path, cfg: dict) -> pd.DataFrame:
    """Fetch sponsors rows and explode sponsors_raw into Prelim rows."""
    from agents.input_adapters import build_prelim_from_bigquery

    output = _resolve_path(root, cfg["PRELIM_DATA_PATH"])
    row_limit = int(cfg.get("BQ_ROW_LIMIT", 0) or 0)
    min_sponsors = int(cfg.get("BQ_MIN_SPONSORS", 0) or 0)
    return build_prelim_from_bigquery(
        project_id=cfg["BQ_PROJECT_ID"],
        dataset=cfg["BQ_DATASET"],
        table=cfg["BQ_SPONSORS_TABLE"],
        output_path=output,
        credentials_path=None,
        row_limit=row_limit if row_limit > 0 else None,
        min_sponsors=min_sponsors if min_sponsors > 1 else None,
    )


def main():
    import tomllib
    from agents.dictionary_manager import (
        RESULT_COLUMNS,
        REVIEW_CHECK,
        REVIEW_CRITICAL,
        build_review_row,
    )
    from agents.input_adapters import (
        build_industry_output_rows,
        fetch_dictionary_from_bigquery,
        upload_industry_output_to_bigquery,
        write_industry_output_local,
    )

    root = Path(__file__).resolve().parents[1]
    with open(root / "config" / "dictionary.toml", "rb") as f:
        cfg = tomllib.load(f)

    def p(key: str) -> Path:
        return _resolve_path(root, cfg[key])

    args = sys.argv[1:]
    dictionary_path = p("DICTIONARY_EXCEL_PATH")
    industry_output_path = p("INDUSTRY_OUTPUT_PATH")
    cache_path = p("CACHE_PATH")
    industry_defs = p("INDUSTRY_DEFINITIONS_PATH")

    industry_output_path.parent.mkdir(parents=True, exist_ok=True)

    logging.info(
        "Loading dictionary from BigQuery %s.%s.%s",
        cfg["BQ_PROJECT_ID"],
        cfg["BQ_DATASET"],
        cfg["BQ_DICTIONARY_TABLE"],
    )
    dictionary_df = fetch_dictionary_from_bigquery(
        project_id=cfg["BQ_PROJECT_ID"],
        dataset=cfg["BQ_DATASET"],
        table=cfg["BQ_DICTIONARY_TABLE"],
        credentials_path=None,
    )

    if "--input" in args or "--skip-prepare" in args:
        test_path = _resolve_input_path(root, cfg)
        logging.info("Pipeline input (local workbook): %s", test_path)
        articles = pd.read_excel(test_path, sheet_name="Prelim Data")
    else:
        logging.info(
            "Pipeline input: BigQuery %s.%s.%s",
            cfg["BQ_PROJECT_ID"],
            cfg["BQ_DATASET"],
            cfg["BQ_SPONSORS_TABLE"],
        )
        articles = _load_articles_from_bigquery(root, cfg)

    std_agent = StandardisationAgent(chi_dict_path=p("CHI_DICT_PATH"))
    industry_agent = IndustryClassificationAgent(
        overall_db_path=dictionary_path,
        overall_db=dictionary_df,
        context_rules_path=dictionary_path,
        industry_definitions_path=industry_defs,
        dictionary_sheet_name=cfg["DICTIONARY_SHEET_NAME"],
        context_rules_sheet_name=cfg["CONTEXT_RULES_SHEET_NAME"],
        cache_path=cache_path,
        enable_cache=True,
        string_threshold=int(cfg["STRING_THRESHOLD"]),
        retrieval_threshold=float(cfg["RETRIEVAL_THRESHOLD"]),
        validation_threshold=float(cfg["VALIDATION_THRESHOLD"]),
        top_k=int(cfg["TOP_K"]),
    )
    if industry_agent.cache is not None:
        industry_agent.cache.sync_with_dictionary(dictionary_df=dictionary_df)

    t0 = time.perf_counter()
    pipeline_df = run_pipeline(articles, std_agent, industry_agent)
    elapsed = time.perf_counter() - t0

    pipeline_df, _, industry_metrics_df, _, overall_accuracy = calculate_metrics(
        pipeline_df
    )

    review_rows = [
        build_review_row(
            industry_agent,
            articles.iloc[i].to_dict(),
            pipeline_df.iloc[i].to_dict(),
            context_audit_rate=float(cfg["CONTEXT_AUDIT_RATE"]),
        )
        for i in range(len(articles))
    ]
    clean_rows = [{k: r.get(k) for k in RESULT_COLUMNS} for r in review_rows]
    review_df = pd.DataFrame(clean_rows, columns=RESULT_COLUMNS)

    industry_df = build_industry_output_rows(
        articles, pipeline_df, review_rows, industry_agent=industry_agent
    )
    write_industry_output_local(industry_df, industry_output_path)
    skip_bq_upload = "--skip-bq-upload" in args
    if skip_bq_upload:
        logging.info("Skipping BigQuery upload (--skip-bq-upload)")
        bq_table = None
    else:
        bq_table = upload_industry_output_to_bigquery(
            industry_df,
            project_id=cfg["BQ_PROJECT_ID"],
            dataset=cfg["BQ_DATASET"],
            table=cfg["BQ_INDUSTRY_OUTPUT_TABLE"],
            credentials_path=None,
        )

    needs_review_n = sum(
        1
        for r in clean_rows
        if r.get("Review Flag") in (REVIEW_CHECK, REVIEW_CRITICAL)
    )
    flag_counts = review_df["Review Flag"].value_counts().to_dict()
    cat_counts = (
        review_df.loc[review_df["Review Flag"] == REVIEW_CHECK, "Review Reason Category"]
        .value_counts()
        .to_dict()
        if "Review Reason Category" in review_df.columns
        else {}
    )
    print("industry_output (local):", industry_output_path)
    print("industry_output rows:", len(industry_df))
    if bq_table:
        print("industry_output (BigQuery):", bq_table)
    print(
        f"Needs review (Check/Resolve): {needs_review_n} "
        f"(skipped {len(clean_rows) - needs_review_n} No Review)"
    )
    print(f"Overall Accuracy: {overall_accuracy:.2%}")
    print(f"Elapsed seconds: {elapsed:.1f}")
    print("Review flags (all rows):", flag_counts)
    print("Check categories:", cat_counts)
    print("\n=== Per-Industry Accuracy ===")
    print(
        industry_metrics_df[
            ["Industry", "Accuracy", "Correct", "Support", "Precision", "Recall", "F1 Score"]
        ].to_string(index=False)
    )


if __name__ == "__main__":
    main()

