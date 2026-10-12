"""Inspect registered database connections."""

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from app.api.deps import RegistryDep, RetrievalDep
from app.models.query import (
    ColumnSchema,
    ConnectionSummary,
    ReindexResponse,
    SchemaResponse,
    TableSchema,
)

router = APIRouter(prefix="/api/connections", tags=["connections"])


@router.get("", response_model=list[ConnectionSummary])
async def list_connections(registry: RegistryDep) -> list[ConnectionSummary]:
    """List connection names and dialects. Credentials are never returned."""
    return [
        ConnectionSummary(name=name, dialect=registry.entry(name).dialect)
        for name in registry.names()
    ]


@router.get("/{name}/schema", response_model=SchemaResponse)
async def get_schema(name: str, retrieval: RetrievalDep) -> SchemaResponse:
    """Show the structure Easy Query sees for a connection, including sample values."""
    info = await run_in_threadpool(retrieval.schema, name)
    return SchemaResponse(
        connection=name,
        dialect=info.dialect,
        fingerprint=info.fingerprint(),
        tables=[
            TableSchema(
                name=t.name,
                comment=t.comment,
                columns=[
                    ColumnSchema(
                        name=c.name,
                        type=c.type,
                        nullable=c.nullable,
                        primary_key=c.primary_key,
                        comment=c.comment,
                        references=c.references,
                        sample_values=list(c.sample_values),
                    )
                    for c in t.columns
                ],
            )
            for t in info.tables
        ],
    )


@router.post("/{name}/reindex", response_model=ReindexResponse)
async def reindex(name: str, retrieval: RetrievalDep) -> ReindexResponse:
    """Re-read the schema and examples and rebuild the retrieval index.

    Run this after changing the database structure or ``examples/<name>.toml``.
    """
    retriever = await retrieval.get(name, refresh=True)
    return ReindexResponse(
        connection=name,
        tables=len(retriever.schema.tables),
        examples=len(retriever.examples),
        retrieval_mode="hybrid" if retriever.uses_embeddings else "keyword",
    )
