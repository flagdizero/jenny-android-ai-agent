# Failure map: helpers (subagents)

**What it does.** `spawn` starts a helper of a given type (`researcher`, `coder`,
`debugger`, ...) that works in the background with its own tools and reports back
in the chat. A helper's writes go to its own undo journal (`helper-<lineage>`).

**Where the state lives.** Running helpers have a running marker; finished attempts
are records (state `done`, `failed`, `cancelled`, `stalled`, `budget`) with
`error`, `stop_reason` and an activity digest. The home shows them; the report lists
the ones that ended badly today.

**Names in the logs.** `jenny.agent.subagent`, `jenny.agent.subagent_recovery`,
`jenny.agent.subagent_stop`, `jenny.agent.subagent_status`.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| A helper never reported | `Subagent [<id>] failed` with a traceback | It crashed: the model call or a tool failed | What it was doing and why it stopped; offer to restart it |
| Ended `stalled` | `Subagent stall` lines | No progress for too long (a hung page, a loop) | It got stuck; a narrower task usually works |
| Ended `budget` | the record's `stop_reason` | It used all its steps | Restart with more steps or a smaller task |
| Ended `cancelled` after a restart | `cancel_reason` `shutdown` | Jenny was restarted while it ran | Restart it; nothing it wrote is lost |
| Refused to start | the `spawn` answer | Too many helpers running, or the type lacks a needed tool | Wait for one to finish, or pick another type |
| Wrote the wrong thing | its journal | — | It can be undone from the stop sheet in its bubble, or with `subagent_cancel undo=true` |

A helper that read the web cannot write apps or act on the phone afterwards: that is
a rule, not a fault.
