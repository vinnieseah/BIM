"""Normalize BigQuery branded_content.sponsors → Prelim; emit industry_output rows."""
from __future__ import annotations

import ast
import html
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

PRELIM_COLUMNS = [
    "Record ID",
    "Sponsor Index",
    "Extracted Sponsor",
    "Topic",
    "URL",
    "Publisher",
    "Publication Month",
    "Publication Year",
    "Publication Date",
    "Publication Time",
    "Source Channel",
    "Content Type",
    "Extracted Industry",  # optional label; blank for production sources
]

INDUSTRY_OUTPUT_COLUMNS = [
    "output_id",
    "record_id",
    "resolved_sponsor_id",
    "normalized_sponsor",
    "final_industry",
    "confidence_score",
    "review_flag",
    "method",
    "processed_at",
]

_MONTH_NAMES = {
    1: "January",
    2: "February",
    3: "March",
    4: "April",
    5: "May",
    6: "June",
    7: "July",
    8: "August",
    9: "September",
    10: "October",
    11: "November",
    12: "December",
}


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    return str(value).strip() == ""


def _to_naive_utc(value: Any) -> Any:
    """Excel / openpyxl reject tz-aware datetimes."""
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _clean_text(value: Any) -> str:
    if _blank(value):
        return ""
    text = html.unescape(str(value))
    text = text.replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _parse_dt(value: Any) -> tuple[str, str, str, str]:
    """Return (month_name, year, date ISO, time HH:MM:SS) from a datetime-ish value."""
    if _blank(value):
        return "", "", "", ""
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return "", "", "", ""
    if getattr(dt, "tzinfo", None) is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return (
        _MONTH_NAMES.get(dt.month, str(dt.month)),
        str(dt.year),
        dt.date().isoformat(),
        dt.strftime("%H:%M:%S"),
    )


def parse_sponsors_raw(value: Any) -> list[str]:
    """Parse sponsors_raw: BQ ARRAY<STRING>, list, or legacy list-repr string."""
    if value is None:
        return []
    if isinstance(value, float) and pd.isna(value):
        return []
    if isinstance(value, (list, tuple)):
        return [_clean_text(x) for x in value if _clean_text(x)]
    if hasattr(value, "tolist") and not isinstance(value, (str, bytes)):
        try:
            as_list = value.tolist()
        except (TypeError, ValueError):
            as_list = None
        if isinstance(as_list, list):
            return [_clean_text(x) for x in as_list if _clean_text(x)]
    text = str(value).strip()
    if not text:
        return []
    try:
        parsed = ast.literal_eval(text)
    except (SyntaxError, ValueError):
        cleaned = _clean_text(text)
        return [cleaned] if cleaned else []
    if isinstance(parsed, str):
        cleaned = _clean_text(parsed)
        return [cleaned] if cleaned else []
    if isinstance(parsed, (list, tuple)):
        return [_clean_text(x) for x in parsed if _clean_text(x)]
    logger.warning("Unexpected sponsors_raw type: %r", type(parsed).__name__)
    return []


def _topic_from_row(title: Any, content_text: Any) -> str:
    """Prefer title, else body/content text."""
    return _clean_text(title) or _clean_text(content_text)


def _bq_client(*, project_id: str, credentials_path: str | Path | None = None):
    from google.cloud import bigquery
    from google.oauth2 import service_account
    import google.auth

    creds_path = credentials_path or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if creds_path:
        creds_path = Path(creds_path)
        if not creds_path.is_absolute():
            root = Path(__file__).resolve().parents[1]
            candidate = root / creds_path
            if candidate.exists():
                creds_path = candidate
        if creds_path.exists():
            credentials = service_account.Credentials.from_service_account_file(
                str(creds_path),
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
            return bigquery.Client(project=project_id, credentials=credentials)
        else:
            os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)

    # Standard Application Default Credentials (ADC) for Cloud Run / GCP runtime
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return bigquery.Client(project=project_id, credentials=credentials)


# BQ dictionary columns → Stage-1 Excel-style names
_BQ_DICTIONARY_COLUMN_MAP = {
    "sponsor_id": "Sponsor ID",
    "true_name": "True Sponsor Name",
    "aliases": "Aliases",
    "primary_industry": "Primary Industry",
    "combined_name_pool": "Combined Name Pool",
    "subsumed_under_id": "Subsumed Under ID",
}


def _pipe_join_name_field(value: Any) -> str | None:
    """Normalize BQ STRING or ARRAY aliases/name-pool into pipe-delimited text."""
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    # ARRAY / list / numpy array from BigQuery
    if isinstance(value, (list, tuple)):
        parts = [_clean_text(x) for x in value if _clean_text(x)]
        return " | ".join(parts) if parts else None
    if hasattr(value, "tolist") and not isinstance(value, (str, bytes)):
        try:
            as_list = value.tolist()
        except (TypeError, ValueError):
            as_list = None
        if isinstance(as_list, list):
            parts = [_clean_text(x) for x in as_list if _clean_text(x)]
            return " | ".join(parts) if parts else None
    text = _clean_text(value)
    return text or None


def normalize_bq_dictionary(df: pd.DataFrame) -> pd.DataFrame:
    """Map snake_case BQ dictionary columns to internal Excel-style names."""
    if df is None or df.empty:
        return pd.DataFrame(
            columns=[
                "Sponsor ID",
                "True Sponsor Name",
                "Aliases",
                "Primary Industry",
                "Industry",
                "Combined Name Pool",
                "Subsumed Under ID",
            ]
        )

    out = df.copy()
    rename = {
        src: dst
        for src, dst in _BQ_DICTIONARY_COLUMN_MAP.items()
        if src in out.columns and dst not in out.columns
    }
    if rename:
        out = out.rename(columns=rename)

    if "True Sponsor Name" not in out.columns:
        raise KeyError(
            "Dictionary must contain true_name / 'True Sponsor Name'"
        )
    out["True Sponsor Name"] = (
        out["True Sponsor Name"].fillna("").astype(str).str.strip()
    )

    if "Primary Industry" in out.columns:
        out["Primary Industry"] = (
            out["Primary Industry"].fillna("").astype(str).str.strip()
        )
        out["Industry"] = out["Primary Industry"]
    elif "Industry" in out.columns:
        out["Industry"] = out["Industry"].fillna("").astype(str).str.strip()
        out["Primary Industry"] = out["Industry"]
    else:
        raise KeyError(
            "Dictionary must contain primary_industry / 'Primary Industry'"
        )

    for col in ("Aliases", "Combined Name Pool"):
        if col in out.columns:
            out[col] = out[col].map(_pipe_join_name_field)

    for col in ("Sponsor ID", "Subsumed Under ID"):
        if col in out.columns:
            out[col] = out[col].where(out[col].notna(), None)

    return out


def fetch_dictionary_from_bigquery(
    *,
    project_id: str,
    dataset: str,
    table: str,
    credentials_path: str | Path | None = None,
) -> pd.DataFrame:
    """Load sponsor master dictionary from BigQuery and normalize columns."""
    client = _bq_client(project_id=project_id, credentials_path=credentials_path)
    table_id = f"`{project_id}.{dataset}.{table}`"
    query = f"""
        SELECT
          sponsor_id,
          true_name,
          aliases,
          primary_industry,
          combined_name_pool,
          subsumed_under_id
        FROM {table_id}
    """
    logger.info("Querying BigQuery dictionary %s.%s.%s ...", project_id, dataset, table)
    job = client.query(query)
    raw = job.result().to_dataframe(create_bqstorage_client=False)
    logger.info("Fetched %d dictionary rows from BigQuery", len(raw))
    return normalize_bq_dictionary(raw)


def content_items_to_prelim(df: pd.DataFrame) -> pd.DataFrame:
    """
    Map BigQuery sponsors rows → one Prelim row per sponsor.

    Rows with empty sponsors_raw still produce one row with blank Extracted Sponsor
    (pipeline flags them Resolve).
    """
    rows: list[dict[str, Any]] = []
    empty_sponsor_rows = 0

    for _, raw in df.iterrows():
        sponsors = parse_sponsors_raw(raw.get("sponsors_raw"))
        if not sponsors:
            sponsors = [""]
            empty_sponsor_rows += 1

        record_id = _clean_text(raw.get("record_id"))
        topic = _topic_from_row(raw.get("title"), raw.get("content_text"))
        url = _clean_text(raw.get("content_url"))
        publisher = _clean_text(raw.get("publisher"))
        # source_platform is ARRAY<STRING> in BQ (also accepts legacy STRING)
        source_channel = _pipe_join_name_field(raw.get("source_platform")) or _clean_text(
            raw.get("content_type")
        )
        content_type = _clean_text(raw.get("content_type"))
        month, year, pub_date, pub_time = _parse_dt(raw.get("published_at"))

        for idx, sponsor in enumerate(sponsors):
            rows.append(
                {
                    "Record ID": record_id,
                    "Sponsor Index": idx,
                    "Extracted Sponsor": sponsor,
                    "Topic": topic,
                    "URL": url,
                    "Publisher": publisher,
                    "Publication Month": month,
                    "Publication Year": year,
                    "Publication Date": pub_date,
                    "Publication Time": pub_time,
                    "Source Channel": source_channel,
                    "Content Type": content_type,
                    "Extracted Industry": "",
                    "sponsors_raw": " | ".join(s for s in sponsors if s),
                    "title": _clean_text(raw.get("title")),
                    "published_at": _to_naive_utc(raw.get("published_at")),
                }
            )

    out = pd.DataFrame(rows)
    for col in PRELIM_COLUMNS:
        if col not in out.columns:
            out[col] = ""
    logger.info(
        "BQ adapter: %d sponsor rows from %d content items "
        "(%d with blank/missing sponsors — kept for Resolve flag)",
        len(out),
        len(df),
        empty_sponsor_rows,
    )
    return out


def fetch_content_items(
    *,
    project_id: str,
    dataset: str,
    table: str,
    credentials_path: str | Path | None = None,
    row_limit: int | None = None,
    min_sponsors: int | None = None,
    only_unclassified: bool = False,
    record_ids: list[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Load rows from BigQuery branded_content.sponsors with optional incremental/unclassified filter."""
    client = _bq_client(project_id=project_id, credentials_path=credentials_path)
    table_id = f"`{project_id}.{dataset}.{table}`"
    industry_output_table = f"`{project_id}.{dataset}.industry_output`"
    deleted_table = f"`{project_id}.{dataset}.deleted_records`"

    conditions: list[str] = []

    if only_unclassified:
        conditions.append(
            f"""NOT EXISTS (
                SELECT 1 FROM {industry_output_table} io
                WHERE io.record_id = s.record_id AND io.method LIKE 'human_review%'
            )"""
        )
        conditions.append(
            f"""NOT EXISTS (
                SELECT 1 FROM {deleted_table} d
                WHERE d.record_id = s.record_id
            )"""
        )
        conditions.append(
            f"""NOT EXISTS (
                SELECT 1 FROM {industry_output_table} io2
                WHERE io2.record_id = s.record_id
            )"""
        )
    else:
        # Exclude deleted tombstones
        conditions.append(
            f"""NOT EXISTS (
                SELECT 1 FROM {deleted_table} d
                WHERE d.record_id = s.record_id
            )"""
        )

    if record_ids:
        clean_ids = [f"'{str(r).strip()}'" for r in record_ids if str(r).strip()]
        if clean_ids:
            conditions.append(f"s.record_id IN ({', '.join(clean_ids)})")

    if start_date:
        conditions.append(f"DATE(s.published_at) >= DATE('{start_date}')")
    if end_date:
        conditions.append(f"DATE(s.published_at) <= DATE('{end_date}')")

    if min_sponsors is not None and int(min_sponsors) > 1:
        conditions.append(f"ARRAY_LENGTH(s.sponsors_raw) >= {int(min_sponsors)}")

    where_clause = ""
    if conditions:
        where_clause = "\nWHERE " + "\n  AND ".join(conditions)

    limit_clause = ""
    if row_limit is not None and int(row_limit) > 0:
        limit_clause = f"\nLIMIT {int(row_limit)}"

    query = f"""
        SELECT
          s.record_id,
          s.source_platform,
          s.content_type,
          s.publisher,
          s.content_url,
          s.title,
          s.content_text,
          s.published_at,
          s.sponsors_raw
        FROM {table_id} s{where_clause}{limit_clause}
    """
    logger.info(
        "Querying BigQuery %s.%s.%s (only_unclassified=%s, limit=%s) ...",
        project_id,
        dataset,
        table,
        only_unclassified,
        row_limit,
    )
    job = client.query(query)
    df = job.result().to_dataframe(create_bqstorage_client=False)
    logger.info("Fetched %d sponsors rows from BigQuery", len(df))
    return df


def build_prelim_from_bigquery(
    *,
    project_id: str,
    dataset: str,
    table: str,
    output_path: Path | str | None = None,
    credentials_path: str | Path | None = None,
    row_limit: int | None = None,
    min_sponsors: int | None = None,
    only_unclassified: bool = False,
    record_ids: list[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Fetch BQ → Prelim DataFrame; optionally write local Excel cache."""
    raw = fetch_content_items(
        project_id=project_id,
        dataset=dataset,
        table=table,
        credentials_path=credentials_path,
        row_limit=row_limit,
        min_sponsors=min_sponsors,
        only_unclassified=only_unclassified,
        record_ids=record_ids,
        start_date=start_date,
        end_date=end_date,
    )
    prelim = content_items_to_prelim(raw)

    if output_path is not None:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        export_cols = list(PRELIM_COLUMNS)
        for extra in ("sponsors_raw", "title", "published_at"):
            if extra in prelim.columns and extra not in export_cols:
                export_cols.append(extra)
        export_df = prelim[export_cols].copy()
        if "published_at" in export_df.columns:
            export_df["published_at"] = export_df["published_at"].map(_to_naive_utc)
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            export_df.to_excel(writer, sheet_name="Prelim Data", index=False)
        logger.info("Wrote %d Prelim Data rows -> %s", len(prelim), output_path)

    return prelim


def build_industry_output_rows(
    articles: pd.DataFrame,
    pipeline_df: pd.DataFrame,
    review_rows: list[dict],
    *,
    industry_agent=None,
    processed_at: datetime | None = None,
) -> pd.DataFrame:
    """Assemble rows matching branded_content.industry_output."""
    processed_at = processed_at or datetime.now(timezone.utc)
    if processed_at.tzinfo is None:
        processed_at = processed_at.replace(tzinfo=timezone.utc)

    rows = []
    n = min(len(articles), len(pipeline_df), len(review_rows))
    for i in range(n):
        art = articles.iloc[i].to_dict()
        pipe = pipeline_df.iloc[i].to_dict()
        rev = review_rows[i]

        record_id = str(art.get("Record ID") or "").strip()
        if not record_id:
            record_id = f"missing::{i}"

        conf = rev.get("Confidence")
        if conf is None or str(conf).strip() == "":
            conf = pipe.get("Final Confidence") or pipe.get("Industry Confidence")
        try:
            conf_f = float(conf) if conf is not None and str(conf).strip() != "" else None
        except (TypeError, ValueError):
            conf_f = None

        resolved = str(rev.get("Sponsor ID") or "").strip() or None
        normalized = (
            str(rev.get("Canonical Sponsor") or pipe.get("Canonical Name") or pipe.get("Sponsor Name") or "").strip()
            or None
        )
        if industry_agent is not None and normalized:
            dict_name = industry_agent.resolve_dictionary_true_name(
                sponsor_id=resolved,
                name=normalized,
            )
            if dict_name:
                normalized = dict_name
        final_industry = (
            str(
                rev.get("Predicted Industry")
                or pipe.get("Final Industry")
                or pipe.get("Predicted Industry")
                or ""
            ).strip()
        )
        if final_industry and final_industry.lower() in ("nan", "none", "null", "unclassified"):
            final_industry = None
        if industry_agent is not None and final_industry:
            snapped = industry_agent._snap_industry(final_industry, keep_if_unknown=False)
            final_industry = snapped or None
        review_flag = str(rev.get("Review Flag") or "").strip() or None
        method = (
            str(pipe.get("Final Source") or pipe.get("Industry Source") or rev.get("_prediction_source") or "").strip()
            or None
        )

        rows.append(
            {
                "output_id": str(uuid.uuid4()),
                "record_id": record_id,
                "resolved_sponsor_id": resolved,
                "normalized_sponsor": normalized,
                "final_industry": final_industry,
                "confidence_score": conf_f,
                "review_flag": review_flag,
                "method": method,
                "processed_at": processed_at,
            }
        )

    return pd.DataFrame(rows, columns=INDUSTRY_OUTPUT_COLUMNS)


def write_industry_output_local(
    industry_df: pd.DataFrame,
    output_path: Path | str,
) -> Path:
    """Write industry_output locally as CSV (same columns as BigQuery)."""
    output_path = Path(output_path)
    if output_path.suffix.lower() != ".csv":
        output_path = output_path.with_suffix(".csv")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    industry_df.to_csv(output_path, index=False, encoding="utf-8")
    logger.info(
        "Wrote industry_output locally: %s (%d rows)",
        output_path,
        len(industry_df),
    )
    return output_path


def upload_industry_output_to_bigquery(
    industry_df: pd.DataFrame,
    *,
    project_id: str,
    dataset: str,
    table: str = "industry_output",
    review_table: str = "dashboard_review",
    credentials_path: str | Path | None = None,
) -> str:
    """
    Merge rows into branded_content.industry_output and route review rows to dashboard_review.
    Enforces Record-Level Human Review Precedence:
    If any human review row (method LIKE 'human_review%') exists for a record_id,
    machine predictions will NOT overwrite or insert competing rows for that record_id.
    """
    from google.cloud import bigquery

    if industry_df.empty:
        logger.warning("No industry_output rows to upload")
        return f"{project_id}.{dataset}.{table}"

    client = _bq_client(project_id=project_id, credentials_path=credentials_path)
    target_table_id = f"`{project_id}.{dataset}.{table}`"
    review_table_id = f"`{project_id}.{dataset}.{review_table}`"

    upload_df = industry_df[INDUSTRY_OUTPUT_COLUMNS].copy()
    upload_df["processed_at"] = pd.to_datetime(upload_df["processed_at"], utc=True)

    # 1. Load into temporary staging table
    temp_table_name = f"_staging_industry_output_{uuid.uuid4().hex[:8]}"
    temp_table_id = f"{project_id}.{dataset}.{temp_table_name}"

    job_config = bigquery.LoadJobConfig(
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        schema=[
            bigquery.SchemaField("output_id", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("record_id", "STRING", mode="REQUIRED"),
            bigquery.SchemaField("resolved_sponsor_id", "STRING"),
            bigquery.SchemaField("normalized_sponsor", "STRING"),
            bigquery.SchemaField("final_industry", "STRING"),
            bigquery.SchemaField("confidence_score", "FLOAT"),
            bigquery.SchemaField("review_flag", "STRING"),
            bigquery.SchemaField("method", "STRING"),
            bigquery.SchemaField("processed_at", "TIMESTAMP", mode="REQUIRED"),
        ],
    )
    logger.info("Loading %d rows to staging table %s ...", len(upload_df), temp_table_id)
    load_job = client.load_table_from_dataframe(upload_df, temp_table_id, job_config=job_config)
    load_job.result()

    try:
        # 2. Merge into industry_output with record-level human precedence guard
        merge_query = f"""
            MERGE INTO {target_table_id} T
            USING (
              SELECT S.*
              FROM `{temp_table_id}` S
              WHERE NOT EXISTS (
                SELECT 1 FROM {target_table_id} existing
                WHERE existing.record_id = S.record_id AND existing.method LIKE 'human_review%'
              )
            ) S
            ON T.record_id = S.record_id AND IFNULL(T.normalized_sponsor, '') = IFNULL(S.normalized_sponsor, '')
            WHEN MATCHED AND (T.method IS NULL OR NOT T.method LIKE 'human_review%') THEN
              UPDATE SET
                resolved_sponsor_id = S.resolved_sponsor_id,
                final_industry = S.final_industry,
                confidence_score = S.confidence_score,
                review_flag = S.review_flag,
                method = S.method,
                processed_at = S.processed_at
            WHEN NOT MATCHED THEN
              INSERT (output_id, record_id, resolved_sponsor_id, normalized_sponsor, final_industry, confidence_score, review_flag, method, processed_at)
              VALUES (S.output_id, S.record_id, S.resolved_sponsor_id, S.normalized_sponsor, S.final_industry, S.confidence_score, S.review_flag, S.method, S.processed_at)
        """
        logger.info("Executing MERGE into %s ...", target_table_id)
        merge_job = client.query(merge_query)
        merge_job.result()
        logger.info("MERGE complete for %s (num_dml_affected_rows: %s)", target_table_id, merge_job.num_dml_affected_rows)

        # 3. Route review-needed records into dashboard_review
        review_merge_query = f"""
            MERGE INTO {review_table_id} T
            USING (
              SELECT 
                CONCAT(S.record_id, '|', IFNULL(T.normalized_sponsor, '')) AS review_item_key,
                S.record_id,
                S.publisher,
                S.content_url,
                S.title,
                S.content_text,
                S.published_at,
                DATE(S.published_at, 'Asia/Singapore') AS published_date,
                IFNULL(S.sponsors_raw, CAST([] AS ARRAY<STRING>)) AS sponsors_raw,
                ARRAY_TO_STRING(S.sponsors_raw, ', ') AS raw_sponsor,
                T.resolved_sponsor_id,
                T.normalized_sponsor,
                T.resolved_sponsor_id AS sponsor_key,
                T.final_industry,
                T.review_flag AS original_review_flag,
                T.review_flag AS current_review_flag,
                'Pending' AS human_review_status,
                T.confidence_score,
                T.method AS classification_method,
                CURRENT_TIMESTAMP() AS review_created_at,
                CURRENT_TIMESTAMP() AS created_at,
                CURRENT_TIMESTAMP() AS updated_at
              FROM `{temp_table_id}` T
              LEFT JOIN `{project_id}.{dataset}.sponsors` S ON T.record_id = S.record_id
              WHERE T.review_flag IN ('Resolve', 'Check', 'Needs Check')
            ) S
            ON T.record_id = S.record_id
            WHEN NOT MATCHED THEN
              INSERT (
                review_item_key, record_id, publisher, content_url, title, content_text,
                published_at, published_date, sponsors_raw, raw_sponsor, resolved_sponsor_id,
                normalized_sponsor, sponsor_key, final_industry, original_review_flag,
                current_review_flag, human_review_status, confidence_score,
                classification_method, review_created_at, created_at, updated_at
              )
              VALUES (
                S.review_item_key, S.record_id, S.publisher, S.content_url, S.title, S.content_text,
                S.published_at, S.published_date, S.sponsors_raw, S.raw_sponsor, S.resolved_sponsor_id,
                S.normalized_sponsor, S.sponsor_key, S.final_industry, S.original_review_flag,
                S.current_review_flag, S.human_review_status, S.confidence_score,
                S.classification_method, S.review_created_at, S.created_at, S.updated_at
              )
        """
        try:
            logger.info("Routing review items into %s ...", review_table_id)
            rev_job = client.query(review_merge_query)
            rev_job.result()
            logger.info("Review routing complete for %s (affected rows: %s)", review_table_id, rev_job.num_dml_affected_rows)
        except Exception as rev_err:
            logger.warning("Could not merge to review table %s: %s", review_table_id, rev_err)

    finally:
        # 4. Clean up staging table
        try:
            client.delete_table(temp_table_id, not_found_ok=True)
            logger.debug("Cleaned up staging table %s", temp_table_id)
        except Exception as del_err:
            logger.warning("Failed to delete staging table %s: %s", temp_table_id, del_err)

    return f"{project_id}.{dataset}.{table}"
