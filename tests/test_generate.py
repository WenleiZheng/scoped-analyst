import copy
import shutil

import psycopg

from conftest import ROOT, fresh_database
from scoped_analyst.cli import main
from scoped_analyst.generate import MIGRATION, render
from scoped_analyst.manifest import load_project
from test_manifest import DATASET, write


def test_committed_migration_matches_the_manifests():
    assert (ROOT / MIGRATION).read_text(encoding="utf-8") == render(load_project(ROOT))


def test_unmapped_scope_level_gives_no_rows(tmp_path):
    sql = render(load_project(write(tmp_path)))  # row_scope has org only
    assert "WHEN 'team' THEN false" in sql
    assert "WHEN 'self' THEN false" in sql


def test_settings_are_read_without_missing_ok(tmp_path):
    sql = render(load_project(ROOT))
    assert "current_setting('app.scope')" in sql
    assert ", true)" not in sql


def test_quote_in_description_is_escaped(tmp_path):
    dataset = copy.deepcopy(DATASET)
    dataset["description"] = "Member's things'; DROP SCHEMA analytics; --"
    sql = render(load_project(write(tmp_path, dataset=dataset)))
    assert "IS 'Member''s things''; DROP SCHEMA analytics; --';" in sql


def test_check_detects_drift(tmp_path):
    for folder in ("config", "datasets", "migrations"):
        shutil.copytree(ROOT / folder, tmp_path / folder)
    assert main(["--root", str(tmp_path), "generate", "--check"]) == 0
    manifest = tmp_path / "datasets" / "members.yaml"
    manifest.write_text(manifest.read_text().replace("grants: [admin]", "grants: [admin, manager]"))
    assert main(["--root", str(tmp_path), "generate", "--check"]) == 1
    assert main(["--root", str(tmp_path), "generate"]) == 0
    assert main(["--root", str(tmp_path), "generate", "--check"]) == 0


def test_migration_applies_twice_to_an_empty_database(migration_sql):
    url = fresh_database("scoped_analyst_migration_test")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(migration_sql)
        conn.execute(migration_sql)
        tables = conn.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'analytics' AND rowsecurity"
        ).fetchone()[0]
    assert tables == 3
