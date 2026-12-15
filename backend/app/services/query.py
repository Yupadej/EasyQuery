"""The question-to-answer pipeline.

question -> retrieval -> prompt -> LLM -> extract SQL -> classify (sqlglot)
  READ   -> enforce LIMIT -> execute (read-only) -> rows
  WRITE  -> stop: needs admin approval (Phase 6)
  UNSAFE -> stop (after a repair attempt)
A database error or an unsafe reply is sent back to the LLM for one corrected attempt
(``LLM_MAX_REPAIR_ATTEMPTS``).
"""

import asyncio
import logging
import time

from sqlglot import exp
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.db.introspection import SchemaInfo, introspect
from app.db.registry import ConnectionRegistry
from app.models.query import (
    Attempt,
    ContextSummary,
    DebugInfo,
    QueryResponse,
    Timings,
)
from app.services.embeddings import Embedder, load_embedder
from app.services.examples import load_examples
from app.services.executor import QueryExecutionError, execute_read
from app.services.llm import LLMProvider
from app.services.nl2sql import build_prompt, build_repair_prompt, extract_sql
from app.services.retrieval import RetrievedContext, SchemaRetriever
from app.services.safety import StatementKind, classify, enforce_limit, render, sqlglot_dialect
from app.services.vectorstore import VectorStore

logger = logging.getLogger(__name__)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


class RetrievalService:
    """Builds and caches one :class:`SchemaRetriever` per connection."""

    def __init__(self, settings: Settings, registry: ConnectionRegistry) -> None:
        """Nothing is loaded until the first question."""
        self._settings = settings
        self._registry = registry
        self._retrievers: dict[str, SchemaRetriever] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._embedder: Embedder | None = None
        self._store: VectorStore | None = None
        self._backends_loaded = False

    def _load_backends(self) -> None:
        if self._backends_loaded:
            return
        s = self._settings
        self._embedder = load_embedder(s.embedding_model, s.embedding_cache_dir)
        if self._embedder is not None:
            try:
                self._store = VectorStore(s.vector_store_dir)
            except Exception as exc:  # noqa: BLE001 - fall back to keyword retrieval
                logger.warning("Vector store unavailable (%s); keyword retrieval only.", exc)
                self._store = None
        self._backends_loaded = True

    def schema(self, connection: str) -> SchemaInfo:
        """Introspect a connection now (not cached)."""
        s = self._settings
        return introspect(
            self._registry.engine(connection),
            sample_values=s.schema_sample_values,
            max_distinct_values=s.schema_max_distinct_values,
        )

    def _build(self, connection: str) -> SchemaRetriever:
        self._load_backends()
        s = self._settings
        retriever = SchemaRetriever(
            connection,
            self.schema(connection),
            load_examples(s.examples_dir, connection),
            embedder=self._embedder,
            store=self._store,
            top_tables=s.retrieval_top_tables,
            top_examples=s.retrieval_top_examples,
        )
        retriever.build_index()
        return retriever

    def forget(self, connection: str) -> None:
        """Drop a connection's cached retriever and vector index (it rebuilds on next use).

        Called when a connection is removed or its tables change (for example after an
        upload).
        """
        self._retrievers.pop(connection, None)
        if self._store is not None:
            self._store.drop(connection)

    async def get(self, connection: str, *, refresh: bool = False) -> SchemaRetriever:
        """Return the connection's retriever, building it on first use or on refresh."""
        self._registry.entry(connection)  # raises NotFoundError for unknown names
        lock = self._locks.setdefault(connection, asyncio.Lock())
        async with lock:
            if refresh or connection not in self._retrievers:
                if refresh and self._embedder is None:
                    self._backends_loaded = False  # try loading the embedding model again
                self._retrievers[connection] = await run_in_threadpool(self._build, connection)
            return self._retrievers[connection]


def _explain(statement: exp.Expr, tables: tuple[str, ...]) -> str:
    parts = []
    if tables:
        listed = ", ".join(tables[:-1]) + (f" and {tables[-1]}" if len(tables) > 1 else tables[0])
        parts.append(f"Reads {listed}")
    aggregates = sorted({type(n).__name__.upper() for n in statement.find_all(exp.AggFunc)})
    if aggregates:
        parts.append(f"computes {', '.join(aggregates)}")
    if statement.args.get("group"):
        parts.append("grouped")
    if statement.args.get("order"):
        parts.append("sorted")
    return (", ".join(parts) + ".") if parts else "Read-only query."


class QueryService:
    """Answers questions. One instance per request is fine; state lives in RetrievalService."""

    def __init__(
        self,
        settings: Settings,
        registry: ConnectionRegistry,
        retrieval: RetrievalService,
        llm: LLMProvider,
    ) -> None:
        """Wire the pipeline together."""
        self._settings = settings
        self._registry = registry
        self._retrieval = retrieval
        self._llm = llm

    async def ask(self, question: str, connection: str, *, debug: bool = False) -> QueryResponse:
        """Turn a question into SQL and, if it is a read, run it."""
        started = time.perf_counter()
        timings = Timings()
        engine = self._registry.engine(connection)
        dialect = engine.dialect.name
        sg_dialect = sqlglot_dialect(dialect)

        t = time.perf_counter()
        retriever = await self._retrieval.get(connection)
        context: RetrievedContext = await run_in_threadpool(retriever.retrieve, question)
        timings.retrieval_ms = _ms(t)

        original = build_prompt(question, context, dialect=dialect)
        prompt = original
        attempts: list[Attempt] = []
        raw: list[str] = []
        response = QueryResponse(
            status="error",
            question=question,
            connection=connection,
            model=self._llm.name,
            context=ContextSummary(
                tables=context.table_names(),
                value_hints=[
                    f"{h.table}.{h.column} = '{h.value.replace(chr(39), chr(39) * 2)}'"
                    for h in context.value_hints
                ],
                examples=[e.question for e in context.examples],
                retrieval_mode="hybrid" if retriever.uses_embeddings else "keyword",
            ),
        )

        for attempt_no in range(self._settings.llm_max_repair_attempts + 1):
            can_retry = attempt_no < self._settings.llm_max_repair_attempts
            t = time.perf_counter()
            completion = await self._llm.complete(prompt.system, prompt.user)
            timings.generation_ms += _ms(t)
            raw.append(completion.text)
            sql = extract_sql(completion.text)
            verdict = classify(sql, sg_dialect)
            shown = render(verdict.statement, sg_dialect) if verdict.statement is not None else sql
            response.sql = shown

            if verdict.kind is StatementKind.WRITE:
                attempts.append(Attempt(sql=shown, outcome="needs_approval", detail=verdict.reason))
                response.status = "needs_approval"
                response.message = (
                    f"{verdict.reason} Changes need admin approval, so nothing was run."
                )
                break

            if verdict.kind is StatementKind.UNSAFE or verdict.statement is None:
                attempts.append(Attempt(sql=sql, outcome="rejected", detail=verdict.reason))
                response.status = "rejected"
                response.message = f"The generated SQL was not run: {verdict.reason}"
                if can_retry:
                    prompt = build_repair_prompt(original, sql, f"Not allowed: {verdict.reason}")
                    continue
                break

            limited = enforce_limit(verdict.statement, self._settings.query_row_limit)
            executed_sql = render(limited, sg_dialect)
            t = time.perf_counter()
            try:
                result = await run_in_threadpool(
                    execute_read, engine, executed_sql, row_limit=self._settings.query_row_limit
                )
            except QueryExecutionError as exc:
                timings.execution_ms += _ms(t)
                attempts.append(Attempt(sql=shown, outcome="database_error", detail=exc.message))
                response.status = "error"
                response.executed_sql = executed_sql
                response.message = f"The database rejected the query: {exc.message}"
                if can_retry:
                    prompt = build_repair_prompt(original, sql, exc.message)
                    continue
                break
            timings.execution_ms += _ms(t)
            attempts.append(Attempt(sql=shown, outcome="ok"))
            response.status = "ok"
            response.message = None
            response.executed_sql = executed_sql
            response.explanation = _explain(verdict.statement, verdict.tables)
            response.columns = result.columns
            response.rows = result.rows
            response.row_count = result.row_count
            response.truncated = result.truncated
            break

        timings.total_ms = _ms(started)
        response.timings = timings
        response.attempts = attempts
        if debug:
            response.debug = DebugInfo(
                system_prompt=original.system, user_prompt=original.user, raw_responses=raw
            )
        logger.info(
            "query connection=%s status=%s attempts=%d total_ms=%s",
            connection,
            response.status,
            len(attempts),
            timings.total_ms,
        )
        return response
