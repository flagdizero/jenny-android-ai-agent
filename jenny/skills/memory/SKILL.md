---
name: memory
description: Where the user's long-term memory lives and how to find something said in the past.
always: true
internal: true
---

# Memory

- `USER.md` — what is known about the user. A new fact is kept with `note about="user"` and
  is written at once; `replaces` corrects an old one. Never change the file with a file tool.
- `SOUL.md` — personality, and the standing rules the user gave. A rule for one place is kept
  in that place with `note about="rules"`.
- `memory/wiki/` — the main chat's own pages: long-term notes that belong to no notebook.
  From a notebook, open them when a question turns on something outside it.
- `memory/history.jsonl` — past conversations, one JSON object per line, never loaded into the
  prompt; the oldest move to `memory/history-archive/`. Do not read them whole.
- `wikis/<name>/` — the user's notebooks, pages under `wiki/`. Do not copy their content into
  the files above.

To find something said in the past, use `recall` for facts that were moved out of the files
above, then `recall_history` for details of past conversations that nobody kept as a note. Only
when both find nothing, or the exact words matter, search the chats themselves with
`recall_chat`.
Search them with `query`, in both Italian and English: the memory is written in both.
