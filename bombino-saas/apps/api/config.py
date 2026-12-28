import os
from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV_LOCAL = Path(__file__).resolve().parents[3] / ".env.local"


class Settings(BaseSettings):
    PROJECT_NAME: str = "Bombino Belts API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    # Database
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://bombino:password@localhost:5432/bombino",
    )
    DATABASE_URL_UNPOOLED: str = os.getenv("DATABASE_URL_UNPOOLED", "")

    # Security — RS256 asymmetric key pair (PEM strings).
    # Generate locally:
    #   openssl genrsa -out private.pem 2048
    #   openssl rsa -in private.pem -pubout -out public.pem
    # Then set JWT_PRIVATE_KEY and JWT_PUBLIC_KEY env vars (or in .env).
    ALGORITHM: str = "RS256"
    JWT_PRIVATE_KEY: str = os.getenv("JWT_PRIVATE_KEY", "")
    JWT_PUBLIC_KEY: str = os.getenv("JWT_PUBLIC_KEY", "")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Services
    CUTTING_ENGINE_URL: str = os.getenv("CUTTING_ENGINE_URL", "http://localhost:8001")
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")

    # GSTIN Lookup API (optional; falls back to state code derivation when unset)
    GST_API_KEY: str = os.getenv("GST_API_KEY", "")
    GST_API_PROVIDER: str = os.getenv("GST_API_PROVIDER", "gstincheck")
    GST_API_URL: str = os.getenv("GST_API_URL", "")

    @model_validator(mode="after")
    def _require_rsa_keys(self) -> "Settings":
        # RSA keys are optional until JWT auth routes are enabled.
        return self

    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local", str(_ROOT_ENV_LOCAL)),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
