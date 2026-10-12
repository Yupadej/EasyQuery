"""Ask a question in plain English."""

from fastapi import APIRouter

from app.api.deps import LLMDep, RegistryDep, RetrievalDep, SettingsDep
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
) -> QueryResponse:
    """Turn a question into SQL. Reads run immediately; writes are returned, not run.

    The response always includes the SQL. Check ``status``: ``ok`` means ``rows`` holds
    the answer; ``needs_approval`` means the SQL would change data and was not run.
    """
    service = QueryService(settings, registry, retrieval, llm)
    return await service.ask(request.question, request.connection, debug=request.debug)
