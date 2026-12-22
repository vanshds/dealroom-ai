"""Centralized application configuration.

All configuration is sourced from environment variables (via a local .env file
in development). Nothing here should ever contain real secrets - see
backend/.env.example for the documented set of variables.
"""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # General
    app_name: str = "DealRoom AI"
    environment: str = Field(default="development")
    # Comma-separated emails allowed into the shared DealRoom workspace (deals and documents have no per-user owner).
    dealroom_team_emails: str = Field(default="")
    debug: bool = Field(default=True)
    api_v1_prefix: str = "/api/v1"

    # CORS - comma-separated list of allowed origins for the frontend dev server.
    cors_origins: str = Field(default="http://localhost:5173")

    # Database
    # Host port 5433 (not 5432) - see docker-compose.yml for why.
    database_url: str = Field(
        default="postgresql+psycopg://dealroom:dealroom@localhost:5433/dealroom"
    )

    # SEC EDGAR ingestion (M2.2A). SEC requires a descriptive User-Agent
    # identifying the application and a contact address - see
    # https://www.sec.gov/os/webmaster-faq#developers. No default is
    # provided on purpose: a real ingestion run must fail clearly if this
    # isn't configured, rather than send SEC a generic/invalid request.
    sec_user_agent: str | None = Field(default=None)

    # Document Intelligence / RAG foundation (M6). No LLM configuration
    # lives here - this is retrieval infrastructure only (storage,
    # chunking, embeddings), not answer generation.
    document_storage_path: str = Field(default="./data/documents")
    document_max_file_size: int = Field(default=26_214_400)  # 25 MB
    document_chunk_size: int = Field(default=1000)  # characters
    document_chunk_overlap: int = Field(default=200)  # characters

    # "dev" is the only implemented provider (deterministic, no external
    # API). The interface in app.services.embedding_service is designed so
    # "openai" (or another provider) can be added later without touching
    # chunking or retrieval code.
    embedding_provider: str = Field(default="dev")
    embedding_model: str = Field(default="dev-deterministic-v1")
    embedding_dimension: int = Field(default=384)

    # AI Due Diligence Copilot (M7). "mock" is the default so nothing here
    # ever requires API credentials for tests or local dev. Real providers
    # implement the same interface without changing any due-diligence service
    # logic and are selected via configuration alone.
    llm_provider: str = Field(default="mock")  # mock | groq | gemini | anthropic
    llm_model: str = Field(default="claude-opus-5")
    llm_temperature: float = Field(default=0.0)
    llm_max_tokens: int = Field(default=4096)
    llm_timeout_seconds: int = Field(default=30)
    llm_max_retries: int = Field(default=2)
    # Legacy/generic key: still honoured for anthropic, and as a fallback for
    # gemini when GEMINI_API_KEY is not set. Groq uses GROQ_API_KEY.
    llm_api_key: str | None = Field(default=None)
    groq_api_key: str | None = Field(default=None)
    # Rate-limit orchestration (see app.services.llm_resilience). 0 = no client-side budget.
    llm_requests_per_minute: int = Field(default=0)
    llm_tokens_per_minute: int = Field(default=0)
    llm_retry_attempts: int = Field(default=3)
    llm_max_wait_seconds: float = Field(default=45.0)
    # Optional fail-over provider used when the primary keeps failing / is out of quota
    # (e.g. LLM_FALLBACK_PROVIDER=gemini, LLM_FALLBACK_MODEL=gemini-2.5-flash).
    llm_fallback_provider: str = Field(default="")
    llm_fallback_model: str = Field(default="")
    groq_base_url: str = Field(default="https://api.groq.com/openai/v1")
    gemini_api_key: str | None = Field(default=None)

    # Reranker (RAG). "local" is a deterministic, dependency-free reranker
    # used for dev/tests and as the automatic fallback when an external
    # reranker ("cohere" or "voyage") is unreachable or unconfigured.
    reranker_provider: str = Field(default="local")
    reranker_model: str | None = Field(default=None)
    reranker_api_key: str | None = Field(default=None)
    reranker_timeout_seconds: int = Field(default=10)

    # Speech-to-text for management meetings. "mock" never invents a
    # transcript: without a transcript supplied by a test it reports
    # provider_error. Real adapter: "deepgram".
    speech_provider: str = Field(default="mock")
    speech_model: str | None = Field(default=None)
    speech_api_key: str | None = Field(default=None)
    speech_timeout_seconds: int = Field(default=300)
    speech_max_file_bytes: int = Field(default=104_857_600)  # 100 MB

    # Market Data (FMP)
    fmp_api_key: str | None = Field(default=None)
    fmp_base_url: str = Field(default="https://financialmodelingprep.com/stable")
    fmp_timeout: int = Field(default=30)
    fmp_max_retries: int = Field(default=3)
    market_data_history_years: int = Field(default=5)

    # Market Data (Finnhub) - a second, independent market-data provider
    # used only to backfill a quote/snapshot for a specific company FMP's
    # ingested universe doesn't cover, never as part of the FMP pipeline.
    finnhub_api_key: str | None = Field(default=None)
    finnhub_base_url: str = Field(default="https://finnhub.io/api/v1")
    finnhub_timeout: int = Field(default=15)

    # Fincrux (Indian company financials). Free plan: 5 requests a day, so it is only called when the user asks.
    fincrux_api_key: str | None = Field(default=None)

    alphavantage_api_key: str | None = Field(default=None)
    alphavantage_base_url: str = Field(default="https://www.alphavantage.co/query")
    alphavantage_timeout: int = Field(default=15)

    @field_validator("database_url")
    @classmethod
    def _use_psycopg(cls, v: str) -> str:
        """Hosts hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the psycopg driver named."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Settings are cached so the environment is only parsed once per process."""
    return Settings()
