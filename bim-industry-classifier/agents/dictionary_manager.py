import os
# HuggingFace: download raw files instead of Windows symlinks
os.environ["HF_HUB_DISABLE_SYMLINKS_FILTER"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
# ModernBert applies @torch.compile; inductor then opens UTF-8 .jinja templates
# with the Windows locale (cp936/GBK) and crashes. Force UTF-8 for default opens.
try:
    import locale as _locale

    def _utf8_encoding(*args, **kwargs):
        return "utf-8"

    _locale.getpreferredencoding = _utf8_encoding  # type: ignore[assignment]
    if hasattr(_locale, "getencoding"):
        _locale.getencoding = _utf8_encoding  # type: ignore[attr-defined]
except Exception:
    pass

import logging
import random
import re
import tomllib
from typing import List, Dict, Any, Tuple, Optional

import numpy as np
import pandas as pd
from fastembed import SparseTextEmbedding
from pathlib import Path
from qdrant_client import QdrantClient, models
from qdrant_client.models import Distance, VectorParams, SparseVectorParams
from sentence_transformers import SentenceTransformer, CrossEncoder

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
with open(PROJECT_ROOT / "config" / "dictionary.toml", "rb") as f:
    config = tomllib.load(f)

COLLECTION_NAME = config["COLLECTION_NAME"]
DENSE_MODEL_NAME = config["DENSE_MODEL_NAME"]
SPARSE_MODEL_NAME = config["SPARSE_MODEL_NAME"]
DENSE_VECTOR_SIZE = config["DENSE_VECTOR_SIZE"]
CROSSENCODER_NAME = config.get(
    "CROSSENCODER_NAME", "Alibaba-NLP/gte-reranker-modernbert-base"
)
SCHEMA_FIELDS_TYPE = config["SCHEMA_FIELDS_TYPE"]
DICTIONARY_EXCEL_PATH = str(
    (PROJECT_ROOT / config["DICTIONARY_EXCEL_PATH"]).resolve()
    if not os.path.isabs(config["DICTIONARY_EXCEL_PATH"])
    else config["DICTIONARY_EXCEL_PATH"]
)
DICTIONARY_SHEET_NAME = config.get("DICTIONARY_SHEET_NAME", 0)
CONFIDENCE_CRITICAL = float(config.get("CONFIDENCE_CRITICAL", 0.60))
CONFIDENCE_NO_REVIEW = float(config.get("CONFIDENCE_NO_REVIEW", 0.80))


def initialize_models() -> Tuple[SentenceTransformer, SparseTextEmbedding]:
    """Initializes the dense and sparse embedding engines."""
    logger.debug("Initializing embedding engines...")
    dense_model = SentenceTransformer(DENSE_MODEL_NAME)
    sparse_model = SparseTextEmbedding(model_name=SPARSE_MODEL_NAME)
    return dense_model, sparse_model


def setup_collection(client: QdrantClient, schema_config: Dict[str, str]):
    """Dynamically creates the Qdrant collection based on schema rules."""
    vectors_config = {}
    sparse_vectors_config = {}

    for field, repo_type in schema_config.items():
        if repo_type in ["dense", "both"]:
            vectors_config[f"dense-{field}"] = VectorParams(
                size=DENSE_VECTOR_SIZE, 
                distance=Distance.COSINE
            )
        if repo_type in ["sparse", "both"]:
            sparse_vectors_config[f"sparse-{field}"] = SparseVectorParams()

    if client.collection_exists(COLLECTION_NAME):
        client.delete_collection(COLLECTION_NAME)

    client.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config=vectors_config,
        sparse_vectors_config=sparse_vectors_config
    )
    logger.info("Collection '%s' initialized successfully.", COLLECTION_NAME)


def generate_field_vectors(
    text_content: str, 
    repo_type: str, 
    dense_model: SentenceTransformer, 
    sparse_model: SparseTextEmbedding
) -> Tuple[Any, Any]:
    """Generates dense and/or sparse representations for a single block of text."""
    dense_vec = None
    sparse_vec = None

    if repo_type in ["dense", "both"] and text_content:
        dense_vec = dense_model.encode(text_content).tolist()
        
    if repo_type in ["sparse", "both"] and text_content:
        sparse_embeddings = list(sparse_model.embed([text_content]))
        sparse_vec = models.SparseVector(
            indices=sparse_embeddings[0].indices.tolist(),
            values=sparse_embeddings[0].values.tolist()
        )
        
    return dense_vec, sparse_vec


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and np.isnan(value):
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def clean_payload(item: Dict[str, Any]) -> Dict[str, Any]:
    """Convert NaN/NA values to None so Qdrant payloads stay JSON-safe."""
    return {k: (None if _is_missing(v) else v) for k, v in item.items()}


def name_text_for_embedding(item: Dict[str, Any]) -> str:
    """
    Prefer Combined Name Pool (true name + aliases) for sparse name matching.
    Falls back to True Sponsor Name, then Aliases.
    """
    for field in ("Combined Name Pool", "True Sponsor Name", "Aliases"):
        value = item.get(field)
        if _is_missing(value):
            continue
        text = str(value).strip()
        if text:
            return text.replace("|", " ")
    return ""


def ingest_data(
    client: QdrantClient, 
    dataset: List[Dict[str, Any]], 
    schema_config: Dict[str, str],
    dense_model: SentenceTransformer,
    sparse_model: SparseTextEmbedding
):
    """Encodes and upserts the user-provided dataset into Qdrant."""
    logger.info("Encoding and inserting points into database...")
    
    points = []
    for idx, item in enumerate(dataset):
        item = clean_payload(item)
        vector_payload = {}
        
        for field, repo_type in schema_config.items():
            if field == "True Sponsor Name":
                text_content = name_text_for_embedding(item)
            else:
                value = item.get(field)
                if field not in item or _is_missing(value):
                    text_content = ""
                else:
                    text_content = str(value).strip()

            if not text_content:
                logger.debug(
                    "Field '%s' is missing or invalid in record %s. Skipping this field.",
                    field,
                    idx + 1,
                )
                continue

            dense_vec, sparse_vec = generate_field_vectors(
                text_content, repo_type, dense_model, sparse_model
            )
            
            if dense_vec is not None:
                vector_payload[f"dense-{field}"] = dense_vec
            if sparse_vec is not None:
                vector_payload[f"sparse-{field}"] = sparse_vec

        if not vector_payload:
            logger.warning("No valid vectors generated for record %s. Skipping.", idx + 1)
            continue

        points.append(
            models.PointStruct(
                id=idx + 1,
                vector=vector_payload,
                payload=item
            )
        )

    BATCH_SIZE = 100
    for i in range(0, len(points), BATCH_SIZE):
        client.upsert(collection_name=COLLECTION_NAME, points=points[i:i + BATCH_SIZE])

    logger.info("Successfully indexed %s records.", len(points))


class QdrantEmbeddingEngine:

    def __init__(self):
        self.dense_model, self.sparse_model, self.crossencoder_model = self.initialize_models()
        self.qdrant_client = self.initialise_qdrant()

    def initialize_models(self) -> Tuple[SentenceTransformer, SparseTextEmbedding, CrossEncoder]:
        """Initializes the dense and sparse embedding engines."""
        logger.debug("Initializing embedding engines...")
        dense_model = SentenceTransformer(DENSE_MODEL_NAME)
        sparse_model = SparseTextEmbedding(model_name=SPARSE_MODEL_NAME)
        # ModernBert uses @torch.compile; inductor then opens UTF-8 jinja templates via
        # the Windows ANSI/GBK code page and raises UnicodeDecodeError. No-op compile.
        import torch

        def _noop_torch_compile(model=None, *args, **kwargs):
            if model is None:
                return lambda fn: fn
            return model

        torch.compile = _noop_torch_compile  # type: ignore[assignment]
        crossencoder_model = CrossEncoder(
            CROSSENCODER_NAME,
            model_kwargs={"dtype": "auto"},
        )
        return dense_model, sparse_model, crossencoder_model
    
    def initialise_qdrant(self, qdrant_path: Optional[str] = None):
        target_path = qdrant_path or os.getenv("QDRANT_STORAGE_PATH")
        if not target_path:
            current_dir = os.path.dirname(os.path.abspath(__file__))
            target_path = os.path.join(current_dir, "qdrant_storage")

        if os.path.exists(target_path):
            try:
                client = QdrantClient(path=target_path)
                if client.collection_exists(COLLECTION_NAME):
                    return client
            except Exception as e:
                logger.warning(
                    "Failed to open Qdrant storage at %s: %s. Fallback to memory/rebuild.",
                    target_path,
                    e,
                )

        logger.info("Initializing in-memory/ephemeral Qdrant collection '%s'...", COLLECTION_NAME)
        client = QdrantClient(":memory:")
        setup_collection(client, SCHEMA_FIELDS_TYPE)
        try:
            excel_path = DICTIONARY_EXCEL_PATH
            if os.path.exists(excel_path):
                raw_data = pd.read_excel(excel_path, sheet_name=DICTIONARY_SHEET_NAME)
                dataset = raw_data.to_dict(orient="records")
                ingest_data(
                    client=client,
                    dataset=dataset,
                    schema_config=SCHEMA_FIELDS_TYPE,
                    dense_model=self.dense_model,
                    sparse_model=self.sparse_model,
                )
                logger.info("Built Qdrant in-memory collection with %d records.", len(dataset))
        except Exception as e:
            logger.error("Failed to build fallback Qdrant index: %s", e)

        return client

    def fusion_query_collection(
        self,
        query_dict: Dict[str, Any], 
        schema_config: Dict[str, str],
        limit: int = 2
    ) -> List[Any]:
        """
        Constructs a cross-field hybrid query using Reciprocal Rank Fusion (RRF).
        Dynamically generates sub-queries for all matching configurations found in the entry.
        """
        prefetches = []
        
        logger.debug("Constructing multi-field fusion search parameters...")
        for field, repo_type in schema_config.items():
            if field not in query_dict or not query_dict[field]:
                continue

            text_content = str(query_dict[field])
            dense_vec, sparse_vec = generate_field_vectors(
                text_content, repo_type, self.dense_model, self.sparse_model
            )

            if repo_type in ["dense", "both"] and dense_vec is not None:
                prefetches.append(
                    models.Prefetch(
                        query=dense_vec,
                        using=f"dense-{field}",
                        limit=limit * 10,
                    )
                )

            if repo_type in ["sparse", "both"] and sparse_vec is not None:
                prefetches.append(
                    models.Prefetch(
                        query=sparse_vec,
                        using=f"sparse-{field}",
                        limit=limit * 10,
                    )
                )

        if not prefetches:
            raise ValueError("The query dictionary contained no valid schema fields to process.")

        response = self.qdrant_client.query_points(
            collection_name=COLLECTION_NAME,
            prefetch=prefetches,
            query=models.RrfQuery(rrf=models.Rrf()),
            limit=limit,
        )
        return response.points

    def rank_rerank_query(
        self,
        query_dict: Dict[str, Any],
    ) -> pd.DataFrame:
        '''
        Find the top 10 most relevant entries in the Qdrant collection for each query in the provided DataFrame.
        Rerank the top results using a CrossEncoder model and return a DataFrame with the final results.

        Args:
            query_dict (Dict[str, Any]): A dictionary containing the query fields and their values.
        '''
        missing_fields = []
        for field in SCHEMA_FIELDS_TYPE.keys():
            if pd.isna(query_dict.get(field)):
                missing_fields.append(field)

        if missing_fields:
            logger.debug(
                "Missing required fields in query_dict: %s, skipping query.",
                ", ".join(missing_fields),
            )
            return pd.DataFrame(columns=["rank", "True Sponsor Name", "Industry", "reranker_score"])
        
        logger.debug("--- Querying for: %s ---", query_dict['True Sponsor Name'])

        results = self.fusion_query_collection(
            query_dict=query_dict,
            schema_config=SCHEMA_FIELDS_TYPE,
            limit=10
        )

        if not results:
            logger.debug(
                "No results found for the given query. Skipping reranking and returning empty results."
            )
            return pd.DataFrame(columns=["rank", "True Sponsor Name", "Industry", "reranker_score", "profile"])

        logger.debug("--- Reranking Top Results with CrossEncoder ---")
        query_document = f"{query_dict['Description']} {query_dict['Product/Service Keywords & Capabilities']}"

        filtered_results = []
        sentences = []
        for hit in results:
            hit_description = hit.payload.get('Description', '')
            hit_keywords = hit.payload.get('Product/Service Keywords & Capabilities', '')
            if not hit_description and not hit_keywords:
                logger.debug(
                    "Hit with ID %s has no Description or Product/Service Keywords & Capabilities. Skipping this hit for reranking.",
                    hit.id,
                )
                continue
            sentences.append(f"{hit_description} {hit_keywords}")
            filtered_results.append(hit)

        scores = self.crossencoder_model.predict(
            sentences=[
                [sentence, query_document] for sentence in sentences
            ]
        )
        results_df = pd.DataFrame([{
            'True Sponsor Name': hit.payload.get('True Sponsor Name'),
            'reranker_score': score,
            'Industry': hit.payload.get('Industry'),
            'profile': {
                'Description': hit.payload.get('Description'),
                'Product/Service Keywords & Capabilities': hit.payload.get('Product/Service Keywords & Capabilities')
            }
        } for hit, score in zip(filtered_results, scores)])

        results_df = results_df.sort_values(by='reranker_score', ascending=False)
        results_df['rank'] = range(1, len(results_df) + 1)

        cols = ["rank", "True Sponsor Name", "Industry", "reranker_score", "profile"]
        results_df = results_df[cols]

        return results_df


REVIEW_CRITICAL = "Resolve"
REVIEW_CHECK = "Check"
REVIEW_NONE = "No Review"

UNMATCHED_CHECK_REASON = (
    "Sponsor not yet in dictionary "
    "(predicted canonical/industry available)."
)

CATEGORY_UNMATCHED_SPONSOR = "Unmatched Sponsor"
CATEGORY_STAGE3_PREDICTION = "Stage-3 Prediction"
CATEGORY_MEDIUM_CONFIDENCE = "Medium Confidence"
CATEGORY_CONTEXT_OVERRIDE = "Contextual Industry Override"
CATEGORY_MISSING_SPONSOR_ID = "Missing Sponsor ID"
CATEGORY_NEW_ALIAS = "New Alias Candidate"
CATEGORY_NEW_SPONSOR = "New Sponsor Candidate"
CATEGORY_AMBIGUOUS_SPONSOR = "Ambiguous Sponsor"
CATEGORY_PERIODIC_AUDIT = "Periodic Audit"
CATEGORY_PRIMARY_CONTEXT_CONFLICT = "Primary/Context Conflict"
CATEGORY_NONE = ""

RESULT_COLUMNS = [
    "Record ID",
    "Article URL",
    "Publisher",
    "Source Channel",
    "Publication Month",
    "Publication Year",
    "Publication Date",
    "Publication Time",
    "Topic",
    "Raw Sponsor",
    "Canonical Sponsor",
    "Primary Industry",
    "Predicted Industry",
    "Confidence",
    "Review Flag",
    "Review Reason",
    "Sponsor ID",
    "Matched Rule ID",
    "Review Reason Category",
]


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    return str(value).strip() == ""


def find_context_rule_conflicts(
    industry_agent,
    sponsor_id: Optional[str],
    sponsor_name: str,
    topic: str,
) -> Tuple[bool, List[dict]]:
    topic_text = (topic or "").strip().lower()
    rules = industry_agent.context_rules
    if rules is None or rules.empty or not topic_text:
        return False, []

    candidates = rules
    if sponsor_id:
        by_id = candidates[candidates["Sponsor ID"].astype(str) == str(sponsor_id)]
        candidates = (
            by_id
            if not by_id.empty
            else candidates[
                candidates["True Sponsor Name"].str.lower() == (sponsor_name or "").lower()
            ]
        )
    elif sponsor_name:
        candidates = candidates[
            candidates["True Sponsor Name"].str.lower() == sponsor_name.lower()
        ]
    else:
        return False, []

    matches = []
    for _, rule in candidates.iterrows():
        keywords = industry_agent._split_keywords(rule.get("Context Keywords"))
        matched_kw = [kw for kw in keywords if kw and kw in topic_text]
        if not matched_kw:
            article_ctx = str(rule.get("Article Context") or "").strip().lower()
            if article_ctx and article_ctx in topic_text:
                matched_kw = [article_ctx]
        if not matched_kw:
            continue
        industry = str(rule.get("Contextual Industry") or "").strip()
        if not industry:
            continue
        matches.append(
            {
                "rule_id": rule.get("Rule ID"),
                "industry": industry,
                "priority": rule.get("Rule Priority"),
                "keywords": matched_kw,
            }
        )

    industries = {m["industry"] for m in matches}
    return (len(industries) > 1), matches


def _canonical_in_dictionary(industry_agent, canonical: str) -> bool:
    if _blank(canonical) or industry_agent is None:
        return False
    s1 = industry_agent.stage1_string_match(canonical, allow_fuzzy=False)
    if s1.get("match_type") != "Exact":
        return False
    ok, _ = industry_agent.validate_stage1_exact_match(canonical, s1)
    return bool(ok)


def classify_review_reason_category(
    *,
    flag: str,
    reason: str,
    exact_hit: bool,
    unmatched: bool,
    ambiguous: bool,
    missing_sponsor_id: bool,
    audit_context_sample: bool,
    context_override: bool,
    primary_context_conflict: bool,
    confidence: float,
    industry_source: str,
    canonical_in_dict: bool,
) -> str:
    """Assign a single primary Review Reason Category for triage."""
    if flag == REVIEW_NONE:
        return CATEGORY_NONE

    reason_l = (reason or "").lower()
    source_l = (industry_source or "").lower()

    if ambiguous or "ambiguous sponsor" in reason_l:
        return CATEGORY_AMBIGUOUS_SPONSOR
    if missing_sponsor_id or "missing sponsor id" in reason_l:
        return CATEGORY_MISSING_SPONSOR_ID
    if audit_context_sample or "periodic audit" in reason_l:
        return CATEGORY_PERIODIC_AUDIT
    if primary_context_conflict or "primary and contextual" in reason_l:
        return CATEGORY_PRIMARY_CONTEXT_CONFLICT
    if context_override or "contextual industry override" in reason_l:
        return CATEGORY_CONTEXT_OVERRIDE
    if CONFIDENCE_CRITICAL <= confidence < CONFIDENCE_NO_REVIEW or (
        f"confidence between {CONFIDENCE_CRITICAL:.2f} and {CONFIDENCE_NO_REVIEW:.2f}"
        in reason_l
    ):
        return CATEGORY_MEDIUM_CONFIDENCE
    if unmatched and not exact_hit:
        if canonical_in_dict:
            return CATEGORY_NEW_ALIAS
        return CATEGORY_NEW_SPONSOR
    if "stage 3" in reason_l or ("stage3" in source_l and not exact_hit):
        return CATEGORY_STAGE3_PREDICTION
    if unmatched:
        return CATEGORY_UNMATCHED_SPONSOR
    return CATEGORY_UNMATCHED_SPONSOR if flag == REVIEW_CHECK else CATEGORY_NONE


def compute_review_flag(
    *,
    sponsor_id: Optional[str],
    predicted_industry: str,
    canonical_sponsor: str,
    confidence: float,
    industry_source: str,
    context_conflict: bool,
    exact_hit: bool,
    exact_validation_failed: bool = False,
    ambiguous_alias: bool = False,
    unmatched: bool = False,
    audit_context_sample: bool = False,
    primary_context_conflict: bool = False,
    context_rule_applied: bool = False,
) -> Tuple[str, str]:
    """
    Production review rules (no ground truth).

    Resolve: missing prediction, conf < CONFIDENCE_CRITICAL, conflicting aliases,
    conflicting context rules, invalid claimed exact match.
    Check: genuine uncertainty (unmatched, medium conf, ambiguous,
    primary/context conflict).
    No Review: valid exact/alias or context rule at conf >= CONFIDENCE_NO_REVIEW.
    """
    critical: List[str] = []
    check: List[str] = []

    if exact_validation_failed:
        critical.append(
            "Claimed exact match cannot be verified against returned sponsor true name/aliases"
        )
    if ambiguous_alias:
        critical.append("Conflicting sponsor aliases")
    if context_conflict:
        critical.append("Multiple conflicting context rules")
    if _blank(predicted_industry) and _blank(canonical_sponsor):
        critical.append("No predicted sponsor or industry")
    elif _blank(predicted_industry):
        critical.append("No predicted industry")
    if confidence < CONFIDENCE_CRITICAL:
        critical.append(
            f"Confidence below {CONFIDENCE_CRITICAL:.2f} ({confidence:.2f})"
        )

    if critical:
        return REVIEW_CRITICAL, "; ".join(critical) + "."

    if unmatched and not exact_hit:
        if confidence >= CONFIDENCE_CRITICAL and (
            not _blank(predicted_industry) or not _blank(canonical_sponsor)
        ):
            return REVIEW_CHECK, UNMATCHED_CHECK_REASON
        return REVIEW_CRITICAL, "Sponsor not in dictionary and prediction is insufficient."

    if exact_hit and _blank(sponsor_id):
        check.append("Exact match is missing Sponsor ID")

    if CONFIDENCE_CRITICAL <= confidence < CONFIDENCE_NO_REVIEW:
        check.append(
            f"Confidence between {CONFIDENCE_CRITICAL:.2f} and "
            f"{CONFIDENCE_NO_REVIEW:.2f} ({confidence:.2f})"
        )

    if primary_context_conflict and not context_rule_applied:
        check.append("Conflicting primary and contextual classification")

    if audit_context_sample:
        check.append("Context rule selected for periodic audit")

    if check:
        return REVIEW_CHECK, "; ".join(check) + "."

    if (
        exact_hit
        and not _blank(sponsor_id)
        and not _blank(predicted_industry)
        and confidence >= CONFIDENCE_NO_REVIEW
        and not context_conflict
        and not exact_validation_failed
        and not ambiguous_alias
    ):
        if context_rule_applied:
            return REVIEW_NONE, "Valid active context rule with no conflict."
        return REVIEW_NONE, "Valid exact true-name or alias match."

    return REVIEW_CHECK, "May need alias, sponsor, or context rule update."


def build_review_row(
    industry_agent,
    article: dict,
    pipeline_row: dict,
    *,
    context_audit_rate: float = 0.05,
    rng: random.Random | None = None,
) -> dict:
    """Combine article + pipeline output into one review summary row."""
    rng = rng or random.Random()
    raw = str(
        article.get("Extracted Sponsor") or pipeline_row.get("Extracted Sponsor") or ""
    ).strip()
    topic = str(article.get("Topic") or "").strip()
    canonical = str(pipeline_row.get("Canonical Name") or "").strip()
    if canonical.lower() in ("nan", "none"):
        canonical = ""
    predicted = str(pipeline_row.get("Predicted Industry") or "").strip()
    if predicted.lower() in ("nan", "none"):
        predicted = ""
    confidence = _safe_float(pipeline_row.get("Industry Confidence"), 0.0)
    source = str(pipeline_row.get("Industry Source") or "").strip()
    if source.lower() in ("nan", "none"):
        source = ""

    s1_raw = industry_agent.stage1_string_match(raw, allow_fuzzy=False)
    exact_validation_failed = bool(s1_raw.get("validation_failed"))
    ambiguous_alias = s1_raw.get("match_type") == "Ambiguous"
    matched_via_alias = bool((s1_raw.get("trace") or {}).get("matched_via_alias"))

    exact_hit = False
    sponsor_id = None
    matched_name = canonical or raw
    primary = ""
    ctx: dict = {"applied": False}
    predicted_sid_from_canonical = None

    if s1_raw.get("match_type") == "Exact":
        ok, reason = industry_agent.validate_stage1_exact_match(raw, s1_raw)
        if ok:
            exact_hit = True
            sponsor_id = s1_raw.get("sponsor_id")
            matched_name = s1_raw.get("matched_name") or matched_name
            primary = s1_raw.get("primary_industry") or s1_raw.get("industry") or ""
            matched_via_alias = bool((s1_raw.get("trace") or {}).get("matched_via_alias"))
        else:
            exact_validation_failed = True

    if exact_hit:
        primary, ctx = industry_agent.resolve_industry_with_context(
            sponsor_name=matched_name or "",
            topic=topic,
            sponsor_id=sponsor_id,
            fallback_industry=primary,
        )
    elif not _blank(canonical):
        s1_can = industry_agent.stage1_string_match(canonical, allow_fuzzy=False)
        if s1_can.get("match_type") == "Exact":
            ok_c, _ = industry_agent.validate_stage1_exact_match(canonical, s1_can)
            if ok_c:
                predicted_sid_from_canonical = s1_can.get("sponsor_id")
                predicted_name = s1_can.get("matched_name") or matched_name
                primary, ctx = industry_agent.resolve_industry_with_context(
                    sponsor_name=predicted_name or "",
                    topic=topic,
                    sponsor_id=predicted_sid_from_canonical,
                    fallback_industry=s1_can.get("primary_industry")
                    or s1_can.get("industry")
                    or "",
                )
                matched_name = predicted_name
                # Gemini-standardised name matched the dictionary — treat as verified exact.
                if not _blank(predicted_sid_from_canonical):
                    exact_hit = True
                    sponsor_id = predicted_sid_from_canonical
                    exact_validation_failed = False

    if source.startswith("stage1_exact") and not exact_hit:
        exact_validation_failed = True

    unmatched = not exact_hit and not exact_validation_failed and not ambiguous_alias

    if not predicted:
        predicted = (ctx.get("final_industry") if ctx else None) or primary or ""

    conflict, _ = find_context_rule_conflicts(
        industry_agent, sponsor_id if exact_hit else None, matched_name or "", topic
    )

    primary_industry = str(primary or "").strip()
    context_applied = bool(ctx.get("applied"))
    matched_rule_id = ctx.get("matched_rule_id") if ctx else None
    contextual_industry = str(
        (ctx.get("final_industry") if ctx else None) or predicted or ""
    ).strip()
    primary_context_conflict = bool(
        context_applied
        and primary_industry
        and contextual_industry
        and primary_industry.lower() != contextual_industry.lower()
        and not conflict
    )

    audit_sample = False
    if (
        exact_hit
        and context_applied
        and not conflict
        and context_audit_rate > 0
    ):
        audit_sample = rng.random() < context_audit_rate

    dict_display = industry_agent.resolve_dictionary_true_name(
        sponsor_id=sponsor_id if exact_hit else predicted_sid_from_canonical,
        name=matched_name if exact_hit else (canonical or matched_name or raw),
    )
    if dict_display:
        display_canonical = dict_display
    elif exact_hit:
        display_canonical = matched_name
    else:
        display_canonical = canonical or matched_name or ""

    flag, reason = compute_review_flag(
        sponsor_id=sponsor_id if exact_hit else None,
        predicted_industry=predicted,
        canonical_sponsor=canonical or matched_name or "",
        confidence=confidence,
        industry_source=source,
        context_conflict=conflict,
        exact_hit=exact_hit,
        exact_validation_failed=exact_validation_failed,
        ambiguous_alias=ambiguous_alias,
        unmatched=unmatched,
        audit_context_sample=audit_sample,
        primary_context_conflict=False,
        context_rule_applied=context_applied,
    )

    display_sid = None if not exact_hit or _blank(sponsor_id) else str(sponsor_id).strip()
    missing_sid = bool(exact_hit and _blank(sponsor_id))
    canonical_in_dict = bool(
        exact_hit
        or predicted_sid_from_canonical
        or _canonical_in_dictionary(industry_agent, display_canonical)
    )

    category = classify_review_reason_category(
        flag=flag,
        reason=reason,
        exact_hit=exact_hit,
        unmatched=unmatched,
        ambiguous=ambiguous_alias,
        missing_sponsor_id=missing_sid,
        audit_context_sample=audit_sample,
        context_override=bool(
            audit_sample and context_applied and primary_context_conflict
        ),
        primary_context_conflict=False,
        confidence=confidence,
        industry_source=source,
        canonical_in_dict=canonical_in_dict,
    )

    return {
        "Record ID": article.get("Record ID") or "",
        "Article URL": article.get("url") or article.get("URL") or "",
        "Publisher": article.get("Publisher") or "",
        "Source Channel": article.get("Source Channel") or "",
        "Publication Month": article.get("Publication Month") or "",
        "Publication Year": article.get("Publication Year") or "",
        "Publication Date": article.get("Publication Date") or "",
        "Publication Time": article.get("Publication Time") or "",
        "Topic": topic,
        "Raw Sponsor": raw,
        "Canonical Sponsor": display_canonical,
        "Primary Industry": primary or "",
        "Predicted Industry": predicted,
        "Confidence": confidence,
        "Review Flag": flag,
        "Review Reason": reason,
        "Sponsor ID": display_sid,
        "Matched Rule ID": matched_rule_id,
        "Review Reason Category": category,
        "_prediction_source": source,
        "_matched_via_alias": matched_via_alias,
        "_exact_hit": exact_hit,
    }


if __name__ == "__main__":

    current_dir = os.path.dirname(os.path.abspath(__file__))
    qdrant_path = os.path.join(current_dir, "./qdrant_storage")
    os.makedirs(qdrant_path, exist_ok=True)

    d_model, s_model = initialize_models()

    if not os.path.exists(DICTIONARY_EXCEL_PATH):
        raise FileNotFoundError(f"Dictionary Excel file does not exist: {DICTIONARY_EXCEL_PATH}")
    
    logger.info(
        "Loading dictionary from: %s (sheet=%s)",
        DICTIONARY_EXCEL_PATH,
        DICTIONARY_SHEET_NAME,
    )
    dictionary_df = pd.read_excel(DICTIONARY_EXCEL_PATH, sheet_name=DICTIONARY_SHEET_NAME)
    if "Primary Industry" in dictionary_df.columns:
        dictionary_df["Industry"] = dictionary_df["Primary Industry"]
    logger.info(
        "Loaded %s rows with columns: %s",
        len(dictionary_df),
        list(dictionary_df.columns),
    )

    qdrant_client = QdrantClient(path=qdrant_path)

    try:
        setup_collection(qdrant_client, SCHEMA_FIELDS_TYPE)
        ingest_data(qdrant_client, dictionary_df.to_dict(orient="records"), SCHEMA_FIELDS_TYPE, d_model, s_model)
    except Exception as e:
        logger.error("Error occurred: %s", e)
        raise
    finally:
        qdrant_client.close()
