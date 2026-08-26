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
)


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

    def fetch_existing_records_map(self, table_name: str) -> Dict[str, Dict[str, Any]]:
        """Fetch existing records keyed by record_id for statistics comparison."""
        table_ref = f"`{self.project_id}.{self.dataset_id}.{table_name}`"
        query = f"SELECT * FROM {table_ref}"
        try:
            query_job = self.client.query(query)
            result_map = {}
            for row in query_job.result():
                dict_row = dict(row)
                result_map[dict_row["record_id"]] = dict_row
            return result_map
        except Exception as exc:
            print(f"Notice: Could not fetch existing records from {table_ref}: {exc}")
            return {}

    def fetch_existing_raw_telegram_ids(self) -> Set[str]:
        """Fetch set of existing post_id values from raw_ingestion.telegram_posts."""
        table_ref = f"`{self.project_id}.{self.raw_dataset_id}.{DEFAULT_RAW_TELEGRAM_TABLE}`"
        query = f"SELECT post_id FROM {table_ref}"
        try:
            query_job = self.client.query(query)
            return {str(row["post_id"]) for row in query_job.result() if row.get("post_id")}
        except Exception as exc:
            print(f"Notice: Could not fetch existing raw Telegram IDs from {table_ref}: {exc}")
            return set()

    def fetch_longest_active_meta_start(self, min_date: date | None = None) -> date | None:
        """Fetch earliest published_at date among currently active Meta ads in BigQuery."""
        ref_date = min_date.isoformat() if min_date else "2026-07-27"
        query = f"""
            SELECT MIN(s.published_at) AS longest_active_start
            FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_META_TABLE}` m
            JOIN `{self.project_id}.{self.dataset_id}.{DEFAULT_SPONSORS_TABLE}` s
              ON m.record_id = s.record_id
            WHERE m.is_active = TRUE
              AND s.published_at IS NOT NULL
              AND (s.published_end IS NULL OR DATE(s.published_end) >= '{ref_date}')
        """
        try:
            results = list(self.client.query(query).result())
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
        return [
            bigquery.SchemaField(name, field_type, mode=mode)
            for name, (field_type, mode) in spec.items()
        ]

    def fetch_deleted_record_ids(self) -> Tuple[Set[str], Set[str]]:
        """Fetch sets of (record_ids, content_urls) from branded_content.deleted_records."""
        table_ref = f"`{self.project_id}.{self.dataset_id}.deleted_records`"
        query = f"SELECT record_id, content_url FROM {table_ref}"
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
        self.verify_table_schema(DEFAULT_META_TABLE, META_SCHEMA_SPEC)
        if raw_telegram_rows:
            self.verify_table_schema(DEFAULT_RAW_TELEGRAM_TABLE, RAW_TELEGRAM_SCHEMA_SPEC, target_dataset_id=self.raw_dataset_id)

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

        sponsors_stage = f"{self.project_id}.{self.dataset_id}._stage_sponsors_{pipeline_run_id}"
        meta_stage = f"{self.project_id}.{self.dataset_id}._stage_meta_{pipeline_run_id}"
        telegram_raw_stage = f"{self.project_id}.{self.raw_dataset_id}._stage_telegram_raw_{pipeline_run_id}"

        created_stages = []
        results = {"sponsors_merged": 0, "meta_merged": 0, "raw_telegram_merged": 0}

        try:
            if sponsor_rows:
                sp_job = self.client.load_table_from_json(
                    sponsor_rows,
                    sponsors_stage,
                    job_config=bigquery.LoadJobConfig(
                        schema=self._make_schema(SPONSORS_SCHEMA_SPEC),
                        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                    ),
                )
                sp_job.result()
                created_stages.append(sponsors_stage)
                results["sponsors_merged"] = len(sponsor_rows)

            if meta_rows:
                meta_job = self.client.load_table_from_json(
                    meta_rows,
                    meta_stage,
                    job_config=bigquery.LoadJobConfig(
                        schema=self._make_schema(META_SCHEMA_SPEC),
                        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                    ),
                )
                meta_job.result()
                created_stages.append(meta_stage)
                results["meta_merged"] = len(meta_rows)

            # 1. Execute raw_ingestion.telegram_posts MERGE (location: US)
            if raw_telegram_rows:
                tg_job = self.client.load_table_from_json(
                    raw_telegram_rows,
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
                self.client.query(telegram_sql).result()
                print("BigQuery MERGE for raw_ingestion.telegram_posts completed successfully.")

            # 2. Execute branded_content.sponsors and branded_content.meta MERGE transaction (location: asia-southeast1)
            if sponsor_rows:
                sp_job = self.client.load_table_from_json(
                    sponsor_rows,
                    sponsors_stage,
                    job_config=bigquery.LoadJobConfig(
                        schema=self._make_schema(SPONSORS_SCHEMA_SPEC),
                        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                    ),
                )
                sp_job.result()
                created_stages.append(sponsors_stage)
                results["sponsors_merged"] = len(sponsor_rows)

            if meta_rows:
                meta_job = self.client.load_table_from_json(
                    meta_rows,
                    meta_stage,
                    job_config=bigquery.LoadJobConfig(
                        schema=self._make_schema(META_SCHEMA_SPEC),
                        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                    ),
                )
                meta_job.result()
                created_stages.append(meta_stage)
                results["meta_merged"] = len(meta_rows)

            if sponsor_rows or meta_rows:
                base_dir = Path(__file__).parent
                sponsors_sql_template = (base_dir / "sql" / "merge_sponsors.sql").read_text(encoding="utf-8")
                meta_sql_template = (base_dir / "sql" / "merge_meta.sql").read_text(encoding="utf-8")

                statements = ["BEGIN TRANSACTION"]

                if sponsor_rows:
                    sponsors_sql = sponsors_sql_template.format(
                        target_table=sponsors_target,
                        stage_table=sponsors_stage,
                    )
                    statements.append(sponsors_sql)

                if meta_rows:
                    meta_sql = meta_sql_template.format(
                        target_table=meta_target,
                        stage_table=meta_stage,
                    )
                    statements.append(meta_sql)

                statements.append("COMMIT TRANSACTION")
                sql_transaction = ";\n\n".join(statements) + ";"

                print("Executing BigQuery MERGE transaction for branded_content tables...")
                self.client.query(sql_transaction).result()
                print("BigQuery MERGE transaction for branded_content tables committed successfully.")

            return results

        finally:
            for stage_tbl in created_stages:
                self.client.delete_table(stage_tbl, not_found_ok=True)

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
        MERGE `{self.project_id}.{self.dataset_id}.{DEFAULT_META_TABLE}` AS target
        USING (
            WITH latest_run_meta AS (
                SELECT
                    meta_ad_id,
                    is_active AS latest_raw_is_active,
                    loaded_at AS latest_loaded_at
                FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_META_TABLE}`
                WHERE apify_run_id = '{latest_apify_run_id}'
            )
            SELECT
                m.record_id,
                m.meta_ad_id,
                CASE
                    WHEN lrm.meta_ad_id IS NOT NULL AND lrm.latest_raw_is_active = TRUE THEN TRUE
                    ELSE FALSE
                END AS target_is_active,
                CASE
                    WHEN lrm.meta_ad_id IS NOT NULL AND lrm.latest_raw_is_active = TRUE THEN m.loaded_at
                    WHEN m.is_active = TRUE THEN m.loaded_at
                    ELSE m.last_seen_active_at
                END AS target_last_seen_active_at,
                CASE
                    WHEN lrm.meta_ad_id IS NOT NULL AND lrm.latest_raw_is_active = FALSE THEN m.loaded_at
                    WHEN lrm.meta_ad_id IS NULL AND m.is_active = TRUE THEN {ts_clause}
                    ELSE m.inactive_detected_at
                END AS target_inactive_detected_at
            FROM `{self.project_id}.{self.dataset_id}.{DEFAULT_META_TABLE}` m
            LEFT JOIN latest_run_meta lrm
              ON m.meta_ad_id = lrm.meta_ad_id
        ) AS source
        ON target.record_id = source.record_id
        WHEN MATCHED THEN
          UPDATE SET
            is_active = source.target_is_active,
            last_seen_active_at = source.target_last_seen_active_at,
            inactive_detected_at = source.target_inactive_detected_at
        """
        try:
            print("Reconciling Meta campaign lifecycle statuses against latest scrape run...")
            job = self.client.query(reconcile_sql)
            job.result()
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
        """Write one audit row per execution to branded_content.ingestion_runs table."""
        audit_table = f"{self.project_id}.{self.dataset_id}.{DEFAULT_AUDIT_LOG_TABLE}"
        rows = [audit_rows] if isinstance(audit_rows, dict) else audit_rows

        try:
            job = self.client.load_table_from_json(
                rows,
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

