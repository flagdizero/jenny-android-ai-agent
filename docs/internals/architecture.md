# Architecture

This page maps Jenny's runtime behavior to source files; use it when debugging internals, reviewing a PR, or adding a provider/channel/tool.

For the product-level mental model, read [Concepts](./concepts.md) first.

## Core flow

```mermaid
flowchart LR
    WS["WebSocket Channel<br/>WebUI"] --> Bus["MessageBus<br/>InboundMessage"]
    TG["Telegram Channel<br/>(optional, paired)"] --> Bus
    NF["Notification + Floating<br/>(Android only)"] --> Bus
    Bus --> Loop["AgentLoop<br/>session, workspace, context"]
    Loop --> Runner["AgentRunner<br/>provider/tool loop"]
    Runner --> Provider["Provider<br/>LLM backend"]
    Provider --> Runner
    Runner --> Tools["Tools<br/>files, python_exec, android_web,<br/>cron, spawn, apps..."]
    Tools --> Runner
    Runner --> Loop
    Loop --> Outbound["MessageBus<br/>OutboundMessage"]
    Outbound --> Dispatcher["WebSocketDispatcher<br/>fan-out + retry + coalescing"]
    Dispatcher --> WS
    Dispatcher --> TG
    Dispatcher --> NF

    Loop -. reads/writes .-> State["Session, memory,<br/>hooks, skills, templates"]
```

Main files:

| Area | Files |
|---|---|
| Message events and queue | `jenny/bus/events.py`, `jenny/bus/queue.py` |
| Turn orchestration | `jenny/agent/loop.py` (+ mixins: `turn_states.py`, `turn_persistence.py`, `loop_provider.py`, `loop_tasks.py`, `loop_plan.py`) |
| Provider/tool conversation loop | `jenny/agent/runner.py` (+ mixins: `request_execution.py`, `tool_execution.py`) |
| Context construction | `jenny/agent/context.py` |
| Session storage and compaction | `jenny/session/manager.py`, `jenny/agent/autocompact.py` |
| Long-term memory | `jenny/agent/memory.py` (the register), `jenny/agent/tools/note.py`, `jenny/agent/tools/page.py` |
| Dream at the close of a conversation | `jenny/agent/dream.py`, `jenny/agent/autocompact.py` |
| Composition root | `jenny/runtime/container.py` (`GatewayContainer`) |
| Runtime state (workspace dir, Android context, config path override) | `jenny/runtime/context.py` (`RuntimeContext`) |

## Agent Loop vs Agent Runner

`AgentLoop` owns the channel-facing turn:

- receives inbound messages from the bus;
- determines the effective session and workspace scope (the unified session on the WebUI/Telegram path, except a project chat, which gets its own `project:<name>` session — see [Agent turn](./agent-turn.md#session-keys); internal jobs use separate session keys);
- builds context (workspace files, skills, memory, recent messages, channel metadata);
- wires hooks, progress reporting, and channel metadata;
- publishes outbound messages back to the bus.

`AgentRunner` owns the model-facing loop:

- sends messages to the selected provider;
- handles streaming deltas and reasoning blocks;
- executes tool calls and feeds results back into the model;
- stops when a final answer is produced or a runtime limit is hit (`max_tool_iterations`, default `200`).

If a problem is about channel routing, session keys, workspace selection, or outbound delivery, start in `jenny/agent/loop.py`. If it is about provider calls, tool calls, streaming, or iteration limits, start in `jenny/agent/runner.py`.

## Providers

Providers are user-defined `ProviderConfig` entries in `jenny/config/schema.py` (`providers.providers`); there is no built-in provider catalog.

Provider selection and construction:

- `Config.get_active_provider()` returns the entry named by `providers.default`, otherwise the first entry in the list;
- `jenny/providers/factory.py::make_provider()` builds the backend from that entry's `format`: `"anthropic"` → `AnthropicProvider`, everything else → `OpenAICompatProvider`, which also carries the Responses API path when `apiType` selects it (the message/tool conversion helpers for that path are the module-level functions in `jenny/providers/openai_responses/converters.py`);
- the backend is built once when the gateway starts (`GatewayContainer.build()`), **but it is not fixed for the process lifetime** — see the hot-reload note below.

**Provider and model changes made from the Settings screen apply without an app restart.** `GatewayContainer._on_settings_changed()` (`jenny/runtime/container.py`) is wired as a callback into the WebUI settings routes; when it fires it reloads `config.json`, resolves `${VAR}` references, and compares `provider_fingerprint(config)` (`jenny/providers/factory.py`) with the one taken when the current provider was built. The fingerprint is the active `ProviderConfig` in full (`model_dump()`: `apiKey`, `apiBase`, `apiType`, `extraHeaders`, `caBundle`, ...) plus the model, the context window and the generation settings (`temperature`, `maxTokens`, `reasoningEffort`), so a change to any of them triggers a rebuild, and a save of unrelated settings returns early before anything is built. On a change it builds a new provider via `make_provider()` and calls `agent._apply_provider_switch(new_provider, new_model, new_ctx)` to swap the live agent's provider and model in place; the "model changed" update is published to the UI only when the model name itself changed. A restart is only needed when `config.json` is hand-edited on disk outside the Settings UI (nothing watches the file for external changes), or when a change is flagged `requires_restart` by the backend — `update_agent_settings()` in `jenny/webui/settings_api.py` sets that flag for `timezone`, `bot_icon`, and `tool_hint_max_length` changes specifically (`bot_name` needs no restart: its readers — the identity prompt, the notification title — read it from `config.json` at each use) (model/provider changes are not in that list and hot-reload as described above). The WebUI does surface the flag where it applies: the home's model page (`home-model.js`) answers with a "takes effect from the next start" message instead of the plain "saved" one.

Provider implementations live in `jenny/providers/`. Most endpoints use the OpenAI-compatible implementation; Anthropic and the OpenAI Responses API (`jenny/providers/openai_responses/`) have specialized paths.

Useful docs:

- [Providers and models](../reference/providers.md) for practical setup;
- [Configuration reference](../reference/configuration.md#providers) for the exact schema.

## Channels

Jenny has **four** channels, all owned by `WebSocketDispatcher` (`jenny/channels/dispatcher.py`), which fans outbound bus messages out to whichever channels are active:

| Channel | File | Notes |
|---|---|---|
| WebSocket (WebUI) | `jenny/channels/websocket.py` (+ `ws_sender.py`, `ws_parsing.py`) | Always enabled on Android; serves the mobile WebUI over the same port as the HTTP API. |
| Telegram | `jenny/channels/telegram.py` | Optional, personal-bot channel; created only if `telegram.enabled` is true and a `bot_token` is set. Paired via a 6-digit code; it shares the single unified session with the WebUI, so `/new` from either one resets the other too. |
| Notification | `jenny/channels/notification.py` | Android only. A reply typed into one of Jenny's notifications comes in on this channel, and her answer goes back as a system alert. No connection of its own. |
| Floating | `jenny/channels/floating.py` | Android only. The floating mascot's bubble: what you type there comes in on this channel, and the answer is shown in the bubble. |

`WebSocketDispatcher` also owns retry, delta coalescing for streaming updates, and progress-message filtering per channel — see [`dispatcher.py`](../../jenny/channels/dispatcher.py). This is a decomposition, not a generic channel registry: the five channels are wired explicitly in `_init_channel()`/`_init_telegram()`/`_init_notification()`/`_init_floating()`/`_init_wear()`, not discovered.

Useful docs:

- [Tour of the WebUI](../using/webui-tour.md);
- [Telegram bridge](../using/telegram.md);
- [WebSocket protocol](../reference/websocket.md) for wire-level details.

## WebUI and Gateway

The gateway (started by the Android runtime via `jenny.android_entry.run_gateway(data_dir, android_context, port=18790)`) starts:

- the WebSocket channel, the Telegram channel if configured, and — when an Android context is present — the notification and floating channels (all via `WebSocketDispatcher`);
- the workspace-scoped cron service;
- the system jobs (the notebooks' clock, the update check, and the jobs of what is switched on);
- the HTTP API routes under `/api/` (settings, apps, media, skills, wiki, transcript, backup...) served from the same asyncio process.

**There is no `/health` endpoint.** No route named `health` exists anywhere in `jenny/channels/` or `jenny/webui/`. On Android, `run_gateway()` forces `host="127.0.0.1"` and `port=18790` for both the WebSocket handshake and the HTTP API (`_apply_gateway_overrides()` in `jenny/gateway_runtime.py` sets `config.gateway.port`, `config.websocket["port"]`, and defaults `config.websocket["enabled"]` to `true`) — WebSocket and HTTP genuinely share one origin so the WebView can reach both without CORS. `gateway.port` defaults to `18790` in the schema. `config.websocket` is a free-form dict in the schema (`websocket: dict = {}`); the `8765` port and `enabled = false` defaults live on `WebSocketConfig` in `jenny/channels/websocket.py`, the model the channel validates that dict against. Those are the desktop-testing defaults, and the Android entry point always overrides them at startup.

The packaged WebUI is served from `jenny/templates/ui/` and rendered inside the Android app's WebView.

Useful docs:

- [Tour of the WebUI](../using/webui-tour.md);
- [WebSocket protocol](../reference/websocket.md) for protocol details.

## Tools

Tools are **explicitly registered**, not discovered by scanning the filesystem. `jenny/agent/tools/loader.py` imports a fixed list of 32 modules (`_HARDCODED_TOOL_MODULES`); each module declares a module-level `TOOLS = [...]` list of `Tool` subclasses. `ToolLoader.discover()` imports every module in the list, in order, and collects each module's `TOOLS`; a module with no `TOOLS` attribute at all raises at startup rather than silently contributing nothing, and a name collision between two registered tools also raises at startup instead of one silently overwriting the other.

| # | Module | `TOOLS` | Tool area |
|---|---|---|---|
| 1 | `filesystem.py` | `ReadFileTool`, `WriteFileTool`, `EditFileTool`, `ListDirTool` | Read/write/edit files and list directories, workspace-scoped |
| 2 | `python_exec.py` | `PythonExecTool` | In-process Python execution on the Chaquopy interpreter |
| 3 | `android_web.py` | `AndroidWebSearchTool`, `AndroidWebFetchTool` | Web search/fetch via a hidden Android WebView |
| 4 | `browser.py` | `BrowserOpenTool`, `BrowserSnapshotTool`, `BrowserDoTool`, `BrowserReadTool`, `BrowserCloseTool` | An interactive second WebView with persistent cookies, for pages `web_fetch` cannot handle. Gated on the same `tools.androidWeb.enable` as search/fetch |
| 5 | `download.py` | `DownloadFileTool` | Downloads a URL into the turn root's `downloads/` (`<project>/downloads/` inside a notebook, `workspace/downloads/` otherwise), per-hop SSRF-checked |
| 6 | `location.py` | `GetLocationTool`, `FindPlaceTool` | On-demand fresh GPS fix (distinct from the last-known location injected into every turn's context), and `find_place`: a place's coordinates from its name and address, with Android's `Geocoder` |
| 7 | `store.py` | `StoreTool` | Searches the Shop's ready pieces and suggests one as a card with Install; installing is the user's tap. `core` + `orchestrator` |
| 8 | `screen.py` | `ScreenTool` | The screen as it was when the user opened the floating mascot. Listed in the personal chat; it reads only in the turn of that opening |
| 9 | `spawn.py` | `SpawnTool` | Spawns a subagent, blind to the parent conversation |
| 10 | `subagent_control.py` | `SubagentStatusTool`, `SubagentCancelTool`, `SubagentRestartTool`, `SubagentSendTool` | Drive running subagents (status/cancel/restart/send). The only module whose tools are `orchestrator`-scope **only** — never `core`, never `subagent` |
| 11 | `cron.py` | `CronTool` | Create/list/cancel reminders and scheduled jobs |
| 12 | `journal.py` | `SuggestNotebookTool` | Offers to continue the conversation in a notebook. The module also holds the journal writer that notes, the board and the plans share |
| 13 | `note.py` | `NoteTool` | Keeps one fact in the turn: in the place, about the user (`USER.md`), or as a rule (`AGENTS.md`). Scopes `core`, `orchestrator`, `subagent` |
| 14 | `page.py` | `PageTool` | Changes one section of a page, adds a page, or splits one word for word. Scopes `core`, `orchestrator`, `notebook` |
| 15 | `app_tool.py` | `AppTool`, `AppBuildTool`, `AppPublishTool` | The `app` tool, one class per scope so the three never meet in one registry: `core`, the `app-builder` subagent's `draft`/`edit`/`set` (scope `apps`), and the orchestrator's `publish`/`place` |
| 16 | `self.py` | *(none — see below)* | Declares `MyTool` but registers it manually, not through `TOOLS` |
| 17 | `memory_recall.py` | `MemoryRecallTool`, `HistoryRecallTool`, `ChatRecallTool` | Search the memory archive (`recall`), the notes taken on past conversation (`recall_history`) and the exact words of past chats (`recall_chat`, over `webui/chat_index.py`). `core` + `orchestrator` only |
| 18 | `search.py` | `FindFilesTool`, `GrepTool` | Filename and content search inside the workspace |
| 19 | `message.py` | `MessageTool` | Sends a proactive message (with attachments/buttons) outside the current turn |
| 20 | `nothing_to_report.py` | `NothingToReportTool` | Lets a silent scheduled run declare that there is nothing for the user to see, instead of sending an empty message. `core` + `orchestrator` |
| 21 | `apply_patch.py` | `ApplyPatchTool` | Atomic multi-file patch application with rollback |
| 22 | `exec_session.py` | `ListExecSessionsTool`, `WriteStdinTool` | Manage long-running `python_exec` sessions (poll/stdin/terminate) |
| 23 | `introspect.py` | `GetSourceTool` | Read-only access to Jenny's own bundled Python source |
| 24 | `diagnostics.py` | `DebugTool` | Reads the logs, on disk and in memory, whole and by page |
| 25 | `ui_view.py` | `UiViewTool` | Pull-based view of what's on screen right now; fails from Telegram, cron, or with the screen off |
| 26 | `ssh.py` | `SshHostsTool`, `SshExecTool`, `SshJobTool`, `SshTransferTool` | Remote machines over SSH. Scope `remote`, which no agent loads by default — only the `sysadmin` subagent type asks for it |
| 27 | `app_update.py` | `UpdateStatusTool`, `InstallUpdateTool` | Report a pending app update and install it. Android-only; `install_update` kills the process by design |
| 28 | `board.py` | `BoardTool` | Edits a notebook's board. Scopes `core`, `orchestrator` and `notebook`: the agent the user talks to and the `notebook-editor` |
| 29 | `plan.py` | `PlanProposeTool`, `PlanStepDoneTool`, `PlanStepSkipTool`, `PlanBlockedTool` | The step-by-step plan: listed in every turn of a chat that can plan; `plan_propose` runs only in a planning turn, the other three only while a plan step is open, and outside those turns the call answers with the reason |
| 30 | `notebook.py` | `NotebookReadTool`, `NotebookEditTool` | Bulk notebook reads and checks (`check`/`map`/`read_many`, `core` + `orchestrator`), and `remove_pages` for the `notebook-editor` (scope `notebook`) |
| 31 | `peer.py` | `PeerAskTool`, `PeerAttachTool`, `PeerLineTool`, `LineMoveTool` | Another Jenny of the same user: a question, a file to send back, the line, and moving the line to a notebook |
| 32 | `phone.py` | `PhoneSnapshotTool`, `PhoneDoTool` | The other apps on the phone: read the screen as numbered elements, and act on it after the consent gate |

The numbering is the load order in `_HARDCODED_TOOL_MODULES`, which is the order `discover()` walks.

`self.py`'s module-level `TOOLS` list is deliberately empty. `MyTool` (the `my` introspection/self-check tool) needs a live reference to the running `AgentLoop`, which the generic loader can't provide, so it is instantiated and registered by hand in `AgentLoop._register_default_tools()`, gated on `tools.my.enable`. One other tool class is built outside the loader for the same reason: `use_app` (`UseAppTool`, `app_actions.py`), the one tool every Jenny App action runs through, is registered and synced per turn by `AppToolsSyncer` — so this list is not a complete inventory of the tool surface.

`ToolLoader.discover()` therefore returns 61 tool classes across those 32 modules — 58 names, since `app` has three classes and `notebook` two, one per scope — plus the manually-registered `MyTool`: 59 built-in tools a conversation agent can draw on. Not all of them are necessarily *registered* at runtime, and no single agent ever sees all 59: `ToolLoader.load()` filters by the caller's `scope` against each tool's `_scopes` (`core`, `orchestrator`, `subagent`, `remote`, `apps`, `notebook`), then optionally by an `allow` list of names (that is how agent types narrow their toolset), then checks each tool's `enabled(ctx)` against the current config. The live tool count for a given install therefore depends on the config toggles *and* on which agent is asking. On top of the built-ins, Jenny Apps add `use_app` while at least one app has an action (`AppToolsSyncer`) — see [Mini-apps](../using/mini-apps.md) and [Tool reference](../reference/tools.md) for the full, toggle-aware picture.

Tool behavior is part of the model contract: user-visible tool names, schemas, and error messages should be treated as an interface — changing them affects how the model uses the tool, so keep changes intentional and covered by tests.

## Config and Paths

The config schema lives in `jenny/config/schema.py`. Loading and saving live in `jenny/config/loader.py`. Runtime path helpers live in `jenny/config/paths.py`, backed by the single source of truth in `jenny/runtime/context.py::RuntimeContext`.

On Android, the workspace root is `<filesDir>/workspace` — app-private storage set once via `set_workspace_dir()` when the gateway starts (`jenny/android_entry.py`), not a path under the project checkout.

Defaults (all relative to the workspace root unless noted):

| Path | Default |
|---|---|
| Config | `workspace/config.json` |
| Workspace | `<filesDir>/workspace` (Android) |
| Sessions | Tables `sessions` and `session_messages` of `<runtime_root>/db/state.sqlite` (`jenny/session/store.py`): one row per message, a save writes only what changed; the in-flight turn's journal is two more tables. The 2.x `sessions/*.jsonl` were imported once by 2.1.0's migration (removed in 3.1.0) |
| Memory | `<workspace>/USER.md`, `<workspace>/memory/` (`wiki/` with Jenny's own pages, `history.jsonl`, `archive/`) |
| Cron store | Tables `cron_jobs` and `cron_runs` in `<runtime_root>/db/state.sqlite` (`jenny/cron/store.py`), written in one transaction per save; a row that cannot be read is skipped and logged. The 2.x `cron/jobs.json` was imported once by 2.1.0's migration (removed in 3.1.0) |
| Uploads (chat attachments) | `<workspace>/uploads/` |
| WebUI display threads | Table `transcript_rows` of `<runtime_root>/db/state.sqlite` (`jenny/webui/transcript_store.py`): one row per frame. The 2.x `.jenny/webui/*.jsonl` were imported once by 2.1.0's migration (removed in 3.1.0) |
| Runtime data (media) | `<workspace>/.jenny/` (`media/`) — migrated automatically from the legacy `.minijenny/`/`.nanobot/` names if found. Runtime logs are **not** written here: they go to `<runtime_root>/logs/` (outside the workspace, so in no snapshot or backup) and to an in-memory ring buffer, both read by the `debug` tool (see Tools below) |
| Snapshots (workspace version history) | Sibling of the workspace directory, so a restore's atomic swap doesn't take snapshot history with it |

The schema accepts both camelCase and snake_case keys on read, but every write (`jenny/config/store.py::mutate()`, which serialises through `save_config()` in `loader.py`) puts `config.json` back out with camelCase aliases — the free-form `websocket` block is the one exception, kept as written.

## Memory and Sessions

Session history is the near-term conversation replay. Memory is the longer-term workspace state that survives session compaction.

| Store | File area | Notes |
|---|---|---|
| Sessions | `state.sqlite` (`session/store.py`) | Recent conversation turns, replayed into context; compacted on idle (`agents.defaults.idleCompactAfterMinutes`, default 15 min) and capped by `max_messages` (default 120) |
| What Jenny knows about the user | `<workspace>/USER.md` | A list of sentences, in every prompt. Written in the turn by `note about=user`; over its ceiling (`dream.userInHandChars`) sentences move to `memory/archive/` at a close |
| Jenny's own pages | `<workspace>/memory/wiki/` | What belongs to no notebook. Only the titles are in the prompt. `memory/MEMORY.md`, the single file of earlier versions, is copied here once (`db_migration/memory_page.py`) and no longer read |
| The register | `<workspace>/memory/history.jsonl` | Append-only: every note (place, said or inferred, page, turn) and every conversation summary; capped at 1000 entries, older ones moved to `memory/history-archive/<YYYY-MM>.jsonl` (never deleted) |
| Bootstrap identity files | `<workspace>/SOUL.md`, `<workspace>/AGENTS.md`, seeded from `jenny/templates/` | Persona and working rules. Nothing rewrites them on its own: `note about=rules` adds a line to the `AGENTS.md` of the place |

Dream is implemented in `jenny/agent/dream.py` and is **not a scheduled job**. `AutoCompact.check_expired()` (`jenny/agent/autocompact.py`) finds the conversations that went quiet and calls `AgentLoop._close_place`, which runs one Dream pass on that place — the main chat or one notebook — before the conversation is compacted. A pass is an internal turn with a closed tool registry (`dream.build_tools`: read, `note`, `page`, and the board's `show`/`write_drawer`), its own undo journal, and a message built by code in that place's chat (`ChannelDeliverer.say_in_chat`: recorded in the session, no notification, no Telegram copy). In a notebook the pass ends with the board growing (`agent/board_close.py`, `board/grow.py`): code finds the pages on no card and asks the model one closed question per page — an existing card, a new one, or none — and writes the answer itself; a notebook with pages and no board gets its first one from a single grouping call. These writes are in the same undo journal. Its bookmarks are the ones the earlier workers left: `CLOSED_UNTIL_METADATA_KEY` in the session, the journal cursor in `<notebook>/.jenny/gardener.json` (`agent/journal_cursor.py`), and `memory/.dream_cursor` — so what was pending on an installation on the day of the update is neither lost nor migrated. Until 2.0.0 the same work was done by three timed jobs (`dream`, `gardener` and the board pass); their jobs are retired from the cron store at the first start (`GatewayContainer._retire_orphan_system_jobs`), and the user is told once what changed (`runtime/changed_notice.py`).

The list of wikis that reaches every prompt is not a memory file: `ContextBuilder._get_wikis_context` renders it from `<workspace>/wikis/` at every build (name, `summary:` scope, index path), in the main chat and in a notebook alike. It replaced a periodic compilation job (Atlas, removed in 0.10.0) whose state — a cron job, a config block, `memory/WIKI.md` — is retired at the first start of a version without it: `CronService.retire_system_job`, `config/loader.py::RETIRED_KEY_PATHS`, `runtime/retired_artifacts.py`.

## Security Boundaries

Security-sensitive code paths include:

| Boundary | Files |
|---|---|
| Workspace scope | `jenny/security/workspace_access.py`, `jenny/security/workspace_policy.py` |
| SSRF/network checks | `jenny/security/network.py`, `jenny/agent/tools/android_web.py`, `jenny/agent/tools/download.py` |
| Channel access control | `jenny/channels/websocket.py`, `jenny/channels/telegram.py` |

When changing tools, file access, WebUI workspace behavior, or network fetching, treat security as part of the functional behavior and update the docs if the user-facing boundary changes. See [Security model](./security-model.md) for the full four-level breakdown.

## Extension Points

| Extension | How |
|---|---|
| Provider | Add a `ProviderConfig` entry in config (no code needed); for a genuinely new wire format, subclass `LLMProvider` in `jenny/providers/base.py` and add a branch in `jenny/providers/factory.py` |
| Channel | Implement a channel under `jenny/channels/` and wire it explicitly into `WebSocketDispatcher` |
| Tool | Implement a `Tool` subclass under `jenny/agent/tools/`, add its module to `_HARDCODED_TOOL_MODULES` in `loader.py`, and declare it in that module's `TOOLS = [...]` list — see [Write a tool](../contribute/write-a-tool.md) |
| Skill | Add workspace skill files under `<workspace>/skills/` or built-in skills under `jenny/skills/` |

Prefer the existing explicit-registration patterns over ad hoc wiring — this codebase deliberately avoids implicit discovery (see the loader's own comment on why reflection-based `TOOLS` discovery was replaced with an explicit list).

## Testing and Verification

Common checks:

```bash
ruff check jenny/ jenny_extensions/ tests/
npx pyright jenny/bus jenny/command jenny/db jenny/db_migration jenny/plan jenny/runtime jenny/session jenny/snapshot jenny/gateway_runtime.py jenny/extensions.py jenny_extensions
pytest -q
```

Choose tests based on the changed surface:

| Change | Minimum useful verification |
|---|---|
| Provider behavior | Provider unit tests or a mocked API path |
| WebUI behavior | WebUI tests plus browser-level verification through the gateway |
| Tool behavior | Tool unit tests and an agent-run path when schema or model-facing behavior changes |
| Docs | Link checks, command accuracy against schema, and a diff review for stray whitespace |

For user-facing flows, prefer at least one verification path through the surface a user actually touches: the WebSocket/WebUI, an `/api/` HTTP route, or (for tools) a real agent turn.

See [Testing and CI](../contribute/testing.md) for the full command set.
