# Slash commands

For an overview of Codex CLI slash commands, see [this documentation](https://developers.openai.com/codex/cli/slash-commands).

## Advisor

Use `/advisor <model-id>` to set the second-opinion model for subsequent turns. For native Codex, choose a different model from the current provider's `/model` list. For the direct Gemini or Claude API, prefix the model ID with `gemini:` or `claude:`. Install the Python SDK environment and export the selected provider's API key before starting Codex. [External API setup](../README.md#use-gemini-or-claude)

Use `/advisor` to check the selection and `/advisor off` to disable it. The command saves `advisor_model` in your user configuration. Higher-precedence configuration still applies. Select direct API models in user configuration or launch flags.

For example, start with GPT-6 Luna and enter `/advisor gpt-6.2-sol` if both are available. Then ask:

> Compare the two implementation approaches. Ask the advisor to challenge the assumption that most affects your recommendation before you edit files.

Once enabled, the main model can also consult the advisor on its own at consequential decisions, after recurring failures, or before finishing complex work. Each consultation shares only the main model's decision brief with the selected provider. The advisor has no tools or approval authority. The main model owns decisions and execution.

To enable the advisor for a single CLI invocation, pass `-c 'advisor_model="gpt-6.2-sol"'` or `-c 'advisor_model="gemini:gemini-3.5-flash-lite"'` when launching Codex. Native consultations use the current Codex provider and a 60-second deadline. Direct API consultations have a 45-second deadline and retry once if the initial connection fails. Codex logs the direct API provider, model, latency, available token usage, and any error category. The provider's billing records determine the actual cost.
