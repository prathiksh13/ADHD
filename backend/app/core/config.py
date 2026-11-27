from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Backend-only settings; values are loaded from backend/.env or process env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Attune API"
    environment: str = "development"
    api_v1_prefix: str = "/api/v1"
    firebase_project_id: str | None = None
    google_application_credentials: Path | None = None
    firestore_database_id: str = "(default)"
    frontend_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    log_level: str = "INFO"
    # Restored EEG model and transient-upload contract.
    eeg_model_dir: Path = BACKEND_ROOT.parent / "models"
    eeg_model_bundle_path: Path | None = None
    eeg_threshold: float = 0.5
    eeg_max_upload_bytes: int = 52_428_800
    eeg_encryption_key: str | None = None
    eeg_target_sfreq: float = 250.0
    eeg_window_seconds: float = 4.0
    eeg_window_overlap: float = 0.5
    eeg_reject_amplitude_uv: float = 350.0
    # Optional OpenAI-compatible Llama endpoint used only for plain-language EEG
    # explanations. Raw EEG, recordings and identifiers are never sent. When the
    # endpoint is unset or fails, a deterministic explanation is stored instead.
    llama_enabled: bool = True
    llama_api_url: str | None = None
    llama_api_key: str | None = None
    llama_model: str = "openai/gpt-oss-120b"
    llama_timeout_seconds: float = 45.0
    rag_directory: Path = BACKEND_ROOT / ".attune-rag"
    rag_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    rag_chat_model: str = "openai/gpt-oss-120b"
    rag_chat_fallback_model: str = "openai/gpt-oss-20b"
    rag_chat_max_tokens: int = Field(1200, ge=256, le=4096)
    rag_chat_temperature: float = Field(0.15, ge=0, le=1)
    rag_agent_max_iterations: int = Field(3, ge=1, le=3)
    rag_research_enabled: bool = False
    rag_fetch_enabled: bool = False
    rag_web_enabled: bool = True
    rag_reranker: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    rag_chunk_tokens: int = Field(500, ge=64, le=1200)
    rag_overlap_tokens: int = Field(80, ge=0, le=400)
    rag_candidates: int = Field(20, ge=5, le=80)
    rag_evidence_limit: int = Field(8, ge=1, le=8)
    # Optional private Firebase Cloud Storage bucket for generated PDF reports.
    firebase_storage_bucket: str | None = None
    # Generated EEG report PDFs stored in Firestore must stay under the 1 MiB document limit.
    eeg_report_max_bytes: int = 900_000
    # Hardening (see app/core/hardening.py). A limit of 0 disables that limiter.
    max_request_bytes: int = 262_144
    rate_limit_per_minute: int = 240  # per authenticated caller
    rate_limit_ip_per_minute: int = 600  # per client address
    # Trust X-Forwarded-For for the client address. Enable ONLY behind a proxy that overwrites it.
    trust_proxy_headers: bool = False
    # Enables GET /metrics (Prometheus text) for callers sending this bearer token. Unset = disabled.
    metrics_token: str | None = None

    @property
    def cors_origin_list(self) -> list[str]:
        origins: list[str] = []
        for raw in (self.frontend_url, *self.cors_origins.split(",")):
            origin = raw.strip().rstrip("/")
            if origin and origin not in origins:
                origins.append(origin)
        return origins


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
