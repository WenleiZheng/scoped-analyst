# scoped-analyst

A text-to-SQL analyst agent where the database, not the agent, decides who sees what.

The project is in development. See `PLAN.md`.

All data in this project is synthetic.

## Setup

You need Docker and Python 3.11 or newer.

```sh
docker compose up -d --wait
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
pytest
```
