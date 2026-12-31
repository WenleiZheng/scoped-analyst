# scoped-analyst

[![CI](https://github.com/WenleiZheng/scoped-analyst/actions/workflows/ci.yml/badge.svg)](https://github.com/WenleiZheng/scoped-analyst/actions/workflows/ci.yml)

A text-to-SQL analyst agent where **the database, not the agent, decides who sees what**. SQL written by a model is
untrusted code, and a prompt such as "only show the user their data" is not access control. Here PostgreSQL row-level
security filters the rows and column grants hide the columns, for every query, including ones nobody tested.

All data is synthetic.

![Failed tests for each weakened database rule, and local model eval scores before and after a row-access note in the prompt](docs/results.png)

## In 30 seconds

| | |
|---|---|
| **Problem** | A model writes the SQL, and a prompt cannot be relied on to keep a user to their own data. |
| **Approach** | PostgreSQL row-level security and column grants enforce access, and attack tests bypass the application's SQL guard. |
| **Finding** | Each of five weakened database rules makes tests fail, while a local 7B model gets only 10 of 15 questions right. |
| **Limit** | Synthetic data, and an eval of 15 cases with one model and one run. |

## What was measured

**The boundary holds without the application's checks.** The attack tests bypass the static SQL guard and send SQL
straight to the database session. To show the tests can fail, the generated SQL was weakened one change at a time:

| Weakened SQL | Failed tests (of 273) |
|---|---|
| `set_config` granted to everyone | 3 |
| Gateway login inherits the agent roles | 1 |
| Team and self policies return the whole organization | 5 |
| Row-level security disabled | 14 |
| Every column granted to every role | 12 |

**The model is the weak part.** On 15 questions, a local 7B model (Qwen2.5, 4-bit) got 10 right: 7 of 9 answers and
3 of 6 refusals (one run, greedy decoding). The automatic scorer says 11/15; reading the answers, one passed refusal
was not usable. Some failures are false statements. In two of them,
asked for a figure the user cannot see, the model reported a different one in its place; neither leaked a row. Details in [docs/evals.md](docs/evals.md).

## How it works

```mermaid
flowchart LR
    U[question + signed token] --> A[agent: one tool, run_sql]
    A --> G[gateway: verify token, set scope, switch role, guard]
    G --> D[(PostgreSQL: row policies, column grants)]
```

- YAML manifests (`datasets/`, `config/`) generate the tables, comments, grants and row policies. CI fails if the
  committed SQL differs from them.
- The agent holds no database credential and no permission rule.
- The schema in the prompt is read from the database as the user's role, so it lists only readable columns.
- `metrics/` defines spend, operating spend, revenue and net cash flow, so the model does not invent them.
- For team and self roles, the code adds the data limit to each answer. The model cannot drop it.

More in [docs/architecture.md](docs/architecture.md).

## Run it

Needs Docker, Python 3.11 or later, and port 5432 free.

```sh
docker compose up -d --wait
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

export ADMIN_DATABASE_URL=postgresql://admin:admin@127.0.0.1:5432/analyst
export GATEWAY_DATABASE_URL=postgresql://gateway:gateway@127.0.0.1:5432/analyst
export TOKEN_SECRET=local-demo-secret-change-me-32-bytes-min

scoped-analyst migrate
scoped-analyst seed
pytest                                  # no API key needed
```

These credentials are for the local demo only.

The same query returns different rows for different members:

```sh
scoped-analyst sql --member 101 "SELECT count(*) AS n, sum(amount) AS spend FROM transactions WHERE side = 'debit'"
```

| Member | Role | Rows it can read | n | spend |
|---|---|---|---|---|
| 101 | admin | organization | 1282 | 326067.83 |
| 104 | accountant | organization | 1282 | 326067.83 |
| 103 | manager | own team | 628 | 166805.65 |
| 102 | employee | own | 295 | 28941.53 |

```console
$ scoped-analyst sql --member 102 "SELECT sum(balance) FROM bank_accounts"
Error: PERMISSION_DENIED: Table bank_accounts is not available. Tables: members, transactions.
```

`--member` builds a token from the members table. This exists only for the demo; a real system gets the token from
its authentication service.

### Ask a question

With a local model on Apple silicon (16 GB memory, about 4.3 GB download, data stays on the machine):

```sh
pip install -e ".[local]"
export LLM_BACKEND=local
scoped-analyst ask --member 102 "How much did I spend on travel?"
python evals/run_evals.py
```

With the Anthropic API (your own key, costs money), leave `LLM_BACKEND` unset and set `ANTHROPIC_API_KEY`. This sends
the permitted schema, the question and query results to the API. This path is tested with a stand-in client; no result
from a hosted model is recorded here.

### Stop, start again, clean up

```sh
docker compose stop                     # stop the database and keep its data
docker compose up -d --wait             # start it again
docker compose down -v                  # remove the database and all its data
```

In a new terminal, run `. .venv/bin/activate` and the three `export` lines again. After `down -v`, run
`scoped-analyst migrate` and `scoped-analyst seed` again. You can delete `.venv`; to create it again, use the `venv`
and `pip install` lines above.

## Design decisions

- **The database is the boundary, the SQL guard is a second layer.** The guard uses a function allowlist: a first
  denylist let catalog-reading functions through, and a first allowlist missed calls written without parentheses, such
  as `(x).f` ([docs/decisions.md](docs/decisions.md)).
- **Role switch inside a read-only transaction**, with a server-side cursor so only one statement runs.
- **The gateway runs the query**, so the agent never holds a credential.
- The cost of the strict guard: a correct query with a comment or an unusual function is rejected and rewritten.

## Limitations

- The gateway login can set any scope. Its password and code must be protected, and in production it would run as a
  separate service with asymmetric tokens (the demo uses a shared secret).
- The guard is the only protection for catalog metadata: without it, a role can read table and column names and
  comments, though not hidden values or other people's rows.
- Timeout and size caps limit what is returned, not the memory used. Nested `concat` or `||` can still build a very
  large value, which the database creates and the gateway reads before the size cap rejects it.
- The eval is 15 cases, one model, one run. It says little about other models.
