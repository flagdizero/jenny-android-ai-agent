---
title: WebSocket Protocol
source: docs/reference/websocket.md
---

# WebSocket Protocol

Jenny exposes a WebSocket server channel used by the Android WebView UI and any compatible client — this page documents the wire protocol for integrators writing their own client.

## On the Android device, this is not optional

Everything below describes the general-purpose channel as configured through `config.json`'s `websocket` object. On the shipped Android app, the runtime overrides several of these fields at startup regardless of what `config.json` says:

- The gateway binds host `127.0.0.1` and a single port, **18790**, shared by both the WebSocket upgrade and the HTTP `/api/` and `/webui/` routes — one origin for the WebView to talk to. These are the defaults of `run_gateway(data_dir, android_context=None, *, host="127.0.0.1", port=18790)`, and `run_gateway` **always** passes them on: at startup they overwrite `gateway.host`, `gateway.port`, `websocket.host` and `websocket.port` from config, on or off Android. Kotlin calls it with the defaults, so on the phone the values in `config.json` never win.
- `websocket.enabled` ends up `true` in practice: the auto-generated `config.json` created on first run writes `"websocket": {"enabled": true, ...}` explicitly, and the same override fills in `enabled: true` if the key is ever missing. The schema-level default of `enabled: false` (documented below) only applies when the gateway is started without that override — see Quick Start (page reference/websocket#quick-start-off-device--standalone-gateway).

So: the `enabled: false` default, the `8765` default port, and a custom `host` are real and correct for **off-device** use of this channel (running the gateway standalone on a workstation), but through `run_gateway` they take effect only if you pass them as `host=` and `port=`. The Android APK always ends up on `ws://127.0.0.1:18790/`. Everything else in the `websocket` object (`path`, `allowFrom`, the token and TLS fields, `streaming`) is read from `config.json` as documented.

## Features

- Bidirectional real-time communication over WebSocket
- Streaming support — receive agent responses token by token
- Secret-based authentication (single shared secret for WebSocket and HTTP APIs)
- One personal chat shared by every connection (`chat_id` `"default"`), plus one chat per project (`chat_id` `"project:<name>"`) that a connection follows only after asking for it
- TLS/SSL support (WSS) with enforced TLSv1.2 minimum
- Client allow-list via `allowFrom`
- Auto-cleanup of dead connections

## Quick Start (off-device / standalone gateway)

### 1. Configure

Add to `config.json` under the top-level `websocket` object:

```json
{
  "websocket": {
  "enabled": true,
  "host": "127.0.0.1",
  "port": 8765,
  "path": "/",
  "websocketRequiresToken": false,
  "allowFrom": ["*"],
  "streaming": true
  }
}
```

The default `host: 127.0.0.1` is intended for loopback use. External connections can be allowed by setting `host` to `"0.0.0.0"` (or `"::"`), which the config refuses unless `tokenIssueSecret` is set, and configuring `allowFrom` carefully.

Only `path`, `allowFrom`, the token and TLS fields and `streaming` are honoured from this block when you start the gateway through `run_gateway`: `host` and `port` are overwritten (see the next step), and `enabled` defaults to `true` when the key is missing.

### 2. Start the gateway

Use the same entry point the Android runtime uses, and pass the address you want:

```python
from jenny.android_entry import run_gateway
run_gateway("/path/to/data_dir", host="127.0.0.1", port=8765)
```

Note the first argument is a *data directory*, not the workspace itself — the gateway creates and uses `<data_dir>/workspace`. Passing a path that already ends in `workspace` produces a nested `workspace/workspace`.

Called as `run_gateway("/path/to/data_dir")`, with no `host=`/`port=`, it binds `127.0.0.1:18790` whatever `config.json` says — the same as the app. `host` and `port` set both the gateway and the WebSocket channel, since they share one port.

If you would rather have `websocket.host` and `websocket.port` come from `config.json`, skip `run_gateway` and call the lower-level `jenny.gateway_runtime._run_gateway(config=None)` yourself: with no overrides given, it loads the config as it is and the schema defaults (`enabled: false`, port `8765`) apply. It is a private, test-patchable function and it does none of the workspace preparation `run_gateway` does — you set the workspace (`jenny.config.paths.set_workspace_dir`) and create the config first.

You should see:

```text
WebSocket server listening on ws://127.0.0.1:8765/
```

with the host, port and path you actually ended up with (with no arguments to `run_gateway`, and on the Android device, it reads `ws://127.0.0.1:18790/`).

### 3. Connect a client

Connect to `ws://{host}:{port}{path}?client_id={id}&token={secret}` from the Android WebView or another WebSocket client. The wire protocol is described below.

## Connection URL

```text
ws://{host}:{port}{path}?client_id={id}&token={secret}
```

| Parameter | Required | Description |
|-----------|----------|-------------|
| `client_id` | No | Identifier for `allowFrom` authorization. Auto-generated as `anon-xxxxxxxxxxxx` if omitted. Truncated to 128 chars. |
| `token` | Conditional | The `token_issue_secret` value. Required when `websocketRequiresToken` is `true` (the default). |

## Wire Protocol

All frames are JSON text. A server frame names itself with an `event` field; a client envelope with a `type` field.

### Server → Client

**`ready`** — sent immediately after connection is established:

```json
{
  "event": "ready",
  "chat_id": "default",
  "client_id": "alice",
  "conn_id": "3f9c0a7e5b1d4c2a8e6f0b9d7c5a3e1f"
}
```

`chat_id` is the personal chat, which the connection is already subscribed to. `conn_id` is a
random id the gateway gives this one connection; it is how a `ui_query` (below) targets the
connection that sent a turn rather than every client of the chat.

**`message`** — full agent response:

```json
{
  "event": "message",
  "chat_id": "default",
  "text": "Hello! How can I help?",
  "media": ["/data/…/workspace/out/chart.png"],
  "media_urls": [{"url": "/api/media/…", "name": "chart.png", "kind": "image", "path": "/data/…/workspace/out/chart.png"}]
}
```

`media` (local filesystem paths) and `media_urls` (one signed, fetchable URL per attachment,
with `kind` `image`/`video`/`file`) are present only when the reply has attachments;
`media_urls` leaves out a path the gateway could not sign. Other optional fields: `origin` (the
channel the turn came from, e.g. `"telegram"`), `latency_ms`, `tool_events`, `agent_ui`,
`session_boundary: true` (after `/new`: the client draws a separator instead of a bubble),
`error: {"kind": "<kind>"}` (the turn ended in a model error; `text` is already the message for
the user, in the agent's language, saying what to do — `kind` is one of `connection`, `timeout`,
`auth`, `rate_limit`, `server`, `credit`, `generic`; it is persisted in the transcript and comes
back as `error` on the replayed message) and
`kind` — `"tool_hint"` or `"progress"` for an interim activity line rather than an answer.

**`user`** — a user message that entered from another channel (e.g. Telegram), echoed to the
subscribers of that chat so an open view shows it live:

```json
{"event": "user", "chat_id": "default", "text": "Remind me at 6", "origin": "telegram"}
```

With attachments it also carries `media_paths` and `media_urls` (same shape as in `message`).

**`delta`** — streaming text chunk (only when `streaming: true`):

```json
{
  "event": "delta",
  "chat_id": "default",
  "text": "Hello",
  "stream_id": "s1"
}
```

**`stream_end`** — signals the end of a streaming segment:

```json
{
  "event": "stream_end",
  "chat_id": "default",
  "stream_id": "s1"
}
```

**`reasoning_delta`** — incremental model reasoning / thinking chunk for the active assistant turn. Mirrors `delta` but targets the reasoning bubble above the answer rather than the answer body:

```json
{
  "event": "reasoning_delta",
  "chat_id": "default",
  "text": "Let me decompose ",
  "stream_id": "r1"
}
```

**`reasoning_end`** — close marker for the active reasoning stream. WebUI uses this to lock the in-place bubble and switch from the shimmer header to a static collapsed state:

```json
{
  "event": "reasoning_end",
  "chat_id": "default",
  "stream_id": "r1"
}
```

Reasoning frames only flow when the channel's `showReasoning` is `true` (default) and the model returns reasoning content (DeepSeek-R1 / Kimi / MiMo / OpenAI reasoning models, Anthropic extended thinking, or inline `<think>` / `<thought>` tags). Models without reasoning produce zero `reasoning_delta` frames.

**`runtime_model_updated`** — broadcast when the gateway runtime model changes, for example after `/model <preset>`:

```json
{
  "event": "runtime_model_updated",
  "model_name": "openai/gpt-4.1-mini",
  "model_preset": "fast"
}
```

`model_preset` is omitted when no named preset is active. The frame can also carry a `provider` field (the name of the active provider entry), present only when the gateway knows it. WebUI clients use this event to keep the displayed model badge in sync across slash commands, config reloads, and settings changes.

**`subagent_status`** — snapshot of the background subagents, pushed on every state transition (and, at most every 5 seconds, at the end of an iteration, so `last_tool` and `elapsed_s` stay fresh) to the chat that spawned them, and scoped to that chat's session (a project chat sees its own subagents, the personal chat its own; work started by silent internal turns publishes nothing):

```json
{
  "event": "subagent_status",
  "chat_id": "default",
  "running": [{
    "task_id": "d2ee4342", "lineage_id": "aa94c60b", "attempt": 1,
    "label": "fix parser", "agent_type": "coder", "state": "running",
    "phase": "awaiting_tools", "iteration": 2,
    "elapsed_s": 12.5, "idle_s": 0.5, "last_tool": "grep"
  }],
  "recent": [{
    "task_id": "822ead40", "lineage_id": "b202f4e6", "attempt": 1,
    "label": "price research", "agent_type": "researcher", "state": "failed",
    "stop_reason": "error", "result_summary": "page not reachable",
    "ended_at": 1785841304.462998, "can_restart": true
  }]
}
```

`state` is one of `running`, `done`, `failed`, `cancelled`, `stalled`; `recent` is newest-first and capped at 10 entries. `idle_s` is seconds since the last observed sign of progress — it is what distinguishes a subagent stuck for four minutes from one working for four minutes. `can_restart` reflects the cap on *automatic* restarts only: a human pressing Relaunch is never refused.

The frame is a recomputable refresh hint — it is never persisted to the transcript and never retried, since the next snapshot replaces it. The same payload is served verbatim by `GET /api/subagents`, which is how the WebUI panel comes back after a page reload instead of waiting for the next transition; pass `?session_key=` (`websocket:default` or `project:<name>`) for the same per-chat scope the frame has. `POST`-style actions ride on GET like every other gateway route (see the transport constraint in Write a mini-app (`contribute/write-a-mini-app.md`)): `GET /api/subagents/<task_id>/restart` (always a manual relaunch) and `GET /api/subagents/<task_id>/cancel`.

**`work_status`** — **removed.** It carried the progress of the two timed jobs (the gardener, a Dream cycle started by hand); both are gone (see The gardener (page using/gardener)), and so are the frame and `GET /api/work`. Dream answers with an ordinary `message` when it has finished. A message in an older transcript may still carry a `work_id` field; it is drawn like any other.

`GET /api/subagents/<task_id>/digest` serves the condensed "what did it do" of one subagent, for the block the chat shows under its result: `{"task_id", "events", "count", "source"}`, up to 300 events. `source` says how complete it is — `"digest"` is the persisted, immutable one written when the subagent finished, `"live"` is a preview built from the running subagent's activity (it will change), and `"none"` means there is nothing to show (empty `events`, never a 404). Unlike `/activity`, it has no cursor.

**`subagent_activity`** — the fine-grained activity of one subagent, sent **only** to the
connections that asked for it with `subagent_watch` (see Client → Server (page reference/websocket#client--server)):

```json
{
  "event": "subagent_activity", "chat_id": "default", "task_id": "d2ee4342",
  "events": [{"seq": 41, "ts": 1785841290.1, "kind": "tool_end", "name": "grep",
              "call_id": "call_1", "status": "ok", "summary": "grep parser.py: 3 matches",
              "duration_ms": 120}],
  "since_seq": 40, "first_seq": 41, "last_seq": 41, "latest_seq": 41,
  "dropped": 0, "gap": false, "initial": true
}
```

The reply to a watch comes at once, even when empty (`latest_seq: 0` means nothing has
happened yet), and carries `initial: true`: the client replaces its list instead of appending.
After that the gateway pushes new events about every 0.4 s while someone is watching, at most 40
per frame. `gap: true` means the window does not start right after `since_seq` — events were
lost — and the client should resync with `GET /api/subagents/<task_id>/activity`, which serves
the same shape. Never persisted. A frame that fails to send is not retried as such, but that
watcher's cursor does not move, so the next tick sends the same events again.

**`subagent_unwatched`** — a watch ended: `reason` is `"client"` (the answer to
`subagent_unwatch`) or `"watch_limit"` (a connection watches at most 3 tasks, and the oldest
watch was dropped to make room):

```json
{"event": "subagent_unwatched", "task_id": "d2ee4342", "reason": "client"}
```

**`attached`** — confirmation for `attach` inbound envelopes, with the chat the connection is
now subscribed to (see The shared chat (page reference/websocket#the-shared-chat)):

```json
{"event": "attached", "chat_id": "project:garden"}
```

**`detached`** — confirmation for a `detach` envelope: the connection no longer receives that
project chat's frames. Sent only for a project chat; the personal chat cannot be left:

```json
{"event": "detached", "chat_id": "project:garden"}
```

**`ui_query`** — the gateway asks one connection what is on its screen (the agent's `ui_view`
tool). Sent only to the connection that sent the turn (by `conn_id`), never fanned out; the
client answers with a `ui_result` frame carrying the same `correlation_id`, within 6 seconds:

```json
{"event": "ui_query", "correlation_id": "uiq-5d0c9b2e7a4f41c6b8e3a1f0d2c4b6a8"}
```

**`turn_end`** — the turn is over; `latency_ms` is present when it was measured:

```json
{"event": "turn_end", "chat_id": "default", "latency_ms": 4210}
```

**`goal_status`** — a turn started or finished, as a wall-clock hint for the UI. Sent only to
subscribers of that chat, and never retried: it is an idempotent refresh hint, so the next
status simply replaces a pending one. `started_at` appears only with `"running"`. The name is
historical — it comes from the sustained goal, removed in November 2026 — and the frame is about
every turn:

```json
{"event": "goal_status", "chat_id": "default", "status": "running", "started_at": 1756640000.0}
```

**`mascot_mood`** — how Jenny feels about the reply she just gave, for the on-screen mascot,
read by the server from the emoji in that reply (no model request). Sent after `turn_end`, only to subscribers of that chat, never retried and never persisted: the
next turn replaces it, and a reload starts from a neutral face. `mood` is one of `happy`, `sad`,
`angry` — the three expressions that exist as artwork (a neutral verdict sends nothing). `turn_id` is present when the turn had
one, so the client can drop a reaction to a reply that is no longer the latest. Off with
`agents.defaults.mascotMood: false` (see Configuration (page reference/configuration)):

```json
{"event": "mascot_mood", "chat_id": "default", "mood": "happy", "turn_id": "webui:A"}
```

**`file_edit`** — one or more file edits made during the turn, with their line counts. Also
appended to the transcript, so a reload replays it:

```json
{"event": "file_edit", "chat_id": "default", "edits": [{"path": "SOUL.md", "added": 2, "deleted": 1, "status": "done"}]}
```

**`app_data_changed`** — a Jenny App's stored data changed, so an open app iframe should
refresh itself. Broadcast to every connection, not just one chat's subscribers:

```json
{"event": "app_data_changed", "slug": "notes"}
```

**`apps_list_changed`** — an app was installed, removed or edited; the Apps view should
re-read the list. Broadcast, and carries no payload beyond the event name:

```json
{"event": "apps_list_changed"}
```

**`plan_changed`** — a step-by-step plan changed (proposed, approved, a step opened or
closed, paused, blocked, stopped, rolled back), or a planning started or ended in its place;
the plan card reads it again with `plan.get`. Broadcast, with the place (`nb:<name>` for a
notebook, `personal` for the personal chat), the notebook (`null` for the personal chat) and the
plan (`plan_id` is `""` when a planning starts or ends and the place has no open plan yet):

```json
{"event": "plan_changed", "notebook": "garden", "plan_id": "p_3f9a0c12bb47", "place": "nb:garden"}
```

**`board_changed`** — a notebook's board changed from outside the board's own commands (a helper
editing the notebook, an app placed or a cron tied to a card, a Dream pass); an open board of
that notebook reads itself again. Broadcast:

```json
{"event": "board_changed", "notebook": "garden"}
```

**`error`** — soft error for malformed inbound envelopes. The connection stays open. `detail`
is human-readable, `reason` is the stable token for a client to branch on (`missing_content`,
`unknown_type`, `invalid_task_id`, `invalid_project_name`, or — with `detail: "image_rejected"`
— one of `malformed`, `decode`, `size`, `too_many_images`, `too_many_videos`, `too_many_files`):

```json
{"event": "error", "detail": "missing content", "reason": "missing_content"}
```

**`rpc_result`** — the single reply to an `rpc` request, correlated by `id`. See
Commands (rpc) (page reference/websocket#commands-rpc):

```json
{"event": "rpc_result", "id": "rpc-9f2a", "ok": true, "result": {"path": "SOUL.md", "bytes": 4213}}
```

**`pong`** — the answer to a `ping` envelope, with no other fields. It proves the socket is still
alive end to end, which a WebSocket-level ping (sent only by the server, invisible to page
JavaScript) cannot prove to the browser:

```json
{"event": "pong"}
```

### Client → Server

Every client frame is a **typed envelope**: a JSON object with a string `type` field. A frame without one (plain text, or `{"content": ...}`) gets `{"event":"error","reason":"untyped_frame"}` and reaches nothing; a blank frame is ignored.

| `type` | Fields | Effect |
|--------|--------|--------|
| `attach` | `chat_id` | Subscribe the connection to a chat, e.g. a project's, or again after a reconnect. Replies with `attached`. |
| `detach` | `chat_id` | Stop following a project chat (`"project:<name>"`). Replies with `detached`. Anything else — the personal chat, a missing or unrecognised `chat_id` — is ignored with no reply. |
| `message` | `content`, `chat_id`, `media`, `webui`, `turn_id`, `readonly`, `plan`, `plan_revise` | Send a user message on that chat, subscribing the connection to it if it was not already. |
| `subagent_watch` | `task_id`, `since` | Start receiving `subagent_activity` frames for that subagent, from the event after `since` (default `0`). An unknown task is not an error: the answer is an empty window and the watch stays. |
| `subagent_unwatch` | `task_id` | Stop them. Replies with `subagent_unwatched`. Idempotent. |
| `ui_result` | `correlation_id`, `payload` or `error` | Answer a `ui_query`. `payload` is a JSON object of at most 256 KB (the WebUI sends `{view, drawer, html, app?}`); `error` reports that the client could not collect it. An answer from a connection other than the one asked, or for an unknown or expired `correlation_id`, is dropped. |
| `rpc` | `id`, `method`, `params` | Run a gateway command and reply with `rpc_result`. See Commands (rpc) (page reference/websocket#commands-rpc). |
| `ping` | — | Replies with `pong` and nothing else. The WebUI sends it every 25 s, and when its tab becomes visible again, only when it was opened from another device (not over loopback): a socket left half-open by a dropped Tailscale tunnel looks `OPEN` to the browser, and only a frame sent on it finds out. No answer within 10 s and the WebUI drops the socket and reconnects. |

**`chat_id`** (in `attach`, `detach` and `message`) picks the conversation: `"project:<name>"`
is that project's chat, and anything else — missing, `"default"`, an unknown string — is the
personal chat. A project-shaped id whose name cannot be a project (letters, digits, `.`, `_`, `-`,
at most 64 characters, starting with a letter or digit) is refused with an `error` whose `reason`
is `invalid_project_name`, and nothing is attached or written.

**`message` fields.** `content` is a required string; it may be empty only when `media` is
present. `media` is a list of `{"data_url": "data:<mime>;base64,…", "name"?: "photo.jpg"}`
items, decoded and saved by the gateway before the turn starts: at most 4 images (PNG, JPEG,
WebP, GIF; 8 MB each), 1 video (MP4, WebM, QuickTime; 20 MB) and 4 other files (20 MB each). If
one item fails, nothing is kept and the answer is an `error` with `detail: "image_rejected"`.
`webui: true` plus an optional `turn_id` mark the message as sent by the WebUI, and
`readonly: true` runs that one turn with the workspace read-only (any other value is ignored).
`plan: true`, on a notebook's chat (`"project:<name>"`) or — with `agents.defaults.orchestratorMode`
on — the personal chat, starts a planning: read-only
whatever `readonly` says, and Jenny answers with a step-by-step plan for the user to approve
instead of doing the job; `plan_revise: "<plan id>"` asks for a new version of a proposed plan.
A planning can take several turns — Jenny looks at the notebook and may ask up to three questions
first — and while it lasts **the server** treats every message sent on this channel to that chat
as part of it, read-only, with or without `plan: true` (a message that reaches the personal chat
from Telegram, the floating bubble or a notification reply stays an ordinary turn) (the WebUI keeps sending it while the Plan button is on:
it continues the planning going on, and opens a new one only if there is none). It ends when Jenny proposes the plan, with
`plan.cancel_drafting` (turning the Plan button off), with `/stop`, or after 12 hours without a
turn; `plan.get {place}` says whether one is going on (`drafting`).

```json
{"type": "message", "chat_id": "project:garden", "content": "What did we plant in May?", "webui": true}
```

See The shared chat (page reference/websocket#the-shared-chat) for the full flow.

## Commands (rpc)

Operations that carry **content** — the text of a file, a free-text note — travel on this
channel, not on `/api/`. The HTTP surface is served from the WebSocket handshake hook, which
never reads a request body: its parameters can only ride the query string or a header, where
they are capped at 8192 bytes per line and restricted to ISO-8859-1 (a browser refuses to
put an emoji in a header at all). A WebSocket frame is framed and UTF-8, so a file with
emoji in it goes through unchanged.

Two more kinds of operation travel here for the same reason — the query string is the only
other place their parameters could go. Writes to the workspace (delete, rename, copy), which
a read-only `/api/` surface should not carry; and settings that carry a secret (a provider's
API key — the first one too, from onboarding —, the Telegram bot token, an SSH password),
which in a request line would end up in access logs and anywhere a URL is logged.

Request:

```json
{"type": "rpc", "id": "rpc-9f2a", "method": "workspace.write",
 "params": {"path": "SOUL.md", "content": "# Who I am\n…"}}
```

Reply — always one `rpc_result` per request, correlated by the opaque `id`:

```json
{"event": "rpc_result", "id": "rpc-9f2a", "ok": true, "result": {"path": "SOUL.md", "bytes": 4213}}
```

```json
{"event": "rpc_result", "id": "rpc-9f2a", "ok": false,
 "error": {"code": "too_large", "message": "file too large to save (1300000 > 1000000 bytes)"}}
```

Error codes: `bad_request`, `forbidden`, `not_found`, `too_large`, `conflict`, `name_taken`, `unavailable`, `busy`, `bad_state`, `plan_running`, `rollback_failed`, `gone`, `internal`.
`name_taken` means the name asked for already belongs to something else (today: a notebook's new name is already a folder's or a conversation's).
`conflict` is the only one that is not about the request but about the world: the request was fine, and the world moved underneath it — the file changed since the client read it (`page.write`, `workspace.write` with a `base`), or Jenny is still writing in that notebook (`project.rename`, `project.delete`). A client that gets it should not correct what it sent: re-read, or try again once she has finished.
`busy` and `bad_state` come from the `plan.*` commands: Jenny is working in that notebook right now (a turn or a helper in flight — try again in a moment), or the plan is not in a state where that command applies.
`plan_running` means the notebook is held by a plan that has started and is not closed yet (running, pausing, paused or waiting for an answer): until it finishes, or is stopped, nothing the user does writes in it — `page.write`, the `board.*` writes (`board.seen` and `board.preview` excepted), `project.rename`, `project.delete`, and the `workspace.*` writes on a path inside it; nor does rolling back an older plan of the same notebook. Jenny's own file tools refuse to write in it too, from any conversation other than that notebook's. So whatever changes in it while the plan runs is the plan's work, noted in the undo journals of the plan and of its helpers, which is what lets it be rolled back.
`rollback_failed` means a rollback (or its undo) started and stopped halfway, for a disk error: the notebook is partly back, `plan.rollback_failed` on the plan says so, and asking again is safe — what was already put back counts as "already as it was".
`gone` means what the request named is no longer valid: today the «Unlock and redo» button of a moderator card that expired, was already pressed, or was overtaken by a later message (`moderator.unlock`), or a rule already removed (`moderator.rules.remove`). There is nothing to retry.
A frame whose `id` is missing or malformed is dropped with a log line — there is nothing to
correlate a reply to.

| `method` | `params` | Effect |
|----------|----------|--------|
| `workspace.write` | `path`, `content`, `base` | Write a workspace text file (1 MB cap). `base`, optional, is the text the editor opened: if the file changed underneath (line endings aside), the answer is `conflict` and nothing is written. For the live `config.json` it is required, the save goes through the configuration store, and the reply carries in `content` the text now on disk — the base of the next save. Honours `workspace.enabled` / `workspace.allow_write`. |
| `workspace.delete` | `path` | Delete a workspace file or folder (the file manager's Delete). A symlink is removed as a link, never followed. Refused with `forbidden` for the workspace root, `wikis/` and any folder that holds notebooks (a notebook goes with `project.delete`). Honours `workspace.enabled` / `workspace.allow_delete`. |
| `workspace.rename` | `old_path`, `new_path` | Rename or move a workspace file or folder. Never over something that exists (`name_taken`, except a change of case only), never a notebook folder or an ancestor of one (that is `project.rename`). A symlink is renamed as a link. Honours `workspace.enabled` / `workspace.allow_write`. |
| `workspace.copy` | `path`, `dest` | Copy a workspace file or folder. Without `dest` the copy goes next to the original under a free name (`note (copy).md`). Never over something that exists. Refused with `forbidden` for the workspace root (next to it is outside the workspace) and any folder that holds notebooks, and with `bad_request` for a folder copied into itself. Honours `workspace.enabled` / `workspace.allow_write`. |
| `soul.rules.write` | `content` | Save the user's standing rules (2 000-character cap) and re-project them into the marked block in `SOUL.md`. Honours the same workspace flags. |
| `page.write` | `wiki`, `page`, `content`, `base` | Save a notebook page edited by hand from the reader. `base` is the markdown the editor opened on: if the file changed underneath, the answer is `conflict` and nothing is written. Honours `wiki.enabled` plus the same workspace flags. |
| `project.create` | `name`, `seed` | Create a project chat with its seed instruction. Both are required and whitespace-collapsed. |
| `project.greet` | `name`, `lang`? | Jenny's first message in a notebook just created, asked once its chat is open: a short greeting written by the model from the notebook's name and scope line, in `lang` (`it`/`en`, default the configured language). It reaches the chat as a normal message of hers and is saved in the conversation. Only on an empty conversation, and dropped if the user wrote meanwhile: then the reply is `{greeted: false, reason}`. Without a model, or when it fails or takes more than 15 seconds, a fixed sentence is written instead. Replies `{greeted, fallback, text}`; `not_found` for a notebook that does not exist. |
| `project.delete` | `name` | Delete a project chat and its session. Refused with `conflict` before anything is touched while something is still writing under that notebook (a turn, a subagent started there, a Dream pass, the autocompact), and with `bad_request` if the name is no project. A home page pinned to it goes with it. |
| `project.rename` | `name`, `new_name` | Rename a project: its folder first, then its chat follows (the same order as a folder renamed by hand, which the gateway already knows how to finish after a crash). Refused before anything is touched if the new name would not open (`bad_request`), is already taken by a folder or a conversation (`name_taken`), or the old name is not a notebook (`not_found`), and with `conflict` while something is still writing under either name (a turn, a subagent started there, a Dream pass, the autocompact). A home page pinned to it follows the new name, and so do its scheduled jobs — their place on the board and the chat they deliver to; their ids are in `moved_crons`. |
| `home.pages.set` | `pages`, `order` | Save the home pages: the whole list of added pages (`{id, kind, ref}`, at most 8, unique ids) and the order of every page, fixed ones included — each exactly once, or the answer is `bad_request` and nothing is written. Replies `{ok, pages, order}`. The list is read with `GET /api/home/pages`, which answers `{pages, order, fixed, max, kinds}`. |
| `home.apps.hide` | `package`, `hidden` (default `true`) | Hide an Android app from the drawer, or put it back with `hidden: false`. One app per call; the list is read and written under the config lock, so two quick taps on two apps do not undo each other. A package name that is not shaped like one is `bad_request`, and so is a 501st hidden app. Replies `{ok, hidden}` with the list as saved (`config.home.hiddenApps`). The list also comes with `GET /api/webui/android-apps`, as `hidden` next to `apps`. |
| `settings.provider.models` | `provider`, `format`, `api_base`, `api_key` | List a provider's models, also for a provider not saved yet (onboarding and the provider card ask with the key just typed). Read-only: the configuration is not touched. Replies `{status, message, model_count, …}`. |
| `settings.provider.update` | `name`, `format`, `api_base`, `api_key`, `ca_bundle`, `ca_bundle_clear` | Create or update a provider with its API key, then hot-reload the active provider. |
| `settings.provider.add` | `name`, `format`, `api_key`, `api_base`, `model`, `skip_probe` | Add a **new** provider from the home, after a short test question to `model`, the same one onboarding asks. It never overwrites: a name in use replies `{ok: false, error: "name_taken"}`, and a test that fails replies `{ok: false, probe: <kind>}`. In both cases nothing is written. `skip_probe` saves without the question, but a provider that cannot be built still replies `probe: "config"`. On success it replies `{ok: true, …settings}`. The active provider does not change: switching to the new one is a separate settings update. `format` must be `openai_compat` or `anthropic`, and an empty `api_base` means that format's default. |
| `telegram.save` | `token` | Save the Telegram bot token (checked with `getMe`) and restart the channel. |
| `ssh.host.save` | `alias`, `host`, `port`, `username`, `auth`, `password`, `description`, `job_log_dir` | Create or update an SSH host. A missing `password` keeps the saved one. |
| `onboarding.save` | `provider_name`, `format`, `api_key`, `api_base`, `model`, `bot_name`, `bot_icon`, `locale` | The first-run setup: save the provider with its API key, the model and Jenny's name, then wake the agent that was waiting for it and write the welcome message into the conversation. Replies `{status, chat_id, welcome_message}`. A missing provider or model is `bad_request` and nothing is saved. |
| `apps.delete` | `slug` | Move an app to the trash, data included, and take away the home page that led to it. Replies `{deleted, trashed}`, where `trashed` is the trash entry `apps.restore` takes. `not_found` when there is no such app. |
| `apps.trash` | — | The app trash, newest first: `{trash: [{id, slug, name, at, records}]}`. Deleting an app moves its folder here, data included. |
| `apps.restore` | `id` | Put an app back from the trash (`id` is the trash entry). `conflict` when an app with that slug exists again. |
| `apps.purge` | `id` | Delete a trash entry for good, data included. The only way an app's files are erased. |
| `apps.secret.status` | `slug` | The secrets an app asks for in its manifest (`secrets`) and whether each one is set: `{secrets: [{name, host, label, mail, set, items?}]}`; a `mail` secret lists its mailboxes in `items` (`{id, label, address, host, port, user}`). Never a value. `not_found` when the app does not exist. The app's own screen reaches these three through the house (`jenny.secrets`), always for itself. |
| `apps.secret.set` | `slug`, `name`, `value`; for a `mail` secret also `address`, `host`, `port`?, `user`?, `label`? | Give an app one of the secrets it asks for. The gateway keeps it outside the workspace and the backups; a request key goes only to the host the manifest names for it, a mailbox password only to the server given with it. For a mailbox the gateway first logs in (over TLS) and saves only if that works: `forbidden` when the server refuses the login, `unavailable` when it cannot be reached, `bad_request` for what cannot be a mailbox or an address an app may not reach, `busy` after 5 tries in a minute for that app. The same address again replaces that mailbox. Neither the app's code nor the model reads a value back. Replies with the new status. |
| `apps.secret.clear` | `slug`, `name`, `id`? | Take a secret away from an app; with `id`, one mailbox of a `mail` secret. Replies with the new status. |
| `plan.get` | `id`, `place` or `notebook` | A step-by-step plan: `{plan}`, its stored record (`place`, `notebook`, `status`, `steps`, …) plus `done` (steps behind it, done or skipped), `total` (cut steps excluded), `current_step_id`, `can_rollback`, `can_undo_rollback`, and `rollback_failed` (`{at, kind, error, applied?, total?}`) while a rollback that stopped halfway has not been retried. The record carries `coverage` (`[{id, item, have, missing, strategy, why}]`, `id` being `c1`…`cN` by position, `strategy` one of `notebook`, `web`, `ask`, `leave`: how each item the job needs is covered), `assumptions` (`[string]`: what Jenny decided on her own; approving approves them), `steps[].done_when` (each step's "done" criterion), `steps[].covers` (the coverage ids a `research` step looks up) — all empty for a plan written before them — and `blocked: {step, question, reason, at, kind}` while it waits: `kind: "question"` is a question for the user. A row written before 14/12/2026 may say `kind: "drafts"` (the step left changes as drafts): reading the plan releases it — the step closes as discarded and the plan goes on, or the question that waited behind the drafts becomes the block. With `place` (`nb:<name>` or `personal`; `notebook: <name>` is the same as `place: nb:<name>`): that place's open plan, or its most recent closed one, or `plan: null`, and next to it `drafting: {since, revise, reads} \| null` — the planning going on there (`revise`: the plan being reviewed, or `null`; `reads`: how many times Jenny has read the notebook since it started) — and `enabled`: whether that place can have plans at all (always for a notebook; for the personal chat only with `agents.defaults.orchestratorMode` on). |
| `plan.list` | — | The open plans of every place, for the badge on a notebook's cover: `{plans: [{id, notebook, place, status, title, done, total, updated_at}]}`. |
| `plan.full` | `id` | The full plan, read-only: `{title, coverage, assumptions, steps: [{id, title, detail, kind, status, tag, done_when, covers}]}`. `detail` is what Jenny reads when the step opens. |
| `plan.cancel_drafting` | `place` or `notebook` | End the planning going on in that place (the Plan button turned off, or "Cancel the plan"): the next message is an ordinary one. `{cancelled}` is `false` when there was none. Emits `plan_changed`. |
| `plan.approve` | `id`, `version`, `cut` | Approve a proposed plan, without the steps listed in `cut`: the first step opens, and from then on every file written for the plan is noted in its undo journals. `conflict` when `version` is not the one shown (Jenny wrote a newer one), `busy` while a turn or a helper is running there. No tool of the model can call this. |
| `plan.discard` | `id` | Throw a proposal away. |
| `plan.pause` | `id` | Pause after the current step. While paused, the notebook's chat is read-only. |
| `plan.resume` | `id` | Cancel a pause that has not arrived yet, or open the next step (`busy` while a turn runs there). |
| `plan.stop` | `id`, `then` | Stop now: the turn and the helpers at work there are cancelled, the current step is `interrupted`. `then: "rollback"` goes on with `plan.rollback` and replies its `report` — or `rollback_error: {code, message}` when the plan stopped but the rollback was refused (ask again with `plan.rollback`). A `/stop` typed in that notebook's chat is a stop with `then: "keep"`. |
| `plan.answer` | `id`, `text` | Answer the question of a blocked plan: it runs again, and `text` is posted in the chat as the user's message. A message typed in that chat while the plan is blocked counts as the answer too. |
| `plan.step_files` | `id`, `step` | What one step changed: `{added, changed, removed, groups: {path: group}}` (paths in the notebook, or in the workspace for a personal plan), from the rows of the plan's undo journals written for that step. `bad_state` while the step has not finished. |
| `plan.changes` | `id` | What the whole plan changed: `{added, changed, removed, groups: {path: group}}`, from all the rows of the plan's undo journals (the plan's own and its helpers'). Groups, in a notebook: `pages`, `sources`, `board`, `other`, `journal`; for a personal plan: the name of each notebook touched, `apps`, `other`. |
| `plan.rollback_preview` | `id` | What going back would do, without doing it: `{report, expect_end}`. `report` lists the paths `restored`, `removed`, `already` as they were, `left` (changed after the plan: not touched), `kept`, `excluded` (the journal never goes back), with `counts` and per-group counts in `groups`. `report` also carries `group_of` (`{path: group}`) and `keepable` (the groups `keep` may name). `expect_end` is a token of the state of the files this summary was computed on. Only for a plan `done` or `stopped`. |
| `plan.rollback` | `id`, `keep`, `expect_end` | Put the files the plan changed back as they were before it, except the groups in `keep`, and only where a file is still as the plan left it. `expect_end` is the one the preview returned: the rollback computes the token again, and if it is another one (the files changed since the summary), or Jenny is working there, the answer is `conflict` and nothing is touched. Scheduled jobs and Jenny App data created during the plan are not files, and stay. Replies `{report, discarded_drafts}`: the plan's drafts still waiting for approval are thrown away with the rollback (`[{id, target}]`), so they cannot bring back part of the work just undone. Jenny reads a line about it in her next turn, and a `[system]` line goes at the end of the notebook's journal. |
| `plan.undo_rollback` | `id` | Undo the rollback: the files go back as the plan had left them, where nothing changed since. Replies `{report}`. |
| `moderator.unlock` | `token`, `always`? | The «Unlock and redo» button of a moderator card (`agent_ui.moderator_stop`, delivered after a reply in which the moderator stopped something): the actions on the card go through once, and a user turn opens in the chat of that reply — the home's, or Telegram when the reply went there — whose text is a line written by the code («Unlocked: …. Do it again.»). A card of a stopped reminder carries `reminder: {name, at}` (the reminder's name, and the time of its run in milliseconds) and lasts 24 hours: its button opens no turn in chat, it grants the actions to the next run of that reminder and runs it at once (if the reminder no longer exists, it opens the turn in its chat as above). With `always: true` it is «Always unlock»: first it saves the rules the card offered in its `always` list (`[{label, rule}]`, decided by the code when it made the card — never anything the client sends), then it does the same; a card with an empty `always` list saves nothing. `gone` when the token is no longer valid (expired, already used, or the user wrote something else after it): no turn opens and no rule is saved. No tool of the model can call this. |
| `moderator.rules.list` | — | The «Always unlock» rules, for Settings. Replies `{rules: [{id, kind, label, rule, origin, made_at, used_at, uses}]}`: `kind` is `web`, `ssh`, `app` or `app_send`; `label` a short phrase for the kind («Reading from a site»); `rule` what it covers, as the card showed it (`GET example.org/api/chats/…`); `origin` a line written by the code on where it was made («From the chat», «From the notebook Plants», «From the reminder «Sorting»», or «From a reminder» once that reminder is gone); `made_at` and `used_at` in epoch milliseconds (`used_at` is `null` for a rule never used); `uses` how many actions it let through. No tool of the model can read the rules. |
| `moderator.rules.remove` | `id` | Remove a rule: from the next action the moderator looks at what it covered again. Replies `{ok: true}`; `gone` if there is no rule with that `id`. |
| `places.list` | `notebook` | The places sheet: where the apps placed in the notebook wait for the user. Replies `{places: [{app, appName, key, name, near, label, state, address, kind, pinned, extent, map, armed, seen}]}` — `state` is `found`, `missing` or `pending`; `extent` is `outline` (the whole place, from its outline or its line), `street` (the whole street, by name) or empty (a circle around the point); `map` opens the point on a map; `armed: false` is a place the app does not wait at yet; `seen` says the user has been there. |
| `places.search` | `notebook`, `app`, `key`, `query`? | "It is not there": what the map gives for another name or an address of that place, searched around the town it is looked up near. Replies `{places: [{name, address, lat, lng, kind, country, street}]}`. `unavailable` on a phone without a geocoder. |
| `places.set` | `notebook`, `app`, `key`, `place` | Set the point of that place to `place` (one of those found), or with `place: null` have the map look it up again. The arrival zone follows. Replies like `places.list`. |
| `places.here` | `notebook`, `app`, `key` | "I'm here": the app does what it would have done on seeing the user arrive, and may wake Jenny. Replies like `places.list`; `bad_state` when the app no longer waits there. |
| `board.seen` | `wiki`, `card` | Record that the user looked: the notebook's board (no `card`), or one card's drawer. Drives the "since you last looked" row and the blue dots. A notebook without a board is a no-op. |
| `board.move` | `wiki`, `kind`, `id`, `x`, `y` | Move a card (`kind: card`), or something hanging from a card, `id` being the card's: its sticky note of reminders (`kind: postit`), its label of automations (`kind: auto`), its lilac note of the user's notes (`kind: notes`) or its gallery of photos (`kind: photos`). With `id: ""`, `postit` and `auto` move the free sticky note and the free label of the whole notebook. It goes to `x`,`y` percent of the board. The position becomes the user's, and Jenny never moves it again. |
| `board.card.add` | `wiki`, `title`, `near`?, `glyph`?, `app`?, `link`? | Make a card yourself. With `app` (`{slug, params}`) the card **is** that app: its value takes the place of the photo, a tap opens the app, and the title defaults to the app's name; with `link` (a card id) it is tied to that card by a thread and lands next to it. It lands in the free spot nearest `near` (`{x, y}` in board coordinates: the point the user held on the empty wall, or the centre of the view), with no pages yet; its title and place are the user's. A full board refuses with `conflict`. Replies `{card: {id, title, pos}}`. |
| `board.card.rename` | `wiki`, `id`, `title` | Rename a card. The title becomes the user's. |
| `board.card.remove` | `wiki`, `id` | Remove a card from the board, with an undo. The card, its threads and its place are kept for 7 days (at most 5 cards); the scheduler jobs bound to it (its crons and its reminders) are paused meanwhile. The wiki is not touched. Replies `{title}`. |
| `board.card.restore` | `wiki`, `id` | The undo of `board.card.remove`: the card goes back where it was, with its threads, and what it paused resumes. Pages another card took meanwhile stay with that card. `conflict` when the board is full. |
| `board.suggestion.respond` | — | **Removed** with the envelope: an unknown command now. Proposals a board still holds in its file are listed once in the notebook's chat. |
| `board.connection.remove` | `wiki`, `a`, `b` | Remove the thread between two cards. Only the user removes threads. |
| `board.offboard.want` | `wiki`, `page`, `from` | "I want to see it on the board": a page that is in no drawer gets a card of its own at once, named after the page and placed next to the card `from`. Replies with the new card. |
| `board.preview` | `wiki`, `page` | Count one preview of a page that is in no drawer. The count is kept in the board's file; nothing acts on it by itself any more. |
| `board.fix` | `wiki`, `card`, `section`, `text` | Correct a drawer section. Nothing on the board is written: the correction is a line the user said — a `[said]` line in the notebook's journal and a waiting note at the bottom of the first page the section comes from — and Dream writes it into the page at the next close. Replies `{id, target}`. |
| `board.section.add` | `wiki`, `card`, `kind`, … | Add a section to a drawer: `note` (`text`, also journaled as a `[said]` line), `reminder` (`text`, `when`, `every_ms` — as `board.reminder.add` on this card) or `photo` (`mime`, base64 `data`, `caption`; saved under `raw/photos/`; a non-empty `caption` is the user's note on the photo, journaled as a `[said]` line ending in `(photo: <path>)`). An app is never a section (`kind: "app"` is refused: it is a card of its own, see `board.card.add`). Replies `{id}`. |
| `board.section.update` | `wiki`, `card`, `id`, `text` | Edit a note or the note of a photo (a new journal line: the journal is append-only; a photo's note emptied writes none). A reminder is edited with `board.reminder.update`. |
| `board.section.remove` | `wiki`, `card`, `id` | Remove a section the user added. The wiki is not touched; a notebook cron is removed from the scheduler. |
| `board.section.reorder` | `wiki`, `card`, `order` | Reorder the sections the user added (`order` is their ids). |
| `board.reminder.add` | `wiki`, `card?`, `text`, `when`, `every_ms?` | Add a reminder, which is a job of the scheduler bound to the notebook: on a card (`card`), or for the whole notebook (`card` empty), where it is a line of the board's free sticky note. `when` is `{kind: "date", date, precision}` (`day` or `month`: a job that fires once, at 09:00 local time, and is then gone) or `{kind: "condition", app, params, field, op, value}` with `every_ms` (at least 15 minutes): a job that repeats at that pace and speaks only when the app's value makes the condition true. Returns its `id`, the job's. |
| `board.reminder.done` | `wiki`, `id` | Mark a reminder done: its job is removed, and a journal line records it. |
| `board.reminder.update` | `wiki`, `id`, `text`?, `when`?, `every_ms`? | Edit a reminder by its id from the care calendar: its text, its date (the same date leaves a job at an exact time where it is), or how often a condition is checked. |
| `board.reminder.drop` | `wiki`, `id` | Remove a reminder by its id: its job is removed. |
| `board.cron.pause` | `wiki`, `job`, `paused` | Pause (`true`) or resume (`false`) a notebook cron from its drawer; only a job bound to this notebook. |
| `board.cron.remove` | `wiki`, `job` | Remove a notebook cron and what it leaves on the board (its last result); only a job bound to this notebook. |

**Authorization is the handshake's, not the frame's.** Only a connection that presented
`token_issue_secret` at handshake time may run a command, even if `websocket_requires_token`
is `false` — otherwise a mutation would sit on a weaker gate than `/api/`. And like `/api/`,
which answers `401` to everyone when no secret is set, without a secret every command is
refused with `forbidden`. Commands live in `jenny/webui/commands.py`
(transport-agnostic); the frame handling is `jenny/channels/ws_rpc.py`.

## Configuration Reference

All fields go under the top-level `websocket` object in `config.json`. These are the schema-level defaults — remember that on the Android device `enabled`, `host`, and `port` are overridden at startup as described above, regardless of what is written here.

### Connection

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `enabled` | bool | `false` | Enable the WebSocket server. The Android runtime writes `true` via `setdefault`, so an explicit `false` you put here survives and does disable the channel — `channels/dispatcher.py` reads it and returns. |
| `host` | string | `"127.0.0.1"` | Bind address. Use `"0.0.0.0"` to accept external connections; `"0.0.0.0"` and `"::"` are refused at load time unless `tokenIssueSecret` is set. Forced to `127.0.0.1` on Android. |
| `port` | int | `8765` | Listen port. Forced to `18790` (shared with HTTP) on Android. |
| `path` | string | `"/"` | WebSocket upgrade path. Trailing slashes are normalized (root `/` is preserved). |
| `maxMessageBytes` | int | `37748736` | Maximum inbound message size in bytes (1 KB – 40 MB). Default (36 MB) is sized to accept up to 4 base64-encoded image attachments at ~6 MB each after the client's Worker normalization: 4 × 6 MB × 1.37 for base64 overhead, plus envelope framing, stays under it. Lower it if the channel only carries text. |

### Authentication

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `websocketRequiresToken` | bool | `true` | When `true`, clients must present `token_issue_secret` as `?token=...` during the WebSocket handshake. Set to `false` to allow unauthenticated connections (only safe for local/trusted networks). |
| `tokenIssueSecret` | string | `""` | Shared secret for WebSocket and HTTP API authentication. If empty, the bootstrap endpoint falls back to localhost-only on `127.0.0.1`/`::1`, and HTTP API routes reject all requests. Must be set for non-loopback deployments. On Android this is auto-generated per install (see Security Notes (page reference/websocket#security-notes)) and should never be edited out. |

### Access Control

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `allowFrom` | list of string | `["*"]` | Allowed `client_id` values. `"*"` allows all; `[]` denies all. |

### Streaming

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `streaming` | bool | `true` | Enable streaming mode. The agent sends `delta` + `stream_end` frames instead of a single `message`. |
| `sendProgress` | bool | `true` | Send interim progress text while a turn runs. With it off the client sees nothing until the turn produces its answer. |
| `sendToolHints` | bool | `false` | Include one-line tool hints in that progress stream ("reading SOUL.md", "searching…"). Off by default: it is the noisiest of the four. With it off the hint text is dropped but the `tool_events` it carried (the tools that are starting) still arrive, as a `progress` message with no text, wherever `sendProgress` is on. |
| `showReasoning` | bool | `true` | Forward `reasoning_delta` / `reasoning_end` frames when the provider exposes incremental reasoning. |
| `sendMaxRetries` | int | `3` | Attempts the dispatcher makes for one outbound frame before dropping it. Refresh-hint frames (`goal_status`, `mascot_mood`, `subagent_status`, `work_status`, `runtime_model_updated`, `app_data_changed`, `apps_list_changed`, `staged_changed`, `plan_changed`) are exempt by design: the next one replaces a pending one, so retrying them is pointless. `subagent_activity` is not retried as a frame either — the watcher's cursor simply does not move, so the next tick resends the same events. |

### Keep-alive

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `pingIntervalS` | float | `20.0` | WebSocket ping interval in seconds (5 – 300). |
| `pingTimeoutS` | float | `20.0` | Time to wait for a pong before closing the connection (5 – 300). |

### TLS/SSL

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `sslCertfile` | string | `""` | Path to the TLS certificate file (PEM). Both `sslCertfile` and `sslKeyfile` must be set to enable WSS. |
| `sslKeyfile` | string | `""` | Path to the TLS private key file (PEM). Minimum TLS version is enforced as TLSv1.2. |

## Authentication Flow

For production deployments where `websocketRequiresToken: true` (the default, and the effective state on Android), clients authenticate with the shared `tokenIssueSecret` directly.

### How it works

1. The legitimate client (e.g. the Android WebView) reads `token_issue_secret` from the private workspace `config.json`.
2. The client calls `GET /webui/bootstrap` with `Authorization: Bearer <secret>` or `X-Jenny-Auth: <secret>` to receive connection metadata (WebSocket URL, model name, etc.).
3. The client opens the WebSocket with `?token=<secret>&client_id=...`.
4. The same secret is used for all subsequent HTTP API requests via `Authorization: Bearer <secret>`.

On the Android app specifically, Kotlin reads the secret from `config.json` and hands it to the WebView as a URL **fragment** (`#bs=...`), never as a query parameter, so it never ends up in logs or server-side request records; the WebView's JavaScript exchanges it at `/webui/bootstrap` for the actual WebSocket URL.

The bootstrap also carries `ui_version`, a fingerprint of the WebUI files this gateway serves (empty for the first moments after start, while it is computed), and `boot`, an id of the gateway process. The WebUI reads them again every time its socket reopens: if the files changed — an update installed while a page stayed open, typically a browser on another device — the page reloads itself, but only once nothing is typed in a field, no finger is down, no dialog is open and no turn is running.

### Example setup

```json
{
  "websocket": {
  "enabled": true,
  "port": 8765,
  "path": "/ws",
  "tokenIssueSecret": "your-secret-here",
  "websocketRequiresToken": true,
  "allowFrom": ["*"],
  "streaming": true
  }
}
```

Client flow:

1. Read `websocket.token_issue_secret` from the app's private workspace.
2. Call `GET /webui/bootstrap` with `X-Jenny-Auth: your-secret-here`.
3. Connect to the WebSocket with `?client_id=alice&token=your-secret-here`.
4. Call HTTP APIs with `Authorization: Bearer your-secret-here`.

## The shared chat

Every connection starts subscribed to the personal chat (`chat_id` `"default"`), and every client presenting a valid credential sees and shares that same conversation (e.g. several Android activities, or desktop browser tabs during local testing). There is no per-connection or per-user chat. Each project also has its own chat, `chat_id` `"project:<name>"`: a connection receives its frames only after an `attach` (or a `message`) naming it, and until it sends `detach`.

### Typical flow

```text
client                                   server
  | --- connect ----------------------->  |
  | <-- {"event":"ready",                 |
  |      "chat_id":"default", ...}        |
  |                                       |
  | --- {"type":"message",                |
  |      "content":"hi"} -------------->  |
  | <-- {"event":"delta", ...}            |
  | <-- {"event":"stream_end", ...}       |
  |                                       |
  | --- {"type":"attach",                 |  # the user opens a project
  |      "chat_id":"project:garden"} -->  |
  | <-- {"event":"attached",              |
  |      "chat_id":"project:garden"}      |
  |                                       |
  | --- {"type":"detach",                 |  # ...and leaves it
  |      "chat_id":"project:garden"} -->  |
  | <-- {"event":"detached",              |
  |      "chat_id":"project:garden"}      |
```

After a reconnect the connection is back on the personal chat only, so a client re-sends `attach` for each project chat it still shows.

### Rules

- A chat's frames (`message`, `user`, `delta`, `stream_end`, `reasoning_*`, `turn_end`, `goal_status`, `mascot_mood`, `file_edit`, `subagent_status`, `work_status`) carry the `chat_id` they belong to and go only to the connections subscribed to it.
- Some frames carry no `chat_id`: `runtime_model_updated`, `app_data_changed`, `apps_list_changed` and `plan_changed` go to every connection; `error`, `rpc_result`, `ui_query` and `subagent_unwatched` go to one.
- The personal chat cannot be left: proactive messages and the mascot's frames reach a connection there even while it is showing a project.
- Errors (invalid envelope, unknown `type`, missing `content`, an impossible project name) are soft: the server replies with `{"event":"error","detail":"...","reason":"..."}` and keeps the connection open.

### Backward compatibility

Until October 2026 the channel also accepted untyped frames (plain text, or `{"content"|"text"|"message": ...}`) and routed them to the personal chat. Nothing in Jenny sent them any more, and they were removed: such a frame now gets an `untyped_frame` error. A client that sent them sends `{"type": "message", "content": ...}` instead, which without a `chat_id` goes to the same personal chat.

### Security boundary

Anyone holding a valid WebSocket auth credential joins the personal conversation and sees its output, and can attach to any project chat. This is safe for Jenny's local, single-user model; auth on the handshake is the single line of defense.

## Security Notes

- **Timing-safe comparison**: Secret validation uses `hmac.compare_digest` to prevent timing attacks.
- **Defense in depth**: `allowFrom` is checked at both the HTTP handshake level and the message level.
- **Shared chat**: see The shared chat (page reference/websocket#the-shared-chat). Auth on the WebSocket handshake is the single line of defense; callers who pass it join the unified conversation.
- **TLS enforcement**: When SSL is enabled, TLSv1.2 is the minimum allowed version.
- **Default-secure**: `websocketRequiresToken` defaults to `true`. Explicitly set it to `false` only on trusted networks.
- **Per-install secret on Android**: the app generates `token_issue_secret` once at first boot (`secrets.token_urlsafe(32)`) and writes it into `config.json` with permissions restricted to `0600`. If you strip it out by hand, it is silently regenerated on the next start (unless a `token` field is already set, which is left untouched). It is never transmitted anywhere except between the WebView and the local gateway.

## Media Files

Outbound `message` events may include a `media` field containing local filesystem paths. Remote clients cannot access these files directly — they need either:

- A shared filesystem mount, or
- An HTTP file server serving the Jenny media directory

## Common Patterns

These are off-device / standalone-gateway patterns — they do not apply to the Android app, which always forces `host: 127.0.0.1`, `port: 18790`, `enabled: true`. The `host` and `port` in the examples below reach the server only if you start the gateway with `run_gateway(data_dir, host=..., port=...)` (or through `_run_gateway(config=None)`, see Quick Start (page reference/websocket#quick-start-off-device--standalone-gateway)): a bare `run_gateway(data_dir)` overwrites them with `127.0.0.1:18790`.

### Trusted local network (no auth)

```json
{
  "websocket": {
  "enabled": true,
  "host": "192.168.1.50",
  "port": 8765,
  "websocketRequiresToken": false,
  "allowFrom": ["*"],
  "streaming": true
  }
}
```

Bind the machine's own LAN address (here `192.168.1.50`), not `0.0.0.0`: a wildcard host
(`"0.0.0.0"` or `"::"`) with no `tokenIssueSecret` is refused when the config is loaded
(`host is 0.0.0.0 (all interfaces) but token_issue_secret is not set`). Without a secret the
chat and the `rpc` commands are open to anyone who can reach the port, while every `/api/`
route refuses every request.

### Shared secret (simple auth)

```json
{
  "websocket": {
  "enabled": true,
  "tokenIssueSecret": "my-shared-secret",
  "allowFrom": ["alice", "bob"]
  }
}
```

Clients connect with `?token=my-shared-secret&client_id=alice` and send HTTP APIs with `Authorization: Bearer my-shared-secret`.

### Public endpoint with authentication

```json
{
  "websocket": {
  "enabled": true,
  "host": "0.0.0.0",
  "port": 8765,
  "path": "/ws",
  "tokenIssueSecret": "production-secret",
  "websocketRequiresToken": true,
  "sslCertfile": "/etc/ssl/certs/server.pem",
  "sslKeyfile": "/etc/ssl/private/server-key.pem",
  "allowFrom": ["*"]
  }
}
```

### Custom path

```json
{
  "websocket": {
  "enabled": true,
  "path": "/chat/ws",
  "allowFrom": ["*"]
  }
}
```

Clients connect to `ws://127.0.0.1:8765/chat/ws?client_id=...`. Trailing slashes are normalized, so `/chat/ws/` works the same.

## See also

- Configuration reference (page reference/configuration) — full `config.json` field reference, including `websocket.*`.
- Settings (page reference/settings) — what is and is not exposed in the WebUI for this channel (none of `websocket.*` is UI-configurable).
- Security model (page internals/security-model) — how the bootstrap secret fits into Jenny's overall security boundaries.
