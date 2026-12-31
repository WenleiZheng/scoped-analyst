"""(x).f, t.f and (row).f call the function f without parentheses."""

import time

import pytest
from conftest import SECRET, token_for
from test_attacks import ADMIN, EMPLOYEE, unguarded

from scoped_analyst.gateway import Gateway, GatewayError
from scoped_analyst.sql_guard import check

ROLES_AS_TEXT = "SELECT to_tsvector(''simple'', rolname::text) FROM pg_catalog.pg_roles"

CALLS = [
    "SELECT ('pg_catalog.pg_authid'::text).to_regclass",
    f"SELECT (x.q).ts_stat FROM (SELECT '{ROLES_AS_TEXT}'::text AS q) x",
    "SELECT (2).pg_sleep",
    "SELECT (0.4).pg_sleep, t.transaction_id FROM transactions t",
    "SELECT (x.n).pg_get_userbyid FROM (SELECT 10 AS n) x",
    "SELECT ('app.scope'::text).current_setting",
    "SELECT (1).pg_advisory_xact_lock",
    "SELECT x.pg_sleep FROM (SELECT 1) x",
    "SELECT transactions.to_json FROM transactions",
    "SELECT analytics.transactions.to_json FROM analytics.transactions",
    "SELECT t.row_to_json FROM transactions t",
    "SELECT (t.*).to_jsonb FROM transactions t",
    "SELECT (t).to_jsonb FROM transactions t",
    "SELECT ((2).abs).pg_sleep",
    "SELECT (ARRAY['pg_authid'])[1].to_regclass",
    "SELECT (SELECT 'pg_authid'::text).to_regclass",
    "SELECT ('pg_authid'::text) . \"to_regclass\"",
    "SELECT ('pg_authid'::text).TO_REGCLASS",
    "SELECT ('pg_authid'::text).\n\t\f\vto_regclass",
    "SELECT ('pg_authid'::text).U&\"to_regclass\"",
]


@pytest.mark.parametrize("sql", CALLS)
def test_function_call_without_parentheses_is_rejected(gateway, sql):
    with pytest.raises(GatewayError) as caught:
        gateway.execute_query(token_for(EMPLOYEE), sql)
    assert caught.value.code in ("PERMISSION_DENIED", "INVALID_QUERY")


@pytest.mark.parametrize("sql, value", [
    ("SELECT ('pg_catalog.pg_authid'::text).to_regclass", "pg_authid"),
    ("SELECT ('app.scope'::text).current_setting", "self"),
])
def test_postgresql_runs_these_calls(gateway, sql, value):
    """Without the guard they run, so the tests above do not pass by accident."""
    assert unguarded(gateway, sql).rows == [[value]]


@pytest.mark.parametrize("sql", [
    "SELECT t.* FROM transactions t LIMIT 0",
    "SELECT (x.n).abs FROM (SELECT -1 AS n) x",
    "WITH a AS (SELECT sum(amount) AS total FROM transactions) SELECT a.total FROM a",
])
def test_usual_dots_are_accepted(sql, functions):
    check(sql, frozenset({"transactions"}), "analytics", functions)


def test_every_column_and_table_name_can_follow_a_dot(functions, project):
    for dataset in project.datasets:
        for column in dataset.columns:
            sql = f"SELECT t.{column.name} FROM analytics.{dataset.name} t"
            check(sql, frozenset({dataset.name}), "analytics", functions)


def test_the_time_limit_covers_the_whole_query(database, project):
    """Each row takes less than the limit. All rows together take much more."""
    gateway = Gateway(database.gateway_url, project, SECRET, statement_timeout_ms=500)
    sql = "SELECT pg_sleep(0.1), transaction_id FROM transactions"
    start = time.monotonic()
    with pytest.raises(GatewayError) as caught:
        unguarded(gateway, sql, ADMIN)
    assert caught.value.code == "TIMEOUT"
    assert time.monotonic() - start < 2
