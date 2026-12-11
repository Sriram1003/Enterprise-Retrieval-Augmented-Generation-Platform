from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or a .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./rag_platform.db"
    auth_issuer: str = ""
    auth_client_id: str = ""
    auth_required_scopes: str = ""
    llm_provider: str = "openai"
    openai_api_key: str | None = None
    gemini_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = "gpt-4o-mini"
    upload_dir: Path = Path("backend/uploads")
    qdrant_path: Path = Path("backend/data/qdrant")
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    max_upload_size_mb: int = Field(default=10, ge=1, le=100)
    max_pdf_pages: int = Field(default=100, ge=1, le=1000)
    max_ocr_pages: int = Field(default=30, ge=1, le=100)
    ocr_page_timeout_seconds: int = Field(default=30, ge=1, le=120)
    ingestion_timeout_seconds: int = Field(default=180, ge=1, le=600)
    max_concurrent_ingestions: int = Field(default=1, ge=1, le=1)
    max_concurrent_searches: int = Field(default=2, ge=1, le=4)
    max_image_dimension: int = Field(default=2400, ge=256, le=4096)
    max_image_pixels: int = Field(default=6000000, ge=65536, le=16000000)
    max_extracted_chars: int = Field(default=500000, ge=1000, le=2000000)
    max_document_chunks: int = Field(default=400, ge=1, le=2000)
    max_docx_expanded_mb: int = Field(default=30, ge=1, le=100)
    parser_address_space_mb: int = Field(default=1536, ge=256, le=4096)
    max_docx_entries: int = Field(default=500, ge=1, le=2000)
    max_zip_ratio: int = Field(default=100, ge=1, le=500)
    upload_requests_per_minute: int = Field(default=5, ge=1, le=60)
    search_requests_per_minute: int = Field(default=15, ge=1, le=120)
    read_requests_per_minute: int = Field(default=60, ge=1, le=300)
    delete_requests_per_minute: int = Field(default=10, ge=1, le=60)
    workspace_requests_per_minute: int = Field(default=3, ge=1, le=20)
    ip_requests_per_minute: int = Field(default=120, ge=1, le=1000)
    max_workspace_documents: int = Field(default=50, ge=1, le=1000)
    max_workspace_storage_mb: int = Field(default=250, ge=1, le=5000)
    max_account_workspaces: int = Field(default=5, ge=1, le=100)
    max_account_storage_mb: int = Field(default=1000, ge=1, le=10000)
    min_free_disk_mb: int = Field(default=512, ge=1, le=100000)
    max_queued_jobs: int = Field(default=20, ge=1, le=100)
    max_workspace_queued_jobs: int = Field(default=5, ge=1, le=50)
    max_ingestion_attempts: int = Field(default=3, ge=1, le=10)
    job_heartbeat_seconds: int = Field(default=10, ge=1, le=60)
    job_lease_seconds: int = Field(default=60, ge=10, le=600)
    job_retention_days: int = Field(default=30, ge=1, le=365)
    max_context_chars: int = Field(default=24000, ge=4000, le=100000)
    max_history_message_chars: int = Field(default=2000, ge=1, le=8000)
    llm_max_output_tokens: int = Field(default=1024, ge=1, le=4096)
    llm_timeout_seconds: int = Field(default=60, ge=1, le=120)
    search_timeout_seconds: int = Field(default=120, ge=1, le=300)
    body_timeout_seconds: int = Field(default=30, ge=1, le=120)
    cors_origins: str = "http://localhost:5173,https://enterprise-retrieval-augmented-gene.vercel.app"
    seed_sample_docs: bool = True
    port: int = 8000
    log_level: str = "INFO"

    @field_validator("llm_provider")
    @classmethod
    def validate_llm_provider(cls, value: str) -> str:
        value = value.lower()
        if value not in {"openai", "gemini", "ollama"}:
            raise ValueError("LLM_PROVIDER must be 'openai', 'gemini', or 'ollama'")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def ensure_directories(self) -> None:
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.qdrant_path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
