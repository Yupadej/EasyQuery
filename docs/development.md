# Development

## Project layout

```text
EasyQuery/
├── backend/
│   ├── app/
│   │   ├── api/         FastAPI routers only
│   │   ├── core/        settings, logging, errors
│   │   ├── db/          connection registry
│   │   ├── models/      Pydantic schemas
│   │   ├── services/    business logic
│   │   └── main.py      app factory
│   ├── tests/
│   │   ├── unit/        no database or LLM needed
│   │   ├── integration/ need a seeded demo database
│   │   └── evals/       NL to SQL accuracy (Phase 5)
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── uv.lock
├── seed/                demo database schema, generator, loader
├── docs/                this site
├── .devcontainer/       VS Code / Codespaces setup
├── .github/workflows/   CI
├── docker-compose.yml
├── Taskfile.yml
├── ruff.toml            shared lint and format rules
└── .env.example
```

## Everyday commands

| Command | What it does |
| --- | --- |
| `task dev` | Start Postgres and the API with live reload. |
| `task seed` | Recreate the demo database. |
| `task test` | Run all backend tests. `task test -- -m "not integration"` for unit tests only. |
| `task lint` | ruff lint, ruff format check, mypy (strict). |
| `task format` | Auto-format and auto-fix. |
| `task docs` | Serve these docs at <http://localhost:8001>. |
| `task down` / `task reset` | Stop containers / stop and delete the database volume. |

## Running the backend without Docker

Useful for debugging in an IDE. Requires [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d db                     # Postgres still runs in Docker
uv run --project backend python -m seed     # from the repo root
cd backend
uv sync
uv run uvicorn app.main:app --reload        # http://localhost:8000
uv run pytest
uv run ruff check .. && uv run mypy app ../seed
```

Outside Docker the defaults point at `localhost:5433` for Postgres and
`localhost:11434` for Ollama, which is exactly where they are.

## Dev container

Open the folder in VS Code and choose **Reopen in Container**. You get Python, the
project's virtual environment, ruff and mypy wired into the editor, with Postgres running
alongside. Ollama stays on your machine and is reached at `host.docker.internal`.

## Conventions

- **Type hints everywhere.** mypy runs in strict mode; ruff enforces style and docstrings.
- **Google-style docstrings** on public functions.
- **Conventional commits:** `feat:`, `fix:`, `docs:`, `test:`, `chore:`.
- **One phase, one branch, one pull request.** CI must be green before merging.
- **Every change updates tests, docs and `CHANGELOG.md` together.**
- **Cross-platform:** use `pathlib`, no shell scripts in the workflow, LF line endings
  (enforced by `.gitattributes`), every setting in `.env` with a default.

## Adding a dependency

```bash
cd backend
uv add <package>            # runtime
uv add --group dev <pkg>    # dev only
```

Commit both `pyproject.toml` and `uv.lock`, then rebuild the image with `task dev`.

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request:

- lint and strict type-check;
- unit tests on Ubuntu, Windows and macOS;
- integration tests against a real Postgres 16 service, after seeding it;
- a Docker build of the backend image.
