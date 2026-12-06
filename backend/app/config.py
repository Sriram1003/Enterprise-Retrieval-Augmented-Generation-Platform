from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or a .env file."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./rag_platform.db"
    llm_provider: str = "openai"
    openai_api_key: str | None = None
    gemini_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    llm_model: str = "gpt-4o-mini"
    upload_dir: Path = Path("backend/uploads")
    qdrant_path: Path = Path("backend/data/qdrant")
    qdrant_url: str | None = None
    qdrant_api_key: str | None = None
    max_upload_size_mb: int = Field(default=50, ge=1, le=500)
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
