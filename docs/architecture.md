# Architecture

## The problem

An LLM that writes SQL is untrusted code. A rule in a prompt is not access control. A copy of the permission rules in agent code drifts from the real rules.

## Principles

1. **The database is the boundary.** Row-level security filters rows. Column grants hide columns.
2. **The agent holds nothing.** It has no database credential and no permission rule.
3. **One source of truth.** The manifests generate the SQL. A check finds drift.

## Read path

```mermaid
sequenceDiagram
    participant U as User
    participant A as Agent
    participant G as Gateway
    participant D as PostgreSQL
    participant L as LLM

    U->>A: question and token
    A->>G: resolve_access(token)
    G->>G: verify the token
    G->>D: BEGIN READ ONLY, set scope, SET LOCAL ROLE agent_<role>
    G->>D: read information_schema.columns
    D-->>G: columns that the role can read
    G-->>A: permitted schema
    A->>L: schema and question
    L-->>A: run_sql(sql)
    A->>G: execute_query(token, sql)
    G->>D: new transaction, same setup
    G->>G: resolve access again, run the static guard
    G->>D: run sql with a server-side cursor
    D-->>G: rows, already filtered
    G-->>A: columns, rows, truncated
    A->>L: tool result
    L-->>A: answer
    A-->>U: answer
```

## Defence layers

| Layer | Stops | Where |
|---|---|---|
| Signed token | A caller who chooses another identity | `tokens.py` |
| Row-level security, forced | Rows of another organization, team or member | generated SQL |
| Column grants | Hidden columns | generated SQL |
| `set_config` revoked from `PUBLIC` | Agent SQL that changes its own scope | generated SQL |
| `INHERIT FALSE` | The gateway login that reads data without a role switch | generated SQL |
| Read-only transaction | Writes | `gateway.py` |
| Server-side cursor | A second statement, such as `RESET ROLE` | `gateway.py` |
| Static guard | Other statements, other schemas, functions that are not on the allowlist (also written as `(x).f`), catalog type casts | `sql_guard.py` |
| Timeout for the whole query, row cap and size cap | A query that runs too long or returns too much | `gateway.py` |

The guard is not the boundary for rows and columns. The tests in `tests/test_attacks.py` skip it.

The guard is the only layer for catalog metadata. PostgreSQL lets every role read names and comments, also of hidden columns. The guard stops the functions and casts that read them.

## Fail-closed rules

- A missing setting is an error. The policy calls `current_setting` without `missing_ok`.
- A scope level that a dataset does not map gives no rows.
- An unknown scope gives no rows.
- A manifest without `row_scope.org` does not load.
- An unknown key in a manifest does not load.
- A role that the manifests do not name gets `PERMISSION_DENIED`.
- A disabled dataset gets no grant.

## Why the gateway runs the query

The agent must not hold a credential. The gateway holds it, takes the identity from a verified token, and opens one transaction for each call. The agent supplies only the token and the SQL text. The gateway resolves access again and does not trust a schema from the caller.

## Why the schema comes from the database

PostgreSQL lists in `information_schema.columns` only the columns that the current role can use. The gateway reads that list as the agent role. The grants are the schema, so a second list cannot drift.

## Known limits

- The gateway login can set any scope. Protect its password and the gateway code.
- The demo runs the agent and the gateway in one process. In production, run the gateway as a separate service.
- The demo uses a shared secret (HS256). Use asymmetric tokens in production.
- If the guard has a bug, an agent role can read PostgreSQL catalogs: table names, role names, comments and approximate table sizes. It cannot read other rows or hidden columns. Do not put secrets in a description.
- The size cap limits what the gateway returns. It does not limit the memory that the database uses, or the size of one value that the gateway reads before it rejects it.
- The demo sends query results to the model provider. Use synthetic data only.
- The migration adds tables. It does not change or remove existing columns.

## How to extend

**Add a column.** Add it to the dataset manifest with its `grants`. Run `scoped-analyst generate`.

**Add a dataset.** Add `datasets/<name>.yaml` with `row_scope.org`. Run `scoped-analyst generate`, then `migrate`.

**Add a role.** Add it to `config/roles.yaml` with a scope. Add it to the `grants` lists. Run `scoped-analyst generate`, then `migrate`.
