# Changelog

What changed in each release of Jenny, written for the person holding the phone. The
version numbers follow [Semantic Versioning](https://semver.org/): from 1.0 on, a change that
breaks something you rely on gets a new major number.

Releases before 1.0 are described only on their
[GitHub release pages](https://github.com/flagdizero/jenny-android-ai-agent/releases).

## [3.1.0] — 2026-12-18

The moderator asks with buttons, not words: a stopped action shows a card with **Unlock and
redo**, and **Yes, and don't ask again for** turns it into a rule you can see and remove in
Settings. A reminder that was stopped now says so in its chat. Each GitHub build updates to its
own APK.

### Changed

- **«Yes, and don't ask again» saves a rule, like Claude Code.** On the moderator's card the
  second button names what it will allow from then on — a site, a server and command, an app
  or one of its functions — and Settings → **Always allowed** lists every rule, where it was
  made and when it was last used, with **Remove**. Rules apply to what Jenny does for you, never
  to a request from another Jenny.
- **A button unlocks what the moderator stopped, instead of answering «yes».** When the
  moderator stops an action — or does not answer — a card under Jenny's reply lists it with
  **Unlock and redo**; on Telegram the same message has the button. One press lets exactly
  those actions through once, and Jenny does them again. A typed «yes» no longer unlocks
  anything.
- **A reminder the moderator stopped tells you, with a button.** Until now a reminder that
  was stopped — say, a daily one calling a home server from code — said so only in its own
  reply, and a silent check said nothing at all, so it stopped again every day. Now a card
  «Reminder stopped», with its name and time, lands in the chat the reminder belongs to.
  **Yes, just this once** runs the reminder again right away with those actions unlocked;
  **Yes, and don't ask again for** also saves the rules, listed in Settings as made «From the
  reminder …». The button lasts a day and stays when you write something else.
- **«Don't ask again» for a site means reading from that whole server.** Like Claude Code's
  per-domain permission: the rule covers every read (`GET`) from that host and port, while
  sending (`POST`) is always looked at again. A rule tied to the path broke on APIs that put a
  session id at the start of the path, and the card came back at the next call.

### Fixed

- **A phone with the Drive build updates to the Drive build.** Each GitHub release now carries
  two APKs — `jenny-X.Y.Z.apk` (no Google code) and `jenny-X.Y.Z-play.apk` (with the copy on
  Google Drive) — and the in-app updater installs the one of the build it runs in. Before, it
  only knew one APK, so a phone with the Drive build that updated from inside the app got the
  other build and lost the Drive copy without a word. It works from the version after this one:
  a phone that is updating from 3.0.0 or earlier still receives the build without Google code.

### Removed

- **Updating straight from 2.0.0 or earlier is no longer possible.** The code that converted
  the files of 2.0.0 and earlier into the database, at the first start of 2.1.0, is gone. A
  phone on 2.0.0 or earlier is not offered 3.1.0 from inside the app: install 3.0.0 first, let
  it start once, then update. The copies the conversion left beside your data (`*.migrated`)
  are still removed 30 days after it ran.

## [3.0.0] — 2026-12-14

The Shop, apps that run a notebook, and one rule instead of many questions: what can be undone
Jenny does freely, what cannot passes a moderator first. The home is now the only interface —
the workshop is one of its rooms. It is a new major version because two things you may rely on
change: **apps made before this version show as broken** until they are rewritten in the new
format (ask Jenny), and **the confirmations are gone** (drafts to install by hand, the
Ok / Always / No for each app on the phone, the Allow notification).

### Added

- **The Shop.** Ready apps and skills — a trip, a German course with its conversation skill,
  notes — signed, checked and installed with one tap. Every piece is free. An app from the Shop
  can **run a notebook**: it knows which step you are at, what is missing, when to move on, and
  wakes Jenny at a time or when you arrive somewhere.
- **Apps can read your mail.** An app that declares it gets read-only access to the mailboxes you
  type into its screen (server and password together); neither the app nor the model ever sees
  the password, and a mailbox is tried before it is saved. Jenny keeps each app's keys in a
  keyring of its own.
- **A quick note from the watch** (Play Store build): **Jenny · Note** opens already listening,
  and what you say goes straight into the Notes app from the Shop, or into the personal chat
  if you don't have it.
- **Costumes for Jenny**, chosen from a carousel. The first is Jennilla. She wears it on the
  floating mascot too.
- **Settings → Appearance**: the theme, whether to show her at home, her size and her costume, in
  one card. In a notebook the chat button is round.
- **A private notebook** (`private: true` in its `AGENTS.md`) keeps nothing about you: what you
  say there never reaches what Jenny remembers about you, enforced by the code.
- **Watch a helper work**: the helpers' bubble has **Watch**, a drawer with her steps as they
  happen, and **Stop her** next to it.
- **One key in the message field** for Plan, Read-only, handing over to another Jenny and the
  commands; one mode at a time, said in words above the field.
- **Home screen**: a row in Settings asks Android to make Jenny the home screen. A long press on
  an app in the drawer can **hide** it, with Undo; its full name still finds it.
- **The floating mascot lets taps through** when docked, so she no longer covers another app's
  send or delete key, climbs above the keyboard, and opens with a swipe from the edge.
- **The board grows at the close again**: when a notebook's conversation goes quiet, new pages
  find their card, and a close that changed the board can be put back from «Since you last
  looked».
- **A tidy-up that took something away is a card**: what is gone in its own words, with
  «Put it back» and a before/after.
- **Jenny can read her own logs** and starts from a health report when something went wrong;
  she also has her own manual, the pages of these docs.
- **Jenny can turn a skill off and back on** when you ask.
- **The workshop's files room** can rename, delete and create folders; an open file takes the
  whole screen. The web gets a page: how much of a page she reads, how many results she looks at.
- **Helpers get their own settings**: a model per kind of helper, a context window, how many
  steps. Helpers can use your apps too.

### Changed

- **One moderator instead of drafts and confirmations.** Everything Jenny writes can be undone,
  so it is free — for Jenny, her helpers, reminders and requests from another Jenny. What cannot
  be undone (a message sent, a page typed into, a tap in another app, an SSH command, an app
  that sends something out) is first checked by a moderator that sees your words and the action.
  When it cannot decide and you are there, Jenny asks you once; with nobody there it stops.
- **Using the phone is one switch** and a list of every app, each with its own switch for
  «auto mode».
- **The workshop is a room of the home**, under Settings; the old second interface is gone.
- **Questions rise from the bottom**, in a sheet under Jenny, with larger text and buttons.
- **Apps are a new format** (data, functions, screen): an app from before shows as broken, with
  the reason, until it is rewritten.
- **Temperature is left to the provider**, and parameters a model refuses are learned from its
  answer instead of a table.
- The number of search results you set is now a ceiling, whatever the model asks for.
- Removing the provider that answers asks which one answers next, instead of leaving Jenny on a
  model that no longer exists.
- Every «Settings → …» path Jenny names is the one the home actually shows.

### Fixed

- A silent model no longer holds a turn for half an hour: after 10 minutes with nothing from it,
  the turn ends with an error and the next messages go ahead.
- A reminder that fires no longer answers a question Jenny asked and you left open (and no
  longer sets a recurring job by itself because of it).
- Rewriting one section of a page no longer deletes its subsections.
- Jenny no longer guesses the gender of you or of people you mention.
- Health, sex, money troubles and faith are not kept as facts about you unless you ask.
- Jenny's browser fills real forms (station fields, calendars), says when a site blocks it or a
  popup was blocked, and reports the real Chrome version.
- An app opened from Safari or an iPhone over Tailscale gets its data.
- With Jenny as the home screen, no Jenny card in Recents, and she no longer lists herself
  among the apps.
- The «New · while you were away» line lands above the new reply.
- The helpers' model list shows model names.

## [2.1.0] — 2026-11-30

One Jenny instead of three workers, and every turn you can take back. Jenny writes what you
tell her straight away and tidies a place when its conversation goes quiet; she can talk to
another Jenny of yours, use the other apps on the phone when you let her, and find the exact
words of past chats. If you used `/goal` or `HEARTBEAT.md`, read "Removed" and "Fixed": the
first start after the update tells you what changed.

### Added

- **A notebook that wrote while you were away says so.** When a reminder answers in a
  notebook's chat, a pill above the message field says which notebook wrote and when, the
  Notebooks page shows a dot and the notebook's cover a badge. Opening the chat, from the pill,
  the notification or the cover, shows a "New · while you were away" line above the answers.
- **Every turn can be taken back.** A reply that changed something says so under it — "Done:
  1 file, 1 reminder" — and a tap lists what changed, with **Back to before this turn**. Files go
  back as they were, the reminders the turn created go away, and an Undo puts it all back.
  What cannot be undone (a message sent, a search) is marked. Turns stay undoable for 14 days.
- **Other Jennys.** Two Jennys of yours (a work phone and a personal one) pair once with a code
  or a QR, then talk directly over Tailscale: ask the other one a question, ask her to do
  something (allowed per Jenny: off, ask first, or free), or pass the chat to her and talk to
  her from here until you say `/torna`. What she touched comes back as a list, with Undo.
- **Jenny can use the other apps on your phone**: open them, tap, type, scroll. She asks once per
  app and per turn (Ok, Always, No); a tap that could cost money always asks, and a password
  field is always refused. A pill shows while she works, with Stop, and your touch pauses her.
- **"What she remembers about you"**, a room in Settings with what Jenny keeps about you: correct a
  sentence, remove it, pin it so it stays, put back one she let go. When you name something
  she let go of, she finds its exact wording again in the archive.
- **Reminders and Backup rooms in Settings**, and **Who answers** can add a provider, after
  a test question that checks the key works. The first setup checks the key the same way.
- **A page Jenny names in a reply is a link.** `[[Page title]]` opens the page — in the reader in
  a notebook, from the memory room in the personal chat — and Back returns to the chat.
- **An empty board shows the pages the notebook already has**, with a tap to read each one and
  an example that asks Jenny for a board made from them.
- **An app keeps its photos**: Jenny saves an image into the app and its screen shows it.
- **The watch, a first step** (Play Store build): ask Jenny from the watch face and read the answer
  there.
- **Jenny can find the exact words of past chats.** When something isn't in her memory or her
  notes — a name you gave something three weeks ago, a number, a link — she searches your
  earlier conversations and says where it came from. From the personal chat she searches
  every chat; from a notebook's chat, only that notebook's.
- **Notebook flows.** A notebook can follow a row of phases that the app walks one at a
  time — for a trip: planning, itinerary, bookings, the days before, each day on the road,
  the way back. In each phase Jenny asks you what is missing, keeps it in forms and lists you
  can read on the board, and does the phase's tasks at their time or when you arrive
  somewhere — anywhere along a boulevard, anywhere inside a park or an airport, not only
  near the one point a map gives for it. The flow's sheet shows where the map put every
  place, and a tap says *I'm here* or brings *It's not there* to Jenny. The app checks what gets written and moves on when a phase is done; you confirm
  an itinerary with a button, move by hand, and undo a change of phase. The app also does the
  sums — a total, a share per person, what is left of a budget — keeps what you put off
  (*we'll see later*) in a list Jenny comes back to, and lets a phase ask nothing before its
  date. One ready flow,
  Trip, comes with Jenny in Italian and English, and you can build your own from the phone,
  picking every reference from a list that offers only what fits.
- **A step-by-step plan in the personal chat too**, for a job that spans several notebooks and
  apps. Messages you send while a step runs wait for that step's turn and get their own answer
  right after it.
- **Jenny prepares what comes next by herself.** When a job wakes her — a morning check, an
  arrival at a place — she can now set other jobs: the alert for the afternoon train, a check
  on a flight every fifteen minutes. Before, she could only tell you and stay silent until the
  next job you had asked for. What she sets on her own is marked "by Jenny" in the lists.
- **A recurring job can have an end**: "check the flight every 15 minutes until 10:35", "every
  hour until Friday". After its end it goes away by itself.
- **A notice when Jenny wakes up too often.** With 50 or more wake-ups in 24 hours, a pill
  above the message field says how many; tapping it shows which jobs wake her most, with a
  pause button next to each. Only jobs still on count: once you remove or pause them, the pill
  goes away. It is a notice, not a limit: nothing is stopped for you.

### Changed

- **One Jenny instead of three workers.** The gardener, the board pass and the timed Dream are
  gone, and with them the envelope of suggestions on the board. Jenny writes what you tell her
  straight away, where it belongs, and says where; she tidies a place when its conversation goes
  quiet, silently unless she needs you, and keeps the old text of every page she changed for 30
  days. Her old notes (`MEMORY.md`) become pages, in the memory room. The first time after the
  update she tells you, once, what changed.
- **An app's screen talks only to Jenny.** An app that loaded pictures or pages straight from the
  web shows them empty now: ask Jenny to save them into the app, and they stay on the phone. Data
  from outside still arrives through the app's actions.
- **In a notebook the field says "Write in the notebook"**, which fits on one line next to the
  key for another Jenny; a long name or translation ends with an ellipsis instead of wrapping.
- **Jenny keeps her state in a database on the phone**: reminders and automations,
  conversations, helpers, drafts, token counts and plans. Chats reopen several times faster.
  The first start after the update moves the old files over (they are kept aside for 30
  days), and about a minute later tidies the stored conversations; the phone stays usable
  meanwhile.
- **Backups bring the state back too.** A restore from the local history, from Drive or from
  a `.jbk` file returns reminders, helpers and conversations as they were at that moment.
  Snapshots no longer carry the folders kept aside by the update, so they are smaller.
- **Plans no longer photograph the notebook.** Undoing a plan, a step or a helper uses the
  list of what each one changed: a plan starts sooner and takes far less space.
- **Every message costs less.** Your apps' actions reach Jenny through one tool instead of one
  per action, so installing another app no longer adds to every message. The list of tools no
  longer changes between one message and the next in the same chat, so starting a plan,
  writing from the floating mascot or answering from Telegram no longer makes the provider
  read the whole conversation again at full price.

### Removed

- The search engine setting: it could only be Bing.
- `/goal` and the long-running goal behind it. Jenny could start one on her own and then keep
  going turn after turn with nothing on screen to say so, and the only way to stop it was
  typing `/stop`. Long work now goes through the two ways you can see: a step-by-step plan in a
  notebook, and helpers, each with its bubble and its Stop. A `/goal` typed now reaches Jenny
  as an ordinary message. On a phone that had it, the old `long-goal` skill is removed at the
  first start, unless you had changed it.

### Fixed

- A reminder for a whole notebook that has no card on its board yet — a notebook you just
  created — rings in its chat. It failed every time, saying the notebook was gone.
- Remote access over Tailscale no longer switches itself off when it is turned on while Jenny
  is starting.
- A turn that only created a reminder can be taken back too; the button was missing.
- On first setup (Play Store build) the mini Jenny no longer covers "Restore from backup", and
  the step title no longer shows a white box around it.
- **A busy provider gets more time.** When the model's server answers that it is overloaded, Jenny
  now waits longer between her three tries — 4, 8 and 16 seconds, never less than what the server
  asks — instead of giving up within a few seconds. If it still fails, she says the trouble is on
  the provider's side, not that you sent too many requests.
- **Reminders follow you when you change timezone.** Jenny read the phone's timezone only when the app
  started, and a recurring reminder kept the one it was created in: after a flight, "every day at 7"
  still rang at 7 at home. Now every reminder keeps its clock time wherever the phone is, from the
  moment Android switches timezone — one-time reminders set weeks before included.
- Asked to change what a helper just finished (a title for the poem it wrote), Jenny sends
  the change back to that same helper, which still has its work at hand, instead of starting a
  new one.
- After restoring a backup from a file, the copy of that file the app had made (as big as the
  backup) is removed; it used to stay on the phone for good.
- An app action that switches something on (watering the plants, a light) no longer runs
  while a plan is being prepared or while writing is turned off.
- Undoing a plan's rollback that was interrupted by a restart puts back every file; one could
  be lost.
- A notebook's name can no longer point outside the notebooks folder.
- Deleting an app does the same thing from the App page and from the chat.
- "Copy link" says so when it fails.
- Restores from a file, the local history and Drive no longer overlap: they wait for each
  other.
- The page Jenny searches the web with refuses addresses on your private network, like the
  browser already did.
- After undoing a helper with one file, the chat says "1 file put back as it was", not
  "1 files put back as they were"; the same for the file it left alone.
- A one-time reminder that could not ring — the provider failed, or Jenny was not set up
  yet when its time came — is no longer dropped: it is retried every five minutes for up to
  a day past its time, and only then given up, with an error in the log.
- Notebook reminders written before 2.0.0's successor (`board/reminders.json`) are moved
  into the scheduler on the first pass of the notebook clock, so the open ones keep
  ringing; the file is kept beside them as `reminders.json.migrated`.
- The periodic checks written in `HEARTBEAT.md` no longer stop in silence: the first time
  a scheduled job runs after the update, Jenny tells you in chat which of them no longer
  run and asks which ones you want back as recurring checks, and how often. The file is
  kept as `HEARTBEAT.md.retired`.
- A paused reminder is shown as paused on its post-it and in the care calendar, and no
  longer lights a card up as "coming up".
- Reminders written from the board (the notebook editor, the board pass) carry the turn's
  taint like the ones written with the `cron` tool; moving a reminder to another card
  keeps who wrote it.
- The workshop's job list tells a one-time job from its schedule, so one-time jobs from
  an older store no longer show a "next time".

## [2.0.0] — 2026-10-30

Four weeks and about 300 changes since 1.0. A notebook becomes a board you arrange, a big job
in a notebook can run as a plan you approve step by step, and Jenny hands the heavy work to
helpers you can stop and undo. Some things you may rely on changed or went away: they are
listed at the end, and they are why this is 2.0.

### Highlights

- **Every notebook has a board.** A wall that scrolls, grows and zooms with two fingers, with
  a card for each subject. A card opens a drawer with its pages, its apps, its reminders and
  its automations. Notes hang beside a card as a deck of lilac post-its, photos as a deck of
  polaroids that Jenny can see. Reminders for the whole notebook are a free yellow sticky
  note, automations a mint label. The board is yours: Jenny proposes, you move.
- **Plans.** The Plan button in a notebook's chat starts a planning: Jenny reads the
  notebook, asks what she needs, and proposes a list of steps, with what the web will have
  to fill in. Nothing moves until you approve it. Then the steps run one at a time, the
  notebook is photographed before it starts, and you can pause, stop, or put it back as it
  was before the plan. A plan ends with a check and a list of what it could not find.
- **Helpers you can stop and undo.** Jenny's helpers show up in the chat as her mini-mes.
  From a helper's card you can stop it, and put back every file it changed that nobody has
  touched since. A helper interrupted by a restart, by the app being closed or by the
  provider offers to continue from where it was.
- **Jenny from your other devices.** A switch in the workshop (Hands → From other devices)
  lets the Mac or a second phone talk to Jenny over Tailscale while the phone stays in a
  drawer. The phone keeps up with what you write there, and does not ring for it.
- **Jenny reads the screen.** With her accessibility service on (Android 14+), a tap on the
  floating mascot gives her one read-only look at the app underneath, text and picture.
  Apps that block screenshots (banking, password managers, incognito windows) are left out
  entirely. The reading stays in memory for ten minutes, and only a picture she asks for
  is saved among your files.

### Home and chat

- **Jenny is the door to the chat.** Wherever the chat is not on screen, tapping the mascot
  brings the real chat up full screen over what you are looking at, with the page still
  visible beneath, blurred; tap her again or press Back to close it. She can see that page,
  so she can explain a menu, a setting or a mini-app you have in front of you. On the chat
  page and the Console a tap makes her wave. This replaces the one-turn minichat in both
  shells.
- **The field you write in is made of glass**, in every theme and each in its theme's style:
  over a page you see its colours through it. Only your own messages have bubbles; Jenny's
  replies run on the page, with the room they need. In Kyoto your messages now have rounded
  corners like the other themes.
- **A notebook always opens on its board**, from the Notebooks page and from a notebook
  pinned as a page. Its chat is behind Jenny; the Chat | Board switch is gone.
- **A new notebook opens on its chat, and Jenny speaks first**: a short greeting about what
  the notebook is for, ending with a question to get you started. Creating one asks only
  its name and what it is about.
- **A notebook's notification opens that notebook**, on its board with its chat on top,
  instead of the personal chat. Each notebook has its own notification, titled with its
  name, and opening one no longer clears the personal chat's alerts you have not read.
- A **pink dot** on Jenny says a reply arrived while her chat was closed.
- Every message shows when it was sent. Whoever is working shows up as a line in the
  thread, one at a time, and a helper's report reads as one reply, also after a reload.
- Jenny squashes, stretches, walks and waves with her real frames, in the app, in the
  onboarding and floating over other apps.
- The house keeps your place: reading point, drafts, open drawers and doors survive leaving
  the app and a WebView that starts over. An open page reloads itself after an update.
- Alerts ring unless you are reading the chat. A reminder made in the chat rings with Jenny
  in front.
- No blue flash on tap anywhere; every button answers the touch itself. Deletes are red,
  and sheets that are too long scroll.
- The Notebooks page is a bento of covers in your theme's colours, its big tile the
  thickest notebook. The App page is a grid of icons.

### Notebooks

- **A notebook's context is its board**, on every turn. A new notebook is born with two
  questions and an empty board; a research notebook with a journal gets a board proposed.
- **Reminders and automations belong to a card or to the whole notebook**, and Jenny
  chooses which. An automation's rhythm is said in words. A renamed notebook takes its
  scheduled jobs along, and closed reminders become history.
- **The notebook editor.** Changes to a notebook's pages are made by a dedicated helper;
  the gardener only tends it. A notebook keeps every summary of what it archived, and its
  id survives any write.
- The personal chat keeps a diary of what happened in the notebooks, knows what is still
  waiting, and can offer to move a conversation into a notebook.
- When a notebook is not enough, Jenny searches the web, and writes pages for the reader
  with their sources.

### Apps

- **An app exists as soon as it works.** There is no trial and no Keep / Discard: Jenny
  checks the files and runs the app once, and only then replaces the live one.
- **Apps are built by a helper**, and a follow-up goes back to the helper that knows the
  app. An ambiguous request is asked about first.
- **Strips.** An app shows a summary of a few blocks (chips, a progress bar, a list, a
  table, its latest photos) in four sizes, on the board and in the drawer. An offline
  sensor turns its strip red.
- Jenny builds apps from a notebook too, and an app can sign in through a skill.
- A long press on an Android app opens its sheet again.

### Memory and the agent

- **Nothing is deleted from the history any more.** What goes past the cap moves to a
  monthly archive, and `recall` and `recall_history` search it by word, in pages, saying
  what was later corrected or retracted.
- **The conversation is compacted before it outgrows the window**, and a long task
  compacts itself instead of running out of context.
- Jenny speaks to you in your language, slash commands included, and when asked to
  remember or forget something she says when it will happen.
- **Jenny has her own reasoning setting, low by default.** She delegates the thinking to
  helpers, so she answers sooner; the helpers keep the general setting. Change it in the
  workshop's Parameters panel.
- Every helper has its own browser; web pages that need one are read through it, and
  search and fetch give up sooner on a dead engine.
- Claude 4.7 and later get adaptive thinking; Anthropic and DeepSeek requests reuse the
  provider's cache better. OpenCode Go picks the right endpoint for each model by itself.

### Security

- **Content Jenny did not write is tracked.** A helper that reads the web, and whatever it
  writes, is untrusted; what Jenny starts with an untrusted result in view is born
  untrusted. An untrusted helper sends data only to the sites its task names, and its
  changes to files Jenny loads every turn wait as drafts for you to install with one tap.
- Helpers never touch `config.json`, and `python_exec` sockets obey the SSRF policy.
- **Android's own cloud backup takes nothing from Jenny.** It could have taken
  `config.json`, provider keys included; the phone-to-phone transfer at setup still works.

### Backup and builds

- Local history restores right from the home's Backup page.
- **Two builds from the same code.** The GitHub APK (`foss`) contains no Google library.
  The Play Store build adds an encrypted copy on Google Drive.

### Changed in ways you may notice

- **The minichat is gone**, in both shells: the mascot opens the real chat instead.
- **The mascot cannot be hidden.** The setting that switched her off is gone.
- **A notebook has no Chat | Board switch.** It opens on its board, its chat behind Jenny.
- **Apps have no trial.** `apps.keep` and `apps.discard` are gone; an app left on trial by
  1.0 is promoted at the first start.
- **Micro apps became apps.** Every notebook micro app is moved into a general app at the
  first start, and the drawer's micro app section is gone.
- **The WebSocket accepts only typed envelopes.** A plain-text frame, or one with only
  `content`, `text` or `message`, now gets `{"event": "error", "reason": "untyped_frame"}`.
  Send `{"type": "message", "content": "..."}` instead: see
  [WebSocket](docs/reference/websocket.md).
- **The context window defaults to 128K.** An install still at the old 65,536 moves to
  131,072 once, with a warning. A model with a smaller window is still handled.
- **Web search waits 15 seconds, not 30.** An install still at 30 moves to 15.
- **Android's cloud backup is empty for Jenny.** If you counted on it, use Jenny's own
  backup instead.

## [1.0.0] — 2026-10-02

The first stable release. Over 800 changes since 0.11.0. The biggest one is a new home
screen built around the conversation, and the old interface becomes the workshop behind it.

### Highlights

- **A new home.** Jenny opens on a home of swipeable pages: Apps, Jenny (the chat),
  Notebooks and Settings. A row of page names at the top replaces the drawer button and the
  dots. You can pin a Jenny App or a notebook as a page of its own, from where it lives.
- **The workshop.** The previous interface lives on behind Settings, regrouped into four
  drawers: Console, Brain, Hands and Memory.
- **Jenny outside the app.** She can float above other apps and you can talk to her there,
  in a short conversation with rendered Markdown. You can also reply to her straight from the
  notification shade, and the shade shows the exchange as one conversation.
- **Notebooks in the home.** A notebook opens on its own chat, its pages and its map. From
  the reader you can edit a page and report a passage, and the report lands in that
  notebook's chat.

### Home and chat

- Chat text can be selected and copied, and a Copy button sits under every reply.
- Formulas and diagrams render in both shells.
- Older history loads page by page in both shells, and a reply that is streaming stays
  below the history that loads above it.
- A message the gateway refuses comes back to the composer, with the reason in your
  language, instead of disappearing.
- Videos are recognised as videos before they are sent.
- The minichat opens wherever the chat is not on screen, in both shells.
- The status bar and the working line wear Jenny's flower, and the working line stays lit
  through tool runs and subagent waits.
- Jenny's mood comes from the emoji in her reply. The model is not asked for it.
- The assistant carries the name you gave her. The app itself stays Jenny.

### Themes and look

- Synthwave '84 is now near-black and the default theme. Its own bubble is solid pink with
  white text.
- The loading screen and the system splash wear the last theme you chose.
- The theme is picked on Settings, where you can see it.

### Notebooks and wiki

- Creating a notebook asks for its name and then for one line on what it is about. A wrong
  name keeps the dialog open and says the rule first.
- A notebook can be renamed or deleted from its sheet. Both are refused while Jenny is
  still working in it, and the refusal says so in your language.
- The map keeps a dot where you drag it, follows a notebook's rename and leaves with its
  deletion.
- The audit format drops its severity field, in the skill too.

### Workshop

- **Brain** holds the providers as brands with their models. One tap on a model makes it
  answer.
- **Hands** shows what Jenny does for you: skills, scheduled jobs, Telegram and SSH. A
  scheduled job of yours can be paused, resumed or removed from there.
- **Memory** holds the file manager. Delete, rename and copy run as WebSocket commands and
  never overwrite.
- The first-run wizard is now a page of its own.

### Providers and models

- OpenCode Go is supported.
- A provider's base URL is checked before it is saved.
- A provider key or a Telegram token saved from Settings takes effect at once, without a
  restart.
- Streams are more robust:
  - a dropped keep-alive or a reset connection is retried;
  - an interrupted or error-ending stream is reported as an error, not as a complete reply;
  - a retry does not repeat the thinking and tool output already shown;
  - the wait announced by a provider's Retry-After is capped and shown to you.
- The configured temperature reaches the models that accept it. The Anthropic thinking
  budget fits inside the configured max tokens.

### Memory, Dream and the agent

- Dream reads every diary entry whole, keeps up when the chat and a notebook take turns,
  and no longer loses the conversation when a consolidation call fails.
- After `/stop` or a crash the history keeps the whole turn.
- Rules you give Jenny survive the night. Dream no longer erases them or counts them
  against its budget.
- Each conversation has its own `python_exec` globals, and waiting on a `python_exec`
  session no longer freezes the gateway.
- Subagent and consolidation calls count in the token usage.

### Telegram, SSH and the browser

- Attachments sent on Telegram reach Jenny.
- Telegram pairs only from a private chat, and after pairing it listens only to that
  person. Unpairing asks first.
- SSH works with ECDSA and large RSA host keys. Downloads stop at the byte limit and never
  overwrite a partial file.
- The agent's browser blocks the same private and local addresses as the Python network
  guard, including WebSocket, WebRTC and service-worker traffic.

### Backup, updates and settings

- A large backup exports without the 10-second cut and without holding the whole file in
  memory.
- Back closes the backup passphrase dialog instead of the screen beneath it.
- Updates says you have the latest version only after a check that actually worked.
- `config.json` is private from the moment it exists. A value this version does not know
  costs only its own field, and a settings save resolves `${VAR}` references like a start
  does.
- Onboarding sends the first API key over the WebSocket, never in a URL.

### Accessibility

- Every word in every theme reaches a contrast of 4.5:1, and keyboard focus shows in every
  theme.
- Buttons have real accessible names, and small close buttons answer on 24 px or more.
- The workshop dock can be reached from a physical keyboard.

### Changed in ways you may notice

- **The WebUI follows the phone's language.** An old saved language choice is no longer
  remembered.
- **Built-in skills cannot be switched off.** Skills now say whether they ship with the
  app.
- **Cron expressions are evaluated by Jenny itself.** The `croniter` dependency is gone. An
  expression that would never fire is refused when the job is added, and an interval of zero
  or less is refused too.
- **The all-notebooks graph is gone.** The `/api/graph` route now needs a notebook name.
- **Skills can no longer be deleted over HTTP.**
- **Saved home pages and preferences are migrated.** The interface's vocabulary was renamed
  to English, and saved pages, theme ids, mascot keys and workshop drawers carry over
  automatically.
