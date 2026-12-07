# Jenny App Manifest Reference (format 3)

Contents: [app.json fields](#appjson-fields) · [Data](#data-data) ·
[Python functions](#python-functions-functions--runpy) · [State](#state-state) ·
[Network and keys](#network-and-keys-net-secrets) · [External view](#external-view-view-kind-external) ·
[Components](#components-components--required-for-any-app-that-keeps-state) ·
[Complete example](#complete-example) · [AGENT.md](#agentmd) · [UI conventions](#ui-conventions)

An app is **data + functions + a screen**. Everything that can be called is a *function*: the
ready ones on the data (add, update, delete, query — generated, no code) and the Python ones in
`run.py`. Jenny calls them with `use_app`, a button of the screen with `jenny.call()`, the clock
and events call the ones that ask for it. Same door for everyone.

## app.json fields

| Field | Required | Notes |
|-------|----------|-------|
| `format` | yes | Always `3`. An `app.json` without it is an **old app**: it loads as broken with "old format", and is fixed by rewriting `app.json` (and `run.py`) in this format — the files under `data/` stay as they are |
| `name` | yes | Display name the user reads (grid, board card, screen bar): text, or one text per language code (`{"en": "Trip", "it": "Viaggio"}`). Jenny reads the `en` one |
| `description` | yes | One line: what the app does (shown in the grid and to the agent) |
| `icon` | no | Tabler icon name (e.g. `ti-plant`); defaults to `ti-apps` |
| `data` | no | The collections, their fields, and which ready functions each one gets |
| `functions` | no | The Python functions of `run.py` |
| `state` | no | The fields a function returns in `state`: what the board and conditions read |
| `net` | no | The hosts the Python functions may call (at most 4), as bare names: `api.example.com` |
| `secrets` | no | The keys the app needs for those hosts; the user types them, the code never sees them |
| `components` | when it keeps state | The read-only slips the app shows next to its icon on a board |
| `view`, `server` | no | Only `{"kind": "external"}` + `{"baseUrl": ...}`: the screen is that server's UI |

`actions`, `reader`, `section` and a top-level `summary` are the old format: with them the app
does not load.

An app whose only job is to draw a screen declares neither `data` nor `functions`. Do **not**
invent a filler function to have one.

## Data (`data`)

Collections are JSONL files under `data/<collection>.jsonl`. Declare each one with its fields
and the ready functions you want on it:

```json
"data": {
  "care": {
    "fields": { "plant": {"type": "string", "description": "Which plant"},
                "note":  {"type": "string"},
                "done":  {"type": "boolean"} },
    "required": ["plant"],
    "ops": ["add", "update", "delete", "query"]
  }
}
```

Each entry of `ops` generates a function named `<collection>.<op>`:

| Function | Params | Resolves to |
|----------|--------|-------------|
| `care.add` | the fields (`required` are mandatory) | `{ok: true, record: {...}}` |
| `care.set` | `id` + the fields: writes the whole record | `{ok: true, record: {...}}` |
| `care.update` | `id` + the fields to change | `{ok: true, record: {...}}` |
| `care.delete` | `id` | `{ok: true, deleted: "<id>"}` |
| `care.query` | any field as an exact-match filter, `limit` (default 200) | `{ok: true, records: [...], count: N}` |

Every record gets `id` (12 hex chars) and `ts` (ISO-8601 UTC) by itself: never declare fields
named `id` or `limit`. Params not declared are **rejected** (`unknown params: ...`). Collection
names are lowercase letters, digits and hyphens; `readings` is reserved (the state lives there).

`ops` may be an object when Jenny needs a better description than the generated one:
`"ops": {"add": "Log a care task done on a plant", "query": "The care log"}`.

A collection with no write op and no function writing it, whose file you ship in `data/`, is
**shipped data**: read-only, and for a notebook app the same in every notebook.

The most common bug in a screen is treating the resolved value as the array:

```js
// WRONG — the value is {ok, records, count}
const notes = await jenny.call('care.query');  notes.forEach(...)
// RIGHT
const { records: notes } = await jenny.call('care.query');
```

## Python functions (`functions` + `run.py`)

When a ready function is not enough — a rule to check before saving, three collections changed
together, a total to compute, a server to call — write a Python function. Declare it in
`functions`, write it in `run.py`:

```json
"functions": {
  "water": {
    "description": "Log a watering and say when the next one is due",
    "params": { "plant": {"type": "string"}, "litres": {"type": "number"} },
    "required": ["plant"],
    "writes": ["care"]
  },
  "refresh": { "description": "Read the sensors", "net": "read", "every": 30 },
  "summary": { "description": "Count what is left to do", "on": ["write"] }
}
```

```python
from lib import schedule          # lib/schedule.py — your own modules


def water(ctx, plant, litres=1.0):
    care = ctx.data("care")
    if any(r["plant"] == plant and r["ts"][:10] == ctx.now[:10] for r in care.all()):
        raise ctx.Refuse(f"{plant} was already watered today")
    care.add(plant=plant, note=f"{litres} l")
    return {"next": schedule.next_watering(plant, ctx.now)}
```

| Field | Notes |
|-------|-------|
| `description` | Required: what Jenny reads to pick the function |
| `params`, `required` | Name → JSON Schema; they arrive as keyword arguments after `ctx` |
| `writes` | The collections the function may change (`true` = all of `data`). Without it `ctx.data(...)` is read-only |
| `net` | `"read"` (it only asks: a price, the weather) or `"send"` (it may change something out there: switch, book, post). `true` means `"send"`. Without it there is no `ctx.http` |
| `timeout` | Seconds, default 20, at most 600 (60 for a function with `every`/`on`) |
| `background` | `true`: the call returns at once with `{started, background}`, the function ends by itself. With `"wake": true` Jenny gets a turn with the result when it ends (not for a function with `net`) |
| `every` | Minutes (15–1440): the clock runs it by itself, with no model turn |
| `on` | Events that run it by itself: `"write"` (the app's data changed — also when the user undoes a turn of yours and the data goes back: then `ctx.event["by"]` is `"undo"`), `"turn"` (a user turn of the notebook's chat ended; notebook apps only), `"wake"` (a moment the app asked for in `wants` has come), `"arrive"` (the user got to a place the app asked for in `wants`), `"start"` (the app was just placed on a notebook's board), `"update"` (a new version of the app was just installed: the data is still the old one). One function per app for each of the last four |

A function with `every` or `on` takes no required params.

**`ctx`** is what the function receives:

- `ctx.data("care")` — a collection: `.all()`, `.get(id)`, `.find(plant="basil")`, `len()`, and
  — when the function declares it in `writes` — `.add(...)`, `.set(id, ...)`, `.update(id, ...)`,
  `.delete(id)`, `.replace(records)`. **Writes land together when the function returns**: while
  it runs it sees its own changes; if it raises or refuses, nothing is saved. `ctx.data("readings")`
  is the saved state's history, read-only.
- `ctx.http` — only with `net`: `.get_json(url)`, `.get_text(url)`, `.post_json(url, data)`, and
  `.request(method, url, params=, json=, headers=)` → an object with `.status`, `.headers`,
  `.text`, `.json()`. Only the hosts in `net`, no redirects, 256 KB per response. It is a plain
  HTTP client — no cookies, no JavaScript, not a browser.
- `ctx.state` — the last state saved (as it was written), or `None`.
- `ctx.now` (ISO), `ctx.notebook` (a notebook app's notebook), `ctx.wanted` (the params of the
  placements on the boards), `ctx.events("turn", since)` → `[{"at": iso}, …]`.
- `ctx.local` — now on the user's clock (ISO, no offset: `"2027-02-20T10:00:00"`), and
  `ctx.zone` — the user's time zone (`"Europe/Rome"`), or `None` when it is the phone's own.
  The moments of `wants` are on that clock: compute them from `ctx.local`, not `ctx.now`.
- `ctx.place("Hotel Rila", near="Sofia")` — what the map knows of a place the app waits at:
  `None` (not looked up yet), `{"found": False}`, or `{"found": True, "name", "address", "tz",
  "kind"}`. Never the point.
- `ctx.to_local("2027-03-12T10:30", "Europe/Lisbon")` → `"2027-03-12T11:30"`: a time written
  on a place's clock (its `tz`), moved onto the user's. Without a zone the time comes back as
  it was. The app's code has no time zones of its own: use these.
- `ctx.language` — the user's language for this app, as a code (`"it"`, `"en"`): the one
  chosen for the app in the notebook, else Jenny's. Use it for text the user reads directly,
  like the refusal of `go_to`.
- `raise ctx.Refuse("why")` — the function says no: nothing is saved, the caller gets
  `Refused: why`.

**What it returns** is a dict (JSON), and that is what the caller gets: Jenny as
`{"ok": true, "result": {...}}`, the screen as the dict itself from `jenny.call()`. Two keys
are reserved:

- `state` — the fields of the `state` block: saved, and shown on the board (see State);
- `tell` — one line (240 chars) Jenny reads at each turn of the notebook where the app lives,
  until a function returns another (`""` clears it). Only for an app with no `net`;
- `show` — the **whole list** of component ids on the board now (`[]`: the icon alone). Until a
  function returns it, every declared component shows; return it when what the user should see
  changes (a step of a path, a season).
- `wants`, `guide`, `say`, `path` — for an app that runs a notebook: see the next section.

## An app that runs a notebook (`conducts`, `says`, `wants`)

Some apps are not a tool but a path: a course, a trip, a routine with steps and moments. Such
an app **runs** the notebook where it is placed: at every turn it tells Jenny what to do now,
it waits for moments, and it wakes Jenny when one needs the user. All the logic — which step
we are in, what is missing, when to move on — is the app's Python. Only one app runs a
notebook; it must live there (`"lives": "notebook"`) and declare no `net`.

```json
{ "format": 3, "name": "Bread", "lives": "notebook", "conducts": true,
  "says": {
    "ask_flour": "Ask the user how much flour they have.",
    "rising": "The dough of {grams} g rises until {until}. Do not ask for anything now.",
    "bake": "The dough has risen: tell the user to put it in the oven."
  },
  "functions": {
    "weigh": { "description": "Starts a dough", "params": {"grams": {"type": "number"}},
               "writes": ["doughs"] },
    "risen": { "description": "The dough has risen", "on": ["wake"] },
    "go_to": { "description": "The user picks a stage on the notebook's path sheet",
               "params": {"phase": {"type": "string"}, "copy": {"type": "string"}},
               "required": ["phase"] }
  },
  "data": { "doughs": { "fields": { "grams": {"type": "number"} } } },
  "components": [ { "id": "dough", "name": "Dough", "collection": "doughs",
                    "blocks": [ { "kind": "value", "field": "grams", "unit": "g" } ] } ] }
```

- **`says`** are the only sentences the app can say to Jenny: fixed text, in English, written
  here. The Python picks one by id and gives the values of its `{placeholders}`; the values
  reach Jenny as quoted data, never as text. Write them as instructions to Jenny ("Ask the
  user…", "Tell the user…"), one thing each. A value can be a whole list (the days of a
  trip), up to 8,000 characters as JSON; over that it is cut. Keep what you send short.
- **`guide`** (returned by any function): the sentences for the next turns, a list of ids or
  `{"id": …, "with": {…}}`, at most 24 sentences and 24,000 characters in all. It replaces
  the previous guide; `[]` clears it. When Jenny called
  the function, the rendered guide comes back in the same result, so she reads the next step
  at once: every function Jenny calls should return the guide for what comes next.
- **`answer`** (returned by a function Jenny calls): sentences for that answer only — "saved,
  now ask this" — when what she must read right after the call differs from the standing
  guide. With `answer` the guide is still saved for the next turns, but not echoed twice.
- **`wants`** (returned by any function): the **whole list** of what the app waits for now —
  `[{"id": "risen", "at": "2027-02-20T18:00", "label": "Bread"}]`. Jenny keeps the scheduler
  in step with the list: a moment that is no longer in it is dropped, one whose `at` changed
  is moved. Never keep a private list of timers: return the full list every time the data it
  depends on changes. `at` is on the user's clock; add `"zone": "Europe/Sofia"` when it is the
  time of a place. `"ring": true` lets it ring at night. `label` is what the user reads on the
  notification.
- When the moment comes, the function with `"on": ["wake"]` runs **without the model**, with
  `ctx.event == {"kind": "wake", "id": "risen", "at": "…"}`. It updates state, guide and
  wants. If the user must be told now it also returns **`say`** (`"bake"`, or
  `{"id": "bake", "ring": true}`): only then does Jenny get a turn. Without `say` nothing is
  spent. `say` opens a turn only when Jenny did not make the call herself: from a function
  an event started (`wake`, `turn`, `write`, `every`) or one a button of the screen called.
  `ctx.event` says which: `{"kind": "call", "by": "screen"}` for a button, `{"kind": "write",
  "by": "screen"}` after a button changed the data, `None` when Jenny called.
  The same `say`, returned to a call Jenny made herself, comes back to her in that answer.
- **A place instead of a moment**: an entry of `wants` can be
  `{"id": "hotel", "place": "Hotel Rila", "near": "Sofia", "label": "Hotel"}`. Give the
  name as it is on a map and, in `near`, the town to look it up in — never coordinates: Jenny
  finds the point, decides how wide the place is (an address is a block, a town is the whole
  town) and the user can correct it from the places sheet. `"armed": false` keeps a place of
  a later day on that sheet without waiting there yet; `"until": "2027-05-02T23:00"` stops
  waiting after that moment. When the user gets there, the function with `"on": ["arrive"]`
  runs **without the model**, with `ctx.event == {"kind": "arrive", "id": "hotel", "place":
  "Hotel Rila", "near": "Sofia", "also": []}`; `also` lists the other entries
  (`{"id", "place"}`) reached in the same moment — two places a hundred metres apart are one
  arrival, handle them in one go. An arrival rings at night too. The entry stays seen until
  you give it another place: leave it in the list, or drop it.
- The phone's position can miss an arrival, so the user can also say it: an app with an
  `arrive` function gets, for free, a function `arrived(place)` that Jenny calls when the
  user says they are there (she is told which places the app waits at), and the places sheet
  has an "I'm here" button. Both run your `arrive` function, with `ctx.event["said"] == True`.
  Do not write an `arrived` function yourself.
- A function that fails when its moment comes is retried twice; then the user is told in chat.
- With `"on": ["start"]` a function runs once when the app is placed on a notebook's board:
  return the first `guide` there, and a `say` to open the conversation.
- With `"on": ["update"]` a function runs once, per notebook, after a new version of the app
  is installed: bring the old data to the new shape there, and return `wants` again.
- **`path`** (returned by any function): the stages the user sees on the notebook — a row
  under its header, a sheet with every stage, a mark in the chat at each change. The app owns
  it; the house only draws it. Return it whole each time it changes:

  ```json
  "path": { "status": "active",
            "phases": [ {"id": "dough", "name": {"en": "Dough", "it": "Impasto"},
                         "components": ["today"]},
                        {"id": "rise", "name": "Rise", "reachable": false},
                        {"id": "days", "name": "Days",
                         "copies": [{"id": "d1", "name": "Mon"}, {"id": "d2", "name": "Tue"}]} ],
            "now": {"id": "dough"},
            "step": "day 3 of 7" }
  ```

  `status` is `active` or `done`; `now.id` is a phase id (with `now.copy` for a phase that
  repeats); `step` is a short line for the user next to the stage name; `components` lists the
  slips the sheet shows for that stage; `reachable: false` greys a stage out on the sheet.
  Names are for the user: plain text or one text per language code — not `says`. When `now`
  changes Jenny notes the passage; a passage made in Jenny's turn is undone with that turn.
- **`go_to`** — an app that conducts **must** declare a function `go_to` with params `phase`
  and an optional `copy`: the user picks a stage on the notebook's path sheet and the house
  calls it, with `ctx.event == {"kind": "call", "by": "notebook"}`. Only the notebook calls it,
  never Jenny. Move there and return the new `path` (and `show`, `guide`), or
  `raise ctx.Refuse("First say who goes.")`: that sentence is shown to the user under the stage,
  so write it for them, in their language.
- Show where the path is with `path`, and what matters in each stage with `show`.

An app with `says` is not published from a conversation that has outside content in view (a
web page, the return of a helper that read one): its sentences become Jenny's instructions.

**`lib/`** holds the rest of the code: any number of modules, imported as `from lib import x`
or `from lib.x import f` (inside `lib`, `from . import y` works too). Up to 512 KB per file.
`run.py` only needs the functions that `app.json` declares.

The code may import what `python_exec` may. It reads files of the workspace and writes none:
what it keeps goes through `ctx.data`. A value you could not read is an **error**, not the old
value: let the exception rise (a network failure becomes "unreachable"), never
`except Exception: continue`.

## State (`state`)

The state is the app's "now" in a few fields — "38 %", "4 to buy", "€ 12,430". A function
returns it in `state`, Jenny saves it, and the components and conditions (`when moisture < 15`)
read it.

```json
"state": {
  "key": "sensor",
  "fields": {
    "sensor":   { "label": "Sensor", "type": "text" },
    "moisture": { "label": "Moisture", "type": "number", "unit": "%", "min": 0, "max": 100 },
    "online":   { "label": "Online", "type": "bool" }
  }
}
```

```python
def refresh(ctx):
    hub = ctx.http.get_json("https://hub.example.com/sensors")
    wanted = {w["sensor"] for w in ctx.wanted}
    return {"state": [{"sensor": s["name"], "moisture": s["moisture"], "online": s["online"],
                       "_source": f"hub, seen {s['seen']}"} for s in hub if s["name"] in wanted]}
```

- `fields` — exactly what `state` holds, at most 8: `number` (optional `min`/`max`), `bool`,
  `text`, or one `rows` field (a list of dicts with declared `columns`, up to 4 columns and 20
  rows). A missing, wrong-typed or out-of-range value is an **error**, never a value; the
  optional `_source` text says where it came from.
- `key` — a text field naming the series when the state has several (three sensors): then
  `state` is a **list** of dicts, one per series.
- Which function returns it is up to you: one with `every` (a sensor read every 30 minutes),
  one with `"on": ["write"]` (a total recomputed after every change — the slips then always
  matches the data), or the function the user just called.
- The screen and Jenny read the saved states with the ready function `state.query` (oldest
  first: the last record is now; the state's fields work as filters).
- States are kept as the last 48 plus one per day for about 13 months; one equal to the
  previous adds no row, it moves the previous one's time forward.
- Three errors in a row of a self-running function mark the app broken, until it is edited.

## Network and keys (`net`, `secrets`)

```json
"net": ["api.example.com"],
"secrets": { "API_KEY": { "host": "api.example.com", "header": "Authorization",
                          "prefix": "Bearer ", "label": "API key" } }
```

- `net` — bare host names. Servers must be on the internet over HTTPS or on the LAN; private
  tailnet addresses are not reachable from an app.
- `secrets` — a key the app needs for one of those hosts: the name (UPPER_CASE), the `host`,
  and where it goes — `header` (with an optional `prefix`) or `query` (a query parameter).
  **You never write the value.** The user types it in the app's settings (Keys); from then on
  Jenny adds it to every request to that host, over HTTPS only. The code never sees it, and it
  is removed from what comes back. A request made while the key is missing fails with
  `missing_secret: …` naming it: tell the user to set it.
- **Never put a credential in `app.json`, `run.py` or `lib/`** — the `app` tool refuses it. If
  the user pastes a token in chat, do not echo it and write it nowhere: tell them where to type it.

## External view (`view: {"kind": "external"}`)

When the user asks for an app that just **shows an existing web UI on their own server**, this
is the shape — do not write an `index.html` with an `<iframe>` pointing at it:

```json
{ "format": 3, "name": "Remote", "description": "The home server's remote control",
  "icon": "ti-device-tv",
  "server": { "baseUrl": "http://192.168.1.50:8091" },
  "view": { "kind": "external" } }
```

No `app/index.html`, no `functions`. The gateway serves the server's UI through a loopback proxy
and the SPA frames that.

**A hand-written `<iframe src="http://...">` does NOT work, and fails silently.** The APK's
network policy permits cleartext only to the local gateway, so the WebView refuses the frame
with `ERR_CLEARTEXT_NOT_PERMITTED` before any request goes out — the user sees a blank panel.
That is exactly how one such app shipped looking finished and doing nothing. `view: external`
is the supported way to express it.

Constraints:

- requires `server.baseUrl`;
- `http://` only — an `https` server needs no proxy, frame it directly;
- the server must be reachable from the phone when the app is opened (LAN, or Tailscale — the
  SSRF policy allows both). If it is not, say so rather than adding a "ping" function to check.

## Components (`components`) — required for any app that keeps state

On a notebook board the app is its **icon**: a tap opens the app's screen (an app with no screen
opens the card's drawer). Next to the icon, each tied to it by a thread, hang its **components**:
read-only **slips** — a paper card two polaroids wide with a header (the component's name, one
datum on the right) and a few **blocks** below. A tap on a slip opens the app on that slip's
page. The house draws them from your description; you never write HTML for them. The user can
move a slip but not remove it: removing the icon removes the app and all its slips.

An app that keeps state — a `state` block, or any function that writes — **must** declare at
least one; an app with no state (a calculator, a converter) declares none and is just its icon.
The **first** component is also the app's summary: what the apps drawer, the store card and
Jenny read about the app.

```json
"components": [
  { "id": "list", "name": {"en": "To buy", "it": "Da comprare"}, "opens": "list",
    "collection": "items", "where": { "done": false },
    "meta": { "count": true, "where": { "done": false }, "label": "to buy" },
    "blocks": [
      { "kind": "table", "columns": { "what": { "label": "" } }, "max": 4 }
    ] }
]
```

- `id` — snake_case, unique in the app; `show` and `path` name components by it. 1 to 8
  components.
- `name` — what the slip is called on the board: text, or one text per language code.
- `opens` — the page of the screen the slip opens: lowercase, digits, `-` and `_`. The screen
  reads it as `jenny.page` (also `?page=` and `#page` in its URL) and paints that page first;
  without `opens`, or for a screen that ignores it, the app opens on its home.
- `collection` — the collection blocks read unless they name their own (with a `state` block
  it is the saved state, implicitly: do not write it). `where` + `params` filter it; `params`
  are asked when the app is placed on a board (which sensor) and used as `$name`; a block may
  add its own `where`.
- `meta` — the datum on the right of the header: `{field, unit, label}` (the latest record's
  field) or `{count: true, where, label}` ("4 to buy"). Leave it out and the house shows the
  state ("at 14:02", "stopped · 2 d ago", "in alarm").
- `alarm` (`{field, op, value}`), `staleAfterMinutes` — the slip's state: an alarm turns it red,
  stale data greys it out. The alarm tests its own `field` on the latest record, which need not
  be the one the slip shows.
- `blocks` — **1 to 4**, from this closed list (12 kinds). Each takes whole **rows**; the slip's
  size is the smallest that holds them: **S 2 · M 4 · L 6 · XL 9 rows**. More than 9 rows is an
  error: show less on the board, the rest stays in the app. Lists count at their `max` (≤ 5),
  so the size never depends on the data.

| `kind` | Rows | Fields |
|---|---|---|
| `value` | 2 | `field`, `unit`, `label`, `delta` (a field, e.g. the % change), `deltaUnit`, `trend` (true: a week's line) |
| `numbers` | 2 | `items`: 1–3 of `{field, label, unit}` or `{count: true, where, label}` |
| `chart` | 2 | `field` (a number), `days` (1–31); the `alarm` threshold is drawn as a band |
| `status` | 1 | `online` (a bool field: `false` turns the pill red), `text` (a field); shows fresh / stopped / in alarm |
| `progress` | 1 | `field`, `max` (a number or the field holding the target), `unit`, `label` |
| `bars` | `max` | `collection`, `label`, `value`, `weight` (0–100), `target` (0–100), `unit`, `max` |
| `table` | `max` | `collection`, `columns` (1–3 `{label, type, unit}`), `max` — newest first |
| `events` | `max` | `collection`, `date`, `text`, `max` — from today on, soonest first |
| `week` | 2 | `collection`, `date` — this week, days with a record marked |
| `month` | 6 | `collection`, `date`, `alarmWhere` — this month; always an XL slip |
| `note` | `lines` | `field` (text), `lines` (1–3) |
| `photos` | 3 | `max` (1–3) — the newest images in the app's `data/media/` (jpg, png, webp, gif, ≤ 8 MB) |

**Slips only read.** A tick, a button, a switch or a counter is part of the screen: put it on
the page the slip opens. `checklist`, `buttons`, `switches` and `counter` are refused.

How to choose: one thing that matters at a glance first (`value` for a number, `table` for a
list), then at most one or two blocks of context. Examples — a sensor: `value` + `chart` +
`status` (L); a portfolio: `value` (with `delta`) + `bars` of the positions (M or L); a shopping
list: `table` of what is left, with the count in `meta` (M); tax deadlines: `month` + `events`
(XL); a savings goal: `progress` (S). A second component is for a second page the user checks
on its own (a course: "Today" to review, "Lesson" for where they are); an app that conducts a
notebook usually has one per stage, and picks them with `show`.

## Complete example

```json
{
  "format": 3,
  "name": "Plants",
  "description": "Houseplant monitor: humidity, status, care log",
  "icon": "ti-plant",
  "data": {
    "care": { "fields": { "plant": {"type": "string"}, "note": {"type": "string"} },
              "required": ["plant"],
              "ops": { "add": "Log a care task done on a plant", "query": "The care log" } }
  },
  "net": ["hub.example.com"],
  "secrets": { "HUB_TOKEN": { "host": "hub.example.com", "header": "Authorization",
                              "prefix": "Bearer " } },
  "functions": {
    "refresh": { "description": "Read the plants' humidity from the hub",
                 "net": "read", "every": 30 },
    "water":   { "description": "Open the valve of a plant for some seconds",
                 "params": { "plant": {"type": "string"}, "seconds": {"type": "integer"} },
                 "required": ["plant"], "net": "send", "writes": ["care"] }
  },
  "state": { "key": "plant", "fields": {
    "plant":    { "label": "Plant", "type": "text" },
    "humidity": { "label": "Humidity", "type": "number", "unit": "%", "min": 0, "max": 100 } } },
  "components": [
    { "id": "plant", "name": "Humidity", "opens": "plant",
      "params": { "plant": {"type": "string"} },
      "where": { "plant": "$plant" },
      "alarm": { "field": "humidity", "op": "<", "value": 20 },
      "blocks": [ { "kind": "value", "field": "humidity", "unit": "%", "trend": true },
                  { "kind": "table", "collection": "care", "max": 3,
                    "columns": { "plant": { "label": "Plant" }, "note": { "label": "Note" } } } ] }
  ]
}
```

```python
HUB = "https://hub.example.com"


def refresh(ctx):
    plants = ctx.http.get_json(f"{HUB}/plants")
    return {"state": [{"plant": p["name"], "humidity": p["humidity"]} for p in plants]}


def water(ctx, plant, seconds=10):
    if seconds > 60:
        raise ctx.Refuse("more than a minute of water: ask the user first")
    ctx.http.post_json(f"{HUB}/plants/{plant}/water", {"seconds": seconds})
    ctx.data("care").add(plant=plant, note=f"watered {seconds} s")
    return {"watered": plant, "seconds": seconds}
```

An app that keeps state — a `state` block, or any function that writes — declares
`components`: without them the draft is refused.

## AGENT.md

Context for the agent, loaded when it works with this app. Keep it 5–15 lines. Include: what
the app is for, user preferences/thresholds ("water the basil below 20%"), and
conventions for the data ("one note in `care` per task, in the user's language"). Do NOT
repeat the manifest — the agent already sees the functions.

## UI conventions

`app/index.html` is rendered in a sandboxed full-screen iframe inside the SPA. It never loads
anything from an external host (the device may be offline): app-specific CSS/JS is inline,
and everything shared comes from the **Jenny Kit** served by the gateway on the same origin.
The app talks to the world only through its own functions and never renders agent
output.

### The Jenny Kit (the graphical standard)

Every app links the kit in `<head>` — never write a custom design from scratch:

```html
<link rel="stylesheet" href="/html-mobile/assets/apps/jenny-kit.css">
```

The kit provides:

1. **Theme tokens** — the kit's own CSS variables, fed at runtime from whichever of Jenny's
   7 themes the user picked (the SDK stamps `data-theme` and applies the palette; the values
   in the kit stylesheet are only the fallback). **Always color with the variables, never
   with hardcoded hex values** — a hex ignores the theme and stays identical on all 7, which
   is exactly what makes an app look foreign. The vocabulary:

   | Group | Tokens |
   |-------|--------|
   | Surfaces | `--bg-solid` (page), `--bg` (topbar), `--bg2` (card), `--bg3` (code/pre) |
   | Text | `--text`, `--text2` (secondary), `--text3` (faint), `--heading` |
   | Lines | `--border`, `--border2`, `--glass-border` |
   | Fills | `--glass`, `--glass-strong`, `--hover-bg` |
   | Accent | `--accent`, `--accent-hover` (pressed), `--accent-subtle`, `--on-accent` (text *on* accent) |
   | Status | `--green`, `--warning`, `--error` (+ `--success-bg`, `--warning-bg`, `--error-bg`) |

   Note `--green` is a fixed green on purpose: it is the one signal where the color carries
   the whole message (`.badge-ok`), and some themes resolve their own "ok" to ivory or to
   the same yellow as their warning.
2. **Classless base** — semantic HTML is styled out of the box: `h1`–`h3`, `p`, `button`,
   `input`, `select`, `textarea`, `table`, `dialog` all look native with zero classes.
   Prefer semantic HTML; reach for classes only when a component below fits.
3. **Component vocabulary** (the only classes to use):

| Class | Use |
|-------|-----|
| `.topbar` | Sticky header for **contextual action icons only** (search, filter, add...) — see note below |
| `.card` | Grouped content block with padding and subtle border |
| `.list` / `.list-row` | Tappable rows; put a `<small>` inside for the secondary line |
| `.badge` (+ `.badge-ok` `.badge-warn` `.badge-err`) | Small status pill |
| `.stat` | Big value + label, for dashboard numbers |
| `.btn-primary` | Accent call-to-action (plain `<button>` is the neutral variant) |
| `.fab` | Floating action button, bottom-right |
| `.grid` | Responsive 2-column card grid |
| `.empty` | Centered muted placeholder for empty states |

**Do not put the app's `<h1>`/title inside `.topbar` (or anywhere).** The host SPA already
renders a chrome bar above the iframe showing the app's display name (from `app.json`'s
`name`) plus a close button — an `<h1>` inside the app repeats that title a second time,
stacked right below it. `.topbar` exists only for **contextual action icons** the app itself
needs (search, filter, add, sort...); if the app has none, omit `<header class="topbar">`
entirely and start the body directly with `<main id="app">`.

4. **Icons** — Tabler webfont, imported by the kit itself: `<i class="ti ti-plant"></i>`.
   Never inline custom SVG icon sets.
5. **Charts** — for any graph, use the kit helpers built on the bundled d3 (do not write raw
   d3):

```html
<script src="/html-mobile/assets/vendor/d3@7/d3.min.js"></script>
<script src="/html-mobile/assets/apps/jenny-charts.js"></script>
<script>
  JennyCharts.line(el, points);        // [{x: Date|number, y: number}] — trends over time
  JennyCharts.bars(el, items);         // [{label, value}] — comparisons
  JennyCharts.gauge(el, value, max);   // single percentage/level (e.g. humidity)
</script>
```

### The house layer: an app with more than one page

Add `class="house"` to `<body>` and the app takes the *shape* of the user's theme too, not only
its colours: the SDK stamps the theme's name on `<html data-house="…">` and the kit gives each of
the 7 themes its own display font, corner radius, border weight and shadow. Use it for any app
with a screen of its own that the user comes back to. The classes below work only under
`body.house`.

| Class | Use |
|-------|-----|
| `.head` with `.eyebrow`, `h1`, `.sub` | The top of a page: a small line of context, then **what matters now** in the display font ("In 12 days", "Good evening."), then one quiet line. Never the app's name — the host bar shows it |
| `.lab` | A small uppercase label above a group |
| `.sheet` (+ `.bare`) | The content block of the house (instead of `.card`) |
| `.irow` (+ `.off`) with `<i>`, `<div><b>…</b><small>…</small></div>`, `.tag` or `.at` | A row with an icon in front, a title, a small line, and a label or a time at the end |
| `.trio` | Three numbers in a row, each `<div><b>7.5</b><small>sleep</small></div>` |
| `.num`, `.display` | A number in the theme's number font; any text in the display font |
| `.cta` (+ `.ghost`) | The one full-width button of a page |
| `.tabbar` with `<button class="on"><i class="ti ti-sun"></i>Today</button>` | The app's pages, fixed at the bottom; put `has-tabbar` on `<body>` too so the page ends above it |

Rules of the house layer:

- **Pages go in the bottom `.tabbar`, two to four of them. Never a row of steps or tabs at the
  top**: the top of a page says what matters now.
- One `.cta` per page at most. Everything else is a row or a quiet button.
- Hide the tab bar (`hidden`) while the user is inside one focused task (a card session, a form),
  and remove `has-tabbar` from `<body>` for that time.
- Build your own pieces from the tokens, so they follow the theme: `--font-display`,
  `--display-weight`, `--display-size`, `--display-track`, `--font-num`, `--num-weight`,
  `--sheet-radius`, `--btn-radius`, `--bw` (border width), `--sheet-shadow`. Never name a font.
- An app whose own classes are called `.sheet`, `.lab` or `.head` already should not add
  `house`: use the tokens alone.

### Skeleton

```html
<!DOCTYPE html>
<html lang="en"> <!-- the user's language -->
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Plants</title>
  <link rel="stylesheet" href="/html-mobile/assets/apps/jenny-kit.css">
  <script src="/html-mobile/assets/apps/jenny-sdk.js"></script>
  <style>/* app-specific tweaks only — keep minimal */</style>
</head>
<body>
  <!-- No <header class="topbar"><h1>...</h1></header> — the host chrome already shows the
       app name. Add a .topbar only if you need action icons (search, filter, add...). -->
  <main id="app"><div class="empty">Loading…</div></main>
  <script>
    async function render() {
      const { records: care } = await jenny.call('care.query');
      /* build DOM from data using the kit vocabulary */
    }
    render();
    // Re-render when the agent changes this app's data while the app is open.
    window.addEventListener('jenny:data-changed', render);
  </script>
</body>
</html>
```

The SDK (`jenny-sdk.js`, load it in `<head>` before app code) handles everything transport-
and theme-related: it stamps the theme, exposes `jenny.call(name, params)` (for a data function it resolves the
envelope described above — `.records`/`.record`/`.deleted`; for a Python function, the dict
the function returned; it throws `Error` with the message on a failure or a refusal),
`jenny.discuss(text)`,
`jenny.navigate(label, state)` / `jenny.back()` (see below), and re-dispatches agent-side
data changes as the `jenny:data-changed` window event.

### Internal navigation and the Android back button

The app fills the whole screen and the phone's back button is the only way out of it. The
host SPA has no idea what the app is showing (the iframe has an opaque origin), so it asks:
**every internal screen change must be declared with `jenny.navigate()`, otherwise Back
closes the whole app instead of going up one level** — and the user loses the sub-screen,
the half-filled form, everything.

```js
function openDetail(id) {
  jenny.navigate('#detail', { id });   // declare the level BEFORE painting it
  paintDetail(id);
}

// Back (hardware button or jenny.back()) replays the previous level here:
window.addEventListener('popstate', (e) => {
  if (e.state && e.state.id) paintDetail(e.state.id);
  else paintList();
});
```

- `jenny.navigate(label, state)` pushes one logical level. `label` is only a readable name
  for the screen — the SDK deliberately never writes the browser history (entries pushed
  from the iframe end up in the WebView's joint history and survive the app being closed,
  leaving dead back presses behind). `state` comes back in the `popstate` event.
- `jenny.back()` pops one level and fires the synthetic `popstate`. Wire the app's own "←"
  buttons to it so they behave exactly like the hardware key.
- A slip on the board opens the app on its page: `jenny.page` holds the component's `opens`
  (`""` for the home). Paint that page first, as the first level — Back from it closes the app.
- A `<dialog>` opened inside the app counts as a level automatically — the SDK watches for
  it and closes the topmost one on the first Back press. Nothing to declare, but do use
  `<dialog>` (or kit markup) rather than a hand-rolled `<div>` overlay, or Back will skip
  straight past it and close the app.

### Sandbox rules (the iframe is sandboxed — these WILL break the app if ignored)

- **No `alert()`, `confirm()`, `prompt()`** — the sandbox has no `allow-modals`; they
  silently do nothing. Build dialogs with `<dialog>` or kit markup.
- **No `<form>` at all** — there is no `allow-forms`, and the submission is blocked *before*
  the `submit` event is fired, so `event.preventDefault()` never runs and cannot rescue it.
  Use a plain `<button type="button">` with a click handler, add a `keydown` listener for
  Enter on the input, and call `jenny.call(...)` from the handler. The draft refuses a
  screen with a `<form>`, a modal call or a direct `/api/apps/` fetch.
- **Never call the functions API with `fetch` directly, and never with POST or custom
  headers** — the gateway is GET-only and cannot answer CORS preflights. Always go through
  `jenny.call()`, which issues the correct simple GET.
- **Keep a single call's params under ~6 KB** (they travel in the request line).
- **Inline everything app-specific** — only the `app/` subfolder is web-served (manifest,
  AGENT.md and `data/` are never reachable over HTTP); prefer a single `app/index.html` and
  link only `/html-mobile/assets/...` shared resources.

### Rules

- Mobile-first; the iframe is full-screen on a phone.
- Every internal screen change goes through `jenny.navigate()`, and the app restores the
  previous screen on `popstate` — otherwise the back button closes the whole app instead of
  going up one level.
- All state changes go through the app's functions — the screen never writes files or calls
  external hosts directly: a server is reached by a Python function with `net`.
- No external hosts anywhere (`https://...` in `src`/`href` fails validation); gateway paths
  (`/html-mobile/assets/...`) are the only allowed shared resources.
- The screen can reach only the gateway: an image URL kept in a record (a photo found on the web)
  does not load. Save each photo into the app with `download_file` and `app=<slug>`, store the
  name it returns in the record, and show it with `jenny.media(name)`. The same folder
  (`data/media/`) feeds the `photos` block.
- Hand-off to chat (e.g. a "Discuss with Jenny" button on selected content) uses the SDK's
  `jenny.discuss(text)`; the reply arrives in chat, never inside the app.
