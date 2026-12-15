# Architecture

## Components

```mermaid
flowchart LR
    UI["React + Tailwind UI<br/>(Phase 4)"] -->|HTTP JSON| API["FastAPI<br/>backend/app/api"]
    API --> SVC["Services<br/>backend/app/services"]
    SVC --> REG["Connection registry<br/>backend/app/db"]
    SVC --> LLM["LLM provider<br/>Ollama by default"]
    SVC --> VEC["Schema index<br/>fastembed + Chroma"]
    REG --> DB[("Any SQLAlchemy database<br/>demo: Postgres 16")]
    REG --> UP[("Uploads<br/>DuckDB per user")]
    API --> ONB["Onboarding<br/>connections + uploads"]
    ONB --> STORE[("Saved connections<br/>SQLite, encrypted")]
    ONB --> REG
```

| Layer | Folder | Responsibility |
| --- | --- | --- |
| API | `backend/app/api` | Routers only: validate input, call a service, return a schema. |
| Services | `backend/app/services` | Business logic: NL to SQL, retrieval, safety, execution, health. |
| Database | `backend/app/db` | Connection registry, schema introspection, credential encryption, saved-connection store. |
| Core | `backend/app/core` | Settings, logging with redaction, error format. |
| Models | `backend/app/models` | Pydantic request and response schemas. |
| Examples | `examples/` | Question and SQL pairs per connection (data, not code). |
| Seed | `seed/` | Demo database only. The app never imports it. |

## How a question becomes a query

```mermaid
sequenceDiagram
    participant U as User
    participant A as API
    participant R as Retrieval
    participant L as LLM
    participant S as Safety (sqlglot)
    participant D as Database (read-only role)
    U->>A: "How many Calvin Klein t-shirts sold on 2025-11-28?"
    A->>R: find relevant tables, columns, values, examples
    R-->>A: brands, categories, products, variants, orders, order_items
    A->>L: question + retrieved schema + examples
    L-->>A: SQL
    A->>S: classify(SQL)
    alt READ
        S-->>A: READ, single statement, LIMIT added
        A->>D: execute with timeout
        D-->>A: rows, or an error sent back to the LLM once to fix
        A-->>U: SQL + rows
    else WRITE
        S-->>A: blocked
        A-->>U: SQL + "needs admin approval" (Phase 6)
    else UNSAFE
        S-->>A: rejected, LLM asked once to fix
        A-->>U: SQL + reason
    end
```

### Modules

| Step | Module | What it does |
| --- | --- | --- |
| Introspection | `app/db/introspection.py` | Reads tables, columns, types, keys, foreign keys and comments from any SQLAlchemy database, plus the distinct values of short text columns (never personal-looking ones). |
| Retrieval | `app/services/retrieval.py` | Matches literal values in the question to columns, ranks tables by embedding similarity plus keyword overlap, adds the tables needed to join them along foreign keys, and picks the closest examples. |
| Embeddings | `app/services/embeddings.py`, `vectorstore.py` | fastembed (`bge-small-en-v1.5`, CPU) and a persistent Chroma collection per connection, rebuilt automatically when the schema, examples or model change. Falls back to keyword-only retrieval if the model is unavailable. |
| Prompt | `app/services/nl2sql.py` | Renders the chosen tables as commented `CREATE TABLE` statements with join conditions, matched values and examples; extracts the SQL from the reply. |
| LLM | `app/services/llm.py` | Ollama, Anthropic (with prompt caching) and OpenAI-compatible providers behind one interface. |
| Safety | `app/services/safety.py` | sqlglot classification and the enforced `LIMIT`. |
| Execution | `app/services/executor.py` | Re-checks the classification, runs the read in a rolled-back transaction, converts values to JSON. |
| Pipeline | `app/services/query.py` | Ties the steps together, with one repair attempt. |

### Connections and uploads

| Part | Module | What it does |
| --- | --- | --- |
| Registry | `app/db/registry.py` | Every queryable connection, with its source (`env`, `saved`, `uploads`) and owner. Opens engines lazily and read-only. |
| Encryption | `app/db/crypto.py` | Fernet encryption of connection URLs; key from `SECRET_KEY` or a generated `data/secret.key`. |
| Store | `app/db/store.py` | Saved connections in `data/easyquery.db`, URLs encrypted, one owner per row. |
| Onboarding | `app/services/onboarding.py` | Builds URLs from user input, tests them, detects write access (Postgres, MySQL), saves and registers. File databases must live in `data/files`. |
| Uploads | `app/services/uploads.py` | Loads CSV, TSV, Excel, Parquet and JSON into the user's DuckDB file; registers SQLite and DuckDB files as connections. Writes go through a separate connection; questions always use the read-only one. |
| Services | `app/services/container.py` | Builds all of the above once, for the API and the CLI. |

## Safety layers

Generated SQL passes several independent guards. Any one of them stops a write.

1. **Parser classification.** `sqlglot` parses the SQL in code and walks the whole syntax
   tree. Only a single `SELECT` (or `UNION` of selects) with no writes anywhere (a
   `DELETE` hidden in a CTE counts), no `SELECT INTO`, no `FOR UPDATE` and no dangerous
   functions (`pg_sleep`, `pg_read_file`, `set_config`...) is classified `READ`. The
   LLM's opinion is never used.
2. **Executor re-check.** The executor classifies the SQL again and refuses anything
   that is not `READ`, so no code path can skip step 1.
3. **Enforced LIMIT.** At most `QUERY_ROW_LIMIT` rows come back.
4. **Read-only sessions.** Postgres sessions set `default_transaction_read_only=on` and
   `statement_timeout`; MySQL and MariaDB sessions start with
   `SET SESSION TRANSACTION READ ONLY`; DuckDB files open read-only; SQLite files open
   with `mode=ro` and `query_only`. Each query runs in a transaction that is rolled back.
5. **Read-only account.** The demo's account has only `SELECT` privileges. For your own
   databases, adding a connection checks the account and warns if it could change data.

## Health checks

- `GET /api/health`: liveness. The process is up.
- `GET /api/health/ready`: readiness. Checks the built-in database with `SELECT 1` and
  that the LLM is reachable with its model downloaded. Returns 503 with the failing
  component if anything is down. Your own connections are not part of readiness; test
  them with `POST /api/connections/{name}/test`. Connection details never appear in
  responses.

## Errors

Every error response has the same shape:

```json
{"error": {"code": "not_found", "message": "Unknown database connection: sales"}}
```

Unexpected exceptions return `internal_error` with a generic message; details go to the
server log, with credentials redacted.
