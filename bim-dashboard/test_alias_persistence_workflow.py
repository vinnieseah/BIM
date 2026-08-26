import uuid
import sys
from bigquery_client import BigQueryDataService, PROJECT_ID, DATASET_ID
from google.cloud import bigquery

def main():
    print("=" * 60)
    print("STARTING ALIAS PERSISTENCE & AUTOCOMPLETE VERIFICATION")
    print("=" * 60)

    bq = BigQueryDataService()
    test_id = uuid.uuid4().hex[:6]
    test_true_name = f"SGX_{test_id}"
    test_industry = "Financial Services (Banking, Insurance, FinTech)"
    initial_aliases = [f"Sgx Stock Exchange {test_id}", f"Singapore Exchange {test_id}"]

    try:
        # STEP 1: Create New Sponsor with Aliases
        print(f"\n[STEP 1] Creating new sponsor '{test_true_name}' with aliases: {initial_aliases}...")
        res = bq.create_new_sponsor(
            normalized_name=test_true_name,
            industry=test_industry,
            aliases=initial_aliases
        )
        print(f"API result: {res}")
        assert res["status"] == "success", f"Expected status 'success', got {res.get('status')}"
        assert res["true_name"] == test_true_name
        assert set(res["aliases"]) == set(initial_aliases), f"Aliases mismatch in response: {res['aliases']}"
        print("[PASS] Sponsor created and returned with expected aliases.")

        # STEP 2: BigQuery Direct Row Verification Query
        print(f"\n[STEP 2] Running BigQuery verification query on dictionary table...")
        verify_sql = f"""
        SELECT
            sponsor_id,
            true_name,
            aliases,
            primary_industry,
            combined_name_pool
        FROM `{PROJECT_ID}.{DATASET_ID}.dictionary`
        WHERE LOWER(true_name) = LOWER(@name)
        """
        cfg = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("name", "STRING", test_true_name)
        ])
        rows = list(bq.client.query(verify_sql, job_config=cfg).result())
        assert len(rows) == 1, f"Expected exactly 1 dictionary row, found {len(rows)}"
        row = rows[0]

        print(f"BigQuery row: sponsor_id={row.sponsor_id}, true_name='{row.true_name}', aliases={row.aliases}, combined_name_pool={row.combined_name_pool}")
        
        # Verify schema is array of strings
        assert isinstance(row.aliases, list), f"Expected aliases to be a list/ARRAY, got {type(row.aliases)}"
        assert isinstance(row.combined_name_pool, list), f"Expected combined_name_pool to be a list/ARRAY, got {type(row.combined_name_pool)}"
        
        # Check every visible alias exists in dictionary.aliases
        for a in initial_aliases:
            assert a in row.aliases, f"Alias '{a}' not found in dictionary.aliases {row.aliases}"
        
        # Check combined_name_pool contains canonical name + all aliases
        assert test_true_name in row.combined_name_pool, f"True name '{test_true_name}' not in combined_name_pool"
        for a in initial_aliases:
            assert a in row.combined_name_pool, f"Alias '{a}' not in combined_name_pool"
        
        print("[PASS] BigQuery persistence verified: schema is ARRAY<STRING> and contains all aliases.")

        # STEP 3: Autocomplete & Search Verification
        print(f"\n[STEP 3] Testing autocomplete / search with new aliases...")
        # Search by first alias
        s1 = bq.search_sponsors(initial_aliases[0])
        print(f"Search result for '{initial_aliases[0]}': {[m['true_name'] for m in s1[:3]]}")
        assert len(s1) > 0, "No search results returned for alias 1"
        assert s1[0]["true_name"] == test_true_name, f"Expected top match '{test_true_name}', got '{s1[0]['true_name']}'"

        # Search by second alias
        s2 = bq.search_sponsors(initial_aliases[1])
        print(f"Search result for '{initial_aliases[1]}': {[m['true_name'] for m in s2[:3]]}")
        assert len(s2) > 0, "No search results returned for alias 2"
        assert s2[0]["true_name"] == test_true_name, f"Expected top match '{test_true_name}', got '{s2[0]['true_name']}'"
        print("[PASS] Autocomplete / search immediately resolves new aliases to canonical sponsor.")

        # STEP 4: Update Existing Sponsor with Additional Aliases (Preserve & Merge)
        new_extra_alias = f"SGX Group {test_id}"
        print(f"\n[STEP 4] Updating existing sponsor with additional alias '{new_extra_alias}' and duplicate candidate...")
        res2 = bq.create_new_sponsor(
            normalized_name=test_true_name,
            industry=test_industry,
            aliases=[initial_aliases[0], new_extra_alias, "   ", test_true_name]
        )
        print(f"Update API result: {res2}")
        assert res2["is_existing"] is True
        expected_all_aliases = set(initial_aliases + [new_extra_alias])
        assert set(res2["aliases"]) == expected_all_aliases, f"Expected {expected_all_aliases}, got {res2['aliases']}"

        # Re-query BigQuery to ensure existing aliases were preserved and new one merged
        rows2 = list(bq.client.query(verify_sql, job_config=cfg).result())
        row2 = rows2[0]
        print(f"BigQuery row after merge: aliases={row2.aliases}, combined_name_pool={row2.combined_name_pool}")
        for a in expected_all_aliases:
            assert a in row2.aliases, f"Merged alias '{a}' missing from dictionary.aliases"
            assert a in row2.combined_name_pool, f"Merged alias '{a}' missing from combined_name_pool"
        print("[PASS] Existing aliases preserved and new aliases merged with deduplication.")

        # STEP 5: Search with the newly merged alias
        s3 = bq.search_sponsors(new_extra_alias)
        assert len(s3) > 0 and s3[0]["true_name"] == test_true_name, f"Search by merged alias failed: {s3}"
        print("[PASS] Merged alias search successfully resolved to canonical sponsor.")

    finally:
        # CLEANUP test sponsor
        print(f"\n[CLEANUP] Removing test sponsor '{test_true_name}'...")
        del_sql = f"DELETE FROM `{PROJECT_ID}.{DATASET_ID}.dictionary` WHERE LOWER(true_name) = LOWER(@name)"
        del_cfg = bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("name", "STRING", test_true_name)
        ])
        bq.client.query(del_sql, job_config=del_cfg).result()
        bq.invalidate_dictionary_cache()
        print("[CLEANUP] Test sponsor cleaned up and cache invalidated.")

    print("\n" + "=" * 60)
    print("ALL ALIAS WORKFLOW TESTS PASSED SUCCESSFULLY! [PASS]")
    print("=" * 60)

if __name__ == "__main__":
    main()
