"""Add, test, inspect and remove database connections."""

from fastapi import APIRouter, Response, status
from starlette.concurrency import run_in_threadpool

from app.api.deps import OnboardingDep, RegistryDep, RetrievalDep, UserDep
from app.models.onboarding import ConnectionInfo, ConnectionInput, ConnectionTestResult
from app.models.query import ColumnSchema, ReindexResponse, SchemaResponse, TableSchema

router = APIRouter(prefix="/api/connections", tags=["connections"])


@router.get("", response_model=list[ConnectionInfo])
async def list_connections(onboarding: OnboardingDep, user: UserDep) -> list[ConnectionInfo]:
    """List the connections you can query. Passwords and usernames are never returned."""
    return await run_in_threadpool(onboarding.list_connections, user)


@router.post("", response_model=ConnectionInfo, status_code=status.HTTP_201_CREATED)
async def add_connection(
    data: ConnectionInput,
    onboarding: OnboardingDep,
    retrieval: RetrievalDep,
    user: UserDep,
) -> ConnectionInfo:
    """Test a database connection and save it (credentials are encrypted at rest).

    Give either a full ``url`` or ``dialect`` + ``host`` + ``port`` + ``database`` +
    ``username`` + ``password``. The response lists warnings, for example when the
    account could change data.
    """
    info = await run_in_threadpool(onboarding.add, user, data)
    retrieval.forget(info.name)
    return info


@router.post("/test", response_model=ConnectionTestResult)
async def test_new_connection(
    data: ConnectionInput, onboarding: OnboardingDep
) -> ConnectionTestResult:
    """Try connection details without saving anything."""
    url = onboarding.build_url(data)
    return await run_in_threadpool(onboarding.test, url)


@router.post("/{name}/test", response_model=ConnectionTestResult)
async def test_connection(
    name: str, onboarding: OnboardingDep, user: UserDep
) -> ConnectionTestResult:
    """Check that a registered connection still works."""
    return await run_in_threadpool(onboarding.retest, user, name)


@router.delete("/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_connection(
    name: str, onboarding: OnboardingDep, retrieval: RetrievalDep, user: UserDep
) -> Response:
    """Remove a saved connection and its index. The demo and uploads cannot be removed."""
    await run_in_threadpool(onboarding.remove, user, name)
    retrieval.forget(name)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{name}/schema", response_model=SchemaResponse)
async def get_schema(
    name: str, retrieval: RetrievalDep, registry: RegistryDep, user: UserDep
) -> SchemaResponse:
    """Show the structure Easy Query sees for a connection, including sample values."""
    registry.entry_for(name, user)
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
async def reindex(
    name: str, retrieval: RetrievalDep, registry: RegistryDep, user: UserDep
) -> ReindexResponse:
    """Re-read the schema and examples and rebuild the retrieval index.

    Run this after changing the database structure or ``examples/<name>.toml``.
    """
    registry.entry_for(name, user)
    retriever = await retrieval.get(name, refresh=True)
    return ReindexResponse(
        connection=name,
        tables=len(retriever.schema.tables),
        examples=len(retriever.examples),
        retrieval_mode="hybrid" if retriever.uses_embeddings else "keyword",
    )
