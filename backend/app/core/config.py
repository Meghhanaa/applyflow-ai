from __future__ import annotations

import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"
STORAGE_DIR = DATA_DIR / "storage"
RESUMES_DIR = STORAGE_DIR / "resumes"
UPLOADS_DIR = STORAGE_DIR / "uploads"
SCREENSHOTS_DIR = STORAGE_DIR / "screenshots"

for _d in (DATA_DIR, STORAGE_DIR, RESUMES_DIR, UPLOADS_DIR, SCREENSHOTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)


def _load_or_create_secret(filename: str, env_var: str, generator) -> str:
    env_val = os.getenv(env_var)
    if env_val:
        return env_val
    secret_file = DATA_DIR / filename
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()
    val = generator()
    secret_file.write_text(val, encoding="utf-8")
    try:
        os.chmod(secret_file, 0o600)
    except OSError:
        pass
    return val


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str = "ApplyFlow AI"
    API_V1_PREFIX: str = "/api/v1"
    DATABASE_URL: str = f"sqlite:///{(DATA_DIR / 'applyflow.db').as_posix()}"
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    COOKIE_NAME: str = "applyflow_session"
    ALLOW_LIVE_EXTERNAL_SUBMISSION: bool = False  # User can enable per-action or via config

    # Optional system-level LLM / SMTP defaults (users can also set encrypted per-user keys)
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""

    @property
    def jwt_secret(self) -> str:
        import secrets
        return _load_or_create_secret(".jwt.secret", "APP_JWT_SECRET", lambda: secrets.token_urlsafe(48))

    @property
    def encryption_key(self) -> str:
        from cryptography.fernet import Fernet
        return _load_or_create_secret(".master.key", "APP_ENCRYPTION_KEY", lambda: Fernet.generate_key().decode("utf-8"))


settings = Settings()

