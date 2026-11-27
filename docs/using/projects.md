# Notebooks

Everything you say to Jenny normally lands in one continuous personal conversation. A **notebook** is the other kind: a separate conversation bound to one folder, which remembers what it is told by *writing it down* in that folder. It is the same Jenny in both, with the same tools: what changes is the place she writes in.

In the home the personal chat is the **Jenny** page; a notebook opens from the **Notebooks** page on its board, and its chat is behind Jenny — tap her over the board. In the workshop's Console you switch with the chip above the message box: it shows her name (*Jenny* unless you renamed her) when you are in the personal chat, and `wikis › <name>` when you are inside a notebook.

## What a notebook is

A notebook is a folder under `workspace/wikis/<name>/` — the same place [wikis](./wiki.md) live, because a notebook *is* a wiki. There is no separate `notebooks/` directory, and a notebook you create in the app is a wiki like any other.

<p align="center"><img src="../img/notebook-board.png" alt="An open notebook on its board: polaroid cards, an app strip, decks of photos and notes, reminders and threads, under Notebooks › garden" width="300"></p>

A freshly created notebook looks like this:

```text
workspace/wikis/greenhouse/
  AGENTS.md              this notebook's own instructions (its scope, and its id)
  wiki/
    index.md             THE MAP: what this is, what is decided, what is open, which pages exist
    <one page per thing>.md
  raw/
    journal/YYYYMMDD.md  the working journal — one file per day, append-only
    research/            what arrives from outside, copied in verbatim
  log/YYYYMMDD.md        one line per operation
  audit/                 the human correction channel (see the Wiki page)
    resolved/
```

Once the notebook has a [board](./board.md), its files sit beside the rest (`raw/photos/` appears with the first photo added to a drawer):

```text
  board/
    board.json           the board: skeleton, cards and positions, your sections, threads
    cards/<id>.json      each drawer's summary, written from the wiki and regenerable
  raw/
    photos/              photos added to drawers
```

Subfolders under `wiki/` are allowed, not required. Wikis that existed before this layout keep whatever structure they already have — Jenny follows the structure it finds, and that notebook's `AGENTS.md` is the authority on how that one works.

## How a notebook differs from the personal chat

Less than it used to. Jenny is one person with one set of tools in every place; a notebook and the main chat differ in **where things are written** and in what is in front of her.

| | Personal chat | Notebook |
|---|---|---|
| Session history | the `unified:default` session in Jenny's state database | the `project:<name>` session — its own thread |
| Its pages | Jenny's own, in `memory/wiki/` | the notebook's, in `wiki/` |
| A fact about the subject is kept | as a note in the register and on one of her pages | as a note in the notebook's journal and at the bottom of the page it belongs to |
| A fact about **you** is kept | in `USER.md`, at once | in `USER.md`, at once — from here too |
| Where file writes may land | Anywhere in the workspace except the notebooks | **Only inside its own folder** |
| Reminders, cron, scheduled jobs | Yes | With a [board](./board.md) a job belongs to one card or to the whole notebook — Jenny decides — and delivers here (see [Notebook crons](./scheduling.md#notebook-crons)). A personal reminder can be created from here too |
| App data | Read and write | Read yes; change only the apps placed on this notebook's board (see [Apps on a notebook's board](./mini-apps.md#apps-on-a-notebooks-board)) |
| Prompt carries | Your profile, the [list of your wikis](./memory.md#how-jenny-knows-which-wikis-you-have), the titles of her own pages, and the [diary](./memory.md#the-diary-what-happened-in-your-notebooks) | Your profile, the same list of wikis, **this notebook's** board (or an index of its pages), and the diary lines that are this notebook's, about it, or about you. Next to your message, older wordings from `USER.md` of a name you mention ([recall by name](./memory.md#recall-by-name)) |
| Put in order by | [Dream](./memory.md#dream-putting-a-place-in-order), when the conversation goes quiet | Dream, the same way, on this notebook only |

**Who you are travels everywhere.** `SOUL.md` and `USER.md` reach a notebook's turns in full, and a fact about you said inside a notebook is written to `USER.md` in that same turn. What does not reach a notebook is another notebook's diary lines, and the tail of your personal conversation.

**The main chat is kept informed**, because Jenny is one person and should know what you did with her elsewhere. Every note a notebook takes also leaves a row in the register — the fact, who said it, which notebook, and where the full line is — and the main chat sees the last days of those rows in its [diary](./memory.md#the-diary-what-happened-in-your-notebooks). So if you tell a notebook you watched a film, the main chat knows it without being told twice.

**It works the other way too.** In the main chat, when you mention something that belongs to one of your notebooks — the mechanic coming on Thursday for the camper — Jenny notes it as being about that notebook, without you opening it. The notebook reads it from the register, and Dream writes it into the notebook's pages the next time that notebook is put in order, and says so in the notebook's chat. If you *name* the notebook — "put it in the camper notebook" — she writes into its journal and pages directly. She never creates a notebook to do so. And when a conversation in the main chat turns into real work on one notebook's subject, Jenny offers once to continue there: a button under her reply opens that notebook's chat, where she knows what you were in the middle of.

The practical consequence: **a notebook is not private from Jenny, and the main chat knows what happened in it lately** — as one-line events, not as pages. For details, Jenny opens the notebook's journal or pages, or searches with `recall_history`. The main chat on Telegram is the same conversation, and sees the same diary.

## Writes stay inside the folder, reads do not

Inside a notebook, Jenny may read anything in the installation — skills, other notebooks, her own pages, code — but her file tools write only under `workspace/wikis/<name>/`. A write outside is refused at the tool.

Another notebook is changed in two explicit ways, and only when you name it in the turn or in the exchange just before: the tools that work by name — `note`, `page`, `board` — take `notebook=<name>`, and a helper can be started *on* that notebook. A notebook a [plan](./plans.md) holds is changed by that plan only.

This is enforced by the turn's own write boundary, not by a prompt asking nicely, and it survives delegation: a subagent spawned from a notebook turn gets the installation as a read-only extra and the notebook folder as its only writable root. It also applies to code — inside `python_exec`, `open(..., 'w')` and `os.remove` on a path outside the notebook are refused the same way.

## Creating a notebook

In the home, tap the round **+** on the **Notebooks** page; in the workshop's Console, tap the chip above the message box, then **New notebook...**. Two questions follow.

1. **Notebook name.** Letters, numbers, dot, dash and underscore; it must start with a letter or a digit and fit in 64 characters. No spaces and no accents — this name is a folder name *and* a conversation address, so `Greenhouse Notes` and `caffè` are refused. The rule is written under the field, and a name that breaks it keeps the dialog open with what you typed and the reason underneath, so you can fix it in place (the same goes for **Rename**). If the name already exists you get a warning rather than a refusal ("If it was left half-built I'll finish it, otherwise the creation will be refused") with a **Try anyway** button. If the name matches a conversation whose notebook folder is gone, you are asked first — "“name” still has a conversation", with the number of messages — and choose **Pick it up** to carry on in that chat or **Start clean** to throw it away.
2. **What is it about** — one line: what belongs here and what does not. This is required; without it the chat starts on nothing. It is stored as the notebook's summary and as the opening line of both `AGENTS.md` and the map, and it is capped at 500 characters.

On success you land straight in the new notebook's chat, and Jenny speaks first: a short greeting, written by the model from the name and the line you just wrote, that names two things you can do there (for this topic: pages from what you tell her, the board, a reminder, an app) and says you can ask what else. If the model cannot be reached, or takes more than 15 seconds, a fixed sentence takes its place ("Hi! This is our space to talk about: …"), so the chat never opens empty.

A notebook is learned by using it. Ask "what can I do here?" and Jenny answers from that notebook as it is now — its pages, its board or why it has none, its reminders, its apps, the **Plan** button. The first time a turn in a notebook takes more than a minute, a dashed note under the reply suggests the step-by-step plan, with **Make me a plan**, which turns on the Plan button; it is offered once per notebook on this phone. A conversation you chose to pick up is not greeted. In the home the chat opens over the notebook's [board](./board.md), which you find when you close it; you can ask her for the sections you want in its drawers while the board is still empty. The scaffolding — folders, `AGENTS.md`, an empty-but-structured `wiki/index.md`, today's `log/` entry — is written for you; nothing that already exists is overwritten, which is why re-running the creation on a half-built folder repairs it instead of clobbering it.

Later, once the notebook has some pages, `/init` inside it rewrites that notebook's `AGENTS.md` from what the folder actually contains — its scope, the conventions the pages already follow, and the open questions. Outside a notebook, `/init` refuses and tells you to open one (in the home from the **Notebooks** page; the server's text also mentions the workshop's chip above the composer, and still calls the notebook a *project*).

To **delete** a notebook, in the home press and hold its row on the **Notebooks** page (the card that opens also has **Open**, **Add as a page** and **Rename**) and choose **Delete**; in the workshop, open the chip and tap the bin on its row. Then confirm. The confirmation names how many messages of its conversation go with it, because a notebook's chat is deleted together with its folder. The workshop's file browser (Memory drawer → **The real files**) offers the same thing from the notebook's folder. (Deleting the folder by hand, or over [ssh](./ssh.md), also works but leaves the conversation behind under a name that is now free — which is why the file browser refuses that route and routes you to the notebook delete instead.)

A folder whose name breaks the naming rule is not listed as a notebook and cannot be opened as a conversation. It appears instead under a **Cannot be opened** heading — on the **Notebooks** page and in the chip's list — with a line saying why, so it does not look deleted. There is no file manager to fix it from the home: ask Jenny from the personal chat to rename it (letters, numbers, dot, dash, underscore), and it becomes a notebook.

## The switch beside the chip: Writes or Read-only

This is a workshop feature: the home has no such switch, and a message sent from the home always goes out with writes on. In the workshop's Console, next to the chip, is a two-state switch — **Writes** (pencil) and **Read-only** (eye). It applies to both kinds of conversation, and it answers one question about the message you are *about to send*: may it change anything on this device?

- **Writes** is the default. The chat can create and edit files, download, capture to a notebook's journal, schedule reminders, install an app update.
- **Read-only** means nothing on the device changes. Jenny still reads anything, still runs code that computes and reports, still answers and still messages you. What it does instead of writing is *describe* the change: which file, what would go in it, and why. That description is the deliverable, not a preamble to an attempt.

What read-only refuses, concretely: `write_file` / `edit_file` / `apply_patch`; every write route inside `python_exec` (including `open(..., 'w')`, `os.remove`, `shutil.rmtree`); downloading a file; appending to a notebook journal; adding, listing or removing scheduled jobs; changing mini-app data; installing an app update. Delegating does not lift it — a subagent runs under the same restriction. One thing stays open on purpose: `ssh_exec`, because a remote machine is a different axis from this device.

The switch is remembered **per conversation, in memory only**. Reloading the workshop starts you back in the personal chat with Writes on. The state is not held on the server: the flag rides along with each message you send, so what you saw on screen is what the turn actually got.

## Capture: the conversation is a source

This is the point of a notebook. With writes on (always, in the home; the **Writes** side of the switch in the workshop), anything you say that will still be true next week is kept *before* Jenny answers you, as a **note**.

- **Yes**: a constraint, a decision, a preference, a name, a date.
- **No**: mood, courtesies, the thread of the discussion.

A note is one line, written by code in three places at once:

```text
raw/journal/20260824.md        - 09:14 — the launch date moved to the second week of October
wiki/launch.md  (at the bottom) - 2026-08-24 09:14 — the launch date moved to the second week of October
memory/history.jsonl           the same line, with the notebook, the page and who said it
```

The journal is append-only by construction — nothing rewrites a line once it is there. The line at the bottom of the page waits there, readable, until the section it belongs to is rewritten; then it leaves the bottom, because the page now says it.

Things that follow from this design:

- **Jenny does not ask permission to write, and does not announce it.** The switch already answered that question. If you do not want a turn to capture, flip the workshop's switch to Read-only — in read-only the capture instructions are not even part of the prompt.
- **A note is not yet the page.** The page is rewritten — one section, the one the note belongs to — when you ask, or by [Dream](./memory.md#dream-putting-a-place-in-order) when the conversation goes quiet. Dream tells you in this chat what it changed, and you can go back to before.
- **Said or inferred.** A note records whether you stated the fact or Jenny concluded it. The code decides, not the model: *said* needs the note's names and numbers to be in your own message.
- **A fact about you leaves the notebook.** Your health, your family, what you like: that goes to `USER.md`, from any chat.

What arrives from outside — an article, a document, a page you pasted — goes verbatim into `raw/research/` first, and into a page second, with the page naming the file it comes from.

## What Jenny actually sees: the board, the map and the pages

**Pages are not put in front of the model.** Until version 2.0.0 up to 6,000 characters of pages were injected into every turn of a notebook; on real notebooks that was one to four pages out of twenty to fifty, paid for on every message. Now Jenny has an index in hand and opens the pages a question touches — and names them in her answer.

What a turn in a notebook carries:

**The board**, when the notebook has one with at least one card: one line per card — its name, its brief, its nearest reminder, and a problem flag when a mini app in its drawer is in alarm or stalled — plus how many pages are off the board, within **2,000 characters**. When your message names a card by its title, that card's whole drawer (up to 2,500 characters, at most two drawers per message) is added to that turn's context — next to the time, not in the cached system prompt, so a message that names nothing costs nothing extra. See [Notebook board](./board.md).

**An index of the pages**, in a notebook without a board (or with an empty one): the titles, computed by code from the folder, most recently changed first, within **2,000 characters**. `wiki/index.md` — the map — still exists and Jenny can read it, but it is no longer injected: an index the code computes cannot fall behind.

**The notes of the last days**: the notebook's own lines of the [diary](./memory.md#the-diary-what-happened-in-your-notebooks). They are what stays in hand of what you said lately, before it is in a page.

Consequences worth knowing:

- **A page that is not in front of her is not missing.** `read_file` opens it, and `notebook action=read_many` opens up to thirty at once.
- **There is no size limit on a page.** A long page is read like a short one. A page that talks about two things is better as two pages, and you can ask Jenny to split it: the sections move word for word.
- **Answers should cite.** Jenny is told to name the pages she leant on, as `[[page-name]]`. An answer that cites nothing is the visible sign that she did not look.
- **The view is frozen for the length of a conversation.** A card you add in the middle of a chat reaches Jenny once, with the next turn, instead of changing the cached prompt.

To find what is broken in a notebook — dead links, a card naming a page that is gone — ask Jenny to check it: `notebook action=check` lists each with its file and line.

## History, and when it gets compacted

A notebook's conversation is compacted like the main one. When it has been quiet for `idleCompactAfterMinutes` (15 by default), [Dream](./memory.md#dream-putting-a-place-in-order) first reads what was said and keeps it as notes and pages; then the oldest part of the conversation is replaced by a summary — **only up to the point Dream has read**. What Dream has not read yet is never compacted away.

Until version 2.0.0 a notebook's chat was never compacted for sitting idle, because what had been said was nowhere else. Now it is in the notes before the conversation is shortened.

A conversation that grows long enough to pressure the model's context window is consolidated the ordinary way too: the oldest slice is summarised, the summary is carried forward, and those messages stop being replayed to the model.

The visible transcript still holds the whole conversation — nothing disappears from your screen, and `recall_chat` searches the exact words. The one path that could have lost text is covered: if the summarising call to the provider fails, the dropped messages are written verbatim to `<notebook>/raw/compacted/<YYYYMMDD-HHMMSS>.jsonl` *before* the session is trimmed, and if even that copy cannot be written, nothing is trimmed at all and the next idle window tries again.

## Renaming a notebook from the app

In the home, press and hold the notebook's row on the **Notebooks** page and choose **Rename**. The name follows the same rule as at creation (letters, numbers, dot, dash and underscore; the rule is written under the field and a name that breaks it keeps the dialog open). Jenny renames the folder first and then moves the conversation after it, so the chat, its history, a page you pinned for the notebook and its reminders and automations (the ones Jenny scheduled there) all follow the new name; if you were inside it, you stay inside, under the new name.

It is refused, before anything moves, in three cases, each with its own message: she is still working in that notebook (a turn, a subagent, a Dream pass or an idle compaction is writing — try again once she has finished); the new name already belongs to a notebook or a conversation; or the notebook is no longer there. If the process dies between the folder and the chat, what is left is exactly the state the next section describes, and the gateway finishes the move on its own at the next turn or start.

## If you rename a notebook's folder from outside Jenny

The folder name is the conversation's address, so renaming it — from the file browser, over ssh, from a computer — moves the address. Jenny records a stable id in each notebook's `AGENTS.md`, and uses it to chase the chat after the fact. On the next message you send to that notebook, one of these happens, and in **every** case Jenny does not read that message until the situation is resolved:

| What happened | What you see |
|---|---|
| Renamed to a valid name | Jenny says it moved the history to the new name — its scheduled automations move with it — nothing was lost, and asks you to open the new name (from **Notebooks** in the home, from the chip in the workshop). |
| Renamed to a name that cannot be a conversation (spaces, accents) | Jenny says it found the folder but left the history under the old name rather than moving it somewhere nothing could open, names the character rule, and points out that renaming it back also works. Nothing is moved. |
| The folder is simply gone | Jenny says it could not find where it went, that nothing is lost, and that the chat comes back as soon as the folder does. |
| A previous move stopped halfway | Jenny says part of the history is under each name, that nothing was deleted, and that restarting it finishes the join on the way up. This is the one case that does **not** claim "nothing is lost" in the same breath. |
| A turn of that chat is still running | Jenny defers the chase and asks you to send the message again once the previous one has finished. |

Two folders swapping names is refused rather than guessed at, and a notebook whose `AGENTS.md` carries no id cannot be chased at all — the chat is simply left behind under the old name.

## See also

- [Notebook board](./board.md) — the cards, drawers and reminders a notebook opens on.
- [Plans](./plans.md) — a big job in a notebook, proposed as steps you approve and run one at a time.
- [Wiki](./wiki.md) — reading, searching, editing a page and reporting one, which work on notebooks too.
- [Memory and Dream](./memory.md) — notes, Dream at the close of a conversation, and what Jenny keeps in hand about you.
- [Slash commands](./slash-commands.md) — `/dream`, `/tidy`, `/init` and the rest.
