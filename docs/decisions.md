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
