import re
"""Comprehensive tests for multiple direct parents, Core Dictionary lifecycle, automatic resolution, and analytics deduplication."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

DASHBOARD_DIR = Path(__file__).resolve().parents[1]
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))

import app as dashboard_app  # noqa: E402
import bigquery_client as bqc  # noqa: E402
import migrations  # noqa: E402


def _make_row(**kwargs):
    return SimpleNamespace(**kwargs)


def _mock_query_result(rows):
    job = MagicMock()
    job.result.return_value = rows
    return job


def _make_service():
    with patch.object(bqc.BigQueryDataService, "_init_client", return_value=MagicMock()):
        return bqc.BigQueryDataService()


class TestEntityValidationAndNormalization:
    def test_coerce_entity_type_and_is_event_consistency(self):
        assert bqc._coerce_entity_type("EVENT", None) == ("EVENT", True)
        assert bqc._coerce_entity_type(None, True) == ("EVENT", True)
        assert bqc._coerce_entity_type("COMPANY", False) == ("COMPANY", False)
        assert bqc._coerce_entity_type("government_agency", None) == ("GOVERNMENT_AGENCY", False)

        with pytest.raises(ValueError, match="Unsupported entity_type"):
            bqc._coerce_entity_type("FICTIONAL_TYPE", False)
        with pytest.raises(ValueError, match="requires is_event to be true"):
            bqc._coerce_entity_type("EVENT", False)
        with pytest.raises(ValueError, match="cannot have is_event=true"):
            bqc._coerce_entity_type("COMPANY", True)

    def test_deterministic_text_normalization_and_token_eligibility(self):
        assert bqc._normalize_match_text("Game On, Dreamers!") == "game on dreamers"
        assert bqc._normalize_match_text("  Game  On   Dreamers ") == "game on dreamers"
        assert bqc._normalize_match_text("AT&T") == "at and t"
        assert bqc._normalize_match_text("AT & T") == "at and t"
        assert bqc._normalize_match_text("Café Rouge") == "café rouge"
        assert bqc._normalize_match_text("DRUM TAO 2026 – Beyond the Best") == "drum tao 2026 beyond the best"

        # Ambiguous short or generic tokens must never auto-resolve
        assert bqc._is_auto_resolve_token_eligible("G.O.D") is False
        assert bqc._is_auto_resolve_token_eligible("SG") is False
        assert bqc._is_auto_resolve_token_eligible("Event") is False
        assert bqc._is_auto_resolve_token_eligible("Game On Dreamers") is True
        assert bqc._is_auto_resolve_token_eligible("DRUM TAO") is True


class TestMultiParentValidation:
    def test_normalize_parent_specs_rejects_duplicates(self):
        svc = _make_service()
        with pytest.raises(ValueError, match="Duplicate parent assignment"):
            svc._normalize_parent_specs(parent_ids=["SP0001", "SP0001"])

        specs = svc._normalize_parent_specs(
            parents=[
                {"parent_sponsor_id": "SP0002", "relationship_type": "ORGANISED_BY"},
                {"parent_sponsor_id": "SP0003", "relationship_type": "ORGANISED_BY"},
            ]
        )
        assert len(specs) == 2
        assert [s["parent_sponsor_id"] for s in specs] == ["SP0002", "SP0003"]

    def test_validate_direct_parents_rejects_self_missing_and_cycles(self):
        svc = _make_service()
        dict_rows = [
            _make_row(sponsor_id="SP0100", true_name="Event Child", primary_industry="Entertainment, Media & Gaming", subsumed_under_id=None, parent_ids=[]),
            _make_row(sponsor_id="SP0101", true_name="Organiser A", primary_industry="Entertainment, Media & Gaming", subsumed_under_id=None, parent_ids=["SP0100"]),
            _make_row(sponsor_id="SP0102", true_name="Organiser B", primary_industry="Entertainment, Media & Gaming", subsumed_under_id=None, parent_ids=[]),
        ]

        svc.client.query.return_value = _mock_query_result(dict_rows)
        # Self-parenting
        with pytest.raises(ValueError, match="own parent"):
            svc._validate_direct_parents("SP0100", [{"parent_sponsor_id": "SP0100", "relationship_type": "OWNED_BY", "verification_status": "VERIFIED"}])

        # Invalid/nonexistent parent ID
        with pytest.raises(ValueError, match="Invalid parent ID"):
            svc._validate_direct_parents("SP0100", [{"parent_sponsor_id": "SP9999", "relationship_type": "OWNED_BY", "verification_status": "VERIFIED"}])

        # Circular assignment (SP0101 already has parent SP0100, so assigning SP0101 as parent of SP0100 cycles)
        with pytest.raises(ValueError, match="Circular parent assignment"):
            svc._validate_direct_parents("SP0100", [{"parent_sponsor_id": "SP0101", "relationship_type": "ORGANISED_BY", "verification_status": "VERIFIED"}])

        # Valid assignment (SP0102 has no cycle with SP0100)
        res = svc._validate_direct_parents("SP0100", [{"parent_sponsor_id": "SP0102", "relationship_type": "ORGANISED_BY", "verification_status": "VERIFIED"}])
        assert len(res) == 1
        assert res[0]["parent_sponsor_id"] == "SP0102"
        assert res[0]["relationship_type"] == "ORGANISED_BY" 

    def test_add_and_remove_entity_parent(self):
        svc = _make_service()
        # Add parent when child already has that parent -> rejected
        svc.client.query.return_value = _mock_query_result([_make_row(sponsor_id="SP0001", is_event=False, parent_ids=["SP0002"])])
        with pytest.raises(ValueError, match="already linked"):
            svc.add_entity_parent("SP0001", "SP0002")

        # Valid remove removes only that link via transaction
        svc.client.query.side_effect = [
            _mock_query_result([]),  # tx DELETE + UPDATE
            _mock_query_result([_make_row(combined_mtime=123)]),  # mtime
            _mock_query_result([  # get_dictionary_entries
                _make_row(
                    sponsor_id="SP0001",
                    true_name="DRUM TAO 2026 – Beyond the Best",
                    primary_industry="Entertainment, Media & Gaming",
                    aliases=[],
                    aliases_str="",
                    combined_name_pool=["DRUM TAO 2026 – Beyond the Best"],
                    subsumed_under_id="SP0003",
                    is_event=True,
                    entity_type="EVENT",
                    legal_name=None,
                    sub_industry=None,
                    verification_status="VERIFIED",
                    supporting_evidence=None,
                    updated_at=None,
                    rel_parent_ids=["SP0003"],
                    rel_parents=[_make_row(sponsor_id="SP0003", true_name="Sliding Doors Entertainment Pte. Ltd.", primary_industry="Entertainment, Media & Gaming", relationship_type="ORGANISED_BY", verification_status="VERIFIED", supporting_evidence="")],
                ),
                _make_row(
                    sponsor_id="SP0003",
                    true_name="Sliding Doors Entertainment Pte. Ltd.",
                    primary_industry="Entertainment, Media & Gaming",
                    aliases=[],
                    aliases_str="",
                    combined_name_pool=["Sliding Doors Entertainment Pte. Ltd."],
                    subsumed_under_id=None,
                    is_event=False,
                    entity_type="COMPANY",
                    legal_name=None,
                    sub_industry=None,
                    verification_status="VERIFIED",
                    supporting_evidence=None,
                    updated_at=None,
                    rel_parent_ids=[],
                    rel_parents=[],
                ),
            ]),
            _mock_query_result([_make_row(combined_mtime=123)]),
            _mock_query_result([]),  # audit log
        ]
        # In consolidated 3-table architecture, remove_entity_parent checks current parent_ids on dictionary first
        svc.client.query.side_effect = [
            _mock_query_result([_make_row(parent_ids=["SP0002", "SP0003"])]),  # chk_sql
            _mock_query_result([]),  # tx update
            _mock_query_result([]),  # audit log
            _mock_query_result([  # get_dictionary_entries
                _make_row(
                    sponsor_id="SP0001",
                    true_name="DRUM TAO 2026 – Beyond the Best",
                    primary_industry="Entertainment, Media & Gaming",
                    aliases=[],
                    aliases_str="",
                    combined_name_pool=["DRUM TAO 2026 – Beyond the Best"],
                    subsumed_under_id="SP0003",
                    is_event=True,
                    entity_type="EVENT",
                    legal_name=None,
                    sub_industry=None,
                    verification_status="VERIFIED",
                    supporting_evidence=None,
                    updated_at=None,
                    rel_parent_ids=["SP0003"],
                    rel_parents=[_make_row(sponsor_id="SP0003", true_name="Sliding Doors Entertainment Pte. Ltd.", primary_industry="Entertainment, Media & Gaming", relationship_type="ORGANISED_BY", verification_status="VERIFIED", supporting_evidence="")],
                ),
                _make_row(
                    sponsor_id="SP0003",
                    true_name="Sliding Doors Entertainment Pte. Ltd.",
                    primary_industry="Entertainment, Media & Gaming",
                    aliases=[],
                    aliases_str="",
                    combined_name_pool=["Sliding Doors Entertainment Pte. Ltd."],
                    subsumed_under_id=None,
                    is_event=False,
                    entity_type="COMPANY",
                    legal_name=None,
                    sub_industry=None,
                    verification_status="VERIFIED",
                    supporting_evidence=None,
                    updated_at=None,
                    rel_parent_ids=[],
                    rel_parents=[],
                ),
            ]),
            _mock_query_result([_make_row(combined_mtime=124)]),
        ]
        rem = svc.remove_entity_parent("SP0001", "SP0002")
        assert len(rem) == 1
        assert rem[0]["sponsor_id"] == "SP0003"


class TestAutoResolutionEngine:
    def test_unambiguous_match_skips_ambiguous_and_short_aliases(self):
        svc = _make_service()
        dict_entries = [
            {
                "sponsor_id": "SP1855",
                "true_name": "Game On, Dreamers!",
                "primary_industry": "Entertainment, Media & Gaming",
                "aliases_list": ["Game On Dreamers", "GameOn Dreamers", "G.O.D", "Shared Alias"],
            },
            {
                "sponsor_id": "SP1900",
                "true_name": "Other Co",
                "primary_industry": "Others",
                "aliases_list": ["Shared Alias"],  # cross-entity collision!
            },
        ]
        cand_rows = [
            # Exact normalized canonical match -> auto-resolve
            _make_row(record_id="rec_1", review_item_key="rec_1|Game On Dreamers", dr_norm="Game On Dreamers", dr_raw="Game On, Dreamers!", io_norm="Game On Dreamers", sponsors_raw=["Game On, Dreamers!"], dr_cnt=1),
            # Exact alias match -> auto-resolve
            _make_row(record_id="rec_2", review_item_key="rec_2|GameOn Dreamers", dr_norm="GameOn Dreamers", dr_raw="", io_norm="", sponsors_raw=[], dr_cnt=1),
            # Short alias <= 3 chars -> must NOT auto-resolve
            _make_row(record_id="rec_3", review_item_key="rec_3|G.O.D", dr_norm="G.O.D", dr_raw="G.O.D", io_norm="", sponsors_raw=["G.O.D"], dr_cnt=1),
            # Colliding alias across 2 entities -> must be skipped & flagged
            _make_row(record_id="rec_4", review_item_key="rec_4|Shared Alias", dr_norm="Shared Alias", dr_raw="", io_norm="", sponsors_raw=[], dr_cnt=1),
        ]

        with patch.object(svc, "get_dictionary_entries", return_value=dict_entries):
            svc.client.query.return_value = _mock_query_result(cand_rows)
            res = svc.auto_resolve_matching_records(dry_run=True)

        assert res["auto_resolved_count"] == 2
        assert res["auto_resolved_record_ids"] == ["rec_1", "rec_2"]
        assert res["flagged_ambiguous_count"] == 1  # rec_4 flagged; rec_3 ignored for short alias

    def test_auto_resolve_sql_protects_already_resolved_records(self):
        svc = _make_service()
        dict_entries = [{
            "sponsor_id": "SP1855",
            "true_name": "Game On, Dreamers!",
            "primary_industry": "Entertainment, Media & Gaming",
            "aliases_list": ["Game On Dreamers"],
        }]
        cand_rows = [
            _make_row(record_id="rec_10", review_item_key="rec_10|Game On Dreamers", dr_norm="Game On Dreamers", dr_raw="", io_norm="", sponsors_raw=[], dr_cnt=1),
        ]
        captured_sql = []

        def _capture_query(sql, job_config=None):
            captured_sql.append(sql)
            if "resolved_sponsor_id IS NULL" in sql or "unres_candidates" in sql or "dr_unres" in sql:
                return _mock_query_result(cand_rows)
            return _mock_query_result([])

        svc.client.query.side_effect = _capture_query
        with patch.object(svc, "get_dictionary_entries", return_value=dict_entries):
            res = svc.auto_resolve_matching_records(dry_run=False)

        assert res["auto_resolved_count"] == 1
        apply_sql = [s for s in captured_sql if "industry_output" in s and "MERGE" in s][0]
        assert "T.resolved_sponsor_id IS NULL OR TRIM(T.resolved_sponsor_id) = ''" in apply_sql


class TestAnalyticsAndMigrationsMultiParent:
    def test_analytics_deduplication_and_multi_parent_sql(self):
        svc = _make_service()
        executed_sql = []

        def _mock_query(sql, job_config=None):
            executed_sql.append(sql)
            if "curr_sponsored_content" in sql:
                return _mock_query_result([_make_row(
                    curr_sponsored_content=1, prev_sponsored_content=0,
                    curr_sponsored_packages=0, prev_sponsored_packages=0,
                    curr_unique_sponsors=2, prev_unique_sponsors=0,
                    multi_sponsor_count=0, curr_publishers_reached=1,
                    total_monitored_publishers=9, curr_industries_represented=1,
                    total_tracked_industries=22,
                )])
            if "selected_kpis" in sql:
                return _mock_query_result([_make_row(
                    top_publishers=[_make_row(publisher="Mothership", count=1, percentage=100.0)],
                    top_industries=[],
                    kpis=_make_row(total_content=1, total_packages=0, total_sponsors=2),
                    top_companies=[
                        _make_row(name="Sliding Doors Entertainment Pte. Ltd.", count=1, publishers_used=1, package_count=0),
                        _make_row(name="Tao Entertainment Co., Ltd.", count=1, publishers_used=1, package_count=0),
                    ],
                    format_mix=[_make_row(format="Article", count=1)],
                )])
            return _mock_query_result([])

        svc.client.query.side_effect = _mock_query
        filters = {"sponsor_view": "parent_groups"}
        kpi = svc.get_kpi_summary(filters)
        assert kpi["sponsored_content"]["exact"] == 1
        assert kpi["unique_sponsors"]["exact"] == 2
        pub = svc.get_publisher_analysis(filters, selected_publisher="Mothership")
        assert pub["metrics"]["sponsored_content"] == 1
        assert len(pub["profile"]["top_companies"]) == 2
        assert all(c["count"] == 1 for c in pub["profile"]["top_companies"])

        # Ensure per-group UNNEST happens only for group breakdowns while COUNT(DISTINCT record_id) protects totals
        assert any("reporting_group_names" in s and "COUNT(DISTINCT record_id)" in s for s in executed_sql)

    def test_migration_view_sql_has_multi_parent_arrays_without_row_multiplication(self):
        sql = migrations.build_v_dashboard_content_sql("proj", "ds")
        assert "parent_lookup AS" in sql
        assert "parent_ids" in sql
        assert "reporting_group_ids" in sql
        assert "reporting_group_names" in sql
        # Aggregates parent_lookup from dictionary.parent_ids per child_sponsor_id, never 1-to-N base row multiplication
        assert "GROUP BY child.sponsor_id" in sql


class TestCoreDictionaryAndReviewAPIs:
    def test_dictionary_and_review_routes_work_end_to_end(self):
        client = TestClient(dashboard_app.app)

        # Page route serves dictionary.html with nav link
        page_resp = client.get("/dictionary")
        assert page_resp.status_code == 200
        assert "Core Dictionary" in page_resp.text
        assert f"dictionary.js?v={dashboard_app.BUILD_VERSION}" in page_resp.text

        # Multi-parent entity response includes parent_ids array
        mock_ent = {
            "sponsor_id": "SP1856",
            "true_name": "DRUM TAO 2026 – Beyond the Best",
            "entity_type": "EVENT",
            "is_event": True,
            "primary_industry": "Entertainment, Media & Gaming",
            "parent_ids": ["SP1857", "SP1858"],
            "parent_names": ["Tao Entertainment Co., Ltd.", "Sliding Doors Entertainment Pte. Ltd."],
            "parents": [
                {"sponsor_id": "SP1857", "true_name": "Tao Entertainment Co., Ltd.", "relationship_type": "ORGANISED_BY"},
                {"sponsor_id": "SP1858", "true_name": "Sliding Doors Entertainment Pte. Ltd.", "relationship_type": "ORGANISED_BY"},
            ],
        }
        with patch.object(dashboard_app.bq_service, "get_dictionary_entity", return_value=mock_ent):
            res = client.get("/api/dictionary/SP1856")
            assert res.status_code == 200
            body = res.json()
            assert body["parent_ids"] == ["SP1857", "SP1858"]
            assert body["entity_type"] == "EVENT"
            assert body["is_event"] is True

        # Parent addition & rejection surface 400 cleanly
        with patch.object(dashboard_app.bq_service, "add_entity_parent", side_effect=ValueError("cannot be assigned as its own parent")):
            bad_res = client.post("/api/dictionary/SP1856/parents", json={"parent_sponsor_id": "SP1856"})
            assert bad_res.status_code == 400
            assert "own parent" in bad_res.json()["detail"]


class TestDictionaryLifecycleAndSafety:
    def test_update_entity_propagates_metadata_and_runs_auto_resolve(self):
        svc = _make_service()
        base_entry = {
            "sponsor_id": "SP1855",
            "true_name": "Game On Dreamers",
            "primary_industry": "Entertainment, Media & Gaming",
            "aliases_list": ["Game On"],
            "is_event": True,
            "entity_type": "EVENT",
            "legal_name": "",
            "sub_industry": "",
            "verification_status": "VERIFIED",
            "supporting_evidence": "",
            "parent_ids": [],
            "parent_names": [],
            "parents": [],
        }
        updated_entry = dict(base_entry, true_name="Game On, Dreamers!", aliases_list=["Game On Dreamers"])
        captured_sql = []

        def _q(sql, job_config=None):
            captured_sql.append(sql)
            return _mock_query_result([])

        svc.client.query.side_effect = _q
        with patch.object(svc, "get_dictionary_entries", side_effect=[
            [base_entry],
            [updated_entry],
        ]), patch.object(svc, "get_dictionary_entity", return_value=updated_entry), patch.object(
            svc, "auto_resolve_matching_records", return_value={"auto_resolved_count": 3, "auto_resolved_record_ids": ["r1", "r2", "r3"], "flagged_ambiguous_count": 0}
        ) as mock_auto:
            res = svc.update_dictionary_entity(
                "SP1855",
                {"true_name": "Game On, Dreamers!", "aliases": ["Game On Dreamers"], "entity_type": "EVENT", "is_event": True},
                propagate_metadata=True,
                run_auto_resolve=True,
            )

        assert res["auto_resolved_count"] == 3
        mock_auto.assert_called_once_with(target_sponsor_ids=["SP1855"], actor="dictionary_user")
        assert any("UPDATE" in s and "industry_output" in s for s in captured_sql)

    def test_delete_dictionary_entity_requires_valid_mode_and_preserves_raw_sponsors(self):
        svc = _make_service()
        with pytest.raises(ValueError, match="unresolve"):
            svc.delete_dictionary_entity("SP1855", mode="wipe_everything")

        captured_sql = []
        svc.client.query.side_effect = lambda sql, job_config=None: (captured_sql.append(sql), _mock_query_result([]))[1]
        with patch.object(svc, "get_dictionary_entries", return_value=[{"sponsor_id": "SP1855", "true_name": "Test"}]):
            res = svc.delete_dictionary_entity("SP1855", mode="unresolve")

        assert res["mode"] == "unresolve"
        assert res["deleted_sponsor_id"] == "SP1855"
        # Must NEVER delete from raw sponsors table
        assert not any(re.search(r"DELETE\s+FROM\s+.*\.sponsors`?", s, re.IGNORECASE) for s in captured_sql)
        assert any("review_flag = 'Resolve'" in s for s in captured_sql)

    def test_merge_dictionary_entities_combines_aliases_and_parents(self):
        svc = _make_service()
        target = {
            "sponsor_id": "SP2000", "true_name": "Target Co", "primary_industry": "Retail & E-Commerce",
            "aliases_list": ["Target Brand"], "is_event": False,
            "parents": [{"sponsor_id": "SP2010", "true_name": "Parent A", "relationship_type": "OWNED_BY", "verification_status": "VERIFIED", "supporting_evidence": ""}],
        }
        src = {
            "sponsor_id": "SP2001", "true_name": "Source Alias Co", "primary_industry": "Retail & E-Commerce",
            "aliases_list": ["Source Old"], "is_event": False,
            "parents": [{"sponsor_id": "SP2011", "true_name": "Parent B", "relationship_type": "OPERATED_BY", "verification_status": "VERIFIED", "supporting_evidence": ""}],
        }
        svc.client.query.return_value = _mock_query_result([])
        with patch.object(svc, "get_dictionary_entries", return_value=[target, src]), patch.object(
            svc, "set_entity_parents"
        ) as mock_set_parents, patch.object(
            svc, "auto_resolve_matching_records", return_value={"auto_resolved_count": 1, "auto_resolved_record_ids": ["r9"]}
        ), patch.object(svc, "get_dictionary_entity", return_value=dict(target, parent_ids=["SP2010", "SP2011"])):
            res = svc.merge_dictionary_entities(["SP2001"], "SP2000")

        assert res["merged_source_ids"] == ["SP2001"]
        assert res["parent_ids"] == ["SP2010", "SP2011"]
        mock_set_parents.assert_called_once()
        passed_parents = mock_set_parents.call_args.kwargs["parents"]
        assert {p["sponsor_id"] for p in passed_parents} == {"SP2010", "SP2011"}
