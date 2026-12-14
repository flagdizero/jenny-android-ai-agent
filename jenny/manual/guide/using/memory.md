---
title: Memory and Dream
source: docs/using/memory.md
---

# Memory and Dream

Jenny remembers in plain text files in your workspace. There are three kinds:

- **what she knows about you** — `USER.md`, a list of sentences;
- **pages** — the pages of each notebook (page using/projects), and her own pages in `memory/wiki/` for what belongs to no notebook;
- **the register** — `memory/history.jsonl`, one line for everything she noted and for every stretch of conversation that was summarised.

Two things keep them up to date:

1. **Jenny writes a note in the turn**, while she answers you.
2. **Dream puts a place in order when its conversation goes quiet.** It writes to you only when it needs you, and what it changed can be put back.

Nothing runs at fixed hours. Until version 2.0.0 three background jobs did this work (a timed Dream, the gardener and the board pass); they are gone. If you update from that version, see What changed (page using/gardener).

## Writing: the note, in the turn

When you say something that will still be true next week — a decision, a name, a date, a preference — Jenny keeps it before she answers, with the `note` tool. One note per fact. She does not ask permission and does not announce it.

Where a note goes depends on what it is about:

| It is about | It lands in |
|---|---|
| the subject of the place you are in | the notebook's journal of the day (`raw/journal/`), the register, and — when a page fits — the bottom of that page, in a block of **waiting notes** |
| you (health, family, tastes, what you own) | `USER.md`, at once, from any chat. A correction replaces the old sentence, and the old wording goes to `memory/archive/` |
| how you want her to work in that place | the place's `AGENTS.md` |
| another notebook | the register, marked as being about that notebook. That notebook reads it from there, and Dream writes it into its pages the next time that notebook is put in order. She writes straight into another notebook's pages only when you name it |

A note is marked **said** or **inferred**. *Said* is only possible in a turn you opened, and only when the names and numbers of the note are in your own message; otherwise the code writes *inferred*, whatever the model asked for. So a page can always tell what you stated from what Jenny concluded.

A waiting note is a dated line at the bottom of a page, under a fixed marker that the code writes. It stays there, readable, until the section it belongs to is rewritten.

### Changing a page

A page changes one section at a time, with the `page` tool: Jenny reads the page, rewrites the section, and says which waiting notes the new text takes in, so they leave the bottom of the page. After the rewrite the code compares names and numbers before and after and tells her what disappeared — a warning, never a refusal. Splitting a page moves the sections word for word: the code moves the text, the model only says where.

Rewriting or merging several pages at once is still a helper's job (see Helpers (page using/helpers)).

### Notes taken while a web page was in view

A note taken in a turn that has read something from the web is written like any other, and marked in the register as having outside content in view, so it never reaches another conversation's diary. Until 14 December 2026 a note about you or about her rules taken there became a draft you approved. If a planted sentence did become a fact about you, the turn's undo takes it back. See the security model (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once).

## Dream: putting a place in order

A *place* is the main chat or one notebook. Dream works on one place at a time.

### When it runs

- **A conversation went quiet.** After 15 minutes without a message (`idleCompactAfterMinutes`), if you said something new since the last time.
- **Notes are waiting and the place is quiet.** A note you left on a card, a correction from a drawer, a fact that arrived from another chat: a slower round, every ten minutes, picks these up even where nobody is chatting.
- **You ask.** `/dream`, in any chat, does it now for that place.

It does **not** start a model when there is nothing new, when the only new messages are a few words ("ok", "thanks"), when a plan (page using/plans) holds the notebook, when you or a helper are working there, or when another place is being put in order. Automatic passes are limited to four an hour across all places and twelve a day for each place (`dream.maxPassesPerDay`); `/dream` is not counted in the hourly limit. Turns that Jenny started herself — a reminder, a plan step — do not count as you speaking.

### What it does

In this order, and nothing else:

1. **Keeps what you said and nobody kept.** A lasting fact from the conversation that has no note yet gets one.
2. **Writes the waiting notes into their pages.** It reads the page, rewrites the one section the notes belong to, and keeps every name, number and date that section already had. Where a note corrects one, the note wins.
3. **Keeps the board true.** When a page it changed sits on a card, it brings that card's drawer up to date.

### What it cannot do

The limits are in the code, not in the instructions:

- Its tools are a closed list: read files, `note`, `page`, and on the board only *show* and *write a drawer*. No helpers, no web, no code, no file-writing tools, no messages.
- A page is rewritten only if a note asks for it, one section at a time, never a whole page, never a split.
- At most **five pages** in one pass. The rest waits for the next one.
- It works only in the place it was started for.
- It never writes `SOUL.md` or a skill. A habit of yours worth turning into a skill is a line in its message, for you to decide.

### It is quiet, and you can take it back

A pass that runs by itself **writes nothing in the chat** for ordinary tidying: an updated page is seen by opening it. It leaves a message in that place's chat only when it needs you:

- a rewritten section lost a name or a number (see below);
- it found something only you can decide — several notes about a subject that has no page, a note that contradicts a page;
- it failed three times in a row. It says so once.

That message is built by code, not written by the model. There is no Android notification and no Telegram copy: it waits for you there, and under it is the same chip every turn has, **what was done · go back to before this turn**.

**To take back a quiet pass, ask Jenny.** The text of every page a pass changed is kept, as it was before, in `raw/replaced/<day>.md` of that place for 30 days. Ask what changed on a page, or to put it back as it was: she reads it there and writes the section back.

`/dream` is different because you asked: it always answers with what it did, and its message carries the chip. See Slash commands (page using/slash-commands#dream--run-memory-consolidation-now).

If you start writing in that chat while a pass is running, it stops at its next write, keeps its place, and tries again at the next quiet moment.

### Names and numbers are the fact

A rewritten section can lose a detail. After every pass the code — not the model — compares the names and numbers of each page before and after. If one is gone:

- a message in that chat names it, page by page;
- the text as it was before is in `raw/replaced/<day>.md` of that place, like for every page a pass changes.

Names and numbers are found by code: a capitalised word that does not open a sentence, a number with three or more digits, a date, or a number with letters attached such as `42k`. A name never written with a capital letter is not seen.

## What she keeps in hand about you

`USER.md` is in front of Jenny at every message, so it has a ceiling: **4,000 characters** of sentences (`dream.userInHandChars`; `0` turns the ceiling off).

- A note that goes over the ceiling **is still written**. Nothing is refused while you talk.
- At the next close, the code moves sentences out of her hand until the file fits. They become **only in the register**: filed in `memory/archive/`, marked `shelved`. No message is written for it: the Memory room lists them.
- The code chooses, by one rule: a sentence must be able to come back. A sentence with no name or number in it ("does not eat mushrooms") has nothing to recall it by, so it never leaves. Among the others, the ones with the most names and numbers leave first: they are the details, and the easiest to recall.
- A sentence you **pinned** or corrected yourself never leaves.
- If what may leave is not enough, the file stays over the ceiling. That is your choice to make: unpin something, or raise the ceiling.

A shelved sentence is not forgotten. It comes back on its own when you name something it holds (Recall by name (page using/memory#recall-by-name)), and you can put it back in hand from the room.

### Recall by name

Older wordings and shelved sentences in `memory/archive/` come back when they matter. When your message names someone or something the archive knows — "tonight I'm at Marco's", even typed in lowercase — the code looks for archived lines that carry a detail the turn does not already have, and adds them next to your message, dated, exactly as they were written.

What decides it, all in code, with no model call:

- **Which names.** Words of four letters or more that some archived line holds as a name. The two rarest in the message count, at most. A name also used as an ordinary word (a friend called Iris, and the flower) counts only when you write it with a capital in the middle of a sentence. A name that appears in too many entries — usually your own, or your city — does not count, and neither do numbers or your notebooks' names.
- **Which lines.** Only a line that brings a name, place, date or number missing from what the turn already holds. Two wordings of the same detail bring it once.
- **How much.** At most four lines, 700 characters, and no new block once the conversation already carries six.
- **Where.** Your own turns only. The main chat gets lines from `USER.md` and from the old `memory/MEMORY.md`; a notebook gets only those from `USER.md`. Nothing goes to reminders, monitors, Dream, helpers, or turns from another Jenny.

The lines sit in the turn's runtime context, never in the system prompt. Jenny is told they are older wordings: what her files say now, or what you say now, wins.

The archive is read into memory once, in the background, when the app starts, and again whenever it changes. Until that first read finishes, a message recalls nothing. A name never written with a capital, an indirect reference ("my sister"), or a fact that never reached `USER.md` is not recalled this way: for those Jenny searches with `recall`, `recall_history` and `recall_chat`.

### What she remembers about you: the room

In the home, **Settings → What she remembers about you** shows what Jenny knows about you as a portrait: the sentences of `USER.md`, grouped by theme (**Who you are**, **People**, **Health**, **Home and habits**, **Tastes**, **Character**, **Goals**, **How to answer you**, and **Other**).

- **The themes are not in the file.** `USER.md` stays a plain list. The theme of each sentence is kept in the app's own database, and a small call to your model assigns one to the sentences that have none. If the model does not answer, the sentences are shown in a row and the room tries again later.
- **Tap a sentence** to open its sheet. **Save** replaces it with what you wrote: the old wording goes to `memory/archive/` marked as retracted, so recall by name never brings it back. A fact that really changed over time — you moved, you changed job — is better told in the chat, so she remembers the before too.
- **Always keep it in hand**, in the same sheet, pins the sentence: no close moves it out, and nothing rewords it. A sentence you corrected is pinned the same way.
- **Remove this sentence** removes it at once, with a few seconds of **Undo**. A removed sentence is marked `forgotten` and stays out of recall by name.
- **Only in the register** lists the sentences that left her hand for lack of room, each with **Put back in hand**.
- **Her notes** lists the pages Jenny keeps for herself, by title. Tap one to read it. To change one, ask her in the chat.
- **Removed by you** lists what you removed in the last four weeks, with **Put back**.

The pin is kept outside the workspace, in the app's own database, so nothing Jenny can write reaches it, and the memory files carry no mark of it.

Saving `USER.md` from the file browser (**Settings → Workshop → Files**) goes through the archive too: a reworded line is filed as changed, and a line you deleted by hand counts as removed by you.

## Her notes are pages

What Jenny keeps for herself — what belongs to no notebook — is a set of pages in `memory/wiki/`, read and written like a notebook's pages. Only their titles are in front of her; she opens a page when the conversation touches it.

Until 2.0.0 these notes were one file, `memory/MEMORY.md`, injected whole into every turn of the main chat. At the first start after the update each `##` section of that file is copied, word for word, into a page of its own. **The file itself is left as it is** — nothing reads it any more, and you can delete it when you are satisfied. Moving those notes into the notebooks they talk about is a separate job you ask for.

## How Jenny knows which wikis you have

Every chat carries a `## Wikis` block: one line per folder under `workspace/wikis/`, with the notebook's name, its one-line scope (the `summary:` in its `AGENTS.md`) and the path of its index. It is rendered from disk — there is no file behind it and nothing that can fall behind: a notebook you created a minute ago is already listed.

That is deliberately all it carries. Jenny knows your notebooks by name and scope; the content is read when a question touches it. A notebook whose scope line is missing shows up as `(no scope set)`, on purpose: one line that is not enough to decide whether to open it means the notebook needs a scope, or needs splitting.

The block is the same from the main chat and from inside a notebook: reading is free everywhere, writing happens in the place you are in.

## What is in front of her in a chat

The prompt is built the same way in every place:

- `SOUL.md` and `USER.md`;
- the general `AGENTS.md`, then the one of the place (the second wins);
- one line per notebook (above);
- **the local view**: in a notebook with a board, one line per card; without a board, an index of the pages computed by code, newest first; in the main chat, the titles of her own pages;
- skills, apps, and the diary (page using/memory#the-diary-what-happened-in-your-notebooks);
- next to your message, not in the prompt: lines recalled by name.

**Pages are not in the prompt.** Jenny opens the ones that matter before a substantial answer and names them. The same goes for the notebook's map.

`USER.md` and the local view are **frozen for the length of a conversation**, so a note about you taken in one chat does not change the prompt — and break the provider's cache — of every other chat that is open. What changed since reaches Jenny once, with the turn that follows.

## The diary: what happened in your notebooks

Jenny is one person across the main chat and your notebooks, so each chat carries a `# Diary` block: what was noted lately, one line per event — the day and time, the place, whether **you said it** or Jenny noted it, and the fact itself. Each line is a row of the register, with a pointer back to the journal or page it came from.

It has two grades:

- **the last three days, line by line**;
- **the rest of the week as a trace**: one line per day, with the places touched and how many things happened in each;
- nothing older: past a week Jenny searches with `recall_history`.

Who sees what:

- **the main chat** sees every line;
- **a notebook** sees its own lines, the lines about it that were noted elsewhere, and the facts about you — never another notebook's lines;
- reminders, Dream and helpers see none of it.

A line written while Jenny had a web page in view stays in its own conversation instead of reaching another one as a fact.

The block is part of the cached prompt. It is frozen at a point in time; lines written after that reach Jenny once, with the turn that follows them, and the block is rebuilt only after an hour's pause, or when more than twelve changes have piled up. `/new` rebuilds it too.

## The conversation itself: compaction

While you chat, Jenny does not carry every old message forever. The Consolidator summarises the oldest safe slice of a conversation and appends the summary to the register. Two things trigger it:

- **Token pressure**: the conversation is close to filling the model's context window.
- **Idle**: the chat has been quiet for `idleCompactAfterMinutes`. Dream reads the conversation **first**, then it is compacted — only up to the point Dream has read. This now happens in notebook chats too.

If the model call that produces the summary fails, nothing is thrown away. Idle compaction is retried about ten minutes later. Token-pressure compaction retries on the next turn; only after **three turns in a row** have failed on the same session does it fall back to a raw `[RAW]` dump of the messages into the register.

## The files

```text
workspace/
├── SOUL.md               # How Jenny behaves and sounds
├── USER.md               # What she knows about you, in hand at every message
├── AGENTS.md             # How she works, in general
└── memory/
    ├── wiki/             # Her own pages
    ├── history.jsonl     # The register: notes and conversation summaries
    ├── history-archive/  # The register's older months
    ├── archive/          # Older wordings, shelved and removed sentences
    ├── MEMORY.md         # Until 2.0.0: her notes in one file. No longer read
    └── .dream_cursor     # How far the register has been read
```

- `SOUL.md` holds how Jenny should behave and sound. `.jenny/soul_rules.md` holds the standing rules **you** wrote, from **Settings → Jenny**; a marked block inside `SOUL.md` carries a copy, which is what the prompt reads.
- `USER.md` holds who you are and what you prefer.
- A notebook's own files are described in Notebooks (page using/projects).

All of these are plain text. You can read them and edit them by hand. A hand edit takes effect at the next message — except `USER.md` in a chat that is already open, which keeps the text it started with until an hour's pause or `/new`.

### The register

`memory/history.jsonl` is append-only JSON lines: every note (with its place, whether it was said or inferred, the page it belongs to and the turn that wrote it) and every conversation summary. It is capped at **1,000 entries**. Past the cap, the oldest entries that have already been read move to `memory/history-archive/<YYYY-MM>.jsonl`, one file per month, and nothing is deleted. Jenny searches both with `recall_history`, by words in Italian and English or a page at a time.

### The exact words: `recall_chat`

Notes and facts are summaries. When the detail is in what was actually written — the name you gave something, a number, a link — Jenny searches the chats themselves with `recall_chat`: your messages and her answers, back to the first conversation. From the main chat she searches every chat; inside a notebook, only that notebook's chat.

## Commands

| Command | What it does |
|---------|--------------|
| `/dream` | Puts the place you are in in order now. It answers with what it changed, or that there was nothing to do, or that someone is working there and it will wait. Works in the main chat and in every notebook. See Slash commands (page using/slash-commands#dream--run-memory-consolidation-now). |

## Configuration

Dream's configuration lives under `agents.defaults.dream` in `config.json`. There is no screen for it: the defaults are meant to be left alone.

```json
{
  "agents": {
    "defaults": {
      "dream": {
        "enabled": true,
        "maxPassesPerDay": 12,
        "userInHandChars": 4000
      }
    }
  }
}
```

| Field | Meaning | Default |
|-------|---------|---------|
| `enabled` | Whether Dream runs when a conversation closes. `/dream` works either way. | `true` |
| `maxPassesPerDay` | How many automatic passes a place gets in a day. It is not a cadence — a close is a quarter of an hour of silence — but a stop for a fault that would start a pass at every round. | `12` |
| `userInHandChars` | The ceiling of what she keeps in hand about you, in characters of sentences. `0` turns it off. | `4000` |

The keys of the timed Dream — `intervalH`, `memoryBudgetChars`, `userBudgetChars`, `soulBudgetChars`, `reviewEveryRuns` — are read and ignored. They are not removed from your file, so going back to the previous version finds them again.

When a conversation counts as closed is `agents.defaults.idleCompactAfterMinutes` (15 by default). See Configuration (page reference/configuration).

## Gotchas worth knowing

- **A pass costs tokens.** One model conversation per place that has something new, with a small prompt and a closed set of tools. A day in which you used three notebooks is about three passes.
- **Dream never deletes to tidy.** The only changes it makes are the ones a note asks for. A section that reads badly stays as it is until you ask Jenny, or a helper, to rewrite it.
- **A note on no page stays in the diary.** If several notes are about a subject that has no page, Dream says so in that chat; making the page is your call, or Jenny's when you ask.
- **`USER.md` can stay over its ceiling.** When every sentence that could leave has left, the rest is pinned or has no name to be recalled by. The room shows what is pinned.
- **Going back to before a pass is available for 14 days**, like every other turn.
- **If the provider is down when a conversation closes, the conversation waits.** Nothing is compacted before Dream has read it.

See also Notebooks (page using/projects), The board (page using/board) and Backup and restore (page using/backup).
