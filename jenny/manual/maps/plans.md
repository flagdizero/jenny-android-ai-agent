# Failure map: step-by-step plans

**What it does.** A big job is split into steps that the code opens one at a time;
each step is a turn that ends with a tool (`plan_step_done`, `plan_step_skip`,
`plan_blocked`). In a notebook the plan holds the notebook read-only while it runs.

**Where the state lives.** The plan row in `undo.sqlite` is the only source of its
state (`proposed`, `running`, `pausing`, `paused`, `blocked`, `done`, `stopped`) and
of `blocked` (what it waits for). The plan card shows it; the report lists the
blocked ones.

**Names in the logs.** `jenny.plan.driver`, `jenny.plan.driver_check`,
`jenny.plan.driver_held`, `jenny.agent.loop_plan`.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| The plan stopped moving | `blocked` in the report: `drafts`, a question, a failed check | It waits for the user: drafts to install or discard, an answer | What it waits for, and where to answer (the plan card) |
| Paused after a restart | `Plan <id> was <status> at boot: paused at step N` | Jenny restarted mid-step; a plan never resumes alone after a boot | Resume it from the card |
| A step does not close | `Plan <id>: could not move on after step N` | The end-of-step bookkeeping failed | Say so; pausing and resuming retries it |
| The notebook says `plan_running` | — | Writes to a notebook are held while its plan runs | Pause or stop the plan to edit by hand |
| Going back refused | `Plan <id> stopped, rollback refused` | Files changed since the plan wrote them | Only the files still as the plan left them go back |
