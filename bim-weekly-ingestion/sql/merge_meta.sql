MERGE `{target_table}` AS T
USING `{stage_table}` AS S
ON T.record_id = S.record_id
WHEN MATCHED THEN
  UPDATE SET
    meta_ad_id = COALESCE(S.meta_ad_id, T.meta_ad_id),
    page_name = COALESCE(S.page_name, T.page_name),
    page_about = COALESCE(S.page_about, T.page_about),
    display_format = COALESCE(S.display_format, T.display_format),
    is_active = COALESCE(S.is_active, T.is_active),
    publisher_platform = IF(ARRAY_LENGTH(S.publisher_platform) > 0, S.publisher_platform, T.publisher_platform),
    spend_json = COALESCE(S.spend_json, T.spend_json),
    reach_estimate_json = COALESCE(S.reach_estimate_json, T.reach_estimate_json),
    apify_dataset_id = S.apify_dataset_id,
    apify_run_id = S.apify_run_id,
    apify_task_id = S.apify_task_id,
    apify_actor_id = S.apify_actor_id,
    loaded_at = S.loaded_at,
    source_raw_json = S.source_raw_json,
    last_seen_active_at = IF(S.is_active = TRUE, S.loaded_at, T.last_seen_active_at),
    inactive_detected_at = IF(S.is_active = FALSE, S.loaded_at, T.inactive_detected_at)
WHEN NOT MATCHED THEN
  INSERT (record_id, meta_ad_id, page_name, page_about, display_format, is_active, publisher_platform, spend_json, reach_estimate_json, apify_dataset_id, apify_run_id, apify_task_id, apify_actor_id, loaded_at, source_raw_json, last_seen_active_at, inactive_detected_at)
  VALUES (S.record_id, S.meta_ad_id, S.page_name, S.page_about, S.display_format, S.is_active, S.publisher_platform, S.spend_json, S.reach_estimate_json, S.apify_dataset_id, S.apify_run_id, S.apify_task_id, S.apify_actor_id, S.loaded_at, S.source_raw_json, IF(S.is_active = TRUE, S.loaded_at, NULL), IF(S.is_active = FALSE, S.loaded_at, NULL))
