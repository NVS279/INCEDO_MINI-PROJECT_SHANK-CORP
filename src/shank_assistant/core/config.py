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

    @model_validator(mode="after")
    def _hosted_needs_eligibility(self) -> ProviderConfig:
        if self.kind == "hosted" and self.enabled and self.eligibility != "eligible":
            raise ValueError("a hosted provider can only be enabled when eligibility == 'eligible'")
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
    top_k: int = Field(default=5, gt=0, le=50)
    candidate_k: int = Field(default=20, gt=0, le=200)
    min_score: float = Field(default=0.0, ge=-1, le=1)


class GenerationConfig(_Strict):
    provider: str = "ollama"
    model: str
    prompt: str = "answer_v1"
    num_ctx: int = Field(default=4096, ge=512, le=32768)
    max_tokens: int = Field(default=512, gt=0, le=4096)
    keep_alive: str = "0"  # unload right after the answer (RAM); eval batches override
    est_ram_gb: float = Field(default=2.1, gt=0)
    timeout_s: float = Field(default=180.0, gt=0)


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
    generation: GenerationConfig

    @model_validator(mode="after")
    def _hosted_mode_gate(self) -> Settings:
        if self.mode == "hosted" and not self.security_gate.hosted_approved:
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
