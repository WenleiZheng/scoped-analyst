# Decisions

This file records each choice that the plan does not cover.

## Phase 0

- PostgreSQL listens on `127.0.0.1` only. The demo password is weak, so other machines must not reach the server.
- Docker Compose creates one database with the name `analyst`.
- The package uses setuptools. It needs no extra build tool.
