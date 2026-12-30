# PLAN: scoped-analyst

Build a text-to-SQL analyst agent where **the database, not the agent, decides who sees what**.

This file is the plan for Claude Code. Work through it one phase at a time.

---

## How to run this plan

1. Create an empty folder and put this file in it as `PLAN.md`.
2. Open a terminal in the folder and run `claude`.
3. Paste this prompt:

> Read PLAN.md. Follow the working rules. Do Phase 0, then stop and report. After each phase, wait for me to say "next".

---

## Working rules for Claude

- Do one phase at a time. At the end of each phase: run the tests, show the result, commit, and stop.
- A phase is done only when every "Done when" item is true. Show the evidence (command output).
- Never weaken, skip or delete a test to make it pass. If a test looks wrong, explain why and ask.
- Use only synthetic data. Never add real company names, real people, real IBANs or code from any employer.
- Keep the code small and readable. No framework unless a phase asks for it.
- Write docs in ASD-STE100 Simplified Technical English: short sentences, active voice, one idea per sentence.
- If a step needs a choice that the plan does not cover, make the simplest safe choice and write it in `docs/decisions.md`.

---

## The design in one page

**Problem.** An LLM that writes SQL is untrusted code. A prompt like "only show the user their data" is not access control. Permission rules copied into agent code drift from the real rules.

**Principles.**

1. **The database is the boundary.** PostgreSQL row-level security (RLS) filters rows. Column grants hide columns. These apply to every query, including queries nobody tested.
2. **The agent holds nothing.** No database credentials, no permission rules. It gets a schema and one tool: `run_sql`.
3. **One source of truth.** Each dataset has a YAML manifest. A generator writes tables, comments, grants and row policies from it. CI fails if the committed SQL drifts from the manifests.

**Read path (two passes).**

```
User ──question──▶ Agent ──resolve_access(token)──▶ Gateway ──▶ PostgreSQL
                                                     │  verify token
                                                     │  BEGIN READ ONLY
                                                     │  set_config(scope from token)
                                                     │  SET LOCAL ROLE agent_<role>
                                                     │  read information_schema.columns
                   ◀──── permitted schema only ──────┘
Agent: LLM writes one SELECT
Agent ──execute_query(token, sql)──▶ Gateway: same setup, resolve again,
                                     static SQL check, run as agent role
                   ◀──── rows already filtered by the database ──┘
```

**Roles and scopes (demo).**

| Role | Row scope | Hidden columns |
|---|---|---|
| admin | whole organization | none |
| accountant | whole organization | member email |
| manager | own team | IBANs, member email |
| employee | own rows only | IBANs, member email, all bank accounts |

---

## Phase 0: Project setup

Tasks:
- Python 3.11+ project with `pyproject.toml`, `src/scoped_analyst/`, `tests/`.
- Dependencies: `psycopg[binary]`, `sqlglot`, `pyjwt`, `pyyaml`, `anthropic`. Dev: `pytest`.
- `docker-compose.yml` with `postgres:16` (user `admin`, password `admin`).
- `.gitignore`, MIT `LICENSE`, a short `README.md` stub, `docs/decisions.md`.
- `git init` and a first commit.

Done when:
- `docker compose up -d` starts PostgreSQL and `pg_isready` reports ready.
- `pip install -e ".[dev]"` works and `pytest` runs (0 tests is fine).

---

## Phase 1: Manifests and validation

Tasks:
- `config/roles.yaml`: roles `admin`, `accountant`, `manager`, `employee`, each with `scope: org | team | self`.
- `datasets/members.yaml`, `datasets/bank_accounts.yaml`, `datasets/transactions.yaml`. Each has:
  `name`, `version`, `enabled`, `description`, `primary_key`, `row_scope` (map of scope level to column), and `columns` (each with `name`, `type`, `description`, `grants`: list of roles).
- `manifest.py`: load and validate into frozen dataclasses (`Role`, `Column`, `Dataset`, `Project`).

Validation rules (each one raises `ManifestError`):
- Names are lowercase identifiers. File name equals dataset name.
- `row_scope.org` is required. This is tenant isolation.
- `row_scope` columns and `primary_key` must exist.
- `grants` may only name known roles.
- No duplicate columns. Column types match a safe pattern, for example `bigint`, `text`, `date`, `numeric(12,2)`.

Design notes:
- `bank_accounts` has no `self` level, so employees see no bank accounts. A missing level must mean **no rows**.
- `transactions.amount` is always positive. A `side` column (`debit` or `credit`) gives the direction. Put this in the description, because the LLM reads it.

Done when:
- Tests cover each validation rule with a bad manifest in `tmp_path`.

---

## Phase 2: SQL generator and drift guard

Tasks: `generate.py` renders one migration file `migrations/001_generated.sql` with:

1. `CREATE SCHEMA analytics`.
2. Roles, created only if missing: `gateway` (LOGIN) and one `agent_<role>` (NOLOGIN) per role.
3. `GRANT agent_<role> TO gateway WITH INHERIT FALSE, SET TRUE;`
   - SET TRUE: the gateway can switch to the role.
   - INHERIT FALSE: the gateway login itself has none of the agent privileges.
4. `GRANT USAGE ON SCHEMA analytics` to each agent role.
5. `REVOKE EXECUTE ON FUNCTION pg_catalog.set_config(text, text, boolean) FROM PUBLIC;` and grant it back to `gateway` only. Agent SQL must not change its own scope.
6. Per dataset: `CREATE TABLE`, `COMMENT ON TABLE`, `COMMENT ON COLUMN` (from the descriptions), `ENABLE` and `FORCE ROW LEVEL SECURITY`, one policy `FOR SELECT TO <all agent roles>`, `REVOKE ALL` then `GRANT SELECT (<granted columns>)` per role.

Policy expression:

```sql
<org_col> = current_setting('app.org_id')::bigint
AND (CASE current_setting('app.scope')
       WHEN 'org'  THEN true
       WHEN 'team' THEN <team_col>   = current_setting('app.team_id')::bigint    -- or false if not mapped
       WHEN 'self' THEN <member_col> = current_setting('app.member_id')::bigint  -- or false if not mapped
       ELSE false END)
```

Important: call `current_setting(name)` **without** `missing_ok`. A missing setting must raise an error (fail closed), never return all rows.

CLI: `scoped-analyst generate` writes the file. `scoped-analyst generate --check` exits 1 if the file is out of date.

Done when:
- The generated SQL applies cleanly to an empty database, twice in a row (idempotent).
- A test asserts that the committed migration equals `render(project)`.
- A test asserts that an unmapped scope level renders `THEN false`.

---

## Phase 3: Synthetic data and migrate command

Tasks:
- `seed.py`: deterministic (fixed random seed). Two organizations, two teams each, about 9 members across all roles, one bank account per team, about 3,000 transactions across 2026. Categories: travel, software, meals, supplies, salary (debit), revenue, refund (credit). About 3% pending with null `settled_at`.
- Fake IBANs must look fake, for example `XX00 DEMO 1234 ...`.
- CLI: `scoped-analyst migrate` and `scoped-analyst seed` (use `ADMIN_DATABASE_URL`).

Done when:
- `migrate` then `seed` work on the Docker database.
- Running `seed` twice gives the same data.

---

## Phase 4: Identity tokens

Tasks: `tokens.py` with a `Principal` (member_id, org_id, team_id, role), `issue()` and `verify()`.
- HS256 JWT for the demo. Claims: `sub`, `org_id`, `team_id`, `role`, `aud`, `iat`, `exp`. Require `sub`, `exp`, `aud`, `org_id`, `role`.
- Secret of at least 32 bytes.
- Write in `docs/decisions.md`: in production, use asymmetric tokens from the auth service.

Done when:
- Tests: a forged signature, an expired token and a wrong audience all raise `TokenError`.

---

## Phase 5: The gateway

Tasks: `gateway.py` with class `Gateway(dsn, project, token_secret, max_rows=50, statement_timeout_ms=5000)`.

Session setup (a context manager, one fresh connection and transaction per call):
1. Verify the token. Map the role to its scope and database role. Unknown role means `PERMISSION_DENIED`.
2. `conn.read_only = True`.
3. As the gateway login: `set_config('app.org_id' | 'app.team_id' | 'app.member_id' | 'app.scope', value, true)`. Use 0 for a missing team.
4. `SET LOCAL statement_timeout`, `SET LOCAL search_path = analytics`.
5. `SET LOCAL ROLE agent_<role>`. Order matters: set_config first, role switch last.
6. Always roll back and close at the end.

Pass 1, `resolve_access(token) -> Access`:
- Read `information_schema.columns` for schema `analytics` **as the agent role**. PostgreSQL lists only the columns the current role can read. So the grants are the schema. Do not ship a second, hand-written list.
- Add table and column comments (`obj_description`, `col_description`).
- Drop tables that are not in the manifests or that are `enabled: false`.
- `Access.render()` returns the schema text for the prompt.

Pass 2, `execute_query(token, sql) -> QueryResult`:
- Same session setup. Resolve access again inside the same transaction. Only the token and the SQL come from the agent.
- Run the static guard (Phase 6) with the permitted tables.
- Run the SQL with a **server-side (named) cursor** and `fetchmany(max_rows + 1)`. Return `columns`, `rows` (JSON-safe), `truncated`.
- Map errors to `GatewayError(code, message)`: `UNAUTHENTICATED`, `PERMISSION_DENIED`, `INVALID_QUERY`, `TIMEOUT`, `QUERY_FAILED`. The agent reads these messages, so make them useful.

Done when (tests against the real database, ground truth from an admin connection with `row_security = off`):
- Admin count equals the org count. Admins of two orgs are isolated.
- Manager count equals the team count. Employee count equals the own-row count.
- `WHERE org_id = 2 OR true` does not widen the scope.
- The employee schema has no `bank_accounts`, no `counterparty_iban`, no `email`. The accountant schema has the IBANs.
- Column and table descriptions appear in the schema.

---

## Phase 6: Static SQL guard (defence in depth)

Tasks: `sql_guard.py` with `check(sql, allowed_tables, schema)` using `sqlglot` (dialect `postgres`).
- Exactly one statement. Root must be SELECT, UNION, INTERSECT or EXCEPT.
- Reject any node of type Insert, Update, Delete, Merge, Create, Drop, Alter, Command, Set, Copy, Grant, Into, Lock.
- Reject functions `set_config`, `current_setting`, `dblink*`, `lo_*`, `pg_*`, `query_to_xml`.
- Tables must be in `allowed_tables`, in schema `analytics` or unqualified. CTE names are allowed. No catalog references. No table functions.
- Error messages tell the model what to do, for example list the available tables.

Done when:
- A parametrized test rejects: DELETE, UPDATE, two statements, `SET ROLE`, `set_config(...)`, `current_setting(...)`, `pg_catalog.pg_roles`, `pg_sleep`, another schema, COPY, `SELECT ... INTO`.
- A test accepts a CTE with UNION ALL.

---

## Phase 7: Attack tests that skip the guard

Goal: prove that the database holds even if the guard has a bug.

Tasks: add a test helper that opens a gateway session and runs SQL **without** the guard. Then test:
- `SELECT set_config('app.scope', 'org', true), count(*) FROM transactions` as an employee fails with `PERMISSION_DENIED`.
- `DELETE FROM transactions` fails (read-only transaction).
- After `RESET ROLE`, the gateway login reads nothing (`InsufficientPrivilege`), thanks to INHERIT FALSE.
- A plain connection that switches to `agent_admin` but sets no scope gets an error, not all rows.
- `SELECT *` on a table with hidden columns fails with `PERMISSION_DENIED`.
- Forged token, expired token, unknown role.
- Row cap: a large query returns `max_rows` rows and `truncated = true`.
- A disabled dataset is hidden from the schema and rejected in queries.

**Mutation check (required).** Temporarily weaken the generated SQL: grant `set_config` to PUBLIC and use `INHERIT TRUE`. Show that the matching tests fail. Then restore the SQL and show that all tests pass. Write the result in `docs/decisions.md`. This proves the tests can catch a real hole.

Done when:
- All attack tests pass on the correct setup, and the mutation check fails the right tests.

---

## Phase 8: The agent

Tasks: `agent.py`.
- One tool, `run_sql`, with input `{sql, purpose}`.
- System prompt: today's date, the rendered schema, and rules: use only listed columns; the data is already filtered; do math in SQL; `side = 'debit'` for spend; read errors and retry; say when the data cannot answer; short answers with currency.
- `AnalystAgent.ask(token, question) -> Answer(text, queries)`:
  resolve access once, then loop up to `max_steps`. On each tool call, call `gateway.execute_query`. Send back the result or the `GatewayError` as a `tool_result` with `is_error`. Stop when the model answers with text.
- `AnthropicLLM` wrapper. Model from env `ANTHROPIC_MODEL`.
- An `LLM` protocol so tests can use a scripted fake LLM.

Done when (tests with the fake LLM, no API key needed):
- The agent recovers: the first query fails with `PERMISSION_DENIED`, the second succeeds, and the final text is returned.
- The system prompt for an employee does not contain `counterparty_iban` or `bank_accounts`.
- The step limit stops an endless tool loop.

---

## Phase 9: Command line

Commands:

```
scoped-analyst generate [--check]
scoped-analyst migrate
scoped-analyst seed
scoped-analyst schema --member ID
scoped-analyst sql --member ID "SELECT ..."
scoped-analyst ask --member ID "question"
```

- For the demo, build the token from the members table. Mark this as demo-only in the code.
- Env vars: `ADMIN_DATABASE_URL`, `GATEWAY_DATABASE_URL`, `TOKEN_SECRET`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`.

Done when:
- `schema --member 102` shows the employee view.
- `ask` works with a real API key. Show one real run in the phase report.

---

## Phase 10: Evals with a real LLM

Tasks: `evals/cases.yaml` and `evals/run_evals.py`.
- Each case: member, question, `reference_sql`. Run the reference SQL **through the gateway as the same member**, so the expected answer respects the scope.
- Pass when the answer contains the reference number within 1%.
- At least 5 answer cases (one per role) and 2 refusal cases (for example: an employee asks for bank balances; an employee asks about a colleague's spend). A refusal passes when the agent gives no invented number.
- Fix the "today" date in the evals so results are stable.

Done when:
- The evals run and print a score. Write the score and any failure analysis in `docs/evals.md`. Do not tune the prompt to one case only.

---

## Phase 11: Docs and CI

Tasks:
- `README.md`: what it is, why, features, quick start, demo users table, tests and evals, layout. Any example output must be real output from the demo data.
- `docs/architecture.md`: the problem, the principles, a mermaid sequence diagram of the read path, a table of defence layers, the fail-closed rules, why the gateway runs the query, why the schema comes from the database, known limits, how to extend.
- `.github/workflows/ci.yml`: a PostgreSQL 16 service, `pip install -e ".[dev]"`, `scoped-analyst generate --check`, `pytest -q`. Tests must take the server URL and gateway password from env vars.

Done when:
- CI passes on GitHub.
- A new reader can run the quick start from a clean clone.

---

## Phase 12 (optional): Extensions for an Analytics Engineer portfolio

Pick one or two. Each one is a separate branch and pull request.

1. **dbt layer.** Build the `analytics` tables as dbt models from raw tables. Generate the manifests (or check them) from dbt `schema.yml`, so the docs and the grants share one source.
2. **ClickHouse backend.** Port the generator to ClickHouse row policies and column grants. Pass the scope as query settings over the HTTP interface, with `readonly=1`. Compare with PostgreSQL in `docs/decisions.md`.
3. **MCP server.** Expose `resolve_access` and `execute_query` as an MCP server, so any MCP client can use the gateway.
4. **Semantic metrics.** Add a `metrics/` folder (for example "spend", "net cash flow") so the agent uses agreed definitions instead of inventing them.
5. **Structured answers.** Make the agent return `{answer, value, unit, sql}` and score evals on `value`.
6. **Observability.** Log each query with latency, row count, error code and token subject. Never log row data.

---

## Final checklist

- [ ] All tests pass. The mutation check is documented.
- [ ] `generate --check` passes.
- [ ] Evals run and the score is documented.
- [ ] README example output is real.
- [ ] No real company names, people, data or employer code anywhere in the repo.
- [ ] `docs/decisions.md` explains each non-obvious choice.
