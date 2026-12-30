"""Command line interface."""

import argparse
import os
import sys
from pathlib import Path

import psycopg

from .generate import MIGRATION, render
from .manifest import ManifestError, load_project
from .migrate import migrate
from .seed import seed


def _generate(root: Path, check: bool) -> int:
    target = root / MIGRATION
    sql = render(load_project(root))
    if check:
        if not target.exists() or target.read_text(encoding="utf-8") != sql:
            print(f"{MIGRATION} is out of date. Run: scoped-analyst generate", file=sys.stderr)
            return 1
        print(f"{MIGRATION} is up to date.")
        return 0
    target.parent.mkdir(exist_ok=True)
    target.write_text(sql, encoding="utf-8")
    print(f"Wrote {MIGRATION}.")
    return 0


class ConfigError(Exception):
    """An environment variable is missing."""


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"Set the environment variable {name}.")
    return value


def _run(args: argparse.Namespace) -> int:
    if args.command == "generate":
        return _generate(args.root, args.check)
    if args.command == "migrate":
        migrate(_env("ADMIN_DATABASE_URL"), args.root, _env("GATEWAY_DATABASE_URL"))
        print("Migration applied.")
    elif args.command == "seed":
        for table, count in seed(_env("ADMIN_DATABASE_URL")).items():
            print(f"{table}: {count} rows")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scoped-analyst")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="project directory")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="write the SQL migration from the manifests")
    generate.add_argument("--check", action="store_true", help="fail if the file is out of date")
    commands.add_parser("migrate", help="apply the migration to the database")
    commands.add_parser("seed", help="replace the data with synthetic demo data")
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except (ConfigError, ValueError, OSError, psycopg.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except ManifestError as error:
        print(f"Manifest error: {error}", file=sys.stderr)
        return 2
