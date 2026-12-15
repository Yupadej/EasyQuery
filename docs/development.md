# Development

## Project layout

```text
EasyQuery/
├── backend/
│   ├── app/
│   │   ├── api/         FastAPI routers only
│   │   ├── core/        settings, logging, errors
│   │   ├── db/          registry, introspection, encryption, saved connections
│   │   ├── models/      Pydantic schemas
│   │   ├── services/    retrieval, LLM, safety, execution, onboarding, uploads
│   │   ├── cli.py       `python -m app.cli ask ...`
│   │   └── main.py      app factory
│   ├── tests/
│   │   ├── unit/        no database or LLM needed
│   │   ├── integration/ need a seeded demo database
│   │   └── evals/       NL to SQL accuracy with the real LLM
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── uv.lock
├── examples/            question and SQL pairs per connection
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
| `task ask -- "..."` | Ask a question from the terminal. `--connection <name>` picks the database; `--debug` prints the prompt. |
| `task index` | Rebuild the retrieval index after changing the schema or examples. Add `-- --connection <name>` for a connection other than the demo. |
| `task connections` | List the connections you can query. |
| `task secret-key` | Print a new `SECRET_KEY` for `.env`. |
| `task evals` | Score NL to SQL accuracy with the configured model. |
| `task lint` | ruff lint, ruff format check, mypy (strict). |
| `task format` | Auto-format and auto-fix. |
| `task docs` | Serve these docs at <http://localhost:8001>. |
| `task down` / `task reset` | Stop containers / also delete the demo database (your connections and uploads are kept). |

## Running the backend without Docker

Useful for debugging in an IDE. Requires [uv](https://docs.astral.sh/uv/).

```bash
docker compose up -d db                     # Postgres still runs in Docker
uv run --project backend python -m seed     # from the repo root
cd backend
uv sync
uv run uvicorn app.main:app --reload        # http://localhost:8000
uv run python -m app.cli ask "How many brands are there?"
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

## Testing without a model

Unit tests never call a real LLM: `tests/conftest.py` has a `ScriptedLLM` that replies
with pre-written SQL, and a small SQLite "library" database that proves nothing depends
on the demo schema. Each test gets its own temporary `DATA_DIR`, so saved connections,
uploads and keys never leak between tests. Integration tests run the pipeline against the seeded Postgres with
the scripted model. Only `task evals` uses the real model.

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
