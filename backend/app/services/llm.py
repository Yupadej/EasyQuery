"""LLM providers behind one small interface.

* ``ollama`` (default): local model through Ollama's ``/api/chat``. Free, no key.
* ``anthropic``: Claude through the Messages API, with prompt caching on the system prompt.
* ``openai_compat``: any OpenAI-compatible ``/chat/completions`` endpoint
  (OpenAI, Groq, LM Studio, vLLM, ...).

Providers only turn a system prompt plus a user message into text. Prompting and SQL
extraction live in :mod:`app.services.nl2sql`.
"""

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import Settings
from app.core.errors import AppError, ServiceUnavailableError

ANTHROPIC_VERSION = "2023-06-01"


class LLMConfigError(AppError):
    """The selected provider is missing required settings."""

    status_code = 500
    code = "llm_not_configured"


@dataclass(frozen=True)
class Completion:
    """Model output plus token usage when the provider reports it."""

    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None


class LLMProvider(Protocol):
    """Anything that can answer a prompt."""

    @property
    def name(self) -> str:
        """Short label, for example ``ollama / qwen2.5-coder:3b``."""
        ...

    async def complete(self, system: str, user: str) -> Completion:
        """Return the model's reply to one system prompt and one user message."""
        ...


async def _post_json(
    client: httpx.AsyncClient,
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None,
    timeout: float,
    provider: str,
) -> dict[str, Any]:
    try:
        response = await client.post(url, json=payload, headers=headers, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise ServiceUnavailableError(f"{provider} did not answer within {timeout:.0f}s.") from exc
    except httpx.HTTPError as exc:
        raise ServiceUnavailableError(
            f"{provider} is not reachable ({type(exc).__name__})."
        ) from exc
    if response.status_code >= 400:
        detail = response.text[:300].replace("\n", " ")
        raise ServiceUnavailableError(f"{provider} returned HTTP {response.status_code}: {detail}")
    try:
        data: dict[str, Any] = response.json()
    except ValueError as exc:
        raise ServiceUnavailableError(f"{provider} returned invalid JSON.") from exc
    return data


class OllamaProvider:
    """Local models through Ollama."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Create the provider. No network call happens here."""
        self._settings = settings
        self._client = client

    @property
    def name(self) -> str:
        """Provider and model."""
        return f"ollama / {self._settings.ollama_model}"

    async def complete(self, system: str, user: str) -> Completion:
        """Call ``POST /api/chat`` without streaming."""
        s = self._settings
        data = await _post_json(
            self._client,
            f"{s.ollama_base_url.rstrip('/')}/api/chat",
            {
                "model": s.ollama_model,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "options": {"temperature": s.llm_temperature, "num_ctx": s.ollama_num_ctx},
            },
            headers=None,
            timeout=s.llm_timeout_seconds,
            provider="Ollama",
        )
        return Completion(
            text=str(data.get("message", {}).get("content", "")),
            model=s.ollama_model,
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
        )


class AnthropicProvider:
    """Claude through the Anthropic Messages API."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Create the provider.

        Raises:
            LLMConfigError: If ``ANTHROPIC_API_KEY`` is empty.
        """
        if not settings.anthropic_api_key.get_secret_value():
            raise LLMConfigError("LLM_PROVIDER is 'anthropic' but ANTHROPIC_API_KEY is not set.")
        self._settings = settings
        self._client = client

    @property
    def name(self) -> str:
        """Provider and model."""
        return f"anthropic / {self._settings.anthropic_model}"

    async def complete(self, system: str, user: str) -> Completion:
        """Call ``POST /v1/messages``. The system prompt is marked for prompt caching."""
        s = self._settings
        data = await _post_json(
            self._client,
            f"{s.anthropic_base_url.rstrip('/')}/v1/messages",
            {
                "model": s.anthropic_model,
                "max_tokens": 1024,
                "temperature": s.llm_temperature,
                "system": [
                    {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
                ],
                "messages": [{"role": "user", "content": user}],
            },
            headers={
                "x-api-key": s.anthropic_api_key.get_secret_value(),
                "anthropic-version": ANTHROPIC_VERSION,
            },
            timeout=s.llm_timeout_seconds,
            provider="Anthropic",
        )
        text = "".join(
            block.get("text", "")
            for block in data.get("content", [])
            if block.get("type") == "text"
        )
        usage = data.get("usage", {})
        return Completion(
            text=text,
            model=str(data.get("model", s.anthropic_model)),
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
        )


class OpenAICompatProvider:
    """Any OpenAI-compatible chat completions endpoint."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Create the provider.

        Raises:
            LLMConfigError: If ``OPENAI_COMPAT_MODEL`` is empty.
        """
        if not settings.openai_compat_model:
            raise LLMConfigError(
                "LLM_PROVIDER is 'openai_compat' but OPENAI_COMPAT_MODEL is not set."
            )
        self._settings = settings
        self._client = client

    @property
    def name(self) -> str:
        """Provider and model."""
        return f"openai_compat / {self._settings.openai_compat_model}"

    async def complete(self, system: str, user: str) -> Completion:
        """Call ``POST {base}/chat/completions``."""
        s = self._settings
        key = s.openai_compat_api_key.get_secret_value()
        data = await _post_json(
            self._client,
            f"{s.openai_compat_base_url.rstrip('/')}/chat/completions",
            {
                "model": s.openai_compat_model,
                "temperature": s.llm_temperature,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            headers={"Authorization": f"Bearer {key}"} if key else None,
            timeout=s.llm_timeout_seconds,
            provider="OpenAI-compatible endpoint",
        )
        choices = data.get("choices") or [{}]
        usage = data.get("usage", {})
        return Completion(
            text=str(choices[0].get("message", {}).get("content", "")),
            model=str(data.get("model", s.openai_compat_model)),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )


def build_provider(settings: Settings, client: httpx.AsyncClient) -> LLMProvider:
    """Create the provider selected by ``LLM_PROVIDER``."""
    if settings.llm_provider == "anthropic":
        return AnthropicProvider(settings, client)
    if settings.llm_provider == "openai_compat":
        return OpenAICompatProvider(settings, client)
    return OllamaProvider(settings, client)
