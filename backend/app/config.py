"""Settings, read from environment variables (docker compose fills them from .env)."""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    postgres_user: str = "detective"
    postgres_password: str = "detective_local"
    postgres_db: str = "detective"
    readonly_user: str = "detective_ro"
    readonly_password: str = "detective_ro_local"
    db_host: str = "localhost"
    db_port: int = 5433

    llm_api_key: str = ""
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-120b"
    llm_requests_per_minute: int = 10
    llm_tokens_per_minute: int = 8000


settings = Settings()
