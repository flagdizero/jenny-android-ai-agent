---
title: Chat basics
source: docs/using/chat.md
---

# Chat basics

The chat is the home's **Jenny** page, and the same chat comes up over a notebook when you tap her there. This page covers how a message goes out, what you see while she works, and what the small pieces of a reply mean. The page around it — the other pages, Settings, the back button — is in the Tour of the WebUI (page using/webui-tour).

## Sending a message

Type in the box at the bottom (placeholder "Write to Jenny", with her name if you renamed her; inside a notebook it reads "Write in the notebook") and either:

- Press **Enter** to send.
- Press **Shift+Enter** to insert a line break without sending.
- Tap the send button.

Around the text sit the composer's other controls:

- **The paperclip**, for attachments (page using/attachments).
- **Message options**, one key that opens a short sheet about the next message: **Plan** (in a notebook), **Read-only**, **Hand over to another Jenny** (when one is linked) and **Commands**, the slash commands this conversation accepts, one tap each. Typing `/` as the first character opens the same list. Plan, read-only and the line are one at a time. See the tour (page using/webui-tour#the-conversation) and Slash commands (page using/slash-commands).

**Read-only** decides whether the message you are about to send may change anything on the device: while it is on Jenny looks and answers, and writes nothing. It stays on for that conversation until you tap **Exit** on the line above the text box, and the placeholder says so.

If you have a hardware keyboard (for example on a Unihertz Titan-style device), you don't have to tap the input first: typing any single printable character while the chat is on screen moves focus into the message box automatically ("type-ahead focus"). This does not trigger on Enter, Escape, arrow keys, spacebar, key combinations with a modifier held down, or while another input/textarea/select/dialog already has focus.

### Stopping a turn

While a turn runs, the send button turns into **Stop** and sends `/stop` for you; you can also send `/stop` as a message. It is processed with priority even while the agent is mid-turn — it doesn't wait in line behind whatever the model is doing — and it always ends the turn cleanly (you'll see a short reply saying it stopped, or that there was nothing to stop). Mini-mes (subagents) already working in the background keep going — stop them from their own bubble, or with `/stop all`. See Slash commands (page using/slash-commands) for the rest of the command list.

### If the connection drops

The chat talks to the gateway inside the same app over a local socket. If that link drops for more than a couple of seconds, a line says *Connection lost, retrying*; it goes away on its own when the socket is back. Reconnection is automatic and unlimited: the app retries with a growing delay starting at 3 seconds, up to a 30-second cap, and retries at once whenever the app comes back to the foreground or the device regains network. It typically means Android briefly suspended the app or the WebView, not that you have lost internet access.

## Anatomy of a response

A reply is built incrementally, not delivered all at once:

- **One line while she works.** Under the conversation a single line says what she is doing, in a word from the family of the tools actually running (reading, searching, writing, going out, running code, delegating), or that she is thinking before the first tool starts. It appears only if the turn lasts more than half a second and steps aside while her answer is being written.
- **Streaming text.** The response text is re-rendered as markdown as it arrives.
- **No thoughts, no single tool calls.** The chat does not show the model's reasoning or a pill per tool call: the line above is the whole of it. Reasoning is still recorded in the history while the config key `websocket.showReasoning` is `true` (the default; it has no toggle in Settings), and it is never sent to Telegram. How much a model thinks is **Settings → Workshop → Engine** — see Settings (page reference/settings#engine).
- **Final latency and Copy.** Once a turn completes, the response time in seconds is shown under the reply, next to a **Copy** button that copies the reply's text. A turn made only of tool calls has nothing to copy and gets no button.
- **A card for what the moderator stopped.** When the moderator (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once) stops an action that can't be undone — or does not answer — a card under the reply, **Stopped by the moderator** or **The moderator isn't answering**, lists what was held back, with a button **Unlock and redo**. Pressing it lets exactly those actions through once and Jenny does them again; typing "yes" does not. The button is single-use, lasts 30 minutes and goes away as soon as you write something else. When what was stopped allows it, a second button, **Always unlock**, does the same and also saves a rule, so that actions of that kind (reading from that site, that server command, that app) pass from then on; Settings lists the rules and removes them (see the moderator (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once)). Telegram shows the same button on the message; the notification reply, the floating mascot and the watch get the sentence as text. With nobody in front (a reminder, a plan step, another Jenny's request) the stop is final and there is no button.

## The helpers' bubble

Most real work is done by subagents rather than by the agent you're typing to (see Scheduling and proactivity (page using/scheduling#helpers-spawn)). The turn that starts one does not wait for it: Jenny tells you the job started and the turn ends, so you can keep talking; the result comes back later as a message of its own. Without something on screen, that would mean minutes of silence with no way to tell a working job from a stuck one. The bubble is that something: it sits at the bottom of the thread, like a message of hers about to arrive, and says who is working, on what and for how long, with one more line if one is slow or stuck.

**It shows live work, not history.** When nothing is running it is absent. The bubble belongs to the conversation the helpers work for — a notebook shows its own, the personal chat its own — and when the work is done it becomes a short report.

**Watch** opens her steps one by one as she takes them, and **Stop her** stops her, keeping what she changed or undoing it. See Helpers (page using/helpers).

## "Done": what a turn touched, and going back

A reply whose turn touched something carries a small **Done: 1 file, 1 reminder** next to its time. It appears only when the turn wrote a file, set a reminder, sent a message, used an app on the phone or anything else that leaves a trace; a turn that only searched the web has none. A helper Jenny launched in that turn counts with it, and while she is still working the row says so.

Tap it to see the list: the files, the reminders, and what cannot be undone — a message sent, a page opened, a search, a reminder that already rang. **Go back to before this turn** puts the files back as they were (the helpers' files too) and removes the reminders the turn set; for a few seconds **Undo** puts everything back as the turn left it. A file that changed after the turn is left as it is, and Jenny is told that you went back, so she does not assume the files are still there. After 14 days the list stays but you can no longer go back from it.

This covers turns that start from the chat (the home, Telegram, a reminder that wakes her). A reply to a notification, the floating mascot or the watch does not get the row.

## Rendering

Assistant replies are rendered as GitHub-flavored markdown (tables, links, inline images, single newlines becoming line breaks) and sanitized before being inserted into the page. A few specifics:

- **Code blocks** sit in their own box and scroll sideways when a line is long.
- **Math (KaTeX)** is supported with the delimiters `$$...$$`, `\(...\)`, and `\[...\]`. A single `$...$` is deliberately *not* math in chat, where "it costs $5, maybe $10" would otherwise turn into a formula; it is on a wiki (page using/wiki) page. Math appears only in the final render, once the stream has finished (or when replaying history). While a reply is still streaming, you'll see the raw `$$...$$` source instead of rendered math.
- **Inline video** (`.mp4`, `.mov`, `.webm`) plays inline in the chat.
- **Mermaid diagrams** are drawn: a ` ```mermaid ` code block becomes the diagram, in the chat as on a wiki (page using/wiki) page.
- **Your own messages are never rendered as markdown.** What you type is shown back to you as plain text, even if it contains markdown syntax.
- All of the rendering libraries are bundled with the app and work fully offline.

## Scrolling

Chat uses a "sticky bottom" behavior, similar to WhatsApp or Telegram: as long as you're within about 60 pixels of the bottom of the chat, new streamed content keeps the view pinned to the bottom automatically. As soon as you scroll up to read something older, it detaches — new content keeps arriving in the background without pulling your view down. On a device with a capacitive scroll wheel, a single flick upward detaches immediately, even if you were already close to the bottom.

While detached, a floating round button ("Jump to bottom") appears with a badge counting how many new messages have completed since you scrolled away; tapping it jumps back down and clears the badge. Sending a message of your own, or hitting an error, always scrolls you back to the bottom regardless of where you were.

Scrolling to the very top of the chat automatically loads older history (infinite scroll upward). When the conversation on screen is too short to scroll — right after `/new`, for instance — a **Show the previous conversation** button at the top does the same.

## With a screen reader

The conversation is a log for TalkBack, and it does not read itself out when you open it or scroll back through history. A reply Jenny has just finished is read once, as shown on screen (no markdown symbols); a mini-me's bubble announces itself, as before. The line that says the connection dropped is announced too. The small buttons you use every day — Copy under a reply, the switches, Save — answer to a 44 px touch area, larger than they look. The first-run setup says which step you are on ("Step 2 of 4"), which provider format and which model are selected, and announces the key test while it runs.

## Common errors

- **"WebSocket not connected. Waiting for reconnection..."** — appears if you try to send a message while the socket is down. Wait for the *Connection lost* line to go away, or just try again shortly; reconnection is automatic.
- **A rejected message or attachment** — when the gateway refuses what you sent (too many images, a file over its size cap, a payload that arrived damaged, an empty message) the chat shows a plain sentence in your language, such as "Too many images in one message", and the message counts as not sent: your text goes back into the box. A refusal the app has no wording for reads "Something went wrong" with the code in brackets. See Files and attachments (page using/attachments) for the limits.
- **A provider failure** — comes back as ordinary text in the chat rather than as an error line.

## Related pages

- Tour of the WebUI (page using/webui-tour) — the pages around the chat, Settings and the workshop room.
- Scheduling and proactivity (page using/scheduling) — why delegation is the normal path, the eight subagent types, and what Jenny can do to a running subagent from her side.
- Files and attachments (page using/attachments) — sending images/files, attachment limits, and what the agent can actually read from them.
- Slash commands (page using/slash-commands) — the command list, including `/stop` and `/new`, which commands work where, and the Commands list that shows the ones this conversation can use.
- Memory and Dream (page using/memory) — the difference between what stays on screen and what the model actually remembers.
- Settings (page reference/settings#engine) and Configuration reference (page reference/configuration) — where the reasoning effort and `websocket.showReasoning` live.
