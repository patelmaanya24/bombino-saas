import os
from pydantic import model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    PROJECT_NAME: str = "Bombino Belts API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    # Database
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql+asyncpg://bombino:password@localhost:5432/bombino",
    )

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

    @model_validator(mode="after")
    def _require_rsa_keys(self) -> "Settings":
        missing = []
        if not self.JWT_PRIVATE_KEY.strip():
            missing.append("JWT_PRIVATE_KEY")
        if not self.JWT_PUBLIC_KEY.strip():
            missing.append("JWT_PUBLIC_KEY")
        if missing:
            raise ValueError(
                f"Missing required environment variable(s): {', '.join(missing)}. "
                "Generate an RSA key pair and set them in your environment or .env file:\n"
                "  openssl genrsa -out private.pem 2048\n"
                "  openssl rsa -in private.pem -pubout -out public.pem"
            )
        return self

    class Config:
        case_sensitive = True


settings = Settings()
