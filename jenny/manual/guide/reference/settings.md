---
title: Settings
source: docs/reference/settings.md
---

# Settings

Every control in the Settings screens, what it does, and its default value.

Settings is one page of the home, and every row on it opens a room:

- the everyday choices — the theme, **Who answers**, **Jenny**, **What she remembers about you**, **Reminders**, **Other Jennys**, **Updates**, **Backup** and **Home screen**;
- at the bottom, **Workshop** ("watch, tune, repair"): the room with the technical settings — connections, the phone, how she thinks, and her files.

Until version 2.x the workshop was a separate interface with a console and three drawers (Brain, Hands, Memory). It was removed; its settings are in the rooms described here, and the few controls that were dropped are listed under What's only in config.json (page reference/settings#whats-only-in-configjson).

There is no global Save button. Most controls save as soon as you change them and confirm with a toast. The theme and the mascot's size and visibility live entirely on the device and never touch `config.json`: those are called out below.

## How saving works

Switches, the pills you pick a value from and the theme save on tap. A successful write shows a toast; a failed one shows the error instead, and a switch rolls back to its previous state. Anything you type — a server, an address, a provider — is in a dialog or a form with its own **Save**.

On the home's **Jenny** page, **Her name** and **The rules you gave her** are different: each has its own **Save** button, which appears only when there is something new to save.

Most controls take effect the moment you use them. These ask you to confirm first:

- **Deleting a provider.**
- **Restoring a local snapshot.** Restoring from a backup file asks for no confirmation beyond the file picker and the passphrase; the note under the button says it replaces everything.
- **Unpairing Telegram.**
- **Deleting a scheduled job.**
- **Regenerating an SSH key**, because it revokes the access already installed on the server.
- **Deleting an SSH host.**
- **Accepting a host key fingerprint**, in a dialog showing the fingerprint with Cancel and Accept.
- **Replacing a host key that changed**, which asks **twice**: once in the side-by-side dialog showing the old and new fingerprints, and again in a plain confirmation. That is deliberate: a changed key is treated as a possible man-in-the-middle, not as an update.

**Renaming her needs no restart:** her name is read from `config.json` each time it is used, so the next turn and the next notification already carry the new one. The fields that do flip the backend's `requires_restart` flag (timezone, bot icon, `tool_hint_max_length`) have no control on screen.

## The home's Settings page

| Control | Effect | Default |
|---|---|---|
| **Appearance** | The first card, with how the home looks. **Theme** on top: a row of theme pills, each a three-colour swatch with the theme's short name. Tap one to switch instantly, with no confirmation. The full name sits beside **Theme**, and a one-line description under the row. Under it, headed with her name, the mascot's own controls: **Show her at home**, **Mascot size** and **Costume** (below, under Jenny (page reference/settings#jenny)). See Themes and mascot (page using/themes-mascot). | Synthwave '84 |
| **Who answers** | Opens the page where you choose the model. The row shows the provider that answers now. | — |
| **Jenny** (her name, if you renamed her) | Opens her page: her name, the rules you gave her, and what she can do (below). The page's title is her name too. The row shows what is switched on, for example "floating · location", or "chat only". | — |
| **What she remembers about you** | Opens the memory room: what Jenny knows about you, as sentences, to correct, pin (**Always keep it in hand**) or remove with Undo; the sentences that are only in the register, with **Put back in hand**; her own pages, by title; and what you removed recently. See Memory (page using/memory#what-she-remembers-about-you-the-room). The row shows how many things she knows about you. | — |
| **Reminders** | Opens the personal chat's reminders, in two groups: those you asked for and those Jenny set on her own. Each has a switch that pauses and resumes it and a trash button; removing one is immediate, and a few seconds of **Undo** put it back as it was. Notebook reminders stay on their boards, and system jobs are not listed. The row shows how many are on ("3 on"). | — |
| **Updates** | Opens the update check and install page. The row shows the installed version, and the new one when an update is waiting. | — |
| **Backup** | Opens export, restore and the local history — and, in the Play Store build, the copy on Google Drive. The row says when you last exported a file, or "never". In the Play Store build, with the Drive copy on, it says how the copy is going instead ("safe · today at 3:12 AM", "no copy for 4 days", "stopped: needs your permission"), and with it off, "only on this phone" until you export a file. When the last file is more than 30 days old and no automatic copy is on, the row turns amber and reads in days ("47 days ago"), and the room opens with a notice and **Make a file now**. | — |
| **Home screen** | Only in the Android app. The row shows which app is your phone's home screen now: Jenny (her name, if you renamed her) or "another app". Tap it and Android asks whether to use Jenny as your home app; if Android no longer asks (it stops after you refuse twice), or Jenny already is your home screen, it opens the system's **Home app** page instead, where you pick it by hand or go back to your previous launcher. See Set it as your launcher (page start/launcher-setup). | another app |
| **Workshop** | Opens the workshop room (below). | — |

There is no language setting. The interface follows the phone's language (Italian or English, English for anything else).

The theme, and the mascot's size, costume and visibility, live in the WebView's `localStorage` on this device. They are **not** part of `config.json` and are **not** included in encrypted backups. Reinstalling the app, or clearing its data, resets them to their defaults.

### Who answers

Model and provider are chosen **together, as one decision**. The page shows one tile per configured provider. Tapping a tile does **not** change who answers: it shows that provider's models, fetched live from its model-list endpoint. Tapping a model saves both `model` and `default_provider` in a single request and applies it to the running agent right away, with no restart and no confirmation dialog.

The model in use is always listed first, even if the provider's list doesn't include it. When the list can't be shown, the page says why: it is still loading, the provider needs a key first, it has no base URL yet (set it with **Edit**, below), or the list didn't arrive. Any other message comes from the backend, in English.

Under the tiles, **Key** shows the masked key of the provider you're looking at, with **Add** or **Replace**. The field starts empty, because the stored key never comes back to the client. **Save** stays off until you paste something, and saving reloads that provider's model list.

At the bottom of the card, **Add who answers** opens a sheet that adds a new provider in three steps:

1. **The format**: *OpenAI Compatible* (already selected) or *Anthropic Compatible*, the same two choices as the first-run wizard.
2. **Address, name and key**. An empty address means the format's default. The name is filled in from the address host (`https://api.deepseek.com/v1` → `deepseek`) until you edit it, and it is never one already in use. A name that is taken stops the step with a note, because adding never replaces an existing provider. To change an existing provider's key, use **Key** on its tile. The key is required.
3. **The model**. The list comes from the service, with a search box when it is long. If the service gives no list, you type the model ID instead. **Make it answer now** is on by default.

**Test and save** asks that model a short test question, the same one the first-run wizard asks, and saves only if it answers. If the test fails, nothing is written and the sheet says why. A rejected key, used-up credit or an unknown model offers only the fix and **Try again**. A network problem, a timeout or a busy server also offers **Save anyway**, since the key may be right. A key that the service already rejects when it lists its models sends you straight back to the key. With **Make it answer now** on, the new provider and that model become the ones that answer, through the same save as a tap on a model. With it off, the provider joins the tiles and nothing else changes.

A provider that has an address of its own shows it under the key, with two more controls:

- **Edit** opens a dialog with the **address** and the **CA certificate**. The address must start with `http://` or `https://` — anything else is refused before saving, and a capitalized scheme is stored in lower case. The CA certificate is only for a server whose certificate is signed by your own CA: the path to a PEM file to trust *on top of* the default roots, relative to the workspace unless absolute. Installing that CA on the phone does not help, because the Python runtime inside the APK has its own trust store. A path that can't be read is refused on save, naming the file. Details: Self-signed certificates (page reference/providers#self-signed-certificates). The name and the format can't be changed: add the provider again instead.
- **Remove** deletes the provider after a confirmation. The last remaining provider can't be removed; that check is in the app only, the backend has no equivalent guard. Removing the provider that is answering asks one more thing: **who answers instead**, a model of one of the others. Provider and model are written together with the removal, and closing that sheet without a choice removes nothing — the backend refuses to remove the answering provider without them (`then_provider`, `then_model`), because the model in use is a name no other provider knows.

### Jenny

Her page holds who she is (**Her name**, **The rules you gave her**) and, under **What she can do**, one card with what you allow her. How she looks is in the **Appearance** card of the Settings page, above. Until 14/12/2026 the three mascot controls were on this page too.

| Control | Where | Effect | Default |
|---|---|---|---|
| **Show her at home** | Appearance | Hides the mascot in the home. While she is hidden, a chat button at the top right of each room opens the chat, the way tapping her does; in a notebook (its board, a card's drawer, a page) the button is a round one at the bottom right, where she would stand, with her "unread reply" dot. The floating mascot is not affected. Stored on the device, like the size. | On |
| **Mascot size** | Appearance | Small / Medium / Large: the side of her square, 120 / 140 / 160 px. It also sizes the floating mascot. | Small |
| **Costume** | Appearance | Her portrait in the costume she is wearing, with its name; a tap opens the drawer to pick another. It also dresses the floating mascot. | Jenny |
| **Her name** | Her page | The name she introduces herself with (up to 40 characters). Saved with its own **Save** button. See the silent restart note above. | "Jenny" |
| **The rules you gave her** | Her page | Free text (up to 2,000 characters) that she reads every turn and never rewrites. Saved with its own **Save** button. | empty |
| **Floating mascot** | What she can do | Only on Android. Puts her in a window above other apps, where a swipe in from the edge where she stands lets you talk and the answer comes in a bubble, in the same conversation. It needs Android's "Display over other apps" permission: if that is missing, the switch stays on and a note explains what to allow. Stored in `config.json` (`floating.enabled`). | Off |
| **Reads the screen** | What she can do | Only on Android 14+, with the floating mascot on. The real switch is Android's (Accessibility): this one shows it and takes you there. | Off |
| **Uses the phone** | What she can do | Whether she may act in other apps (`tools.phone.mode`: `off` or `confirm`, the name kept from before). An app you did not name, and a tap that pays or deletes, pass the moderator first. Until 14/12/2026 there was a list of apps used without asking (`tools.phone.trustedApps`, no longer read). See Using the phone (page using/phone-use). | On |
| **Share my location** | What she can do | One switch (below). | On |

She always docks on the right edge. That is not a setting.

**Location.** A recent last-known position is added to the conversation context on every message (free, no GPS fix), and a precise fix is only requested on demand. The switch applies immediately, with a rollback if the request fails, and switching it on also asks Android for the permission, in the same tap. The switch records your preference; it does not grant the Android permission, and both have to be satisfied for location to reach the agent. When the switch is on and Android has not allowed Jenny to use the location, the room says so with a button that asks for the permission — and, if Android will no longer ask, opens Jenny's page in the system app settings instead. Two related values exist only in `config.json`: `tools.location.telegram_ttl_s` (default 3600, how long a location shared from Telegram stays valid) and `tools.location.fresh_timeout_s` (default 15, how long Jenny waits for a fresh GPS fix). See Location (page using/location).

### Other Jennys

The Jennys on your other phones, and your computer if it is linked (Your other Jenny (page using/other-jennys)). The row shows their names.

The room is a list: one row per linked Jenny, with her name and when she was last seen, or that she is not answering. Below it are **Link another Jenny** (three steps: show the QR here or type the other one's code; then her name and two switches) and whether Tailscale is on on this phone. Tap a Jenny to open her page:

| Control | Effect | Default |
|---|---|---|
| **Talk to …** | Passes the line to that Jenny and takes you to the chat. It stays available when she is not answering: what you write leaves when she is back. | — |
| **Pass the line here** | From her phone you write straight to this Jenny, with the same powers as when you write here (`line`). | Off |
| **Questions and requests** | One level out of three: *nothing*, *questions only*, *acts too*. It writes `canAsk` and `act` together; a Jenny saved at *asks first* or *does everything* (the levels before 14/12/2026) shows as *acts too*. | questions only |
| **Get files from here** | Her answers can carry a file this Jenny attaches, up to 3 of 20 MB (`sendFiles`). | Off |
| **Get a two-line summary** | When a line from that Jenny closes, this one sends her two lines on what was said (`lineTrace`). It is the only part of that conversation that leaves this phone. | On |
| **History** | What passed between the two, and the requests to act that arrived from her, each with **Undo** while what it touched can still be put back. The row says how many messages are waiting to leave. | — |
| **Test the link** | Sends her a test message; her state updates when she answers. | — |
| **Change name** | The name you say in chat ("pass me Work"). | — |
| **Unlink …** | Asks first, then removes the link on both sides if she is reachable. Linking again needs a new code. | — |

A Jenny that is not answering says so at the top of her page, with what to check and **Try again now**. One that *needs relinking* (after a restore) offers **Relink**: her name and permissions stay. A linked computer has no permissions to give: it only answers.

All of these are decided on this phone, for what the *other* Jenny may do here, and apply at once. With *acts too*, what can't be undone — opening a page, downloading, a command on one of your servers, network access from code — passes the moderator first, which knows the request is hers and not yours; moving the level back to *questions only* or *nothing* stops at once anything the request was still doing that would leave the phone.

### Updates

| Control | Effect |
|---|---|
| **Check now** | Asks the update server right away, whatever `updates.enabled` says. While it runs the button reads "Checking…", and the answer comes as a line under it: no update, the new version, or that the server could not be reached. |
| **What changed** | A link to the release notes, shown only when a newer version exists. It opens outside the app. |
| **Install now** | Shown only when a newer version exists. Downloads it and hands it to Android, which asks you to confirm before replacing the app. A progress line says which phase it is in (downloading, installing, waiting for your confirmation). |

Under the buttons, a line says when the last successful check happened. When the checks keep starting but never reach the server, it says so in words, because otherwise you would never hear about a new version. The whole flow, including what to do if Android's prompt does not appear: Updates in the WebUI tour (page using/webui-tour#updates).

### Backup

In the GitHub and F-Droid build, three rows, all open: **Copy to a file** makes one encrypted file with a passphrase you choose (the row says when you last did), **Restore from a file** replaces everything with the file's contents and restarts Jenny, and **Local history** opens the list of snapshots right below it — tapping one restores it after a confirmation. Above the list, **Take a snapshot now** makes one by hand, and **Keep it for** chooses how long the history is kept (1 week / 1 month / 1 year / Forever, default **Forever**).

In the Play Store build, two blocks. The **copy on Google Drive** card: its state in one line, the last seven nights as dots, what's in it, where, and one big button that is always the gesture needed now — **Turn on the Google Drive copy**, **Make a copy now**, **Give Google permission again**, **Type the copy's password**, **Choose a password** or **Find my copy**. Turning the copy on asks for the copy's password (at least 8 characters, twice); it's needed again only on a new phone. **More options**, closed (just its name): **Copy to a file** makes one encrypted file with a passphrase you choose, **Restore from a file** replaces everything with the file's contents and restarts Jenny, **Local history** opens the list of snapshots right below it, with the same snapshot button and retention choice as above, and tapping one restores it after a confirmation, **The copy's password** changes it (the old one isn't needed), and **Turn off the Drive copy**. Full details, including the irrecoverable-passphrase warning: Backup and restore (page using/backup).

## The workshop room

**Settings → Workshop**. A list of rows in four groups — **Connections**, **Phone**, **How she thinks**, **Her folder** — each showing its state on the right. A row opens a page of the same room, and Back returns one step at a time. If `config.json` could not be read at startup and Jenny fell back to its backup copy or to the defaults, a card at the top of the room says which.

### Engine

How Jenny herself works. The model is not here: it is chosen in **Who answers**.

| Control | Choices | Default |
|---|---|---|
| **How much she keeps in mind** | The context window: 65,536, 131,072 or 262,144 tokens (the list comes from the server). The larger it is, the more of the conversation she remembers before summarising, and the more each message costs. | 131,072 |
| **How much she reasons** | Low / Medium / High — hers alone, in the chats you talk to her in (`main_reasoning_effort`). She hands the long thinking to helpers, so a low setting lets her answer sooner. | Low |
| **Steps per answer** | How many tool steps she may take before she stops and tells you how far she got (`max_tool_iterations`, 10–500). | 200 |

Each is a row of pills, saved on tap and applied to the very next message: nothing needs restarting.

The context window was 65,536 until 2.0. An install still at that value moves to 131,072 once, at the first start after the update, and the log says so; any other value you chose is left alone.

When `reasoning_effort` in `config.json` is empty, nobody's reasoning is set, and the page says that the choice has no effect until that changes.

### Helpers

The agents that work for her (see Helpers (page using/helpers)), in two parts.

**For all** — what a helper uses unless it has a choice of its own:

| Control | Choices | Default |
|---|---|---|
| **Model** | *Same as Jenny*, or one model from the provider that answers now. | Same as Jenny |
| **How much they keep in mind** | *Everything*, or a context window from the same list as Jenny's. With a limit, in a long job the oldest readings drop out of view and each step costs less. | Everything |
| **How many at once** | 1–6 (`max_concurrent_subagents`). Each one is a request in flight from the phone: more does not mean faster. | 3 |

**One by one** — a row per trade (researcher, sysadmin, notebook editor and so on), marked *own* when it has a choice of its own. Its page has **Model**, **How much it reasons** (Low / Medium / High, or *Same as all*) and **Steps per job**, which can only tighten the ceiling written in the code for that trade. **Back to "same as all"** removes its choices.

A helper's model is always from the same provider that answers now: there is one provider at a time. These choices live under `agents.defaults.helpers` in `config.json`.

### Usage

Three numbers — tokens in the last 30 days, in the last year, and ever — and a bar per day for the last 30 days, with the busiest day named. Below, the number of requests in 30 days and on how many of those days you used her. All of it is computed from data stored on the device; if nothing has been recorded yet, the page says so instead of showing zeros.

### Background activity

Everything about Jenny surviving a screen that's been off for hours.

| Control | Effect | Default |
|---|---|---|
| **Exempt from battery** | Opens Android's own "ignore battery optimizations" prompt. Once granted, the button is replaced by a confirmation line rather than disappearing. The same request appears during first-run setup and on the Telegram page, and is offered again when a system update has silently reset it. Shown only in the Android app. | Not exempt |
| **Keep the CPU awake** | The `power.keepAwake` mode, as three buttons: *Never* (best battery, scheduled work can slip by hours), *While working* (recommended: awake for a turn, a cron job or an SSH command, then released), *Always* (nothing slips, drains battery constantly, for a phone on charge). The cost of the selected mode is written under the buttons. **Takes effect at the next Jenny restart**, which the UI says under the control: the service-lifetime lock is taken once, at startup. | While working |
| **Current state** | Three yes/no lines: battery optimisation exemption, exact alarms, CPU kept awake right now. Refreshed when you come back from a system dialog. When exact alarms are not permitted, an **Allow exact alarms** button opens the system screen that grants them. | — |
| **Recorded outages** | The last few stretches of at least `power.gapWarningMin` (default 60) minutes when Jenny was not running, with duration and date. Empty is the healthy state. When the list isn't empty, a card explains that the phone's battery manager is the cause, with a link to dontkillmyapp.com for your brand and, where the phone allows it, a button that opens the manufacturer's battery screen. | Empty |

Only the wake-lock mode is editable here. The rest of the `power.*` family (wake-lock rotation, the restart watchdog, alarm-driven cron, the alarm-clock fallback, the outage threshold) is `config.json`-only; see Configuration (page reference/configuration#power). Outside the Android app the page still shows the wake-lock mode, which lives in the gateway's config, but not the battery exemption card.

### Web search

A page with the switch and two choices.

| Setting | What it does | Config key |
|---|---|---|
| The switch | Whether she may search the web and read pages. The chat sees the change from the next start of Jenny, new helpers at once. | `tools.androidWeb.enable` |
| How much of a page she reads | **Short** (6,000 characters), **Normal** (12,000, the default) or **Long** (24,000). Longer reads further into a page and costs more per page. | `tools.androidWeb.fetch.maxChars` |
| How many results she looks at | **2**, **4** or **8** (the default). It is a ceiling: a search never returns more, whatever she asks for. | `tools.androidWeb.search.maxResults` |

The two choices apply from the next search, without a restart. A value written by hand in `config.json` that is none of the three is shown as a fourth choice, and stays until you pick another. With the switch off the choices stay on screen, greyed. There is no search-engine choice: the on-device web search tool only supports Bing. The timeout is `config.json`-only.

### Home network

The addresses on your home network that she may reach — by default she refuses private addresses. **Add an address** takes one address at a time; an address that is not on a home network, or one too many, is refused with the reason. Each row has a remove button.

### SSH

The two decisions that cannot be delegated to the agent: **which machines exist**, and **which host key is the right one**.

| Control | Effect | Default |
|---|---|---|
| **SSH access** | Master switch (`tools.ssh.enable`). Off means the agent has no SSH tools at all; the list of servers stays visible and editable so you can fix things with the switch down. | **Off** |
| **Add host** → Alias | The only name the agent ever uses for this machine, and also the name of its key file. 1–32 chars, `A–Z a–z 0–9 - _`, must start alphanumeric. **Cannot be changed later**: there is no rename. | — |
| **Add host** → Host / Port / User | Address, port and login account. | port 22 |
| **Add host** → Description | Free text, shown **to the model** so it can pick between machines ("the home NAS"). Not decoration. | empty |
| **Add host** → Authentication | `ed25519 key` or `Password` (`auth`). Existing hosts stay on key. | **ed25519 key** |
| **Add host** → Password | Only shown with `Password` selected. Required: saving a password host with an empty password is refused, so you can't end up with a host that looks configured and fails on the first command. Blank when editing (the saved password is never sent back to the screen), and blank means "keep the saved one". Switching the host back to key **deletes** the stored password. | none |

Each host is one row: the alias, `user@host:port`, and two marks, a filled or empty circle with a word. The first is the credential (**key** or **password**, depending on the authentication mode) and the second is the **fingerprint**. Both have to be filled before the agent can connect.

Tapping a server opens its page:

| Control | Effect |
|---|---|
| **Generate key** / **Regenerate key** | Creates an ed25519 pair *for that alias* on the device and shows the public line to paste into `~/.ssh/authorized_keys`, with a **Copy** button. Regenerating asks for confirmation, because it revokes the access already installed on the server. Hidden on a password host, along with the public key, since there is nothing to install there. |
| **Verify fingerprint** → **Accept** | Reads the key the host presents (without authenticating), shows its SHA256 fingerprint, and pins it on acceptance. |
| **Edit** (pencil icon) | Reopens the host dialog to change host, port, user, description, or authentication mode. The alias is the one field that cannot change. Editing the address or port **clears the accepted fingerprint**; see below. |
| **Delete** (bin icon) | Removes the host **and** its private key, its public key and its accepted fingerprint. |

Five behaviours worth knowing before you use this screen:

- **No restart, in either direction.** Switching SSH *on*, or adding your first host, takes effect on the next job: the `sysadmin` subagent builds its tools from the current configuration each time one starts. Switching it *off* applies immediately, even to a subagent already working on a server: that is the emergency stop. See SSH (page using/ssh#no-restart-needed).
- **There is no trust-on-first-use.** Until you have accepted a fingerprint, every SSH call for that alias fails and tells the agent to ask you. A fingerprint reading older than 10 minutes is refused and has to be taken again.
- **Pinning is required in both authentication modes, and matters more with a password.** With a key, an unverified host gets a signature it can't reuse; with a password, it gets your password. The fingerprint dialog says so explicitly on a password host. There is no way to skip the step in either mode.
- **A changed host key is treated as an attack, not an update.** If a host presents a key different from the one you accepted, Jenny shows both fingerprints side by side and requires a second explicit confirmation to replace it.
- **Editing the address or port of an existing host clears its verified fingerprint** (and forgets the `known_hosts` line), because a verification of the old address says nothing about the new one. You have to verify again.

The private key and the `known_hosts` file live **outside** the workspace, so they are not in snapshots and not in an encrypted backup: after a restore you have to generate new keys and install them on each server again, and the page lists those servers under **Credentials to redo**. A **password** is stored in `config.json` like the Telegram token and the API keys, unencrypted at rest, inside the workspace and therefore inside backups. That's the trade: more convenient, weaker, and a dedicated key can be revoked without touching the password you log in with yourself. One field has no UI at all: the per-host `jobLogDir` (default `/tmp/jenny-jobs`), which is `config.json`-only. Full walkthrough: SSH access (page using/ssh).

### Telegram

The row shows the state (for example "paired with …", "on, not paired" or "off"). Tapping it opens the pairing page, the same widget used during onboarding: paste a BotFather token, get a 6-digit pairing code, send it to the bot from Telegram. The page also has the **Channel active** switch, **Change token** and **Unpair**, which asks first. Changes apply immediately, with no app restart. Full walkthrough: Telegram bridge (page using/telegram).

### From other devices

The row sums up the state: *off*, *on · waiting for Tailscale*, *on*, or who is connected. Tapping it opens its page. How to use it: Jenny from your other devices (page using/remote-access).

| Control | Effect | Default |
|---|---|---|
| **Reachable over Tailscale** | Opens a second listener on the phone's Tailscale addresses, port 18790, so your other Tailscale devices can open Jenny in a browser. The home Wi-Fi stays out. While it is on, Jenny also keeps Tailscale itself on. The first time you turn it on, it creates the link's key. Turning it off keeps the key. | Off |
| **Open from** | The address to open from the other device, without the key. | — |
| **Copy link** / **Show QR** | The full link, key included, copied or shown as a QR code to scan from another phone. | — |
| **Connected now** | Who is connected, since when, and how many windows each has open. | — |
| **Disconnect everyone and change the key** | After a confirmation, closes every remote connection and replaces the key: old links stop working. The phone itself is not touched. | — |

When Tailscale is down, the page says so (*Waiting for Tailscale*, *Tailscale needs you*), and on the phone it offers **Open Tailscale**. Seen from another device, the page warns that turning the switch off disconnects that window, and that only the phone can turn it back on.

### Files

Her workspace, to look at and — for a text — to correct by hand. Folders first, then files, each with its size and when it last changed; a line of crumbs at the top says where you are, and every folder above is a button that goes back to it.

A text file opens to read, with **Edit**, **Copy** and **Share**. **Edit** puts the same text in a plain field with **Cancel** and **Save**; if Jenny changed the file while you were editing, the save is refused and says so, and while a plan holds a notebook its files can't be written. A file that is not text — an image, a PDF, an archive — is handed to the app Android has for it.

Service files (hidden files, `config.json`, `cron/`, `sessions/`, `agent/` and similar) are never listed. The **⋮** on a row opens **Rename** and **Delete** — delete always asks first, cannot be undone, and for a folder says how many items it holds — and **New folder** closes the list of folders. A notebook's folder, or one that holds notebooks, offers neither: rename or delete a notebook from its own page, so its conversation follows. Copying or moving a file is something you ask Jenny for.

## What's only in config.json

Settings intentionally does not expose everything the backend supports. The following exist and work, but have no control on screen: they must be edited directly in `workspace/config.json` (see Configuration (page reference/configuration) for the full reference):

- `agents.defaults.dream.*`: whether Dream runs at a close, how many passes a place gets in a day, and the ceiling of what she keeps in hand about you
- `agents.defaults.timezone`: has a working update endpoint but no field in the UI; empty string means "use the device's timezone"
- `agents.defaults.bot_icon`: the emoji shown next to the bot's name; has a working update endpoint but no field in the UI
- `agents.defaults.tool_hint_max_length`: has a working update endpoint but no field in the UI (default 40, range 20–500)
- `agents.defaults.language`: written once by onboarding, from the phone's language at that moment
- `agents.defaults.max_tokens` (default 32000) and `agents.defaults.temperature` (unset by default: the provider's own): the ceiling of a single reply and the sampling temperature. They had fields in the old workshop; the endpoint still accepts them. On a reasoning model the thinking counts against `max_tokens`, and what is sent is never more than a quarter of the context window
- `agents.defaults.reasoning_effort` (default `medium`): the reasoning of the helpers without a choice of their own, and of Dream. Besides `low` / `medium` / `high` the endpoint accepts `none` and `minimal`; `adaptive` (Anthropic adaptive thinking) can only be written in the file
- `tools.androidWeb.*` beyond the switch and the two choices of its page: the web search's and the fetch's timeouts, and the browser's limits
- `websocket.show_reasoning`: whether the "reasoning" pill is shown/recorded at all for the WebUI channel (default true)
- `tools.*.enable` toggles for individual tools (file tools, `python_exec`, `my`, introspection, diagnostics, etc.): only web search, Location and SSH have a switch on screen
- skills: there is no list of skills on screen. To see, create, change, switch off or delete one, ask Jenny in chat
- `tools.location.telegram_ttl_s`, `tools.location.fresh_timeout_s`: see Location above
- `tools.ssh.*` beyond the on/off switch and the host list: timeouts, output and transfer caps, keepalive, and the per-host `job_log_dir`
- `security.restrict_to_workspace`, `security.ssrf_whitelist`: sandboxing and network policy
- `power.*` except `power.keep_awake`: wake-lock rotation, the restart watchdog, alarm-driven cron, the alarm-clock fallback and the outage threshold

## Cross-references

- Configuration (config.json) (page reference/configuration): full key-by-key reference for everything above and beyond the UI
- Themes and mascot (page using/themes-mascot)
- SSH access (page using/ssh)
- Telegram bridge (page using/telegram)
- Backup and restore (page using/backup)
- Location (page using/location)
- Scheduling and proactivity (page using/scheduling)
