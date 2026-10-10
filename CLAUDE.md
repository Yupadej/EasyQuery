# Easy Query

Natural language to SQL platform. Users pick a database, ask a question in plain
English, and see the generated SQL plus results. Reads run immediately. Writes are
blocked (v1) or require admin approval (Phase 6). Must work with any SQLAlchemy
database or uploaded file; the clothing store DB is only a demo.

## Stack

- Backend: Python 3.12, FastAPI, SQLAlchemy 2, Pydantic v2, uv
- Frontend: React 18, TypeScript, Vite, Tailwind, TanStack Query
- LLM: provider interface, default Ollama (qwen2.5-coder:3b, local, no key); Anthropic (prompt caching) and OpenAI-compatible providers optional via .env
- RAG: fastembed embeddings, Chroma vector store
- SQL safety: sqlglot
- Uploads: DuckDB, one file per user
- Demo DB: Postgres 16
- Infra: Docker Compose, devcontainer, Taskfile (go-task), GitHub Actions
- Docs: MkDocs Material

## Layout

backend/app/
api/ FastAPI routers only, no business logic
services/ nl2sql, retrieval, safety, executor, onboarding
db/ connection registry, introspection, crypto
core/ config (pydantic-settings), logging, errors
models/ Pydantic schemas
backend/tests/ unit/, integration/, evals/
frontend/src/ components/, hooks/, api/, pages/, lib/
seed/ mock DB schema and deterministic seed (Python, not bash)
docs/ MkDocs site (see Documentation)

## Non-negotiable rules

1. Never execute SQL unless safety.classify() returns READ. Classification is done
   by sqlglot in code, never by the LLM.
2. Reads execute with a read-only role, a statement timeout (default 10s) and an
   enforced LIMIT (default 500). One statement per request.
3. Credentials are encrypted at rest and never returned to the client or logged.
4. Nothing is hardcoded to the demo schema.
5. Cross-platform: no bash in the workflow, pathlib for paths, LF endings,
   multi-arch images, every config value in .env with a default.
6. Every feature updates docs, CHANGELOG.md and tests in the same commit.

## Conventions

- Type hints everywhere; ruff + mypy clean; eslint + prettier + tsc clean
- Google-style docstrings; TSDoc on exported TS functions
- Conventional commits (feat:, fix:, docs:, test:, chore:)
- One phase = one branch = one PR, CI green before merge

## Commands

- task dev start everything with Docker
- task test backend + frontend tests
- task lint all linters and type checks
- task seed reseed the demo database
- task evals run the NL to SQL accuracy suite
- task docs serve docs locally

## Phase plan

0 Spec 1 Scaffold + portability + mock DB 2 NL to SQL + RAG + safety
3 Onboarding 4 Frontend 5 Hardening, evals, docs, CI 6 Writes + approval
