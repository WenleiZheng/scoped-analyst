"""Attacks that skip the static guard. The database must hold on its own."""

from dataclasses import replace

import psycopg
import pytest

from conftest import ROOT, SECRET, fresh_database, token_for
from scoped_analyst.gateway import Gateway, GatewayError
from scoped_analyst.generate import render
from scoped_analyst.tokens import Principal, issue

EMPLOYEE = 102
ADMIN = 101


def unguarded(gateway, sql: str, member_id: int = EMPLOYEE):
    """Run SQL as the gateway does, without the guard."""
    with gateway._session(token_for(member_id)) as conn:
        return gateway._run(conn, sql)


def denied(action) -> GatewayError:
    with pytest.raises(GatewayError) as caught:
        action()
    assert caught.value.code == "PERMISSION_DENIED"
    return caught.value


def test_agent_cannot_change_its_scope(gateway):
    sql = "SELECT set_config('app.scope', 'org', true), count(*) FROM transactions"
    assert "set_config" in denied(lambda: unguarded(gateway, sql)).message


def test_pg_settings_update_cannot_change_the_scope(gateway):
    with gateway._session(token_for(EMPLOYEE)) as conn:
        with pytest.raises(psycopg.Error):
            conn.execute("UPDATE pg_settings SET setting = 'org' WHERE name = 'app.scope'")


def test_delete_fails_in_a_read_only_transaction(gateway):
    with pytest.raises(GatewayError) as caught:
        with gateway._session(token_for(ADMIN)) as conn:
            conn.execute("DELETE FROM transactions")
    assert isinstance(caught.value.__cause__, psycopg.errors.ReadOnlySqlTransaction)


def test_gateway_login_reads_nothing_after_reset_role(gateway):
    with gateway._session(token_for(EMPLOYEE)) as conn:
        conn.execute("RESET ROLE")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT count(*) FROM analytics.transactions")


@pytest.mark.parametrize("statement", [
    "SELECT 1; RESET ROLE",
    "SELECT 1; SET app.scope = 'org'",
    "SET app.scope = 'org'",
])
def test_the_cursor_takes_one_query_only(gateway, statement):
    with pytest.raises(GatewayError) as caught:
        unguarded(gateway, statement)
    assert caught.value.code == "INVALID_QUERY"


@pytest.mark.parametrize("role", ["agent_admin", "agent_employee"])
def test_role_without_scope_gets_an_error(database, role):
    with psycopg.connect(database.gateway_url) as conn:
        conn.execute(f"SET ROLE {role}")
        with pytest.raises(psycopg.errors.UndefinedObject, match="app.org_id"):
            conn.execute("SELECT count(*) FROM analytics.transactions")


@pytest.mark.parametrize("sql", [
    "SELECT * FROM transactions",
    "SELECT counterparty_iban FROM transactions",
    "SELECT count(*) FROM transactions WHERE counterparty_iban LIKE 'XX%'",
    "SELECT * FROM members",
    "SELECT balance FROM bank_accounts",
])
def test_hidden_columns(gateway, sql):
    denied(lambda: unguarded(gateway, sql))


@pytest.mark.parametrize("token, code", [
    (issue(Principal(101, 1, None, "admin"), "forged-" + "z" * 40), "UNAUTHENTICATED"),
    (issue(Principal(101, 1, None, "admin"), SECRET, ttl_seconds=-10), "UNAUTHENTICATED"),
    ("not-a-token", "UNAUTHENTICATED"),
    (issue(Principal(101, 1, None, "root"), SECRET), "PERMISSION_DENIED"),
], ids=["forged", "expired", "garbage", "unknown role"])
def test_bad_token(gateway, token, code):
    for call in (lambda: gateway.resolve_access(token),
                 lambda: gateway.execute_query(token, "SELECT 1")):
        with pytest.raises(GatewayError) as caught:
            call()
        assert caught.value.code == code


def test_row_cap(database, project):
    gateway = Gateway(database.gateway_url, project, SECRET, max_rows=10)
    result = gateway.execute_query(token_for(ADMIN), "SELECT transaction_id FROM transactions")
    assert len(result.rows) == 10 and result.truncated


def test_statement_timeout(database, project):
    gateway = Gateway(database.gateway_url, project, SECRET, statement_timeout_ms=50)
    sql = ("SELECT count(*) FROM transactions a, transactions b, transactions c "
           "WHERE a.amount + b.amount > c.amount")
    with pytest.raises(GatewayError) as caught:
        gateway.execute_query(token_for(ADMIN), sql)
    assert caught.value.code == "TIMEOUT"


def with_disabled_accounts(project):
    datasets = tuple(
        replace(d, enabled=False) if d.name == "bank_accounts" else d for d in project.datasets
    )
    return replace(project, datasets=datasets)


def test_disabled_dataset_is_hidden_and_rejected(database, project):
    # The database still has the old grants here. This tests the gateway layer.
    gateway = Gateway(database.gateway_url, with_disabled_accounts(project), SECRET)
    token = token_for(ADMIN)
    assert "bank_accounts" not in gateway.resolve_access(token).table_names
    denied(lambda: gateway.execute_query(token, "SELECT count(*) FROM bank_accounts"))


def test_disabled_dataset_has_no_grant_in_the_database(project):
    url = fresh_database("scoped_analyst_disabled_test")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(render(with_disabled_accounts(project)))
        readable = conn.execute(
            "SELECT has_any_column_privilege('agent_admin', 'analytics.bank_accounts', 'SELECT'),"
            " has_any_column_privilege('agent_admin', 'analytics.transactions', 'SELECT')"
        ).fetchone()
    assert readable == (False, True)


@pytest.mark.parametrize("inner", [
    "SELECT set_config(''app.scope'', ''org'', true)",
    "SET app.scope = ''org''",
    "RESET ROLE",
    "SELECT 1; RESET ROLE",
])
@pytest.mark.parametrize("outer", [
    "SELECT query_to_xml('{}', true, false, '')",
    "SELECT * FROM ts_stat('{}')",
], ids=["query_to_xml", "ts_stat"])
def test_sql_inside_a_text_cannot_widen_access(gateway, outer, inner):
    """Some built-in functions run SQL from a text. The guard does not see that SQL."""
    with pytest.raises(GatewayError):
        unguarded(gateway, outer.format(inner))


def test_sql_inside_a_text_keeps_the_row_scope(gateway):
    direct = unguarded(gateway, "SELECT count(*) FROM transactions").rows[0][0]
    xml = unguarded(
        gateway, "SELECT query_to_xml('SELECT count(*) AS n FROM transactions', true, false, '')"
    ).rows[0][0]
    assert f"<n>{direct}</n>" in xml


def test_result_size_cap(database, project):
    gateway = Gateway(database.gateway_url, project, SECRET, max_result_chars=200)
    token = token_for(ADMIN)
    result = gateway.execute_query(token, "SELECT counterparty_name FROM transactions")
    assert 0 < len(result.rows) < 50 and result.truncated
    with pytest.raises(GatewayError, match="too large"):
        gateway.execute_query(token, "SELECT string_agg(counterparty_name, ',') FROM transactions")


def test_an_error_cannot_reveal_rows_of_another_organization(gateway):
    """The row policy runs before a function or operator that can raise an error."""
    sql = ("SELECT count(*) FROM transactions "
           "WHERE 1 / (CASE WHEN org_id = 2 THEN 0 ELSE 1 END) = 1")
    assert unguarded(gateway, sql).rows == unguarded(gateway, "SELECT count(*) FROM transactions").rows


def test_ts_rewrite_cannot_change_the_scope(gateway):
    inner = "SELECT set_config(''app.scope'', ''org'', true)::tsquery, ''a''::tsquery"
    denied(lambda: unguarded(gateway, f"SELECT ts_rewrite('a'::tsquery, '{inner}')"))


def test_a_data_modifying_cte_does_not_run(gateway):
    sql = "WITH d AS (DELETE FROM transactions RETURNING 1) SELECT count(*) FROM d"
    with pytest.raises(GatewayError):
        unguarded(gateway, sql)


def test_planner_statistics_do_not_reveal_values(gateway, database):
    """pg_stats holds sample values of columns. PostgreSQL hides it for tables with row security."""
    with psycopg.connect(database.admin_url, autocommit=True) as conn:
        conn.execute("ANALYZE analytics.transactions")
    sql = "SELECT attname FROM pg_stats WHERE schemaname = 'analytics'"
    assert unguarded(gateway, sql).rows == []
