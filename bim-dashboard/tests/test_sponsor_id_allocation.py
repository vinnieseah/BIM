"""Tests for durable, concurrency-safe sponsor ID allocation mechanism."""

import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

DASHBOARD_DIR = Path(__file__).resolve().parents[1]
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

import bigquery_client as bqc  # noqa: E402


def _make_service():
    with patch.object(bqc.BigQueryDataService, "_init_client", return_value=MagicMock()):
        svc = bqc.BigQueryDataService()
        svc.client_us = MagicMock()
        return svc


def test_allocate_next_sponsor_id_success():
    svc = _make_service()
    mock_row = SimpleNamespace(allocated_num=1860)
    mock_job = MagicMock()
    mock_job.result.return_value = [mock_row]
    svc.client_us.query.return_value = mock_job

    alloc_id = svc._allocate_next_sponsor_id()
    assert alloc_id == "SP1860"
    assert re.fullmatch(r"SP\d{4}", alloc_id)

    # Verify query targeted raw_ingestion.sponsor_id_sequence
    call_sql = svc.client_us.query.call_args[0][0]
    assert "raw_ingestion.sponsor_id_sequence" in call_sql
    assert "BEGIN TRANSACTION" in call_sql
    assert "COMMIT TRANSACTION" in call_sql


def test_allocate_next_sponsor_id_retry_on_conflict():
    svc = _make_service()
    mock_conflict = Exception("409 Conflict: Concurrent transaction aborted")
    mock_row = SimpleNamespace(allocated_num=1861)
    mock_success = MagicMock()
    mock_success.result.return_value = [mock_row]

    # First call raises conflict, second call succeeds
    svc.client_us.query.side_effect = [mock_conflict, mock_success]

    alloc_id = svc._allocate_next_sponsor_id()
    assert alloc_id == "SP1861"
    assert svc.client_us.query.call_count == 2


def test_create_new_sponsor_allocates_durable_id():
    svc = _make_service()
    # Mock dictionary entries: brand not found
    svc.get_dictionary_entries = MagicMock(return_value=[])
    svc._allocate_next_sponsor_id = MagicMock(return_value="SP1865")

    mock_query_job = MagicMock()
    mock_query_job.result.return_value = []
    svc.client.query.return_value = mock_query_job

    res = svc.create_new_sponsor(
        normalized_name="Brand New Test Sponsor",
        industry="Technology",
        is_event=False,
        confirm_distinct=True,
    )

    assert res["status"] == "success"
    assert res["sponsor_id"] == "SP1865"
    assert svc._allocate_next_sponsor_id.called

    # Verify an insert query was executed with SP1865 in query parameters
    insert_calls = [
        call for call in svc.client.query.call_args_list
        if "INSERT INTO" in str(call[0][0])
    ]
    assert len(insert_calls) >= 1
    cfg = insert_calls[0][1].get("job_config")
    param_dict = {p.name: getattr(p, "value", getattr(p, "values", None)) for p in getattr(cfg, "query_parameters", [])}
    assert param_dict.get("assigned_id") == "SP1865"
    assert param_dict.get("true_name") == "Brand New Test Sponsor" or "Brand New Test Sponsor" in param_dict.get("combined", [])


def test_create_new_sponsor_deduplicates_existing():
    svc = _make_service()
    svc.get_dictionary_entries = MagicMock(return_value=[
        {
            "sponsor_id": "SP0123",
            "true_name": "Existing Brand",
            "normalized_name": "Existing Brand",
            "primary_industry": "Retail",
            "aliases": "",
            "aliases_list": [],
            "combined_pool": ["existing brand"],
            "industry": "Retail",
        }
    ])
    svc._allocate_next_sponsor_id = MagicMock()

    with pytest.raises(bqc.DuplicateSponsorConflictError):
        svc.create_new_sponsor(
            normalized_name="Existing Brand",
            industry="Retail",
            is_event=False,
            confirm_distinct=False,
        )

    assert not svc._allocate_next_sponsor_id.called
