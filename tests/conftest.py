import os
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from scoped_analyst.gateway import FUNCTION_QUERY, Gateway
from scoped_analyst.generate import MIGRATION
from scoped_analyst.manifest import load_project
from scoped_analyst.migrate import migrate
from scoped_analyst.seed import MEMBERS, seed
from scoped_analyst.tokens import Principal, issue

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


GATEWAY_PASSWORD = os.environ.get("GATEWAY_PASSWORD", "gateway")


@dataclass(frozen=True)
class Database:
    admin_url: str
    gateway_url: str


@pytest.fixture(scope="session")
def database() -> Database:
    """A migrated database with the demo data."""
    admin_url = fresh_database("scoped_analyst_test")
    gateway_url = make_conninfo(admin_url, user="gateway", password=GATEWAY_PASSWORD)
    migrate(admin_url, ROOT, gateway_url)
    seed(admin_url)
    return Database(admin_url, gateway_url)


@pytest.fixture(scope="session")
def functions(database) -> frozenset[str]:
    """The function names that the gateway gives to the guard."""
    with psycopg.connect(database.admin_url) as conn:
        return frozenset(name for (name,) in conn.execute(FUNCTION_QUERY))


SECRET = "test-secret-" + "x" * 32


def token_for(member_id: int, **changes) -> str:
    member = next(m for m in MEMBERS if m[0] == member_id)
    fields = {"member_id": member[0], "org_id": member[1], "team_id": member[2], "role": member[4]}
    return issue(Principal(**(fields | changes)), SECRET)


@pytest.fixture(scope="session")
def project():
    return load_project(ROOT)


@pytest.fixture
def gateway(database, project):
    return Gateway(database.gateway_url, project, SECRET)
