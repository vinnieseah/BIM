# BIM V2.2 Industry Classifier

Standardizes sponsor names and assigns authoritative BigQuery dictionary industries for branded and sponsored content collected from 9 websites and Telegram.

## Pipeline Architecture (`BIMV22Matcher`)
- **Entrypoint:** `pipeline.py` (Cloud Run Job `bim-industry-classifier`, `ONLY_UNCLASSIFIED=true` by default)
- **Tier 1:** Safe exact matching, Unicode/punctuation normalization, and contextual disambiguation (e.g., `Home Team` → MHA `SP0209`, `ActiveSG` → Sport Singapore `SP0250`)
- **Tier 2 / 3:** Canonical/alias exact match, corporate/country suffix stripping, guarded space/compound sponsor splitting
- **Tier 4:** Guarded RapidFuzz fuzzy similarity
- **Tier 5:** Canonical URL domain extraction & missing sponsor recovery via Gemini 2.5 Flash (preserving original `sponsors_raw` provenance)
- **Tier 6:** Grounded Vertex AI (`gemini-2.5-flash`) + Google Search Grounding for dictionary/new-entity research constrained to authoritative dictionary sectors
- **Tier 7:** Unresolved fallback routed to `branded_content.dashboard_review` for Human Review
- **Inputs:** BigQuery `branded_content.sponsors` (`2026-01-01 SGT` onward) and `branded_content.dictionary`
- **Outputs:** Atomic transaction to `branded_content.industry_output` + idempotent `MERGE` to `branded_content.dashboard_review`

## Structure

```text
bim-industry-classifier/
├── agents/
│   ├── bim_v2_2_engine.py     # BIMV22Matcher tiers 1-7 & canonical URL recovery
│   ├── bim_v2_2_pipeline.py   # Batch helper & review grouping keys
│   └── input_adapters.py      # BigQuery row normalization & schemas
├── deploy/
│   └── deploy.sh              # Cloud Build + @sha256 immutable Cloud Run Job deploy
├── tests/                     # 26 unit & integration tests
├── pipeline.py                # Cloud Run Job entrypoint
├── Dockerfile                 # Clean V2.2 container build
└── requirements.cloud.txt     # Minimal cloud runtime dependencies
```

## Run Tests

```bash
pytest tests -v
```
