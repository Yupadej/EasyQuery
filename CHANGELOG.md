# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `samples/`: `sales.csv` and `chinook.sqlite` for trying uploads by hand, with questions
  and their correct answers in `samples/README.md`.
- Phase 3: your own data.
  - `POST /api/connections` adds Postgres, MySQL, MariaDB, SQLite or DuckDB databases
    (by URL or by fields); `POST /api/connections/test` tries details without saving;
    `POST /api/connections/{name}/test` and `DELETE /api/connections/{name}`.
  - Every new connection is tested first, and write access is detected for Postgres and
    MySQL: accounts that can change data are accepted with a warning.
  - Credentials are encrypted at rest with Fernet in `data/easyquery.db`; the key comes
    from `SECRET_KEY` or a generated `data/secret.key`. Passwords and usernames are never
    returned. Connections saved under another key are listed with a warning and can be
    removed.
  - `POST /api/uploads`: CSV, TSV, Excel, Parquet and JSON become tables in a per-user
    DuckDB database (`"connection": "uploads"`), with tidy table and column names and a
    Latin-1 fallback for CSVs from Excel on Windows. SQLite and DuckDB files become
    connections of their own. `GET /api/uploads`, `DELETE /api/uploads/{table}`.
  - Read-only sessions for MySQL and MariaDB, read-only DuckDB files and `mode=ro`
    SQLite files, in addition to the sqlglot check.
  - Connections and uploads have an owner (a single local user until logins arrive).
  - `task connections`, `task secret-key`; `--connection <name>` for `task ask` and
    `task index`.
  - Docs: new "Connecting your data" page; home page, asking questions, architecture,
    configuration, getting started, development and roadmap updated.
- Phase 2: natural language to SQL.
  - `POST /api/query`: question in, SQL plus result out. Statuses `ok`, `needs_approval`
    (writes are never run), `rejected` (unsafe SQL) and `error` (database error).
  - Schema introspection for any SQLAlchemy database: tables, columns, keys, foreign
    keys, comments, and distinct values of short text columns. Personal-looking columns
    (email, phone, names, addresses, passwords) are never sampled.
  - Retrieval: value matching ("t-shirts" -> `categories.name = 'T-Shirts'`), table
    ranking with fastembed embeddings in Chroma plus keyword overlap, foreign-key join
    path expansion, and the closest example pairs from `examples/<connection>.toml`.
    Falls back to keyword-only retrieval when the embedding model is unavailable.
  - LLM providers: Ollama (default), Anthropic (with prompt caching) and any
    OpenAI-compatible endpoint, selected with `LLM_PROVIDER`.
  - SQL safety with sqlglot: only a single read is `READ`; writes anywhere in the tree,
    `SELECT INTO`, `FOR UPDATE`, multiple statements and dangerous functions are caught.
    The executor re-checks before running, enforces `LIMIT` and rolls back every query.
  - One automatic repair attempt when the database rejects a query or the SQL is unsafe.
  - `GET /api/connections`, `GET /api/connections/{name}/schema`,
    `POST /api/connections/{name}/reindex`.
  - `task ask`, `task index` and `task evals` (accuracy suite against the real model).
  - 12 example question and SQL pairs for the demo database, all checked by tests.
  - Docs: new "Asking questions" page; configuration, architecture, getting started,
    development and roadmap updated.
- Phase 1: scaffold, portability and demo database.
  - FastAPI backend with an app factory, typed settings (every value in `.env` with a
    default), logging that redacts credentials, and a single JSON error format.
  - Connection registry that opens Postgres sessions read-only with a statement timeout.
  - `GET /api/health` (liveness) and `GET /api/health/ready` (checks each database and
    that the Ollama model is downloaded).
  - Demo clothing-store database: 8 tables with descriptions on every table and column,
    a deterministic generator (2024-01-01 to 2026-09-30, about 21k orders by default)
    and a read-only `easyquery_reader` role.
  - `python -m seed` command with `--scale`, `--random-seed` and `--dry-run`; prints
    example questions with their correct answers.
  - Docker Compose stack (Postgres 16, API with live reload, docs), multi-arch backend
    image, devcontainer, and a Taskfile with `dev`, `seed`, `test`, `lint`, `format`,
    `docs`, `down` and `reset`.
  - GitHub Actions: lint and strict mypy, unit tests on Linux, Windows and macOS,
    integration tests against Postgres 16, Docker build.
  - Documentation site (MkDocs Material): getting started, configuration, demo database,
    architecture, development and roadmap.
- Phase 0: project spec in `CLAUDE.md`. The default LLM is a local Ollama model
  (`qwen2.5-coder:3b`).

### Changed

- `GET /api/connections` now returns source, location (without credentials), write
  access and description for each connection.
- `GET /api/health/ready` checks only the built-in database and the LLM; your own
  connections being down no longer marks the app as not ready.
- `task reset` deletes only the demo database volume; saved connections, uploads and the
  encryption key are kept.

### Fixed

- Unit tests no longer pick up settings from the Docker environment (they failed inside
  `task test` because Compose sets `DEMO_DB_PORT=5432`).
- Test client uses `httpx2`, as Starlette now recommends, removing its deprecation warning.
