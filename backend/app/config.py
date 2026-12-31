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
    # One line per vision model call, no screenshots or answers (app.model_calls).
    model_call_log: str = "data/model-calls.jsonl"
    # Ranking search results by photo (app.matching). Runs on our own CPU, no API key.
    # Other FastEmbed image models: Qdrant/Unicom-ViT-B-32, google/siglip2-base-patch16-224.
    match_model: str = "Qdrant/clip-ViT-B-32-vision"
    model_cache_dir: str = "data/models"  # ~340 MB (+ ~250 MB text model), downloaded on first use
    match_per_minute: int = 30  # rankings (Google matches and shop search pages)
    # How much "looks like the description" counts next to "looks like the screenshot".
    # Set to 2 after an early check on 8 cases; the 22-case test (accuracy.ranking) didn't support
    # it: photo only (0) did as well or better. Under review.
    match_text_weight: float = 2.0
    # Google Shopping results through SerpApi (app.shopping). Free plan: 250 searches a month.
    # One identify = 1 search; opening a match = 1 more (the shop's own link). Repeats are cached.
    serpapi_key: SecretStr = SecretStr("")
    shopping_per_day: int = 15  # per user, rolling 24 hours
    shopping_all_users_per_day: int = 25
    shopping_cache_hours: int = 24
    # Visual search (Google Lens by screenshot, app.visual): 1-2 SerpApi searches each (the
    # upload may count too), so its own lower caps. It also counts towards the shopping caps.
    visual_per_day: int = 5  # per user, rolling 24 hours
    visual_all_users_per_day: int = 10
    # Photo search starts by itself when none of the text matches has a photo at least this
    # like the screenshot (photo_score, -1 to 1). 0 = only on request or when nothing is found.
    # A trial value: on the 22 test screenshots 0.85 would start it for 10, including 3 of the 4
    # with no right product in the top 3. The score alone doesn't tell right from wrong well.
    visual_auto_below: float = 0.85
    # Send the session cookie over HTTPS only. Chrome and Firefox count http://localhost as
    # secure, so this works locally too; only turn it off for another local host name.
    cookie_secure: bool = True
    # Comma-separated list of frontend origins allowed to call the API.
    cors_origins: str = "http://localhost:5180"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
