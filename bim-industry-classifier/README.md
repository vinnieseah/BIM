# BIM Industry Classifier

Standardise sponsor names and assign industries for branded / sponsored content.

## Pipeline
- Stage 1 exact sponsor match against BigQuery `branded_content.dictionary` (false exact matches must stay **0**)
- Stage 2 hybrid retrieval: dense + sparse embeddings in Qdrant, CrossEncoder rerank
- Stage 3 Gemini + Google Search grounding for standardisation / industry validation, constrained to dictionary `New Sector` labels
- **Input:** BigQuery `branded_content.sponsors` (`BQ_ROW_LIMIT`; one pipeline row per sponsor in `sponsors_raw`)
- **Dictionary:** BigQuery `branded_content.dictionary` (Context Rules optional from local Excel)
- **Outputs:** `output/industry_output.csv` and append to BigQuery `branded_content.industry_output`

### Review scoring
| Flag | Meaning |
|------|---------|
| No Review | High-confidence dictionary / prediction path |
| Check | Needs review (new sponsor, alias, etc.) |
| Resolve | Missing or low-confidence commercial sponsor |

Confidence thresholds (`config/dictionary.toml`): Resolve &lt; **0.60**, No Review ≥ **0.80**.

## Models

| Role | Model |
|------|--------|
| Dense embeddings | `all-MiniLM-L6-v2` |
| Sparse embeddings | `Qdrant/bm25` |
| Reranker | `Alibaba-NLP/gte-reranker-modernbert-base` |
| LLM | `gemini-2.5-flash-lite` (constructor default) |
| Grounding | Gemini Google Search |

## Structure

```
project/
├── agents/                 # standardisation, industry, dictionary, cache, input_adapters
├── scripts/                # prepare_input, run_pipeline
├── config/                 # dictionary.toml
├── data/                   # Dictionary.xlsx, prelim_data.xlsx, reference/, runtime/
├── tests/
├── output/                 # industry_output.csv
├── requirements.txt
└── README.md
```

## Install

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

## Environment

Set in `.env` (or your shell):

- `GCLOUD_PROJECT` (optional; BQ project is also in `dictionary.toml`)
- `GOOGLE_APPLICATION_CREDENTIALS` — path to the `asiaone-generative-ai` service-account JSON

## BigQuery

Configured in `config/dictionary.toml`:

| Setting | Value |
|---------|--------|
| Project | `asiaone-generative-ai` |
| Read content | `branded_content.sponsors` |
| Read dictionary | `branded_content.dictionary` |
| Write | `branded_content.industry_output` (append after each run) |
| Row limit | `BQ_ROW_LIMIT` (`0` = all) |

### Input mapping (`sponsors` → Prelim)

| BQ field | Prelim / pipeline |
|----------|-------------------|
| `sponsors_raw` ARRAY e.g. `['Visa', 'Sony']` | Exploded → one row per sponsor (`Extracted Sponsor`) |
| `record_id` | `Record ID` |
| `title` else `content_text` | `Topic` |
| `content_url` | `URL` |
| `publisher` | `Publisher` |
| `source_platform` ARRAY (else `content_type`) | `Source Channel` (joined with ` | `) |
| `published_at` | Publication Month/Year/Date/Time |

### Output schema (`industry_output`)

| Column | Source |
|--------|--------|
| `output_id` | UUID per row |
| `record_id` | input `record_id` |
| `resolved_sponsor_id` | dictionary Sponsor ID (when matched) |
| `normalized_sponsor` | canonical sponsor name |
| `final_industry` | predicted industry (dictionary `New Sector` only) |
| `confidence_score` | classification confidence |
| `review_flag` | No Review / Check / Resolve |
| `method` | pipeline source (e.g. `stage1_exact`) |
| `processed_at` | run timestamp |

Grain: one row per `(record_id, sponsor)`.

## Commands

```powershell
python scripts/run_pipeline.py
python scripts/run_pipeline.py --skip-bq-upload
python scripts/run_pipeline.py --skip-prepare
python scripts/run_pipeline.py --input path\to\your_data.xlsx
python scripts/prepare_input.py
```
