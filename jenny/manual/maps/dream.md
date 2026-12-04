# Failure map: Dream (putting a place in order)

**What it does.** When a conversation has been quiet for a while, one pass puts its
place in order: notes go into their pages, drawers of the board are rewritten, and in
a notebook new pages find a card. A pass is silent unless it needs the user.

**Where the state lives.** Each pass is a turn with its own undo journal; the text of
every page it changed is kept 30 days in `raw/replaced/`. Failures in a row per place
are counted in memory and shown in the report.

**Names in the logs.** `jenny.agent.dream`, `jenny.agent.autocompact`,
`jenny.agent.board_close`.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| Notes never reach their pages | `dream: <place> failed (N in a row)` | The model call failed, or the pass broke a limit | After three failures Jenny says so in that chat; `/dream` runs one by hand |
| Something disappeared from a page | the pass's card ("what is gone"), `raw/replaced/` | The rewrite dropped names or numbers | «Put it back» on the card undoes the whole pass |
| A pass did not run | `held` outcomes: a plan, a helper, the user writing, the hourly or daily cap | Not the moment | Nothing is wrong; it runs at the next quiet moment |
| The board did not grow | `board` lines after the pass | Pages placed five per close, two new cards per close | It continues at the next closes |
| A bookmark error | `dream: <place> was tidied but its bookmark was not written` | A write failed after the work | The next pass will read the same lines again; harmless |
