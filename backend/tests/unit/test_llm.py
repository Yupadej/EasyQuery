import json

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError
from app.services.llm import (
    AnthropicProvider,
    LLMConfigError,
    OllamaProvider,
    OpenAICompatProvider,
    build_provider,
)


def recording_transport(
    reply: dict[str, object], status: int = 200
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=reply)

    return httpx.MockTransport(handler), seen


@pytest.mark.anyio
async def test_ollama_request_and_reply(settings: Settings) -> None:
    transport, seen = recording_transport(
        {"message": {"content": "SELECT 1"}, "prompt_eval_count": 10, "eval_count": 3}
    )
    async with httpx.AsyncClient(transport=transport) as client:
        completion = await OllamaProvider(settings, client).complete("sys", "user")
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/api/chat"
    assert body["model"] == "qwen2.5-coder:3b"
    assert body["stream"] is False
    assert body["options"]["temperature"] == 0
    assert body["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "user"},
    ]
    assert completion.text == "SELECT 1"
    assert (completion.input_tokens, completion.output_tokens) == (10, 3)


@pytest.mark.anyio
async def test_anthropic_uses_prompt_caching_and_headers(settings: Settings) -> None:
    configured = settings.model_copy(update={"anthropic_api_key": SecretStr("sk-test")})
    transport, seen = recording_transport(
        {
            "content": [{"type": "text", "text": "SELECT 2"}],
            "model": "claude-x",
            "usage": {"input_tokens": 5, "output_tokens": 2},
        }
    )
    async with httpx.AsyncClient(transport=transport) as client:
        completion = await AnthropicProvider(configured, client).complete("sys", "user")
    request = seen[0]
    body = json.loads(request.content)
    assert request.url.path == "/v1/messages"
    assert request.headers["x-api-key"] == "sk-test"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert completion.text == "SELECT 2"


@pytest.mark.anyio
async def test_openai_compatible(settings: Settings) -> None:
    configured = settings.model_copy(update={"openai_compat_model": "some-model"})
    transport, seen = recording_transport(
        {"choices": [{"message": {"content": "SELECT 3"}}], "usage": {"prompt_tokens": 1}}
    )
    async with httpx.AsyncClient(transport=transport) as client:
        completion = await OpenAICompatProvider(configured, client).complete("sys", "user")
    assert seen[0].url.path == "/v1/chat/completions"
    assert "authorization" not in seen[0].headers  # no key configured
    assert completion.text == "SELECT 3"


@pytest.mark.anyio
async def test_http_errors_become_service_unavailable(settings: Settings) -> None:
    transport, _ = recording_transport({"error": "model not found"}, status=404)
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(ServiceUnavailableError, match="HTTP 404"):
            await OllamaProvider(settings, client).complete("s", "u")


@pytest.mark.anyio
async def test_unreachable_provider(settings: Settings) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
        with pytest.raises(ServiceUnavailableError, match="not reachable"):
            await OllamaProvider(settings, client).complete("s", "u")


def test_missing_configuration_is_reported(settings: Settings) -> None:
    client = httpx.AsyncClient()
    with pytest.raises(LLMConfigError, match="ANTHROPIC_API_KEY"):
        build_provider(settings.model_copy(update={"llm_provider": "anthropic"}), client)
    with pytest.raises(LLMConfigError, match="OPENAI_COMPAT_MODEL"):
        build_provider(settings.model_copy(update={"llm_provider": "openai_compat"}), client)
    assert build_provider(settings, client).name == "ollama / qwen2.5-coder:3b"
