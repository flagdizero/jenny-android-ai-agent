---
title: Privacy
source: docs/internals/privacy.md
---

# Privacy

There is no Jenny backend and no telemetry: what Jenny sends off the device is either a direct, traceable consequence of something you asked it to do, going to a service you configured, or the one daily update check against GitHub Releases, which carries nothing about you and has its own switch.

## No telemetry, no Jenny-operated backend

Jenny does not phone home in the telemetry sense (the daily update check, covered below, only asks GitHub for a public file). There is no analytics SDK, no crash reporter, and no Jenny-operated server anywhere in the stack — the codebase has been checked for common telemetry/crash-reporting libraries (Firebase, Crashlytics, Sentry, generic "analytics" SDKs) and none are present. The one thing in the code that uses the word "telemetry" internally is the token-usage counter, and that counter is purely local bookkeeping (visible under **Settings → Workshop → Usage**): it is never transmitted anywhere.

The WebUI itself is served entirely from `127.0.0.1` — no page, font, or script it loads comes from the internet.

## The ten data recipients

Data only leaves the phone through one of these ten paths, each gated by a condition you control. The `foss` build has nine: the Google Drive copy exists only in the `play` build — the Play Store app and `jenny-X.Y.Z-play.apk` on GitHub Releases — and the `foss` build contains no code for it (see the two builds (page start/install#two-builds-from-the-same-code)).

| Recipient | What it receives | Condition |
|---|---|---|
| **Your configured LLM provider** | Chat messages, session history, tool results, and the content of any file the agent reads from the workspace. **Also your device's last-known location, on every single turn**, if location sharing is on and the Android permission is granted — not only when you explicitly ask "where am I". | Always, for any turn — this is the provider you added in onboarding/Settings. Location is additionally gated by `tools.location.enable` (default `true`) **and** the Android location permission. |
| **Bing** | Your `web_search` queries. | Only when the agent actually calls `web_search` (`tools.androidWeb.enable`, default `true`; it is the only switch, and also gates `web_fetch` and the `browser_*` tools). The search engine is currently fixed to Bing — there's no picker. |
| **Sites visited by `web_fetch` / `browser_open` / `download_file`** | Whatever a normal browser visit to that site would reveal: for `web_fetch` and `browser_open` the site sees the request coming from a real, hidden Android WebView, with the phone's own IP address, user-agent, and WebView cookies — not an anonymized fetch. `download_file` makes a direct HTTP request from the gateway instead, with the phone's IP address and a browser user-agent, and none of the WebView's cookies. | Only when the agent calls `web_fetch`, `browser_open` or `download_file` on a URL. |
| **`api.telegram.org`** | Messages, if you've paired a Telegram bot: your conversation transits Telegram's servers under Telegram's terms, not Jenny's. | Only if `telegram.enabled` is `true` (default `false` — off until you explicitly connect a bot). |
| **GitHub Releases** (`github.com`) | A plain `GET` of the release's `latest.json`, to find out whether a newer version exists. No identifier, no version, no query string: GitHub sees an IP address and a timestamp, like any HTTP server. Nothing about you or your data is in it. | Every 24 hours by default (`updates.enabled`, default `true`; `updates.checkIntervalH`, default `24`). `updates.enabled: false` stops the periodic check; the **Check now** button in Settings still makes one request when you press it. |
| **The Shop** (`flagdizero.github.io`, GitHub Pages) | A plain `GET` of the signed shop index, then of the covers, and of the pieces you take or update. No identifier and nothing about you: GitHub sees an IP address and a timestamp, like any HTTP server. | Only when you open the Shop, take or update a piece, and once a day if you took at least one (`shop.enabled`, default `true`; off means no request of any kind). |
| **Your Google Drive** | An encrypted copy of the whole workspace — everything listed under "What stays local" below, `config.json` included — in a "Jenny" folder Jenny creates. Google sees encrypted packs, their sizes and when they were written. It opens only with a password you choose, which is never stored — not on the phone, not in Drive: Google holds the copy, not a way to read it. | `play` build only. Only after you tap **Turn on the Drive copy** in **Settings → Backup** (`extensions.drive.provider`, default off); then once a day on Wi-Fi, and over mobile data only if you switch on **On mobile data too** (`extensions.drive.mobileData`, default off; never roaming, never with Data Saver, never the first copy). See Backup and restore (page using/backup#copy-on-google-drive). |
| **OpenStreetMap** (`tile.openstreetmap.org`, `nominatim.openstreetmap.org`) | From the tile server, the map tiles of a place card in the chat: the area of the map (zoom and tile numbers), the phone's IP address and a user-agent naming Jenny and its version. Not who is looking, and not your location as such — though a card for where you are shows that area. The WebView never talks to it: the gateway fetches the tiles and keeps them for seven days. From the search service (Nominatim), the shape of a big place an app running a notebook will wait for you at — the outline of a park or an airport, the line of a boulevard: the request carries the name of the place as the app gave it and the area around the point the phone's map gave for it. Never your position: it is asked when the place is put on the map, not when you get there, and the shape is then kept in the notebook. | Tiles: only when a place card is shown in the chat (from `get_location` or `find_place`) and its tiles are not already cached. Shapes: only for a place without a street or a street without a number that an app running a notebook (page using/flows) waits for you at, once per place. |
| **The SSH hosts you registered** | The commands the agent runs on that machine, and — through `ssh_transfer` — the content of any workspace file it uploads there. Files fetched with `ssh_transfer` travel the other way, from the server into the workspace. | Only if `tools.ssh.enable` is `true` (default `false`), only for an alias a person registered in **Settings → Workshop → SSH servers** whose host key you accepted by hand, and only through a `sysadmin` subagent. The agent can never name an address, only one of your aliases. |
| **Your other Jenny**, on another of your phones, over Tailscale | The questions and requests this Jenny sends her, and the answers this Jenny gives her: text written by the model from whatever it looked at (chats, notebooks, diary, reminders), the list of what a request changed here, and files, if you allowed them. Directly phone to phone, encrypted by Tailscale; nothing passes through a Jenny server or Tailscale's. | Only after you linked the two phones in **Settings → Other Jennys** (`peers.enabled`, default `false`). Answers go out only while that Jenny may ask (`canAsk`, default on once linked); files only with `sendFiles` (default off). See Your other Jenny (page using/other-jennys). |

One more, smaller case: if your configured provider is OpenRouter, Jenny adds fixed attribution headers to every request (`HTTP-Referer` pointing at Jenny's GitHub repo, `X-OpenRouter-Title: Jenny`, `X-OpenRouter-Categories: android-agent,personal-agent`) so OpenRouter can attribute traffic to the app. This doesn't add a new recipient — OpenRouter is already your chosen LLM provider — but it does add identifying metadata to that traffic.

## What stays local

Everything else lives in the app's private storage (`<filesDir>/workspace` and nearby), inaccessible to other apps and never transmitted:

- `config.json` — including provider API keys, stored in plaintext (see the caveat below).
- Chat history and consolidated long-term memory (`memory/history.jsonl`, `USER.md`, Jenny's own pages in `memory/wiki/`).
- Uploaded attachments (`workspace/uploads/`) and agent downloads (`downloads/` under the turn's root: `workspace/downloads/`, or `<project>/downloads/` inside a notebook).
- Media (images, previews).
- Workspace snapshots (the local "time machine" backups — see Backup and restore (page using/backup)).
- Token usage counts.

**Wiki content is not on this list, and used to be.** Every chat's system prompt carries the name and one-line scope of every wiki under `workspace/wikis/` (the `summary:` of each `AGENTS.md`), so those names and lines go to your LLM provider on every turn. Page content does not, unless the agent opens a page during a turn — which was always possible under the workspace-to-provider chain below. Versions before 0.10.0 also compiled a directory of the entities in your wikis with a periodic job (Atlas), sending the page inventory to the provider to do it; that job no longer exists, and no derived copy of wiki content is kept in `memory/`.

**A notebook (page using/projects) sends more, and it sends it every turn.** Inside a notebook conversation, that notebook's board (one line per card, up to 2,000 characters) — or, without a board, an index of its page titles (up to 2,000 characters) — and the notes of the last days are part of the system prompt on every message, and a message that names a card adds that card's drawer. Pages are no longer injected, but Jenny opens the ones a question touches, and what a tool reads is sent like any tool result — so page content goes to your provider whether or not the current question touches it. Two further things are worth knowing: what you say in a notebook is kept as a note in a journal file *inside* that folder before Jenny answers, so the sentence is written to disk as well as sent; and when a conversation goes quiet, a Dream (page using/memory#dream-putting-a-place-in-order) pass sends to the provider, with no message from you, what you said there since the last pass, the notes waiting at the bottom of pages, and the pages it then opens to rewrite — for the main chat and for each notebook you used. It is one model conversation per place, and `agents.defaults.dream.enabled: false` turns it off. A notebook's reminder is a scheduled job: when it is due it runs as a turn in that notebook's chat, so it sends what any turn there sends. The notebook clock itself, every quarter of an hour, sends nothing to the provider. A notebook also sends the list of your other notebooks — name and one-line scope — like the main chat does.

## Android's own backup

The manifest keeps `android:allowBackup="true"`, but with exclusion rules (`res/xml/data_extraction_rules.xml`, and `backup_rules.xml` for Android 11 and older): Google's automatic **cloud** backup takes nothing from Jenny. Before those rules it was eligible to take everything, `config.json` with plaintext API keys included — in practice it failed, because Jenny's private storage is far above the 25 MB quota, but that was luck, not design. The copy that does go to the cloud is Jenny's own, encrypted, and off until you turn it on (see the table above).

The **phone-to-phone transfer** Android offers when you set up a new phone (cable or Wi-Fi) is allowed and carries everything except caches — API keys included. It goes from one of your phones to another, never through a server.

## The workspace-to-provider chain

It's worth stating this relationship plainly, because it's easy to underestimate: **any file placed inside the workspace is readable by the agent, and anything the agent reads can end up in the context sent to your LLM provider.** There's no separate "private files" area inside the workspace — the workspace boundary (see Security model (page internals/security-model)) controls what the agent can reach on disk, not what it's willing to send upstream once it has read something. If you drop a sensitive document into `workspace/`, expect that its content can travel to whichever provider you've configured, the moment the agent has a reason to read it.

## How to shrink the surface

None of the ten recipients above are mandatory except your LLM provider (Jenny can't function without one). To reduce what leaves the device:

- **Leave the Drive copy off** (`play` build) if you'd rather your Google account didn't hold even an encrypted copy — or install the `foss` build (`jenny-X.Y.Z.apk`), which has no Google library at all. The `.jbk` export with a passphrase is the alternative.
- **Turn off update checks** (`updates.enabled: false`) if you don't want the daily request to GitHub; you can still look for a new version by hand with **Check now**.
- **Turn off location sharing** (**Settings → Jenny → Share my location**) if you don't want your last-known location included in every turn sent to the provider.
- **Leave SSH off** unless you actually want Jenny reaching a server — it is off by default, and every registered host is a machine that receives commands and can receive workspace files.
- **On a phone you link to another Jenny, decide what it gives out.** Questions are answered by default once linked; turn off **Can ask me questions** for that Jenny if it should only ask, never answer. Files stay off unless you turn them on.
- **Don't enable Telegram** unless you actually want a second channel — it's off by default, and enabling it means your conversation also flows through Telegram's servers.
- **Pick your LLM provider deliberately.** Since messages, history, and file contents all go to whichever provider you configure, your provider's own privacy policy and data-retention practice matters as much as anything Jenny does.
- Avoid putting anything you wouldn't want reaching your LLM provider inside `workspace/`, given the chain described above.

## Related pages

- Security model (page internals/security-model) — the containment layers and the honest can/cannot lists.
- Location (page using/location) — the location toggle and Android permission.
- Telegram bridge (page using/telegram) — what Telegram adds and when it's active.
- SSH access (page using/ssh) — registering a host, and what the agent can send to it.
- Your other Jenny (page using/other-jennys) — linking two of your phones, and what each one gives the other.
- Configuration reference (page reference/configuration) — `tools.location`, `telegram.enabled`, and related keys.
