"""Ask a question in plain English."""

from fastapi import APIRouter

from app.api.deps import LLMDep, RegistryDep, RetrievalDep, SettingsDep, UserDep
from app.models.query import QueryRequest, QueryResponse
from app.services.query import QueryService

router = APIRouter(prefix="/api", tags=["query"])


@router.post("/query", response_model=QueryResponse)
async def ask(
    request: QueryRequest,
    settings: SettingsDep,
    registry: RegistryDep,
    retrieval: RetrievalDep,
    llm: LLMDep,
    user: UserDep,
) -> QueryResponse:
    """Turn a question into SQL. Reads run immediately; writes are returned, not run.

    The response always includes the SQL. Check ``status``: ``ok`` means ``rows`` holds
    the answer; ``needs_approval`` means the SQL would change data and was not run.
    """
    registry.entry_for(request.connection, user)  # 404 for unknown or someone else's
    service = QueryService(settings, registry, retrieval, llm)
    return await service.ask(request.question, request.connection, debug=request.debug)
