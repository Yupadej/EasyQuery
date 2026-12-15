# Easy Query

Ask a database questions in plain English. Easy Query turns the question into SQL, shows
you the SQL, runs it, and shows you the result. Reads run immediately; anything that
would change data is blocked until an admin approves it.

> **Status:** Phase 3 of 6. Ask questions in plain English about the demo, your own
> databases or uploaded files, through the API or the command line; reads run, writes are
> held for approval. The web UI arrives in Phase 4. See the [roadmap](docs/roadmap.md).

## Highlights

- **Safe by construction.** A SQL parser, not the LLM, decides what is a read. Queries run
  as a read-only database role with a timeout and a row limit.
- **Free and local by default.** Uses a local [Ollama](https://ollama.com) model, so no API
  key is needed. Anthropic and OpenAI-compatible providers are optional.
- **Retrieval for small models.** Only the relevant tables, exact column values and the
  closest example queries go into the prompt, and failed queries get one automatic fix.
- **Bring your own data.** Add Postgres, MySQL, MariaDB, SQLite or DuckDB databases, or
  upload CSV, Excel, Parquet and JSON files. Passwords are encrypted at rest and never
  returned. A realistic clothing-store demo is included.
- **Runs the same everywhere.** Windows, macOS and Linux, on x86 and ARM.

## Quick start

Prerequisites: [Docker](https://www.docker.com/products/docker-desktop/),
[Task](https://taskfile.dev/installation/), [Ollama](https://ollama.com/download) and Git.

```bash
ollama pull qwen2.5-coder:3b
git clone <your-repo-url> EasyQuery
cd EasyQuery
task dev          # terminal 1: builds and starts Postgres + API
task seed         # terminal 2: loads the demo clothing store
task ask -- "How many Calvin Klein t-shirts were sold on November 28, 2025?"
```

You get the SQL the model wrote and the result (the correct answer is 12; small local
models sometimes miss). <http://localhost:8000/docs> has the same as an API,
and <http://localhost:8000/api/health/ready> checks that the database and model are
reachable. The full walkthrough, including Windows commands and troubleshooting, is in
[Getting started](docs/getting-started.md).

## Documentation

| Page | Contents |
| --- | --- |
| [Getting started](docs/getting-started.md) | Install, run, verify, troubleshoot |
| [Asking questions](docs/asking-questions.md) | CLI, API, statuses, better answers, other LLMs |
| [Connecting your data](docs/connecting-data.md) | Add databases, upload files, credential security |
| [Configuration](docs/configuration.md) | Every environment variable and its default |
| [Demo database](docs/demo-database.md) | Schema, data, example questions with answers |
| [Architecture](docs/architecture.md) | Components, request flow, safety layers |
| [Development](docs/development.md) | Layout, commands, conventions, CI |
| [Roadmap](docs/roadmap.md) | Phases and what comes next |

Browse them as a site with `task docs` (<http://localhost:8001>).

## Tech stack

FastAPI, SQLAlchemy 2, Pydantic v2 and uv on Python 3.12; sqlglot; fastembed and Chroma;
DuckDB; cryptography (Fernet); Postgres 16; Ollama; Docker Compose, Task and GitHub Actions; MkDocs Material. The React +
Tailwind frontend arrives in Phase 4.

## Contributing

See [Development](docs/development.md). In short: conventional commits, one branch per
phase, and every change updates tests, docs and [CHANGELOG.md](CHANGELOG.md).
