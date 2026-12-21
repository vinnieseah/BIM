"""Regression tests for BIM Ingestion reliability, Apify auth preflight, and failure semantics."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

INGESTION_ROOT = Path(__file__).resolve().parents[1]
if str(INGESTION_ROOT) not in sys.path:
    sys.path.insert(0, str(INGESTION_ROOT))

from apify_client import ApifyAuthError, ApifyClient, ApifyUsageLimitError  # noqa: E402
from config import WEBSITE_TASKS  # noqa: E402
import main as ingestion_main  # noqa: E402


def _make_resp(status_code: int, payload: dict | None = None, text: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        status_code=status_code,
        text=text or json.dumps(payload or {}),
        json=lambda: (payload or {}),
    )


def test_apify_401_and_403_fail_immediately_without_retries_or_token_leak(monkeypatch):
    secret = "apify_api_TestSecretDoNotLeak12345"
    client = ApifyClient(token=secret)
    calls: list[str] = []

    def fake_get(url, headers=None):
        calls.append(url)
        return _make_resp(401, text=f"Invalid token {secret}")

    monkeypatch.setattr(client.client, "get", fake_get)
    monkeypatch.setattr("apify_client.time.sleep", lambda *_: None)

    with pytest.raises(ApifyAuthError) as exc_info:
        client.preflight_check(["task1"], verify_tasks=True)

    assert len(calls) == 1
    assert secret not in str(exc_info.value)

    calls.clear()
    monkeypatch.setattr(client.client, "get", lambda url, headers=None: (calls.append(url) or _make_resp(403)))
    with pytest.raises(ApifyAuthError):
        client.preflight_check(["task1"], verify_tasks=True)
    assert len(calls) == 1


def test_apify_transient_503_retries_bounded_then_succeeds(monkeypatch):
    client = ApifyClient(token="apify_api_ValidTransient")
    responses = [
        _make_resp(503, text="Service Unavailable"),
        _make_resp(429, text="Rate limited"),
        _make_resp(200, payload={"data": {"username": "TEIG.OPS", "id": "u1"}}),
        _make_resp(200, payload={"data": {"current": {"monthlyUsageUsd": 50.0}, "limits": {"maxMonthlyUsageUsd": 350.0}}}),
        _make_resp(200, payload={"data": {"id": "task1", "actId": "act1"}}),
    ]
    calls: list[str] = []

    def fake_get(url, headers=None):
        calls.append(url)
        return responses.pop(0)

    monkeypatch.setattr(client.client, "get", fake_get)
    monkeypatch.setattr("apify_client.time.sleep", lambda *_: None)

    info = client.preflight_check(["task1"], verify_tasks=True)
    assert info["username"] == "TEIG.OPS"
    assert info["tasks_verified"] == 1
    assert len(calls) == 5
    assert all("/runs" not in u for u in calls)


def test_apify_usage_limit_reached_fails_preflight(monkeypatch):
    client = ApifyClient(token="apify_api_LimitCapTest")
    responses = [
        _make_resp(200, payload={"data": {"username": "TEIG.OPS", "id": "u1"}}),
        _make_resp(
            200,
            payload={
                "data": {
                    "current": {"monthlyUsageUsd": 350.50},
                    "limits": {"maxMonthlyUsageUsd": 350.00},
                    "monthlyUsageCycle": {"endAt": "2026-12-22T23:59:59.999Z"},
                }
            },
        ),
    ]

    def fake_get(url, headers=None):
        return responses.pop(0)

    monkeypatch.setattr(client.client, "get", fake_get)

    with pytest.raises(ApifyUsageLimitError) as exc_info:
        client.preflight_check(["task1"], verify_tasks=True)

    err = str(exc_info.value)
    assert "usage limit reached" in err.lower()
    assert "$350.50 >= $350.00" in err
    assert "2026-12-22" in err


def test_apify_platform_feature_disabled_403_raises_usage_limit_error(monkeypatch):
    client = ApifyClient(token="apify_api_DisabledFeature")

    def fake_post(url, headers=None, json=None):
        return _make_resp(
            403,
            payload={
                "error": {
                    "type": "platform-feature-disabled",
                    "message": "You reached your monthly usage limit. Upgrade your plan to continue.",
                }
            },
        )

    monkeypatch.setattr(client.client, "post", fake_post)

    with pytest.raises(ApifyUsageLimitError) as exc_info:
        client._request_with_retry("POST", "https://api.apify.com/v2/actor-tasks/task1/runs")

    err = str(exc_info.value)
    assert "usage limit reached" in err.lower()
    assert "Upgrade your plan" in err


def test_apify_low_headroom_warning_logs_and_returns_limits(monkeypatch, capsys):
    client = ApifyClient(token="apify_api_LowHeadroom")
    responses = [
        _make_resp(200, payload={"data": {"username": "TEIG.OPS", "id": "u1"}}),
        _make_resp(
            200,
            payload={
                "data": {
                    "current": {"monthlyUsageUsd": 348.50},
                    "limits": {"maxMonthlyUsageUsd": 350.00},
                    "monthlyUsageCycle": {"endAt": "2026-12-22T23:59:59.999Z"},
                }
            },
        ),
        _make_resp(200, payload={"data": {"id": "task1", "actId": "act1"}}),
    ]

    def fake_get(url, headers=None):
        return responses.pop(0)

    monkeypatch.setattr(client.client, "get", fake_get)

    info = client.preflight_check(["task1"], verify_tasks=True, min_headroom_usd=3.0)
    assert info["username"] == "TEIG.OPS"
    assert info["usage_limits"]["headroom_usd"] == 1.50
    captured = capsys.readouterr()
    assert "WARNING" in captured.out
    assert "headroom is critically low: only $1.50 remaining" in captured.out


def test_evaluate_collection_failures():
    pubs_ok = {pub: {"status": "SUCCESS"} for pub in WEBSITE_TASKS}
    failures, total = ingestion_main.evaluate_collection_failures({"publishers": pubs_ok}, None, None)
    assert failures == []
    assert total == 11

    pubs_partial = dict(pubs_ok)
    pubs_partial["CNA"] = {"status": "FAILED", "error": "timeout"}
    failures_p, total_p = ingestion_main.evaluate_collection_failures(
        {"publishers": pubs_partial}, "meta error", None
    )
    assert len(failures_p) == 2
    assert total_p == 11

    pubs_all_bad = {pub: {"status": "FAILED", "error": "down"} for pub in WEBSITE_TASKS}
    failures_all, total_all = ingestion_main.evaluate_collection_failures(
        {"publishers": pubs_all_bad}, "meta down", "tg down"
    )
    assert len(failures_all) == total_all == 11


class _FakeBQ:
    def __init__(self, project_id: str, dataset_id: str):
        self.project_id = project_id
        self.dataset_id = dataset_id
        self.client = MagicMock()
        self.merged_calls: list[dict] = []
        self.audit_rows: list[dict] = []

    def fetch_longest_active_meta_start(self, reporting_start_date):
        return None

    def fetch_existing_raw_telegram_ids(self):
        return set()

    def fetch_existing_records_map(self, table_name: str):
        return {}

    def merge_records(self, **kwargs):
        self.merged_calls.append(kwargs)

    def reconcile_meta_lifecycle(self, latest_apify_run_id: str):
        return 0

    def log_pipeline_run(self, audit_row: dict):
        self.audit_rows.append(audit_row)

    def get_bq_usage_stats(self):
        return {"query_count": 3, "bytes_processed": 1024, "bytes_billed": 1024, "cache_hits": 1, "query_duration_ms": 50}


def test_main_auth_failure_logs_failed_audit_and_exits_1(monkeypatch, capsys):
    fake_bq_holder: list[_FakeBQ] = []

    def make_bq(project_id: str, dataset_id: str):
        obj = _FakeBQ(project_id, dataset_id)
        fake_bq_holder.append(obj)
        return obj

    monkeypatch.setattr(ingestion_main, "BQClient", make_bq)
    monkeypatch.setenv("APIFY_API_TOKEN", "apify_api_BadSecret999")
    monkeypatch.setattr(
        ingestion_main.ApifyClient,
        "preflight_check",
        lambda self, task_ids=None, verify_tasks=True: (_ for _ in ()).throw(
            ApifyAuthError("HTTP 401 unauthorized")
        ),
    )
    monkeypatch.setattr(sys, "argv", ["main.py", "--mode", "weekly", "--exec-date", "2026-11-23"])

    rc = ingestion_main.main()
    out = capsys.readouterr().out
    assert rc == 1
    assert "BIM_INGESTION_AUTH_FAILURE" in out
    assert "apify_api_BadSecret999" not in out
    assert len(fake_bq_holder[0].audit_rows) == 1
    assert fake_bq_holder[0].audit_rows[0]["status"] == "FAILED"
    assert fake_bq_holder[0].merged_calls == []


def test_main_partial_failure_records_partial_failure_and_exits_1(monkeypatch, capsys):
    fake_bq_holder: list[_FakeBQ] = []

    def make_bq(project_id: str, dataset_id: str):
        obj = _FakeBQ(project_id, dataset_id)
        fake_bq_holder.append(obj)
        return obj

    monkeypatch.setattr(ingestion_main, "BQClient", make_bq)
    monkeypatch.setenv("APIFY_API_TOKEN", "apify_api_ValidToken")
    monkeypatch.setattr(
        ingestion_main.ApifyClient,
        "preflight_check",
        lambda self, task_ids=None, verify_tasks=True: {"username": "TEIG.OPS", "tasks_verified": 11},
    )

    pubs = {pub: {"status": "SUCCESS", "raw": 0, "valid": 0} for pub in WEBSITE_TASKS}
    pubs["Mothership"] = {"status": "FAILED", "error": "Apify actor timed out"}
    sample_row = {
        "record_id": "cna_123",
        "publisher": "CNA",
        "scraped_at": "2026-11-23T00:05:00.000Z",
    }
    monkeypatch.setattr(
        ingestion_main,
        "run_website_pipeline",
        lambda **kwargs: ([sample_row], {"raw": 1, "valid": 1, "incoming_duplicates": 0, "skipped": 0, "publishers": pubs}),
    )
    monkeypatch.setattr(
        ingestion_main,
        "run_meta_pipeline",
        lambda **kwargs: ([], [], {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0}),
    )
    monkeypatch.setattr(
        ingestion_main,
        "run_telegram_pipeline",
        lambda **kwargs: ([], [], {"raw_returned": 0, "raw_new": 0, "raw_duplicates": 0, "inside_window": 0, "outside_window": 0, "valid_normalized": 0, "skipped": 0}, {}),
    )
    monkeypatch.setattr(sys, "argv", ["main.py", "--mode", "weekly", "--exec-date", "2026-11-23"])

    rc = ingestion_main.main()
    out = capsys.readouterr().out
    assert rc == 1
    assert "BIM_INGESTION_PARTIAL_FAILURE" in out
    assert len(fake_bq_holder[0].merged_calls) == 1
    assert len(fake_bq_holder[0].audit_rows) == 1
    assert fake_bq_holder[0].audit_rows[0]["status"] == "PARTIAL_FAILURE"


def test_main_zero_new_records_is_valid_success(monkeypatch, capsys):
    fake_bq_holder: list[_FakeBQ] = []

    def make_bq(project_id: str, dataset_id: str):
        obj = _FakeBQ(project_id, dataset_id)
        fake_bq_holder.append(obj)
        return obj

    monkeypatch.setattr(ingestion_main, "BQClient", make_bq)
    monkeypatch.setenv("APIFY_API_TOKEN", "apify_api_ValidToken")
    monkeypatch.setattr(
        ingestion_main.ApifyClient,
        "preflight_check",
        lambda self, task_ids=None, verify_tasks=True: {"username": "TEIG.OPS", "tasks_verified": 11},
    )
    pubs = {pub: {"status": "SUCCESS", "raw": 0, "valid": 0} for pub in WEBSITE_TASKS}
    monkeypatch.setattr(
        ingestion_main,
        "run_website_pipeline",
        lambda **kwargs: ([], {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0, "publishers": pubs}),
    )
    monkeypatch.setattr(
        ingestion_main,
        "run_meta_pipeline",
        lambda **kwargs: ([], [], {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0}),
    )
    monkeypatch.setattr(
        ingestion_main,
        "run_telegram_pipeline",
        lambda **kwargs: ([], [], {"raw_returned": 0, "raw_new": 0, "raw_duplicates": 0, "inside_window": 0, "outside_window": 0, "valid_normalized": 0, "skipped": 0}, {}),
    )
    monkeypatch.setattr(sys, "argv", ["main.py", "--mode", "weekly", "--exec-date", "2026-11-23"])

    rc = ingestion_main.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "BIM_INGESTION_SUCCESS" in out
    assert fake_bq_holder[0].audit_rows[0]["status"] == "SUCCESS"
    assert fake_bq_holder[0].audit_rows[0]["error_message"] is None


def test_main_preflight_only_skips_scraping_and_bq_writes(monkeypatch, capsys):
    fake_bq_holder: list[_FakeBQ] = []

    def make_bq(project_id: str, dataset_id: str):
        obj = _FakeBQ(project_id, dataset_id)
        fake_bq_holder.append(obj)
        return obj

    monkeypatch.setattr(ingestion_main, "BQClient", make_bq)
    monkeypatch.setenv("APIFY_API_TOKEN", "apify_api_ValidToken")
    monkeypatch.setattr(
        ingestion_main.ApifyClient,
        "preflight_check",
        lambda self, task_ids=None, verify_tasks=True: {"username": "TEIG.OPS", "tasks_verified": 11},
    )
    monkeypatch.setattr(
        ingestion_main,
        "run_website_pipeline",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("Must not call paid website scraper")),
    )
    monkeypatch.setattr(sys, "argv", ["main.py", "--preflight-only", "--exec-date", "2026-11-23"])

    rc = ingestion_main.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "BIM_INGESTION_PREFLIGHT_OK" in out
    assert fake_bq_holder[0].audit_rows == []
    assert fake_bq_holder[0].merged_calls == []


def test_telemetry_captures_all_11_sources_and_cost_completeness(monkeypatch):
    fake_bq_holder: list[_FakeBQ] = []

    def make_bq(project_id: str, dataset_id: str):
        obj = _FakeBQ(project_id, dataset_id)
        fake_bq_holder.append(obj)
        return obj

    monkeypatch.setattr(ingestion_main, "BQClient", make_bq)
    monkeypatch.setenv("APIFY_API_TOKEN", "apify_api_ValidToken")
    monkeypatch.setenv("WORKFLOW_EXECUTION_ID", "wf_exec_999")
    monkeypatch.setattr(
        ingestion_main.ApifyClient,
        "preflight_check",
        lambda self, task_ids=None, verify_tasks=True: {"username": "TEIG.OPS", "tasks_verified": 11},
    )
    pubs = {
        pub: {
            "status": "SUCCESS",
            "raw": 2 if pub == "AsiaOne" else 0,
            "valid": 1 if pub == "AsiaOne" else 0,
            "run_id": f"run_{i}",
            "apify_status": "SUCCEEDED",
            "usage_usd": 0.10 if pub != "CNA" else None,
            "duration_s": 12.0,
        }
        for i, pub in enumerate(WEBSITE_TASKS)
    }
    monkeypatch.setattr(
        ingestion_main,
        "run_website_pipeline",
        lambda **kwargs: ([], {"raw": 2, "valid": 1, "incoming_duplicates": 0, "skipped": 0, "publishers": pubs}),
    )
    monkeypatch.setattr(
        ingestion_main,
        "run_meta_pipeline",
        lambda **kwargs: (
            [],
            [],
            {"raw": 0, "valid": 0, "incoming_duplicates": 0, "skipped": 0, "apify_run_id": "meta_r1", "apify_status": "SUCCEEDED", "usage_usd": 0.25, "duration_s": 20.0},
        ),
    )
    monkeypatch.setattr(
        ingestion_main,
        "run_telegram_pipeline",
        lambda **kwargs: (
            [],
            [],
            {"raw_returned": 0, "raw_new": 0, "raw_duplicates": 0, "inside_window": 0, "outside_window": 0, "valid_normalized": 0, "skipped": 0},
            {"apify_run_id": "tg_r1", "apify_status": "SUCCEEDED", "usage_usd": 0.05, "duration_s": 5.0},
        ),
    )
    monkeypatch.setattr(sys, "argv", ["main.py", "--mode", "weekly", "--exec-date", "2026-11-23", "--pipeline-run-id", "pipe_123"])

    rc = ingestion_main.main()
    assert rc == 0
    row = fake_bq_holder[0].audit_rows[0]
    assert row["pipeline_run_id"] == "pipe_123"
    assert row["workflow_execution_id"] == "wf_exec_999"
    assert row["execution_type"] == "scheduled"
    tel = json.loads(row["telemetry_json"])
    assert len(tel["sources"]) == 11
    for expected_src in ["AsiaOne", "CNA", "Meta Ads", "Telegram"]:
        assert expected_src in tel["sources"]
    assert tel["ingestion"]["apify_cost_complete"] is False  # CNA usage_usd is None
    assert round(tel["ingestion"]["apify_cost_usd"], 2) == 1.10


def test_sponsor_extraction_quality_metrics():
    from ingestion_stats import evaluate_sponsor_extraction_quality

    records = [
        {
            "title": "Sponsored Feature",
            "content_url": "https://example.com/1",
            "sponsors_raw": ["DBS"],
            "published_at": "2026-11-10T02:00:00Z",
        },
        {
            "title": "",
            "content_url": "",
            "sponsors_raw": [],
            "published_at": "2026-11-11T04:00:00Z",
        },
        {
            "title": "Another Post",
            "content_url": "https://example.com/3",
            "sponsors_raw": ["null", "A" * 130],
            "published_at": "2026-11-12T04:00:00Z",
        },
    ]
    q = evaluate_sponsor_extraction_quality(records)
    assert q["eligible_sponsored"] == 3
    assert q["missing_titles"] == 1
    assert q["missing_urls"] == 1
    assert q["missing_original_sponsors"] == 1
    assert q["malformed_sponsor_labels"] >= 1
    assert q["excessive_text_sponsor_labels"] == 1


def test_enrich_telegram_sponsors_from_cta_articles():
    from normalizers.telegram_normalizer import enrich_telegram_sponsors_from_cta_articles

    tg_rows = [
        {
            "record_id": "telegram_5192243649641438",
            "content_text": "[Ad] Check out Home Team Festival bit.ly/3VbW0SG",
            "sponsors_raw": [],
        },
        {
            "record_id": "telegram_4447409237617517",
            "content_text": "[Ad] Blind Instagram reel bit.ly/4iNdgW1",
            "sponsors_raw": [],
        },
    ]
    ref_rows = [
        {
            "record_id": "mothership_4937855268757266",
            "content_url": "https://mothership.sg/2026/11/home-team-festival-suntec/",
            "sponsors_raw": ["Home Team"],
        }
    ]
    resolver_map = {
        "https://bit.ly/3VbW0SG": "https://mothership.sg/2026/11/home-team-festival-suntec/?utm_source=tele",
        "https://bit.ly/4iNdgW1": "https://www.instagram.com/reel/DfoeFZrOdeT/",
    }
    count = enrich_telegram_sponsors_from_cta_articles(
        tg_rows,
        ref_rows,
        resolve_url_fn=lambda u: resolver_map.get(u, u),
    )
    assert count == 1
    assert tg_rows[0]["sponsors_raw"] == ["Home Team"]
    assert tg_rows[1]["sponsors_raw"] == []


def test_build_ingestion_telemetry_preserves_not_run_and_skipped_for_meta_telegram():
    import main as ingestion_main

    tel = ingestion_main._build_ingestion_telemetry(
        pipeline_run_id="huginn-backfill-test",
        workflow_execution_id=None,
        execution_type="huginn_backfill_recovery",
        duration_s=12.5,
        website_stats={"publishers": {}},
        meta_stats={"status": "NOT_RUN"},
        telegram_stats={"status": "NOT_RUN"},
        telegram_apify_meta={},
        existing_sponsors_map={},
        bq_stats={},
        huginn_stats={"status": "SUCCESS", "confirmed_sponsored": 28, "added": 26},
    )
    meta = tel["sources"]["Meta Ads"]
    tg = tel["sources"]["Telegram"]
    assert meta["status"] == "NOT_RUN"
    assert meta["raw_items"] is None
    assert meta["eligible_sponsored"] is None
    assert meta["new_records"] is None
    assert tg["status"] == "NOT_RUN"
    assert tg["raw_items"] is None
    assert tg["eligible_sponsored"] is None

    # Measured zero when Meta/Telegram actually ran remains SUCCEEDED_ZERO with explicit 0
    tel_zero = ingestion_main._build_ingestion_telemetry(
        pipeline_run_id="weekly-zero-test",
        workflow_execution_id="wf_1",
        execution_type="scheduled",
        duration_s=8.0,
        website_stats={"publishers": {}},
        meta_stats={"status": "SUCCEEDED_ZERO", "raw": 0, "eligible_sponsored": 0},
        telegram_stats={"raw": 0, "eligible_sponsored": 0},
        telegram_apify_meta={},
        existing_sponsors_map={},
        bq_stats={},
        huginn_stats=None,
    )
    assert tel_zero["sources"]["Meta Ads"]["status"] == "SUCCEEDED_ZERO"
    assert tel_zero["sources"]["Meta Ads"]["eligible_sponsored"] == 0
    assert tel_zero["sources"]["Telegram"]["status"] == "SUCCEEDED_ZERO"
    assert tel_zero["sources"]["Telegram"]["eligible_sponsored"] == 0


def test_huginn_restricted_to_scheduled_weekly_runs():
    import argparse
    import main as ingestion_main
    from huginn_discovery import DEFAULT_HUGINN_LOOKBACK_DAYS

    # Normal weekly default lookback matches weekly collection window boundary (0 extra days)
    assert DEFAULT_HUGINN_LOOKBACK_DAYS == 0

    base_args = argparse.Namespace(disable_huginn_discovery=False, force_huginn_discovery=False)

    ok_sched, _ = ingestion_main.should_run_huginn_discovery("scheduled", base_args, is_dry_run=False, is_preflight=False)
    assert ok_sched is True

    for non_weekly in ("manual_backfill", "manual_classifier", "remediation", "preflight_only", "dry_run", "verification"):
        run_flag, reason = ingestion_main.should_run_huginn_discovery(
            non_weekly, base_args, is_dry_run=(non_weekly == "dry_run"), is_preflight=(non_weekly == "preflight_only")
        )
        assert run_flag is False, f"{non_weekly} unexpectedly enabled automatic Huginn discovery"
        assert "skip" in reason.lower()

    # Explicit manual flag / mode still allows ad-hoc recovery when requested
    force_args = argparse.Namespace(disable_huginn_discovery=False, force_huginn_discovery=True)
    ok_force, _ = ingestion_main.should_run_huginn_discovery("manual_backfill", force_args, is_dry_run=False, is_preflight=False)
    assert ok_force is True
    ok_rec, _ = ingestion_main.should_run_huginn_discovery("huginn_backfill_recovery", base_args, is_dry_run=False, is_preflight=False)
    assert ok_rec is True

    # Preflight & disable flag always override
    ok_pre, _ = ingestion_main.should_run_huginn_discovery("scheduled", force_args, is_dry_run=False, is_preflight=True)
    assert ok_pre is False
    dis_args = argparse.Namespace(disable_huginn_discovery=True, force_huginn_discovery=True)
    ok_dis, _ = ingestion_main.should_run_huginn_discovery("scheduled", dis_args, is_dry_run=False, is_preflight=False)
    assert ok_dis is False

