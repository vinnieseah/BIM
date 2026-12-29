from google.cloud import bigquery

client = bigquery.Client(project="asiaone-generative-ai", location="asia-southeast1")

q = """
SELECT record_id, title, publisher, classifications
FROM `asiaone-generative-ai.branded_content.sponsors`
WHERE EXISTS (
    SELECT 1 FROM UNNEST(classifications) c
    WHERE c.resolved_sponsor_id IN ('SP1965', 'SP1966', 'SP1967', 'SP1968', 'SP1969', 'SP1970')
       OR LOWER(c.normalized_sponsor) IN ('spdr gold shares', 'weride', 'st engineering', 'virgin galactic', 'keretapi tanah melayu berhad', 'chin mee chin')
)
"""
rows = list(client.query(q).result())
print("Placements matching SP1965-SP1970:", len(rows))
for r in rows:
    print(r)
