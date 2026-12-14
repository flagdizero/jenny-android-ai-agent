# Jenny's manual

Everything about how Jenny works, for Jenny to read when something did not work or
when the user asks how something works. Open a page with
`debug action=manual pattern=<page>` (for example `using/scheduling`); search every
page with `debug action=manual pattern=<words>`.

Start from the failure maps when something broke: each says where the state of one
part of Jenny lives, which lines to look for in the logs, and what to tell the user.
The guide pages are the user documentation and the internals.

## Failure maps

- maps/android — Failure map: the phone (Android)
- maps/delivery — Failure map: messages that do not arrive
- maps/dream — Failure map: Dream (putting a place in order)
- maps/helpers — Failure map: helpers (subagents)
- maps/mail — Failure map: mail (apps that read a mailbox)
- maps/model — Failure map: the model (provider)
- maps/moderator — Failure map: the moderator
- maps/other-jennys — Failure map: other Jennys
- maps/plans — Failure map: step-by-step plans
- maps/reminders — Failure map: reminders and scheduled jobs

## Start

- start/first-run — First run
- start/install — Installing Jenny
- start/introduction — Introduction
- start/is-jenny-for-you — Is Jenny for you?
- start/launcher-setup — Set it as your launcher

## Using

- using/app-launcher — Phone app launcher
- using/attachments — Files and attachments
- using/backup — Backup and restore
- using/board — Notebook board
- using/chat — Chat basics
- using/flows — Notebooks run by an app
- using/gardener — The gardener
- using/helpers — Helpers: stop, undo, continue
- using/location — Location
- using/memory — Memory and Dream
- using/mini-apps — Mini-apps (Jenny Apps)
- using/other-jennys — Your other Jenny
- using/phone-use — Using the phone
- using/plans — Plans
- using/projects — Notebooks
- using/remote-access — Jenny from your other devices
- using/scheduling — Scheduling and proactivity
- using/skills — Skills
- using/slash-commands — Slash commands
- using/ssh — SSH access
- using/telegram — Telegram bridge
- using/themes-mascot — Themes and mascot
- using/troubleshooting — Troubleshooting
- using/watch — The watch
- using/webui-tour — Tour of the WebUI
- using/wiki — Wiki

## Reference

- reference/android-permissions — Android permissions
- reference/configuration — Configuration (config.json)
- reference/environment-variables — Environment Variables
- reference/local-models — Local models
- reference/providers — Providers and models
- reference/settings — Settings
- reference/tools — Tool reference
- reference/websocket — WebSocket Protocol

## Internals

- internals/agent-turn — The agent turn
- internals/architecture — Architecture
- internals/concepts — Concepts
- internals/peer-protocol — Peer protocol
- internals/privacy — Privacy
- internals/security-model — Security model
