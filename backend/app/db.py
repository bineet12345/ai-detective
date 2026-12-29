"""Two ways into the database.

admin_connection    - owner account: creates and loads data.
readonly_connection - what the AI agents use. It can only SELECT from the case
                      schemas and cannot see the answer key.
"""
import psycopg
from psycopg.rows import dict_row

from .config import settings


def _connect(user: str, password: str) -> psycopg.Connection:
    return psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.postgres_db,
        user=user,
        password=password,
        row_factory=dict_row,
        connect_timeout=5,
    )


def admin_connection() -> psycopg.Connection:
    return _connect(settings.postgres_user, settings.postgres_password)


def readonly_connection() -> psycopg.Connection:
    return _connect(settings.readonly_user, settings.readonly_password)
