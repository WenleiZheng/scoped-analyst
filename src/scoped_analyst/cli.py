"""Command line interface."""

import argparse
import sys
from pathlib import Path

from .generate import MIGRATION, render
from .manifest import ManifestError, load_project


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scoped-analyst")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="project directory")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="write the SQL migration from the manifests")
    generate.add_argument("--check", action="store_true", help="fail if the file is out of date")
    args = parser.parse_args(argv)
    try:
        return _generate(args.root, args.check)
    except ManifestError as error:
        print(f"Manifest error: {error}", file=sys.stderr)
        return 2
