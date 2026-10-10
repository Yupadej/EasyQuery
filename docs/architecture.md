# Architecture

## Components

```mermaid
flowchart LR
    UI["React + Tailwind UI<br/>(Phase 4)"] -->|HTTP JSON| API["FastAPI<br/>backend/app/api"]
    API --> SVC["Services<br/>backend/app/services"]
    SVC --> REG["Connection registry<br/>backend/app/db"]
    SVC --> LLM["LLM provider<br/>Ollama by default"]
    SVC --> VEC["Schema index<br/>fastembed + Chroma (Phase 2)"]
    REG --> DB[("Any SQLAlchemy database<br/>demo: Postgres 16")]
```

| Layer | Folder | Responsibility |
| --- | --- | --- |
| API | `backend/app/api` | Routers only: validate input, call a service, return a schema. |
| Services | `backend/app/services` | Business logic: NL to SQL, retrieval, safety, execution, health. |
| Database | `backend/app/db` | Named connections, introspection, credential encryption. |
| Core | `backend/app/core` | Settings, logging with redaction, error format. |
| Models | `backend/app/models` | Pydantic request and response schemas. |
| Seed | `seed/` | Demo database only. The app never imports it. |

## How a question becomes a query (Phase 2)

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
        D-->>A: rows
        A-->>U: SQL + rows
    else WRITE or unknown
        S-->>A: blocked
        A-->>U: SQL + "needs admin approval" (Phase 6)
    end
```

## Safety layers

Generated SQL passes several independent guards. Any one of them stops a write.

1. **Parser classification** (Phase 2). `sqlglot` parses the SQL in code. Only a single
   `SELECT` statement is classified `READ`. The LLM's opinion is never used.
2. **Enforced LIMIT** (Phase 2). Reads are wrapped so at most `QUERY_ROW_LIMIT` rows
   come back.
3. **Read-only sessions** (Phase 1). Every Postgres connection the app opens sets
   `default_transaction_read_only=on` and `statement_timeout`.
4. **Read-only role** (Phase 1). The database account has only `SELECT` privileges, so
   even a read-write transaction cannot change data.

## Health checks

- `GET /api/health`: liveness. The process is up.
- `GET /api/health/ready`: readiness. Checks every registered database with `SELECT 1`
  and checks that the LLM is reachable with its model downloaded. Returns 503 with the
  failing component if anything is down. Connection details never appear in responses.

## Errors

Every error response has the same shape:

```json
{"error": {"code": "not_found", "message": "Unknown database connection: sales"}}
```

Unexpected exceptions return `internal_error` with a generic message; details go to the
server log, with credentials redacted.
