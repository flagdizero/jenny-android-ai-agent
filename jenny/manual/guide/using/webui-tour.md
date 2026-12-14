---
title: Tour of the WebUI
source: docs/using/webui-tour.md
---

# Tour of the WebUI

Jenny's interface is a mobile web app (a "WebUI") running inside the Android app. It is one **home**: a row of pages you swipe between, the way any launcher works, with the conversation in the middle. Everything else — her settings, and the **workshop** where the technical ones live — is a room you open from the home's Settings page. This page is a map of it: how you move around, what the Android back button does, and where each thing lives.

Until version 2.x the workshop was a second interface of its own, with a console and three drawers (Brain, Hands, Memory). It is gone: what only it could do is now in the workshop room described below, and the rest was already in the home.

## The home

### The pages

The home is a row of pages, and their names run along the top of the screen: the page you are on is brighter, and underlined in the theme's accent colour. Tap a name to jump to it, or swipe sideways anywhere on the page. Four pages are always there:

| Page | What it is |
|---|---|
| **Apps** | The app drawer: your Android apps and your mini-apps (page using/mini-apps), with a search box and the ones you use most at the top. See App launcher (page using/app-launcher). |
| **Jenny** | The personal conversation, always. The page carries her name — *Jenny* unless you gave her another one (see Settings below) — and it never changes into a notebook. See Chat basics (page using/chat). |
| **Notebooks** | Who you are talking to: the personal conversation and every notebook, with a check mark on the one you are in. Tap the personal row and you are on the **Jenny** page; tap a notebook and it opens right there, with its own chat; the round **+** makes a new one; press and hold a row for **Open**, **Add as a page**, **Rename** and **Delete**. See Notebooks (page using/projects). |
| **Settings** | Theme, who answers, Jenny herself, what she remembers, reminders, other Jennys, updates, backup, the phone's home screen — and, at the bottom, the door to the workshop room. |

The home always opens on **Jenny**. Beside the four you can keep up to eight pages of your own: press and hold a mini-app in the drawer, or a notebook in **Notebooks**, and choose **Add as a page**. A mini-app that opens outside Jenny, or one that is broken, shows that row greyed out with the reason. A notebook page is a door: landing on it opens that notebook's board, and Back from the board brings you to the chat page.

Every page can be moved, the four fixed ones included: press and hold a name at the top, drag the names into the order you want, and tap **Done**. The pages you added carry a **×** to remove them; the fixed four cannot be removed. Back leaves that mode without saving. The order and the pages you added are stored in `config.json` — see `home` in Configuration (page reference/configuration#home).

### The conversation

The **Jenny** page is the chat, kept deliberately plain: your messages, her answers, and a composer with a paperclip for attachments (page using/attachments), the text box and a send button. One more key in the composer opens **Message options**, a short sheet about the next message:

- **Plan** (in a notebook) — she drafts the steps and touches nothing until you approve. See Notebooks (page using/projects).
- **Read-only** — she looks and answers, and changes nothing on the phone. It stays on for that conversation until you tap **Exit** on the line above the text box, and the placeholder says so while it is on.
- **Hand over to another Jenny** — shown only when another Jenny is linked. See Other Jennys (page using/other-jennys).
- **Commands** — the slash commands as a list; a tap sends one. Typing `/` as the first character opens the same list. See Slash commands (page using/slash-commands).

Plan, read-only and the line are one at a time: turning one on turns the other off.

<p align="center"><img src="../img/hero-chat.png" alt="The home chat page: the page names along the top, the conversation, and the composer" width="300"></p>

- **While she works**, a single line under the conversation says what she is doing, in a word from the family of the tools actually running (reading, searching, writing, going out, running code, delegating), or that she is thinking before the first tool starts. It appears only if the turn lasts more than half a second and steps aside while her answer is being written. The home does not show her thoughts or the single tool calls: the line is the whole of it.
- **While agents work for her**, a bubble at the bottom of the thread says so, like a message of hers about to arrive: who is working, what they are doing, for how long, with one more line if one is slow or stuck. Jenny does not keep the turn open while they work: she tells you the job started, the turn ends, and the result arrives later as a message of its own. The bubble belongs to the conversation the agents work for, so a notebook shows its own and the personal chat its own, and when the work is done it becomes a short report. **Tap it** for **Stop her**, with the choice of keeping what she changed or undoing it. See Helpers (page using/helpers).
- **While a turn is running**, the send button becomes **Stop**, which sends `/stop` — see Slash commands (page using/slash-commands).
- **If the connection to the gateway drops** for more than a couple of seconds, a line says *Connection lost, retrying*; it goes away on its own when the socket is back. It is about the link between the WebUI and the gateway inside the same app, not about your internet connection.
- **Messages that came from elsewhere** — Telegram, a notification you answered from the shade, the floating bubble — carry a small label saying where they came from. You can answer from the shade too: the notification has a **Reply** field, and if that reply cannot be delivered it offers **Send again**. The floating mascot's bubble has a **Continue in the app** button that opens the app on the conversation.

<p align="center"><img src="../img/notebooks.png" alt="The Notebooks page: a bento of notebook covers, the one with the most pages the biggest" width="300"></p>

Tap a notebook in **Notebooks** and it opens on its board (page using/board), under the header row **← Notebooks › name**: a card per subject, sticky notes for reminders and threads between cards; a lens in the header searches the whole notebook and a list icon shows the cards as a list. Tapping a card opens its drawer, a short summary with links to the wiki pages it was written from. Tapping a page opens it in a reader, where **Edit** opens a plain text editor with **Save** and **Cancel** at the bottom, and selecting a piece of text offers **Report**, which sends Jenny that passage with your note on what is wrong. The notebook's chat is behind Jenny: tap her on the board, a drawer or a page and its conversation comes up over it, with the board still visible beneath; tap her again or press Back to go back to the board. See Notebook board (page using/board) and Wiki (page using/wiki).

### Settings

The **Settings** page is short on purpose, and every row shows its current value on the right:

| Row | Opens |
|---|---|
| **Theme** | A card on the page itself: pick a theme and see it applied at once. See Themes and mascot (page using/themes-mascot). |
| **Who answers** | The configured providers, the key of the one you are looking at, and its models. Tapping a model is what switches — provider and model together. **Add who answers** adds a new provider, saved only after a test question answers. For a provider with an address of its own, **Edit** changes the address and the CA file, and **Remove** deletes it (never the last one). |
| **Jenny** (her name) | **Her name** (the row and the page are titled with whatever you chose), how big the mascot is, the floating mascot over other apps (on Android), whether she may use the phone and its location (page using/location), and **The rules you gave her**: a text of yours that she reads every turn and never rewrites. |
| **What she remembers about you** | What she keeps in hand about you, what she has put away, and what you pinned. See Memory (page using/memory). |
| **Reminders** | Everything she will do later, with pause, resume and remove. See Reminders and monitors (page using/scheduling). |
| **Other Jennys** | The other Jennys of yours this one is linked to, and what each may ask. See Other Jennys (page using/other-jennys). |
| **Updates** | Whether the update check works, what is available, and the install. See Updates (page using/webui-tour#updates). |
| **Backup** | When you last exported a backup, export and restore, and the local workspace history: browse it, restore from it, take a snapshot by hand and choose how long it is kept. See Backup (page using/backup). |

Below them, **Workshop — watch, tune, repair** opens the workshop room.

### Updates

Jenny checks for a new version by herself about once a day (`updates.checkIntervalH`, default 24 hours) and, when there is one, says so once in the chat. **Settings → Updates** shows the version you are on, whether a newer one is out and what changed, when the last successful check happened, and a **Check now** button that asks the update server right away. A check that keeps failing to reach the server is called out there in words, because otherwise you would simply never hear about a new version.

**Install now** downloads the update and hands it to Android, and the last step is always yours: Android asks you to confirm before it replaces the app. If you cannot see that prompt, it also arrives as a notification ("Update ready to install"); if you dismissed it, press **Install now** again. Once you confirm, Jenny restarts on her own and the connection drops and returns by itself.

The `updates.enabled` setting in `config.json` switches off only the periodic check; **Check now** and the install work regardless. See `updates` in Configuration (page reference/configuration#updates).

### The back button and Home

Jenny is also set up as an Android launcher (see Set it as your launcher (page start/launcher-setup)), so back never closes the app. One press undoes one thing, from the top:

1. an open dialog (a confirmation, the backup passphrase), an open sheet (the one a long press opens, or the board's: *since you last looked*, search, a page preview, *Add a section*), an enlarged image, the chat opened over the page by tapping Jenny, a mini-app opened from the drawer — which first goes back inside itself if it has its own screens — the page-ordering mode, a search typed in the drawer, the Report sheet;
2. then the rooms, one per press: the page reader goes back to the drawer it was opened from (or to the board, if you opened the page from search), a drawer goes back to the board, the board goes back to the notebook's chat, a room opened from Settings goes back to Settings;
3. then, on the Notebooks page with a notebook open, back closes the notebook and returns to the list of notebooks;
4. then, from any page other than the chat, back returns to the chat, wherever it sits in the row.

On the chat page with nothing on top, back does **nothing**: there is no home screen underneath to fall back to. The Home button closes whatever is open and brings you back to the personal conversation.

## The workshop

**Settings → Workshop** is a room of the home like the others: a list of rows in four groups, each row with its current state on the right, and Back returns one step at a time (a server's page to the servers, the servers to the workshop, the workshop to Settings). If the configuration file was unreadable at startup and Jenny fell back to a copy, a card at the top says so.

| Group | Row | What it is |
|---|---|---|
| **Connections** | **Telegram** | Pair your personal bot, and who may write to her. See Telegram bridge (page using/telegram). |
| | **From other devices** | Open the home from a computer, over Tailscale. See Remote access (page using/remote-access). |
| | **SSH servers** | The computers she can work on: add one, generate or paste a key, accept a fingerprint. See SSH (page using/ssh). |
| | **Home network** | The addresses on your home network she may reach, one at a time. |
| **Phone** | **Background activity** | Battery exemption, exact alarms, and whether the phone lets her work with the screen off. See Android permissions (page reference/android-permissions). |
| | **Jenny goes on the web** | Whether she searches and reads pages, how much of a page she reads, and how many results a search returns at most. The page it opens is called **Web**. |
| **How she thinks** | **Engine** | How much of the conversation she keeps in mind, how much she reasons, and how many steps she takes per answer. The model itself is chosen in **Who answers**. |
| | **Helpers** | The agents that work for her: a choice **For all** (model, how much they keep in mind, how many at once) and each trade **One by one** (model, reasoning, steps). See Helpers (page using/helpers). |
| | **Usage** | Tokens in the last 30 days, the last year and ever, and a bar per day. |
| **Her folder** | **Files** | Her workspace: folders and files, a text opens to read, **Edit** opens the same text in a plain field with **Cancel** and **Save**, and anything that is not text goes to the app Android has for it. The **⋮** on a row renames or deletes it, and **New folder** makes one. Service files and `config.json` are not listed. |

Three things the old workshop had are deliberately not here: the console with her thoughts and every tool call, the code editor, and the list of skills. Temperature, the token limit per answer and the web search's timeout are still read from `config.json` (page reference/configuration), and are no longer on screen.

### Connection

Reconnection to the gateway is automatic and has no attempt limit: the app retries with a growing delay starting at 3 seconds and multiplying by 1.5 each time, capped at 30 seconds. Two things force an immediate retry: bringing the app back to the foreground, and the device regaining network connectivity. In practice a lost connection is often just Android briefly suspending the app or the WebView (e.g., screen off) — it clears itself.

## Where to go next

- Chat basics (page using/chat) — sending messages, reading a response, `/stop`.
- Notebooks (page using/projects) and Wiki (page using/wiki) — notebooks, their conversation and their pages.
- Slash commands (page using/slash-commands) — the full command list.
- Settings (page reference/settings) — every setting, room by room.
- Security model (page internals/security-model) — what confines her file tools to the workspace.
