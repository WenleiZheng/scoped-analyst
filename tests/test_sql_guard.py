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
def test_rejected(sql):
    with pytest.raises(GuardError):
        check(sql, TABLES, "analytics")


@pytest.mark.parametrize("sql", ACCEPTED)
def test_accepted(sql):
    check(sql, TABLES, "analytics")


def test_message_lists_the_tables():
    with pytest.raises(GuardError, match="members, transactions"):
        check("SELECT * FROM secrets", TABLES, "analytics")
