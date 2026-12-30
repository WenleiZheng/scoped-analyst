"""DEMO ONLY. Build a token from the members table.

A real system gets the token from its authentication service. Never let a caller
choose a member id in production.
"""

import psycopg

from .tokens import Principal, issue


def demo_token(admin_url: str, member_id: int, secret: str) -> str:
    with psycopg.connect(admin_url) as conn:
        row = conn.execute(
            "SELECT org_id, team_id, role FROM analytics.members WHERE member_id = %s",
            (member_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"no member {member_id}")
    return issue(Principal(member_id, *row), secret)
