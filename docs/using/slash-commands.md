# Slash commands

Typing a message that starts with `/` in the chat input can trigger a built-in command instead of a normal turn. You don't have to remember any of them in the workshop, where the **Commands** chip above the Console's composer lists them all with a one-line description each, and picking one either sends it or fills the composer in for you. The home has no such chip: its composer is only the paperclip, the text box and the send button, so there every command is typed by hand. Here is the full list and exactly what each one prints.

## How commands work

Commands are matched on the whole message (case-insensitive), either as an exact word (`/new`) or as a prefix followed by an argument (`/model fast`). If what you type doesn't match any known command, it is **not rejected** — it's forwarded to the agent as an ordinary chat message, exactly as if it had no leading slash.

You can type them by hand — the only way in the home — or, in the workshop's Console, pick them from the **Commands** chip in the row above the composer, next to the scope chip and the write switch. That list is built from the same table that `/help` prints, so it can't drift out of date; a command that takes an argument (`/model`, `/history`, …) is written into the composer for you instead of being sent immediately, so you can finish the line. There is still no autocomplete on `/` itself. Typing `/help` works everywhere, and is the way to see the list from the home.

## Where a command works

**The subject decides.** Each command acts on one of two things, and that is what says where it can be sent from:

| Acts on | Commands | Where |
|---|---|---|
| **this conversation, or the installation** | `/new` `/stop` `/status` `/history` `/help` `/dream` `/model` `/skill` | anywhere |
| **this notebook** | `/tidy` `/init` | inside a [notebook](./projects.md) only |

`/help` lists what this conversation can do, and the workshop's Commands chip shows the same list. Sending a notebook command from the main chat is refused with a line that says where it does work, and the refusal comes from the command layer: it never reaches the model as a message.

Working on a notebook with `/tidy` or `/init` is always done **from inside** it: no command takes a notebook name. On Telegram — always the main conversation — those two do not exist.

Two commands — `/stop` and `/status` — are handled on a "priority" fast path that runs even while a turn is actively streaming or a tool is executing. The rest wait for the current dispatch to be free, which in practice is rarely noticeable.

Server-side command responses follow the language set for Jenny (`agents.defaults.language`, Italian or English): the confirmation text, the usage and error messages, `/help`, and the `/status`/`/model` output. The examples below show the English text.

## The server commands

| Command | Arguments | What it does |
|---|---|---|
| `/new` | none | Stops the active task (if any) and clears the model's context for a fresh conversation |
| `/stop` | `[all]` | Cancels the active agent turn for this chat; background mini-mes (subagents) keep going unless you send `/stop all` |
| `/status` | none | Shows a runtime snapshot: version, model, token usage, context budget, session size, uptime, active tasks |
| `/model` | `[preset]` | Shows the current model/preset, or switches the active preset |
| `/history` | `[n]` | Prints the last `n` persisted user/assistant messages (default 10, max 50) |
| `/dream` | none | Puts the place you are in — the main chat or a notebook — in order now |
| `/skill` | none | Lists the currently enabled skills with their descriptions |
| `/help` | none | Lists the commands of this conversation |

Two more, `/tidy` and `/init`, appear in the workshop's Commands chip and in `/help` but are not in the list above because they are not commands in the same sense: inside a [notebook](./projects.md) each is expanded into an ordinary agent turn — one restructures that notebook's wiki, the other writes its `AGENTS.md`. Outside a notebook they are refused like any other notebook command.

`/gardener` is gone with the [gardener](./gardener.md): typing it answers that `/dream` does that work now.

Full details and exact output text for each command follow.

### `/new` — start a fresh conversation

Cancels any active task first. Then, if the conversation holds something Dream has not read yet, Dream reads it — so what you said is kept before it goes — and the model's context is cleared: the LLM stops remembering everything before this point. The response is rendered as a separator line in the chat, not a bubble:

```text
New session started.
```

There are three ways to run it. In the workshop Console: the **New chat** button in the composer (next to the paperclip), or the first entry in the Commands chip; both ask for confirmation first, since the reset can't be undone. In the home there is no button, so you type `/new` — and it is sent as it stands, with no confirmation. Typing `/new` works in both shells.

**The screen starts again from the separator.** The conversation before it is not deleted: the separator is a page break in the visible history, and scrolling up loads the previous session as an older page. Right after `/new` the screen is too short to scroll, so a **Show the previous conversation** button at the top does the same. That's true after closing and reopening the app too — the chat comes back starting at the last separator, not at the top of everything.

**And the model really does start empty.** The summaries of the cleared conversation are not carried into the next turn's prompt. What `/new` resets is what is *in front of* the model; the notes taken from that conversation stay where they were written.

If a conversation seems to keep dragging in an old topic — or to ignore a rule you added to `AGENTS.md` halfway through, which it re-reads from disk on every turn — this is the command you want. A model imitates its own history, and the history is what `/new` takes away.

### `/stop` — cancel the active turn

While a turn runs, the home's send button turns into **Stop** and sends this command for you. The workshop Console has no stop button, so there typing `/stop` (or picking it from the Commands chip) is the way to interrupt a turn that's in progress. It works specifically because it's on the priority fast path (it's processed even mid-turn, before the normal dispatch lock). The reply is a short sentence in the agent's language (`agents.defaults.language`): that it stopped, or that there was nothing to stop.

`/stop` does **not** stop the helpers (subagents) already working in the background for this chat: each one has its own bubble, and you stop it from there. When some are still running, the reply says how many keep going.

`/stop all` stops everything: the turn and every mini-me (subagent) of this chat — one that finishes after being stopped has its result silently thrown away. It undoes nothing: a mini-me that had changed files offers to undo them from its bubble ([Helpers](helpers.md)).

In a notebook, `/stop` also ends a [plan](plans.md): during the planning it drops the planning (*I stopped preparing the plan.*), and while a plan runs it is the same as **Stop and keep what it did** (*I stopped the plan. The notebook stays as it is now.*). `/new` ends a planning too.

### `/status` — runtime snapshot

No arguments. Output is a fixed-format block (rendered as plain text, not markdown), for example:

```text
🐈 jenny v2.0.0
🧠 Model: gpt-4o
📊 Tokens: 1234 in / 567 out (40% cached)
📚 Context: 12k/131k (12% of input budget)
💬 Session: 48 messages
⏱ Uptime: 2h 14m
⚡ Tasks: 0 active
```

The cached-percentage part of the token line only appears when the last turn actually used cached tokens. "% of input budget" is the context estimate divided by (context window − max output tokens − a small safety margin), not divided by the raw context window. `/status` and `/stop` are the two commands that work even while a turn is running.

### `/model [preset]` — show or switch model preset

Without an argument, shows the current state:

```text
## Model
- Current model: `gpt-4o`
- Current preset: `default`
- Available presets: `default`, `fast`, `deep`
```

`default` is always available and reflects the plain `agents.defaults.*` model fields; named presets come from `modelPresets` in `config.json` — there is no UI for creating presets, they exist only in the config file. See [Configuration reference](../reference/configuration.md#modelpresets).

With one argument, it switches presets for future turns and confirms:

```text
Switched model preset to `fast`.
- Model: `gpt-4o-mini`
- Context window: 65536
- Max output tokens: 4096
```

If the name doesn't match a configured preset:

```text
Could not switch model preset: <error detail>

Available presets: `default`, `fast`, `deep`
```

If you pass more than one word:

```text
Usage: `/model [preset]`
```

Switching is **runtime-only**: it does not rewrite `config.json`, and a turn that is already in progress keeps using the model it started with.

### `/history [n]` — print recent messages

Shows the last `n` persisted user/assistant messages from the current session. Default `n` is 10, maximum is 50 (a value above 50 is silently capped, not rejected). Each message is truncated to 200 characters with a trailing `…`.

```text
Last 10 message(s):
👤 You: what's the weather like today?
🤖 Bot: It's sunny and 22°C where you are right now.
```

If there's nothing to show:

```text
No conversation history yet.
```

If the argument isn't a number:

```text
Usage: /history [count] — e.g. /history 5 (default: 10, max: 50)
```

This reads the persisted session history, not the on-screen transcript: the two are separate, and `/new` resets the first without deleting the second.

### `/dream` — run memory consolidation now

Puts the place you are in in order, now: the same pass that runs by itself when a conversation goes quiet (see [Memory and Dream](./memory.md#dream-putting-a-place-in-order)). It works in the main chat and in every notebook, and acts on that place only. It replies immediately:

```text
Putting this place in order...
```

and later, once the pass finishes, with a separate message built by code — one of:

```text
I put this place in order: 2 pages updated ([[Ficus benjamina]], [[Watering]]) · 1 note kept.
```
```text
Nothing to put in order here.
```
```text
Not now: someone is working here. I will do it when it is quiet.
```
```text
I stopped because you came back; I will finish when it is quiet.
```
```text
I could not put this place in order (three tries). Nothing is lost: the notes are where you left them.
```

Under a message that changed something is the chip every turn has, with **go back to before this turn**.

The message can carry more lines:

- when a rewritten section lost a name or a number (see [Names and numbers are the fact](./memory.md#names-and-numbers-are-the-fact)):

  ```text
  On [[Watering]] these are no longer there: 250 ml, Tuesday. The text from before is kept in the notebook's `raw/replaced/`.
  ```

- when what Jenny keeps in hand about you was over its ceiling:

  ```text
  What I keep in hand about you was full, so one fact is now only in the register: «…». It comes back when you name it, and Memory puts it back in hand.
  ```

- one sentence from the pass itself, when something needs you: several notes about a subject that has no page, or a note that contradicts a page.

If a pass is already running in that place, the command does not start a second one:

```text
I am already putting this place in order.
```

The command takes no arguments and has no settings screen: the three keys it reads are in [Configuration](../reference/configuration.md).

### `/gardener` — gone

The [gardener](./gardener.md) no longer exists. The command is still recognised, so that it does not reach the model as a message, and answers:

```text
`/gardener` is gone: Jenny now puts a place in order by herself when the conversation goes quiet. `/dream` does it now.
```

### `/tidy` — restructure this notebook's wiki

Only inside a notebook, and like `/init` it is not answered by the command layer: it becomes a full agent turn, in this conversation, with your answers in hand. It splits pages that have grown too long, moves prose out of an oversized map, and realigns the page list — work Dream never does, because Dream only changes what a note asks for. If the wiki is already in good shape it says so in one line and changes nothing.

### `/init` — write this notebook's instructions

Only inside a notebook. Unlike everything else on this page it is not answered by the command layer: it is expanded into a full agent turn that reads `wiki/index.md`, the pages, the recent `log/` entries and the existing instructions file, and then writes that notebook's `AGENTS.md` — scope, the conventions the pages already follow, and the open questions. If the file already has content it is updated rather than replaced. What you see in the chat stays `/init`.

Outside a notebook, the same refusal every notebook command gives:

```text
`/init` works on one notebook, and this conversation is not a notebook.

Open the notebook from Notebooks and send `/init` there.
```

### `/skill` — list enabled skills

```text
Available skills (3):

- **weather** — Look up current weather and forecasts.
- **app-creator** — Guide the user through building a new Jenny App.
- **llm-wiki** — How a notebook's pages are written and kept.
```

or, if none are enabled:

```text
No skills available.
```

### `/help` — list the commands of this conversation

In the main chat:

```text
✿ jenny commands:
/new — Stop the current task and start a fresh conversation.
/stop — Cancel the active agent turn for this chat. Mini-mes working in the background keep going: stop each from its own bubble, or send /stop all to stop everything.
/status — Display runtime, provider, and channel status.
/model [preset] — Show or switch the active model preset.
/history [n] — Print the last N persisted conversation messages.
/dream — Put this place in order now: keep what was said, write waiting notes into their pages. Jenny does it by herself when a conversation goes quiet.
/skill — List enabled skills and their descriptions.
/help — List available slash commands.
```

Inside a notebook the list is the same, plus `/tidy` and `/init`.

## What `/new` does and does not delete

`/new` is a reset of the model's context, not a delete button — nothing is destroyed on the server:

| | What happens |
|---|---|
| The model's context | Cleared. It stops remembering anything before the separator. |
| The visible chat | Starts again from the separator. Scroll up to reach the previous session; reopening the app shows the same thing. |
| The persisted transcript | Untouched — it is a separate, permanent log, and the page break only changes where reading starts. |
| Long-term memory | Untouched. Before the conversation is cleared, Dream reads what it has not read yet and keeps what you said as notes. |

If you want a conversation to actually go away, deleting it is a different operation: a [notebook](./projects.md) and its conversation are removed together (in the home, press and hold its row in **Notebooks** and choose **Delete**; in the workshop, tap the bin on its row in the scope chip or use the file manager), and the personal conversation's transcript lives in the workspace.

> **A note for anyone upgrading.** There used to be a `/clear` command, undocumented in `/help` and handled entirely inside the WebUI: it wiped the screen, printed `Chat cleared.` and left the model's context completely intact. It gave a convincing confirmation for something it had not done — the model went on remembering everything — and it was the first thing most people tried. It has been removed. Typing `/clear` now just sends an ordinary message to the agent; the command you want is `/new`.

## See also

- [Chat basics](./chat.md) for the message composer, streaming, and the "Agent running" banner referenced above.
- [Memory and Dream](./memory.md) for what `/dream` does, what it cannot do, and why it can say there is nothing to put in order.
- [Scheduling and proactivity](./scheduling.md) for reminders and monitors.
- [Configuration reference](../reference/configuration.md) for `modelPresets` and other config-only settings.
- [Troubleshooting](./troubleshooting.md) if a command's response looks wrong or the chat seems unresponsive.
