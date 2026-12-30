# Decisions

This file records each choice that the plan does not cover.

## Phase 0

- PostgreSQL listens on `127.0.0.1` only. The demo password is weak, so other machines must not reach the server.
- Docker Compose creates one database with the name `analyst`.
- The package uses setuptools. It needs no extra build tool.

## Phase 1

- Validation is strict. An unknown key, a missing key or a repeated YAML key is an error. A misspelled key must not change access silently.
- A `row_scope` level must be `org`, `team` or `self`.
- A `row_scope` column must have the type `bigint`, because the row policy compares it with a `bigint`.
- `primary_key` is one column.
- Column types come from a short list: `bigint`, `integer`, `boolean`, `text`, `date`, `timestamptz`, `numeric(p,s)`.
- `bank_accounts` gives the employee role no column grant and has no `self` level. Each rule alone hides the rows.

## Phase 2

- The migration runs in one transaction. No other session can see a table without its policy.
- The generator puts all identifiers in quotes, so a reserved word is a valid name.
- The migration creates the `gateway` role without a password. No password is in the repository.
- `CREATE TABLE IF NOT EXISTS` makes the migration safe to run again. It does not change or remove an existing column. To change columns in the demo, make a new database.
- A dataset or a role that you remove from the manifests stays in the database. The gateway does not expose it.

## Phase 3

- There are nine members in two organizations. Admins and accountants have no team.
- Salary and revenue rows have no `member_id`. They are payments of the company. An employee does not see them.
- `seed` empties the tables and fills them in one transaction, so it can run again.
- `migrate` sets the password of the `gateway` role from `GATEWAY_DATABASE_URL`.

## Phase 4

- The demo signs tokens with HS256 and a shared secret. In production, use asymmetric tokens from the auth service. Then the gateway can verify a token but cannot create one.

## Phase 5

- A disabled dataset gets no column grant. The gateway also hides it. The database refuses it, not only the gateway.
- A result keeps each decimal number as a text, so no digit is lost.
- A connection error gives the agent a fixed message. The driver message can contain the server address.

## Phase 6

- The guard reads a name as PostgreSQL does: a name without quotes becomes lowercase.
- A CTE name is valid only inside its own query. A CTE in a subquery cannot hide a real table elsewhere.
- The gateway runs the text that the agent sent, not a new text from the parser. If the parser and PostgreSQL read a query differently, the database rules still apply.
