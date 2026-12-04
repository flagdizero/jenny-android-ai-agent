---
title: The gardener
source: docs/using/gardener.md
---

# The gardener

**The gardener is gone.** Until version 2.0.0 it was a background job that, every half hour, turned a notebook's journal lines into pages and brought the board up to date. Together with the timed Dream it wrote where nobody was looking, and it needed stamps, size caps and a lint to keep itself in check.

This page stays because other places link to it. What does that work now is described in Memory and Dream (page using/memory).

## What replaced it

| Before | Now |
|---|---|
| A fact became a journal line; the gardener made it a page later, on its own schedule | Jenny writes a **note in the turn**, and it lands at once at the bottom of the page it belongs to |
| The gardener rewrote pages between conversations | **Dream** rewrites one section, only where a note asks for it, when the conversation of that place goes quiet. It writes to you only when it needs you, and Jenny can put a page back as it was |
| Dream ran every two hours over the memory files | Dream runs **at the close** of a conversation. Nothing runs at fixed hours |
| `/gardener` ran a pass now | `/dream` does it, in any chat. `/gardener` answers that it is gone |
| The gardener proposed changes to the board in the **envelope** | There is no envelope. A page you want on the board gets its card at once; Jenny proposes cards in the chat |
| Pages had to carry a header with `state:` and `sources:`, and a lint checked them | A page needs no header. `notebook action=check` reports only what is broken: dead links, a card or a drawer naming a page that is gone |
| Jenny's own notes were one file, `memory/MEMORY.md`, in every prompt | Her notes are pages in `memory/wiki/`; only their titles are in the prompt |
| Settings had a group for the periodic workers | No screen: there is nothing to schedule |

## The board pass

The board pass was the gardener's second half: after the pages, it applied your corrections, filled the drawers and filed proposals in the envelope. It is gone too.

- **A correction you write in a drawer** is now a line you said: it goes to the notebook's journal and to the bottom of the page that section comes from. Dream writes it into the page at the next close and rewrites the drawer. Until then the drawer shows it as waiting. See The board (page using/board).
- **A note or a photo you leave on a card** takes the same road.
- **Drawers** are rewritten by Dream when a page on that card changed, and by Jenny when she changes a page in the turn.

## If you update from 2.0.0

Nothing you wrote is touched, and nothing has to be migrated by hand.

- **Once**, Jenny tells you in the main chat what changed. No notification: the message waits there.
- **Proposals left in an envelope** are not shown anywhere any more. In each notebook that still had some, a message in that notebook's chat says how many and which, once. They stay in the board's file; ask Jenny for the ones you still want.
- **What was waiting** — journal lines the gardener had not read, notes on cards — is picked up by Dream at the first close of each place. A phone with many notebooks works through them a few an hour, one at a time, not all at once.
- **`memory/MEMORY.md`** is copied, section by section, into pages of the main chat. The file itself is left where it is.
- **The settings of the old workers** (`agents.defaults.gardener.*`, `dream.intervalH`, the three budgets, `dream.reviewEveryRuns`, `compactProjectsWhenIdle`) are read and ignored. They are not removed from `config.json`.
- **Skills and `AGENTS.md` files you wrote** may still tell Jenny to stamp pages or run the lint. In a notebook its own `AGENTS.md` wins over the general one, so it is worth reading yours once and removing what no longer applies.

## See also

- Memory and Dream (page using/memory) — notes, Dream at the close, what Jenny keeps in hand about you.
- Notebooks (page using/projects) — what a notebook is and how its pages are kept.
- The board (page using/board) — cards, drawers and corrections.
