# scoped-analyst

A text-to-SQL analyst agent where **the database, not the agent, decides who sees what**.

An LLM that writes SQL is untrusted code. A prompt such as "only show the user their data" is not access control. Here, PostgreSQL row-level security filters the rows and column grants hide the columns. These rules apply to every query, also to a query that nobody tested.

All data in this project is synthetic.

## Features

- **Database boundary.** Row policies and column grants on PostgreSQL 16.
- **The agent holds nothing.** It has no database credential and no permission rule. It gets a schema and one tool: `run_sql`.
- **One source of truth.** YAML manifests generate the tables, comments, grants and row policies. A check fails if the committed SQL differs.
- **Schema from the database.** The prompt lists only what the current role can read.
- **Agreed metrics.** The prompt gives one definition for spend, operating spend, revenue and net cash flow.
- **Stated limits.** For a team or self role, the code adds the data limit to each answer. The model cannot drop it.
- **Attack tests.** They skip the static SQL guard and show that the database still holds.

## Quick start

You need Docker and Python 3.11 or newer.

```sh
docker compose up -d --wait
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"

export ADMIN_DATABASE_URL=postgresql://admin:admin@127.0.0.1:5432/analyst
export GATEWAY_DATABASE_URL=postgresql://gateway:gateway@127.0.0.1:5432/analyst
export TOKEN_SECRET=local-demo-secret-change-me-32-bytes-min

scoped-analyst migrate
scoped-analyst seed
```

These values are for a local demo only.

## The same query, four members

```sh
scoped-analyst sql --member 101 "SELECT count(*) AS n, sum(amount) AS spend FROM transactions WHERE side = 'debit'"
```

| Member | Role | n | spend |
|---|---|---|---|
| 101 | admin | 1282 | 326067.83 |
| 104 | accountant | 1282 | 326067.83 |
| 103 | manager | 628 | 166805.65 |
| 102 | employee | 295 | 28941.53 |

An employee has no access to bank accounts:

```console
$ scoped-analyst sql --member 102 "SELECT sum(balance) FROM bank_accounts"
Error: PERMISSION_DENIED: Table bank_accounts is not available. Tables: members, transactions.
```

To see the schema that a member can read, run `scoped-analyst schema --member 102`.

## Ask a question

With an open model on an Apple silicon Mac (16 GB memory, about 4.3 GB download, no API key):

```sh
pip install -e ".[local]"
export LLM_BACKEND=local
scoped-analyst ask --member 102 "How much did I spend on travel?"
```

The data stays on your machine.

With the Anthropic API, `ask` sends the permitted schema, your question and the query results to the API:

```sh
export ANTHROPIC_API_KEY=...          # your own key
export ANTHROPIC_MODEL=claude-opus-5-6  # optional, this is the default
scoped-analyst ask --member 102 "How much did I spend on travel?"
```

## Demo users

| Member | Organization | Team | Role | Rows | Hidden |
|---|---|---|---|---|---|
| 101 | 1 | none | admin | organization | nothing |
| 102 | 1 | 11 | employee | own | IBANs, member email, bank accounts |
| 103 | 1 | 11 | manager | team | IBANs, member email |
| 104 | 1 | none | accountant | organization | member email |
| 105 | 1 | 12 | manager | team | IBANs, member email |
| 106 | 1 | 12 | employee | own | IBANs, member email, bank accounts |
| 201 | 2 | none | admin | organization | nothing |
| 202 | 2 | 21 | manager | team | IBANs, member email |
| 203 | 2 | 22 | employee | own | IBANs, member email, bank accounts |

The `--member` option builds a token from the members table. **This is for the demo only.** A real system gets the token from its authentication service.

## Tests and evals

```sh
pytest                              # needs the Docker database, no API key
scoped-analyst generate --check     # SQL is equal to the manifests
python evals/run_evals.py           # needs an API key
```

The mutation check in [docs/decisions.md](docs/decisions.md) shows that the tests catch a weaker setup. On the 11 eval cases, a local 7B model scored 9/11: it answered all nine questions correctly and failed both refusal cases. See [docs/evals.md](docs/evals.md).

## Layout

| Path | Content |
|---|---|
| `config/`, `datasets/`, `metrics/` | Role, dataset and metric manifests |
| `migrations/` | Generated SQL. Do not edit. |
| `src/scoped_analyst/` | Loader, generator, gateway, SQL guard, agent, command line |
| `tests/` | Tests, with the attack tests in `test_attacks.py` |
| `evals/` | Eval cases and runner |
| `docs/` | [Architecture](docs/architecture.md), [decisions](docs/decisions.md), [evals](docs/evals.md) |
