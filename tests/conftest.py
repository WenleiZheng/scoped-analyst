import os
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from scoped_analyst.generate import MIGRATION

ROOT = Path(__file__).resolve().parents[1]
SERVER_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql://admin:admin@127.0.0.1:5432/analyst"
)


def fresh_database(name: str) -> str:
    """Create an empty database and return its admin connection string."""
    with psycopg.connect(SERVER_URL, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}"')
    return make_conninfo(SERVER_URL, dbname=name)


@pytest.fixture(scope="session")
def migration_sql() -> str:
    return (ROOT / MIGRATION).read_text(encoding="utf-8")
