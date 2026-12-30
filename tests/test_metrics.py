import shutil

import pytest
import yaml

from conftest import ROOT, token_for
from scoped_analyst.manifest import ManifestError, load_project

MEMBERS = [101, 102, 103, 104]


def offered(gateway, member_id: int) -> list[str]:
    return [metric.name for metric in gateway.resolve_access(token_for(member_id)).metrics]


def test_metrics_follow_the_scope(gateway):
    everything = ["net_cash_flow", "operating_spend", "revenue", "spend"]
    assert offered(gateway, 101) == offered(gateway, 103) == everything
    assert offered(gateway, 102) == ["operating_spend", "spend"]


@pytest.mark.parametrize("member_id", MEMBERS)
def test_each_offered_metric_runs_through_the_gateway(gateway, member_id):
    for metric in gateway.resolve_access(token_for(member_id)).metrics:
        sql = f"SELECT {metric.expression} FROM {metric.dataset} WHERE {metric.filter}"
        assert gateway.execute_query(token_for(member_id), sql).rows[0][0] is not None


def test_metric_definitions_are_in_the_schema_text(gateway):
    text = gateway.resolve_access(token_for(102)).render()
    assert "operating_spend: Settled money out without salaries." in text
    assert "net_cash_flow" not in text


def test_a_metric_with_a_hidden_column_is_not_offered(database, project):
    from dataclasses import replace

    from conftest import SECRET
    from scoped_analyst.gateway import Gateway

    spend = next(m for m in project.metrics if m.name == "spend")
    hidden = replace(spend, columns=spend.columns | {"counterparty_iban"})
    gateway = Gateway(database.gateway_url, replace(project, metrics=(hidden,)), SECRET)
    assert offered(gateway, 101) == ["spend"] and offered(gateway, 102) == []


@pytest.mark.parametrize("change, message", [
    ({"dataset": "nope"}, "unknown dataset"),
    ({"filter": "nope = 1"}, "unknown column"),
    ({"date_column": "nope"}, "unknown column"),
    ({"scopes": ["all"]}, "scopes must be"),
    ({"expression": "sum("}, "cannot parse"),
    ({"name": "other"}, "does not match the file name"),
])
def test_bad_metric_is_rejected(tmp_path, change, message):
    for folder in ("config", "datasets", "metrics"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    path = tmp_path / "metrics" / "spend.yaml"
    path.write_text(yaml.safe_dump(yaml.safe_load(path.read_text()) | change))
    with pytest.raises(ManifestError, match=message):
        load_project(tmp_path)
