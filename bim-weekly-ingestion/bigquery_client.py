"""BigQuery client for fetching existing records, staging tables, and transactional MERGE operations."""

from __future__ import annotations

import shutil
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

import google.auth
import google.oauth2.credentials
from google.cloud import bigquery

from config import (
    AUDIT_LOG_SCHEMA_SPEC,
    DEFAULT_AUDIT_LOG_TABLE,
    DEFAULT_DATASET_ID,
    DEFAULT_META_TABLE,
    DEFAULT_PROJECT_ID,
    DEFAULT_RAW_DATASET_ID,
    DEFAULT_RAW_TELEGRAM_TABLE,
    DEFAULT_SPONSORS_TABLE,
    META_COLUMNS,
    META_SCHEMA_SPEC,
    RAW_TELEGRAM_SCHEMA_SPEC,
    SPONSORS_COLUMNS,
    SPONSORS_SCHEMA_SPEC,
    parse_timestamp,
)

# Enforced BIM V2.2 retention boundary: 2026-01-01 00:00:00 Asia/Singapore
INGESTION_CUTOFF_UTC = datetime(2025, 12, 31, 16, 0, 0, tzinfo=timezone.utc)


def _get_bigquery_credentials() -> Any:
    """Obtain BigQuery credentials with automatic fallback to gcloud CLI token if ADC is expired."""
    try:
        gcloud_cmd = shutil.which("gcloud") or r"C:\Users\VinnieSEAH(ASIAONE)\AppData\Local\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
        token = subprocess.check_output(
            [gcloud_cmd, "auth", "print-access-token"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        if token:
            return google.oauth2.credentials.Credentials(token)
    except Exception:
        pass

    try:
        creds, _ = google.auth.default()
        return creds
    except Exception:
        pass

    return None


class BQClient:
    """BigQuery database client."""

    def __init__(
        self,
        project_id: str = DEFAULT_PROJECT_ID,
        dataset_id: str = DEFAULT_DATASET_ID,
        raw_dataset_id: str = DEFAULT_RAW_DATASET_ID,
    ) -> None:
        self.project_id = project_id
        self.dataset_id = dataset_id
        self.raw_dataset_id = raw_dataset_id

        try:
            from google.cloud import bigquery
        except ImportError as exc:
            raise RuntimeError(
                "google-cloud-bigquery library is not installed. Run: pip install google-cloud-bigquery"
            ) from exc

        creds = _get_bigquery_credentials()
        self.client = bigquery.Client(project=project_id, credentials=creds)
        try:
            self.client_us = bigquery.Client(project=project_id, credentials=creds, location="US")
        except Exception:
            self.client_us = self.client
        self._bq_usage = {
            "query_count": 0,
            "bytes_processed": 0,
            "bytes_billed": 0,
            "cache_hits": 0,
            "query_duration_ms": 0.0,
        }

    def _run_tracked_query(self, query: str) -> Any:
        import time

        t0 = time.perf_counter()
        job = self.client.query(query)
        result = job.result()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self._bq_usage["query_count"] += 1
        self._bq_usage["bytes_processed"] += int(getattr(job, "total_bytes_processed", 0) or 0)
        self._bq_usage["bytes_billed"] += int(getattr(job, "total_bytes_billed", 0) or 0)
        if getattr(job, "cache_hit", False):
            self._bq_usage["cache_hits"] += 1
        self._bq_usage["query_duration_ms"] = round(self._bq_usage["query_duration_ms"] + elapsed_ms, 2)
        return job, result

    def get_bq_usage_stats(self) -> Dict[str, Any]:
        return dict(self._bq_usage)

    def fetch_existing_records_map(self, table_name: str) -> Dict[str, Dict[str, Any]]:
        """Fetch existing records keyed by record_id for statistics comparison."""
        if table_name in (DEFAULT_META_TABLE, "meta"):
            query = f"""
                SELECT record_id, meta_details.*
                FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}`
                WHERE meta_details IS NOT NULL AND deleted_at IS NULL
            """
        elif table_name in (DEFAULT_SPONSORS_TABLE, "sponsors"):
            query = f"""
                SELECT *
                FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}`
                WHERE deleted_at IS NULL
            """
        else:
            table_ref = f"`{self.project_id}.{self.dataset_id}.{table_name}`"
            query = f"SELECT * FROM {table_ref}"
        try:
            _, rows_iter = self._run_tracked_query(query)
            result_map = {}
            for row in rows_iter:
                dict_row = dict(row)
                result_map[dict_row["record_id"]] = dict_row
            return result_map
        except Exception as exc:
            print(f"Notice: Could not fetch existing records for {table_name}: {exc}")
            return {}

    def fetch_existing_raw_telegram_ids(self) -> Set[str]:
        """Fetch set of existing post_id values from raw_ingestion.telegram_posts."""
        table_ref = f"`{self.project_id}.{self.raw_dataset_id}.{DEFAULT_RAW_TELEGRAM_TABLE}`"
        query = f"SELECT post_id FROM {table_ref}"
        try:
            _, rows_iter = self._run_tracked_query(query)
            return {str(row["post_id"]) for row in rows_iter if row.get("post_id")}
        except Exception as exc:
            print(f"Notice: Could not fetch existing raw Telegram IDs from {table_ref}: {exc}")
            return set()

    def fetch_longest_active_meta_start(self, min_date: date | None = None) -> date | None:
        """Fetch earliest published_at date among currently active Meta ads in BigQuery."""
        ref_date = min_date.isoformat() if min_date else "2026-07-27"
        query = f"""
            SELECT MIN(s.published_at) AS longest_active_start
            FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}` s
            WHERE s.meta_details.is_active = TRUE
              AND s.published_at IS NOT NULL
              AND (s.published_end IS NULL OR DATE(s.published_end) >= '{ref_date}')
              AND s.deleted_at IS NULL
        """
        try:
            _, rows_iter = self._run_tracked_query(query)
            results = list(rows_iter)
            if results and results[0]["longest_active_start"] is not None:
                val = results[0]["longest_active_start"]
                if isinstance(val, datetime):
                    return val.date()
                if isinstance(val, date):
                    return val
                return date.fromisoformat(str(val)[:10])
        except Exception as exc:
            print(f"Warning: Could not query longest active Meta ad start date: {exc}")

        return None

    def verify_table_schema(
        self,
        table_name: str,
        expected_spec: Dict[str, tuple[str, str]],
        target_dataset_id: str | None = None,
    ) -> None:
        """Verify target table schema against expected schema spec."""
        ds_id = target_dataset_id or self.dataset_id
        table_id = f"{self.project_id}.{ds_id}.{table_name}"
        try:
            table = self.client.get_table(table_id)
        except Exception:
            print(f"Notice: Table {table_id} does not exist yet. It will be created on MERGE.")
            return

        actual = {
            field.name: (field.field_type.upper(), field.mode.upper())
            for field in table.schema
        }
        problems = []

        for field_name, expected in expected_spec.items():
            found = actual.get(field_name)
            if found is None:
                problems.append(f"missing field {field_name}")
            elif found != expected:
                problems.append(f"{field_name}: expected {expected}, found {found}")

        if problems:
            raise RuntimeError(
                f"BigQuery schema mismatch for {table_id}: " + "; ".join(problems)
            )

    def _make_schema(self, spec: Dict[str, tuple[str, str]]) -> list[Any]:
        meta_subfields = [
            bigquery.SchemaField("meta_ad_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("page_name", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("page_about", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("display_format", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("is_active", "BOOLEAN", mode="NULLABLE"),
            bigquery.SchemaField("publisher_platform", "STRING", mode="REPEATED"),
            bigquery.SchemaField("spend_json", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("reach_estimate_json", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("apify_dataset_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("apify_run_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("apify_task_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("apify_actor_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("loaded_at", "TIMESTAMP", mode="NULLABLE"),
            bigquery.SchemaField("source_raw_json", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("last_seen_active_at", "TIMESTAMP", mode="NULLABLE"),
            bigquery.SchemaField("inactive_detected_at", "TIMESTAMP", mode="NULLABLE"),
        ]
        related_content_subfields = [
            bigquery.SchemaField("related_record_id", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("related_url", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("platform", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("publisher", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("relationship_type", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("discovery_method", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("title", "STRING", mode="NULLABLE"),
            bigquery.SchemaField("discovered_at", "TIMESTAMP", mode="NULLABLE"),
        ]
        fields = []
        for name, (field_type, mode) in spec.items():
            if name == "meta_details":
                fields.append(bigquery.SchemaField(name, field_type, mode=mode, fields=meta_subfields))
            elif name == "related_content":
                fields.append(bigquery.SchemaField(name, field_type, mode=mode, fields=related_content_subfields))
            else:
                fields.append(bigquery.SchemaField(name, field_type, mode=mode))
        return fields

    @staticmethod
    def _sanitize_for_bq(obj: Any) -> Any:
        """Recursively convert datetime and date objects to ISO-8601 strings for load_table_from_json."""
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        elif isinstance(obj, dict):
            return {k: BQClient._sanitize_for_bq(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [BQClient._sanitize_for_bq(item) for item in obj]
        return obj

    def fetch_deleted_record_ids(self) -> Tuple[Set[str], Set[str]]:
        """Fetch sets of (record_ids, content_urls) from branded_content.sponsors WHERE deleted_at IS NOT NULL."""
        table_ref = f"`{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}`"
        query = f"SELECT record_id, content_url FROM {table_ref} WHERE deleted_at IS NOT NULL"
        try:
            query_job = self.client.query(query)
            record_ids: Set[str] = set()
            urls: Set[str] = set()
            for row in query_job.result():
                if row.get("record_id"):
                    record_ids.add(str(row["record_id"]).strip())
                if row.get("content_url"):
                    urls.add(str(row["content_url"]).strip())
            return record_ids, urls
        except Exception as exc:
            print(f"Notice: Could not fetch deleted records from {table_ref}: {exc}")
            return set(), set()

    def merge_records(
        self,
        pipeline_run_id: str,
        sponsor_rows: List[Dict[str, Any]],
        meta_rows: List[Dict[str, Any]],
        raw_telegram_rows: List[Dict[str, Any]] | None = None,
    ) -> Dict[str, int]:
        """Load staging tables and execute BigQuery MERGE inside a single multi-statement transaction."""
        sponsors_target = f"{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}"
        meta_target = f"{self.project_id}.{self.dataset_id}.{DEFAULT_META_TABLE}"
        telegram_raw_target = f"{self.project_id}.{self.raw_dataset_id}.{DEFAULT_RAW_TELEGRAM_TABLE}"

        self.verify_table_schema(DEFAULT_SPONSORS_TABLE, SPONSORS_SCHEMA_SPEC)
        if raw_telegram_rows:
            self.verify_table_schema(DEFAULT_RAW_TELEGRAM_TABLE, RAW_TELEGRAM_SCHEMA_SPEC, target_dataset_id=self.raw_dataset_id)

        # Enforce strict pre-2026 ingestion guard across all channels (2026-01-01 00:00:00 SGT / 2025-12-31 16:00:00 UTC)
        rejected_sp_ids: Set[str] = set()
        kept_sponsors: List[Dict[str, Any]] = []
        for r in sponsor_rows:
            pub_dt = parse_timestamp(r.get("published_at"))
            if pub_dt is None or pub_dt < INGESTION_CUTOFF_UTC:
                if r.get("record_id"):
                    rejected_sp_ids.add(str(r.get("record_id")))
                continue
            kept_sponsors.append(r)
        if len(kept_sponsors) < len(sponsor_rows):
            print(f"[PRE-2026 GUARD] Rejected {len(sponsor_rows) - len(kept_sponsors)} sponsor rows before 2026-01-01 SGT")
        sponsor_rows = kept_sponsors

        if rejected_sp_ids:
            kept_meta = [r for r in meta_rows if str(r.get("record_id") or "") not in rejected_sp_ids]
            if len(kept_meta) < len(meta_rows):
                print(f"[PRE-2026 GUARD] Rejected {len(meta_rows) - len(kept_meta)} meta rows linked to pre-2026 records")
            meta_rows = kept_meta

        if raw_telegram_rows:
            kept_tg = []
            for r in raw_telegram_rows:
                pub_dt = parse_timestamp(r.get("published_at"))
                if pub_dt is None or pub_dt < INGESTION_CUTOFF_UTC:
                    continue
                kept_tg.append(r)
            if len(kept_tg) < len(raw_telegram_rows):
                print(f"[PRE-2026 GUARD] Rejected {len(raw_telegram_rows) - len(kept_tg)} raw Telegram rows before 2026-01-01 SGT")
            raw_telegram_rows = kept_tg

        # Suppress soft-deleted records from entering operational BIM tables
        deleted_ids, deleted_urls = self.fetch_deleted_record_ids()
        if deleted_ids or deleted_urls:
            initial_sp_count = len(sponsor_rows)
            sponsor_rows = [
                r for r in sponsor_rows
                if r.get("record_id") not in deleted_ids and (not r.get("content_url") or r.get("content_url") not in deleted_urls)
            ]
            suppressed_sp = initial_sp_count - len(sponsor_rows)
            if suppressed_sp > 0:
                print(f"Suppressed {suppressed_sp} soft-deleted records from entering {DEFAULT_SPONSORS_TABLE}")

            initial_meta_count = len(meta_rows)
            meta_rows = [
                r for r in meta_rows
                if r.get("record_id") not in deleted_ids
            ]
            suppressed_meta = initial_meta_count - len(meta_rows)
            if suppressed_meta > 0:
                print(f"Suppressed {suppressed_meta} soft-deleted records from entering {DEFAULT_META_TABLE}")

        # Embed meta_details directly into sponsor rows for consolidated sponsors table
        if meta_rows:
            meta_by_id = {
                m["record_id"]: {k: v for k, v in m.items() if k != "record_id"}
                for m in meta_rows
            }
            for sp in sponsor_rows:
                rec_id = sp.get("record_id")
                if rec_id in meta_by_id:
                    sp["meta_details"] = meta_by_id[rec_id]
                elif "meta_details" not in sp:
                    sp["meta_details"] = None
        else:
            for sp in sponsor_rows:
                if "meta_details" not in sp:
                    sp["meta_details"] = None

        for sp in sponsor_rows:
            if "related_content" not in sp or sp["related_content"] is None:
                sp["related_content"] = []

        sponsors_stage = f"{self.project_id}.{self.dataset_id}._stage_sponsors_{pipeline_run_id}"
        telegram_raw_stage = f"{self.project_id}.{self.raw_dataset_id}._stage_telegram_raw_{pipeline_run_id}"

        created_stages = []
        results = {"sponsors_merged": 0, "meta_merged": 0, "raw_telegram_merged": 0}

        try:
            # 1. Execute raw_ingestion.telegram_posts MERGE (location: US)
            if raw_telegram_rows:
                sanitized_tg = [self._sanitize_for_bq(r) for r in raw_telegram_rows]
                tg_job = self.client_us.load_table_from_json(
                    sanitized_tg,
                    telegram_raw_stage,
                    job_config=bigquery.LoadJobConfig(
                        schema=self._make_schema(RAW_TELEGRAM_SCHEMA_SPEC),
                        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                    ),
                )
                tg_job.result()
                created_stages.append(telegram_raw_stage)
                results["raw_telegram_merged"] = len(raw_telegram_rows)

                base_dir = Path(__file__).parent
                telegram_sql_template = (base_dir / "sql" / "merge_telegram.sql").read_text(encoding="utf-8")
                telegram_sql = telegram_sql_template.format(
                    target_table=telegram_raw_target,
                    stage_table=telegram_raw_stage,
                )
                print("Executing BigQuery MERGE for raw_ingestion.telegram_posts...")
                self.client_us.query(telegram_sql).result()
                print("BigQuery MERGE for raw_ingestion.telegram_posts completed successfully.")

            # 2. Execute branded_content.sponsors MERGE (location: asia-southeast1)
            if sponsor_rows:
                sanitized_sp = [self._sanitize_for_bq(r) for r in sponsor_rows]
                sp_job = self.client.load_table_from_json(
                    sanitized_sp,
                    sponsors_stage,
                    job_config=bigquery.LoadJobConfig(
                        schema=self._make_schema(SPONSORS_SCHEMA_SPEC),
                        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                    ),
                )
                sp_job.result()
                created_stages.append(sponsors_stage)
                results["sponsors_merged"] = len(sponsor_rows)
                results["meta_merged"] = len(meta_rows) if meta_rows else 0

                base_dir = Path(__file__).parent
                sponsors_sql_template = (base_dir / "sql" / "merge_sponsors.sql").read_text(encoding="utf-8")
                sponsors_sql = sponsors_sql_template.format(
                    target_table=sponsors_target,
                    stage_table=sponsors_stage,
                )

                print("Executing BigQuery MERGE for consolidated sponsors table...")
                self._run_tracked_query(sponsors_sql)
                print("BigQuery MERGE for consolidated sponsors table completed successfully.")
            elif meta_rows:
                results["meta_merged"] = len(meta_rows)

            return results

        finally:
            for stage_tbl in created_stages:
                try:
                    if "raw_ingestion" in stage_tbl:
                        self.client_us.delete_table(stage_tbl, not_found_ok=True)
                    else:
                        self.client.delete_table(stage_tbl, not_found_ok=True)
                except Exception as exc:
                    print(f"Notice: Could not delete stage table {stage_tbl}: {exc}")

    def reconcile_meta_lifecycle(
        self,
        latest_apify_run_id: str,
        completed_at_iso: str | None = None,
    ) -> int:
        """Reconcile active status of Meta ads in BigQuery against latest successful scrape.
        
        Canonical rule: ACTIVE means confirmed active in the latest successful scrape.
        Anything previously active but no longer confirmed active in the latest scrape is normalised to INACTIVE.
        """
        if not latest_apify_run_id:
            print("Notice: No latest_apify_run_id provided, skipping lifecycle reconciliation.")
            return 0

        ts_clause = f"TIMESTAMP('{completed_at_iso}')" if completed_at_iso else "CURRENT_TIMESTAMP()"
        reconcile_sql = f"""
        MERGE `{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}` AS target
        USING (
            WITH latest_run_meta AS (
                SELECT
                    meta_details.meta_ad_id,
                    meta_details.is_active AS latest_raw_is_active,
                    meta_details.loaded_at AS latest_loaded_at
                FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}`
                WHERE meta_details.apify_run_id = '{latest_apify_run_id}'
            )
            SELECT
                s.record_id,
                STRUCT(
                    s.meta_details.meta_ad_id,
                    s.meta_details.page_name,
                    s.meta_details.page_about,
                    s.meta_details.display_format,
                    CASE
                        WHEN lrm.meta_ad_id IS NOT NULL AND lrm.latest_raw_is_active = TRUE THEN TRUE
                        ELSE FALSE
                    END AS is_active,
                    s.meta_details.publisher_platform,
                    s.meta_details.spend_json,
                    s.meta_details.reach_estimate_json,
                    s.meta_details.apify_dataset_id,
                    s.meta_details.apify_run_id,
                    s.meta_details.apify_task_id,
                    s.meta_details.apify_actor_id,
                    s.meta_details.loaded_at,
                    s.meta_details.source_raw_json,
                    CASE
                        WHEN lrm.meta_ad_id IS NOT NULL AND lrm.latest_raw_is_active = TRUE THEN s.meta_details.loaded_at
                        WHEN s.meta_details.is_active = TRUE THEN s.meta_details.loaded_at
                        ELSE s.meta_details.last_seen_active_at
                    END AS last_seen_active_at,
                    CASE
                        WHEN lrm.meta_ad_id IS NOT NULL AND lrm.latest_raw_is_active = FALSE THEN s.meta_details.loaded_at
                        WHEN lrm.meta_ad_id IS NULL AND s.meta_details.is_active = TRUE THEN {ts_clause}
                        ELSE s.meta_details.inactive_detected_at
                    END AS inactive_detected_at
                ) AS new_meta_details
            FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}` s
            LEFT JOIN latest_run_meta lrm
              ON s.meta_details.meta_ad_id = lrm.meta_ad_id
            WHERE s.meta_details IS NOT NULL
        ) AS source
        ON target.record_id = source.record_id
        WHEN MATCHED THEN
          UPDATE SET
            meta_details = source.new_meta_details
        """
        try:
            print("Reconciling Meta campaign lifecycle statuses against latest scrape run...")
            job, _ = self._run_tracked_query(reconcile_sql)
            affected = job.num_dml_affected_rows or 0
            print(f"Meta lifecycle reconciliation complete: {affected} records updated.")
            return affected
        except Exception as exc:
            print(f"Warning: Meta lifecycle reconciliation failed: {exc}")
            return 0

    def log_pipeline_run(
        self,
        audit_rows: List[Dict[str, Any]] | Dict[str, Any],
    ) -> None:
        """Write one audit row per execution to raw_ingestion.ingestion_runs table."""
        audit_table = f"{self.project_id}.{self.raw_dataset_id}.{DEFAULT_AUDIT_LOG_TABLE}"
        rows = [audit_rows] if isinstance(audit_rows, dict) else audit_rows
        sanitized_rows = [self._sanitize_for_bq(r) for r in rows]

        try:
            job = self.client_us.load_table_from_json(
                sanitized_rows,
                audit_table,
                job_config=bigquery.LoadJobConfig(
                    schema=self._make_schema(AUDIT_LOG_SCHEMA_SPEC),
                    write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
                ),
            )
            job.result()
            print(f"Logged {len(rows)} pipeline audit row to {audit_table}.")
        except Exception as exc:
            print(f"Warning: Failed to log pipeline run to {audit_table}: {exc}")

