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
    native_post_id = COALESCE(S.native_post_id, T.native_post_id),
    native_url = COALESCE(S.native_url, T.native_url),
    author_id = COALESCE(S.author_id, T.author_id),
    author_name = COALESCE(S.author_name, T.author_name),
    sponsorship_evidence = COALESCE(S.sponsorship_evidence, T.sponsorship_evidence),
    disclosure_type = COALESCE(S.disclosure_type, T.disclosure_type),
    campaign_id = COALESCE(S.campaign_id, T.campaign_id),
    package_id = COALESCE(S.package_id, T.package_id),
    related_content = IF(ARRAY_LENGTH(S.related_content) > 0, S.related_content, T.related_content)
WHEN NOT MATCHED THEN
  INSERT (
    record_id, source_platform, content_type, publisher, content_url, title, content_text,
    published_at, published_end, sponsors_raw, media_urls, scraped_at,
    native_post_id, native_url, author_id, author_name,
    sponsorship_evidence, disclosure_type, campaign_id, package_id,
    related_content
  )
  VALUES (
    S.record_id, S.source_platform, S.content_type, S.publisher, S.content_url, S.title, S.content_text,
    S.published_at, S.published_end, S.sponsors_raw, S.media_urls, S.scraped_at,
    S.native_post_id, S.native_url, S.author_id, S.author_name,
    S.sponsorship_evidence, S.disclosure_type, S.campaign_id, S.package_id,
    S.related_content
  )
