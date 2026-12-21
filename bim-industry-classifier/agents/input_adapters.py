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

    # Fallback to repo default key or Cloud Run / Compute ADC
    default_key = Path(__file__).resolve().parents[1] / "asiaone-generative-ai-546117a3fcb1.json"
    if default_key.exists():
        credentials = service_account.Credentials.from_service_account_file(
            str(default_key),
            scopes=["https://www.googleapis.com/auth/cloud-platform"],
        )
        return bigquery.Client(project=project_id, credentials=credentials)
    return bigquery.Client(project=project_id)


def _job_to_dataframe(job) -> pd.DataFrame:
    """Converts a BigQuery QueryJob result to DataFrame without hard-failing if db-dtypes is absent."""
    try:
        return job.result().to_dataframe(create_bqstorage_client=False)
    except Exception:
        rows = [dict(r.items()) for r in job.result()]
        return pd.DataFrame(rows)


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
    raw = _job_to_dataframe(job)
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
) -> pd.DataFrame:
    """Load rows from BigQuery branded_content.sponsors."""
    client = _bq_client(project_id=project_id, credentials_path=credentials_path)
    table_id = f"`{project_id}.{dataset}.{table}`"
    where_clause = ""
    if min_sponsors is not None and int(min_sponsors) > 1:
        where_clause = (
            f"\nWHERE ARRAY_LENGTH(sponsors_raw) >= {int(min_sponsors)}"
        )
    limit_clause = ""
    if row_limit is not None and int(row_limit) > 0:
        limit_clause = f"\nLIMIT {int(row_limit)}"
    query = f"""
        SELECT
          record_id,
          source_platform,
          content_type,
          publisher,
          content_url,
          title,
          content_text,
          published_at,
          sponsors_raw
        FROM {table_id}{where_clause}{limit_clause}
    """
    extras = []
    if where_clause:
        extras.append(f"ARRAY_LENGTH(sponsors_raw) >= {int(min_sponsors)}")
    if limit_clause:
        extras.append(f"LIMIT {int(row_limit)}")
    logger.info(
        "Querying BigQuery %s.%s.%s%s ...",
        project_id,
        dataset,
        table,
        f" ({', '.join(extras)})" if extras else "",
    )
    job = client.query(query)
    df = _job_to_dataframe(job)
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
) -> pd.DataFrame:
    """Fetch BQ → Prelim DataFrame; optionally write local Excel cache."""
    raw = fetch_content_items(
        project_id=project_id,
        dataset=dataset,
        table=table,
        credentials_path=credentials_path,
        row_limit=row_limit,
        min_sponsors=min_sponsors,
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
        try:
            conf_f = float(conf) if conf is not None and str(conf).strip() != "" else None
        except (TypeError, ValueError):
            conf_f = None

        resolved = str(rev.get("Sponsor ID") or "").strip() or None
        normalized = (
            str(rev.get("Canonical Sponsor") or pipe.get("Canonical Name") or "").strip()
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
                or pipe.get("Predicted Industry")
                or ""
            ).strip()
            or None
        )
        if industry_agent is not None and final_industry:
            snapped = industry_agent._snap_industry(final_industry)
            final_industry = snapped or None
        review_flag = str(rev.get("Review Flag") or "").strip() or None
        method = (
            str(pipe.get("Industry Source") or rev.get("_prediction_source") or "").strip()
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
    table: str,
    credentials_path: str | Path | None = None,
) -> str:
    """Append rows to branded_content.industry_output."""
    from google.cloud import bigquery

    if industry_df.empty:
        logger.warning("No industry_output rows to upload")
        return f"{project_id}.{dataset}.{table}"

    client = _bq_client(project_id=project_id, credentials_path=credentials_path)
    table_id = f"{project_id}.{dataset}.{table}"

    upload_df = industry_df[INDUSTRY_OUTPUT_COLUMNS].copy()
    upload_df["processed_at"] = pd.to_datetime(upload_df["processed_at"], utc=True)

    job_config = bigquery.LoadJobConfig(
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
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
    logger.info("Uploading %d rows to BigQuery %s ...", len(upload_df), table_id)
    job = client.load_table_from_dataframe(upload_df, table_id, job_config=job_config)
    job.result()
    logger.info("Upload complete: %s (%d rows appended)", table_id, len(upload_df))
    return table_id
