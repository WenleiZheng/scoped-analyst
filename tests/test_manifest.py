import copy
from pathlib import Path

import pytest
import yaml

from scoped_analyst.manifest import ManifestError, load_project

ROOT = Path(__file__).resolve().parents[1]

ROLES = {"roles": {"admin": {"scope": "org"}, "employee": {"scope": "self"}}}

DATASET = {
    "name": "things",
    "version": 1,
    "enabled": True,
    "description": "Things.",
    "primary_key": "thing_id",
    "row_scope": {"org": "org_id"},
    "columns": [
        {"name": "thing_id", "type": "bigint", "description": "Id.", "grants": ["admin"]},
        {"name": "org_id", "type": "bigint", "description": "Org.", "grants": ["admin"]},
        {"name": "label", "type": "text", "description": "Label.", "grants": ["admin"]},
    ],
}


def write(root: Path, roles=ROLES, dataset=DATASET, filename="things.yaml") -> Path:
    """Write a project. A str is written as it is; other values are dumped as YAML."""
    for path, content in ((root / "config" / "roles.yaml", roles), (root / "datasets" / filename, dataset)):
        path.parent.mkdir(exist_ok=True)
        path.write_text(content if isinstance(content, str) else yaml.safe_dump(content, sort_keys=False))
    return root


def changed(change) -> dict:
    dataset = copy.deepcopy(DATASET)
    change(dataset)
    return dataset


def test_valid_project_loads(tmp_path):
    project = load_project(write(tmp_path))
    assert [role.db_role for role in project.roles] == ["agent_admin", "agent_employee"]
    assert project.datasets[0].name == "things"


BAD_DATASETS = {
    "uppercase dataset name": (lambda d: d.update(name="Things"), "lowercase identifier"),
    "uppercase column name": (lambda d: d["columns"][2].update(name="Label"), "lowercase identifier"),
    "injection in column name": (lambda d: d["columns"][2].update(name="x; drop table y"), "lowercase identifier"),
    "name differs from file": (lambda d: d.update(name="other"), "does not match the file name"),
    "no org scope": (lambda d: d.update(row_scope={"team": "org_id"}), "row_scope.org is required"),
    "misspelled scope level": (lambda d: d["row_scope"].update(tema="org_id"), "unknown row_scope level"),
    "scope column missing": (lambda d: d["row_scope"].update(team="team_id"), "names no column"),
    "scope column not bigint": (lambda d: d["row_scope"].update(team="label"), "must be bigint"),
    "primary key missing": (lambda d: d.update(primary_key="nope"), "primary_key names no column"),
    "unknown role in grants": (lambda d: d["columns"][2].update(grants=["root"]), "unknown role"),
    "grants not a list": (lambda d: d["columns"][2].update(grants="admin"), "grants must be a list"),
    "duplicate column": (lambda d: d["columns"].append(dict(d["columns"][2])), "duplicate column"),
    "unsafe type": (lambda d: d["columns"][2].update(type="text); drop table y; --"), "is not allowed"),
    "missing key": (lambda d: d.pop("enabled"), "missing key: enabled"),
    "unknown key": (lambda d: d.update(row_filter="true"), "unknown key: row_filter"),
    "enabled not boolean": (lambda d: d.update(enabled="no"), "enabled must be"),
    "bad version": (lambda d: d.update(version=0), "version must be"),
    "empty description": (lambda d: d["columns"][2].update(description=" "), "non-empty text"),
    "no columns": (lambda d: d.update(columns=[]), "non-empty list"),
}


@pytest.mark.parametrize("change, message", BAD_DATASETS.values(), ids=BAD_DATASETS.keys())
def test_bad_dataset_is_rejected(tmp_path, change, message):
    write(tmp_path, dataset=changed(change))
    with pytest.raises(ManifestError, match=message):
        load_project(tmp_path)


BAD_ROLES = {
    "uppercase role": ({"roles": {"Admin": {"scope": "org"}}}, "lowercase identifier"),
    "role name too long": ({"roles": {"a" * 60: {"scope": "org"}}}, "lowercase identifier"),
    "unknown scope": ({"roles": {"admin": {"scope": "all"}}}, "scope must be one of"),
    "no roles": ({"roles": {}}, "non-empty mapping"),
    "repeated role": ("roles:\n  admin: {scope: self}\n  admin: {scope: org}\n", "duplicate key"),
}


@pytest.mark.parametrize("roles, message", BAD_ROLES.values(), ids=BAD_ROLES.keys())
def test_bad_roles_are_rejected(tmp_path, roles, message):
    write(tmp_path, roles=roles)
    with pytest.raises(ManifestError, match=message):
        load_project(tmp_path)


def test_repeated_key_in_dataset_is_rejected(tmp_path):
    text = yaml.safe_dump(DATASET, sort_keys=False) + "enabled: false\n"
    write(tmp_path, dataset=text)
    with pytest.raises(ManifestError, match="duplicate key"):
        load_project(tmp_path)


def test_broken_yaml_is_rejected(tmp_path):
    write(tmp_path, dataset="name: [things")
    with pytest.raises(ManifestError, match="things.yaml"):
        load_project(tmp_path)


def test_no_datasets_is_rejected(tmp_path):
    write(tmp_path)
    (tmp_path / "datasets" / "things.yaml").unlink()
    with pytest.raises(ManifestError, match="no manifest found"):
        load_project(tmp_path)


def test_committed_manifests_follow_the_role_table():
    """The roles, scopes and hidden columns of the demo."""
    project = load_project(ROOT)
    assert {role.name: role.scope for role in project.roles} == {
        "admin": "org", "accountant": "org", "manager": "team", "employee": "self",
    }
    hidden = {
        role.name: {
            f"{dataset.name}.{column.name}"
            for dataset in project.datasets
            for column in dataset.columns
            if role.name not in column.grants
        }
        for role in project.roles
    }
    ibans = {"bank_accounts.iban", "transactions.counterparty_iban"}
    accounts = {f"bank_accounts.{c}" for c in
                ("account_id", "org_id", "team_id", "account_name", "iban", "currency", "balance")}
    assert hidden == {
        "admin": set(),
        "accountant": {"members.email"},
        "manager": ibans | {"members.email"},
        "employee": accounts | {"transactions.counterparty_iban", "members.email"},
    }
    bank_accounts = next(d for d in project.datasets if d.name == "bank_accounts")
    assert "self" not in bank_accounts.row_scope
