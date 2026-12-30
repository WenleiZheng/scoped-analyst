"""Apply the generated migration and set the gateway password."""

from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from .generate import GATEWAY_ROLE, MIGRATION


def migrate(admin_url: str, root: Path, gateway_url: str) -> None:
    password = conninfo_to_dict(gateway_url).get("password")
    if not password:
        raise ValueError("GATEWAY_DATABASE_URL must contain a password")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute((root / MIGRATION).read_text(encoding="utf-8"))
        conn.execute(
            sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                sql.Identifier(GATEWAY_ROLE), sql.Literal(password)
            )
        )
