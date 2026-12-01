import asyncio
import json
import unittest
from unittest.mock import patch

import httpx2
from consult import AdvisorError, consult, run_with_deadline

BRIEF = "Check whether this migration can be rolled back."
ADVICE = "Restore a migrated copy and compare record counts."
API_KEY = "test-key"


class AdvisorApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_sends_only_brief_and_system_instruction(self) -> None:
        def respond(request: httpx2.Request) -> httpx2.Response:
            self.assertEqual(request.url.host, "generativelanguage.googleapis.com")
            self.assertTrue(
                request.url.path.endswith("/models/example:generateContent")
            )
            self.assertEqual(request.headers["x-goog-api-key"], API_KEY)
            body = json.loads(request.content)
            self.assertEqual(
                body["contents"], [{"parts": [{"text": BRIEF}], "role": "user"}]
            )
            self.assertIn("systemInstruction", body)
            self.assertNotIn("tools", body)
            return httpx2.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": ADVICE}], "role": "model"}}
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 37,
                        "candidatesTokenCount": 12,
                        "thoughtsTokenCount": 21,
                    },
                },
            )

        with patch.object(
            httpx2, "AsyncHTTPTransport", return_value=httpx2.MockTransport(respond)
        ):
            advice, usage = await consult("gemini", "example", BRIEF, API_KEY)
        self.assertEqual(advice, ADVICE)
        self.assertEqual(usage["input_tokens"], 37)
        self.assertEqual(usage["output_tokens"], 12)
        self.assertEqual(usage["reasoning_tokens"], 21)

    async def test_claude_sends_only_brief_and_system_instruction(self) -> None:
        def respond(request: httpx2.Request) -> httpx2.Response:
            self.assertEqual(str(request.url), "https://api.anthropic.com/v1/messages")
            self.assertEqual(request.headers["authorization"], f"Bearer {API_KEY}")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "example")
            self.assertEqual(body["messages"], [{"role": "user", "content": BRIEF}])
            self.assertIn("system", body)
            self.assertNotIn("tools", body)
            return httpx2.Response(
                200,
                json={
                    "id": "msg_example",
                    "model": "example",
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "text", "text": ADVICE}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 37, "output_tokens": 12},
                },
            )

        with patch.object(
            httpx2, "AsyncHTTPTransport", return_value=httpx2.MockTransport(respond)
        ):
            advice, usage = await consult("claude", "example", BRIEF, API_KEY)
        self.assertEqual(advice, ADVICE)
        self.assertEqual(usage["input_tokens"], 37)
        self.assertEqual(usage["output_tokens"], 12)

    async def test_provider_errors_are_sanitized_and_not_retried(self) -> None:
        for provider in ("gemini", "claude"):
            with self.subTest(provider=provider):
                requests = 0

                def respond(_: httpx2.Request) -> httpx2.Response:
                    nonlocal requests
                    requests += 1
                    return httpx2.Response(429, json={"error": {"message": API_KEY}})

                with (
                    patch.object(
                        httpx2,
                        "AsyncHTTPTransport",
                        return_value=httpx2.MockTransport(respond),
                    ),
                    self.assertRaisesRegex(AdvisorError, "^rate_limit$"),
                ):
                    await consult(provider, "example", BRIEF, API_KEY)
                self.assertEqual(requests, 1)

    async def test_deadline_cancels_consultation(self) -> None:
        async def pending(*_: str) -> None:
            await asyncio.Future()

        with (
            patch("consult.TIMEOUT_SECONDS", 0),
            patch("consult.consult", side_effect=pending),
            self.assertRaises(TimeoutError),
        ):
            await run_with_deadline("gemini", "example", BRIEF, API_KEY)
