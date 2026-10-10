# Easy Query

Ask a database questions in plain English. Easy Query turns the question into SQL, shows
you the SQL, runs it, and shows you the result. Reads run immediately; anything that
would change data is blocked until an admin approves it.

> **Status:** Phase 1 of 6. The backend scaffold, Docker setup and demo database are in
> place. Natural language to SQL arrives in Phase 2. See the [roadmap](docs/roadmap.md).

## Highlights

- **Safe by construction.** A SQL parser, not the LLM, decides what is a read. Queries run
  as a read-only database role with a timeout and a row limit.
- **Free and local by default.** Uses a local [Ollama](https://ollama.com) model, so no API
  key is needed. Anthropic and OpenAI-compatible providers are optional.
- **Works with any database.** Ships with a realistic clothing-store demo in Postgres, but
  nothing is tied to it.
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
```

Then open <http://localhost:8000/api/health/ready>. Both `database:demo` and `llm` should
say `ok`. The full walkthrough, including Windows commands and troubleshooting, is in
[Getting started](docs/getting-started.md).

## Documentation

| Page | Contents |
| --- | --- |
| [Getting started](docs/getting-started.md) | Install, run, verify, troubleshoot |
| [Configuration](docs/configuration.md) | Every environment variable and its default |
| [Demo database](docs/demo-database.md) | Schema, data, example questions with answers |
| [Architecture](docs/architecture.md) | Components, request flow, safety layers |
| [Development](docs/development.md) | Layout, commands, conventions, CI |
| [Roadmap](docs/roadmap.md) | Phases and what comes next |

Browse them as a site with `task docs` (<http://localhost:8001>).

## Tech stack

FastAPI, SQLAlchemy 2, Pydantic v2 and uv on Python 3.12; Postgres 16; Ollama;
Docker Compose, Task and GitHub Actions; MkDocs Material. The React + Tailwind frontend
arrives in Phase 4.

## Contributing

See [Development](docs/development.md). In short: conventional commits, one branch per
phase, and every change updates tests, docs and [CHANGELOG.md](CHANGELOG.md).
