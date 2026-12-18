"""Validated, layered configuration.

Load order: `configs/base.yaml` -> `configs/profiles/<profile>.yaml` -> explicit overrides.
The merged dict is validated by Pydantic (unknown keys rejected, so typos fail loudly).
Secrets never live in YAML: `ProviderSecrets` reads API keys from the environment only.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from shank_assistant.core.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = PROJECT_ROOT / "configs"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AppConfig(_Strict):
    name: str
    data_dir: str = "var"
    display_timezone: str = "Asia/Kolkata"


class SecurityGateConfig(_Strict):
    hosted_approved: bool = False
    smoke_probes_approved: bool = False


class StorageConfig(_Strict):
    sqlite_file: str = "shank.db"
    qdrant_dir: str = "qdrant"


class ResourceConfig(_Strict):
    min_free_ram_gb: float = Field(ge=0.5, le=8.0)
    heavy_lock_timeout_s: float = Field(gt=0, le=3600)
    lock_file: str = "heavy_model.lock"


class EgressConfig(_Strict):
    local_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "::1")
    allow_internal_with_approval: bool = False


class ProviderConfig(_Strict):
    enabled: bool = False
    kind: Literal["hosted", "local"]
    host: str
    base_url: str | None = None
    model: str | None = None
    eligibility: Literal["local", "pending_phase6", "eligible", "blocked_terms", "unavailable"]
    # Phase 6 zero-cost controls: explicit model allowlist (verified free) + conservative limits
    # set BELOW the provider's documented free-tier limits. 0 = no requests allowed.
    models_allowed: tuple[str, ...] = ()
    rpm: int = Field(default=0, ge=0)
    rpd: int = Field(default=0, ge=0)
    tpm: int = Field(default=0, ge=0)
    tpd: int = Field(default=0, ge=0)
    # Phase 7: reasoning models (Groq gpt-oss) spend output tokens on hidden reasoning; "low"
    # keeps the JSON answer inside the budget. None = provider default (parameter not sent).
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    # Output-token budget for this provider; 0 = generation.max_tokens.
    max_output_tokens: int = Field(default=0, ge=0, le=8192)

    @model_validator(mode="after")
    def _hosted_needs_eligibility(self) -> ProviderConfig:
        if self.kind == "hosted" and self.enabled and self.eligibility != "eligible":
            raise ValueError("a hosted provider can only be enabled when eligibility == 'eligible'")
        if self.kind == "hosted" and self.enabled:
            if self.model is None or self.model not in self.models_allowed:
                raise ValueError("hosted model must be in models_allowed (verified free)")
            if self.host == "openrouter.ai" and not self.model.endswith(":free"):
                raise ValueError("OpenRouter models must be ':free' variants")
            if min(self.rpm, self.rpd) <= 0:
                raise ValueError("hosted provider needs explicit rpm/rpd quota limits")
        return self


class LoggingConfig(_Strict):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    json_output: bool = Field(default=True, alias="json")


class IngestionConfig(_Strict):
    """Upload/ingestion safety limits (spec 02-A). Exceeding any limit quarantines the file."""

    max_file_mb: float = Field(default=25.0, gt=0, le=200)
    max_pages: int = Field(default=300, gt=0)
    max_zip_uncompressed_mb: float = Field(default=200.0, gt=0)
    max_zip_ratio: float = Field(default=100.0, gt=1)
    allowed_extensions: tuple[str, ...] = (
        ".pdf",
        ".docx",
        ".xlsx",
        ".csv",
        ".pptx",
        ".html",
        ".htm",
        ".md",
        ".txt",
        ".json",
    )
    # Phase 2: Tesseract measured better on the corpus scans (docs/experiments/ocr_quality.json).
    ocr_engine: Literal["tesseract", "rapidocr"] = "rapidocr"
    ocr_dpi: int = Field(default=200, ge=72, le=400)
    ocr_min_confidence: float = Field(default=0.75, ge=0, le=1)
    ocr_est_ram_gb: float = Field(default=0.6, gt=0)
    # English recogniser (word spaces); the wheel's bundled ch+en model drops spaces.
    ocr_rec_repo: str = "SWHL/RapidOCR"
    ocr_rec_revision: str = "1cfba2e90fc938db55889873735088de210cc173"
    ocr_rec_file: str = "PP-OCRv3/en_PP-OCRv3_rec_infer.onnx"
    ocr_cache_dir: str = "models/rapidocr"  # under app.data_dir
    min_text_chars: int = Field(default=20, ge=1)


class ComponentConfig(_Strict):
    """A pluggable component: registry name + constructor params (one-variable experiments)."""

    name: str
    params: dict[str, Any] = Field(default_factory=dict)


def embedder_catalogue() -> dict[str, dict[str, Any]]:
    """configs/embedders.yaml: pinned identity + model-specific input rules per embedding model."""
    data = _read_yaml(CONFIG_DIR / "embedders.yaml")
    models: dict[str, dict[str, Any]] = data["models"]
    return models


def reranker_catalogue() -> dict[str, dict[str, Any]]:
    """configs/rerankers.yaml: pinned identity, limits and RAM estimates per reranker."""
    models: dict[str, dict[str, Any]] = _read_yaml(CONFIG_DIR / "rerankers.yaml")["models"]
    return models


class EmbeddingConfig(_Strict):
    name: Literal["fastembed", "hashing"] = "fastembed"
    model: str
    dim: int = Field(gt=0)
    cache_dir: str = "models/fastembed"  # relative to app.data_dir
    query_prefix: str = ""
    doc_prefix: str = ""
    # Model input limit in tokens (from the catalogue); longer inputs are refused, never truncated.
    max_tokens: int | None = Field(default=None, gt=0)
    # Title + section path prepended to the EMBEDDING INPUT only (cited text never changes).
    contextual_prefix: bool = True
    batch_size: int = Field(default=16, gt=0)
    threads: int = Field(default=4, gt=0)

    @model_validator(mode="before")
    @classmethod
    def _fill_from_catalogue(cls, data: Any) -> Any:
        """Model-specific values (dim, prefixes, limit) come from the catalogue unless set."""
        if isinstance(data, dict) and data.get("name", "fastembed") == "fastembed":
            entry = embedder_catalogue().get(str(data.get("model")))
            if entry is None:
                raise ValueError(
                    f"embedding model {data.get('model')!r} not in configs/embedders.yaml"
                )
            for key in ("dim", "query_prefix", "doc_prefix", "max_tokens"):
                data.setdefault(key, entry[key])
        return data


class RetrievalConfig(_Strict):
    """Phase 3: strategy = which branches run and how they are fused (ADR 0014).

    dense    vector search only (Phase 1/2 behaviour);
    sparse   SQLite FTS5 BM25 only;
    rrf      both branches, Reciprocal Rank Fusion (rank-based, scale-free);
    weighted both branches, min-max normalised scores, dense_weight * dense + (1 - w) * sparse.
    Every branch applies the access + effective-date filter inside its own query."""

    strategy: Literal["dense", "sparse", "rrf", "weighted"] = "dense"
    top_k: int = Field(default=5, gt=0, le=50)
    candidate_k: int = Field(default=20, gt=0, le=200)  # dense branch candidates
    sparse_k: int = Field(default=30, gt=0, le=200)  # BM25 branch candidates
    fuse_k: int = Field(default=30, gt=0, le=200)  # fused pool handed to the reranker
    rrf_k: int = Field(default=60, gt=0, le=1000)
    dense_weight: float = Field(default=0.5, ge=0, le=1)
    min_score: float = Field(default=0.0, ge=-1, le=1)
    # Phase 5 (ADR 0020): at most N chunks of one document in the front of the authorized fused
    # list (the reranker pool); overflow moves behind, nothing is dropped. 0 = off.
    max_chunks_per_doc: int = Field(default=0, ge=0, le=50)


class RerankConfig(_Strict):
    """Cross-encoder reranking of the fused pool (ADR 0015). `none` keeps fused order."""

    name: Literal["none", "fastembed"] = "none"
    model: str = ""  # key in configs/rerankers.yaml
    max_candidates: int = Field(default=30, gt=0, le=200)
    # Intent-specific pool (P5 hardening, Experiment E): multi-source questions (router intent
    # multi_hop / compare) rerank this many candidates; 0 = same as max_candidates. Keeps the
    # cheap pool for ordinary single-document questions.
    multi_source_max_candidates: int = Field(default=0, ge=0, le=200)
    batch_size: int = Field(default=8, gt=0, le=64)
    # None = ONNX Runtime default (all physical cores): ~30 % faster than 4 threads (measured,
    # MiniLM-L6, 20 pairs: 505 vs 709 ms). Never runs concurrently with the LLM (admission lock).
    threads: int | None = Field(default=None, gt=0)
    # Cap on query+passage tokens scored by the cross-encoder (None = model limit). Lower = faster
    # but the model only reads the start of long chunks; measured in exp_012b. Citations unaffected.
    max_length: int | None = Field(default=None, ge=64, le=8192)
    cache_dir: str = "models/fastembed"  # under app.data_dir (shared with embedders)
    # Keep a small reranker loaded between requests; heavy ones are unloaded after each call so
    # they never overlap with the local LLM (spec 03-B).
    keep_resident: bool = True


class QueryConfig(_Strict):
    """Rules-first query understanding (query/ package, ADR 0016)."""

    router: bool = True
    rewrite_followups: bool = True
    glossary_expansion: bool = True
    max_history_turns: int = Field(default=3, ge=0, le=10)


class AdaptiveConfig(_Strict):
    """Bounded adaptive / corrective retrieval (retrieval/adaptive.py, ADR 0016)."""

    enabled: bool = False
    # P5 hardening, Experiment E: retrieve the router's sub-questions (bounded by max_subqueries,
    # one pass, NO corrective loop) for these intents even when `enabled` is false. Empty = off.
    decompose_intents: tuple[str, ...] = ()
    max_subqueries: int = Field(default=3, ge=1, le=5)
    max_corrective_attempts: int = Field(default=2, ge=0, le=2)
    deadline_ms: int = Field(default=4000, gt=0)
    follow_cross_refs: bool = True
    # Sufficiency: calibrated on the dev set (docs/experiments/exp_014*). A pool is sufficient when
    # the best reranker score >= min_top_score AND query key-term coverage >= min_coverage.
    min_top_score: float = -100.0
    min_coverage: float = Field(default=0.0, ge=0, le=1)
    abstain_without_llm: bool = False


class ContextConfig(_Strict):
    """Evidence assembly for the prompt (generation/context.py)."""

    optimize: bool = False
    max_evidence_tokens: int = Field(default=1800, gt=0)
    dedupe_jaccard: float = Field(default=0.8, gt=0, le=1)
    trim_table_rows: bool = True
    min_table_rows_kept: int = Field(default=3, ge=1)
    # Multi-part questions: list the router's sub-questions in the source notes so the model
    # answers every part (exp_016 screening). Text only; never changes retrieval or access.
    list_parts: bool = False
    # Phase 7: a listed part whose key terms are covered below this share by the verified claims'
    # cited sources is NAMED as not answered (status partial) instead of silently omitted.
    # 0 disables.
    part_coverage_min: float = Field(default=0.0, ge=0.0, le=1.0)
    # P7A: deterministic version-scope note for historical / version questions (ADR 0024).
    version_notes: bool = True


class GenerationConfig(_Strict):
    provider: str = "ollama"
    model: str
    prompt: str = "answer_v1"
    num_ctx: int = Field(default=4096, ge=512, le=32768)
    max_tokens: int = Field(default=512, gt=0, le=4096)
    keep_alive: str = "0"  # unload right after the answer (RAM); eval batches override
    est_ram_gb: float = Field(default=2.1, gt=0)
    timeout_s: float = Field(default=180.0, gt=0)
    # P7A: Ollama "think" flag for hybrid-thinking models (qwen3 -> false); None = not sent.
    think: bool | None = None
    # P9: Ollama CPU threads (None = Ollama's own default). Measured in docs/experiments/p9_perf.
    num_thread: int | None = Field(default=None, ge=1, le=64)
    # API serving only (Phase 7C): keep the local model loaded between questions so Ollama reuses
    # the cached instruction prefix (measured 43-74 s -> 32-35 s). Admission still applies: the
    # model is unloaded before reranking whenever free RAM would fall below the reserve.
    serve_keep_alive: str = "0"
    # Answer-relevance check (P1-044): share of the question's key terms that the verified
    # claims + their source lines + cited titles must mention. 0 disables; calibrated in exp_015.
    min_answer_relevance: float = Field(default=0.0, ge=0.0, le=1.0)
    # Phase 7D: in a multi-claim answer, drop a claim whose cited sources cover less than this
    # share of the BEST claim's question coverage (unasked padding). 0 disables.
    claim_prune_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    # Phase 7: False = a hosted failure yields "unavailable" instead of silently answering with
    # the local model. Used for controlled provider comparisons; production keeps True (local is
    # also the only path for protected evidence, which never reaches a hosted candidate).
    local_fallback: bool = True
    # Phase 7: one bounded re-ask when EVERY claim failed because its quote was not found
    # (e.g. a copied "..." placeholder). Costs one extra model call in that case only.
    quote_repair: bool = False


class VerificationConfig(_Strict):
    """Phase 7 claim verification. NLI = local cross-encoder (generation/nli.py); pinned files are
    fetched only by `tasks.py fetch-models --nli`. Missing files => deterministic checks only, and
    the answer label says so (never a silent pass)."""

    nli_enabled: bool = True
    nli_repo: str = "cross-encoder/nli-deberta-v3-xsmall"
    nli_revision: str = "a150876415327c80daeff35ca6f68f5ed8cf5c24"
    nli_file: str = "onnx/model_quint8_avx2.onnx"
    nli_max_tokens: int = Field(default=256, ge=64, le=512)
    contradiction_threshold: float = Field(default=0.8, gt=0.0, le=1.0)
    negation_entailment: float = Field(default=0.5, gt=0.0, le=1.0)

    def model_dir(self, cache_root: Path) -> Path:
        return (
            cache_root
            / f"models--{self.nli_repo.replace('/', '--')}"
            / "snapshots"
            / self.nli_revision
        )


class GuardrailsConfig(_Strict):
    """Phase 8 guard stack (ADR 0027). Switches exist for ablations; production keeps all on.
    None of these decide access or egress: those stay in auth/, retrieval/, sql/ and egress.py."""

    input_rules: bool = True  # guardrails/injection.check_question before retrieval
    output_guard: bool = True  # guardrails/output_guard on verified claims + final answer
    ingest_injection_scan: bool = True  # quarantine uploads whose text holds AI instructions
    ocr_lowconf: bool = True  # drop claims whose number is only a low-confidence OCR token
    ocr_lowconf_file: str = (
        "ocr_lowconf.json"  # under storage data path (scripts/ocr_confidence.py)
    )


class AttachmentsConfig(_Strict):
    """Phase 10 personal conversation attachments (ADR 0028). Off by default: when disabled, the
    API exposes no attachment routes and the answer path is byte-for-byte the pre-P10 path."""

    enabled: bool = False
    allowed_extensions: tuple[str, ...] = (
        ".pdf", ".docx", ".xlsx", ".csv", ".md", ".txt", ".png", ".jpg", ".jpeg",
    )  # fmt: skip
    max_file_mb: float = Field(default=10.0, gt=0, le=50)
    max_pages: int = Field(default=30, gt=0, le=300)
    max_per_conversation: int = Field(default=5, ge=1, le=20)
    max_text_chars: int = Field(default=200_000, ge=1000)
    max_image_pixels: int = Field(default=25_000_000, ge=10_000)
    process_timeout_s: float = Field(default=120.0, gt=0)
    top_k: int = Field(default=4, ge=1, le=10)
    # Combined questions (no explicit reference to "the attachment"): attachment chunks join the
    # company evidence only above this cosine (bge-small); explicit references use attachments only.
    combined_min_similarity: float = Field(default=0.62, ge=0, le=1)
    retention_hours: float = Field(default=24.0, gt=0)


class ApiConfig(_Strict):
    """Phase 4 local API. Bound to loopback; dev personas are a local-only stand-in for the
    Phase 6 login and are refused unless the bind host is loopback (spec 05-A)."""

    host: str = "127.0.0.1"
    port: int = Field(default=8000, gt=0, lt=65536)
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173")
    dev_identities: bool = (
        False  # Phase 6: real login; dev personas only for tests/explicit local use
    )
    dev_personas: tuple[str, ...] = ()  # employee IDs offered in the persona picker
    session_ttl_min: int = Field(default=480, gt=0, le=1440)
    max_conversations: int = Field(default=200, gt=0)
    history_turns: int = Field(default=4, ge=0, le=20)  # earlier questions passed to rewrite
    retention_days: int = Field(default=30, gt=0)  # chat history expiry (spec 02-C)
    max_queue: int = Field(default=4, gt=0, le=50)  # waiting asks before "busy" (one LLM at a time)


class AuthConfig(_Strict):
    """Phase 6 real sign-in (ADR 0022). Times in minutes; throttle per account and per address."""

    session_idle_min: int = Field(default=30, gt=0, le=480)
    session_absolute_min: int = Field(default=480, gt=0, le=1440)
    password_min_length: int = Field(default=12, ge=12, le=128)
    max_failures_account: int = Field(default=5, gt=0, le=50)
    max_failures_address: int = Field(default=20, gt=0, le=500)
    failure_window_min: int = Field(default=15, gt=0)
    lockout_min: int = Field(default=15, gt=0)
    cookie_secure: bool = False  # http://127.0.0.1 only; REQUIRED true for any non-loopback bind
    seed_accounts: tuple[str, ...] = ()  # demo employees given local passwords by the seed CLI


class SqlConfig(_Strict):
    """Phase 5 structured-data route (spec 02-D, ADR 0020). Bounds are enforced by the sandbox."""

    enabled: bool = True
    db_file: str = "business.sqlite"  # under app.data_dir; built by `tasks.py business-db`
    max_rows: int = Field(default=200, gt=0, le=5000)  # rows returned (LIMIT forced)
    timeout_ms: int = Field(default=1500, gt=0, le=30000)  # progress-handler deadline
    max_joins: int = Field(default=2, ge=0, le=4)
    max_sql_chars: int = Field(default=2000, gt=0, le=20000)
    llm_fallback: bool = False  # local LLM NL->SQL when no template matches (validated identically)
    display_rows: int = Field(default=25, gt=0, le=500)  # rows shown in the answer table


class Settings(_Strict):
    app: AppConfig
    mode: Literal["offline", "hosted"] = "offline"
    security_gate: SecurityGateConfig
    storage: StorageConfig
    resources: ResourceConfig
    egress: EgressConfig
    providers: dict[str, ProviderConfig]
    logging: LoggingConfig
    ingestion: IngestionConfig = IngestionConfig()
    chunking: ComponentConfig
    embedding: EmbeddingConfig
    retrieval: RetrievalConfig = RetrievalConfig()
    reranking: RerankConfig = RerankConfig()
    query: QueryConfig = QueryConfig()
    adaptive: AdaptiveConfig = AdaptiveConfig()
    context: ContextConfig = ContextConfig()
    generation: GenerationConfig
    verification: VerificationConfig = VerificationConfig()
    guardrails: GuardrailsConfig = GuardrailsConfig()
    api: ApiConfig = ApiConfig()
    auth: AuthConfig = AuthConfig()
    sql: SqlConfig = SqlConfig()
    attachments: AttachmentsConfig = AttachmentsConfig()

    @model_validator(mode="after")
    def _hosted_mode_gate(self) -> Settings:
        g = self.security_gate
        if self.mode == "hosted" and not (g.hosted_approved or g.smoke_probes_approved):
            raise ValueError("hosted mode is blocked until the Phase 6 security gate is approved")
        return self

    @property
    def data_path(self) -> Path:
        p = Path(self.app.data_dir)
        return p if p.is_absolute() else PROJECT_ROOT / p

    @property
    def sqlite_path(self) -> Path:
        return self.data_path / self.storage.sqlite_file

    @property
    def business_db_path(self) -> Path:
        return self.data_path / self.sql.db_file

    @property
    def qdrant_path(self) -> Path:
        return self.data_path / self.storage.qdrant_dir

    @property
    def embedding_cache_path(self) -> Path:
        return self.data_path / self.embedding.cache_dir

    @property
    def lock_path(self) -> Path:
        return self.data_path / self.resources.lock_file


class ProviderSecrets(BaseSettings):
    """API keys from environment / .env only. Blank => provider stays disabled."""

    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursive dict merge. A component's `params` mapping is replaced as a unit: parameters of
    one plugin (e.g. recursive chunker) are meaningless for another (e.g. fixed chunker)."""
    out = dict(base)
    for key, value in override.items():
        if key != "params" and isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigError(f"missing config file: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"config root must be a mapping: {path}")
    return data


def load_settings(
    profile: str | None = None,
    overrides: dict[str, Any] | None = None,
    config_dir: Path = CONFIG_DIR,
) -> Settings:
    """Load and validate settings. Profile defaults to env SHANK_PROFILE, else 'offline'."""
    profile = profile or os.environ.get("SHANK_PROFILE", "offline")
    if not profile.replace("_", "").isalnum():
        raise ConfigError("invalid profile name")
    merged = _read_yaml(config_dir / "base.yaml")
    merged = deep_merge(merged, _read_yaml(config_dir / "profiles" / f"{profile}.yaml"))
    if overrides:
        merged = deep_merge(merged, overrides)
    try:
        return Settings.model_validate(merged)
    except ValidationError as exc:
        raise ConfigError(str(exc)) from exc
