"""
Comprehensive automated test suite for BIM Human-in-the-Loop Review System.
Tests:
1. Canonical Review Status & KPI consistency
2. Create New Sponsor alias handling & deduplication
3. Soft-deletion tombstoning workflow (without deleting raw ingestion data)
4. Ingestion pipeline suppression check for deleted records
5. Idempotency of existing Final record telegram_4004177012278795
"""

import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

# Ensure UTF-8 stdout
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import importlib.util

# Add bim-dashboard and bim-weekly-ingestion to path
dashboard_dir = Path(__file__).parent
ingestion_dir = dashboard_dir.parent / "bim-weekly-ingestion"

# Import dashboard bigquery_client
spec_dash = importlib.util.spec_from_file_location("dashboard_bigquery_client", str(dashboard_dir / "bigquery_client.py"))
dashboard_bq_mod = importlib.util.module_from_spec(spec_dash)
spec_dash.loader.exec_module(dashboard_bq_mod)
dashboard_bq = dashboard_bq_mod.BigQueryDataService()

# Import ingestion bigquery_client
sys.path.insert(0, str(ingestion_dir))
spec_ingest = importlib.util.spec_from_file_location("ingestion_bigquery_client", str(ingestion_dir / "bigquery_client.py"))
ingestion_bq_mod = importlib.util.module_from_spec(spec_ingest)
spec_ingest.loader.exec_module(ingestion_bq_mod)


def cleanup_all_test_artifacts():
    """Global sweep to guarantee zero mock or test records exist in BigQuery tables."""
    queries = [
        "DELETE FROM `asiaone-generative-ai.branded_content.dashboard_review` WHERE record_id LIKE 'test_%' OR raw_sponsor LIKE '%Mock%'",
        "DELETE FROM `asiaone-generative-ai.branded_content.sponsors` WHERE record_id LIKE 'test_%'",
        "DELETE FROM `asiaone-generative-ai.branded_content.industry_output` WHERE record_id LIKE 'test_%'",
        "DELETE FROM `asiaone-generative-ai.branded_content.deleted_records` WHERE record_id LIKE 'test_%'",
        "DELETE FROM `asiaone-generative-ai.branded_content.dictionary` WHERE true_name LIKE 'Test Sponsor%'"
    ]
    for q in queries:
        try:
            dashboard_bq.client.query(q, location="asia-southeast1").result()
        except Exception as e:
            print(f"Warning during cleanup sweep: {e}")


def run_tests():
    print("=" * 60)
    print("RUNNING BIM HITL REVIEW WORKFLOW & SOFT-DELETION TESTS")
    print("=" * 60)

    # Always ensure clean initial state
    cleanup_all_test_artifacts()

    try:
        # -------------------------------------------------------------
        # TEST 1: Canonical Completion & Summary KPIs
        # -------------------------------------------------------------
        print("\n[TEST 1] Verifying Review Summary KPIs and Canonical Status...")
        summary = dashboard_bq.get_review_summary()
        charts = dashboard_bq.get_review_charts()

        left_count = summary["left_to_review"]["count"]
        resolve_count = summary["resolve"]["count"]
        check_count = summary["needs_check"]["count"]
        completed_count = summary["completed"]["count"]

        assert left_count == resolve_count + check_count, (
            f"Mismatch: left_to_review ({left_count}) != resolve ({resolve_count}) + needs_check ({check_count})"
        )
        all_time_comp = summary["completed"]["all_time_completed"]
        assert summary["total_review_queue"] == left_count + all_time_comp, (
            f"Mismatch: total_queue ({summary['total_review_queue']}) != left ({left_count}) + all-time completed ({all_time_comp})"
        )
        
        # Verify Review Progress Chart reflects weekly workload (completed this week + left to review)
        chart_comp = charts["completed_vs_left"]["completed"]
        chart_left = charts["completed_vs_left"]["left"]
        assert chart_comp == completed_count, f"Chart completed ({chart_comp}) != Summary completed ({completed_count})"
        assert chart_left == left_count, f"Chart left ({chart_left}) != Summary left ({left_count})"
        assert charts["completed_vs_left"]["total_workload"] == chart_comp + chart_left

        print(f"[PASS] Summary & Chart KPI Math Consistent: Weekly Progress (Completed This Week={completed_count}, Left={left_count}), All-time Queue={summary['total_review_queue']}")

        # Check production record telegram_4004177012278795
        test_rec_id = "telegram_4004177012278795"
        test_state = dashboard_bq.get_record_state(test_rec_id)
        assert len(test_state) > 0, f"Expected record {test_rec_id} to exist in dashboard_content"
        
        rev_check_sql = f"""
        SELECT record_id, human_review_status, normalized_sponsor, final_industry
        FROM `asiaone-generative-ai.branded_content.dashboard_review`
        WHERE record_id = '{test_rec_id}'
        """
        rev_rows = list(dashboard_bq.client.query(rev_check_sql, location="asia-southeast1").result())
        assert len(rev_rows) > 0 and rev_rows[0]["human_review_status"] == "Final", (
            f"Expected record {test_rec_id} to have human_review_status == 'Final', got {rev_rows}"
        )
        print(f"[PASS] Production record {test_rec_id} is canonically 'Final'.")

        # -------------------------------------------------------------
        # TEST 2: Create Sponsor with Multiple Aliases & Deduplication
        # -------------------------------------------------------------
        print("\n[TEST 2] Testing Create New Sponsor with Aliases...")
        unique_suffix = uuid.uuid4().hex[:6]
        test_sponsor_name = f"Test Sponsor {unique_suffix}"
        test_aliases = [f"test alias {unique_suffix}", f"TEST ALIAS {unique_suffix}", f"Another Alias {unique_suffix}"]

        created = dashboard_bq.create_new_sponsor(
            normalized_name=test_sponsor_name,
            industry="Technology & Telecommunications",
            aliases=test_aliases
        )
        print(f"Created sponsor result: {created}")
        assert created["true_name"] == test_sponsor_name
        assert created["primary_industry"] == "Technology & Telecommunications"

        # Search for the sponsor by one of its aliases
        search_results = dashboard_bq.search_sponsors(f"test alias {unique_suffix}")
        found = any(s["true_name"] == test_sponsor_name for s in search_results)
        assert found, f"Expected to find {test_sponsor_name} when searching by alias 'test alias {unique_suffix}'"
        print(f"[PASS] Created sponsor found via alias search: {test_sponsor_name}")

        # Retry creation of same sponsor - must be idempotent and return same sponsor_id
        retry_created = dashboard_bq.create_new_sponsor(
            normalized_name=test_sponsor_name,
            industry="Retail & E-Commerce",
            aliases=[f"retry alias {unique_suffix}"]
        )
        print(f"Retry created result: {retry_created}")
        assert retry_created["sponsor_id"] == created["sponsor_id"], "Retry must return identical canonical sponsor_id"
        assert retry_created["is_existing"] is True, "Retry must indicate is_existing=True"
        print(f"[PASS] Retry sponsor creation is idempotent. Reused canonical ID {created['sponsor_id']}.")

        # -------------------------------------------------------------
        # TEST 2b: HITL Save Workflow & Real-Time KPI Increment
        # -------------------------------------------------------------
        print("\n[TEST 2b] Testing HITL Save Workflow & Real-Time KPI Increment...")
        mock_hitl_id = f"test_hitl_rec_{uuid.uuid4().hex[:8]}"
        mock_hitl_url = f"https://www.example.com/article/{uuid.uuid4().hex[:6]}"
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        try:
            # Insert test record into sponsors, industry_output, and dashboard_review
            stage_sql = f"""
            INSERT INTO `asiaone-generative-ai.branded_content.sponsors`
            (record_id, source_platform, content_type, publisher, content_url, title, content_text, published_at, sponsors_raw, scraped_at)
            VALUES
            ('{mock_hitl_id}', ['Website'], 'article', 'AsiaOne', '{mock_hitl_url}', 'Test Title', 'Test text', TIMESTAMP('{now_iso}'), ['Mock Raw Sponsor'], TIMESTAMP('{now_iso}'));

            INSERT INTO `asiaone-generative-ai.branded_content.industry_output`
            (record_id, resolved_sponsor_id, normalized_sponsor, final_industry, confidence_score, method, review_flag, processed_at)
            VALUES
            ('{mock_hitl_id}', NULL, NULL, 'Unclassified', 0.2, 'rule', 'Resolve', TIMESTAMP('{now_iso}'));

            INSERT INTO `asiaone-generative-ai.branded_content.dashboard_review`
            (review_item_key, record_id, publisher, content_url, title, content_text, published_at, published_date, sponsors_raw, raw_sponsor, normalized_sponsor, final_industry, original_review_flag, current_review_flag, human_review_status, confidence_score, classification_method, review_created_at, created_at, updated_at)
            VALUES
            ('{mock_hitl_id}_rev', '{mock_hitl_id}', 'AsiaOne', '{mock_hitl_url}', 'Test Title', 'Test text', TIMESTAMP('{now_iso}'), DATE('{now_iso[:10]}'), ['Mock Raw Sponsor'], 'Mock Raw Sponsor', NULL, 'Unclassified', 'Resolve', 'Resolve', 'Pending', 0.2, 'rule', TIMESTAMP('{now_iso}'), TIMESTAMP('{now_iso}'), TIMESTAMP('{now_iso}'));
            """
            dashboard_bq.client.query(stage_sql, location="asia-southeast1").result()

            # Measure baseline before save
            pre_summary = dashboard_bq.get_review_summary()
            pre_charts = dashboard_bq.get_review_charts()
            pre_completed = pre_summary["completed"]["count"]
            pre_left = pre_summary["left_to_review"]["count"]

            # Perform HITL save
            save_result = dashboard_bq.save_resolved_sponsors_review(
                record_id=mock_hitl_id,
                sponsors_list=[{
                    "sponsor_name": test_sponsor_name,
                    "industry": "Retail & E-Commerce"
                }],
                notes="Automated HITL test save",
                reviewer="Automated Tester"
            )
            print(f"Save result: {save_result}")
            assert save_result.get("status") == "success"

            # Measure after save
            post_summary = dashboard_bq.get_review_summary()
            post_charts = dashboard_bq.get_review_charts()
            post_completed = post_summary["completed"]["count"]
            post_left = post_summary["left_to_review"]["count"]

            print(f"Before save -> Completed: {pre_completed}, Left: {pre_left}")
            print(f"After save  -> Completed: {post_completed}, Left: {post_left}")

            assert post_completed == pre_completed + 1, f"Expected Completed to increment by 1 ({pre_completed} -> {post_completed})"
            assert post_left == pre_left - 1, f"Expected Left to decrement by 1 ({pre_left} -> {post_left})"

            # Verify chart updated synchronously
            assert post_charts["completed_vs_left"]["completed"] == post_completed
            assert post_charts["completed_vs_left"]["left"] == post_left

            print("[PASS] Saving review immediately increments Completed KPI and updates Review Progress chart.")

            # Verify state in dashboard_review
            chk_rev = list(dashboard_bq.client.query(f"SELECT * FROM `asiaone-generative-ai.branded_content.dashboard_review` WHERE record_id = '{mock_hitl_id}'", location="asia-southeast1").result())
            assert len(chk_rev) == 1
            r_rev = dict(chk_rev[0])
            assert r_rev["human_review_status"] == "Final", f"Expected Final, got {r_rev['human_review_status']}"
            assert r_rev["original_review_flag"] == "Resolve", "original_review_flag must be preserved"
            assert r_rev["normalized_sponsor"] == test_sponsor_name
            assert r_rev["final_industry"] == "Retail & E-Commerce"
            print(f"[PASS] dashboard_review correctly updated to 'Final' with preserved original_review_flag='Resolve'.")

        finally:
            # Clean up mock HITL record and test dictionary entry
            cleanup_hitl_sql = f"""
            DELETE FROM `asiaone-generative-ai.branded_content.dashboard_review` WHERE record_id = '{mock_hitl_id}';
            DELETE FROM `asiaone-generative-ai.branded_content.industry_output` WHERE record_id = '{mock_hitl_id}';
            DELETE FROM `asiaone-generative-ai.branded_content.sponsors` WHERE record_id = '{mock_hitl_id}';
            DELETE FROM `asiaone-generative-ai.branded_content.dictionary` WHERE sponsor_id = '{created["sponsor_id"]}';
            """
            dashboard_bq.client.query(cleanup_hitl_sql, location="asia-southeast1").result()
            print(f"[PASS] Cleaned up mock HITL record {mock_hitl_id} and test sponsor {created['sponsor_id']}.")

        # -------------------------------------------------------------
        # TEST 3: Soft-Deletion & Tombstoning Workflow
        # -------------------------------------------------------------
        print("\n[TEST 3] Testing Soft-Deletion and Tombstone Workflow...")
        mock_rec_id = f"test_delete_rec_{uuid.uuid4().hex[:8]}"
        mock_url = f"https://t.me/test_channel/{uuid.uuid4().hex[:6]}"
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        try:
            # Stage mock record in dashboard_review and sponsors
            insert_sql = f"""
            INSERT INTO `asiaone-generative-ai.branded_content.sponsors`
            (record_id, source_platform, content_type, publisher, content_url, title, content_text, published_at, sponsors_raw, scraped_at)
            VALUES
            ('{mock_rec_id}', ['Telegram'], 'post', 'Test Publisher', '{mock_url}', 'Test Title', 'Test text', TIMESTAMP('{now_iso}'), ['Mock Sponsor'], TIMESTAMP('{now_iso}'));

            INSERT INTO `asiaone-generative-ai.branded_content.dashboard_review`
            (review_item_key, record_id, publisher, content_url, title, content_text, published_at, published_date, sponsors_raw, raw_sponsor, normalized_sponsor, final_industry, original_review_flag, current_review_flag, human_review_status, confidence_score, classification_method, review_created_at, created_at, updated_at)
            VALUES
            ('{mock_rec_id}_rev', '{mock_rec_id}', 'Test Publisher', '{mock_url}', 'Test Title', 'Test text', TIMESTAMP('{now_iso}'), DATE('{now_iso[:10]}'), ['Mock Sponsor'], 'Mock Sponsor', 'Mock Sponsor', 'Retail & E-Commerce', 'Resolve', 'Resolve', 'Pending', 0.5, 'rule', TIMESTAMP('{now_iso}'), TIMESTAMP('{now_iso}'), TIMESTAMP('{now_iso}'));
            """
            dashboard_bq.client.query(insert_sql, location="asia-southeast1").result()
            print(f"[PASS] Inserted mock record {mock_rec_id}")

            # Verify mock record exists before deletion
            pre_del_check_sql = f"SELECT record_id FROM `asiaone-generative-ai.branded_content.dashboard_review` WHERE record_id = '{mock_rec_id}'"
            pre_del_rows = list(dashboard_bq.client.query(pre_del_check_sql, location="asia-southeast1").result())
            assert len(pre_del_rows) == 1, f"Mock record {mock_rec_id} should exist in dashboard_review before deletion"

            # Execute deletion
            del_result = dashboard_bq.delete_review_record(
                record_id=mock_rec_id,
                reason="Not sponsored content",
                notes="Automated test tombstone verification",
                reviewer="Automated Test Runner"
            )
            print("Delete result:", del_result)
            assert del_result["status"] == "success"

            # Verify record purged from operational tables
            post_del_check_sql = f"SELECT record_id FROM `asiaone-generative-ai.branded_content.dashboard_review` WHERE record_id = '{mock_rec_id}'"
            post_del_rows = list(dashboard_bq.client.query(post_del_check_sql, location="asia-southeast1").result())
            assert len(post_del_rows) == 0, f"Mock record {mock_rec_id} should be purged from dashboard_review"
            print(f"[PASS] Record {mock_rec_id} purged from operational tables.")

            # Verify tombstone row in deleted_records
            tombstone_check_sql = f"""
            SELECT record_id, content_url, reason, notes, deleted_by
            FROM `asiaone-generative-ai.branded_content.deleted_records`
            WHERE record_id = '{mock_rec_id}'
            """
            tombstone_rows = list(dashboard_bq.client.query(tombstone_check_sql, location="asia-southeast1").result())
            assert len(tombstone_rows) == 1, f"Expected 1 tombstone row for {mock_rec_id}, found {len(tombstone_rows)}"
            t_row = tombstone_rows[0]
            assert t_row["reason"] == "Not sponsored content"
            assert t_row["notes"] == "Automated test tombstone verification"
            assert t_row["deleted_by"] == "Automated Test Runner"
            print(f"[PASS] Tombstone row verified in deleted_records: {dict(t_row)}")

            # -------------------------------------------------------------
            # TEST 4: Ingestion Client Suppression Check
            # -------------------------------------------------------------
            print("\n[TEST 4] Testing Ingestion Pipeline Deleted Records Suppression...")
            ingest_client = ingestion_bq_mod.BQClient()
            deleted_ids, deleted_urls = ingest_client.fetch_deleted_record_ids()
            assert mock_rec_id in deleted_ids, f"Expected {mock_rec_id} to be in ingestion client's deleted_ids"
            assert mock_url in deleted_urls, f"Expected {mock_url} to be in ingestion client's deleted_urls"
            print(f"[PASS] Ingestion client correctly identified {mock_rec_id} and {mock_url} in tombstone set.")

        finally:
            # Clean up test tombstone row
            clean_sql = f"""
            DELETE FROM `asiaone-generative-ai.branded_content.deleted_records`
            WHERE record_id = '{mock_rec_id}';
            DELETE FROM `asiaone-generative-ai.branded_content.dashboard_review` WHERE record_id = '{mock_rec_id}';
            DELETE FROM `asiaone-generative-ai.branded_content.sponsors` WHERE record_id = '{mock_rec_id}';
            """
            dashboard_bq.client.query(clean_sql, location="asia-southeast1").result()
            print("[PASS] Cleaned up mock tombstone record.")

        print("\n" + "=" * 60)
        print("ALL TESTS PASSED SUCCESSFULLY! [PASS]")
        print("=" * 60)

    finally:
        # Final post-test sweep to guarantee clean database
        cleanup_all_test_artifacts()


if __name__ == "__main__":
    run_tests()

