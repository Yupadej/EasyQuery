# Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 0 | Spec (`CLAUDE.md`) | Done |
| 1 | Scaffold, portability, demo database | Done |
| 2 | NL to SQL: schema introspection, retrieval (fastembed + Chroma), LLM providers (Ollama, Anthropic, OpenAI-compatible), sqlglot safety, read execution | Next |
| 3 | Onboarding: add your own databases and upload files (DuckDB), encrypted credentials | Planned |
| 4 | Frontend: React, TypeScript, Vite, Tailwind, TanStack Query | Planned |
| 5 | Hardening, eval suite, docs polish, CI expansion | Planned |
| 6 | Writes with admin approval | Planned |

## Phase 2 notes for small local models

The default model (`qwen2.5-coder:3b`) is small, so Phase 2 leans on retrieval to keep
prompts short and precise:

- send only the few tables a question needs, with their column descriptions;
- include real column values (for example the brand names) so filters match exactly;
- include the closest example question and SQL pairs;
- on a database error, send the error back once for a corrected query;
- track accuracy with the eval suite so prompt changes are measured, not guessed.
