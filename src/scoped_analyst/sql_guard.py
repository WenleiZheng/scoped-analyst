"""Static check of agent SQL.

This is a second layer. The database is the boundary: every rule here has a database
rule or a session rule behind it, or only protects the server from load.
"""

import re

import sqlglot
from sqlglot import exp
from sqlglot.tokens import Token, TokenType

QUERY_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)
FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
    exp.Command, exp.Set, exp.Copy, exp.Grant, exp.Into, exp.Lock,
)
# An allowlist. A denylist missed functions that read catalogs or run SQL from a text.
# Do not add a function that takes SQL or an object name, or that can build a very large value.
ALLOWED_FUNCTIONS = frozenset("""
    abs age array_agg avg bool_and bool_or cast ceil ceiling coalesce concat count date
    date_part date_trunc dense_rank extract first_value floor greatest lag last_value lead
    least left length lower make_date max min mod mode now nullif ntile percentile_cont
    percentile_disc position power rank right round row_number sign split_part
    sqrt stddev string_agg substr substring sum to_char to_date trim trunc upper variance
    width_bucket
""".split())
# Words and types that can come before "(" and are not function calls.
BEFORE_PARENTHESIS = frozenset("""
    all and any array as by case distinct else except exists filter from group having in
    intersect join lateral not on or over row select then union using values when where
    with within char decimal numeric varchar
""".split())
# A cast to one of these types looks up catalog objects by name.
OBJECT_TYPES = re.compile(
    r"_?reg(class|collation|config|dictionary|namespace|oper|operator|proc|procedure|role|type)"
)
# The parser and PostgreSQL could read these in different ways.
AMBIGUOUS_TEXT = ("--", "/*", "\\", "$")
WORD = re.compile(r"[^\W\d]\w*")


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


def _is_name(token: Token) -> bool:
    return token.token_type is TokenType.IDENTIFIER or (
        token.token_type is not TokenType.STRING and WORD.fullmatch(token.text) is not None
    )


def _check_after_dot(token: Token | None, functions: frozenset[str]) -> None:
    """Check the word after a dot.

    PostgreSQL runs a function of one argument also without parentheses: (x).f, t.f and
    (row).f all mean f(x) when there is no column f. So no word after a dot may be the
    name of a function, except an allowed one.
    """
    if token is not None and token.token_type is TokenType.STAR:
        return
    if token is None or not _is_name(token):
        raise GuardError("INVALID_QUERY", "Write a column name or * after a dot.")
    name = token.text if token.token_type is TokenType.IDENTIFIER else token.text.lower()
    if name in functions and name not in ALLOWED_FUNCTIONS:
        raise GuardError(
            "PERMISSION_DENIED",
            f"Do not write {name} after a dot: PostgreSQL can read it as a function call. "
            "Write the column without a prefix, or use another name.",
        )


def _check_text(sql: str, functions: frozenset[str]) -> None:
    """Check function names and types in the text that PostgreSQL will run.

    This reads tokens, not the parse tree, so it does not depend on how the parser
    names a function.
    """
    if any(part in sql for part in AMBIGUOUS_TEXT):
        raise GuardError(
            "INVALID_QUERY", "Write plain SQL without comments, backslashes or dollar signs."
        )
    try:
        tokens = sqlglot.tokenize(sql, read="postgres")
    except Exception as error:
        raise GuardError("INVALID_QUERY", "Cannot parse the SQL. Write one PostgreSQL SELECT.") from error
    for index, token in enumerate(tokens):
        word = token.text.lower()
        if token.token_type is not TokenType.STRING:
            if OBJECT_TYPES.fullmatch(word):
                raise GuardError("PERMISSION_DENIED", f"The type {word} is not allowed.")
            if word == "uescape":
                raise GuardError("INVALID_QUERY", "UESCAPE is not allowed.")
        if token.token_type is TokenType.DOT:
            following = tokens[index + 1] if index + 1 < len(tokens) else None
            _check_after_dot(following, functions)
        if token.token_type is not TokenType.L_PAREN or index == 0:
            continue
        name = tokens[index - 1]
        quoted = name.token_type is TokenType.IDENTIFIER
        if not _is_name(name):
            continue  # An operator or a parenthesis, not a name.
        call = name.text if quoted else name.text.lower()
        qualified = index >= 2 and tokens[index - 2].token_type is TokenType.DOT
        if not quoted and not qualified and call in BEFORE_PARENTHESIS:
            continue
        if qualified or call not in ALLOWED_FUNCTIONS:
            raise GuardError(
                "PERMISSION_DENIED",
                f"The function {call} is not allowed. Do not prefix a function with a schema. "
                f"Allowed functions: {', '.join(sorted(ALLOWED_FUNCTIONS))}.",
            )


def _parse(sql: str) -> exp.Expression:
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="postgres") if s is not None]
    except Exception as error:  # The parser has more than one error type.
        raise GuardError("INVALID_QUERY", "Cannot parse the SQL. Write one PostgreSQL SELECT.") from error
    if len(statements) != 1:
        raise GuardError("INVALID_QUERY", "Send exactly one statement.")
    return statements[0]


def check(
    sql: str, allowed_tables: frozenset[str], schema: str, functions: frozenset[str]
) -> None:
    """Raise GuardError if the SQL is not one plain query on the allowed tables.

    `functions` holds the names of all database functions that take an argument.
    """
    _check_text(sql, functions)
    tree = _parse(sql)
    if not isinstance(tree, QUERY_ROOTS):
        raise GuardError("INVALID_QUERY", "Only SELECT queries are allowed.")
    available = ", ".join(sorted(allowed_tables)) or "none"

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise GuardError(
                "INVALID_QUERY", f"{type(node).__name__.upper()} is not allowed. Only read data."
            )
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
