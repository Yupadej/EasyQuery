# Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 0 | Spec (`CLAUDE.md`) | Done |
| 1 | Scaffold, portability, demo database | Done |
| 2 | NL to SQL: schema introspection, retrieval (fastembed + Chroma), LLM providers (Ollama, Anthropic, OpenAI-compatible), sqlglot safety, read execution | Done |
| 3 | Onboarding: add your own databases and upload files (DuckDB), encrypted credentials | Done |
| 4 | Frontend: React, TypeScript, Vite, Tailwind, TanStack Query | Next |
| 5 | Hardening, eval suite, docs polish, CI expansion | Planned |
| 6 | Logins, writes with admin approval | Planned |

## How Phase 2 helps small local models

The default model (`qwen2.5-coder:3b`) is small, so retrieval keeps prompts short and
precise:

- only the few tables a question needs are sent, plus the tables required to join them;
- literal values in the question are matched to real column values, so filters use the
  exact spelling stored in the database;
- the closest example question and SQL pairs are included;
- on a database error the model gets one chance to fix its query;
- `task evals` measures accuracy so prompt changes are measured, not guessed.
