# Connecting your data

Easy Query starts with the demo clothing store. You can add your own databases and upload
files; each becomes a connection you can ask questions about.

| Connection | Where it comes from |
| --- | --- |
| `demo` | The demo database, configured in `.env`. |
| `uploads` | Your uploaded CSV, Excel, Parquet and JSON files, one table per file. |
| Your own names | Databases you add, and SQLite or DuckDB files you upload. |

Ask a question about any of them by naming the connection:

```bash
task ask -- --connection sales "Top 5 customers by revenue this year"
```

or in the API: `{"question": "...", "connection": "sales"}`.

## Add a database

Supported out of the box: **PostgreSQL**, **MySQL**, **MariaDB**, **SQLite** and
**DuckDB**. Other databases work when their SQLAlchemy driver is installed (see below).

### 1. Create a read-only account (recommended)

Easy Query never runs writes, but a read-only account means even a bug could not change
your data. For example, in Postgres:

```sql
CREATE ROLE easyquery_ro LOGIN PASSWORD 'choose-a-password';
GRANT CONNECT ON DATABASE sales TO easyquery_ro;
GRANT USAGE ON SCHEMA public TO easyquery_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO easyquery_ro;
```

In MySQL or MariaDB:

```sql
CREATE USER 'easyquery_ro'@'%' IDENTIFIED BY 'choose-a-password';
GRANT SELECT ON sales.* TO 'easyquery_ro'@'%';
```

### 2. Test, then add

Open <http://localhost:8000/docs>, use **POST /api/connections/test** to check the
details, then **POST /api/connections** to save them:

```json
{
  "name": "sales",
  "description": "Production sales database (read replica)",
  "dialect": "postgresql",
  "host": "host.docker.internal",
  "port": 5432,
  "database": "sales",
  "username": "easyquery_ro",
  "password": "choose-a-password"
}
```

Or give a single URL instead of the fields:

```json
{"name": "sales", "url": "postgresql://easyquery_ro:choose-a-password@host.docker.internal:5432/sales"}
```

!!! tip "Databases on your own computer"
    Easy Query runs inside Docker, where `localhost` means the container itself. To reach a
    database running on your computer, use `host.docker.internal` as the host.

The response says how many tables were found and whether the account can change data:

| `write_access` | Meaning |
| --- | --- |
| `none` | The account is read-only. |
| `possible` | The account can change data. It is accepted with a warning; use a read-only account if you can. |
| `unknown` | Easy Query could not check (databases other than Postgres and MySQL). |

### Manage connections

| Endpoint | Purpose |
| --- | --- |
| `GET /api/connections` | Everything you can query. Never shows passwords or usernames. |
| `POST /api/connections/{name}/test` | Check that a connection still works. |
| `GET /api/connections/{name}/schema` | Tables, columns, comments and sample values. |
| `POST /api/connections/{name}/reindex` | Rebuild retrieval after the schema or examples change. |
| `DELETE /api/connections/{name}` | Remove a saved connection. |

Add example questions for a connection in `examples/<name>.toml` (same format as
`examples/demo.toml`) and run `task index -- --connection <name>` to use them.

## Upload files

**POST /api/uploads** accepts one file at a time:

| File | Becomes |
| --- | --- |
| `.csv`, `.tsv`, `.txt` | A table. UTF-8 or Latin-1 (Excel on Windows) both work. |
| `.xlsx` | A table from the first sheet. |
| `.parquet` | A table. |
| `.json`, `.jsonl`, `.ndjson` | A table (an array of objects, or one object per line). |
| `.db`, `.sqlite`, `.sqlite3`, `.duckdb` | A connection of its own, named after the file. |

The table name comes from the file name (`Sales 2025.csv` becomes `sales_2025`); column
names are tidied the same way (`Amount (USD)` becomes `amount_usd`). Set `table_name` to
choose a name and `replace=true` to overwrite an existing table.

=== "Windows (PowerShell)"

    ```powershell
    curl.exe -F "file=@C:\Users\me\Downloads\Sales 2025.csv" http://localhost:8000/api/uploads
    ```

=== "macOS / Linux"

    ```bash
    curl -F "file=@$HOME/Downloads/Sales 2025.csv" http://localhost:8000/api/uploads
    ```

Then ask with `"connection": "uploads"`. `GET /api/uploads` lists your tables and
`DELETE /api/uploads/{table}` removes one. Files larger than `UPLOAD_MAX_MB` (default
100) are rejected.

## How your credentials are protected

- **Encrypted at rest.** The connection URL, including the password, is encrypted with
  Fernet (AES plus an integrity check) before it is saved in `data/easyquery.db`.
- **Never returned or logged.** The API shows the host and database name only; logs mask
  passwords.
- **Read-only sessions.** Postgres and MySQL sessions start read-only, SQLite and DuckDB
  files are opened read-only, and every query is checked by the SQL parser first.
- **Your connections are yours.** Each connection has an owner. Today there is one local
  user; when logins arrive, other users will not see your connections or uploads.

### The encryption key

The key comes from `SECRET_KEY` in `.env`. If that is empty, Easy Query creates one at
`data/secret.key` on first start. Either way:

- **Back it up.** Without it, saved connections cannot be decrypted and must be added
  again. (Nothing else is lost.)
- To set your own: `task secret-key` prints a new key; put it in `.env` as
  `SECRET_KEY=...` **before** adding connections.

## Other databases

Any database with a SQLAlchemy driver can be added with a `url`, once its driver is in
the backend image. For example, for SQL Server add `pyodbc` (plus Microsoft's ODBC driver
in the Dockerfile), for Oracle add `oracledb`:

```bash
cd backend
uv add oracledb
```

Then rebuild with `task dev`. Write-access checking reports `unknown` for these.
