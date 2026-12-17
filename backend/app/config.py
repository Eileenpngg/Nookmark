from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables (or a local .env file)."""

    # Project-root .env when run from backend/, or backend/.env. Docker passes env vars directly.
    model_config = SettingsConfigDict(env_file=("../.env", ".env"), extra="ignore")

    database_url: str = "sqlite:///./data/nookmark.db"
    # SecretStr: never shown in logs, errors or repr.
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "qwen/qwen3.8-27b"
    # Vision model calls (cached answers don't count). "Per day" means the last 24 hours.
    identify_per_minute: int = 5
    identify_per_day: int = 50
    identify_all_users_per_day: int = 300
    # Send the session cookie over HTTPS only. Chrome and Firefox count http://localhost as
    # secure, so this works locally too; only turn it off for another local host name.
    cookie_secure: bool = True
    # Comma-separated list of frontend origins allowed to call the API.
    cors_origins: str = "http://localhost:5180"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
