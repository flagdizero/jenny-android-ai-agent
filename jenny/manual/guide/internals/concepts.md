---
title: Concepts
source: docs/internals/concepts.md
---

# Concepts

The mental model behind Jenny: one small core loop, one long-running gateway process, and a single continuous conversation.

Use this page when you want to understand how Jenny works before touching advanced settings. It explains the moving parts without requiring you to read the source first. If you want source-file ownership and extension points instead, read Architecture (page internals/architecture) after this page.

## Runtime shape

| Part | What it does |
|---|---|
| Agent loop | Builds context, selects the session, calls the provider, runs tools, and publishes replies |
| Providers | User-defined LLM endpoints, each using the OpenAI-compatible or Anthropic wire format — no built-in provider catalog |
| Channels | Five: the built-in WebSocket channel (the WebUI, always on), an optional paired Telegram bot, and three Android-only ones — a reply typed into a notification, the floating mascot's bubble, and a question asked on the watch |
| Tools | Capabilities the model may call — files, `python_exec`, Android web search/fetch, location, cron, subagents, mini-app actions, and more |
| Memory | Workspace files and session history that keep useful context across turns: notes written in the turn, and Dream, which writes them into pages when a conversation closes |
| Gateway | The single long-running process that serves every channel and the HTTP API behind the WebUI |

The long-running path is the gateway, started by the Android runtime via `jenny.android_entry.run_gateway()`: it receives messages from the Android WebView over WebSocket (and, if paired, from Telegram), publishes them to the agent loop, and sends replies back out through the channels via the outbound dispatcher.

## Config vs workspace

Jenny is Android-only. The gateway's workspace lives inside the app's own private storage, not on shared/external storage and not inside the project checkout:

| Path | Meaning |
|---|---|
| `<filesDir>/workspace/config.json` | Instance configuration: providers, model defaults, tools, gateway, and runtime options |
| `<filesDir>/workspace/` | Agent workspace: memory, uploads, skills, mini-apps, notebooks and generated artifacts (sessions, scheduled jobs and the WebUI's transcripts are rows of `state.sqlite`, in `<filesDir>/db/` next to the workspace) |

Because the workspace is app-private storage, nothing outside the Jenny app can read or write it directly — not even other apps on the same phone — and it disappears if the app is uninstalled (see Backup and restore (page using/backup) for how to get data out before that happens). The config file controls what Jenny may use; the workspace is where Jenny keeps state for that install.

## Config format

`config.json` accepts both camelCase and snake_case keys on read, but Jenny always writes the file back out with camelCase aliases — for example `apiKey`, `modelPresets`, `restrictToWorkspace`, and `maxToolResultChars`. The docs use camelCase for the same reason. The one exception is the free-form `websocket` block, which is kept as written: its keys (such as `token_issue_secret`) stay snake_case.

`config.json` is created automatically on first boot with a per-install secret and no provider configured; you normally never hand-edit it (the file is even hidden from the in-app file browser). See First run (page start/first-run) for the onboarding flow, and Configuration reference (page reference/configuration) if you do need the full key-by-key reference.

## One agent turn

A normal turn follows this flow:

1. The WebSocket channel (or the Telegram channel, if that's where the message came from) receives a user message and publishes it to the message bus.
2. The agent loop resolves the session — in normal use this is always the single unified session, described below — and builds context from the workspace, skills, memory, recent messages, channel metadata, and runtime settings.
3. The provider receives the model request.
4. If the model asks for tools, the runner executes them and feeds the results back to the model, looping until a final answer or a runtime limit is hit.
5. The final reply is saved to the session and sent back out through the dispatcher — to the channel the turn came from, and, for messages sent proactively via the `message` tool, potentially to the other channel too.

## Gateway and WebUI

There is one entry point and one process: `jenny.android_entry.run_gateway()`, started by the Android app and never invoked as a separate desktop process in normal use. It serves the embedded WebUI, the scheduled jobs, and every channel out of the same asyncio event loop.

**There is no `/health` endpoint.** On the device, the WebSocket handshake and the HTTP API behind the WebUI (`/api/...`) share one port — `gateway.port`, `18790` by default — so the WebView can reach both from a single origin without a CORS story. That sharing is enforced by the Android entry point itself (`run_gateway(..., port=18790)` forces both the gateway port and the WebSocket port to the same value at startup), not by anything you configure. The production UI is served over that same WebSocket channel, rendered inside the Android app's WebView; nothing about it assumes a desktop browser.

## Provider and model selection

Providers are entries you define under `providers.providers`; the active one is the entry named by `providers.default`, otherwise the first in the list. There is no provider auto-detection and no bundled catalog of known providers or models.

**Changing the active provider or model from the Settings screen applies immediately, without restarting the app.** The gateway watches for settings changes and hot-reloads the live agent's provider and model in place: whenever anything the provider is built from changes (the provider entry, including its key, base URL, API type, extra headers and CA bundle, plus the model, the context window and the generation settings), the provider is rebuilt and swapped in. You only need to relaunch the app when you hand-edit `config.json` directly (nothing watches the file for external edits) or when a specific settings change is flagged as needing a restart internally: a small set of settings (timezone, assistant icon, tool-hint length) are — the assistant's name is not: it is read from `config.json` each time it is used — and the Settings screens tell you when a save is one of them. See Architecture — Providers (page internals/architecture#providers) for the exact mechanism.

The active model should normally come from a named `modelPresets` entry selected by `agents.defaults.modelPreset`; when no preset is selected, the direct `agents.defaults.model` and related fields apply.

```json
{
  "modelPresets": {
    "primary": {
      "provider": "my-llm",
      "model": "served-model-name"
    }
  },
  "agents": {
    "defaults": {
      "modelPreset": "primary"
    }
  }
}
```

See Providers and models (page reference/providers) for practical setup and Configuration reference (page reference/configuration#providers) for the full schema.

## Channels and sessions

Jenny has five channels: the built-in WebSocket channel (always active — it's how the in-app WebUI talks to the gateway), an optional Telegram bot paired from Settings, and three that exist only on Android — a reply typed into one of Jenny's notifications, the floating mascot's bubble, and a question asked on the Wear OS watch app (Play Store build only). All five are owned by the same outbound dispatcher, which fans replies out to whichever channels are active.

Every inbound message from any channel routes into the same single unified conversation session (`unified:default`) — Jenny is a single-user assistant with one continuous thread, not a per-channel or per-device conversation. This has a sharp edge worth knowing up front: because there is only one session, `/new` issued from Telegram resets the WebUI's conversation too, and vice versa — whoever has access to the paired bot can reset the chat on the phone. Internal work (cron, Dream) runs under separate internal session keys so it never pollutes the user-visible conversation.

There is one user-visible exception to "a single session": a **project** conversation (`project:<name>`), opened from the home's Notebooks page and bound to one folder under `<workspace>/wikis/`. It has its own session and its own transcript, and it writes in its own folder: the same agent with the same tools, in another **place** (`jenny/session/places.py`). A fact about its subject is a note in its journal and on its page; a fact about you goes to `USER.md` from there too. Only the WebSocket channel can name a project; a Telegram message stays personal whatever it contains. Session keys are therefore classified three ways, not two — `personal`, `project`, `internal` — and anything unrecognised is treated as internal rather than personal, so an unregistered kind can never reach the memory files. See Projects (page using/projects) for the user-facing design.

See Telegram bridge (page using/telegram) for the channel-specific asymmetries (Telegram doesn't see WebUI-only turns, has no streaming, etc.).

## Memory, sessions, and Dream

Jenny uses three related stores:

| Store | Location | Purpose |
|---|---|---|
| Sessions | `state.sqlite`, one row per message (`jenny/session/store.py`) | Recent conversation turns replayed into model context; compacted after 15 minutes idle by default, capped at 120 messages |
| Memory | `<workspace>/USER.md`, the pages of each place (`<workspace>/memory/wiki/`, `<workspace>/wikis/<name>/wiki/`) and the register `<workspace>/memory/history.jsonl` | What Jenny wrote down: it survives session compaction |
| Wikis | `<workspace>/wikis/<name>/` | Your own knowledge bases; the personal prompt lists them by name and scope, read from disk, and opens pages on demand |

Dream (`jenny/agent/dream.py`) is not a periodic job: it runs when a conversation goes quiet, on that place only, before the conversation is compacted. It keeps what was said and nobody noted, writes the notes waiting at the bottom of pages into their sections, and brings the board's drawers up to date — with a closed set of tools (no helpers, no web, no code), at most five pages a pass. An automatic pass writes in that chat only when it needs the user (a lost name or number, a decision, three failures), in a message built by code with the same way back every turn has; the text of each page it changed is kept in `raw/replaced/` for 30 days. The register is capped at 1000 entries; older ones move to `memory/history-archive/`.

## Tools and safety

Tools are **not** discovered by scanning the filesystem — they are registered explicitly. A fixed list of 28 modules under `jenny/agent/tools/` each declare a `TOOLS = [...]` list of tool classes (55 in all: a few names have one class per scope — `app` has three, `notebook` two), collected once at startup by `jenny/agent/tools/loader.py` — plus `my`, `memory` and `use_app` (the one tool every Jenny App action runs through), which are built outside the loader because each needs a live reference it cannot provide; a module missing that declaration, or a name collision between two tools, is a startup error rather than a silent gap. Common tool groups include:

- file read/write/edit, search, and multi-file patching, scoped to the workspace;
- Python code execution (`python_exec`), in-process, with a module allowlist that is explicitly not a security sandbox;
- Android web search and web fetch (via a hidden WebView) with SSRF checks on outbound network tools;
- location (last-known injected into context, or an on-demand fresh GPS fix);
- cron reminders and monitors;
- subagent spawning;
- `use_app`, the single tool through which every mini-app function is called, present while at least one app has a function.

Tool behavior is part of the model contract: names, schemas, and error messages are effectively an interface the model has learned to use, so changing them is a compatibility-affecting change, not just a refactor. See Architecture — Tools (page internals/architecture#tools) for the full module table and Tool reference (page reference/tools) for per-tool behavior and limits.

## Further reading

- Configuration reference (page reference/configuration) for the config schema;
- Settings (page reference/settings) for what's actually reachable from the UI;
- Providers and models (page reference/providers) for provider setup;
- WebSocket protocol (page reference/websocket) for wire-level details;
- Memory and Dream (page using/memory) for notes, pages and Dream;
- The agent turn (page internals/agent-turn) for a closer look at context, compaction, and the three memory levels;
- Security model (page internals/security-model) for the containment boundaries mentioned above.
