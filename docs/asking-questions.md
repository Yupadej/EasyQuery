# Asking questions

Easy Query turns a question in plain English into SQL, checks the SQL, runs it if it only
reads data, and returns both the SQL and the result.

Every question goes to one connection:

| Connection | What it is |
| --- | --- |
| `demo` | The built-in clothing store. Used when you do not name a connection. |
| `uploads` | Tables made from files you uploaded (CSV, Excel, Parquet, JSON). |
| any saved name | A database you added, such as `sales`. |

`task connections` lists the ones you can use. [Connecting your data](connecting-data.md)
explains how to add databases and upload files.

## From the command line

With `task dev` running:

```bash
task ask -- "How many Calvin Klein t-shirts were sold on November 28, 2025?"
```

```text
Status: ok   Model: ollama / qwen2.5-coder:3b
Tables: brands, categories, products, order_items, product_variants, orders  (hybrid)
Value:  brands.name = 'Calvin Klein'
Value:  categories.name = 'T-Shirts'

SQL:
SELECT
  SUM(oi.quantity) AS units_sold
FROM order_items AS oi
JOIN orders AS o
  ON o.id = oi.order_id
...

units_sold
----------
12

1 row(s). Reads brands, categories, order_items, orders, product_variants and products, computes SUM.
```

Add `--connection` to ask something other than the demo:

```bash
task ask -- --connection uploads "What is the total amount by region?"
task ask -- --connection sales "Top 5 customers by revenue this year"
```

Add `--debug` to also print the exact prompt the model saw and its raw reply:

```bash
task ask -- --debug "Which 5 brands sold the most in 2025?"
```

!!! note "First question is slow"
    The first question downloads the embedding model (about 70 MB) and builds the
    retrieval index. Both are kept in a Docker volume, so later questions start fast.

## From the API

Open <http://localhost:8000/docs>, expand **POST /api/query**, choose **Try it out** and
send:

```json
{"question": "How many orders were cancelled in 2025?", "connection": "demo"}
```

`connection` is optional and defaults to `demo`. Use `"uploads"` for your uploaded files
or the name of a database you added.

Or from a terminal:

=== "Windows (PowerShell)"

    ```powershell
    $body = @{ question = "How many orders were cancelled in 2025?" } | ConvertTo-Json
    Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/query `
      -ContentType "application/json" -Body $body
    ```

=== "macOS / Linux"

    ```bash
    curl -s http://localhost:8000/api/query \
      -H "Content-Type: application/json" \
      -d '{"question": "How many orders were cancelled in 2025?"}'
    ```

### The response

| Field | Meaning |
| --- | --- |
| `status` | `ok`, `needs_approval`, `rejected` or `error` (see below). |
| `sql` | The SQL the model wrote, tidied. Always present when the model replied. |
| `executed_sql` | What actually ran, including the enforced `LIMIT`. |
| `columns`, `rows` | The result. Numbers stay numbers; dates are ISO strings. |
| `truncated` | The row limit (`QUERY_ROW_LIMIT`, default 500) was reached; there may be more. |
| `explanation` | Plain summary: which tables were read and which calculations were made. |
| `context` | What retrieval gave the model: tables, matched values, examples. |
| `attempts` | Each try, with the database error or rejection reason if it failed. |
| `timings` | Milliseconds for retrieval, the model and the database. |
| `debug` | Prompt and raw replies, only when the request has `"debug": true`. |

### Statuses

| Status | What happened |
| --- | --- |
| `ok` | The SQL was a read. It ran and `rows` holds the answer. |
| `needs_approval` | The SQL would change data (for example `DELETE`). **Nothing ran.** Admin approval arrives in Phase 6. |
| `rejected` | The SQL was unsafe or unparseable (several statements, `pg_sleep`, `SELECT INTO`...), even after a retry. Nothing ran. |
| `error` | The database rejected the SQL, even after the model tried to fix it. `message` has the database's reason. |

## Other endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/connections` | Every connection you can query, with its type and location. Never credentials. |
| `GET /api/connections/{name}/schema` | The tables, columns, comments and sample values Easy Query sees. |
| `POST /api/connections/{name}/reindex` | Re-read the schema and examples and rebuild the index. Same as `task index`. |

Adding, testing and removing databases, and uploading files, are covered in
[Connecting your data](connecting-data.md).

## Getting better answers

Small local models make mistakes. In rough order of impact:

1. **Add examples.** Put question and SQL pairs for your common questions in
   `examples/<connection>.toml` (see `examples/demo.toml`), then run `task index`. The
   closest examples are shown to the model for every question.
2. **Describe your schema.** Table and column comments (`COMMENT ON COLUMN ...`) are shown
   to the model. A comment like *"Units sold means SUM(quantity)"* fixes a whole class of
   mistakes.
3. **Use a bigger model.** `ollama pull qwen2.5-coder:7b` and set
   `OLLAMA_MODEL=qwen2.5-coder:7b`, or switch to a hosted model (below).
4. **Measure.** `task evals` asks a fixed set of questions with known answers and prints
   a score, so you can tell whether a change helped.

## Switching the LLM

Set these in `.env`, then restart with `task dev`:

=== "Claude"

    ```ini
    LLM_PROVIDER=anthropic
    ANTHROPIC_API_KEY=sk-ant-...
    ANTHROPIC_MODEL=claude-sonnet-5-5
    ```

=== "OpenAI-compatible"

    ```ini
    LLM_PROVIDER=openai_compat
    OPENAI_COMPAT_BASE_URL=https://api.openai.com/v1
    OPENAI_COMPAT_API_KEY=sk-...
    OPENAI_COMPAT_MODEL=gpt-4o-mini
    ```

    Works with any endpoint that speaks the OpenAI chat completions format, including
    Groq, LM Studio and vLLM.

!!! warning "Privacy with hosted models"
    The prompt contains your question, the relevant table definitions, column comments and
    the distinct values of short text columns (for example brand names). It never contains
    query results. Columns whose names look personal (email, phone, names, addresses,
    passwords) are never sampled. Set `SCHEMA_SAMPLE_VALUES=false` to send no values at all.
