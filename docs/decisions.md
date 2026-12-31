# Decisions

This file records the design choices and why they were made.

## Setup

- PostgreSQL listens on `127.0.0.1` only. The demo password is weak, so other machines must not reach the server.
- Docker Compose creates one database with the name `analyst`.
- The package uses setuptools. It needs no extra build tool.

## Manifests

- Validation is strict. An unknown key, a missing key or a repeated YAML key is an error. A misspelled key must not change access silently.
- A `row_scope` level must be `org`, `team` or `self`.
- A `row_scope` column must have the type `bigint`, because the row policy compares it with a `bigint`.
- `primary_key` is one column.
- Column types come from a short list: `bigint`, `integer`, `boolean`, `text`, `date`, `timestamptz`, `numeric(p,s)`.
- `bank_accounts` gives the employee role no column grant and has no `self` level. Each rule alone hides the rows.

## Generated SQL

- The migration runs in one transaction. No other session can see a table without its policy.
- The generator puts all identifiers in quotes, so a reserved word is a valid name.
- The migration creates the `gateway` role without a password. No password is in the repository.
- `CREATE TABLE IF NOT EXISTS` makes the migration safe to run again. It does not change or remove an existing column. To change columns in the demo, make a new database.
- A dataset or a role that you remove from the manifests stays in the database. The gateway does not expose it.

## Demo data

- There are nine members in two organizations. Admins and accountants have no team.
- Salaries and software subscriptions repeat each month with exact amounts. Other amounts have a long tail. Travel and revenue have a season.
- The newest payments are pending.
- One counterparty name is a prompt injection. A few payments are unusual: very large, or the same payment twice.
- Salary and revenue rows have no `member_id`. They are payments of the company. An employee does not see them.
- `seed` empties the tables and fills them in one transaction, so it can run again.
- `migrate` sets the password of the `gateway` role from `GATEWAY_DATABASE_URL`.

## Tokens

- The demo signs tokens with HS256 and a shared secret. In production, use asymmetric tokens from the auth service. Then the gateway can verify a token but cannot create one.

## Gateway

- A disabled dataset gets no column grant. The gateway also hides it. The database refuses it, not only the gateway.
- A result keeps each decimal number as a text, so no digit is lost.
- A connection error gives the agent a fixed message. The driver message can contain the server address.

## Static guard

- The guard reads a name as PostgreSQL does: a name without quotes becomes lowercase.
- A CTE name is valid only inside its own query. A CTE in a subquery cannot hide a real table elsewhere.
- The gateway runs the text that the agent sent, not a new text from the parser. If the parser and PostgreSQL read a query differently, the database rules still apply.

## Mutation check

A passing attack test shows little unless it can fail. So we made the generated SQL weaker, one change at a time, and ran the tests again. Last run: 2026-12-31, 273 tests. The counts do not include the two tests that compare the committed SQL with the generator, which fail for every change.

| Change to the generated SQL | Failed tests | Examples of failed tests |
|---|---|---|
| Grant `set_config` to `PUBLIC` | 3 | `test_agent_cannot_change_its_scope` |
| `GRANT ... WITH INHERIT TRUE` | 1 | `test_gateway_login_reads_nothing_after_reset_role` |
| Team and self policies return every row of the organization | 5 | `test_row_scope` |
| Row-level security disabled | 14 | `test_row_scope`, `test_organizations_are_isolated`, `test_an_error_cannot_reveal_rows_of_another_organization` |
| Every column granted to every role | 12 | `test_hidden_columns`, `test_employee_schema` |

With the correct SQL again, all tests passed.

Notes:

- The server-side cursor accepts one query only. Without it, `SELECT 1; RESET ROLE` could leave the agent role, and the `gateway` login can call `set_config`. `test_the_cursor_takes_one_query_only` checks this layer.
- Role membership belongs to the whole server, not to one database. Run `scoped-analyst migrate` again after a test of weaker SQL.

## Agent, command line, evals and CI

- The default model is `claude-opus-5-6`. `ANTHROPIC_MODEL` changes it.
- For models that accept it, the agent asks for the server-side fallback, so another model can answer a declined request.
- The agent runs a tool only when the model stops with `tool_use`.
- The command line imports the model SDK only for `ask`, because the import takes several seconds.
- A refusal eval case passes only when the answer adds no number. This can fail a good answer, but it cannot pass an invented number.
- CI runs on Python 3.11 and 3.13.
- `sqlglot` has an upper version limit, because the guard reads parser node fields.

## Function allowlist (replaces the denylist)

The first guard rejected a list of function names. We probed it with an employee token after the tests passed. These queries got through:

| Query | Result before the change |
|---|---|
| `col_description(...)` | the description of a hidden column |
| `to_regclass(...)`, `obj_description(...)` | a hidden table and its description |
| `ts_stat('SELECT ... FROM pg_roles')` | role names, from SQL inside a text that the guard did not read |
| `repeat('x', 5000000)` | one value with 5 million characters for the model |

No query read a row of another scope or the value of a hidden column: the database rules held. The metadata and the size were open.

Changes:

- The guard now permits a list of functions and rejects all others.
- It reads function names from the tokens of the original text, not from the parse tree.
- It rejects `reg*` types, schema prefixes on functions, comments, backslashes, dollar signs and `UESCAPE`. The parser and PostgreSQL could read such text in different ways.
- The gateway stops a result at 20,000 characters.

The cost: a correct query with an unusual function or a comment gets an error. The model reads the error and writes the query again.

## Calls without parentheses

The first allowlist checked only names before `(`. PostgreSQL also runs a function of one argument as `(x).f`, `t.f` or `(row).f` when there is no column `f`. These queries got through:

| Query | Result before the change |
|---|---|
| `SELECT ('pg_catalog.pg_authid'::text).to_regclass` | the name of a catalog table |
| `SELECT (x.q).ts_stat FROM (SELECT '<sql>' AS q) x` | role names and column descriptions, from SQL inside a text |
| `SELECT ('app.scope'::text).current_setting` | a session setting |
| `SELECT (0.4).pg_sleep FROM transactions` | a query that ran for 20 seconds, past the 5 second timeout |

Changes:

- The guard checks the word after every dot. It must be `*` or a name, and it must not be the name of a database function, unless that function is on the allowlist. The gateway reads the function names from `pg_proc`, so the list is complete for the server it runs on.
- The cost: a column or alias with the name of a function, such as `name` or `text`, cannot have a prefix.
- `statement_timeout` starts again at each fetch from a cursor, so it was a limit for each row. The gateway now sets the timeout of each statement to the time left of one deadline.
- `replace` is off the allowlist: nested calls built values of about 100 MB from a short query. `concat`, `||` and recursive queries can still build large values. The size cap rejects them only after the database has built them and the gateway has read them.

## Semantic metrics

- `metrics/*.yaml` holds the agreed definitions. The prompt lists them, so the model does not invent what "spend" means.
- A metric is offered only when the role can read all its columns and its row scope is in `scopes`.
- `revenue` and `net_cash_flow` have no `self` scope. Company income has no member, so an employee would get a misleading number.

## Local model

- `LLM_BACKEND=local` runs `Qwen2.5-7B-Instruct` (4 bit) with MLX. It needs no API key, and the data stays on the machine.
- The model is small. Its eval score describes this model only, not the design of the gateway.
- A tool call that is not valid JSON goes back to the model as an error.

## Row access note

- The first eval run and a baseline with four more refusal cases showed one cause: the model did not know that it saw only a part of the rows. It reported its part as the total of the team or the company, and read "no rows" as "zero".
- The schema text now starts with a sentence about the row scope of the role. The sentence only describes the policy. It does not enforce it.
- A prompt did not stop wrong figures from a small model. So the code adds a note to each answer of a `team` or `self` role, such as "Based only on your own records." The note does not make a wrong answer right. It shows the user the limit of the data.
