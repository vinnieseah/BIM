MERGE `{target_table}` AS T
USING `{stage_table}` AS S
ON T.record_id = S.record_id
WHEN MATCHED THEN
  UPDATE SET
    source_platform = IF(ARRAY_LENGTH(S.source_platform) > 0, S.source_platform, T.source_platform),
    content_type = COALESCE(S.content_type, T.content_type),
    publisher = COALESCE(S.publisher, T.publisher),
    content_url = COALESCE(S.content_url, T.content_url),
    title = COALESCE(S.title, T.title),
    content_text = COALESCE(S.content_text, T.content_text),
    published_at = COALESCE(S.published_at, T.published_at),
    published_end = COALESCE(S.published_end, T.published_end),
    sponsors_raw = IF(ARRAY_LENGTH(S.sponsors_raw) > 0, S.sponsors_raw, T.sponsors_raw),
    media_urls = IF(ARRAY_LENGTH(S.media_urls) > 0, S.media_urls, T.media_urls),
    scraped_at = S.scraped_at,
    meta_details = IF(S.meta_details IS NOT NULL, STRUCT(
      COALESCE(S.meta_details.meta_ad_id, T.meta_details.meta_ad_id) AS meta_ad_id,
      COALESCE(S.meta_details.page_name, T.meta_details.page_name) AS page_name,
      COALESCE(S.meta_details.page_about, T.meta_details.page_about) AS page_about,
      COALESCE(S.meta_details.display_format, T.meta_details.display_format) AS display_format,
      COALESCE(S.meta_details.is_active, T.meta_details.is_active) AS is_active,
      IF(ARRAY_LENGTH(S.meta_details.publisher_platform) > 0, S.meta_details.publisher_platform, T.meta_details.publisher_platform) AS publisher_platform,
      COALESCE(S.meta_details.spend_json, T.meta_details.spend_json) AS spend_json,
      COALESCE(S.meta_details.reach_estimate_json, T.meta_details.reach_estimate_json) AS reach_estimate_json,
      S.meta_details.apify_dataset_id AS apify_dataset_id,
      S.meta_details.apify_run_id AS apify_run_id,
      S.meta_details.apify_task_id AS apify_task_id,
      S.meta_details.apify_actor_id AS apify_actor_id,
      S.meta_details.loaded_at AS loaded_at,
      S.meta_details.source_raw_json AS source_raw_json,
      IF(S.meta_details.is_active = TRUE, S.meta_details.loaded_at, T.meta_details.last_seen_active_at) AS last_seen_active_at,
      IF(S.meta_details.is_active = FALSE, S.meta_details.loaded_at, T.meta_details.inactive_detected_at) AS inactive_detected_at
    ), T.meta_details),
    related_content = IF(ARRAY_LENGTH(S.related_content) > 0, S.related_content, T.related_content)
WHEN NOT MATCHED THEN
  INSERT (record_id, source_platform, content_type, publisher, content_url, title, content_text, published_at, published_end, sponsors_raw, media_urls, scraped_at, meta_details, related_content)
  VALUES (S.record_id, S.source_platform, S.content_type, S.publisher, S.content_url, S.title, S.content_text, S.published_at, S.published_end, S.sponsors_raw, S.media_urls, S.scraped_at, S.meta_details, S.related_content)
