"""The only path to the data.

Each call uses a new connection and one read-only transaction. The gateway puts the
scope from the token into the session, then switches to the agent role. The database
filters the rows and columns.
"""

import json
import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import psycopg
from psycopg import sql as pgsql

from .generate import SCHEMA
from .manifest import Metric, Project, Role
from .sql_guard import GuardError, check
from .tokens import Principal, TokenError, check_secret, verify

SCHEMA_QUERY = """
SELECT c.table_name,
       obj_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass, 'pg_class'),
       c.column_name,
       c.data_type,
       col_description(format('%%I.%%I', c.table_schema, c.table_name)::regclass,
                       c.ordinal_position)
FROM information_schema.columns c
WHERE c.table_schema = %s
ORDER BY c.table_name, c.ordinal_position
"""


# PostgreSQL can call each of these as (x).name, so the guard needs the names.
FUNCTION_QUERY = "SELECT DISTINCT proname FROM pg_catalog.pg_proc WHERE pronargs > 0"


TIMEOUT_MESSAGE = "The query took too long. Aggregate or filter more."

# What each row scope means. The agent needs this to read an empty result correctly.
ROW_NOTES = {
    "org": "This user can read all rows of their organization.",
    "team": (
        "This user can read only the rows of their own team. Rows of other teams are hidden."
    ),
    "self": (
        "This user can read only their own rows. Rows of other people, of their team and of "
        "the company are hidden. A total from these tables is the total of this user only."
    ),
}


class GatewayError(Exception):
    """An error that the agent can read and act on."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    type: str
    description: str


@dataclass(frozen=True)
class TableInfo:
    name: str
    description: str
    columns: tuple[ColumnInfo, ...]


@dataclass(frozen=True)
class Access:
    """What one principal can read."""

    tables: tuple[TableInfo, ...]
    metrics: tuple[Metric, ...] = ()
    scope: str = "self"

    @property
    def table_names(self) -> frozenset[str]:
        return frozenset(table.name for table in self.tables)

    def render(self) -> str:
        if not self.tables:
            return "No tables are available."
        blocks = []
        for table in self.tables:
            lines = [f"Table {SCHEMA}.{table.name}: {table.description}"]
            lines += [f"  - {c.name} ({c.type}): {c.description}" for c in table.columns]
            blocks.append("\n".join(lines))
        if self.metrics:
            lines = ["Metrics. Use these definitions when a question names one:"]
            lines += [
                f"  - {m.name}: {m.description} SQL: SELECT {m.expression} FROM {m.dataset} "
                f"WHERE {m.filter} (filter dates on {m.date_column})"
                for m in self.metrics
            ]
            blocks.append("\n".join(lines))
        return "\n\n".join([f"Row access: {ROW_NOTES[self.scope]}", *blocks])


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list]
    truncated: bool


def _json_safe(value: object) -> object:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    # Decimal stays a text, so no digit is lost.
    return str(value) if not isinstance(value, Decimal) else format(value, "f")


def _translate(error: psycopg.Error) -> GatewayError:
    message = error.diag.message_primary or "database error"
    state = error.sqlstate or ""
    if isinstance(error, psycopg.errors.QueryCanceled):
        return GatewayError("TIMEOUT", TIMEOUT_MESSAGE)
    if isinstance(
        error, (psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction)
    ):
        return GatewayError(
            "PERMISSION_DENIED",
            f"{message}. Use only the listed tables and columns. Do not use SELECT *.",
        )
    # Class 42 is syntax and names. Class 22 is bad data, for example division by zero.
    if state.startswith(("42", "22")):
        return GatewayError("INVALID_QUERY", message)
    return GatewayError("QUERY_FAILED", message)


class Gateway:
    def __init__(
        self,
        dsn: str,
        project: Project,
        token_secret: str,
        max_rows: int = 50,
        statement_timeout_ms: int = 5000,
        max_result_chars: int = 20_000,
    ):
        check_secret(token_secret)
        self._dsn = dsn
        self._secret = token_secret
        self._max_rows = max_rows
        self._max_chars = max_result_chars
        self._timeout_ms = int(statement_timeout_ms)
        self._roles = {role.name: role for role in project.roles}
        self._enabled = frozenset(d.name for d in project.datasets if d.enabled)
        self._metrics = project.metrics

    def _authenticate(self, token: str) -> tuple[Principal, Role]:
        try:
            principal = verify(token, self._secret)
        except TokenError as error:
            raise GatewayError("UNAUTHENTICATED", str(error)) from error
        role = self._roles.get(principal.role)
        if role is None:
            raise GatewayError("PERMISSION_DENIED", f"unknown role {principal.role!r}")
        return principal, role

    @contextmanager
    def _session(self, token: str) -> Iterator[psycopg.Connection]:
        principal, role = self._authenticate(token)
        try:
            conn = psycopg.connect(self._dsn)
        except psycopg.OperationalError as error:
            # The driver message can contain the server address. Do not pass it on.
            raise GatewayError("QUERY_FAILED", "cannot connect to the database") from error
        try:
            conn.read_only = True
            # Order matters: the agent role cannot call set_config.
            conn.execute(
                "SELECT set_config('app.org_id', %s, true), set_config('app.team_id', %s, true),"
                " set_config('app.member_id', %s, true), set_config('app.scope', %s, true)",
                (
                    str(principal.org_id),
                    str(principal.team_id or 0),
                    str(principal.member_id),
                    role.scope,
                ),
            )
            conn.execute(
                pgsql.SQL("SET LOCAL statement_timeout = {}").format(
                    pgsql.Literal(self._timeout_ms)
                )
            )
            conn.execute(
                pgsql.SQL("SET LOCAL search_path = {}").format(pgsql.Identifier(SCHEMA))
            )
            conn.execute(
                pgsql.SQL("SET LOCAL ROLE {}").format(pgsql.Identifier(role.db_role))
            )
            yield conn
        except psycopg.Error as error:
            raise _translate(error) from error
        finally:
            try:
                conn.rollback()
            finally:
                conn.close()

    def _access(self, conn: psycopg.Connection, scope: str) -> Access:
        # PostgreSQL lists only the columns that the current role can read.
        tables: dict[str, tuple[str, list[ColumnInfo]]] = {}
        for table, table_text, column, column_type, column_text in conn.execute(
            SCHEMA_QUERY, (SCHEMA,)
        ):
            if table in self._enabled:
                _, columns = tables.setdefault(table, (table_text or "", []))
                columns.append(ColumnInfo(column, column_type, column_text or ""))
        # A metric is offered only if the role can read every column that it uses.
        metrics = tuple(
            metric
            for metric in self._metrics
            if metric.dataset in tables
            and scope in metric.scopes
            and metric.columns <= {column.name for column in tables[metric.dataset][1]}
        )
        return Access(
            tuple(TableInfo(name, text, tuple(cols)) for name, (text, cols) in tables.items()),
            metrics,
            scope,
        )

    def _limit_time(self, conn: psycopg.Connection, deadline: float) -> None:
        """Set the timeout of the next statement to the time that is left."""
        if not self._timeout_ms:  # 0 means no limit, as in PostgreSQL.
            return
        left = int((deadline - time.monotonic()) * 1000)
        if left <= 0:
            raise GatewayError("TIMEOUT", TIMEOUT_MESSAGE)
        conn.execute(pgsql.SQL("SET LOCAL statement_timeout = {}").format(pgsql.Literal(left)))

    def _run(self, conn: psycopg.Connection, sql: str) -> QueryResult:
        # A server-side cursor sends one statement only, and reads only the rows we ask for.
        rows: list[list] = []
        size, truncated = 0, False
        # statement_timeout starts again at each fetch. So each statement gets only the
        # time that is left of one deadline for the whole query.
        deadline = time.monotonic() + self._timeout_ms / 1000
        with conn.cursor(name="agent_query") as cursor:
            self._limit_time(conn, deadline)
            cursor.execute(sql)
            columns = [column.name for column in cursor.description]
            while True:
                self._limit_time(conn, deadline)
                if (row := cursor.fetchone()) is None:
                    break
                values = [_json_safe(value) for value in row]
                size += len(json.dumps(values))
                if len(rows) == self._max_rows or size > self._max_chars:
                    truncated = True
                    break
                rows.append(values)
        if truncated and not rows and self._max_rows:
            raise GatewayError(
                "INVALID_QUERY", "One row is too large. Select fewer or shorter values."
            )
        return QueryResult(columns, rows, truncated)

    def resolve_access(self, token: str) -> Access:
        """Pass 1: the schema that this token can read."""
        _, role = self._authenticate(token)
        with self._session(token) as conn:
            return self._access(conn, role.scope)

    def execute_query(self, token: str, sql: str) -> QueryResult:
        """Pass 2: run one SELECT. Only the token and the SQL come from the agent."""
        _, role = self._authenticate(token)
        with self._session(token) as conn:
            # Resolve again. Do not trust a schema that comes from the caller.
            access = self._access(conn, role.scope)
            functions = frozenset(name for (name,) in conn.execute(FUNCTION_QUERY))
            try:
                check(sql, access.table_names, SCHEMA, functions)
            except GuardError as error:
                raise GatewayError(error.code, error.message) from error
            return self._run(conn, sql)
