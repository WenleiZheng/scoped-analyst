import pytest

from conftest import ROOT, SECRET
from scoped_analyst.cli import main


@pytest.fixture
def cli(database, monkeypatch, capsys):
    monkeypatch.setenv("ADMIN_DATABASE_URL", database.admin_url)
    monkeypatch.setenv("GATEWAY_DATABASE_URL", database.gateway_url)
    monkeypatch.setenv("TOKEN_SECRET", SECRET)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def run(*args):
        code = main(["--root", str(ROOT), *args])
        output = capsys.readouterr()
        return code, output.out, output.err

    return run


def test_schema_shows_the_employee_view(cli):
    code, out, _ = cli("schema", "--member", "102")
    assert code == 0 and "analytics.transactions" in out
    assert "bank_accounts" not in out and "iban" not in out


def test_sql(cli):
    code, out, _ = cli("sql", "--member", "102", "SELECT count(*) AS n FROM members")
    assert code == 0 and out.split() == ["n", "1", "(1", "rows)"]


def test_errors_are_short(cli):
    code, _, err = cli("sql", "--member", "102", "SELECT balance FROM bank_accounts")
    assert code == 1 and "PERMISSION_DENIED" in err
    code, _, err = cli("schema", "--member", "999")
    assert code == 1 and "no member 999" in err
