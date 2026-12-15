# Easy Query

Easy Query lets people ask a database questions in plain English. It turns the question
into SQL, shows the SQL, runs it, and shows the result.

> "How many Calvin Klein t-shirts were sold on November 28, 2025?"

```sql
SELECT SUM(oi.quantity)
FROM order_items oi
JOIN orders o ON o.id = oi.order_id
JOIN product_variants v ON v.id = oi.variant_id
JOIN products p ON p.id = v.product_id
JOIN brands b ON b.id = p.brand_id
JOIN categories c ON c.id = p.category_id
WHERE b.name = 'Calvin Klein' AND c.name = 'T-Shirts'
  AND o.status <> 'cancelled' AND o.order_date::date = '2025-11-28';
```

| sum |
| --- |
| 12  |

## Principles

- **Reads run immediately. Writes never run without approval.** Whether a statement is a
  read is decided by a SQL parser in code, never by the LLM.
- **Defence in depth.** Generated SQL runs as a read-only database role, in read-only
  sessions, with a statement timeout and a row limit.
- **Your own data.** Add Postgres, MySQL, MariaDB, SQLite or DuckDB databases, or upload
  CSV, Excel, Parquet and JSON files. Passwords are encrypted at rest and never shown
  again. The clothing store is only a demo; nothing in the app is tied to its schema.
- **Runs anywhere, free by default.** The default LLM is a local Ollama model, so there is
  no API key to buy. Windows, macOS and Linux are all first-class.

## Where to go next

- [Getting started](getting-started.md): run it on your machine in about ten minutes.
- [Asking questions](asking-questions.md): the command line, the API and better answers.
- [Connecting your data](connecting-data.md): add your databases or upload files.
- [Demo database](demo-database.md): what is in the clothing store and what to ask it.
- [Architecture](architecture.md): how a question becomes a safe query.
- [Roadmap](roadmap.md): what exists today and what comes next.
