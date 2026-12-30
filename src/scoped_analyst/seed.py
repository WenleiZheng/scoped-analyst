"""Write synthetic demo data. The same code always writes the same rows.

All names, companies and IBANs are invented.
"""

import random
from datetime import date, timedelta
from decimal import Decimal

import psycopg

RANDOM_SEED = 20260101
FIRST_DAY = date(2026, 1, 1)
LAST_DAY = date(2026, 12, 30)
TRANSACTION_COUNT = 3000
PENDING_SHARE = 0.03

# member_id, org_id, team_id, full_name, role
MEMBERS = [
    (101, 1, None, "Ada Sample", "admin"),
    (102, 1, 11, "Ben Example", "employee"),
    (103, 1, 11, "Cleo Placeholder", "manager"),
    (104, 1, None, "Dan Fictive", "accountant"),
    (105, 1, 12, "Eli Specimen", "manager"),
    (106, 1, 12, "Fay Mockup", "employee"),
    (201, 2, None, "Gus Dummy", "admin"),
    (202, 2, 21, "Hana Testcase", "manager"),
    (203, 2, 22, "Ivo Fixture", "employee"),
]
# account_id, org_id, team_id, account_name
ACCOUNTS = [
    (1, 1, 11, "Org 1 Sales account"),
    (2, 1, 12, "Org 1 Engineering account"),
    (3, 2, 21, "Org 2 Studio account"),
    (4, 2, 22, "Org 2 Operations account"),
]
# category: (side, lowest amount, highest amount, weight, counterparties)
CATEGORIES = {
    "travel": ("debit", 15, 900, 20, ["Demo Rail", "Sample Air", "Placeholder Hotel"]),
    "software": ("debit", 9, 600, 20, ["Example Cloud", "Mock Software"]),
    "meals": ("debit", 6, 120, 25, ["Fictive Bistro", "Sample Deli"]),
    "supplies": ("debit", 5, 300, 15, ["Demo Stationery", "Example Hardware"]),
    "salary": ("debit", 2200, 5200, 4, ["Payroll Batch"]),
    "revenue": ("credit", 500, 9000, 13, ["Client Alpha", "Client Beta", "Client Gamma"]),
    "refund": ("credit", 5, 250, 3, ["Sample Air", "Mock Software"]),
}
# Payments of the company itself have no member.
COMPANY_CATEGORIES = {"salary", "revenue"}


def _iban(number: int) -> str:
    return f"XX00 DEMO 1234 {number:08d}"


def _transactions(rng: random.Random) -> list[tuple]:
    names = list(CATEGORIES)
    weights = [CATEGORIES[name][3] for name in names]
    days = (LAST_DAY - FIRST_DAY).days
    rows = []
    for transaction_id in range(1, TRANSACTION_COUNT + 1):
        account_id, org_id, team_id, _ = rng.choice(ACCOUNTS)
        category = rng.choices(names, weights)[0]
        side, low, high, _, counterparties = CATEGORIES[category]
        member_id = None
        if category not in COMPANY_CATEGORIES:
            member_id = rng.choice([m[0] for m in MEMBERS if m[1] == org_id and m[2] == team_id])
        counterparty = rng.choice(counterparties)
        created_at = FIRST_DAY + timedelta(days=rng.randint(0, days))
        if rng.random() < PENDING_SHARE:
            status, settled_at = "pending", None
        else:
            status = "settled"
            settled_at = min(created_at + timedelta(days=rng.randint(0, 2)), LAST_DAY)
        amount = Decimal(rng.randint(low * 100, high * 100)) / 100
        rows.append(
            (transaction_id, org_id, team_id, member_id, account_id, created_at, settled_at,
             status, side, amount, "EUR", category, counterparty,
             _iban(9000 + sum(map(ord, counterparty))))
        )
    return rows


def _accounts(transactions: list[tuple]) -> list[tuple]:
    rows = []
    for account_id, org_id, team_id, name in ACCOUNTS:
        balance = Decimal("50000.00")
        for row in transactions:
            if row[4] == account_id and row[7] == "settled":
                balance += row[9] if row[8] == "credit" else -row[9]
        rows.append((account_id, org_id, team_id, name, _iban(account_id), "EUR", balance))
    return rows


def build() -> dict[str, list[tuple]]:
    """Return the rows of each table, in column order."""
    transactions = _transactions(random.Random(RANDOM_SEED))
    members = [
        (member_id, org_id, team_id, name, f"{name.split()[0].lower()}@example.com", role)
        for member_id, org_id, team_id, name, role in MEMBERS
    ]
    return {
        "members": members,
        "bank_accounts": _accounts(transactions),
        "transactions": transactions,
    }


def seed(admin_url: str) -> dict[str, int]:
    """Replace the data in one transaction. Return the row count of each table."""
    data = build()
    with psycopg.connect(admin_url) as conn, conn.cursor() as cursor:
        cursor.execute("TRUNCATE " + ", ".join(f"analytics.{table}" for table in data))
        for table, rows in data.items():
            with cursor.copy(f"COPY analytics.{table} FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)
    return {table: len(rows) for table, rows in data.items()}
