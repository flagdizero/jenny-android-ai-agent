---
title: Configuration (config.json)
source: docs/reference/configuration.md
---

# Configuration (config.json)

Every key Jenny reads from `config.json`, with the default value that actually ships in the code and what changing it does.

Most people never need this page: the Settings screen (page reference/settings) covers the common choices, and everything it writes ends up here anyway. Come here for the settings that have no UI — timezone, tool toggles, snapshot retention, model presets — and for exact defaults and ranges.

## Where the file lives

On Android the file is `<data_dir>/workspace/config.json`, inside the app's private storage (`<filesDir>/workspace/`). It is created on first boot with a minimal skeleton — a `gateway.host`, `websocket.enabled: true` and a per-install `websocket.token_issue_secret` — and then filled in by the onboarding wizard.

The in-app file browser **never lists `config.json`**, along with its backup and any quarantined copy (see below) — they carry the same secrets. That is deliberate: the file holds your API keys and the WebUI bootstrap secret. There is no switch to reveal them: the old developer-mode toggle was removed.

Three things to know before you hand-edit it:

- **Changes need an app restart.** The only hot-reload path in the app is the WebUI settings screen, which reloads model and provider on the fly after it writes. Nothing watches `config.json` for external edits.
- **Broken JSON no longer blocks boot.** Jenny keeps the last good copy as `config.json.bak` and refreshes it before every successful save. If the live file cannot be read at startup, the backup is used and promoted; if there is no usable backup either, the unreadable file is set aside as `config.corrupt-<timestamp>.json` and Jenny starts on defaults — which means the API key has to be set up again. Either way the gateway comes online, and Settings shows a notice saying what happened and where the broken file went. Keep your own copy anyway before editing by hand.
- **Prefer Settings when the setting exists there.** The UI validates ranges, serialises concurrent writes, and writes atomically (temp file + rename + fsync), so a save interrupted by the OS killing the app cannot leave a half-written file.

## Key naming

Jenny writes camelCase (`apiKey`, `maxTokens`, `intervalS`), and this page uses camelCase throughout. snake_case is accepted on read (`api_key`, `max_tokens`, `interval_s`), so a hand-written config in either style loads fine — but a save from the UI rewrites the whole file in camelCase. There is one exception: `agents.defaults.idleCompactAfterMinutes` is read under that name and under its legacy name (`sessionTtlMinutes` / `session_ttl_minutes`), but **not** as `idle_compact_after_minutes`, which is silently ignored — a typo-shaped key like any other unknown one.

Two more parsing rules worth knowing:

- **Unknown keys are kept, not applied.** A typo in a key name does not raise, and the setting never applies — but the key survives in the file (a save from the UI no longer erases it) and startup logs a warning listing every key this version does not recognise. If an edit seems to do nothing, check that warning, then the spelling. The same rule is what lets a config written by a newer Jenny survive a downgrade. One limit: unknown keys *inside array items* — an extra field on a single provider entry, say — are not preserved, because merging list items would need a notion of which entry is which.
- **`${VAR_NAME}` in any string value is resolved from the environment at startup**, in memory only. Resolved values are never written back, so editing through the WebUI preserves the placeholder. A referenced variable that is not set aborts startup with `Environment variable 'NAME' referenced in config is not set`. On Android there is no practical way to set environment variables for the app process, so this is a desktop/testing feature — on the phone, secrets live in the file (see Security model (page internals/security-model)).

## providers

The list of LLM endpoints you configured, plus which one is active. There is no built-in provider catalog: Jenny never infers an endpoint from a model name or key prefix.

```json
{
  "providers": {
    "providers": [
      {
        "name": "deepseek",
        "format": "openai_compat",
        "apiKey": "sk-...",
        "apiBase": "https://api.deepseek.com/v1"
      }
    ],
    "default": "deepseek"
  }
}
```

| Key | Type | Default | Effect |
|---|---|---|---|
| `providers.providers[]` | array | `[]` | The configured endpoints. Empty means no agent: the gateway still starts and serves the WebUI, but every turn fails with `No provider configured. Add a provider in Settings or edit workspace/config.json to set providers.providers[0].` |
| `providers.providers[].name` | string | required | Free-form identifier, referenced by `providers.default` and by `modelPresets.<preset>.provider`. |
| `providers.providers[].format` | `"openai_compat"` \| `"anthropic"` | required | Selects the wire format. The only field that decides which client is built. |
| `providers.providers[].apiKey` | string \| null | `null` | Credential, stored in clear text. Local servers that ignore auth still usually want a placeholder such as `"EMPTY"`. |
| `providers.providers[].apiBase` | string \| null | `null` | Full base URL including the version path. When unset: `https://api.openai.com/v1` for `openai_compat`, `https://api.anthropic.com` for `anthropic`. |
| `providers.providers[].caBundle` | string \| null | `null` | Path to a PEM certificate to trust **in addition to** the bundled default roots, for a server whose certificate is signed by your own CA. A relative path is resolved against the workspace. If the file is missing or unreadable the provider refuses to be built — Jenny never falls back to the default bundle silently. Android's own certificate store is not consulted: the Python runtime inside the APK carries its own. |
| `providers.providers[].apiType` | `"auto"` \| `"chat_completions"` \| `"responses"` | `"auto"` | `openai_compat` only, and only against a direct `api.openai.com` base. `auto` uses Chat Completions and probes the Responses API when a reasoning effort is requested or the model is a known OpenAI reasoning model, with a circuit breaker that stops probing after repeated failures. |
| `providers.providers[].extraHeaders` | object \| null | `null` | Headers merged into every request. |
| `providers.providers[].extraBody` | object \| null | `null` | Body fields deep-merged into every request. |
| `providers.providers[].extraQuery` | object \| null | `null` | Query parameters merged into every request. |
| `providers.default` | string \| null | `null` | Name of the active provider. When unset or unmatched, the **first** entry in the list is used. |

The onboarding wizard writes a provider list with just the single provider you enter — it only runs while no provider exists, and it can't be reopened from the interface afterwards. Every base URL saved from the interface (the wizard or **Settings → Who answers**) must be an `http://` or `https://` address; the scheme is stored in lower case, and a `${VAR}` placeholder is kept as it is. Details, error strings, and prompt-caching behavior: Providers and models (page reference/providers).

## agents.defaults

Everything about how the agent talks to the model and manages its own context.

### Model and generation

| Key | Type | Default | Effect |
|---|---|---|---|
| `agents.defaults.model` | string | `""` | Model ID sent to the provider. Empty until onboarding sets it. |
| `agents.defaults.maxTokens` | int | `32000` | Max output tokens per request, the same cap OpenCode uses. On a reasoning model the thinking is charged to this same budget (an OpenAI-compatible endpoint such as DeepSeek has no separate one), which is why the default went from `8192` to `16384` and then to `32000`: a turn that planned at length could exhaust it before emitting any answer. The value actually sent is never more than a quarter of `contextWindowTokens` (at least 4096), so a small local model keeps room for its prompt. A file still holding the old `16384` is moved to `32000` once, by config migration v5. |
| `agents.defaults.temperature` | float \| null | `null` | Sampling temperature; `null` leaves the provider's own default. Ignored on models where the provider rejects it (Anthropic thinking modes force `1.0`; a few Anthropic models omit it entirely). |
| `agents.defaults.reasoningEffort` | string \| null | `"medium"` | `null` lets the model decide, which is no longer the default: left to itself a reasoning model will spend the whole output budget thinking about an open-ended task. Accepted: `low`, `medium`, `high` — plus values the Settings dropdown does not offer: `none` (explicitly disable thinking), `minimal` (and `minimum`, a DashScope alias normalized to `minimal`), and `adaptive` (Anthropic adaptive thinking, which also enables interleaved thinking between tool calls). Of these, only `adaptive` is unreachable from the settings endpoint and must be written here. |
| `agents.defaults.mainReasoningEffort` | string \| null | `"low"` | Reasoning effort for Jenny alone, the main agent; helpers and Dream keep `reasoningEffort`. Low because Jenny delegates: the work that needs thinking goes to a helper, while she picks it and sums up the result, and at `low` she launches the helper about twice as fast. `null` means "same as `reasoningEffort`". It applies only where Jenny can delegate: in core mode (`orchestratorMode` off) and while she drafts a step-by-step plan she uses `reasoningEffort`, and when `reasoningEffort` is `null` she sends no reasoning setting either. A model preset (page reference/configuration#modelpresets) applies to Jenny too while it is active: its own `reasoningEffort` if it sets one, and a preset whose `reasoningEffort` is `null` turns Jenny's off as well. **Settings → Workshop → Engine**; it applies from the next message. |
| `agents.defaults.moderatorModel` | string | `""` | The model of the moderator, the check that looks once at an action that can't be undone before it runs (see Security model (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once)). Empty means the chat's model; a cheaper one of the same provider is enough, since it answers one line. |
| `agents.defaults.contextWindowTokens` | int | `131072` | Context budget used for prompt building and consolidation decisions. The default was `65536` until config version 4, which moves a file still holding that old default to `131072` once. The settings endpoint accepts **only `65536`, `131072` or `262144`** and rejects anything else; a hand-edited file can hold other values. If a request still overflows the model's real context window, the runtime retries (up to 2 times per turn) with a reduced window for the rest of that turn — using the limit parsed from the provider's error message when it can, otherwise shrinking the window by 50% as a heuristic. |
| `agents.defaults.toolChoice` | `"auto"` \| `"any"` \| `"none"` \| `"required"` | `"auto"` | How aggressively the model is pushed to call a tool. |
| `agents.defaults.modelPreset` | string \| null | `null` | Name of the preset applied at startup. When null, the direct fields above are used. |

> **Of these, the screen sets the context window, the reasoning effort and the steps** (**Settings → Workshop → Engine**), and a change applies to the next message, not at the next restart. Max tokens and temperature had fields in the old workshop and have none now: the settings endpoint still accepts them, and otherwise they are written in `config.json` or in a model preset (page reference/configuration#modelpresets) — which is also the only way to set `reasoningEffort: "adaptive"`, a value the endpoint rejects.

### Context, memory and sessions

| Key | Type | Default | Effect |
|---|---|---|---|
| `agents.defaults.idleCompactAfterMinutes` | int ≥ 0 | `15` | Minutes of idle time before the session context is proactively compacted (summary + the most recent messages, rewritten into the stored session). `0` disables it, leaving only the token-driven consolidation that never rewrites the stored session. Accepted under its legacy name `sessionTtlMinutes` too. |
| `agents.defaults.maxMessages` | int ≥ 0 | `120` | Upper bound on live messages kept in the session before consolidation kicks in. |
| `agents.defaults.consolidationRatio` | float 0.1–0.95 | `0.5` | Fraction of the live context consolidated when a consolidation runs. |
| `agents.defaults.honestContextEstimate` | bool | `true` | Count reasoning and tool calls, not only the text, when estimating how big the conversation is, so consolidation starts before the prompt outgrows the window. Turn it off only to go back to the old estimate. |
| `agents.defaults.dream.enabled` | bool | `true` | Whether Dream (page using/memory#dream-putting-a-place-in-order) puts a place in order when its conversation goes quiet. `/dream` works either way. Read from disk at each close: no restart. |
| `agents.defaults.dream.maxPassesPerDay` | int ≥ 1 | `12` | How many automatic passes one place — the main chat, or a notebook — gets in a day. Not a cadence: a stop for a fault that would start a pass at every round. |
| `agents.defaults.dream.userInHandChars` | int ≥ 0 | `4000` | The ceiling of what Jenny keeps in hand about you (`USER.md`), in characters of sentences. Over it a note is still written; at the next close the extra sentences move to the archive, marked `shelved`. `0` turns the ceiling off. |
| `agents.defaults.maxToolIterations` | int | `200` | Hard ceiling on tool calls in a single turn. |
| `agents.defaults.maxToolResultChars` | int | `16000` | Tool output above this is truncated before it reaches the model. |
| `agents.defaults.contextBlockLimit` | int \| null | `null` | Optional cap on context blocks; unset means no extra limit. |

`dream` has **three** fields, and no screen: the defaults are meant to be left alone. See Memory and Dream (page using/memory#configuration).

**Keys that are read and ignored.** Until version 2.0.0 this block also configured three periodic workers. These keys do nothing any more, produce no warning, and are **left in your file**, so that going back to the previous version finds them again:

- `agents.defaults.gardener` (the whole section: `enabled`, `intervalMin`, `idleMin`, `minHoursBetweenPasses`);
- `agents.defaults.compactProjectsWhenIdle` — a notebook's chat is now compacted like the main one, after Dream has read it;
- `agents.defaults.dream.intervalH`, `memoryBudgetChars`, `userBudgetChars`, `soulBudgetChars`, `reviewEveryRuns`.
- `tools.phone.trustedApps` and `tools.phone.askTimeoutS`, until 14/12/2026 the apps Jenny used without asking and how long a question waited: the moderator replaced the questions. `peers.peers[].phoneConfirm` stays in each linked Jenny's entry, unread.

What replaced them is in The gardener (page using/gardener).

### Behavior and identity

| Key | Type | Default | Effect |
|---|---|---|---|
| `agents.defaults.timezone` | string | `""` | **Empty means auto**: the device timezone detected at startup, falling back to `UTC` only when detection fails. Resolved once per config load, and written back as `""` when it still matches the device — so it keeps following the phone. Set an IANA name (`"Europe/Rome"`) to pin it. Drives runtime time context, cron schedules without an explicit `tz`, and the time of a one-time job. |
| `agents.defaults.botName` | string | `"Jenny"` | Assistant name in chat, in the welcome message, in the title of system notifications, and in the agent's own prompt (a renamed agent is told its name). Read from `config.json` at each use, so a change applies from the next turn without a restart. |
| `agents.defaults.botIcon` | string | `"✿"` | Emoji shown next to the name. No UI field; restart to apply. |
| `agents.defaults.mascotMood` | bool | `true` | After each WebUI turn the mascot wears a face for a few seconds — happy, sad or angry — read from the emoji in the reply Jenny just gave (😊 is happy, 😔 is sad, 😤 is angry; code and quoted lines don't count, and a reply with no emotional emoji shows no face). No request is made to the model, so it costs nothing. Off means no faces. Read per turn: a change applies to the next turn without a restart. `mascotMoodModelPreset`, which chose the model for the old mood request, is retired: a file that still has it loads fine and drops it on the next write. |
| `agents.defaults.language` | string | `"it"` | Language for backend-generated text: the welcome message, the replies of `/stop`, the provider error messages shown in chat, and the titles and alarms of system notifications (`it` or `en`; anything else falls back to English). Written once by onboarding from the UI locale. **Not** the UI language — that lives in the device's `localStorage`. |
| `agents.defaults.orchestratorMode` | bool | `true` | The main agent runs as an orchestrator: it keeps `spawn`, the subagent-control tools, cron, `message`, `ui_view`, introspection, logs, location and **read-only** file access (`read_file`, `list_dir`), and loses the tools whose output bloats your conversation — `python_exec`, `write_file`/`edit_file`, `apply_patch`, `download_file`, the web tools, exec sessions and search. That work goes to subagents instead. Set it to `false` to give the main agent the full toolset back (the pre-0.5 behaviour); restart to apply. |
| `agents.defaults.maxConcurrentSubagents` | int ≥ 1 | `3` | How many `spawn`ed subagents may run at once. One slot is reserved for short jobs: an ordinary spawn may take at most `limit - 1` slots (no reservation when the limit is `1`, which therefore serialises every fan-out). Beyond that, `spawn` returns an error so the agent can wait or reorder its work. Each slot is a live LLM request from a phone, so raising this hits your provider's rate limit and the battery well before it hits the CPU. Installations created before 0.5 carry the old default of `1` in their file and are moved to `3` once, with a warning in the log — see `configVersion` below. |
| `agents.defaults.helpers` | object | `{}` | Your choices for the helpers (subagents), for all of them and per helper type. `model` (a model of the same provider as Jenny's; empty = Jenny's model), `contextWindowTokens` (the window past which a helper's history is checkpointed and trimmed; empty = none, which is how helpers have always run: the history grows until the provider refuses the request), `maxIterations` (the steps of a job when the launcher asks for none; empty = the helper type's own default, capped by `maxToolIterations`). `types.<name>` holds the same three for one helper type (`researcher`, `writer`, `coder`, `analyst`, `sysadmin`, `app-builder`, `notebook-editor`, `operator`) plus `reasoningEffort`, and wins over the choice for all. A helper type's built-in step ceiling is never exceeded. Read again for every helper launched, so a change needs no restart. A model chosen here belongs to the provider that answers: when that provider changes (another one is chosen in **Who answers**, or the one in use is removed) the helper models are cleared and the helpers go back to Jenny's model; the other choices stay. |
| `agents.defaults.subagentStallThresholdSeconds` | int ≥ 10 | `180` | How long a subagent may go without observable progress before it is flagged `stalled`. Flagging only — nothing is cancelled; relaunching stays a decision for you or the agent. A stalled subagent that resumes goes back to `running`. |
| `agents.defaults.subagentToolErrorBudget` | int ≥ 0 | `3` | How many recoverable tool errors a subagent may make before it gives up. It gets the same retry hint the main agent gets and carries on, instead of dying on the first one — a single mis-guessed `read_file` offset used to throw away a job that had already finished its real work. `0` restores that old behaviour. Security-boundary refusals (SSRF, workspace violations) are counted separately and are not spent from this budget. |
| `agents.defaults.toolHintMaxLength` | int 20–500 | `40` | Truncation length of the short tool-call hints shown while the agent works. |
| `agents.defaults.disabledSkills` | string[] | `[]` | Skill directory names excluded from the agent's skill summary, always-on injection, and subagent summaries. Applies to built-in and workspace skills alike. |
| `agents.defaults.providerRetryMode` | `"standard"` \| `"persistent"` | `"standard"` | Retry policy for provider errors. `persistent` keeps retrying transient failures longer. |

## Top-level keys

| Key | Type | Default | Effect |
|---|---|---|---|
| `extractDocumentText` | bool | **`false`** | When false (the default), non-image attachments are saved under `workspace/uploads/` and only referenced by path — the agent reads them on demand with its file tools. Setting it to `true` restores the legacy behavior of extracting and inlining document text into the prompt on every turn. See Files and attachments (page using/attachments). |
| `configVersion` | int ≥ 0 | current | Schema version of *this file*, not of the app. It exists so a value in the file can be told apart from an old default that was merely written into it: the config is always saved with every field, so a file written when some default was X keeps X forever, and raising the default in a new release would otherwise reach nobody who upgrades. A file with a lower version (or none at all) gets the one-off migrations for the versions in between, then the number is stamped forward and persisted with the next ordinary save. From that point your values are treated as deliberate and are never rewritten. You should not need to edit this. |

## gateway

| Key | Type | Default | Effect |
|---|---|---|---|
| `gateway.host` | string | `"127.0.0.1"` | Bind address. |
| `gateway.port` | int | `18790` | HTTP port. |
| `gateway.remoteAccess.enabled` | bool | `false` | Makes Jenny reachable from your other Tailscale devices. When on, the gateway opens a second listener on the phone's Tailscale addresses (same port); the WebView's `127.0.0.1` listener is never touched. It follows Tailscale going down and coming back by itself, every 10 seconds, and rebinds at once when Android destroys its sockets. While it is on, Jenny also keeps Tailscale on: if Tailscale is down for about 20 seconds she asks it to reconnect, retrying with growing pauses up to 10 minutes, and from the third attempt opens the Tailscale app for a moment, once (only while she is on screen with the floating mascot on, which is what lets her come back to the front). If even that doesn't bring it back (Tailscale logged out, say), she stops and the panel asks you to open Tailscale. That includes when you turned Tailscale off yourself. Set it from **Settings → Workshop → From other devices**, which applies it immediately. |
| `gateway.remoteAccess.key` | string | `""` | The key carried by the link that other devices open. It is **not** `websocket.token_issue_secret`: it is only accepted on the Tailscale listener, and that listener accepts nothing else. Generated the first time the option is turned on; "Disconnect everyone and change the key" replaces it and closes the open remote connections. |

**On the phone, `host` and `port` are imposed by the Android runtime.** The service calls the gateway entry point with `127.0.0.1:18790` explicitly, which overwrites whatever the file says — both for the HTTP API and for the WebSocket, which share that single port. Editing them in `config.json` changes nothing on-device. The same holds off-device: `run_gateway(data_dir, host="127.0.0.1", port=18790)` always passes both and they overwrite `gateway.host`/`gateway.port` and `websocket.host`/`websocket.port` alike, so to run the gateway yourself on another address pass `host=`/`port=` (see WebSocket protocol (page reference/websocket#quick-start-off-device--standalone-gateway)).

`gateway.heartbeat` no longer exists: a periodic check is a recurring `monitor` job with its own interval (see Scheduling and proactivity (page using/scheduling)). An old `config.json` that still has the block loads fine, and the block is dropped on the next write.

## peers

Your other Jennys (a work phone and a personal phone, say), reached directly over Tailscale. Set it from **Settings → Other Jennys**. How it works: Your other Jenny (page using/other-jennys); its boundaries: Security model (page internals/security-model#other-jennys).

| Key | Type | Default | Effect |
|---|---|---|---|
| `peers.enabled` | bool | `false` | Keeps the Tailscale listener up for other Jennys even when `gateway.remoteAccess` is off. On that listener they get only the `/peer` path, and only a paired Jenny gets past the handshake; the WebView is never served to them. Turning it on also arms the `peers` system job, which retries waiting messages every 15 minutes. |
| `peers.peers[]` | list | `[]` | One entry per paired Jenny: `id`, `name` (what you call it), `host` (its MagicDNS name), `ip` (its `100.x` address, tried when the name doesn't resolve) and `port`. Pairing writes it; you rename or unlink from the panel. |
| `peers.peers[].canAsk` | bool | `true` | That Jenny can ask this one questions. Each question is answered in a read-only turn with a closed set of looking tools: nothing is written, sent or scheduled. Decided on the phone that answers. |
| `peers.peers[].sendFiles` | bool | `false` | Answers to that Jenny can carry files (up to 3 per answer, 20 MB each), only the ones the answering turn attaches. Off by default: it is where a document leaves this phone. |
| `peers.peers[].act` | string | `"off"` | Whether that Jenny can ask this one to *do* things here: `"off"` refuses; `"free"` does them, and what can't be undone passes the moderator first. `"confirm"`, which until 14/12/2026 waited for **Allow** on a notification, now means the same as `"free"`. Whatever changes on this phone is recorded and can be undone from the notification, the panel, or the other Jenny's card. Decided on the phone that acts. |
| `peers.peers[].line` | bool | `false` | That Jenny can pass the line here: the user, typing on her phone, talks to this Jenny directly, in the real chat and with its powers. Off by default, and decided on the phone that receives: whoever holds the other phone can then do here what you can. |
| `peers.peers[].lineTrace` | bool | `true` | When a line from that Jenny closes, this one sends her a summary of at most 400 characters. It is the only part of the conversation that leaves this phone. |
| `peers.askTtlHours` | int | `24` | A question still unanswered after this many hours is given up, and the chat says so. |
| `peers.maxAsksPerHour` | int | `30` | How many questions per hour this Jenny answers from each other one; past that she answers "too many" without running a turn. |

The secret each pair shares is **not** in this file: it lives in `<runtime_root>/peers/<id>.key` (mode 0600), outside the workspace, so it never travels in snapshots or backups. A phone restored from a backup shows the other Jenny as "link again" and needs a new code.

## websocket

The channel the WebUI talks over. On-device, the runtime forces `host` and `port` onto this section too, so the WebView reaches chat and the HTTP API from one origin.

| Key | Type | Default | Effect |
|---|---|---|---|
| `websocket.enabled` | bool | `false` in the schema, `true` as written on-device | Enables the WebSocket channel. **An explicit `false` is honoured and does disable it** — `channels/dispatcher.py` reads it and returns, with a log line saying so. The Android runtime writes `true` via `setdefault`, which does not overwrite a `false` you put there yourself. |
| `websocket.host` | string | `"127.0.0.1"` | Bind address. Forced to the runtime value on-device. |
| `websocket.port` | int | `8765` | Off-device default. On the phone this is always overwritten with `18790`. |
| `websocket.path` | string | `"/"` | WebSocket path. Must start with `/`. |
| `websocket.tokenIssueSecret` | string | `""` | The install's shared secret. Generated once at first boot (32 random URL-safe bytes) and persisted here with `chmod 600`. It authenticates both the WebSocket handshake (`?token=…`) and the HTTP API (`Authorization: Bearer …` or `X-Jenny-Auth:`). Never regenerate it casually — the WebUI receives it through the bootstrap route. |
| `websocket.websocketRequiresToken` | bool | `true` | Requires the token in the handshake. |
| `websocket.allowFrom` | string[] | `["*"]` | Client-ID allowlist for connections. This is the real key — there is no `channels.*.allowFrom` anywhere in the codebase. |
| `websocket.streaming` | bool | `true` | Stream assistant text as it is generated. |
| `websocket.sendProgress` | bool | `true` | Send progress events to the WebUI. |
| `websocket.sendToolHints` | bool | `false` | Send the short `tool(args…)` hints as progress events. Off, the hint text is dropped but the list of tools that are starting still arrives. |
| `websocket.showReasoning` | bool | `true` | Config-only. Delivers the model's reasoning stream to the WebUI. **Turning it off also stops it being recorded**: the transcript append happens inside the same send path the dispatcher gates on this flag, so with it off the reasoning is absent from replay and history too, not just from the live view. Telegram never receives reasoning regardless. |
| `websocket.sendMaxRetries` | int 0–10 | `3` | Delivery attempts per outbound message, including the first send. Backoff 1 s, 2 s, 4 s, then capped at 4 s. |
| `websocket.maxMessageBytes` | int 1024–41943040 | `37748736` | Max inbound frame size (36 MiB), sized for four ~6 MB images after client-side normalization plus base64 overhead. |
| `websocket.pingIntervalS` | float 5–300 | `20.0` | Keepalive ping interval. |
| `websocket.pingTimeoutS` | float 5–300 | `20.0` | Keepalive ping timeout. |
| `websocket.sslCertfile` / `websocket.sslKeyfile` | string | `""` | Optional TLS material for off-device deployments. |

One validation to be aware of: setting `host` to `0.0.0.0` or `::` **with an empty `tokenIssueSecret` is rejected at load** — the config raises rather than exposing an unauthenticated agent on every interface. Wire-level details for integrators: WebSocket protocol (page reference/websocket).

## telegram

| Key | Type | Default | Effect |
|---|---|---|---|
| `telegram.enabled` | bool | `false` | Master switch. The channel starts only when this is true **and** a bot token is present. |
| `telegram.botToken` | string \| null | `null` | BotFather token, stored in clear text. The API never returns it in full — the settings payload carries only a `first4...last4` hint. |
| `telegram.botUsername` | string \| null | `null` | Cached bot username from `getMe`. |
| `telegram.pairedChatId` | string \| null | `null` | The paired chat. Its presence *is* the "paired" state — there is no stored enum. |
| `telegram.pairedUsername` | string \| null | `null` | Display name of the paired user. |
| `telegram.pairingCode` | string \| null | `null` | The 6-digit code, persisted so pairing survives the frequent process restarts on Android, and cleared once pairing succeeds. |
| `telegram.pollTimeoutS` | int 1–300 | `50` | Long-poll timeout against the Telegram API. |

Pairing, the throttle, and the asymmetric view between Telegram and the WebUI: Telegram bridge (page using/telegram).

## tools

Toggles for the built-in tool groups. Only web search, location, phone use and SSH (`tools.ssh.enable` and `tools.ssh.hosts`, under **Settings → Workshop → SSH servers**) have UI controls; everything else here is config-only. Full behavior of each tool: Tool reference (page reference/tools).

### tools.file

| Key | Type | Default | Effect |
|---|---|---|---|
| `tools.file.enable` | bool | `true` | Registers the filesystem tools (`read_file`, `write_file`, `edit_file`, `apply_patch`, `list_dir`, `find_files`, `grep`). Off means the agent cannot touch files at all. |
| `tools.file.exposePackageSource` | bool | `true` | Adds Jenny's own extracted Python source as an extra **read-only** root, so the agent can inspect the framework it runs on. Never writable. |

### tools.pythonExec

| Key | Type | Default | Effect |
|---|---|---|---|
| `tools.pythonExec.enable` | bool | `true` | Registers `python_exec` and the exec-session tools. |
| `tools.pythonExec.timeout` | int ≥ 0 | `60` | Seconds per execution. `0` means no limit. |
| `tools.pythonExec.maxOutputChars` | int 1000–50000 | `10000` | Default output cap of `python_exec`, stated in the tool's description. A single call can ask for a different cap with its own `max_output_chars` (1000–50000). `write_stdin` polls use the same value as their default when they carry no `max_output_chars` of their own. |
| `tools.pythonExec.allowedModules` | string[] | see below | Import allowlist. |
| `tools.pythonExec.blockedModules` | string[] | see below | Import denylist. |

Defaults — allowed: `os`, `sys`, `pathlib`, `json`, `re`, `math`, `datetime`, `collections`, `itertools`, `functools`, `typing`, `io`, `shutil`, `glob`, `hashlib`, `base64`, `asyncio`, `csv`, `platform`, `time`, `struct`, `textwrap`, `unicodedata`, `html`, `xml`, `dataclasses`, `enum`, `uuid`. Blocked: `subprocess`, `pty`, `shlex`, `multiprocessing`, `ctypes`, `socket`, `signal`, `termios`, `tty`, `grp`, `pwd`, `resource`, `syslog`, `curses`, `readline`, `_thread`, `fcntl`.

**`httpx` and `urllib` are deliberately absent from the allowlist.** A raw HTTP client inside executed code could reach loopback, link-local and RFC1918 targets (SSRF) or read local files through `file://`, bypassing both the SSRF policy and the workspace policy. Outbound HTTP stays available through the `http_get` / `http_post` helpers, which run every URL through the SSRF check. Adding `"httpx"` back to `allowedModules` opts out of that protection knowingly. And note what the code itself says: the allowlist is a guardrail, **not a sandbox**.

### tools.androidWeb

| Key | Type | Default | Effect |
|---|---|---|---|
| `tools.androidWeb.enable` | bool | `true` | Registers `web_search`, `web_fetch` **and the five `browser_*` tools**. It is the only switch: there is no per-half toggle — `search.enable` / `fetch.enable` do not exist in the schema, so writing them changes nothing. **Settings → Workshop → Jenny goes on the web** sets it; the chat sees the change from the next start, new helpers at once. |
| `tools.androidWeb.search.maxResults` | int | `8` | Results per search, 1–10: the default and the most a search returns, whatever the model asks for. |
| `tools.androidWeb.search.timeout` | int | `15` | Seconds per search. The UI validates 1–120. After a search runs out of time, every search gives up at once for the next minute. |
| `tools.androidWeb.fetch.timeout` | int | `15` | Seconds per page read; a page that does not arrive in time is retried in the browser. |
| `tools.androidWeb.fetch.maxChars` | int | `12000` | Max characters extracted per page. The UI validates 1000–200000. |
| `tools.androidWeb.browser.timeout` | int | `30` | Seconds per browser action. |
| `tools.androidWeb.browser.maxSnapshotChars` | int | `2500` | Cap on a `browser_snapshot` payload. |
| `tools.androidWeb.browser.maxReadChars` | int | `4000` | Cap on a `browser_read` payload. |
| `tools.androidWeb.browser.idleCloseS` | int | `300` | Seconds of inactivity after which an open session is reaped on its own — an open browser costs ~100 MB of RAM. |
| `tools.androidWeb.browser.maxSessions` | int 1–10 | `3` | How many browser sessions (each a WebView in its own profile) can be open at once: Jenny's, the helpers', and the short browser retries of `web_fetch`. |

### tools.location

| Key | Type | Default | Effect |
|---|---|---|---|
| `tools.location.enable` | bool | `true` | The user-facing toggle. With it on **and** the Android permission granted, a last-known position line is injected into the context on every turn — which means it reaches your LLM provider on every turn. |
| `tools.location.telegramTtlS` | int ≥ 60 | `3600` | How long a location shared through Telegram overrides the GPS reading, for that channel only. Kept in memory, lost on restart. |
| `tools.location.freshTimeoutS` | int 1–60 | `15` | How long `get_location precise=true` waits for a fresh GPS fix. |

See Location (page using/location).

### tools.ssh

Access to remote machines. Both gates are closed by default and **both are necessary**: this is the only capability that acts on a computer other than the phone.

```json
{
  "tools": {
    "ssh": {
      "enable": true,
      "hosts": [
        {
          "alias": "nas",
          "host": "nas.home.lan",
          "port": 22,
          "username": "jenny",
          "description": "The home NAS",
          "auth": "key",
          "jobLogDir": "/tmp/jenny-jobs"
        }
      ]
    }
  }
}
```

| Key | Type | Default | Effect |
|---|---|---|---|
| `tools.ssh.enable` | bool | **`false`** | Master switch. No restart either way: turning it off is checked on every single call, so it applies instantly (it is the emergency stop); turning it on takes effect for the next `sysadmin` subagent, which builds its tools from the current configuration when it starts. |
| `tools.ssh.hosts[]` | array | `[]` | The registered machines. An empty list means no SSH tools even with `enable: true` — the agent can only name an alias from here, never an address. |
| `tools.ssh.connectTimeoutS` | float 1–60 | `15.0` | Connection timeout. |
| `tools.ssh.commandTimeoutS` | int 1–300 | `60` | Ceiling for a single `ssh_exec`, and for the short launch/poll/stop commands `ssh_job` issues. Low on purpose, and the wake lock added in 0.6.6 is not a reason to raise it: a wake lock keeps the CPU awake, not the connection. A long command waited for on an open SSH channel still dies when the phone walks from wifi to mobile data, or when the gateway restarts. Long work belongs to `ssh_job`, which detaches it. A `timeout_s` passed by the model can only lower this, never raise it. |
| `tools.ssh.maxOutputChars` | int 1000–50000 | `10000` | Truncation threshold for command output and for each `ssh_job` poll. The result reports how many characters were dropped. |
| `tools.ssh.keepaliveIntervalS` | int 0–300 | `30` | Server-alive interval on the SSH session; `0` disables it. |
| `tools.ssh.idleCloseS` | int ≥ 30 | `300` | How long a pooled connection may sit unused before it is closed. Enforced by a reaper in both backends (the Android `SshBridge` and the dev backend), which wakes at most once a minute and drops any session idle past this. It exists because a phone's connection is not free to keep alive: a forgotten session survives a wifi-to-mobile switch as a socket that will fail on the next command anyway. The floor of 30 is enforced by the schema, so there is no way to disable the reaper from config. |
| `tools.ssh.maxTransferBytes` | int ≥ 1024 | `52428800` | Cap for `ssh_transfer` (50 MB), in both directions. On a download it is checked with a remote `stat` before the local file is opened, so an oversize transfer leaves nothing behind. |

Per host:

| Key | Type | Default | Effect |
|---|---|---|---|
| `alias` | string | required | The identity of the host and the **only** thing the model ever passes. Also the name of the key file on disk, so the Settings UI restricts it to 1–32 chars of `A–Za–z0–9_-` starting alphanumeric. Not renameable. |
| `host` | string | required | Hostname or IP. Validated against the network policy when saved **and** again at connection time, so a name that later starts resolving to a blocked address is caught. RFC1918, IPv6 ULA and CGNAT are allowed (a home server on the LAN or over Tailscale is the point); loopback, link-local/metadata and `0.0.0.0/8` are not — those are the phone itself. |
| `port` | int 1–65535 | `22` | |
| `username` | string | required | Login account. |
| `description` | string | `""` | Shown **to the model** by `ssh_hosts`, so it can pick between machines and tell you which one it acted on. |
| `hostKeyFingerprint` | string \| null | `null` | **Display only.** The enforcement is the `known_hosts` file next to the private key; without a matching line there, the connection is refused no matter what this says. Required in both `auth` modes. |
| `auth` | `"key"` \| `"password"` | `"key"` | How Jenny logs in. The default is unchanged, so hosts registered before this option existed keep behaving exactly as they did. |
| `password` | string \| null | `null` | Only read when `auth` is `"password"`, where it is mandatory — Settings refuses to save a password host without one. **Stored in clear text in `config.json`**, like `telegram.botToken` and `providers[].apiKey`. Never returned by the settings API (the payload carries a `has_password` boolean instead), never in a tool argument, never in a tool result, and kept out of `repr()` so it can't fall into a log line. Switching a host back to `auth: "key"` through Settings clears it. |
| `jobLogDir` | string | `"/tmp/jenny-jobs"` | Where `ssh_job` writes its per-job log and exit-code files **on the server**. No field in Settings — config-only. Nothing cleans these up, and `/tmp` is wiped on reboot on most systems, so point it somewhere durable if you want old job output to survive. |

The private key (`<alias>_ed25519`, one per host) and `known_hosts` live in `<filesDir>/ssh` — **outside** the workspace, alongside it. That is why the agent's file tools cannot read them, and also why they are absent from snapshots and from an exported `.jbk`: a restore brings back this host list but no keys.

A `password` does **not** get that protection, and the difference is worth stating plainly rather than discovering later: `config.json` is inside the workspace, so the file holding it is readable by the agent's own file tools and is included in snapshots and in an exported `.jbk` (encrypted there with your backup passphrase). The practical consequence is that a restore reactivates a password host immediately while a key host has to be set up again — convenient in one direction, and the reason a dedicated key is still the better default in the other: a key can be revoked from `authorized_keys` without changing the password you use to log in yourself. See SSH access (page using/ssh).

### tools.my, introspect, diagnostics

| Key | Type | Default | Effect |
|---|---|---|---|
| `tools.my.enable` | bool | `true` | Registers the `my` self-inspection tool. |
| `tools.my.allowSet` | bool | **`false`** | The only restrictive default in the whole tools section. When false, `my` is read-only and a write attempt returns `Error: set is disabled (tools.my.allow_set is false)`. |
| `tools.introspect.enable` | bool | `true` | Registers `get_source` — read-only access to Jenny's own package source. |
| `tools.diagnostics.enable` | bool | `true` | Registers `debug`, which reads Jenny's logs whole: on disk (they survive a restart) and in memory. It is the first stop for troubleshooting: ask Jenny why something did not work. The log files are written either way. |

`tools.restrictToWorkspace` also appears under `tools` — it is a **mirror**, not a setting. See below.

## security

The canonical home for the two policy switches.

| Key | Type | Default | Effect |
|---|---|---|---|
| `security.restrictToWorkspace` | bool | **`true`** | Keeps workspace-aware tools inside the workspace (plus `skills/`, the media directory, and the read-only package source). This is an application-level, fail-closed policy boundary, not an OS sandbox. |
| `security.ssrfWhitelist` | string[] | `[]` | CIDR ranges exempted from the SSRF guard, e.g. `["100.64.0.0/10"]` for Tailscale. Keep entries as narrow as possible (`192.168.1.50/32`). **Settings → Workshop → Home network** adds single addresses here. The phone itself (loopback, `0.0.0.0/8`, `::/96`) never opens, whatever the list says. |
| `security.ssrfNames` | object | `{}` | A display name per entry of `ssrfWhitelist` (`{"192.168.1.50/32": "NAS"}`), shown in **Home network**. Display only. |

Two things people get wrong here:

- **The old location still loads, but is not where you edit.** A legacy config carrying `tools.restrictToWorkspace` / `tools.ssrfWhitelist` and no `security` block is migrated into `security` automatically by a validator, and `tools.restrictToWorkspace` is then kept in sync as a mirror the tool layer reads. Write to `security`.
- **The SSRF whitelist covers agent tools, not provider calls.** It gates `web_fetch`, `download_file`, the `python_exec` HTTP helpers, media ingestion, and — through a looser blocklist that permits private LAN ranges — Jenny App servers and `tools.ssh` targets. Requests to your LLM endpoint do not go through it — a self-hosted model on a private address works without whitelisting anything (see Local models (page reference/local-models)).

Full threat model: Security model (page internals/security-model).

## power

Anti-doze: the wake lock, the scheduled wake-ups, and the outage log behind **Settings → Workshop → Background activity**.

The problem this section exists for is worth stating plainly, because it is not obvious: **a foreground service keeps the *process* alive, not the *processor*.** With the screen off the phone suspends, the agent's own timers stop advancing, and anything waiting on one waits with them. A job that fires late isn't late because the code was slow — it's late because the clock it was sleeping on was frozen. Only a `PARTIAL_WAKE_LOCK` prevents the CPU suspending, and only an alarm registered with Android can wake it up again at a known moment. These keys decide how much of each Jenny asks for.

| Key | Type | Default | Effect |
|---|---|---|---|
| `power.keepAwake` | `"off"` \| `"turns"` \| `"always"` | **`"turns"`** | How much of the time Jenny holds a wake lock. `turns` takes one around real work — an agent turn, a cron or Dream job, an SSH command, a Telegram update being processed — and releases it immediately after. `always` holds one for the entire life of the gateway service: nothing drifts, and it costs real battery, so it's the setting for a phone that lives on a charger. `off` is the pre-0.6.6 behaviour, kept as an escape hatch if the lock misbehaves on some device. A value that isn't one of the three is a typo, not a reason to refuse to boot: it's logged and treated as `turns`. **This is the one key here with a UI control** (**Settings → Workshop → Background activity**), and it takes effect at the next gateway restart — the service-lifetime lock is taken once, at startup. |
| `power.wakelockRotateMin` | int 0–240 | `50` | Minutes after which the service-lifetime lock (`keepAwake: "always"` only) is released and immediately re-acquired. `0` disables rotation. This is not hygiene for its own sake: PowerGenie, the battery manager on Honor/Huawei, kills an app that has held a wake lock for more than 60 minutes, so the default sits deliberately under that line. Per-turn locks are short-lived and never rotated. |
| `power.watchdogEnabled` | bool | `true` | A self-chaining alarm that checks whether the gateway is still alive and starts it again if it isn't. It exists because the gateway can be killed without anything noticing — nothing in the app is in a position to report its own death. Setting this to `false` is also how you dismantle a chain armed by an earlier run: the alarms live in Android's `AlarmManager`, not in Jenny's process, so nothing disarms them on their own. |
| `power.watchdogIntervalMin` | int 5–120 | `15` | Base interval between watchdog checks. The interval adapts rather than holding steady: ×2 with the screen off, ×4 in deep Doze. Spacing them out there is not battery thrift — an app that wakes the system on a fixed beat while it should be idle is exactly what OEM battery managers flag and then kill. The gateway is considered dead once its heartbeat is three (worst-case) periods stale; a false positive costs one no-op start, a false negative leaves the agent down until you notice. |
| `power.alarmDrivenCron` | bool | `true` | Arms an OS alarm for the scheduler's next real deadline, alongside the ordinary in-process timer. The timer sleeps on a clock that stops while the SoC is suspended; the alarm doesn't. The alarm targets the true next deadline, not the scheduler's shorter internal poll, so an idle phone isn't woken every few minutes for nothing. |
| `power.alarmClockFallback` | bool | `true` | An 8-hourly wake-up registered as an *alarm clock* — the one alarm category no ROM dares suppress. It is the last net under everything else, but only where it can actually register as one: measured on-device, `setAlarmClock` still needs the exact-alarm permission, and without it this net degrades to the same inexact alarm as the rest rather than outranking them. It has a flag of its own for a cosmetic reason that is nonetheless real: on many ROMs a pending alarm-clock lights the alarm icon in the status bar. Three wake-ups a day, rather than one every quarter hour, is what keeps it under any "this app wakes the system too much" heuristic. Switching it off *cancels* the queued alarm rather than merely not re-arming it — otherwise the icon you wanted gone would linger for up to eight hours. |
| `power.gapWarningMin` | int ≥ 5 | `60` | How long a stretch of downtime has to be before it's recorded as an outage and shown under **Settings → Workshop → Background activity**. The measurement is taken across the gateway's own death, on the wall clock, because that's the only clock that survives both the process and a reboot; implausible values (a clock that jumped, anything over a month) are discarded rather than reported as a ten-year outage. At most 20 outages are kept, in `<workspace>/state/power_gaps.json`. |

Two things worth being clear about:

- **`keepAwake` is the only one of these with a switch in the app.** The rest are calibration, not decisions you can make well without reading the paragraphs above, so they stay config-only and need a restart.
- **None of this stops an OEM battery manager killing the app.** No application code can. The watchdog, the periodic worker and the alarm-clock net are about coming *back* quickly and about the outage being visible afterwards rather than silent — see Troubleshooting (page using/troubleshooting#reminders-and-periodic-checks-arent-firing).

The defaults above are reasoned from Android's documented behaviour and from what OEM battery managers are known to punish; they have not yet been tuned against measurements on a real device under real Doze. See Scheduling and proactivity (page using/scheduling) for what this does and does not guarantee a reminder, and Android permissions (page reference/android-permissions) for `WAKE_LOCK` and `SCHEDULE_EXACT_ALARM`.

## workspace

These govern the **WebUI file browser** (and the WebUI's other workspace writes), not the agent's file tools — the agent is bounded by `security.restrictToWorkspace` instead.

| Key | Type | Default | Effect |
|---|---|---|---|
| `workspace.enabled` | bool | `true` | Off makes the `/api/workspace/*` HTTP routes (list, read, mkdir, download) answer `503 workspace is disabled`, and the WebSocket write commands (`workspace.write`, `workspace.delete`, `workspace.rename`, `workspace.copy`, `soul.rules.write`, `page.write`) fail as unavailable — the file browser stops working. |
| `workspace.maxFileSize` | int | `1000000` | Max bytes the file viewer will read (1 MB). |
| `workspace.allowWrite` | bool | `true` | Off refuses every write — the `mkdir` route with `403`, and `workspace.write`, `workspace.rename`, `workspace.copy`, `soul.rules.write` and `page.write` over the WebSocket — with `workspace writes are disabled`. |
| `workspace.allowDelete` | bool | `true` | Off makes the `workspace.delete` command fail with `workspace deletes are disabled`. |

## snapshots

Local versioning of the workspace, plus the key derivation used by encrypted backup export. Snapshots are created by the runtime without involving the LLM.

| Key | Type | Default | Effect |
|---|---|---|---|
| `snapshots.enabled` | bool | `true` | Master switch for automatic snapshots. |
| `snapshots.scanIntervalMinutes` | int ≥ 1 | `5` | How often the workspace is scanned for changes. |
| `snapshots.quietMinutes` | int ≥ 1 | `10` | Quiet period after the last change before a snapshot is taken. |
| `snapshots.dailySafetySnapshot` | bool | `true` | Takes one snapshot a day even without qualifying changes. |
| `snapshots.retentionRecent` | int ≥ 1 | `20` | The most recent N snapshots are always protected from pruning, including from the age horizon. |
| `snapshots.retentionThinAfterDays` | int ≥ 1 | `30` | Beyond this age, history is thinned to roughly one snapshot per day. |
| `snapshots.retentionMaxAgeDays` | int ≥ 0 | `0` | Age horizon in days; `0` means keep forever. The Settings selector maps to 7 / 30 / 365 / 0. **Changing retention prunes immediately.** |
| `snapshots.lastExportAt` | float ≥ 0 | `0` | Unix time of the last encrypted backup export, stamped when the app confirms the file was really saved (not when it was prepared; `0` means never). Not a setting to edit: it is exposed to the UI as `backup.last_export_at`, and the Backup row in Settings shows it. |
| `snapshots.pbkdf2Iterations` | int 100000–10000000 | `600000` | PBKDF2 iterations for the exported `.jbk` backup key. The ceiling mirrors the container format's own limit. |
| `snapshots.excludeGlobs` | string[] | see below | Paths never captured. |

Default excludes: `ui/**`, `logs/**`, `.jenny/logs/**`, `.jenny/snapshots/**`, `.jenny/backup_staging/**`, `.jenny/ssh_jobs/**`, `**/__pycache__/**`, `*.tmp`, `*.tmp.*`. See Backup and restore (page using/backup).

## extensions

Settings that belong to an extension, one object per extension name. Extensions are parts of Jenny that only some builds include: the GitHub and F-Droid build has none, the Play Store build has `drive` (the encrypted copy on Google Drive). A build without an extension leaves its section untouched.

| Key | Type | Default | Effect |
|---|---|---|---|
| `extensions.drive.provider` | string | `""` | `"drive"` while the copy on Google Drive is switched on, `""` when it is off. Written by the app when the copy is set up from Settings → Backup, not meant to be edited by hand. Play Store build only. See Backup and restore (page using/backup). |

## apps

| Key | Type | Default | Effect |
|---|---|---|---|
| `apps.enabled` | bool | `true` | Enables the Jenny Apps runtime and the `use_app` tool that runs their actions. |
| `apps.httpTimeoutS` | float 1–120 | `20.0` | Timeout for an app's outbound HTTP proxy calls. |
| `apps.maxCollectionBytes` | int | `5000000` | Per-collection storage ceiling (5 MB). Writes past it fail with `413`. |

See Mini-apps (page using/mini-apps).

## updates

The in-app update check. It is the one outbound connection you did not switch on, so it is documented here rather than left to a contributor page — see [Privacy and security](https://github.com/flagdizero/jenny-android-ai-agent#privacy-and-security) in the README for what it does and does not send.

| Key | Type | Default | Effect |
|---|---|---|---|
| `updates.enabled` | bool | `true` | Registers the periodic `update_check` job at startup **and** gates every run of it: a job left in the cron store by an earlier boot still exits before touching the network when this is `false`. |
| `updates.manifestUrl` | string | the release's `latest.json` on GitHub | Where the version manifest is fetched from. A plain `GET`, redirects validated per hop, response size-capped. |
| `updates.checkIntervalH` | int 1–168 | `24` | Hours between checks. The default is not a network compromise — it is how often it makes sense to *interrupt*, since every positive result is an interruption. |
| `updates.notifyInChat` | bool | `true` | Whether a newer version opens a chat message, or stays visible only where you go looking for it. |

Turning `enabled` off stops the check; the `install_update` tool remains available for when you ask for it explicitly. See also Android permissions (page reference/android-permissions) for what the install half needs: two manifest permissions (`REQUEST_INSTALL_PACKAGES`, `UPDATE_PACKAGES_WITHOUT_USER_ACTION`) plus the per-app "Install unknown apps" switch.

## floating

The floating mascot: Jenny above your other apps. Tap her and a text field opens; what you write becomes an ordinary turn in the one conversation — same session, same memory, all of it there when you next open the app — and the answer comes back in a bubble over her head. The bubble shows the last reply only; tapping it opens the full chat.

| Key | Type | Default | Effect |
|---|---|---|---|
| `floating.enabled` | bool | `false` | Whether the window exists. Off by default because switching it on needs Android's `SYSTEM_ALERT_WINDOW`, granted on a system screen — a default of `true` would promise a window Android wouldn't open. The switch is **Floating mascot**, on the home's **Settings → Jenny** page, and applies immediately, without restarting the app. |
| `floating.replyHoldS` | int 5–120 | `20` | Seconds the bubble stays up after a reply before the mascot goes back to resting. Not a reading time — whoever just wrote the question is watching — but how long a forgotten reply may sit on top of someone else's app. Typing resets the countdown. |

She hides herself whenever Jenny's own UI is in the foreground: this app is the phone's launcher, and the home screen already has a mascot in it. The window lives inside the gateway service and is destroyed with it, so it can never sit there with no agent behind it. See Android permissions (page reference/android-permissions#requested-permissions) for what the overlay permission does and does not allow.

## home

The home screen's pages. The home is a row of pages you swipe between, the way any launcher works, and their names run along the top of the screen: the page you are on is written large, the others small. Tap a name to jump to it, or swipe sideways. Four pages are always there — **Apps** (the app drawer), **Jenny** (the conversation), **Notebooks** and **Settings** — and the home always opens on Jenny. Beside them you can keep pages of your own: press and hold a mini-app in the drawer or a notebook in Notebooks and choose *Add as a page* (a mini-app that opens outside Jenny, or a broken one, cannot be a page).

Every page can be moved, the four fixed ones included: press and hold a name at the top and drag it where you want it. The pages you added can also be removed there; the four fixed ones cannot, or a home without its Settings page would have no way back to them. Back always returns to Jenny, wherever it sits in the row.

| Key | Type | Default | Effect |
|---|---|---|---|
| `home.pages` | list | `[]` | The pages you added. Each entry is `{"id": "...", "kind": "...", "ref": "..."}`. `kind` is `app` (a Jenny App, `ref` is its slug) or `conversation` (a notebook's chat, `ref` is `project:<name>`). At most 8, the ids must differ, and none may be one of the fixed page ids below. Pages that were rooms of the home (kind `stanza` in the old `casa` block, see below) existed briefly and were retired: a file that still has one loads normally and simply loses that page, instead of failing validation. |
| `home.order` | list | `[]` | Where each page sits, left to right: the fixed ids `app`, `chat`, `notebooks`, `settings` and the `id` of each page you added. Empty means you never moved anything, and reads as `app, chat, <your pages>, notebooks, settings`. |
| `home.hiddenApps` | list | `[]` | The Android apps you hid from the drawer, as package names (`com.example.app`). Set from the drawer card (**Hide** / **Put back in the drawer**). Entries that are not shaped like a package name, repeats and anything past 500 are dropped on read instead of failing validation. Only the drawer reads it: the list of apps for using the phone shows them all. |

Up to version 0.11.0 this block was called `casa`, with Italian names inside (`schermate`, `ordine`, the kind `conversazione`, the fixed ids `quaderni` and `impostazioni`). A file that still has it loads with everything translated, and the old block is dropped the first time the file is written.

`home.order` is **tidied on every read, never rejected**: ids that match nothing and repeats are dropped, a fixed page that is missing comes back at the end, and a page of yours that is missing goes right after the chat. A config file that fails validation falls back to the backup and then to the defaults — losing providers and keys over a page order would be the wrong trade. Writes from the app are stricter: an order that does not list every fixed page and every page of yours exactly once is refused.

A **conversation page is a shortcut, not a second chat.** The home has exactly one chat — one thread, one composer, one connection. Landing on a notebook's page switches that chat to the notebook, and the swipe dresses the switch up as a page: while you drag, the page coming in shows the notebook as you last left it. A notebook you have not opened since the app started has nothing to show yet, so the first time it slides in empty and fills as you arrive. Only notebooks can be pinned — the personal conversation already has its page — and the name must be one the gateway would open.

Rooms that depend on where you came from are not pinnable either: the notebook pages read their notebook from the current conversation, and the reader needs a specific page. Pinned to a fixed place they would show something different every time.

These live in `config.json` and not in the browser's storage on purpose: they are the phone's home screen, and losing them to a restore or a reinstall would be the worst kind of surprise — browser storage is not part of the encrypted backup (page using/backup). Deleting a mini-app or a notebook from its own sheet takes its page with it. A page whose `ref` stops resolving any other way — the folder removed without going through its sheet, or a deletion whose page cleanup failed (the deletion stands, and the failure is logged) — is kept, not silently dropped: it is drawn as missing, and removing it stays your decision.

## wiki

| Key | Type | Default | Effect |
|---|---|---|---|
| `wiki.enabled` | bool | `true` | Off makes every wiki route answer `503`. |
| `wiki.wikisDir` | string | `"wikis"` | Directory holding the wikis, relative to the workspace. |

See Wiki (page using/wiki).

`wiki.wikisDir` is also where notebooks (page using/projects) live — a notebook is a wiki — so `wiki.enabled: false` disables notebook creation too, and the create dialog says so. Renaming this directory moves every project with it; the project-scope resolver reads the configured name rather than a hardcoded `wikis`.

## modelPresets

Named bundles of model settings you can switch between at runtime with `/model <name>`. `modelPresets` is a top-level object; its keys are your own preset names.

```json
{
  "modelPresets": {
    "fast": {
      "label": "Fast",
      "provider": "openai",
      "model": "gpt-4.1-mini",
      "maxTokens": 4096,
      "contextWindowTokens": 65536,
      "temperature": 0.2,
      "reasoningEffort": "low"
    },
    "deep": {
      "label": "Deep",
      "provider": "anthropic",
      "model": "claude-opus-4-5",
      "maxTokens": 8192,
      "reasoningEffort": "adaptive"
    }
  },
  "agents": { "defaults": { "modelPreset": "fast" } }
}
```

| Field | Type | Default | Effect |
|---|---|---|---|
| `label` | string \| null | `null` | Display name. |
| `provider` | string \| null | `null` | Name of a configured provider entry. |
| `model` | string \| null | `null` | Model ID. Falls back to the current model when null. |
| `maxTokens` | int \| null | `null` | Overrides output tokens while the preset is active. |
| `contextWindowTokens` | int \| null | `null` | Overrides the context budget. Falls back to the current value when null. |
| `temperature` | float \| null | `null` | Overrides the sampling temperature. |
| `reasoningEffort` | string \| null | `null` | Per-preset reasoning effort — including `none` and `adaptive`. This is the tidiest way to keep several thinking levels one command apart. |

How switching behaves:

- `/model` with no argument prints the current model, the active preset (`(none)` when unset), and the available preset names.
- `/model <name>` applies the preset **for future turns** — model, context window, and generation settings on the active provider. An unknown name returns `Could not switch model preset: …` followed by the available names.
- A preset's `provider` field selects request routing where the active provider supports it; provider objects are not swapped mid-run, so a preset pointing at a genuinely different backend needs an app restart (or a provider change from Settings, which does hot-reload).
- Runtime switches are **not written back to `config.json`**. `agents.defaults.modelPreset` decides what you start with after a restart.

## Cross-references

- Settings (page reference/settings) — the UI-first view of the settings that have screens
- Providers and models (page reference/providers) — choosing formats, base URLs, and models
- Tool reference (page reference/tools) — what each tool actually does with these toggles
- Security model (page internals/security-model) — workspace policy, SSRF, and where the real boundaries are
- Android permissions (page reference/android-permissions) — `WAKE_LOCK`, `SCHEDULE_EXACT_ALARM` and the battery exemption behind the `power.*` keys
- Notebooks (page using/projects) and The gardener (page using/gardener) — what replaced the `gardener.*` keys and `compactProjectsWhenIdle`
- Memory and Dream (page using/memory), Scheduling and proactivity (page using/scheduling), SSH access (page using/ssh), Telegram bridge (page using/telegram), Backup and restore (page using/backup)
- Troubleshooting (page using/troubleshooting) — what to do when a config change breaks the boot
