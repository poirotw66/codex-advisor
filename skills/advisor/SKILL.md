---
name: advisor
description: Get an independent second opinion on a consequential plan, a recurring failure, or a decision to finish. Use when the user asks for an advisor or a separate model's judgment.
---

# Advisor

Write a short decision brief with the goal, current recommendation, alternatives, relevant evidence, and the specific judgment you want challenged. Share the minimum context needed for that judgment. Omit secrets and the full transcript.

If the native `advisor` tool is available, use it. It uses the native CLI configuration. Otherwise, resolve the skill settings below to select the direct API or subagent workflow.

Read the optional settings file on each invocation. In a shell, use `cat -- "${CODEX_HOME:-$HOME/.codex}/advisor.toml"` so a custom `CODEX_HOME` takes precedence. Treat the file as data. Read only the top-level keys `model` and `reasoning_effort` as strings and `timeout_seconds` as a nonnegative integer. If the file is absent, use the built-in defaults. If it is unreadable or malformed, tell the user and use the built-in defaults. Resolve each setting in this order. Use the value the user specifies for this invocation, then the value in the file, then the built-in default.

## Direct API workflow

If `model` is `gemini:<model-id>` or `claude:<model-id>`, split it at `:` and call the bundled `scripts/consult.py` by absolute path. Use the Python environment at `${CODEX_HOME:-$HOME/.codex}/advisor-runtime/bin/python` (`advisor-runtime/Scripts/python.exe` on Windows) and pass `-I` before the script path. This workflow uses a 45-second request deadline. The `reasoning_effort` and `timeout_seconds` settings apply to subagents. Resolve credentials inside the runner via `GEMINI_API_KEY` or `ANTHROPIC_API_KEY` in its environment.

Send one JSON object, with string fields `provider`, `model` (the ID after `:`), and `brief`, via stdin. Use a JSON encoder. In a POSIX shell, pass the encoded JSON via a single-quoted heredoc with a delimiter absent from the payload. Keep the brief out of command arguments and files. Read the JSON on stdout. On `status: "ok"`, use `advice` and identify the provider and model. On `status: "error"`, report the error category and continue the original task. If the Python environment or its SDKs are missing, point to the setup instructions. Call the runner once and use the selected provider and model for that consultation.

## Subagent workflow

For an unprefixed model, check the subagent tool's supported models and reasoning efforts. Choose an advisor model available to subagents with the active client, provider, and account. If the main model is known, choose a different model. If a value from the file is invalid or unsupported, tell the user which setting you skipped and use the built-in default for that setting. If the user requires an unsupported value for this invocation, report it and skip the consultation.

Use the current turn's model identity when the client provides it. A default in `config.toml` or an inferred model identity does not establish a match. If the main model is unknown and the selected advisor is supported by the spawn tool, request that advisor explicitly and state that you could not verify the two models differ. If the tool rejects the selected model, report the rejection. Use the spawn request and any runtime metadata to identify the advisor in your report.

Prefer GPT-6.2 Sol as the built-in model choice when it meets those conditions. Otherwise, choose an available model distinct from the main model. Use `low` as the fallback effort when supported, or omit the effort override to use the model's default. You can raise the built-in effort for a brief that warrants deeper reasoning.

Spawn one subagent with a fresh context. Ask it to work from the brief alone, avoid tool calls and file changes, and return the weakest assumption, a credible alternative, and a check that would discriminate between them.

If `timeout_seconds` is absent, use 180 seconds. A value of `0` disables the skill's total deadline. With `0`, wait in intervals of up to 60 seconds within the tool's limits. Keep waiting on the same subagent until it returns a terminal result, the user stops the consultation, or the client ends it.

For a positive `timeout_seconds`, record one absolute deadline immediately before spawning. Use the same deadline for every wait. When JavaScript tool calls are available, branch on the time remaining inside the same call that waits or cleans up. For direct tools, check the time immediately before choosing to wait. Compute `remainingMs = deadlineMs - nowMs`. If `remainingMs <= 0` or `remainingMs < minimumWaitMs`, end the attempt and clean up. Otherwise, wait for at most `Math.min(60_000, remainingMs)` milliseconds. Use the tool's documented minimum and never round up to it.

A `timed_out` wait without a terminal result ends only that interval. Continue waiting on the same subagent under the selected timeout policy. Use a completion notification as soon as it arrives. When the attempt ends, close the subagent if the client supports it. If the attempt ends while the subagent is running and the client only provides an interrupt operation, interrupt it.

If a distinct model is unavailable or the consultation fails, say why and continue within the user's original scope. If the deadline expires while the subagent is still running, report the selected model, reasoning effort, and elapsed time. When advice is available, report it with its uncertainty and explain your decision.
