# Failure map: the model (provider)

**What it does.** Every turn sends the conversation to the configured provider
(Anthropic, an OpenAI-compatible endpoint, OpenCode Go) and gets text and tool calls
back. A failed call is retried; transient errors (timeouts, 429, 5xx, a dropped
connection) wait and try again, others stop at once.

**Where the state lives.** `config.json` (`providers`, `agents.defaults.model`);
the API key is there too and never appears in the logs (it is masked as
`REDACTED`). In this process, the last failed calls (after their retries) are in
`debug action=report`.

**Names in the logs.** `jenny.providers.base`, `jenny.providers.factory`,
`jenny.providers.opencode_router`, `jenny.agent.runner`.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| "Error calling LLM" in chat | `LLM request failed after N attempts, giving up` | The provider did not answer N times | The provider is down or unreachable; try again later |
| Slow, then an answer | `LLM transient error (attempt i/n), retrying in Ns` | Overload, rate limit, a dropped connection | Nothing to do; it recovered |
| Stops at once with 401/403 | the error text in `errors` | Wrong or expired key, no credit | Check the key and the credit on the provider's site |
| 400 with a parameter name | `retrying without images`, or a refused parameter | The model does not take images or a parameter | Jenny already retried without it; pick another model if it repeats |
| Answer cut short | `finish_reason` `length` near the turn | Output token limit | Ask for a shorter answer or raise the limit |
| Stream stalled | `LLM stream stalled after content was emitted` | The connection hung mid-answer | It retried; a repeat means a poor connection |
| Everything fails, no network | `connection` errors, `ConnectError` | Phone offline or a private DNS/VPN in the way | Check the connection |

The report's `model` line is a fault only while the **last** call failed in the past
hour; older failures followed by working calls are only something to look at.
