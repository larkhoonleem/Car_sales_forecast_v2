"""The single place V2 calls a language model: Claude through the Anthropic Python SDK.

Every LLM use in the app goes through one of three functions:
  json_call(system, user, name, schema)  structured output: the reply is JSON that matches `schema`
                                         (output_config.format = json_schema), returned as a dict
  text_call(system, messages)            plain text reply
  stream_text(system, messages)          the reply as text chunks (the persona's streamed answer)

Settings (.env): ANTHROPIC_API_KEY, ANTHROPIC_MODEL (default claude-opus-5-5), ANTHROPIC_EFFORT (optional:
low | medium | high | xhigh | max; empty keeps the model's default, which is medium on Claude Opus 5.5).
Requests use streaming (no HTTP timeouts on long outputs) and the server-side refusal fallback
(`fallbacks: "default"`, beta server-side-fallback-2026-07-01): when the model declines, the API re-runs the same
request on a fallback model inside the same call. A request that is still refused raises LLMRefusal.
"""

from __future__ import annotations

import asyncio
import json
import random
from typing import Any, AsyncIterator

import anthropic
import httpx2
from anthropic import AsyncAnthropic

from app.config import get_settings

FALLBACK_BETA = "server-side-fallback-2026-07-01"
JSON_MAX_TOKENS = 32000
TEXT_MAX_TOKENS = 32000
MAX_CONCURRENT = 8      # requests in flight per event loop
TRANSIENT_TRIES = 4     # a stream cut mid-way is not retried by the SDK, so it is retried here
TRANSIENT = (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError, httpx2.TransportError)
_semaphores: dict[int, asyncio.Semaphore] = {}


def _gate() -> asyncio.Semaphore:
    """One semaphore per running event loop (callers use asyncio.run, so loops come and go)."""
    loop = asyncio.get_running_loop()
    if id(loop) not in _semaphores:
        _semaphores.clear()
        _semaphores[id(loop)] = asyncio.Semaphore(MAX_CONCURRENT)
    return _semaphores[id(loop)]


async def _final(params: dict[str, Any]) -> Any:
    """One streamed request to its final message, with backoff on transient failures."""
    for attempt in range(TRANSIENT_TRIES):
        try:
            async with _gate():
                async with _client() as client:
                    async with client.beta.messages.stream(**params) as stream:
                        return await stream.get_final_message()
        except TRANSIENT:
            if attempt == TRANSIENT_TRIES - 1:
                raise
            await asyncio.sleep(2 ** attempt * 2 + random.uniform(0, 1))
    raise RuntimeError("unreachable")


class LLMRefusal(ValueError):
    """The model (and its fallback) declined the request."""


def is_configured() -> bool:
    return bool(get_settings().anthropic_api_key)


def model_name() -> str:
    return get_settings().anthropic_model


def _client() -> AsyncAnthropic:
    return AsyncAnthropic(api_key=get_settings().anthropic_api_key)


def _common(system: str, messages: list[dict], max_tokens: int) -> dict[str, Any]:
    params: dict[str, Any] = {"model": model_name(), "max_tokens": max_tokens, "system": system, "messages": messages,
                              "betas": [FALLBACK_BETA], "fallbacks": "default"}
    effort = get_settings().anthropic_effort
    if effort:
        params["output_config"] = {"effort": effort}
    return params


def _text(message: Any) -> str:
    if message.stop_reason == "refusal":
        details = getattr(message, "stop_details", None)
        raise LLMRefusal(f"model refused ({getattr(details, 'category', None)}): {getattr(details, 'explanation', '')}")
    return "".join(b.text for b in message.content if b.type == "text")


async def json_call(system: str, user: str, name: str, schema: dict[str, Any], max_tokens: int = JSON_MAX_TOKENS) -> dict[str, Any]:
    """Structured call: the reply must match `schema`. Retries up to 3 times on unparsable or truncated output."""
    last: Exception | None = None
    for _ in range(3):
        params = _common(system, [{"role": "user", "content": user}], max_tokens)
        params["output_config"] = {**params.get("output_config", {}), "format": {"type": "json_schema", "schema": schema}}
        message = await _final(params)
        try:
            if message.stop_reason == "max_tokens":
                raise json.JSONDecodeError("reply cut at max_tokens", "", 0)
            return json.loads(_text(message))
        except json.JSONDecodeError as exc:
            last = exc
    raise ValueError(f"{name}: no valid JSON after 3 attempts") from last


async def text_call(system: str, messages: list[dict], max_tokens: int = TEXT_MAX_TOKENS) -> str:
    return _text(await _final(_common(system, messages, max_tokens)))


async def stream_text(system: str, messages: list[dict], max_tokens: int = TEXT_MAX_TOKENS) -> AsyncIterator[str]:
    async with _gate(), _client() as client:
        async with client.beta.messages.stream(**_common(system, messages, max_tokens)) as stream:
            async for chunk in stream.text_stream:
                yield chunk
            _text(await stream.get_final_message())  # raises if the whole chain refused
