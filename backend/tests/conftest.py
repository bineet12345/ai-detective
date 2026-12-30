"""Stops with one clear message if the data is not ready, instead of many confusing errors."""
import pytest

from app.datagen.scenarios import CASES
from app.db import admin_connection
from app.seed import is_seeded


def pytest_configure(config):
    try:
        with admin_connection() as conn:
            ready = is_seeded(conn)
    except Exception as e:
        pytest.exit(f"The database is not reachable. Start the app first: docker compose up\n{e}", returncode=1)
    if not ready:
        pytest.exit(f"The data is still loading. Wait until the app says '{len(CASES)} cases are ready', then try again.", returncode=1)
