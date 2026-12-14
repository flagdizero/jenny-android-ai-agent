# Failure map: the moderator

**What it does.** Before an action that can't be undone — opening an address,
typing into a web page, using another app, a tap that pays or deletes, a command
on a server, an app function that sends something out, the test run of an app
draft that goes on the network, putting in use an app that reaches new hosts by
itself, changing Jenny's settings or installing an update — a second model call looks at it once and answers
`ALLOW` or `STOP <reason>`. It sees the user's words, who is acting and the
action; never the pages, messages or screens Jenny read. A target the user named
(only while the work has read nothing from outside), and an address that appeared
as it is in a result already read (opened, never posted to from code), pass without
the call. What can be undone (files, notes, pages, the board, reminders, skills, app
data) never reaches it.

**Where the state lives.** Nowhere on disk: what was allowed and stopped is kept
for one run (a turn, a helper, a reminder) and forgotten after it. A stop is
visible as a line code appends to the reply ("I stopped before: …"). The model is
`agents.defaults.moderatorModel`, or the chat's model when it is empty.

**Names in the logs.** `jenny.security.moderator`: one line per decision,
`moderator: ALLOW|STOP|ASK tool=<tool> kind=<kind> target=<target> (<seconds>s) <reason>`
(`ASK`: no answer, and the user was asked; `ALLOW … the user said yes`: their yes to that question);
`moderator: no answer (<error>)` when the call failed.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| "I stopped before: …" on something the user asked | `moderator: STOP` with its reason | The moderator did not see it in the user's words (asked vaguely, or many turns ago) | Answer "yes, do it": the next turn reads that and lets it through |
| "The moderator isn't answering… Shall I?" on every action | `moderator: no answer`, then `ASK` | The provider failed or took more than 20 s (no credit, network down, a model that can't answer) | Answer "yes" to do that one action; to stop the questions, check the provider or set a working `moderatorModel` |
| The user said yes to that question and it stopped again | `ASK` again, no `the user said yes` | The yes was more than a yes ("yes but…"), came after another exchange, more than 30 min later, or Jenny retried a different action (another address) | Answer a plain "yes" right after the question; if she changed the action, it is a new one |
| A reminder did not do something | `moderator: STOP` in that run | Nobody was in front to say yes; the stop is final for that run | What was stopped; do it now in the chat, or reword the reminder |
| A helper said it was blocked, "moderator could not be reached" | `ASK` in the helper's run | The moderator did not answer while a helper worked for the user; the question is under Jenny's next reply in that chat | Answer a plain "yes" to that question: the helper Jenny starts again for it may do that one action |
| One silent moderator call, then every action of the run asked or stopped at once | one `moderator: no answer`, then `ASK`/`STOP` lines with `0.0s` | After a first silence a run does not wait 20 s again | Answer the question; if it repeats, check the provider or `moderatorModel` |
| A new app was saved and tested but "not live" | `moderator: STOP … kind=app_live` | Putting in use an app that reaches new hosts by itself passes the moderator, and it did not see that in the user's words | Ask Jenny to put it in use, naming what it is for; an update with the same hosts asks nothing |
| An app draft's test run "did not start" | `moderator: STOP … tool=app kind=web` | The draft's timed functions call a host the user never named | Name the service the app should use, then ask again |
| A request from another Jenny came back with a stop | the answer's list, `moderator: STOP` | The moderator judged it not what the other Jenny asked | Ask again in clearer words from the other phone, or do it here |
| Something passed that should not have | `moderator: ALLOW` with `named by the user` or `address read in a result` | One of the two shortcuts: the target was in the user's words, or the address was in a page already read | Say which; undo what can be undone (the turn's undo), and what was sent can't be called back |
| A pending draft vanished after the update | `drafts: N pending draft(s) discarded and announced` | Drafts were retired on 14/12/2026; the main chat named them once | They were discarded; ask Jenny to redo the change if it is still wanted |

A password field is never typed into, whatever the moderator says: that is a rule,
not a fault. The same for `install_update` and `debug` in a request from another
Jenny.
