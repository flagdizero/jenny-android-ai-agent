---
title: Helpers: stop, undo, continue
source: docs/using/helpers.md
---

# Helpers: stop, undo, continue

Jenny hands most real work to **helpers**, smaller copies of herself she calls *mini-mes*: one researches, one writes an app, one edits a notebook. While a helper works, the chat stays free for you. This page covers what you see of a helper in the home's chat, and the three things you can do with one: stop it, put back what it changed, and let it continue after an interruption.

Why Jenny delegates at all, the kinds of helper and what each may touch: Scheduling and proactivity → Helpers (page using/scheduling#helpers-spawn).

## What a helper looks like

When Jenny sends a helper, a bubble appears at the bottom of the chat: *I sent a mini-me: plant cards*, with the time it has been working and one line on what it is doing right now (*Reading*, *Searching*, *Writing*, *Running code*…). With two or more at work the bubble lists them, one row each, with a stop icon on every row. If one goes a minute without progress, a line says *She's small but stubborn: this takes a while*. That is a note, not an error: a helper is never cancelled for being slow.

When a helper finishes, a short bubble says *My mini-me is done: plant cards*, and Jenny reads its report and tells you the outcome in her own words.

What a helper works with — its model, how much it keeps in mind, how many steps it may take — is set in **Settings → Workshop → Helpers**, for all of them or one trade at a time. See Settings (page reference/settings#helpers).

## Watching a helper work

Tap **Watch** on the bubble. A drawer comes up from the bottom with her steps, one per line as she takes them: the tool she used and on what, how much came back, how long it took. The last line is what she is doing now. With several helpers at work, their names are at the top and you pick whose steps to see. **Stop her** is at the bottom of the drawer too.

You see what she does, not what she reads: a line names the file, the search or the address, never the content of a page or a file. The lines are written by the phone, in English. The phone keeps only the most recent steps of a helper; when older ones have been dropped, a line at the top says so.

## Stopping a helper

<p align="center"><img src="../img/helper-stop.png" alt="The sheet to stop a helper: Let her work, Stop and keep what she did, Stop and undo her changes" width="300"></p>

Tap **Stop her** on the bubble (or the stop icon on a helper's row). A sheet asks what to do:

- **Let her work**: nothing happens.
- **Stop and keep what she did**: she stops now, and every file she already changed stays as it is.
- **Stop and undo her changes**: she stops, and the files she changed are put back as they were before her. This row appears only when she has changed something.

If you stop and keep, and she had changed files, a bubble remembers it: *You stopped the mini-me: plant cards. What she did is still there: 3 files changed.*, with an **Undo her changes** button. So you can stop first and decide later.

## What undo puts back

Every file a helper writes is noted as it writes it: the content before her first change, and what she left. Undo uses that note, and it is careful:

- **A file goes back only if it is still exactly as she left it.** If you, Jenny or another helper changed it afterwards, it stays as it is now. The result says so: *1 left as they are, because someone else changed them too: Watering.md*.
- **A notebook's board and reminders are undone card by card.** Her changes to one card go back, and a card someone else touched since stays.
- **It covers her whole run**, including the parts she did after being continued.

Some things are not files, and those can't be undone. The sheet warns you: *Messages sent, searches made and reminders that already went off can't be undone.* Neither can scheduled jobs she created.

A file larger than 5 MB isn't saved before her change, so it can't be put back. The same goes for files after the first 200 MB a helper changes, or past 2,000 files in one folder. The result lists any file it left alone and why.

When it is done, a line tells you: *Undone: 3 files put back as they were before her.*

### Undoing later, and asking Jenny

The undo button appears on helpers that stopped before the end: stopped by you, stuck, or out of breath. A helper that finished normally has no button. If you don't like what it did, tell Jenny (*undo what the mini-me did to the plant cards*). She can undo any finished helper the same way, with the same care, and she tells you what she put back.

Undo stays possible as long as the helper's record is kept: the last 20 helpers per chat, for 7 days. An undone helper can't be continued afterwards.

## When a helper is interrupted

A helper can stop without anyone deciding it. Its bubble then says what happened, and most of the time offers **Let her continue**:

- **The app restarted under her**: Android killed the app, the phone rebooted, or you closed Jenny. *My mini-me was interrupted*. What she did is saved, and she picks up from there.
- **The model stopped answering for a while**: the provider was rate-limited, down or timed out. *My mini-me got stuck*.
- **She ran out of breath before the end**: she used up the steps one job is allowed.

**Let her continue** gives her back her own conversation, everything she read and wrote, and asks her to finish the job and report what is done and what remains. She does not start over. A few limits apply:

- After a restart she resumes from the last saved point, taken at most every 30 seconds while she works. A step done after that point is done again.
- Her saved conversation is kept for 6 hours. Past that, or once it has grown very long, she can't be continued.
- A helper that writes an app can't be continued after a restart. Ask Jenny again instead.
- Inside a plan (page using/plans), you don't continue them one by one: after a restart the plan comes back paused, and when you tap **Resume** Jenny continues the step's interrupted helpers herself.

Any other failure offers **Get her back up**, which starts the job again from the beginning.

## `/stop` and helpers

`/stop` ends Jenny's current reply but leaves helpers working, and says so: *A mini-me keeps working in the background: stop her from her own bubble, or with /stop all.* `/stop all` also stops every helper of that chat. It does not undo anything: a helper stopped that way that had changed files shows the *You stopped the mini-me* bubble, with its undo button. See Slash commands (page using/slash-commands).

## Limits

- Up to **3** helpers at a time by default, with one place kept for a quick job, so once two are running a normal job is refused until a place frees up (`agents.defaults.maxConcurrentSubagents`). A plan step can use more.
- A helper that makes no progress for 3 minutes is flagged as stuck, never cancelled for you.
- Jenny relaunches a failed helper on her own at most twice: three attempts in all, the first included.
- Before something that can't be undone (opening an address Jenny composed, a command on a server…) a helper passes the moderator like Jenny does. If the moderator does not answer while a helper works for something you asked, a card comes under Jenny's next reply, *The moderator isn't answering*, listing what was held back, with **Unlock and redo**. Pressing it lets the helper she starts again, or resumes, do those actions once; typing *yes* does not. A helper started by a reminder has nobody to press it: what was stopped stays stopped, and she tells you.

## See also

- Scheduling and proactivity → Helpers (page using/scheduling#helpers-spawn): kinds of helper and what they may do.
- Plans (page using/plans): helpers working one step at a time, with every file they write noted so the plan can go back.
- Security model (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once): what a helper may do, and what the moderator looks at first.
