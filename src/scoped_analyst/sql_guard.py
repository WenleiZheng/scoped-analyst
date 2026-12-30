"""Static check of agent SQL.

This is a second layer. The database is the boundary: every rule here has a database
rule or a session rule behind it, or only protects the server from load.
"""

import re

import sqlglot
from sqlglot import exp

QUERY_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
    exp.Command, exp.Set, exp.Copy, exp.Grant, exp.Into, exp.Lock,
)
FORBIDDEN_FUNCTIONS = re.compile(r"set_config|current_setting|dblink.*|lo_.*|pg_.*|.*_to_xml.*")


class GuardError(Exception):
    """The SQL is not allowed. The message tells the model what to do."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _name(identifier: object) -> str:
    """The name as PostgreSQL reads it: a name without quotes becomes lowercase."""
    if isinstance(identifier, exp.Identifier):
        return identifier.this if identifier.quoted else identifier.this.lower()
    return str(identifier).lower()


def _visible_ctes(node: exp.Expression) -> set[str]:
    """The CTE names that this node can use."""
    names: set[str] = set()
    while node.parent is not None:
        parent = node.parent
        if isinstance(parent, exp.With):
            # Inside a CTE: only the CTEs before it, and itself if recursive.
            position = next(i for i, cte in enumerate(parent.expressions) if cte is node)
            end = position + 1 if parent.args.get("recursive") else position
            names.update(_name(cte.args["alias"].this) for cte in parent.expressions[:end])
        else:
            clause = parent.args.get("with_")
            if clause is not None and clause is not node:
                names.update(_name(cte.args["alias"].this) for cte in clause.expressions)
        node = parent
    return names


def _parse(sql: str) -> exp.Expression:
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="postgres") if s is not None]
    except Exception as error:  # The parser has more than one error type.
        raise GuardError("INVALID_QUERY", "Cannot parse the SQL. Write one PostgreSQL SELECT.") from error
    if len(statements) != 1:
        raise GuardError("INVALID_QUERY", "Send exactly one statement.")
    return statements[0]


def check(sql: str, allowed_tables: frozenset[str], schema: str) -> None:
    """Raise GuardError if the SQL is not one plain query on the allowed tables."""
    tree = _parse(sql)
    if not isinstance(tree, QUERY_ROOTS):
        raise GuardError("INVALID_QUERY", "Only SELECT queries are allowed.")
    available = ", ".join(sorted(allowed_tables)) or "none"

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise GuardError(
                "INVALID_QUERY", f"{type(node).__name__.upper()} is not allowed. Only read data."
            )
        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if FORBIDDEN_FUNCTIONS.fullmatch(name):
                raise GuardError("PERMISSION_DENIED", f"The function {name} is not allowed.")
        if isinstance(node, (exp.From, exp.Join)):
            source = node.this.this if isinstance(node.this, exp.Lateral) else node.this
            if not isinstance(source, (exp.Table, exp.Subquery, exp.Values)):
                raise GuardError("INVALID_QUERY", f"No table functions. Tables: {available}.")
        if isinstance(node, exp.Table):
            if not isinstance(node.this, exp.Identifier) or node.args.get("rows_from"):
                raise GuardError("INVALID_QUERY", f"No table functions. Tables: {available}.")
            table = _name(node.this)
            database = node.args.get("db")
            if node.args.get("catalog") or (database and _name(database) != schema):
                raise GuardError(
                    "PERMISSION_DENIED", f"Only the schema {schema} is allowed. Tables: {available}."
                )
            if not database and table in _visible_ctes(node):
                continue
            if table not in allowed_tables:
                raise GuardError(
                    "PERMISSION_DENIED", f"Table {table} is not available. Tables: {available}."
                )
