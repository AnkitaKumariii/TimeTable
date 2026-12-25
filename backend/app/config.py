from __future__ import annotations

import logging
import secrets
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("uvicorn.error")

DEFAULT_ADMIN_PASSWORD = "changeme"
# Published in this repository, so never safe to sign tokens with.
_PUBLIC_JWT_SECRETS = {
    "",
    "dev-secret-key-change-in-production",
    "changeme-generate-a-real-secret",
}

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_ENV_PATH, ".env"),
        extra="ignore",
    )

    # Database
    database_url: str = "sqlite:///./nitaTime.db"
    turso_auth_token: str = ""

    # JWT
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 10080  # 7 days

    # Admin seed
    admin_username: str = "admin"
    admin_password: str = DEFAULT_ADMIN_PASSWORD

    # CORS – stored as comma-separated string, parsed into a list
    cors_origins: str = "http://localhost:5173"

    @model_validator(mode="after")
    def replace_public_jwt_secret(self) -> "Settings":
        if self.jwt_secret_key.strip() in _PUBLIC_JWT_SECRETS:
            self.jwt_secret_key = secrets.token_urlsafe(48)
            logger.warning(
                "JWT_SECRET_KEY is not set. Using a random key: everyone is "
                "signed out whenever the server restarts."
            )
        return self

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_turso(self) -> bool:
        return self.database_url.startswith("libsql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()
