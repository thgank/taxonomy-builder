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
    fuzz_threshold: int = int(os.getenv("FUZZ_THRESHOLD", "85"))
    max_depth: int = int(os.getenv("MAX_DEPTH", "6"))

    # Quality gate
    quality_min_edge_density: float = float(os.getenv("QUALITY_MIN_EDGE_DENSITY", "0.20"))
    quality_min_largest_component_ratio: float = float(
        os.getenv("QUALITY_MIN_LARGEST_COMPONENT_RATIO", "0.40")
    )
    # Children of the largest class against the median one; the root and the categories below it do not count.
    quality_max_hubness: float = float(os.getenv("QUALITY_MAX_HUBNESS", "50.0"))
    quality_max_lexical_noise_rate: float = float(os.getenv("QUALITY_MAX_LEXICAL_NOISE_RATE", "0.05"))
    cross_lang_consistency_min: float = float(os.getenv("CROSS_LANG_CONSISTENCY_MIN", "0.80"))
    per_lang_min_coverage: float = float(os.getenv("PER_LANG_MIN_COVERAGE", "0.45"))

    # Text encoder that compares the sentences around a term with the definitions of its senses
    embedding_backend: str = os.getenv("EMBEDDING_BACKEND", "sentence_transformers")
    embedding_model_name: str = os.getenv("EMBEDDING_MODEL_NAME") or "intfloat/multilingual-e5-small"
    embedding_batch_size: int = int(os.getenv("EMBEDDING_BATCH_SIZE", "32"))

    # Optional review of the least certain edges by a language model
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
    llm_prompt_evidence_top_k: int = int(os.getenv("LLM_PROMPT_EVIDENCE_TOP_K", "4"))
    llm_reject_confidence: float = float(os.getenv("LLM_REJECT_CONFIDENCE", "0.75"))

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
