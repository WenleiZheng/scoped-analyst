"""Command line interface."""

import argparse
import os
import sys
from datetime import date
from pathlib import Path

import psycopg

from .agent import AnalystAgent, make_llm
from .demo import demo_token
from .gateway import Gateway, GatewayError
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
    """The command cannot run with this setup."""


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
    else:
        _as_member(args)
    return 0


def _as_member(args: argparse.Namespace) -> None:
    """The commands that run as one member."""
    secret = _env("TOKEN_SECRET")
    gateway = Gateway(_env("GATEWAY_DATABASE_URL"), load_project(args.root), secret)
    token = demo_token(_env("ADMIN_DATABASE_URL"), args.member, secret)
    if args.command == "schema":
        print(gateway.resolve_access(token).render())
    elif args.command == "sql":
        result = gateway.execute_query(token, args.sql)
        print("\t".join(result.columns))
        for row in result.rows:
            print("\t".join("NULL" if value is None else str(value) for value in row))
        print(f"({len(result.rows)} rows{', truncated' if result.truncated else ''})")
    else:
        _ask(args, gateway, token)


def _ask(args: argparse.Namespace, gateway: Gateway, token: str) -> None:
    import anthropic  # Slow to import. Only this command needs it.

    try:
        agent = AnalystAgent(gateway, make_llm(os.environ), today=args.today)
        answer = agent.ask(token, args.question)
    except (anthropic.AnthropicError, RuntimeError) as error:
        raise ConfigError(f"Model error: {error}") from error
    except TypeError as error:
        # The SDK raises TypeError when it finds no credential.
        if "authentication" not in str(error):
            raise
        raise ConfigError("Set ANTHROPIC_API_KEY, or set LLM_BACKEND=local.") from error
    for query in answer.queries:
        print(f"-- {query.purpose}\n{query.sql}")
        if query.error:
            print(f"-- {query.error}")
    print(f"\n{answer.text}")
    if answer.note:
        print(f"({answer.note})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scoped-analyst")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="project directory")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="write the SQL migration from the manifests")
    generate.add_argument("--check", action="store_true", help="fail if the file is out of date")
    commands.add_parser("migrate", help="apply the migration to the database")
    commands.add_parser("seed", help="replace the data with synthetic demo data")
    for name, text in (
        ("schema", "show the schema that a member can read"),
        ("sql", "run one SELECT as a member"),
        ("ask", "ask the agent a question as a member"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--member", type=int, required=True, help="member id (demo only)")
        if name == "sql":
            command.add_argument("sql")
        if name == "ask":
            command.add_argument("question")
            command.add_argument("--today", type=date.fromisoformat, help="date for the prompt")
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except GatewayError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (ConfigError, ValueError, OSError, psycopg.Error) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except ManifestError as error:
        print(f"Manifest error: {error}", file=sys.stderr)
        return 2
