import psycopg

from scoped_analyst.seed import build, seed


def test_data_is_deterministic():
    assert build() == build()


def test_data_shape():
    data = build()
    transactions = data["transactions"]
    assert len(transactions) == 3000
    assert 0.02 < sum(row[7] == "pending" for row in transactions) / 3000 < 0.04
    assert all((row[6] is None) == (row[7] == "pending") for row in transactions)
    assert all(row[9] > 0 and row[5].year == 2026 for row in transactions)
    assert all(row[13].startswith("XX00 DEMO ") for row in transactions)
    assert {member[5] for member in data["members"]} == {"admin", "accountant", "manager", "employee"}


def test_seed_twice_gives_the_same_rows(database):
    def snapshot():
        with psycopg.connect(database.admin_url) as conn:
            return conn.execute(
                "SELECT md5(string_agg(t::text, '|' ORDER BY transaction_id)) "
                "FROM analytics.transactions t"
            ).fetchone()[0]

    first = snapshot()
    seed(database.admin_url)
    assert snapshot() == first
