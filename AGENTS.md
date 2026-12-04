This file provides guidance to AI coding agents working with this repository.

## Project Overview

Jenny is a lightweight AI agent framework written in Python with a built-in mobile-first WebUI served from `jenny/templates/ui/`. It centers around an async agent loop that receives messages over WebSocket, invokes an LLM provider, executes tools, and manages session memory.

**Android is the only runtime target.**

## Development Commands

```bash
pytest tests/config/ -v
ruff check jenny/ jenny_extensions/ tests/
```

The gateway is started by the Android runtime via `jenny.android_entry.run_gateway()`.

## Android Build & Deploy

The Android project lives in the `android/` directory.

**Every on-device test runs on the Android emulator `jenny_s22`** (AVD: 1080×1920 @ 420 dpi,
arm64, android-37, a phone-shaped screen), and only there. Do not install on, uninstall from or
test against any other device, even when one shows up in `adb devices`. The serial does not say
which AVD it is — `emulator-5554` goes to whichever emulator started first — so check the name,
then pin it with `ANDROID_SERIAL` on every `adb`/Gradle command.

```bash
~/Library/Android/sdk/emulator/emulator -avd jenny_s22 -no-snapshot-load &
adb -s emulator-5554 emu avd name   # must say jenny_s22
cd android && ANDROID_SERIAL=emulator-5554 ANDROID_HOME=$HOME/Library/Android/sdk ./gradlew app:installPlayDebug
```

`-no-snapshot-load` boots cold: loading the default snapshot would also bring the emulator's disk
back to the day it was saved.

Two flavors build from the same code: `foss` (GitHub, no Google library) and `play` (Play Store,
adds the copy on Google Drive). The emulator runs `play`; `installFossDebug` installs the other one
to try the build without the Drive. The two debug builds share the debug key, so they replace each
other in place.

Debug and release APKs are signed differently: switching between them on the emulator needs
`adb uninstall com.flagdizero.jenny` first, which wipes the emulator's workspace — and brings
back the first-run onboarding, which is often exactly what a test wants.

**The watch app** is the Gradle module `:wear` (`android/wear/`), a separate APK with the **same
`applicationId` and signing key** as the phone app — the Wear Data Layer only connects apps that
match on both. It talks to the phone's `play` build only. The protocol between the two lives once,
in `android/wear-protocol/`, compiled into both. Its on-device tests run on the Wear emulator
`wear_test`; the watch has no speech recognizer there, so a debug build takes a question over adb:

```bash
cd android && ANDROID_HOME=$HOME/Library/Android/sdk ./gradlew :wear:assembleDebug
adb -s <wear serial> install -r wear/build/outputs/apk/debug/wear-debug.apk
adb -s <wear serial> shell "am broadcast -n com.flagdizero.jenny/com.flagdizero.jenny.wear.DebugAskReceiver -a com.flagdizero.jenny.wear.DEBUG_ASK --es testo 'come stanno le piante'"
```

Jenny's complication (`Complications.kt`) is the default provider of the two watch faces in
`my-data/jenny-watchface`; tapping it opens the question screen. A default provider only applies to
a slot nobody has configured yet, so to test it on an emulator where the slot already holds another
provider, uninstall and reinstall the watch face.

Reaching the phone needs the two emulators paired (the Wear OS companion app on the phone), which
`jenny_s22` does not have out of the box.

## High-Level Architecture

### Core Data Flow

Messages flow through an async `MessageBus` (`jenny/bus/queue.py`) that decouples the WebSocket channel from the agent core:

1. **WebSocket Channel** (`jenny/channels/websocket.py`) receives messages from the mobile WebUI and publishes `InboundMessage` events to the bus.
2. **`AgentLoop`** (`jenny/agent/loop.py`) consumes inbound messages, builds context, and coordinates the turn.
3. **`AgentRunner`** (`jenny/agent/runner.py`) handles the actual LLM conversation loop: send messages to the provider, receive tool calls, execute tools, and stream responses.
4. Responses are published as `OutboundMessage` events back to the WebSocket channel.

### Key Subsystems

- **Agent Loop** (`jenny/agent/loop.py`, `runner.py`): The core processing engine. `AgentLoop` manages session keys, hooks, and context building. `AgentRunner` executes the multi-turn LLM conversation with tool execution.
- **LLM Providers** (`jenny/providers/`): Provider implementations (Anthropic, OpenAI-compatible, OpenAI Responses API converters) built on a common base (`base.py`). `factory.py` creates the provider from config; on an OpenCode Go base URL it wraps them in `opencode_router.py`, which learns per model which of Go's three endpoints answers.
- **Channel** (`jenny/channels/`): five channel classes — WebSocket (`websocket.py`, the WebUI), Telegram (`telegram.py`, a paired personal-bot channel), Notification (`notification.py`, a reply typed into an Android notification, answered with a system alert), Floating (`floating.py`, the floating mascot's bubble) and Wear (`wear.py`, a question asked on the watch, answered on the watch); the last three exist only on Android, and Wear only receives anything in the `play` build, where the Data Layer lives (`src/play/.../WearListener.kt`, `WearBridge.kt`). `dispatcher.py` owns them and routes outbound bus messages to whichever are active (retry, delta coalescing, progress filtering). All five feed the same unified session. Other platform integrations were removed from this fork.
- **Tools** (`jenny/agent/tools/`): Agent capabilities exposed to the LLM: filesystem (read/write/edit/list), `python_exec` for code execution, Android web search/fetch (`android_web.py`), cron, subagent spawning, the screen as it was when the user tapped the floating mascot (`screen.py`, listed in the personal chat, reads only in that turn), writing in the turn (`note.py`: one fact, in the place, about the user or as a rule — the code decides `said`/`inferred` and drafts a note about the user or the rules when the turn has untrusted content in view; `page.py`: one section of a page, a new page, or a word-for-word split, never a whole rewrite), the notebook board (`board.py`: the main agent and the `notebook-editor`; a turn a reminder started cannot write it), bulk notebook reads and checks (`notebook.py`: `check`/`map`/`read_many` for the main agent, plus `remove_pages` for the `notebook-editor`), the step-by-step plan (`plan.py`: `plan_propose` runs only in a planning turn, `plan_step_done`/`plan_step_skip`/`plan_blocked` only while a plan step is open; outside, they stay listed and answer with the reason — **a chat's tool list does not change from one turn to the next**, see `AgentLoop._turn_tool_view`, because the provider's cache starts with it), the other apps on the phone (`phone.py`: `phone_snapshot` reads the screen as numbered elements and `phone_do` opens, taps, types and scrolls, on Kotlin's `HandsService`/`PhoneTree`/`PhoneActions` — a second accessibility service, next to the read-only `ScreenService`; only the main agent has them, and before `phone_do` runs the runner asks `jenny/phone/consent.py`, which no tool reaches around), the device location and places (`location.py`: `get_location`, and `find_place` on Android's own Geocoder; both return a ready `chatLink` that the WebUI draws as a place card, `shared/place-card.js`), turning a skill off and back on (`skill_switch.py`, the tool `skill`: a skill of the user in its `SKILL.md` frontmatter, one that ships with the app in `agents.defaults.disabledSkills`, because its file is re-extracted at every start), Jenny's own logs (`diagnostics.py`, the tool `debug`: `sources`/`read`/`grep`/`verbose` over the files in `<runtime_root>/logs/` that `jenny/diagnostics/logfiles.py` writes — outside the workspace, cleaned by `jenny/security/redact.py` — and over the in-memory ring; untrusted and private at once in `subagent_policy`; the main agent and the `debugger` helper only, its own scope `debug`, refused in every turn for another Jenny), and self-modification. Tools are explicitly registered: `loader.py` imports a fixed module list of 32 (`_HARDCODED_TOOL_MODULES`) and each module declares `TOOLS = [...]`, yielding 61 tool classes (a few names have one class per scope: `app` comes in three faces, one per scope — `core`, the orchestrator's `publish`/`place`, and the `app-builder` subagent's `draft`/`edit`/`set` — and `notebook` in two, `core`/`orchestrator` and `notebook`; the scopes of one name's classes must stay disjoint, or a registry loading both collides). **Two more bypass the loader**, each because it needs a live reference the loader cannot provide: `my` (the running `AgentLoop`) and `use_app`, the one tool every Jenny App action runs through (synced per turn for Jenny, a snapshot per run for every helper — `subagent_toolbox._add_app_tools` — whose app writes and device actions `subagent_policy.app_refusal` limits once it has read the web) — so this list is not a complete inventory of the tool surface, and `self.py`/`memory_entries.py` declaring no usable `TOOLS` is deliberate rather than an oversight (`MemoryEntryTool` is the engine behind `note about=user`, not a tool the model sees). A name collision — like a module without `TOOLS`, or an `allow` entry that names no known tool — raises `ToolLoadError` and aborts startup; a failing `enabled()`/`create()` only disables that one tool, logged at ERROR and recorded in `ToolLoader.failures`.
- **Step-by-step plans** (`jenny/plan/`): a big job split into steps the **code** drives one at a time, in a **place** (`plan/place.py`): a notebook (`nb:<name>`, held read-only while the plan runs, closed by a machine `check`, answered in its chat) or — only with `orchestrator_mode` — the personal chat (`personal`: holds nothing, no machine check, answered on the plan card, a chat message during a step waits for the step's turn). The plan row in `undo.sqlite` (`plan/store.py`, next to the undo journals, outside the workspace; a restore empties both together) is the only source of a plan's state; `driver.py::PlanDriver` (built in the composition root) is the only thing that moves it — it opens each step with an injected turn, the model closes it with a tool, and the end-of-turn hook (`agent/loop_plan.py`) counts the step's files and opens the next step. **A plan takes no photos**: its work is the rows of the undo journals of whoever worked for it (`plan-<id>` for Jenny's step turns and the driver's own writes, plus the journals of the helpers of each step, `Step.helpers`), each row tagged with its step (`plan/work.py`); «Torna a prima» is an `undo_set` of those journals into a journal of its own, and its undo is the undo of that journal. The user's decisions (approve, pause, stop, rollback) are the `plan.*` RPCs in `webui/plan_commands.py`, which no tool reaches. While a plan holds a notebook the user's writes to it answer `plan_running`. Before a plan there is a **planning** (`drafting`, one per place, a row next to the plans): the Plan button opens it, every turn of that chat stays a read-only planning turn until `plan_propose` (or a cancel, `/stop`, 12 h idle), and `plan_propose` refuses a planning that has not read the notebook. A step that leaves drafts (`agent/staged_writes.py`) does not close: the plan waits on them (`blocked.kind = "drafts"`) and goes on by itself once the user installs or discards them.
- **Undo journal** (`jenny/agent/write_journal.py`): one way to go back. Whoever works on behalf of something binds a journal (`bind_journal`, a ContextVar that reaches `python_exec` threads): a helper its `helper-<lineage>`, a plan step `plan-<id>`, an undo `undo-<id>-<n>`, and every other turn that carries a transcript turn id (`webui_turn_id`) `turn-<id>` (`agent/turn_work.py`: a row per turn in `undo.sqlite`, written only once the turn touched something, with the journals of the helpers it launched — `SubagentSpec.origin_turn` —, the reminders it created and what cannot be undone — each tool declares it with `Tool.outside_undo(params)`, noted by the runner after a successful call; kept 14 days, then frozen. A turn without an id — a notification reply, the mascot, the watch — binds nothing). Every file written under it is noted (the content before its first write, then before/after hashes, the time of the touch, the plan step) in `<runtime_root>/db/undo.sqlite` with the contents in `db/undo-objects/`, by the write fences writes already pass (`subagent_policy.check_write`, `journal_touch` for the board, app drafts, downloads, the notebook journal and `ssh_transfer`), by hand where a write passes no fence (installing a draft — it goes to the journal of whoever wrote it —, the plan driver's gap list and empty folders) and by the runner after each tool. `undo_set` puts back only the files still as those journals left them, across several journals as one chain, with groups to keep, paths never undone, a preview token and a journal of its own; an undo killed halfway is finished by the container at boot. `SubagentManager.undo`, the home's «Fermala» sheet, `/api/subagents/{id}/undo`, `.../cancel?undo=1` and `subagent_cancel undo=true` reach it for a helper. `tests/security/test_journal_write_surfaces.py` fails on a writer that is neither hooked nor declared out of it.
- **State in SQLite** (`jenny/db/`): Jenny's state lives in `<runtime_root>/db/` — `state.sqlite` (in the backup as a copy, and in every snapshot as deterministic per-table pieces under `.jenny-state/` — `jenny/db/shards.py` — so the local history and the Drive copy bring it back too; filled one store at a time) and `undo.sqlite` (phone only, emptied by a restore), plus `index.sqlite`, the chats' search index behind `recall_chat` (`webui/chat_index.py`: derived from the transcripts, never backed up, rebuilt when missing or behind). A migration runs again when its old files come back (`Migration.pending`), as a restored pre-migration snapshot brings them. **Contents stay files**: `config.json` (Kotlin reads it), notebooks and their board, `MEMORY.md`/`SOUL.md`/`USER.md` and the notes, skills, apps, uploads. Each store declares its `Schema` and calls `Database.require`; a file from a newer Jenny is refused, never rewritten. The phone's SQLite is Chaquopy's: from plugin 17.1.0 it is 3.53.4 with FTS3/4/5, but no loadable extensions (`sqlite-vec`); `tests/db/test_engine_features.py` keeps what is missing out of the code, and the plugin from going back below 17.1.0. Reading old formats is the job of `jenny/db_migration/` alone — a separate package, imported only by the container, each migration with the version it is to be deleted from (`tests/db_migration/test_expiry.py`).
- **Other Jennys** (`jenny/peers/`): two Jennys of the same user (a work phone and a personal one) paired once with a one-time code (`auth.py`; the QR carries a `jenny://pair` link that Android hands to `MainActivity`), then talking directly over Tailscale on the second listener's `/peer` path (`channels/ws_remote.py` admits only tailnet peers there, and never the WebView; the WebView path never takes peer frames). Every connection proves the pair secret with HMAC both ways; the secret lives in `<runtime_root>/peers/` (outside the workspace and the snapshots). `link.py::PeerLink` owns the outbox (`state.sqlite`, delivered once, removed on `ack`), the retries and the `peer.*` RPCs (`rpc.py`, served by `WebSocketChannel._handle_peer_rpc`); the `peers` system job wakes the queue through Doze. What a received message does is a handler per `kind` (`ping`, `unpair`, `file_part`, `ask`, `answer`, the `line_*` kinds). **Questions** (`questions.py::PeerQuestions`, built by the container once the link exists and bound to the agent with `attach_peer_questions`): `peer_ask` (the personal chat and its monitors' `cron:<job>` runs, never a notebook's; hidden until a Jenny is linked; refused under the gate below, so work another Jenny asked for never asks back) queues the question and returns at once — a daily report is just a recurring reminder that asks, not a feature of its own; the other Jenny answers in her own session `peer:<id>`, in a **read-only** turn on the `websocket` channel (the only one where `readonly` holds) with a closed tool list (`ANSWER_TOOLS`: no `message`, web, code, helpers or SSH, so a crafted question has nothing to leak data with) and the turn tainted from the start; the answer comes back as its own message and lands in the personal chat as a card drawn by code (`agent_ui.peer_answer`, `shared/peer-card.js`, kept on replay), delivered proactively. Files travel in parts (`files.py`, 160 KB each, SHA-256, 20 MB cap) from a copy outside the workspace, only when the answering side allowed them for that Jenny (`sendFiles`) and only those its turn marked with `peer_attach`. Unanswered questions expire after `askTtlHours` and say so. **Requests to act** (`peer_ask mode="act"`, `acting.py::PeerActs`): allowed per Jenny by `PeerConfig.act` (`off`/`confirm`/`free`, decided by the phone that acts); the turn runs in `peer:<id>:act` with all tools except `install_update`, and its writes go to the undo journal `peer-<qid>`, its helpers' to their own (noted on the request); the **gate** (`gate.py`, a ContextVar bound per turn by the loop from `_peer_act` metadata, per helper from `SubagentSpec.peer_act`, and on a reminder the request created when it fires) makes anything that leaves the phone toward an address the model picks (`web_fetch`, `browser_*`, `download_file`, network from `python_exec`) or runs a command on one of the user's servers (`ssh_*`) wait for **Allow** on a notification with `confirm` (`confirm.py`, `NotifierBridge.postPeerConfirm` → `PeerActionReceiver` → `native_input.on_native_peer_action`), and reads the level live at every action; the answer carries a code-built list of what was touched, and **Undo** (`undo_set` over the request's journals plus removing the reminders it created) is reachable from the notification, the home's Other Jennys room and the other Jenny's card (`undo` frame). **The line** (`line.py::PeerLines`, built next to the questions and reachable as `questions.lines`): the third primitive, and the only one that carries the *user's* words — «pass me Work» and from then on what they type in that chat goes to the other Jenny. Passing side (`out`): the line belongs to a chat (`websocket`/`default`, or a Telegram chat), lives in `peer_lines` (`state.sqlite`, because the gateway restarts and a forgotten line would send the next message to the wrong Jenny), and the messages are routed **by code before they become a turn** — `WebSocketChannel` for the WebUI (before the transcript, `peer.line.say` from the house), `AgentLoop._routed_to_line` for Telegram, never for `websocket`, since a message that arrived *from* a line enters there — so the model can open a line (`peer_line`) and nothing else, and `/torna` is recognised by the same code; the thread is kept in memory only, and what stays is a stub card (`agent_ui.line_stub`) plus, if the other side sends it, her own two-line summary (`line_trace`, tainted). Receiving side (`in`): allowed per Jenny by `PeerConfig.line` (off by default, read on every message), the message enters the real chat — `default` or `project:<name>` — through `WebSocketChannel.inject_user_message` as a WebUI message with origin `peer_line`, so it is a normal user turn of that session, and the dispatcher hands the finals back (`_return_line_final` → `PeerLines.on_outbound`, `line_text`). One hop only: a turn carrying `_line_peer` can't call `peer_line` or `peer_ask`; `line_move` (listed in personal and notebook chats, refusing outside a line turn) moves the line to a notebook chat. A phone-use question raised in a line turn travels to the passing phone as for a request to act (`phone_consent.py`), and is also drawn in the line's thread (`peer.line.answer`). In the house: `home-line.js` (the ⇄ key, the two-level sheet, the head, the thread) and `home-peers.js` (Settings → Other Jennys).
- **Using the phone** (`jenny/phone/`): Jenny acting in other apps, and what decides whether she may. `consent.py` is the gate the runner calls before `phone_do` (`agent/tool_execution.py`, next to the peer gate, before the tool's timeout): `tools.phone.mode` (`off`/`confirm`/`free`), one question per app per turn (Ok / Always → `tools.phone.trustedApps` / No), **a tap whose name costs** (`security/costly_words.py`, shared with the browser) **always asks, in every mode**, a password field is always refused, a reminder uses trusted apps only. The question is built by code and held by the server (`PhoneAsks`, a one-time id, wall-clock expiry); it is shown wherever the request came from — the pill and a notification (`PhonePill.kt`, `NotifierBridge.postPhoneAsk`, answered through `PeerActionReceiver` → `native_input`), Telegram inline buttons, or the other Jenny's phone (`peers/phone_consent.py`, only with `PeerConfig.phone_confirm`). `drive.py` is the visible state of a turn that is using the phone: the pill with Stop, pause on the user's touch (`PhoneActions.pause`), waking a phone that needs no credentials and putting it back to sleep, and Stop → `/stop` on that chat. Nothing done on the phone is in the undo journal: it cannot be undone, which is why it asks.
- **Places** (`jenny/session/places.py`): where a turn works — `Place(kind: main | notebook)`, ids `personal` / `nb:<name>` (the plans' ids). The main chat's pages are in `memory/wiki/`, a notebook's in its `wiki/`. One agent, one prompt (`templates/agent/place.md`) and one tool list in every place; what changes is where files are written. File tools write in the turn's place only; another notebook is changed through the tools that take `notebook=<name>` (`note`, `page`, `board`, `spawn`), and only when the user named it. Pages are never in the prompt: in hand are one line per notebook, the place's board (or a computed index of its pages) and the diary, the last two frozen per conversation (`agent/frozen_view.py`, `agent/diary.py`) so a note taken in one chat does not break the provider's cache of the others.
- **Memory** (`jenny/agent/memory.py`): the register `memory/history.jsonl` — every note (place, said/inferred, page, turn; `retract_turn` withdraws a turn's rows when it is undone) and every conversation summary — with atomic writes and fsync. `USER.md` is what Jenny keeps in hand about the user, with a ceiling (`dream.userInHandChars`): over it a note is still written, and at a close `memory_service.shelve_over_budget` moves sentences to `memory/archive/` marked `shelved` (never a pinned one, never one with no name or number to recall it by). What leaves `USER.md` is filed in `memory/archive/` (`memory_archive.py`); **recall by name** (`facts.py`) brings an archived wording back into the turn's runtime context — never the system prompt — when the user's message names something it holds and the turn lacks a detail it carries (names and numbers found by code, `anchors.py`; only the user's own turn in a personal or notebook chat, set by `_build_initial_messages`). `memory/MEMORY.md` is no longer read: `db_migration/memory_page.py` copies its sections into pages of the main chat, once, and leaves the file.
- **Dream at the close** (`jenny/agent/dream.py`): the one thing that keeps a place in order, and **not a scheduled job**. `AutoCompact.check_expired` (`agent/autocompact.py`) finds the conversations quiet for `idleCompactAfterMinutes` — and, on a slower round, the places where notes wait — and calls `AgentLoop._close_place`: one pass on that place, then the idle compaction, which cuts only below what Dream has read (`CLOSED_UNTIL_METADATA_KEY`). A pass keeps what was said and nobody noted, writes the notes waiting at the bottom of pages into their sections, and rewrites the drawers of the cards it touched — `board show` prints each out-of-date drawer as it is, so the rewrite keeps what still holds, and `write_drawer` answers with the names the new drawer dropped while the pages still say them. Then, in a notebook, **the board grows** (`agent/board_close.py`, rules in `board/grow.py`): the pages on no card are found by code and each is one closed question to the model (`board_place.md`: `CARD <id>` / `NEW <title>` / `NONE`), the code writes — five pages and two new cards a close, an answer unreadable twice leaves the page off, a provider failure waits for the next close; a notebook with three pages and no board gets its first one from one grouping call (`board_first.md`, three tries, never where the user removed the cards); the cards that changed get their drawer from one call each (`board_drawer.md`). A board that existed before this (`growsSince` missing) starts with its off-board pages marked as seen: only pages born later are placed. All of it is in the pass's undo journal and in the board's `since` list, whose rows carry the pass's turn: the home's «Since you last looked» sheet shows «Put it back as it was» under each close (`home-board.js::_sinceUndo`), which is `turn.undo` of that close and of the later ones, newest first; where the journal could not put `board.json` back — the home stamps it as seen — `grow.take_back` removes what the close added, read from those rows; in chat Jenny still changes the board only when asked. **Its confinement is `dream.build_tools`**: a closed registry (read, `note`, `page`, the board's `show`/`write_drawer`) whose writes pass `_Limits.refusal` in `prepare_call` — no helpers, no web, no code, five pages a pass, only where a note waits, only in its own place, and it stops when the user writes there again. It is a turn with its own undo journal. An automatic pass is **silent** unless it needs the user (`Outcome.needs_the_user`: a rewrite lost names or numbers — `anchors.delta` —, the model's `TELL:`, three failures): then a message built by code in that chat (`ChannelDeliverer.say_in_chat`: no notification, no Telegram copy); a pass that took something away is a card instead of a sentence (`agent/dream_card.py` → `agent_ui.dream_lost`, `home-lost.js`): what is gone in its own words, «put it back» (`turn.undo` of the pass's turn), before and after (`turn.compare`), «that's fine» (`turn.keep`, the `turn_kept` table). `/dream` always answers. The text from before of every page a pass changed is kept 30 days in `raw/replaced/`, where the place's prompt sends Jenny when the user asks to put a page back. Automatic passes run one at a time, four an hour, twelve a day per place. Until 2.0.0 this was three timed workers (`dream`, `gardener`, the board pass) and the board's envelope: their jobs are retired at start, their config keys are read and ignored but left in the file (`config/loader.py::PARKED_KEY_PATHS`), and `runtime/changed_notice.py` tells the user once.
- **Session Management** (`jenny/session/`): History persistence (`store.py`: rows of `state.sqlite`, one per message — a save writes only the messages that changed, and the in-flight turn's journal is a table next to them), context compaction and the plan probe (`plan_probe.py`: whether a notebook runs a plan, which lifts the turn's wall timeout); TTL-based auto-compaction lives in `jenny/agent/autocompact.py` (`AutoCompact`). The user conversation is a **single unified session** (`unified:default`, see `keys.py`), except that a project chat on the WebSocket channel gets its own `project:<name>` session (`session_key_for_channel`); internal work (cron, Dream) uses separate internal keys via `session_key_override` (a Dream pass is `dream:<place>:<stamp>`, and the place is read back from the key).
- **Config** (`jenny/config/schema.py`, `loader.py`, `store.py`): Pydantic-*style* configuration (`jenny/pydantic_compat/`, stdlib-only — see [`FORK_BOUNDARY.md`](./FORK_BOUNDARY.md)) loaded from `workspace/config.json` inside the project root. Supports camelCase aliases for JSON compatibility. **Every write goes through `store.mutate()`** — see the rule under [Config & security](#config--security); calling `save_config()` directly reintroduces a silent data-loss bug that no test will catch for you.
- **WebUI** (`jenny/templates/ui/`): Mobile-first HTML/JS served by the gateway, in one shell: the home (`index.html` + `home-*.js`, with the common modules in `assets/shared/`). The workshop — the technical settings — is a room of the home (`home-workshop*.js`), reached from its Settings page; until 04/12/2026 it was a second shell (`workshop.html` + `mobile-*.js`), and what is left with that prefix (`mobile-style.css`: themes, the wizard, shared widgets; `mobile-launcher.js`; `mobile-remote-access.js`) is loaded by the home. `onboarding.html` is a second, first-run document. The shell talks to the gateway over the same WebSocket used for chat, plus HTTP routes under `/api/`.
- **WebUI HTTP API** (`jenny/webui/`): The `/api/` route handlers backing the SPA (apps, settings, media, transcript, token usage, workspaces, etc.), plus gateway service/token wiring.
- **Jenny Apps** (`jenny/apps/`): Runtime for user-authored mini-apps — `manifest.py`, `executor.py`, `storage.py`, `summary.py`, `http.py`, `proxy.py`, `token.py`. See [Write a mini-app](docs/contribute/write-a-mini-app.md).
- **Command Router** (`jenny/command/`): Slash command routing and built-in command handlers.
- **Scheduler** (`jenny/cron/`): everything Jenny does later is a job in `state.sqlite` (`cron/store.py`; until 2.x `cron/jobs.json`, imported once by `db_migration/cron.py`), one-time or recurring, each labelled with where, when, what and why; a periodic check is a recurring `monitor` job. A row's fields this build does not know — written by a newer build, or by a branch with one more feature — are carried through every save (`CronJob.unknown`; the known ones are listed in `cron/service._KNOWN_KEYS`, and **whoever adds a field to `_parse_job`/`_job_to_dict` adds it there too**, or a cleared value comes back). A `zone` job fires on arrival at a place instead of at a time: `cron/zone_watch.py` reads the position in code (no model, only while a zone is armed, cadence from the distance) and makes the job due with `CronService.fire_zone`, so the timer runs it like any other (rules in `cron/zones.py`). Every time on a job is the user's clock time: when the phone changes timezone (`TimezoneWatch.kt` → `runtime/timezone_follow.py` → `CronService.follow_timezone`, also checked at start against `cron_meta`) all jobs keep their wall-clock time in the new one, with no exception. A turn started by a job may add jobs like any other turn (no restriction since 11/11/2026): what it adds is signed `payload.autonomous`, a recurring job may carry an end (`schedule.until_ms`, after which it is dropped), and every model turn a job starts is a row of `cron_wakes` — the count the home shows above the composer when the last 24 hours hold too many from jobs still on (`webui/cron_api.py::WAKES_ALERT`, `home-wakes.js`). The heartbeat (`HEARTBEAT.md`) was retired on 31/10/2026: `cron/retired_heartbeat.py` tells a user upgrading from 2.0.0, once, which of its checks stopped.
- **Skills** (`jenny/skills/`): Built-in skill definitions loaded into agent context.
- **Security** (`jenny/security/`): Workspace policy/access + network SSRF protections.

### Gateway Entry Point

- **Gateway**: `jenny/android_entry.py::run_gateway()` → `gateway_runtime._run_gateway()` (thin, patchable) → **`jenny/runtime/container.py::GatewayContainer`**, the explicit composition root that builds the whole object graph and owns runtime state (onboarding-deferred agent creation, ordered shutdown drain).
- **Runtime state**: `jenny/runtime/context.py::RuntimeContext` is the single source of truth for workspace dir / Android context / config-path override (accessors `get_workspace_path`, `get_android_context`, `get_config_path` delegate here — no scattered module globals).
- **Cron/delivery**: `jenny/runtime/cron_dispatch.py::CronDispatcher`, `jenny/runtime/delivery.py::ChannelDeliverer`.

### Decomposed subsystems (mixins/leaf modules)

Large classes are split into focused mixins/leaf modules composed via MRO (behavior-identical): `AgentLoop` ← `turn_states`/`turn_persistence`/`loop_provider`/`loop_tasks`/`loop_plan` (+ `turn_types`); `PlanDriver` ← `driver_drafting`/`driver_held`/`driver_drafts`/`driver_check`/`driver_rollback` (+ `driver_common`); `SubagentManager` ← `subagent_recovery`/`subagent_toolbox`/`subagent_prompt`/`subagent_announce`/`subagent_status`/`subagent_resume`/`subagent_stop`/`subagent_undo` (+ `subagent_common`); `AgentRunner` ← `request_execution`/`tool_execution` (+ `context_governor`, `usage_accounting`, `history_repair`, `tool_error_policy`); `OpenAICompatProvider` ← `openai_compat_parsing` (+ `openai_compat_helpers`); `AnthropicProvider` ← `anthropic_conversion`; `WebSocketChannel` ← `ws_sender` (+ `ws_parsing`); `transcript` → `transcript_store`/`transcript_recorder`/`transcript_replay`/`transcript_markdown`/`transcript_tool_events`; `ws_http` → `*_routes` families.

### Config & security

- **Never write `config.json` outside `config/store.py::mutate()`.** It reads the file *inside* the lock it writes under, so no caller can hold a stale copy; `save_config()` rewrites the whole file, so a stale copy silently erases whatever another writer just changed. Slow I/O (network, subprocess) belongs **before** entering `mutate`, never inside the callback — the lock is held for its whole duration. `mutate` also carries through keys this version's schema does not know, keeps a `.bak`, writes atomically and restores `chmod 600`; none of that happens if you bypass it. Two documented exceptions, both commented on the spot: `config/bootstrap.py` (runs before the event loop) and any wholesale restore.
- `config/schema.py::SecurityConfig` (`config.security`) is the canonical home for `restrict_to_workspace`/`ssrf_whitelist`. Only `restrict_to_workspace` is mirrored onto `ToolsConfig` for the tool layer — `ssrf_whitelist` lives on `SecurityConfig` alone, and writing `tools.ssrf_whitelist` is silently dropped. A validator migrates legacy config.
- `config/runtime_env.py` is the single layer for operational `JENNY_*` env knobs.
- Tools are registered via an explicit `TOOLS = [...]` list per module (read by `agent/tools/loader.py`); name collisions and missing `TOOLS` raise `ToolLoadError` at startup, a failing `enabled()`/`create()` disables only that tool.

## Project-Specific Notes

Working notes (plans, checklists, reviews) live in a local `.agent/` folder that is not
versioned: a clone does not have it, so never cite it from code, tests or `docs/`, and put the
reason in the comment itself. The public references are
[Security model](docs/internals/security-model.md) for the security boundaries,
[`CONTRIBUTING.md`](./CONTRIBUTING.md) for the design rules and
[`FORK_BOUNDARY.md`](./FORK_BOUNDARY.md) for what this fork keeps and drops.

- **Design boards are not in the repo.** Some code comments cite «tavole» — design boards
  such as `Quaderno.dc.html` or the artifact *Jenny UI: Utente e Operatore* — that lived
  outside the repository. Where a comment and the code disagree, the code wins. Do not go
  looking for the files, and do not cite a board as the only justification for a new decision.
- **`docs/` has a second consumer outside this repo.** The website
  (`flagdizero/jenny-site`) generates its `/docs/**` routes from these files at build
  time, deriving each page's title from the `# H1` and its sidebar position from the
  `docs/<section>/` folder. So moving, renaming or re-nesting a file under `docs/`
  changes a public URL and the site's navigation — it is not a repo-local edit. The
  content itself stays canonical here: the site holds no copy.
- **`docs/` has a third consumer inside the app.** `jenny/manual/guide/` is generated from
  `docs/{start,using,reference,internals}` by `scripts/build_manual.py` and committed, and Jenny
  reads it with `debug action=manual`; `tests/manual/test_manual.py` fails until it is
  regenerated after a docs change. `jenny/manual/maps/` (the failure maps) is written by hand.
  **So the docs are part of every change**: a change in behaviour, in a user-visible string or
  in a log line updates its page under `docs/` (and the failure map that quotes the line) in the
  same PR, then `python3 scripts/build_manual.py`. A stale page is not a cosmetic issue: on
  04/12/2026 Jenny, reading an incomplete map, told the user a reminder «was lost» when it was
  saved and notified.

## Branches and flavors

One long-lived branch, **`main`**: releases are cut from it, and every change reaches it through
a short-lived branch and a pull request (CI runs its pull-request checks only for `main`). A branch
is deleted once it lands. A change that needs another one still in review can open its pull
request against that branch, and moves to `main` when the first lands.

The Play Store and GitHub builds come from the same commit as two Gradle flavors, `play` and
`foss`. The one thing only `play` has — the encrypted copy on Google Drive — lives where the
`foss` build cannot pick it up, so that build contains **no Google library and none of its code**:

- Python and its WebUI files in **`jenny_extensions/drive/`**, a package next to `jenny/` that
  Chaquopy packages only in `play` (`android/app/build.gradle.kts`);
- Kotlin in **`android/app/src/play/`**, with `play-services-auth` as a `playImplementation`.

The core reaches an extension only through generic hooks and never names it: `jenny/extensions.py`
(periodic jobs, `/api/` routers, WebUI files served under `assets/ext/<name>/`, checks in the
health report of `debug action=report`, a free-form
`extensions` config section), `shared/extensions.js` (loaded from `/webui/bootstrap`, mounted with
the shell's hooks) and `NativeExtension.kt` (one generic bridge command, `extensionCall`).
`tests/test_extensions.py` fails if `jenny/` or `android/app/src/{main,foss}` names the Drive, and
`scripts/check_foss_apk.py` checks a built APK.

## Contribution Flow

See [`CONTRIBUTING.md`](./CONTRIBUTING.md) for contribution flow and PR guidelines.

## Code Style

- Python 3.11+, asyncio throughout.
- Line length: 100.
- Linting: `ruff` with rules E, F, I, N, W (E501 ignored).
- pytest with `asyncio_mode = "auto"`.
- Language convention: every Markdown file under `jenny/` (skills, their references, prompt templates) is English only — examples, frontmatter and `{# … #}` Jinja comments included — because the model reads them and imitates their language; `tests/skills/test_prompt_markdown_is_english.py` enforces it, and a bundled skill's localized `user_summary` lives in the i18n JSON (`skills.userSummary.<name>`). Otherwise, docstrings/comments in Italian for new code; inherited upstream code keeps English — do not translate existing text. Identifiers, log messages and commit-facing strings: English. User-facing WebUI strings are localized via i18n JSON files (`jenny/templates/ui/assets/i18n/{it,en}.json`), not hardcoded. "Identifiers" includes the WebUI's vocabulary — CSS classes, element ids, `data-*` attributes, i18n keys — and file names; the one shell is the home (`index.html`, `home-*.js`; the workshop is a room of it, `home-workshop*.js`), and the home's own pages are `HomePages`. A name that is persisted or on the wire (`config.json`, `localStorage`, an `/api/` field, an RPC, a `postMessage` type) does not change without a migration: see `RENAMED_KEYS` in `shared/mascot.js`.

## Verification Commands

Run these before committing or opening a PR:

```bash
# Lint
ruff check jenny/ jenny_extensions/ tests/

# Static type check (pyright basic, zero runtime impact; config: pyrightconfig.json)
# BLOCKING subset — must stay green (already error-clean):
npx pyright jenny/bus jenny/command jenny/db jenny/db_migration jenny/plan jenny/runtime jenny/session jenny/snapshot jenny/peers jenny/gateway_runtime.py jenny/extensions.py jenny_extensions
# Full-perimeter visibility (non-blocking; shows residual errors to tighten over time):
npx pyright || true

# Tests (one worker per core; serial `pytest -q` works too, ~7 min)
pytest -q -n auto --dist worksteal

# Full CI-equivalent check (lint + type check + tests)
ruff check jenny/ jenny_extensions/ tests/ && npx pyright jenny/bus jenny/command jenny/db jenny/db_migration jenny/plan jenny/runtime jenny/session jenny/snapshot jenny/peers jenny/gateway_runtime.py jenny/extensions.py jenny_extensions && pytest -q -n auto --dist worksteal
```

## Common File Locations

- Config schema: `jenny/config/schema.py`; **write funnel: `jenny/config/store.py`** (file fidelity — atomicity, backup, recovery — in `jenny/config/loader.py`)
- Provider base / new provider template: `jenny/providers/base.py`
- WebSocket channel + dispatcher: `jenny/channels/websocket.py`, `jenny/channels/dispatcher.py`
- Tool registry: `jenny/agent/tools/registry.py`; explicit registration lists: `TOOLS` in each `jenny/agent/tools/*.py`, read by `loader.py`
- Composition root & runtime state: `jenny/runtime/container.py`, `jenny/runtime/context.py`
- Config schema + security: `jenny/config/schema.py` (`SecurityConfig`), env knobs: `jenny/config/runtime_env.py`
- WebUI assets: `jenny/templates/ui/`
- Tests mirror the `jenny/` package structure.
