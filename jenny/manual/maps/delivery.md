# Failure map: messages that do not arrive

**What it does.** Replies go from the agent to the channel the message came from: the
app (WebSocket), Telegram, a notification reply, the floating Jenny, the watch. The
dispatcher retries, merges streaming text and routes progress.

**Where the state lives.** The chat transcript (the app's history) and the session
in `state.sqlite`; Telegram's pairing in `config.json`.

**Names in the logs.** `jenny.channels.dispatcher`, `jenny.channels.websocket`,
`jenny.channels.telegram`, `jenny.runtime.delivery`, `jenny.runtime.notifier`,
`jenny.runtime.wear_note`.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| "It never arrived", and the log says `no active subscribers for chat_id=<chat>` | the line itself; the chat named there | **Not a loss.** Nobody had that chat open in the app at that moment. The message is saved in that chat's history (a reminder of a notebook goes to that notebook's chat), and a reminder also rings as an Android notification | Where it is: the chat named in the line (for `project:<name>`, the notebook `<name>`); check that notifications are on |
| A reply shows up only after reopening the app | `websocket` disconnect lines near the time | The app was in the background and its connection closed; the reply is in the history | Nothing is lost; it is in the chat |
| Telegram silent | `Telegram: giving up on chunk after retries`, `Telegram: error handling update` | Network, a revoked bot token, or the bot blocked | Check the bot in the workshop's Telegram settings |
| Telegram media missing | `Telegram: media send failed for <file>` | File too large or unreadable | Send it from the app |
| Nothing at all | `Outbound dispatcher: dropping message after unexpected error` | A bug in delivery; the traceback is next to it | Say a reply was lost and repeat it |
| A quick note from the watch is not in Notes | `Watch note saved in Notes`, `Watch note kept in chat: <reason>`, `Watch note handler failed` | **Not a loss.** Without the Notes app (or with it in the trash, broken, or refusing the write: the reason is in the line) the note goes to the personal chat as «From your watch», with the Notes card; if even that failed, it went in as a question from the watch | Where it is: the personal chat; install Notes from the shop for the next ones. Notes in the chat are not moved |
| A proactive message (reminder) never notified | the phone line: notifications off | Notifications turned off | Turn them on |
