from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Practice Desk"
    ENVIRONMENT: str = "development"
    DEBUG: bool = False

    # Database
    DATABASE_URL: str = "sqlite:///./practice_desk_dev.db"
    TEST_DATABASE_URL: str = ""

    # Security
    SECRET_KEY: str = "dev-only-insecure-key-change-me-in-production-32-bytes-minimum!!"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 720

    # CORS
    CORS_ORIGINS: str = "http://localhost:5173"

    # Storage & Upload Limits
    STORAGE_ROOT: str = "./storage"
    MAX_UPLOAD_MB: int = 25
    MAX_DOCS_PER_WORKSPACE: int = 50
    MAX_PAGES_PER_PDF: int = 200

    # Worker & OCR
    WORKER_CONCURRENCY: int = 1
    OCR_MAX_CONCURRENCY: int = 1
    JOB_MAX_RETRIES: int = 3
    OCR_ENABLED: bool = True

    # Retrieval & Cache
    EMBEDDING_DIM: int = 384
    EMBEDDING_VERSION: str = "fhash-v1"
    RETRIEVAL_VERSION: str = "hybrid-rrf-v1"
    CACHE_MAX_ENTRIES: int = 256
    CACHE_TTL_SECONDS: int = 300

    # LLM (Gemini)
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-flash-latest"
    LLM_TIMEOUT_SECONDS: int = 30
    DEMO_MODE: bool = True
    DEMO_PASSWORD: str = "DemoPass123!"

    @field_validator("STORAGE_ROOT")
    @classmethod
    def ensure_storage_path(cls, value: str) -> str:
        return str(Path(value))

    @property
    def cors_origin_list(self) -> List[str]:
        origins = [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]
        return origins

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024

    def validate_production_secrets(self) -> None:
        if self.ENVIRONMENT.lower() == "production":
            if len(self.SECRET_KEY.encode("utf-8")) < 32 or "CHANGE_ME" in self.SECRET_KEY or "dev-only" in self.SECRET_KEY:
                raise RuntimeError("Production SECRET_KEY must be high-entropy and at least 32 bytes.")
            if "*" in self.cors_origin_list:
                raise RuntimeError("Wildcard CORS origin is forbidden in production.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
