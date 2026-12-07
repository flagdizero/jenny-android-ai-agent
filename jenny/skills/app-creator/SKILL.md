---
name: app-creator
description: >
  Create, update or repair Jenny Apps (folders in workspace/apps/: data, functions in Python,
  a self-contained HTML UI, and agent context). Use when:
  - User asks, in any language, to create or build an app ("create an app", "make me a Jenny App for...")
  - User taps the "+" button in the Jenny Apps grid
  - User wants to connect an external server (REST API) as an app with UI
  - An app is listed as BROKEN with "old format": rewrite it in format 3
  Do NOT use for skills (chat-only capabilities, no screen) — use skill-creator for those.
locked: true
helper: app-builder
---

# App Creator

A Jenny App is a folder in `apps/<slug>/` (workspace-relative). Where it lives is decided by
code, from the chat it is born in — never write `lives` in `app.json` yourself:

- made in the **main chat**, it is **general**: it is in the App page, every chat can use it;
- made in a **notebook's chat**, it **belongs to that notebook**: it goes on that notebook's
  board when it goes live, only that notebook's chats use it, it is not in the App page, and it
  goes away with the notebook. Its code still sits in `apps/<slug>/`, but the records it writes
  stay in the notebook. Anything you ship in `data/` with the app (a list of words, of units)
  is **shared and read-only**: a function that writes to such a collection is refused. Keep
  what the user writes in collections you do not ship.

An app is **data + functions + a screen**, every part optional:

- **data** — collections declared in `app.json`; each gets ready functions (add, update,
  delete, query) with no code;
- **functions** — Python in `run.py` (with its own modules in `lib/`): a rule checked before
  saving, a total, a call to a server. You call them with `use_app`, a button of the screen
  calls them the same way, and one can run by itself on a clock or when the data changes;
- a **screen** (`app/index.html`) for the user;
- **components**, the way it shows on a notebook board: the app is its **icon**, and next to it
  hang one or more read-only **slips** of a few blocks (a value, a list, a week…) that the house
  draws. A tap on the icon opens the app; a tap on a slip opens the app on that slip's page.

If it needs a screen, a live value or a place on a board, it's an app; if it only lives in
chat, it's a skill.

```
apps/<slug>/
├── app.json        # manifest, "format": 3: data, functions, state, net, secrets, components
├── AGENT.md        # context for the agent: what the app is, preferences, thresholds
├── run.py          # optional: the Python functions, `def name(ctx, **params)`
├── lib/            # optional: the modules run.py imports (`from lib import x`)
├── app/
│   └── index.html  # optional screen (HTML/JS); only app/ is web-served
└── data/           # app state (collections), shared between UI and agent — never web-served
```

<rule>
**Write apps only with the `app` tool — never with write_file, edit_file or python_exec**
(they refuse app code). `app action=draft` validates the files, loads `run.py` and runs once,
on the app's real data, the functions that run by themselves; when something fails nothing
changes (an existing app keeps running as it
was): fix it with `app action=edit`. What happens when it works depends on your `app` tool:

- it has `draft` and `publish`: the app is **live at once**, and the reply carries its first
  real value;
- it has `publish` but no `draft` (a notebook chat): you do not write the files — spawn an
  `app-builder` with what the user wants, check the values it reports, then
  `app action=publish`;
- it has `draft` but no `publish` (you are the app-builder): the new version waits for the
  main agent to publish it — report what you built and what it read.

There is nothing for the user to approve; an app they do not like, they delete.
</rule>

<rule>
**Every app that keeps state declares `components`** (see the reference): a `state`, or any
function that writes, means there is something to show at a glance — "38 %", "4 to buy",
"€ 12,430". Do not ask the user whether they want them, nor which blocks: choose them yourself
from what the app is for — usually one component, the one thing that matters first plus at most
one or two blocks of context; a second one only for a page of the screen the user looks at on
its own. The slip's size (S/M/L/XL) follows from the blocks. **Slips only read**: a tick, a
button or a counter lives in the screen, never on the board. An app with no state (a
calculator) has none, and shows as its icon.
</rule>

For the full manifest schema, what a function receives and returns, and the UI conventions,
read [references/manifest.md](references/manifest.md) before writing any file.

<rule>
**An app listed as BROKEN with "old format" is repaired by rewriting it, not patched.** Read
its `app.json` and `run.py` with `app action=show`, then draft the same app in format 3: each
old storage action becomes an entry of `data.<collection>.ops` (`add_item` → `items.add`), an
old `http` action or the old reader becomes a Python function, the reader's `fields` become
the `state` block. Keep the collection names: the files under `data/` are not touched, so the
user's records are there when the new version goes live. Update the screen's calls to the new function names in the same draft.
An app listed as BROKEN because of a top-level `summary` gets `components` instead: the old
`summary` becomes the first component (`"id": "main"`, a `name`, the same blocks), and any
`checklist`, `buttons`, `switches` or `counter` block moves into the screen.
</rule>

<rule>
**The app UI runs in an iframe sandboxed with `allow-scripts` and nothing else.** Three
things therefore fail *silently* — no error anywhere, the app just looks finished and does
nothing when tapped:

- **Never use `<form>`.** Submission is blocked *before* the `submit` event fires, so
  `event.preventDefault()` never runs and cannot rescue it. Use
  `<button type="button">` with a click handler, plus a `keydown` listener for Enter on
  the input, and call `jenny.call()` from the handler.
- **Never use `alert()`, `confirm()`, `prompt()`.** There is no `allow-modals`. Build
  dialogs with `<dialog>` or kit markup.
- **Never call `/api/apps/` with `fetch`.** Always go through `jenny.call()` — the
  gateway is GET-only and answers no CORS preflight.

`app action=draft` refuses a screen that does any of the three.
</rule>

<rule>
**Every internal screen change goes through `jenny.navigate(label, state)`**, and the app
repaints the previous screen on the `popstate` event (`jenny.back()` for the app's own "←"
buttons). The app fills the screen and the phone's back button is the only way out: a screen
change the SDK never heard about means the next Back press closes the *whole app*, taking the
sub-screen or the half-filled form with it. A `<dialog>` counts as a level by itself — the SDK
sees it and closes it first — which is one more reason to use `<dialog>` rather than a
hand-rolled overlay `<div>`. See "Internal navigation and the Android back button" in
[references/manifest.md](references/manifest.md).
</rule>

<rule>
**A sideways swipe belongs to the home screen, unless the component under the finger is
dragged sideways.** The user can pin an app as a page of the home, and a left/right swipe
there changes page — a button never keeps it, a sideways-dragged component always does:

- Buttons act on `click`, never on `pointerdown`/`touchstart`: a press that counts on
  touch-down has already counted when the finger turns out to be swiping. Hold-to-repeat
  starts after a delay and stops on `pointercancel` — the app gets one when the page takes
  the swipe.
- A component dragged sideways by your own code (carousel, swipe-to-delete row, map,
  drawing area) declares it with CSS `touch-action: pan-y` (`none` if it also takes
  vertical drags). `<input type="range">` and `overflow-x: auto` rows need nothing — and a
  carousel built on native scrolling (`overflow-x: auto` + `scroll-snap-type`) is such a row:
  `touch-action: pan-y` on it, or on its slides, stops the finger from swiping it at all.
- `touch-action: none` on `body` takes the swipe from the whole app: only for a full-screen
  game.
</rule>

<rule>
**The app speaks the language the user is speaking in this conversation — not the language of
the examples in this skill.** That covers everything the user sees (the `name` and
`description` in `app.json`, UI labels, buttons, placeholders, empty and loading states,
error texts) and everything the agent reads (function and param names, their descriptions,
collection names, `AGENT.md`). `<html lang>` matches it: `lang="en"` for an English
conversation. The examples below are in English only because they are examples: an app
requested in German gets German labels, descriptions and identifiers. If the language is
unclear (e.g. the user tapped "+" and has written nothing yet), use English.
</rule>

<rule>
**Follow the Guided Conversation Flow below.** Ask ONE question at a time. Only write files
AFTER the user has confirmed name and functions in Phase 3 — unless the request already answers
the flow: what the app shows, where the data comes from (or that it is kept locally) and how
often it reads. Then say the plan in one line and build it, without asking for confirmation.
Never write a real secret into any file of the app: declare it in `secrets` (see Secrets below).
</rule>

## Guided Conversation Flow

The quoted lines show what to ask, not the words to use: ask in the user's language.

### Phase 1: Understand Purpose

> Sure! Tell me: what should this app do? What do you want to see when you open it?

If the answer is vague, ask ONE clarifying question with a concrete example.

### Phase 2: Understand Data and Functions

Figure out where the data lives and what the app (and the agent) must be able to do:

> Does the data live on an external server (give me the address and what it answers), or do we keep it locally?

From the answers, derive the data and the functions. Each thing the UI shows or changes, and
each thing the agent should be able to do on the user's behalf, is a function:

- Local data (notes, lists, logs) → a collection in `data` with the `ops` it needs: no code.
- A rule, a computation, several records changed together → a Python function with `writes`.
- An external server → a Python function with `net`, the host in `net`, and — if the server
  wants a key — an entry in `secrets` (the user types the value in the app's settings).

### Phase 3: Propose and Confirm

> Here is my proposal:
> - **Name:** Plants (`plants`)
> - **Data:** `care` (plant, note) — add, query
> - **Functions:** `refresh` (reads humidity from the hub every 30 min), `water` (opens a valve, logs it)
>
> Does that work, or shall we change something?

Slug rules: lowercase alphanumeric with single hyphens, max 32 chars, folder named exactly
after the slug. Function names: snake_case, unique within the app — the agent calls them with
`use_app app=<slug> fn=<name>`, and sees them listed as `name(param, optional?)`.

### Phase 4: Draft the App

Only after confirmation, call `app action=draft slug=<slug>` with `files` (in a notebook chat,
the `app-builder` does this step). The first call of a new app carries `app.json`:

1. `app.json` — follow [references/manifest.md](references/manifest.md) exactly: `"format": 3`,
   the `data`, the `functions`, and the `components` with their `blocks` (and the `state`, if
   a function computes or reads the app's "now").
2. `AGENT.md` — 5–15 lines: what the app is for, user preferences and thresholds learned in the
   conversation (e.g. "water the basil when humidity drops below 20%"), anything the agent
   needs to act well. NOT a copy of the manifest.
3. `run.py` — the Python functions, if any: `def name(ctx, **params):` returning a dict; long
   code goes in `lib/<module>.py`.
4. `app/index.html` — the screen, if any: built on the Jenny Kit (theme tokens, classless base,
   component vocabulary, chart helpers) following the conventions in the reference. Never invent
   a custom design or load anything from an external host.
   An app with more than one page takes `<body class="house has-tabbar">`: pages in the bottom
   tab bar, never steps across the top, and a head that says what matters now (see "The house
   layer" in the reference).

Collections in `data/` are created on first write. If the tool reports a problem, fix it with
`app action=edit` (one exact replacement in one file) and it tries again.

### Phase 5: Tell and Place

Once it is live (after `draft`, or after `publish`), the tool's answer carries the first real
value and says where the app is: check the value, then tell the user, in one or two lines, what
it does and where they find it. An app made in a notebook's chat is already on that board:
nothing to place. A general app made in the main chat is in the App page; if it is about a
subject of a notebook (a plant, a portfolio),
offer to put it on that notebook's board — `app action=place` makes an icon that **is** the
app, with its slips beside it, tied by a thread to the card it belongs with (`card`, e.g. the "Portfolio" app next to "ETF") —
and do it when the user agrees. An app never goes inside another card's drawer. Placing it in a notebook also
lets that notebook's chat use it.

## Secrets

A server that wants a key gets one through the app's **keys**, never through a file:

1. declare it in `app.json` — `"secrets": {"API_KEY": {"host": "api.example.com", "header":
   "Authorization", "prefix": "Bearer "}}` (or `"query": "key"` for a query parameter);
2. tell the user to open the app's settings and type the key under **Keys**;
3. from then on Jenny adds it to every request your functions make to that host. The code
   never sees it, and neither do you.

A call made while the key is missing fails with `missing_secret: …`: say which key is
missing and where to type it. Never put a raw token in `app.json`, `run.py`, `lib/` or
`index.html` (the `app` tool refuses it). If the user pastes a token in chat, do not echo it
and do not write it to any file: point them to the app's settings.

## Boundaries

- Apps live in `apps/`, never in `ui/` — `ui/` is re-extracted from the package on every
  startup and would overwrite them.
- The Python of an app keeps what it knows through `ctx.data` and reaches the world through
  `ctx.http` and the hosts in `net`: it writes no file and runs no process.
- An app speaks to the agent in these ways only: what a function returns to the call that made
  it, the `tell` line of a notebook app, the turn a `background` function with `wake` opens
  when it ends, and — for an app that runs a notebook (`conducts`) — its fixed sentences
  (`says`), chosen by its code as `guide` and `say`, and the stages it shows the user as its
  `path` (see `references/manifest.md`). Proactivity ("let me know if...") is scheduled work on the agent side, offered
  as a follow-up after the app works — where it goes is decided by the recurring-work rule, not
  here.
