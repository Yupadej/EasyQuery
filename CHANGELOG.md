# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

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

### Fixed

- Unit tests no longer pick up settings from the Docker environment (they failed inside
  `task test` because Compose sets `DEMO_DB_PORT=5432`).
- Test client uses `httpx2`, as Starlette now recommends, removing its deprecation warning.
