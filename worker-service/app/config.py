"""
Central configuration — loaded from environment variables.
"""
import os
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ.setdefault(key, value)


def _default_storage_path() -> str:
    return str(REPO_ROOT / "data" / "uploads")


_load_env_file(REPO_ROOT / ".env")


@dataclass(frozen=True)
class Config:
    # Database
    database_url: str = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://taxonomy:taxonomy_secret@localhost:5432/taxonomy",
    )

    # RabbitMQ
    rabbitmq_url: str = os.getenv(
        "RABBITMQ_URL",
        "amqp://taxonomy:rabbit_secret@localhost:5672/",
    )

    # Storage
    storage_path: str = os.getenv("STORAGE_PATH", _default_storage_path())
    allow_plaintext_fallback: bool = (
        os.getenv("ALLOW_PLAINTEXT_FALLBACK", "false").lower() == "true"
    )
    strip_document_headers: bool = (
        os.getenv("STRIP_DOCUMENT_HEADERS", "true").lower() == "true"
    )

    # spaCy models
    spacy_model_en: str = os.getenv("SPACY_MODEL_EN", "en_core_web_sm")
    spacy_model_ru: str = os.getenv("SPACY_MODEL_RU", "ru_core_news_sm")
    # Optional: Kazakh model may be unavailable in local env; fallback heuristics will be used.
    spacy_model_kk: str = os.getenv("SPACY_MODEL_KK", "")
    supported_languages: tuple[str, ...] = tuple(
        x.strip() for x in os.getenv("SUPPORTED_LANGUAGES", "en,ru,kk").split(",") if x.strip()
    )
    default_language: str = os.getenv("DEFAULT_LANGUAGE", "en")

    # Pipeline defaults
    chunk_size: int = int(os.getenv("CHUNK_SIZE", "1000"))
    chunk_min_chars: int = int(os.getenv("CHUNK_MIN_CHARS", "80"))
    max_terms: int = int(os.getenv("MAX_TERMS", "500"))
    max_occurrences_per_term: int = int(os.getenv("MAX_OCCURRENCES_PER_TERM", "80"))
    min_term_freq: int = int(os.getenv("MIN_TERM_FREQ", "2"))
    min_doc_freq: int = int(os.getenv("MIN_DOC_FREQ", "2"))
    min_term_quality_score: float = float(os.getenv("MIN_TERM_QUALITY_SCORE", "0.40"))
    similarity_threshold: float = float(os.getenv("SIMILARITY_THRESHOLD", "0.58"))
    fuzz_threshold: int = int(os.getenv("FUZZ_THRESHOLD", "85"))
    max_depth: int = int(os.getenv("MAX_DEPTH", "6"))
    parent_pool_size: int = int(os.getenv("PARENT_POOL_SIZE", "5"))
    max_children_per_parent: int = int(os.getenv("MAX_CHILDREN_PER_PARENT", "6"))
    adaptive_percentile: int = int(os.getenv("ADAPTIVE_PERCENTILE", "45"))
    quality_min_edge_density: float = float(os.getenv("QUALITY_MIN_EDGE_DENSITY", "0.20"))
    quality_min_largest_component_ratio: float = float(
        os.getenv("QUALITY_MIN_LARGEST_COMPONENT_RATIO", "0.40")
    )
    quality_max_hubness: float = float(os.getenv("QUALITY_MAX_HUBNESS", "6.0"))
    quality_max_lexical_noise_rate: float = float(os.getenv("QUALITY_MAX_LEXICAL_NOISE_RATE", "0.05"))
    # The stages below link terms that are merely similar in order to connect the graph. They raise the
    # connectivity metrics with relations that no text supports, so they are opt-in.
    orphan_linking_enabled: bool = os.getenv("ORPHAN_LINKING_ENABLED", "false").lower() == "true"
    orphan_link_threshold: float = float(os.getenv("ORPHAN_LINK_THRESHOLD", "0.57"))
    orphan_link_max_links: int = int(os.getenv("ORPHAN_LINK_MAX_LINKS", "30"))
    component_bridging_enabled: bool = os.getenv("COMPONENT_BRIDGING_ENABLED", "false").lower() == "true"
    component_bridge_threshold: float = float(os.getenv("COMPONENT_BRIDGE_THRESHOLD", "0.54"))
    component_bridge_max_links: int = int(os.getenv("COMPONENT_BRIDGE_MAX_LINKS", "20"))
    min_parent_doc_freq: int = int(os.getenv("MIN_PARENT_DOC_FREQ", "3"))
    min_edge_accept_score: float = float(os.getenv("MIN_EDGE_ACCEPT_SCORE", "0.64"))
    min_bridge_semantic_similarity: float = float(
        os.getenv("MIN_BRIDGE_SEMANTIC_SIMILARITY", "0.82")
    )
    min_bridge_lexical_similarity: float = float(
        os.getenv("MIN_BRIDGE_LEXICAL_SIMILARITY", "0.28")
    )
    bridge_parent_load_penalty_alpha: float = float(
        os.getenv("BRIDGE_PARENT_LOAD_PENALTY_ALPHA", "0.06")
    )
    bridge_max_new_children_per_parent: int = int(
        os.getenv("BRIDGE_MAX_NEW_CHILDREN_PER_PARENT", "2")
    )
    hubness_protected_max_per_parent: int = int(
        os.getenv("HUBNESS_PROTECTED_MAX_PER_PARENT", "2")
    )
    recovery_lexical_override_similarity: float = float(
        os.getenv("RECOVERY_LEXICAL_OVERRIDE_SIMILARITY", "0.60")
    )
    recovery_lexical_override_lexical: float = float(
        os.getenv("RECOVERY_LEXICAL_OVERRIDE_LEXICAL", "0.22")
    )
    recovery_lexical_override_min_score: float = float(
        os.getenv("RECOVERY_LEXICAL_OVERRIDE_MIN_SCORE", "0.58")
    )
    adaptive_target_lcr_enabled: bool = (
        os.getenv("ADAPTIVE_TARGET_LCR_ENABLED", "true").lower() == "true"
    )
    adaptive_target_lcr_value: float = float(
        os.getenv("ADAPTIVE_TARGET_LCR_VALUE", "0.50")
    )
    adaptive_target_lcr_min_coverage: float = float(
        os.getenv("ADAPTIVE_TARGET_LCR_MIN_COVERAGE", "0.60")
    )
    adaptive_target_lcr_min_components: int = int(
        os.getenv("ADAPTIVE_TARGET_LCR_MIN_COMPONENTS", "6")
    )
    adaptive_target_lcr_gap_trigger: float = float(
        os.getenv("ADAPTIVE_TARGET_LCR_GAP_TRIGGER", "0.02")
    )
    adaptive_target_component_ratio: float = float(
        os.getenv("ADAPTIVE_TARGET_COMPONENT_RATIO", "0.30")
    )
    adaptive_target_component_min_count: int = int(
        os.getenv("ADAPTIVE_TARGET_COMPONENT_MIN_COUNT", "6")
    )
    orientation_sanity_enabled: bool = (
        os.getenv("ORIENTATION_SANITY_ENABLED", "false").lower() == "true"
    )
    orientation_sanity_low_score_threshold: float = float(
        os.getenv("ORIENTATION_SANITY_LOW_SCORE_THRESHOLD", "0.62")
    )
    orientation_sanity_max_rewrites: int = int(
        os.getenv("ORIENTATION_SANITY_MAX_REWRITES", "8")
    )
    connectivity_repair_enabled: bool = (
        os.getenv("CONNECTIVITY_REPAIR_ENABLED", "false").lower() == "true"
    )
    anchor_bridging_enabled: bool = (
        os.getenv("ANCHOR_BRIDGING_ENABLED", "false").lower() == "true"
    )
    root_consolidation_enabled: bool = (
        os.getenv("ROOT_CONSOLIDATION_ENABLED", "false").lower() == "true"
    )
    root_consolidation_min_similarity: float = float(
        os.getenv("ROOT_CONSOLIDATION_MIN_SIMILARITY", "0.18")
    )
    root_consolidation_max_root_outdegree: int = int(
        os.getenv("ROOT_CONSOLIDATION_MAX_ROOT_OUTDEGREE", "2")
    )
    coverage_recovery_enabled: bool = (
        os.getenv("COVERAGE_RECOVERY_ENABLED", "false").lower() == "true"
    )
    adaptive_thresholds_enabled: bool = (
        os.getenv("ADAPTIVE_THRESHOLDS_ENABLED", "true").lower() == "true"
    )
    threshold_profile_name: str = os.getenv("THRESHOLD_PROFILE_NAME", "default")
    threshold_profile_global_fallback: bool = (
        os.getenv("THRESHOLD_PROFILE_GLOBAL_FALLBACK", "true").lower() == "true"
    )

    # Embedding backend
    embedding_backend: str = os.getenv("EMBEDDING_BACKEND", "sentence_transformers")
    embedding_model_name: str = os.getenv(
        "EMBEDDING_MODEL_NAME",
        "paraphrase-multilingual-MiniLM-L12-v2",
    )
    embedding_batch_size: int = int(os.getenv("EMBEDDING_BATCH_SIZE", "32"))
    embedding_normalize: bool = os.getenv("EMBEDDING_NORMALIZE", "true").lower() == "true"

    # LLM edge judge
    llm_edge_judge_enabled: bool = (
        os.getenv("LLM_EDGE_JUDGE_ENABLED", "false").lower() == "true"
    )
    llm_base_url: str = os.getenv("LLM_BASE_URL", "http://localhost:8000/v1")
    llm_api_key: str = os.getenv("LLM_API_KEY", "local-dev-key")
    llm_model: str = os.getenv("LLM_MODEL", "Qwen3.5-4B")
    llm_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "45"))
    llm_max_tokens: int = int(os.getenv("LLM_MAX_TOKENS", "256"))
    llm_temperature: float = float(os.getenv("LLM_TEMPERATURE", "0.0"))
    llm_top_p: float = float(os.getenv("LLM_TOP_P", "1.0"))
    llm_max_candidates_per_job: int = int(os.getenv("LLM_MAX_CANDIDATES_PER_JOB", "24"))
    llm_min_risk_score: float = float(os.getenv("LLM_MIN_RISK_SCORE", "0.45"))
    llm_near_threshold_margin: float = float(os.getenv("LLM_NEAR_THRESHOLD_MARGIN", "0.08"))
    llm_prompt_evidence_top_k: int = int(os.getenv("LLM_PROMPT_EVIDENCE_TOP_K", "4"))
    llm_score_blend_alpha: float = float(os.getenv("LLM_SCORE_BLEND_ALPHA", "0.25"))
    llm_accept_confidence: float = float(os.getenv("LLM_ACCEPT_CONFIDENCE", "0.70"))
    llm_reverse_confidence: float = float(os.getenv("LLM_REVERSE_CONFIDENCE", "0.80"))
    llm_reject_confidence: float = float(os.getenv("LLM_REJECT_CONFIDENCE", "0.75"))
    repair_edge_llm_gate_enabled: bool = (
        os.getenv("REPAIR_EDGE_LLM_GATE_ENABLED", "true").lower() == "true"
    )
    repair_edge_require_llm_accept: bool = (
        os.getenv("REPAIR_EDGE_REQUIRE_LLM_ACCEPT", "false").lower() == "true"
    )
    repair_edge_min_score_without_llm: float = float(
        os.getenv("REPAIR_EDGE_MIN_SCORE_WITHOUT_LLM", "0.68")
    )
    repair_edge_min_semantic_without_llm: float = float(
        os.getenv("REPAIR_EDGE_MIN_SEMANTIC_WITHOUT_LLM", "0.72")
    )
    repair_edge_min_score_with_soft_llm_reject: float = float(
        os.getenv("REPAIR_EDGE_MIN_SCORE_WITH_SOFT_LLM_REJECT", "0.74")
    )
    repair_edge_min_semantic_with_soft_llm_reject: float = float(
        os.getenv("REPAIR_EDGE_MIN_SEMANTIC_WITH_SOFT_LLM_REJECT", "0.80")
    )
    repair_edge_strong_reject_confidence: float = float(
        os.getenv("REPAIR_EDGE_STRONG_REJECT_CONFIDENCE", "0.92")
    )
    repair_edge_strong_reject_categories: tuple[str, ...] = tuple(
        x.strip().lower()
        for x in os.getenv(
            "REPAIR_EDGE_STRONG_REJECT_CATEGORIES",
            "paper_artifact,evaluation_artifact,generic_label,attribute,part_of",
        ).split(",")
        if x.strip()
    )
    repair_edge_low_trust_methods: tuple[str, ...] = tuple(
        x.strip().lower()
        for x in os.getenv(
            "REPAIR_EDGE_LOW_TRUST_METHODS",
            "component_anchor_bridge,connectivity_repair_fallback,component_bridge",
        ).split(",")
        if x.strip()
    )

    # Edge ranker
    edge_ranker_enabled: bool = os.getenv("EDGE_RANKER_ENABLED", "false").lower() == "true"
    edge_ranker_model_path: str = os.getenv("EDGE_RANKER_MODEL_PATH", "./data/models/edge_ranker.joblib")
    edge_ranker_blend_alpha: float = float(os.getenv("EDGE_RANKER_BLEND_ALPHA", "0.45"))
    edge_ranker_min_confidence: float = float(os.getenv("EDGE_RANKER_MIN_CONFIDENCE", "0.40"))
    enable_hypernym_ranker: bool = (
        os.getenv("ENABLE_HYPERNYM_RANKER", "false").lower() == "true"
    )
    hypernym_ranker_model_path: str = os.getenv(
        "HYPERNYM_RANKER_MODEL_PATH",
        "./data/models/hypernym_ranker.joblib",
    )
    hypernym_ranker_min_score: float = float(
        os.getenv("HYPERNYM_RANKER_MIN_SCORE", "0.60")
    )
    hypernym_ranker_top_k: int = int(os.getenv("HYPERNYM_RANKER_TOP_K", "8"))
    hypernym_ranker_require_family_compatibility: bool = (
        os.getenv("HYPERNYM_RANKER_REQUIRE_FAMILY_COMPATIBILITY", "true").lower() == "true"
    )

    # Retrieval-augmented evidence for linking
    evidence_linking_enabled: bool = (
        os.getenv("EVIDENCE_LINKING_ENABLED", "false").lower() == "true"
    )
    evidence_top_k: int = int(os.getenv("EVIDENCE_TOP_K", "5"))
    evidence_window_chars: int = int(os.getenv("EVIDENCE_WINDOW_CHARS", "220"))
    evidence_max_pairs_per_job: int = int(os.getenv("EVIDENCE_MAX_PAIRS_PER_JOB", "200"))

    # Active-learning loop
    active_learning_enabled: bool = (
        os.getenv("ACTIVE_LEARNING_ENABLED", "true").lower() == "true"
    )
    active_learning_batch_size: int = int(os.getenv("ACTIVE_LEARNING_BATCH_SIZE", "200"))
    active_learning_min_risk_score: float = float(
        os.getenv("ACTIVE_LEARNING_MIN_RISK_SCORE", "0.35")
    )
    threshold_max_update_step: float = float(os.getenv("THRESHOLD_MAX_UPDATE_STEP", "0.03"))
    threshold_min_label_samples: int = int(os.getenv("THRESHOLD_MIN_LABEL_SAMPLES", "50"))

    # Multilingual quality gates
    cross_lang_consistency_min: float = float(os.getenv("CROSS_LANG_CONSISTENCY_MIN", "0.80"))
    per_lang_min_coverage: float = float(os.getenv("PER_LANG_MIN_COVERAGE", "0.45"))

    # Global edge selector (Phase 2 architecture)
    selector_include_rejected_candidates: bool = (
        os.getenv("SELECTOR_INCLUDE_REJECTED_CANDIDATES", "false").lower() == "true"
    )
    selector_score_floor: float = float(os.getenv("SELECTOR_SCORE_FLOOR", "0.58"))
    selector_min_bridge_score: float = float(os.getenv("SELECTOR_MIN_BRIDGE_SCORE", "0.54"))
    selector_parent_cap: int = int(os.getenv("SELECTOR_PARENT_CAP", "6"))
    selector_connectivity_bonus: float = float(os.getenv("SELECTOR_CONNECTIVITY_BONUS", "0.16"))
    selector_orphan_bonus: float = float(os.getenv("SELECTOR_ORPHAN_BONUS", "0.08"))
    selector_max_edges_factor: float = float(os.getenv("SELECTOR_MAX_EDGES_FACTOR", "0.90"))
    global_selector_enabled: bool = (
        os.getenv("GLOBAL_SELECTOR_ENABLED", "false").lower() == "true"
    )

    # Stage C global taxonomy optimizer
    enable_stage_c_global_optimizer: bool = (
        os.getenv("ENABLE_STAGE_C_GLOBAL_OPTIMIZER", "false").lower() == "true"
    )
    stage_c_objective_enabled: bool = (
        os.getenv("STAGE_C_OBJECTIVE_ENABLED", "true").lower() == "true"
    )
    stage_c_specific_parent_promotion_enabled: bool = (
        os.getenv("STAGE_C_SPECIFIC_PARENT_PROMOTION_ENABLED", "true").lower() == "true"
    )
    stage_c_repair_budget: int = int(os.getenv("STAGE_C_REPAIR_BUDGET", "6"))
    stage_c_llm_repair_budget: int = int(os.getenv("STAGE_C_LLM_REPAIR_BUDGET", "8"))
    stage_c_generic_edge_ratio_target: float = float(
        os.getenv("STAGE_C_GENERIC_EDGE_RATIO_TARGET", "0.30")
    )
    stage_c_low_trust_ratio_target: float = float(
        os.getenv("STAGE_C_LOW_TRUST_RATIO_TARGET", "0.08")
    )
    stage_c_beam_width: int = int(os.getenv("STAGE_C_BEAM_WIDTH", "24"))
    stage_c_max_candidate_pool: int = int(os.getenv("STAGE_C_MAX_CANDIDATE_POOL", "500"))
    stage_c_min_edge_score: float = float(os.getenv("STAGE_C_MIN_EDGE_SCORE", "0.58"))
    stage_c_min_ranker_score: float = float(os.getenv("STAGE_C_MIN_RANKER_SCORE", "0.60"))
    stage_c_llm_cluster_planner_enabled: bool = (
        os.getenv("STAGE_C_LLM_CLUSTER_PLANNER_ENABLED", "false").lower() == "true"
    )
    stage_c_llm_planner_max_units: int = int(os.getenv("STAGE_C_LLM_PLANNER_MAX_UNITS", "3"))
    stage_c_llm_planner_timeout_seconds: float = float(
        os.getenv("STAGE_C_LLM_PLANNER_TIMEOUT_SECONDS", "120")
    )
    stage_c_llm_planner_terms_per_request: int = int(
        os.getenv("STAGE_C_LLM_PLANNER_TERMS_PER_REQUEST", "16")
    )
    stage_c_llm_planner_components_per_request: int = int(
        os.getenv("STAGE_C_LLM_PLANNER_COMPONENTS_PER_REQUEST", "6")
    )
    stage_c_llm_planner_existing_edges_per_request: int = int(
        os.getenv("STAGE_C_LLM_PLANNER_EXISTING_EDGES_PER_REQUEST", "40")
    )
    stage_c_llm_planner_max_batches: int = int(
        os.getenv("STAGE_C_LLM_PLANNER_MAX_BATCHES", "6")
    )
    stage_c_llm_validate_planned_edges_enabled: bool = (
        os.getenv("STAGE_C_LLM_VALIDATE_PLANNED_EDGES_ENABLED", "true").lower() == "true"
    )
    stage_c_llm_validate_min_confidence: float = float(
        os.getenv("STAGE_C_LLM_VALIDATE_MIN_CONFIDENCE", "0.80")
    )

    # Synthetic parent induction is an experimental deterministic coverage stage.
    synthetic_parent_induction_enabled: bool = (
        os.getenv("SYNTHETIC_PARENT_INDUCTION_ENABLED", "false").lower() == "true"
    )
    synthetic_parent_min_children: int = int(
        os.getenv("SYNTHETIC_PARENT_MIN_CHILDREN", "2")
    )
    synthetic_parent_max_parents: int = int(
        os.getenv("SYNTHETIC_PARENT_MAX_PARENTS", "8")
    )
    synthetic_parent_max_children_per_parent: int = int(
        os.getenv("SYNTHETIC_PARENT_MAX_CHILDREN_PER_PARENT", "6")
    )
    synthetic_parent_min_child_score: float = float(
        os.getenv("SYNTHETIC_PARENT_MIN_CHILD_SCORE", "0.40")
    )
    synthetic_parent_docfreq_score_floor: float = float(
        os.getenv("SYNTHETIC_PARENT_DOCFREQ_SCORE_FLOOR", "0.32")
    )
    synthetic_parent_docfreq_min_child_df: int = int(
        os.getenv("SYNTHETIC_PARENT_DOCFREQ_MIN_CHILD_DF", "5")
    )
    synthetic_parent_global_root_enabled: bool = (
        os.getenv("SYNTHETIC_PARENT_GLOBAL_ROOT_ENABLED", "true").lower() == "true"
    )
    synthetic_parent_global_root_label: str = os.getenv(
        "SYNTHETIC_PARENT_GLOBAL_ROOT_LABEL",
        "machine learning concept",
    )
    synthetic_parent_attach_existing_roots: bool = (
        os.getenv("SYNTHETIC_PARENT_ATTACH_EXISTING_ROOTS", "true").lower() == "true"
    )
    synthetic_parent_max_existing_roots: int = int(
        os.getenv("SYNTHETIC_PARENT_MAX_EXISTING_ROOTS", "8")
    )

    # Generic single-token anchors are useful as roots but too risky as free-form concepts.
    generic_anchor_min_doc_freq: int = int(os.getenv("GENERIC_ANCHOR_MIN_DOC_FREQ", "4"))
    generic_anchor_min_quality_score: float = float(
        os.getenv("GENERIC_ANCHOR_MIN_QUALITY_SCORE", "0.68")
    )
    generic_anchor_parent_min_doc_freq: int = int(
        os.getenv("GENERIC_ANCHOR_PARENT_MIN_DOC_FREQ", "4")
    )
    generic_anchor_parent_min_score: float = float(
        os.getenv("GENERIC_ANCHOR_PARENT_MIN_SCORE", "0.72")
    )

    # Logging
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

    # Health server
    health_port: int = int(os.getenv("HEALTH_PORT", "8081"))

    # Exchange / queue names
    exchange: str = "taxonomy"
    queue_import: str = "taxonomy.import"
    queue_nlp: str = "taxonomy.nlp"
    queue_terms: str = "taxonomy.terms"
    queue_build: str = "taxonomy.build"
    queue_evaluate: str = "taxonomy.evaluate"


config = Config()
