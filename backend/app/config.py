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


settings = Settings()
