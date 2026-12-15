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
| `QUERY_ROW_LIMIT` | `500` | Maximum rows returned per query. Added to every query as `LIMIT`. |

### LLM

| Variable | Default | Description |
| --- | --- | --- |
| `LLM_PROVIDER` | `ollama` | `ollama`, `anthropic` or `openai_compat`. |
| `LLM_TEMPERATURE` | `0` | Sampling temperature. 0 is the most deterministic. |
| `LLM_TIMEOUT_SECONDS` | `120` | How long to wait for the model. Local models on CPU can be slow. |
| `LLM_MAX_REPAIR_ATTEMPTS` | `1` | Times a failing or rejected query is sent back to the model to fix (0 to 3). |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama API when running outside Docker. |
| `OLLAMA_DOCKER_BASE_URL` | `http://host.docker.internal:11434` | Ollama API as seen from inside Docker. |
| `OLLAMA_MODEL` | `qwen2.5-coder:3b` | Model name exactly as shown by `ollama list`. |
| `OLLAMA_NUM_CTX` | `8192` | Context window in tokens. |
| `ANTHROPIC_API_KEY` | empty | Required when `LLM_PROVIDER=anthropic`. Never logged or returned. |
| `ANTHROPIC_MODEL` | `claude-sonnet-5-5` | Claude model. |
| `ANTHROPIC_BASE_URL` | `https://api.anthropic.com` | API base URL. |
| `OPENAI_COMPAT_BASE_URL` | `https://api.openai.com/v1` | Any OpenAI-compatible endpoint. |
| `OPENAI_COMPAT_API_KEY` | empty | Sent as a Bearer token when set. |
| `OPENAI_COMPAT_MODEL` | empty | Required when `LLM_PROVIDER=openai_compat`. |

### Your connections and uploads

| Variable | Default | Description |
| --- | --- | --- |
| `SECRET_KEY` | empty | Encrypts saved connection passwords. Empty means a key is generated in `data/secret.key`. Set it before adding connections; `task secret-key` prints one. |
| `LOCAL_USER` | `local` | Owner of connections and uploads until logins exist. |
| `UPLOAD_MAX_MB` | `100` | Largest file accepted by `POST /api/uploads`. |

See [Connecting your data](connecting-data.md) for how the key is used and why to back it up.

### Retrieval

| Variable | Default | Description |
| --- | --- | --- |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | fastembed model, downloaded once (about 70 MB). Empty means keyword-only retrieval. |
| `DATA_DIR` | `data` | Model download and vector index. Relative paths are inside the repo. |
| `EXAMPLES_DIR` | `examples` | Folder of `<connection>.toml` example files. |
| `RETRIEVAL_TOP_TABLES` | `4` | Tables chosen by relevance; join tables are added on top. |
| `RETRIEVAL_TOP_EXAMPLES` | `3` | Example question and SQL pairs shown to the model. |
| `SCHEMA_SAMPLE_VALUES` | `true` | Show the model distinct values of short text columns. Personal-looking columns are always skipped. |
| `SCHEMA_MAX_DISTINCT_VALUES` | `50` | Only columns with at most this many distinct values are sampled. |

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
and outside Docker. `DATA_DIR` is a Docker volume, so the embedding model, the index,
saved connections, uploads and the generated encryption key all survive rebuilds and
`task reset`.
