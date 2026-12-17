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

**Where the state lives.** What was allowed and stopped is kept
for one run (a turn, a helper, a reminder) and forgotten after it. The «Always unlock»
rules are the one thing kept: rows of `moderator_rules` in `state.sqlite`, listed and
removed in Settings (`moderator.rules.list`, `moderator.rules.remove`). A stop is
visible under the reply as a card, «Stopped by the moderator» or «The moderator isn't answering», with a button **Unlock and redo** (Telegram: an inline button on the same message); where there is nobody to press it, as a line code appends to the reply ("I stopped before: …"). A stopped reminder posts its own card, «Reminder stopped», with its name and time, in the chat it belongs to — also when it is a silent check; its button lasts 24 hours, survives other messages in that chat, and runs the reminder again with those actions unlocked once. The model is
`agents.defaults.moderatorModel`, or the chat's model when it is empty.

**Names in the logs.** `jenny.security.moderator`: one line per decision,
`moderator: ALLOW|STOP|ASK tool=<tool> kind=<kind> target=<target> (<seconds>s) <reason>`
(`ASK`: no answer, and the action went to the card; `ALLOW … the user pressed unlock`: the redo after the button);
`moderator: UNLOCK session=<key> job=<id or -> actions=<n>` when the user pressed the button
(`session=cron:<id>` for a reminder's card); `moderator: reminder card job=<id> actions=<n> to
<channel>:<chat>` when a stopped reminder posted its card, `moderator: reminder <id> runs again
after unlock` when its button started the run, `moderator: reminder <id> is gone, unlocking in its
chat` when the reminder no longer existed;
`moderator: RULE added id=<id> kind=<kind> target=<target> scope=<scope>` when they pressed
**Always unlock**, `moderator: RULE removed id=<id>` when they removed one in Settings, and
`ALLOW … always allowed by the user (rule <id>)` for an action a rule let through;
`moderator: no answer (<error>)` when the call failed. Words never unlock anything: a typed
«yes» is read by the moderator like any message.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| A card «Stopped by the moderator» under the reply, on something the user asked | `moderator: STOP` with its reason | The moderator did not see it in the user's words (asked vaguely, or many turns ago) | Press **Unlock and redo**: Jenny does that action again and it passes. Naming it in the next message also works |
| Something passed without the moderator, and the user did not expect it | `ALLOW … always allowed by the user (rule <id>)` | An «Always unlock» rule the user saved earlier covers it (same host and path prefix and method, same server and command word, same app or function) | Settings lists the rules, with where each was made and how often it was used; remove the one they no longer want |
| The card has no «Always unlock» button | no `RULE added` | What was stopped cannot have a rule (a tap that costs, a page, settings, an update, an app going live, a compound shell command) | Only «Unlock and redo», once |
| A card «The moderator isn't answering» on every action | `moderator: no answer`, then `ASK` | The provider failed or took more than 20 s (no credit, network down, a model that can't answer) | Press **Unlock and redo** to do those actions; to stop the cards, check the provider or set a working `moderatorModel` |
| The user says they answered «yes» and it still stopped | `STOP`/`ASK` again, no `UNLOCK` | A typed yes unlocks nothing, by design: the moderator reads it and a bare yes is no reason | Press the button under the reply instead; it is the only thing that unlocks |
| No button, only the line «I stopped before: …» | `moderator: STOP` in a run with nobody in front | A plan step or another Jenny's request (also a reminder another Jenny created): nobody can press, so the stop is final for that run. Or the channel has no buttons (a notification reply, the floating mascot, the watch): the sentence is text there | Ask in the app chat or on Telegram, where the button is; or reword the reminder |
| The card is there but the button does nothing, or says «Expired: ask me again» | `moderator: UNLOCK` missing | The button is single-use and lasts 30 minutes; it also goes away as soon as the user writes anything else in that chat | Ask Jenny for the action again; she will get a new card if it is stopped again |
| The user pressed the button and it was stopped again | `ALLOW … the user pressed unlock` missing after `UNLOCK` | Jenny redid it with different arguments on the same target (the moderator is asked again, told the button was pressed), or a different action | Press the new card; if she changed the action, it is a new one |
| A reminder did not do something | `moderator: STOP` in that run, then `moderator: reminder card job=<id>` | The moderator stopped it; a card «Reminder stopped» went to the chat the reminder belongs to | Press **Yes, just this once** on that card: the reminder runs again now with those actions; **Yes, and don't ask again for** makes it pass every day |
| The reminder card's button did nothing visible | `moderator: UNLOCK session=cron:<id>`, then `reminder <id> runs again after unlock` | It worked: the reminder ran again; nothing is written in the chat unless the reminder says something | Look at what the reminder delivered; if it was stopped again on another action, a new card is there |
| The reminder card says «Expired» | no `UNLOCK` | The button lasts 24 hours, and Jenny restarted or a newer stop of the same reminder replaced it | Wait for the next run (a new card comes if it is stopped again), or ask for the action in the chat |
| A helper said it was blocked, "moderator could not be reached" | `ASK` in the helper's run | The moderator did not answer while a helper worked for the user; what was stopped is on the card under Jenny's next reply in that chat | Press **Unlock and redo** on that card: the helper Jenny starts again for it may do those actions once |
| One silent moderator call, then every action of the run asked or stopped at once | one `moderator: no answer`, then `ASK`/`STOP` lines with `0.0s` | After a first silence a run does not wait 20 s again | Press the button on the card; if it repeats, check the provider or `moderatorModel` |
| A new app was saved and tested but "not live" | `moderator: STOP … kind=app_live` | Putting in use an app that reaches new hosts by itself passes the moderator, and it did not see that in the user's words | Ask Jenny to put it in use, naming what it is for; an update with the same hosts asks nothing |
| An app draft's test run "did not start" | `moderator: STOP … tool=app kind=web` | The draft's timed functions call a host the user never named | Name the service the app should use, then ask again |
| A request from another Jenny came back with a stop | the answer's list, `moderator: STOP` | The moderator judged it not what the other Jenny asked | Ask again in clearer words from the other phone, or do it here |
| Something passed that should not have | `moderator: ALLOW` with `named by the user` or `address read in a result` | One of the two shortcuts: the target was in the user's words, or the address was in a page already read | Say which; undo what can be undone (the turn's undo), and what was sent can't be called back |
| A pending draft vanished after the update | `drafts: N pending draft(s) discarded and announced` | Drafts were retired on 14/12/2026; the main chat named them once | They were discarded; ask Jenny to redo the change if it is still wanted |

A password field is never typed into, whatever the moderator says: that is a rule,
not a fault. The same for `install_update` and `debug` in a request from another
Jenny.
