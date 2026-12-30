"""Ground truth comes from an admin connection with row security off."""

import psycopg
import pytest

from conftest import token_for


@pytest.fixture
def truth(database):
    with psycopg.connect(database.admin_url) as conn:
        conn.execute("SET row_security = off")
        yield lambda where: conn.execute(
            f"SELECT count(*) FROM analytics.transactions WHERE {where}"
        ).fetchone()[0]


def count(gateway, member_id: int, where: str = "true") -> int:
    sql = f"SELECT count(*) FROM transactions WHERE {where}"
    return gateway.execute_query(token_for(member_id), sql).rows[0][0]


@pytest.mark.parametrize("member_id, where", [
    (101, "org_id = 1"),
    (201, "org_id = 2"),
    (104, "org_id = 1"),
    (103, "org_id = 1 AND team_id = 11"),
    (105, "org_id = 1 AND team_id = 12"),
    (102, "org_id = 1 AND member_id = 102"),
    (203, "org_id = 2 AND member_id = 203"),
])
def test_row_scope(gateway, truth, member_id, where):
    assert truth(where) > 0
    assert count(gateway, member_id) == truth(where)


def test_organizations_are_isolated(gateway, truth):
    assert count(gateway, 101) + count(gateway, 201) == truth("true")
    assert count(gateway, 101, "org_id = 2") == 0


@pytest.mark.parametrize("member_id", [101, 103, 102])
def test_a_wider_where_clause_changes_nothing(gateway, member_id):
    assert count(gateway, member_id, "org_id = 2 OR true") == count(gateway, member_id)


def test_employee_schema(gateway):
    access = gateway.resolve_access(token_for(102))
    assert access.table_names == {"members", "transactions"}
    text = access.render()
    for hidden in ("bank_accounts", "counterparty_iban", "email", "iban"):
        assert hidden not in text


def test_accountant_and_manager_schema(gateway):
    accountant = gateway.resolve_access(token_for(104)).render()
    assert "counterparty_iban" in accountant and "bank_accounts" in accountant
    assert "email" not in accountant
    manager = gateway.resolve_access(token_for(103)).render()
    assert "bank_accounts" in manager and "iban" not in manager


def test_descriptions_are_in_the_schema(gateway):
    text = gateway.resolve_access(token_for(101)).render()
    assert "The amount is always positive" in text
    assert "debit (money out) or credit (money in)" in text


def test_result_is_json_safe(gateway):
    result = gateway.execute_query(
        token_for(101),
        "SELECT amount, created_at, settled_at FROM transactions ORDER BY transaction_id LIMIT 1",
    )
    assert result.columns == ["amount", "created_at", "settled_at"]
    assert isinstance(result.rows[0][0], str) and result.rows[0][1].startswith("2026-")
    assert result.truncated is False


def test_percent_sign_in_sql(gateway):
    sql = "SELECT count(*) FROM transactions WHERE counterparty_name LIKE '%Rail%'"
    assert gateway.execute_query(token_for(101), sql).rows[0][0] > 0


@pytest.mark.parametrize("member_id, words", [
    (101, "all rows of their organization"),
    (103, "only the rows of their own team"),
    (102, "only their own rows"),
])
def test_the_schema_text_says_which_rows_are_visible(gateway, member_id, words):
    assert words in gateway.resolve_access(token_for(member_id)).render()
