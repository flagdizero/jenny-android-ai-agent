---
title: Mini-apps (Jenny Apps)
source: docs/using/mini-apps.md
---

# Mini-apps (Jenny Apps)

A Jenny App is a small app that Jenny builds for you on request — a shopping list, a portfolio you update, a reading from a device on your network. Most apps are **general**: they live in the **App** page, and you can also put one on a notebook's board as a card of its own, where its live value takes the place of the photo and a tap opens it. An app can instead belong to a notebook and keep its data there; one of those can run the notebook (page using/flows).

An app is **data, functions and a screen**, and every part is optional:

- **data** — the app's own lists and records;
- **functions** — what the app can do. Adding, changing and reading its records comes ready; anything more (a rule to check before saving, a total, a call to a server of yours) is a piece of Python that Jenny writes with the app. Jenny calls a function when you ask in chat, a button on the screen calls the same function, and a function can also run by itself — every few minutes (a sensor, a price), or whenever the app's data change — with no model involved;
- a **screen** you open and use — a list you check off, a form you fill in;
- a **summary**: how the app shows outside its screen — a **strip** on a notebook's board, with a few blocks Jenny picks for it (a value and its trend, a list to tick, a week, buttons…).

## Apps vs. skills

Jenny has two ways of gaining a new capability, and they answer different questions:

- **If it needs a screen, a live value or a place on a board, it's an app.** A Jenny App has its own UI you open from the App page (see Phone app launcher (page using/app-launcher)) — a list you check off, a form you fill in — or a value that keeps itself fresh, or both.
- **If it only lives in chat, it's a skill.** A skill just teaches Jenny a procedure — there's nothing to open. See Skills (page using/skills).

An app can still talk to Jenny (see Directionality (page using/mini-apps#jenny-and-the-app-talk-in-one-direction) below), and it can integrate with an external server, but the defining trait is: does the user need to look at a screen for this, or does it just happen in conversation?

## Creating an app

Apps are created only through chat — there is no app editor or "new app" button. The home's Apps page says so in a tile at the top, **Ask Jenny for an app**, which opens the chat with an example already in the field (change it before sending). Just ask, in your own words, in the personal chat or in a notebook's chat: "make me an app for tracking my plants", "I want to note my ETF purchases and see what the portfolio is worth".

<p align="center"><img src="../img/apps.png" alt="A mini-app Jenny wrote on request: a meal log for a cat, with today's total and the meals" width="300"></p>

Jenny walks you through the design conversation (what the app tracks, what it must be able to do), then hands the work to an `app-builder` helper: it writes the app with the built-in `app-creator` skill and tests it on the app's real data, and Jenny looks at the values it read before publishing it. Whenever the app keeps something — a value it computes or reads, or data it writes — Jenny also decides its summary by herself: you are never asked "do you want a widget?". When you ask for a change, it goes back to the same helper, which already knows the app's code; if your request can be read two ways (add to an amount, or set the total), Jenny asks first. Nobody can run the app's screen before you do, so after a change to it Jenny tells you what to try rather than saying it works.

### An app exists only once it works

Jenny checks an app before saving it: the files must be valid, an app that keeps something must have its summary, its Python must load, and the functions that run by themselves run once on the app's real data. If anything fails, nothing changes — a new app does not appear, and an app you already had keeps running as it was — and Jenny fixes it in the same conversation. When it works, the app is in the App page at once, with its functions, and Jenny tells you the first real value.

There is nothing to approve. If you do not like an app, delete it: it goes to the trash, and you can put it back (see Deleting an app (page using/mini-apps#deleting-an-app)).

Editing an existing app works the same way: long-press its icon in the App page and choose **Edit** — this takes you to the chat with `I want to edit the Jenny App "{name}" (slug: {slug}). Can you help me?` ready to finish.

In the home, the same card also has **Add as a page**, which puts the app in the row of pages along the top, next to the chat: see Tour of the WebUI (page using/webui-tour#the-pages).

## Where an app lives

Every app is a folder under `workspace/apps/<slug>/`:

| Path | Contents |
|---|---|
| `app.json` | The manifest (format 3): name, icon, the data, the functions, the state, the hosts it may call and the keys it needs, and the summary. |
| `AGENT.md` | Context for Jenny about the app — what it's for, preferences, thresholds. Not part of the technical contract, just briefing notes. |
| `run.py` | The Python functions, if the app has any: one `def name(ctx, ...)` per function declared in `app.json`. |
| `lib/` | The rest of the code, when `run.py` is not enough: any number of Python modules that `run.py` imports. |
| `app/index.html` | The screen, if the app has one. HTML and JavaScript. Only this `app/` folder is served over the web; the manifest, `AGENT.md`, `run.py`, `lib/` and `data/` are never reachable by URL. |
| `data/` | JSONL collections that hold the app's data, shared between the app and Jenny. |

Because it's a normal folder in the workspace, you can also open and edit these files by hand from **Settings → Workshop → Files** (see WebUI tour (page using/webui-tour)). Jenny's own file tools cannot write an app's code (`app.json`, `run.py`, `lib/`, `app/`): only the `app` tool can, so every change is checked — and tried — before it goes live. `data/` and `AGENT.md` she can change freely.

## Jenny uses every function through one tool

Each function of an app is something Jenny can call with the `use_app` tool — for a "plants" app with a `water` function, that's `use_app(app="plants", fn="water")`; the ready ones on the data are named after their collection (`care.add`, `care.query`). Her instructions list every app's functions as short signatures (`water(plant, litres?)`), and `use_app` with only the app returns their full parameters. The list follows `app.json` as it changes, with no restart needed.

One tool for all apps keeps the fixed part of every request small and the same from one message to the next.

A function that takes long can run **in the background**: Jenny gets an answer at once, goes on with you, and — if the app asks for it — is woken with the result when the function ends.

This has a consequence worth calling out explicitly: **Jenny can read and modify an app's data even while the app is closed.** A closed app is just unrendered HTML; nothing stops Jenny from appending a record to its `data/` collection because you asked her to in chat. The reverse is not true — see below.

### Jenny and the app talk in one direction

- **Jenny → app**: always possible, whether or not the app is open on screen.
- **App → Jenny**: the screen can hand off to chat through an explicit user action, `jenny.discuss()`, which switches you to the chat view with the app's context pre-filled. Besides that, an app's code can leave Jenny one short line she reads at each turn of the notebook where the app lives ("15 exchanges so far"), and a background function can wake her when it ends. Jenny's replies always land in chat — they are never rendered inside the app itself. The app stays a deterministic screen; the thinking happens in one place only.

## Apps on a notebook's board

An app about a subject — the moisture of a bonsai, a portfolio — can also sit on a notebook's board (page using/board), and stay in the App page as well. You **place** it as a **card of its own**: a strip, in one of four sizes, showing the blocks Jenny chose for it — see App cards (page using/board#app-cards). Tapping it opens the app's screen (an app with no screen opens the card's drawer, which starts from the same strip); up close, its ticks and buttons work right on the board.

An app never goes inside another card's drawer. When it belongs with a subject that is already on the board — the *Portfolio* app and the *ETF* card, the *WaterBot* and *Acerello* — the two cards are tied by a **thread**, and the subject card keeps its own photo.

The same app can be placed as many cards, each with its own parameters (which sensor), and every placement is a view of the same app: removing a placement never touches the app or its data. To place one, ask Jenny ("put the portfolio next to ETF"), use **Put in a notebook…** on the app in the App page, **+ Add a section → App → Or put one of your apps next to it…** in a card's drawer, or **New card** on the board. Apps placed inside a drawer by an older version stay there and keep working.

**A placement is also a permission.** A notebook's chat can change only the apps placed on its board: "I bought 4 VWCE" said in *Money* lands in the ETF app placed there, while from another notebook, where the app is not placed, it can be read but not changed (Jenny says so, and offers to place it). The personal chat can use every app.

When an app's card changes state (goes into alarm, stalls, comes back), Jenny writes **one** journal line in the notebook; the readings themselves never go into the wiki.

## What an app can and cannot do

Apps run inside a sandboxed iframe with `allow-scripts` only. That means:

- No native `<form>` submission, no `alert()`/`confirm()`/`prompt()`, and no direct `fetch()` calls out of the app's own JavaScript. All data access goes through the app SDK's `jenny.call()`.
- The app cannot navigate the rest of the WebUI or touch the chat DOM.
- The key the app's screen is handed opens only its own files and functions. It is not the key the WebUI itself uses, so an app — or something injected into one — cannot change your settings, read your conversation, or talk to Jenny through the gateway.

The ready functions on the data (add/set/update/delete/query on a `data/` collection):

| Limit | Value | What happens beyond it |
|---|---|---|
| Collection size | 5 MB per collection | Adds, sets and updates fail with HTTP 413. |
| Query result size | 200 records by default | Records are read oldest-first and the list is cut at the limit, so once a collection passes it, the *newest* records are the ones silently left out — not the oldest — unless the app asks for a higher limit. |
| Malformed line in a collection | — | Skipped silently; only a warning is written to the log. |
| Updating/deleting a record that doesn't exist | — | Fails with HTTP 404. |

Python functions:

| Limit | Value |
|---|---|
| Time | 20 seconds by default; a function can ask for up to 10 minutes (1 minute for one that runs by itself) |
| What it writes | Only the app's own collections it declares, all at once when it ends: a function that fails or says no leaves nothing half-written |
| Files | It reads the workspace and writes no file |
| Network | Only the hosts the app declares, at most 4; no redirects; 256 KB per response; LAN addresses are allowed, loopback and link-local (cloud-metadata) addresses are blocked |
| Result | 200 KB |
| Parameters from the screen (GET, ~6 KB budget) | Calls with a larger encoded parameter payload fail with HTTP 413 |

### An app for a server of yours: keys and passwords

An app can be the client of a service — yours, or one you have an account on. If the service wants a key, the app **asks you for it**: in its own screen, usually the first time you open it, or — for an older app — when you long-press it in the **App** page and choose **Keys**. You type the key once; from then on Jenny adds it to the app's requests to that one server, over HTTPS only.

An app can also **read your mail**. Then it asks for a mailbox in its own screen: the address, the server (your provider's IMAP server, for example `imaps.aruba.it`) and the password. Jenny tries the login before saving it, so a wrong password shows up right away, and the password goes only to the server you typed with it. An app can hold up to 8 mailboxes. Reading never marks a message as read, and an app that reads mail cannot talk to any other server.

Whichever way you type it, the key or the password is kept by Jenny, not by the app: the app's code never receives it, Jenny never reads it, and the app's screen sees it only while you type it — there is no way for it to read it back. It is kept on the phone outside the workspace, so it is in no snapshot, no backup and no Drive copy: after restoring Jenny on a new phone you type it again. Never paste a key or a password in chat for Jenny to "put in the app": she will tell you to type it in the app instead.

This keeps the password out of the app's code, its data, the chat and the model. It is not a wall: the app's code runs inside Jenny, so an app written on purpose to look for it in memory could find it while it is working. Give a password only to an app you trust — one you made, or one from the Shop.

## Apps whose screen is a server: external views

Normally an app's screen is its own `app/index.html`. An app can instead declare, in `app.json`, `"view": {"kind": "external"}` together with a `server.baseUrl`: then its screen *is* the page that server serves — a dashboard already running on a device in your house, say. A manifest that asks for an external view without a `server.baseUrl` is rejected and the app shows up as broken.

Jenny does not put that address straight in a frame, because the app's network policy allows plain `http://` only to the phone itself. Instead the gateway starts a small proxy on the phone's loopback address, in front of that one server, and the app opens through it. The proxy exists only while the app is open (and closes itself after 30 idle minutes), it only ever talks to the server named in the manifest, and the address it hands the WebView cannot be used by another app on the phone. If it cannot start, you get "Could not open the external view" with the reason.

What you notice as a user:

- The app's row in the drawer carries a small cloud glyph, tooltip **Has its own server** (any app with a `server.baseUrl` gets it, external view or not).
- **Add as a page** is greyed out with the reason "It opens outside Jenny, so it can't be a page": an external view is not something the home can hold as one of its own pages.
- A plain `http://` address in an ordinary app's frame does not load; the message says it needs an https server or an external-view app.

## When an app is broken

If a manifest fails to load — malformed JSON, an invalid function definition — the gateway never crashes. The app simply shows up in the app drawer with an alert glyph and the readable error in red on the second line of its row, where the description would be. Tapping it prompts: `The app "{name}" is broken: {error}. Ask Jenny to fix it?` — confirming writes the error into the chat's message box, ready to send, so Jenny can look at the files and repair them. Since the app generator is itself an LLM, occasionally getting a manifest wrong is expected, and this is the recovery path.

**Apps written before December 2026 show up as broken with "old format".** The way apps are described changed (one kind of thing, the function, instead of actions plus a reader), and there is no automatic translation. The same recovery path applies: tap the app, let Jenny fix it, and she rewrites it in the new format. Your data are not touched — the records stay where they were and the rewritten app finds them. After the update Jenny also says it once in the main chat, naming those apps; an app that came from the Shop is updated from the Shop instead, which brings the new version and keeps its data.

## Deleting an app

Long-press an app's icon on the **App** page and choose **Delete**. There is no question first: the app goes to the **trash** — its whole `workspace/apps/<slug>/` folder, `data/` included, moves to `workspace/apps/.trash/<slug>-<time>/` — and **Undo** appears for a few seconds. In the trash the app has no tools, does not open and is not on the grid; if you had pinned it as a page of the home, the page goes.

Once something is in the trash, a **Trash · N** row appears at the bottom of the App page. It lists what you deleted, with how many records each app holds, and offers **Put back** — the app returns with all its data, unless an app with the same name exists again — and **Delete for good**. That last one is the only way an app's files are erased, and the only place that asks first, saying how many records go with it. A drawer section showing an app that is in the trash says so, with **Put the app back**.

## See also

- Skills (page using/skills) — the chat-only counterpart to apps.
- Notebook board (page using/board) — the drawers an app's `section` view appears in.
- Backup and restore (page using/backup) — apps and their data are included in both encrypted backups and local snapshots.
- Tool reference (page reference/tools) — how app-generated tools fit alongside Jenny's built-in tools.
