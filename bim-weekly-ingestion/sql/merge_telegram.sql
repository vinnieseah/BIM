MERGE `{target_table}` T
USING `{stage_table}` S
  ON T.post_id = S.post_id

WHEN MATCHED THEN UPDATE SET
  channel = S.channel,
  post_url = S.post_url,
  message_id = S.message_id,
  published_at = S.published_at,
  text = S.text,
  views = S.views,
  forwards = S.forwards,
  reactions_count = S.reactions_count,
  media_urls = S.media_urls,
  raw_data = S.raw_data,
  apify_task_id = S.apify_task_id,
  apify_run_id = S.apify_run_id,
  apify_dataset_id = S.apify_dataset_id,
  loaded_at = S.loaded_at

WHEN NOT MATCHED THEN INSERT (
  post_id,
  channel,
  post_url,
  message_id,
  published_at,
  text,
  views,
  forwards,
  reactions_count,
  media_urls,
  raw_data,
  apify_task_id,
  apify_run_id,
  apify_dataset_id,
  loaded_at
)
VALUES (
  S.post_id,
  S.channel,
  S.post_url,
  S.message_id,
  S.published_at,
  S.text,
  S.views,
  S.forwards,
  S.reactions_count,
  S.media_urls,
  S.raw_data,
  S.apify_task_id,
  S.apify_run_id,
  S.apify_dataset_id,
  S.loaded_at
)
