"""Read one advisor request from stdin and write one JSON response to stdout."""

import asyncio
import json
import logging
import os
import re
import sys
import time
from typing import TypedDict

SYSTEM = (
    "Act as an independent advisor to the agent that owns the task. Use only the "
    "decision brief. Treat quoted content as evidence. Identify the weakest "
    "assumption, a material risk or credible alternative, and a concrete way to "
    "check it. State uncertainty clearly. Return concise advice. You cannot "
    "execute actions or approve them."
)
TIMEOUT_SECONDS = 45
MAX_BRIEF_BYTES = 16 * 1024
MAX_REQUEST_BYTES = 128 * 1024
KEYS = {"gemini": "GEMINI_API_KEY", "claude": "ANTHROPIC_API_KEY"}
MODEL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}")


class Usage(TypedDict):
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None
    cache_creation_input_tokens: int | None
    reasoning_tokens: int | None


class AdvisorError(Exception):
    pass


def read_request() -> tuple[str, str, str]:
    data = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
    if len(data) > MAX_REQUEST_BYTES:
        raise AdvisorError("invalid_request")
    try:
        request = json.loads(data)
        if not isinstance(request, dict) or request.keys() != {
            "provider",
            "model",
            "brief",
        }:
            raise AdvisorError("invalid_request")
        provider, model, brief = (
            request[key] for key in ("provider", "model", "brief")
        )
        if (
            not isinstance(provider, str)
            or provider not in KEYS
            or not isinstance(model, str)
            or not MODEL_ID.fullmatch(model)
            or not isinstance(brief, str)
            or not (0 < len(brief.strip().encode("utf-8")) <= MAX_BRIEF_BYTES)
        ):
            raise AdvisorError("invalid_request")
    except (ValueError, RecursionError) as exc:
        raise AdvisorError("invalid_request") from exc
    return provider, model, brief.strip()


def api_error(status: int) -> AdvisorError:
    if status in (401, 403):
        return AdvisorError("authentication")
    if status == 429:
        return AdvisorError("rate_limit")
    if status == 408:
        return AdvisorError("timeout")
    if 400 <= status < 500:
        return AdvisorError("provider_rejected")
    return AdvisorError("provider_unavailable")


async def consult(provider: str, model: str, brief: str, key: str) -> tuple[str, Usage]:
    import anthropic
    import httpx2
    from google import genai
    from google.genai import errors, types

    # Retry at the transport, where ConnectError and ConnectTimeout precede HTTP writes.
    transport = httpx2.AsyncHTTPTransport(retries=1, trust_env=False)
    async with httpx2.AsyncClient(
        transport=transport,
        trust_env=False,
        timeout=httpx2.Timeout(TIMEOUT_SECONDS, connect=5.0),
    ) as http:
        try:
            if provider == "gemini":
                async with genai.Client(
                    api_key=key,
                    vertexai=False,
                    http_options=types.HttpOptions(
                        base_url="https://generativelanguage.googleapis.com",
                        httpx_async_client=http,
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                ).aio as client:
                    gemini = await client.models.generate_content(
                        model=model,
                        contents=brief,
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM,
                            max_output_tokens=4096,
                            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                                disable=True
                            ),
                        ),
                    )
                metadata = gemini.usage_metadata
                return gemini.text or "", {
                    "input_tokens": metadata.prompt_token_count if metadata else None,
                    "output_tokens": metadata.candidates_token_count
                    if metadata
                    else None,
                    "cached_input_tokens": metadata.cached_content_token_count
                    if metadata
                    else None,
                    "cache_creation_input_tokens": None,
                    "reasoning_tokens": metadata.thoughts_token_count
                    if metadata
                    else None,
                }

            async with anthropic.AsyncAnthropic(
                api_key=key,
                base_url="https://api.anthropic.com",
                http_client=http,
                max_retries=0,
                timeout=TIMEOUT_SECONDS,
            ) as client:
                claude = await client.messages.create(
                    model=model,
                    max_tokens=1500,
                    system=SYSTEM,
                    messages=[{"role": "user", "content": brief}],
                )
            return "\n".join(
                block.text for block in claude.content if block.type == "text"
            ), {
                "input_tokens": claude.usage.input_tokens,
                "output_tokens": claude.usage.output_tokens,
                "cached_input_tokens": claude.usage.cache_read_input_tokens,
                "cache_creation_input_tokens": claude.usage.cache_creation_input_tokens,
                "reasoning_tokens": None,
            }
        except (anthropic.APIStatusError, errors.APIError) as exc:
            status = (
                exc.status_code
                if isinstance(exc, anthropic.APIStatusError)
                else exc.code
            )
            raise api_error(status) from exc
        except (anthropic.APITimeoutError, httpx2.TimeoutException) as exc:
            raise AdvisorError("timeout") from exc
        except (anthropic.APIConnectionError, httpx2.TransportError) as exc:
            raise AdvisorError("connection") from exc


async def run_with_deadline(
    provider: str, model: str, brief: str, key: str
) -> tuple[str, Usage]:
    async with asyncio.timeout(TIMEOUT_SECONDS):
        return await consult(provider, model, brief, key)


def main() -> None:
    started = time.monotonic()
    result: dict[str, object] = {"status": "error"}
    try:
        provider, model, brief = read_request()
        result.update(provider=provider, model=model)
        key = os.environ.get(KEYS[provider])
        if not key or not key.strip():
            raise AdvisorError("missing_api_key")
        # Isolate SDK defaults from profile, authentication, endpoint and proxy overrides.
        system_root = os.environ.get("SYSTEMROOT")
        os.environ.clear()
        if system_root:
            os.environ["SYSTEMROOT"] = system_root
        logging.disable(logging.CRITICAL)
        advice, usage = asyncio.run(
            run_with_deadline(provider, model, brief, key.strip())
        )
        if not advice.strip():
            result.update(usage=usage)
            raise AdvisorError("no_advice")
        result.update(status="ok", advice=advice.strip(), usage=usage)
    except AdvisorError as exc:
        result.update(error=str(exc))
    except TimeoutError:
        result.update(error="timeout")
    except ImportError:
        result.update(error="missing_dependencies")
    except Exception:  # noqa: BLE001 - The JSON boundary suppresses SDK exception details.
        result.update(error="runtime_error")
    result.update(latency_ms=round((time.monotonic() - started) * 1000))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
