import pytest

from scoped_analyst.sql_guard import GuardError, check

TABLES = frozenset({"members", "transactions"})

REJECTED = [
    "DELETE FROM transactions",
    "UPDATE transactions SET amount = 0",
    "INSERT INTO transactions (amount) VALUES (1)",
    "DROP TABLE transactions",
    "SELECT 1; SELECT 2",
    "SET ROLE agent_admin",
    "RESET ROLE",
    "SELECT set_config('app.scope', 'org', true)",
    'SELECT "set_config"(\'app.scope\', \'org\', true)',
    "SELECT pg_catalog.set_config('app.scope', 'org', true)",
    "SELECT current_setting('app.org_id')",
    "SELECT * FROM pg_catalog.pg_roles",
    "SELECT * FROM pg_roles",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM other.analytics.transactions",
    "SELECT pg_sleep(10)",
    "SELECT PG_SLEEP(10)",
    "SELECT lo_import('/tmp/x')",
    "SELECT query_to_xml('select 1', true, true, '')",
    "SELECT * FROM public.transactions",
    "SELECT * FROM bank_accounts",
    'SELECT * FROM "Transactions"',
    "COPY transactions TO STDOUT",
    "SELECT * INTO copy_of FROM transactions",
    "SELECT * FROM transactions FOR UPDATE",
    "SELECT * FROM generate_series(1, 10)",
    "SELECT * FROM unnest(ARRAY[1])",
    "SELECT * FROM ROWS FROM (generate_series(1, 2))",
    "WITH gone AS (DELETE FROM transactions RETURNING *) SELECT * FROM gone",
    "SELECT * FROM transactions UNION SELECT * FROM pg_roles",
    # A CTE name is valid only inside its own query.
    "SELECT * FROM (WITH pg_roles AS (SELECT 1) SELECT * FROM pg_roles) a, pg_roles",
    "WITH a AS (SELECT * FROM pg_roles), pg_roles AS (SELECT 1) SELECT * FROM a",
    "not sql at all (",
    "",
]

ACCEPTED = [
    "SELECT count(*) FROM transactions;",
    "SELECT sum(amount) FROM analytics.transactions WHERE counterparty_name ILIKE '%rail%'",
    "WITH a AS (SELECT amount FROM transactions WHERE side = 'debit'), "
    "b AS (SELECT amount FROM a) SELECT * FROM b UNION ALL SELECT amount FROM a",
    "SELECT m.full_name, sum(t.amount) FROM transactions t "
    "JOIN members m ON m.member_id = t.member_id GROUP BY 1 ORDER BY 2 DESC",
    "WITH RECURSIVE n AS (SELECT 1 AS i UNION ALL SELECT i + 1 FROM n WHERE i < 3) SELECT * FROM n",
    "SELECT * FROM (SELECT category FROM transactions) s",
    "SELECT date_trunc('month', created_at), avg(amount) FROM transactions GROUP BY 1",
]


@pytest.mark.parametrize("sql", REJECTED)
def test_rejected(sql, functions):
    with pytest.raises(GuardError):
        check(sql, TABLES, "analytics", functions)


@pytest.mark.parametrize("sql", ACCEPTED)
def test_accepted(sql, functions):
    check(sql, TABLES, "analytics", functions)


def test_message_lists_the_tables(functions):
    with pytest.raises(GuardError, match="members, transactions"):
        check("SELECT * FROM secrets", TABLES, "analytics", functions)


# Found by probing the released guard: each of these passed the function denylist.
LEAKS = [
    "SELECT col_description('analytics.transactions'::regclass, 14)",
    "SELECT obj_description('analytics.bank_accounts'::regclass, 'pg_class')",
    "SELECT to_regclass('analytics.bank_accounts')",
    "SELECT ts_stat('SELECT to_tsvector(rolname) FROM pg_roles')",
    "SELECT 'analytics.bank_accounts'::regclass",
    "SELECT CAST('agent_admin' AS regrole)",
    "SELECT regclass 'analytics.bank_accounts'",
    "SELECT 'x'::\"regclass\"",
    "SELECT 'x'::pg_catalog.regclass",
    "SELECT has_table_privilege('analytics.bank_accounts', 'SELECT')",
    "SELECT repeat('x', 200000000)",
    "SELECT lpad('', 200000000, 'x')",
    'SELECT "col_description"(1, 1)',
    "SELECT col_description /* x */ (1, 1)",
    "SELECT pg_catalog.count(*) FROM transactions",
    "SELECT other.sum(amount) FROM transactions",
    "SELECT U&\"col!005Fdescription\" UESCAPE '!' (1, 1)",
    "SELECT 'a\\', col_description(1, 1) --'",
    "SELECT $$x$$",
    "SELECT '{pg_roles}'::_regclass",
    "SELECT '{pg_roles}'::regclass[]",
    "SELECT replace('aaaaaaaaaa', 'a', 'aaaaaaaaaa')",
]


@pytest.mark.parametrize("sql", LEAKS)
def test_known_leaks_are_rejected(sql, functions):
    with pytest.raises(GuardError):
        check(sql, TABLES, "analytics", functions)


@pytest.mark.parametrize("sql", [
    "SELECT round(avg(amount), 2), coalesce(sum(amount), 0)::numeric(12,2) FROM transactions",
    "SELECT extract(month FROM created_at), count(DISTINCT member_id) FROM transactions GROUP BY 1",
    "SELECT sum(amount) FILTER (WHERE side = 'debit') FROM transactions WHERE category IN ('meals')",
    "SELECT rank() OVER (ORDER BY sum(amount) DESC), category FROM transactions GROUP BY category",
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY amount) FROM transactions",
    "SELECT to_char(created_at, 'YYYY-MM') FROM transactions WHERE EXISTS (SELECT 1 FROM members)",
    "SELECT sum(amount) / nullif(count(*), 0) FROM transactions "
    "WHERE created_at >= date_trunc('month', CAST('2026-03-15' AS date)) - interval '1 month'",
])
def test_usual_analytics_sql_is_accepted(sql, functions):
    check(sql, TABLES, "analytics", functions)
