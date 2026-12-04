---
title: Skills
source: docs/using/skills.md
---

# Skills

A skill teaches Jenny how to do something in chat — reminders, self-diagnostics, building an app for you — without any screen of its own.

## Skills vs. mini-apps

If a capability needs its own screen, it's a mini-app (page using/mini-apps). If it only ever lives inside the conversation, it's a skill. Setting a reminder, learning a new procedure, or building a new Jenny App are all skill-driven; none of them need a UI beyond chat.

## How skills are loaded

Each skill is a folder at `workspace/skills/<name>/SKILL.md` — a markdown file with a frontmatter header plus instructions. Jenny loads skills progressively: only a short summary (name, description, path) sits in the model's context at all times, and Jenny reads the full `SKILL.md` on demand when a task calls for it. This keeps the context small while still giving Jenny access to dozens of skills.

To see what's currently enabled, type `/skill` in chat. It lists every enabled skill with its description — this is the fastest way to check whether a given capability is actually turned on.

## Seeing and switching skills

There is no screen for skills: `/skill` in chat is the list, and Jenny is the switch.

- **To turn one of your skills off**, ask her ("stop using the invoice skill"). She writes `disabled: true` into the skill's frontmatter; from the next turn she no longer sees that skill in her context, until you ask her to turn it back on. The choice survives a restart.
- **To teach her something new, or change or delete a skill**, ask her in chat: the built-in `skill-creator` skill guides the two of you step by step.

Switched off and unavailable are two different things. Switched off is a decision, yours and reversible. Unavailable is an impediment: the skill *cannot* run, because it is missing a tool, a key or a file, and switching it on would not make it work.

## Three kinds of skill

A skill's frontmatter and origin put it in one of three groups:

| Kind | What it is | Examples |
|---|---|---|
| **Yours** | Can be turned off, changed or deleted by asking Jenny | Skills you or Jenny create |
| **Built in** | Ships with the app; cannot be turned off | `cron`, `app-creator`, `skill-creator`, `llm-wiki`, `ssh` |
| **Internal** | Plumbing Jenny uses on her own | `memory`, `my`, `http-client`, `data-processing` |

Built-in skills are core parts of how Jenny works (scheduling, building apps and skills, the wiki, remote machines over SSH). Internal skills are plumbing you're unlikely to ever need to touch directly (self-awareness bookkeeping, low-level HTTP/data helpers).

## Why built-in skills can't be turned off

**The skills that ship with Jenny are re-extracted from the APK every time the app starts**, overwriting whatever is in their folder under `workspace/skills/`. Turning one off would work only until the next restart, then be silently undone, so they stay on.

Your own skills live in the same folder but are never touched by the start-up extraction, so turning one off, or asking Jenny to change or delete it, sticks.

If you genuinely don't want a built-in capability used, ask Jenny not to use it.

## See also

- Mini-apps (page using/mini-apps) — when a capability needs a screen instead.
- Slash commands (page using/slash-commands) — `/skill` and other chat commands.
- Tool reference (page reference/tools) — the built-in tools that back skills like `cron`, `my`, and the file/python tools.
