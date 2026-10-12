"""Schemas for asking questions and inspecting connections."""

from typing import Any, Literal

from pydantic import BaseModel, Field

QueryStatus = Literal["ok", "needs_approval", "rejected", "error"]
AttemptOutcome = Literal["ok", "database_error", "rejected", "needs_approval"]


class QueryRequest(BaseModel):
    """A question about one database."""

    question: str = Field(
        min_length=3,
        max_length=1000,
        examples=["How many Calvin Klein t-shirts were sold on November 28, 2025?"],
    )
    connection: str = Field(default="demo", description="Name of a registered connection.")
    debug: bool = Field(default=False, description="Include the full prompt and raw model replies.")


class Attempt(BaseModel):
    """One round trip to the LLM and, for reads, to the database."""

    sql: str
    outcome: AttemptOutcome
    detail: str | None = None


class Timings(BaseModel):
    """Milliseconds spent in each stage."""

    retrieval_ms: float = 0
    generation_ms: float = 0
    execution_ms: float = 0
    total_ms: float = 0


class ContextSummary(BaseModel):
    """What retrieval gave the model, for transparency."""

    tables: list[str]
    value_hints: list[str]
    examples: list[str]
    retrieval_mode: Literal["hybrid", "keyword"]


class DebugInfo(BaseModel):
    """Full prompt and raw replies, returned only when ``debug`` is true."""

    system_prompt: str
    user_prompt: str
    raw_responses: list[str]


class QueryResponse(BaseModel):
    """The SQL Easy Query wrote and, for reads, the result.

    * ``ok``: a read ran; ``rows`` holds the result.
    * ``needs_approval``: the SQL would change data. Nothing ran (approval is Phase 6).
    * ``rejected``: the SQL was unsafe or unparseable after all retries. Nothing ran.
    * ``error``: the database rejected the SQL after all retries.
    """

    status: QueryStatus
    question: str
    connection: str
    sql: str | None = Field(default=None, description="SQL as written by the model, tidied.")
    executed_sql: str | None = Field(default=None, description="SQL actually run, with LIMIT.")
    explanation: str | None = None
    message: str | None = Field(default=None, description="Why nothing ran, if so.")
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    row_count: int = 0
    truncated: bool = Field(
        default=False, description="The row limit was reached; there may be more rows."
    )
    model: str
    attempts: list[Attempt] = Field(default_factory=list)
    timings: Timings = Field(default_factory=Timings)
    context: ContextSummary | None = None
    debug: DebugInfo | None = None


class ConnectionSummary(BaseModel):
    """A registered database connection (never includes credentials)."""

    name: str
    dialect: str


class ColumnSchema(BaseModel):
    """One column as Easy Query sees it."""

    name: str
    type: str
    nullable: bool
    primary_key: bool
    comment: str | None
    references: str | None
    sample_values: list[str]


class TableSchema(BaseModel):
    """One table as Easy Query sees it."""

    name: str
    comment: str | None
    columns: list[ColumnSchema]


class SchemaResponse(BaseModel):
    """Introspected structure of a connection."""

    connection: str
    dialect: str
    fingerprint: str
    tables: list[TableSchema]


class ReindexResponse(BaseModel):
    """Result of rebuilding a connection's retrieval index."""

    connection: str
    tables: int
    examples: int
    retrieval_mode: Literal["hybrid", "keyword"]
