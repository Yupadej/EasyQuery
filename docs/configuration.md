# Configuration

Easy Query reads its settings from environment variables. For convenience it also reads
a `.env` file in the repo root; copy `.env.example` to start. Every setting has a
default, so an empty environment works.

## Settings

### App

| Variable | Default | Description |
| --- | --- | --- |
| `APP_ENV` | `development` | `development`, `test` or `production`. |
| `LOG_LEVEL` | `INFO` | Python log level. Credentials are redacted from logs. |
| `API_PORT` | `8000` | Host port the API is published on. |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated origins allowed to call the API. |

### Demo database

| Variable | Default | Description |
| --- | --- | --- |
| `DEMO_DB_HOST` | `localhost` | Host when running outside Docker. Compose sets `db`. |
| `DEMO_DB_PORT` | `5433` | Host port for Postgres. 5433 avoids clashing with a local Postgres. |
| `DEMO_DB_NAME` | `clothing_store` | Database name. |
| `DEMO_DB_ADMIN_USER` | `easyquery_admin` | Owner account. Used only by the seed command. |
| `DEMO_DB_ADMIN_PASSWORD` | `change-me-admin` | Owner password. Change it if the port is reachable from other machines. |
| `DEMO_DB_READER_USER` | `easyquery_reader` | Read-only account the app uses for every query. |
| `DEMO_DB_READER_PASSWORD` | `change-me-reader` | Reader password. |

!!! note
    Postgres stores the owner password the first time its volume is created. If you
    change `DEMO_DB_ADMIN_PASSWORD` later, run `task reset` (this deletes the demo data)
    and then `task dev` and `task seed`. The reader password is updated by every
    `task seed`.

### Query execution

| Variable | Default | Description |
| --- | --- | --- |
| `QUERY_TIMEOUT_SECONDS` | `10` | Statement timeout for generated SQL. Also set on the reader role. |
| `QUERY_ROW_LIMIT` | `500` | Maximum rows returned per query (enforced from Phase 2). |

### LLM

| Variable | Default | Description |
| --- | --- | --- |
| `LLM_PROVIDER` | `ollama` | LLM backend. `anthropic` and `openai_compat` arrive in Phase 2. |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama API when running outside Docker. |
| `OLLAMA_DOCKER_BASE_URL` | `http://host.docker.internal:11434` | Ollama API as seen from inside Docker. |
| `OLLAMA_MODEL` | `qwen2.5-coder:3b` | Model name exactly as shown by `ollama list`. |

### Seed

| Variable | Default | Description |
| --- | --- | --- |
| `SEED_RANDOM_SEED` | `42` | Same seed, same data, on every machine. |
| `SEED_SCALE` | `1.0` | Multiplier for customers and orders. `0.1` gives a tiny dataset. |

### Docs

| Variable | Default | Description |
| --- | --- | --- |
| `DOCS_PORT` | `8001` | Host port for `task docs`. |

## How Docker changes the defaults

Inside Docker Compose the backend reaches Postgres at `db:5432` and Ollama at
`host.docker.internal:11434`. Compose sets `DEMO_DB_HOST`, `DEMO_DB_PORT` and
`OLLAMA_BASE_URL` for the container automatically, so the same `.env` works both inside
and outside Docker.
