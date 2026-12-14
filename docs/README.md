# Jenny documentation

Jenny is a local-first AI agent that runs as an Android APK. These docs are written in English; the app's own UI is bilingual (Italian/English) and switches with your device language.

## Using Jenny

Start here if you just want to install and use the app.

### Start here

| Page | Description |
|---|---|
| [Introduction](start/introduction.md) | What Jenny is — a local Android agent, BYOK, one conversation thread, persistent memory, proactivity — and the prerequisites before you install it. |
| [Install the APK](start/install.md) | Downloading and verifying the signed APK from GitHub Releases (or building it from source instead), the permissions it asks for, and what it means that it also registers as a HOME launcher. |
| [First run](start/first-run.md) | What happens on first boot, what gets created on disk, and the 4-step onboarding wizard that connects your provider. |
| [Set it as your launcher](start/launcher-setup.md) | Setting Jenny as your Android home screen (or undoing it), and the honest take on using it as a daily launcher. |
| [Is Jenny for you?](start/is-jenny-for-you.md) | Who this project is built for, and who it probably isn't. |

### Using Jenny

| Page | Description |
|---|---|
| [Tour of the WebUI](using/webui-tour.md) | The home's swipeable pages (Apps, Jenny, Notebooks, Settings), the rooms of Settings — the workshop among them — and Android back-button behavior. |
| [Chat basics](using/chat.md) | Sending messages, streaming replies, tool call pills, the reasoning block, and the changed-files pill. |
| [Files and attachments](using/attachments.md) | Sending images, files, and camera captures from chat; the exact size limits and what the model actually gets to see. |
| [Memory and Dream](using/memory.md) | How Jenny remembers: notes written in the turn, Dream that writes them into pages when a conversation goes quiet, what she keeps in hand about you — and how the list of your wikis reaches every prompt. |
| [Notebooks](using/projects.md) | Notebook conversations: a chat bound to one folder that remembers by writing pages, and passes only facts about you on to Jenny's personal memory — opening one, the read-only mode, capture, and what Jenny sees on every turn. |
| [Notebook board](using/board.md) | The board a notebook opens on: a card per subject, drawers written from the wiki, corrections, your own sections, and reminders — scheduler jobs that ring in the notebook's chat. |
| [Notebooks run by an app](using/flows.md) | Ready notebooks from the Shop, like a trip or a course: an app keeps the steps, knows what is missing, waits for moments and places, and asks you through Jenny. |
| [Plans](using/plans.md) | A big job in a notebook, or in the personal chat, as a list of steps: planning read-only, approving, the steps the app runs one at a time, pausing, stopping, and going back to before the plan. |
| [The gardener](using/gardener.md) | Gone since 2.0.0, with the timed Dream and the board's envelope: what replaced each of them, and what happens when you update. |
| [Scheduling and proactivity](using/scheduling.md) | One-time and recurring jobs (reminders and monitors, conditions on an app's value) and subagents — and what silently breaks when the app is killed. |
| [Helpers: stop, undo, continue](using/helpers.md) | Jenny's mini-mes in the chat: stopping one, putting back the files it changed, and letting it continue after a restart or a provider failure. |
| [Mini-apps (Jenny Apps)](using/mini-apps.md) | Chat-authored mini web apps backed by native tools, how they differ from skills, and their sandboxing limits. |
| [Skills](using/skills.md) | Markdown-based skill folders that extend agent behavior in chat, where to see and switch them, and why built-in ones can't be switched off. |
| [Themes and mascot](using/themes-mascot.md) | The 7 UI themes, the mascot as the door to the chat, floating over other apps and reading the screen, and UI language vs. agent language. |
| [SSH access](using/ssh.md) | Registering your own remote machines, generating the on-device key, pinning host fingerprints, short commands vs detached jobs — and why a restore doesn't bring SSH access back. |
| [Telegram bridge](using/telegram.md) | Pairing and using the optional Telegram bridge alongside the WebUI, and what does and doesn't work over it. |
| [The watch](using/watch.md) | Jenny on a Wear OS watch: asking from the wrist, what the watch does by itself, and quick notes that go into the Notes app, on a button of their own. |
| [Jenny from your other devices](using/remote-access.md) | Opening the phone's Jenny from a computer or a second phone over Tailscale: the link and its key, what works from there, and what happens when Tailscale drops. |
| [Your other Jenny](using/other-jennys.md) | Linking the Jennys on two of your phones over Tailscale: asking the other one, asking it to do things with Allow and Undo, a daily report as a reminder, and who decides what. |
| [Using the phone](using/phone-use.md) | Jenny opens apps, taps and types for you: turning it on, the question she asks first, Stop and pause, and what happens when you are not holding the phone. |
| [Location](using/location.md) | How device location is shared with the model as context, the two-gate permission model, and the privacy trade-off. |
| [Backup and restore](using/backup.md) | Encrypted `.jbk` backups (for disaster recovery) vs. local workspace snapshots (a time machine), and how to restore either. |
| [Phone app launcher](using/app-launcher.md) | The search drawer that opens your phone's apps and mini-apps, and the card a long press on a row opens, for app info, uninstalling, editing and deleting. |
| [Wiki](using/wiki.md) | The knowledge base Jenny compiles on request: reaching its pages through the board, searching, editing a page, and reporting one. |
| [Slash commands](using/slash-commands.md) | Built-in commands like `/new` and `/stop`, where each one works (this conversation, the personal chat, or inside a notebook), the Commands chip that lists them, and how unrecognized commands fall through to the LLM. |
| [Troubleshooting](using/troubleshooting.md) | Diagnosing common on-device symptoms — offline dot, silent errors, missed reminders, silent Telegram, blocked URLs. |

### Reference

| Page | Description |
|---|---|
| [Settings](reference/settings.md) | Every field in the in-app Settings screen, section by section, with its effect and default. |
| [Configuration (config.json)](reference/configuration.md) | Full reference for `config.json` keys, including the ones with no UI control at all. |
| [Providers and models](reference/providers.md) | Configuring an Anthropic or OpenAI-compatible provider, switching between them, and reading provider errors. |
| [Local models](reference/local-models.md) | Using a self-hosted model (Ollama, LM Studio) reachable from the phone instead of a hosted API. |
| [Tool reference](reference/tools.md) | Full reference for every built-in tool the agent can call, grouped by capability. |
| [Environment variables](reference/environment-variables.md) | The `JENNY_*` runtime environment knobs and the release keystore variables. |
| [Android permissions](reference/android-permissions.md) | Every Android permission Jenny requests, why, and what happens if you deny it. |

## Under the hood & contributing

For readers who want to understand how Jenny works internally or contribute code.

### Internals

| Page | Description |
|---|---|
| [Architecture](internals/architecture.md) | The system's components and how a message flows from the WebUI through the agent loop to the LLM and back. |
| [Core concepts](internals/concepts.md) | Core vocabulary: sessions, turns, tools, channels, and the workspace. |
| [The agent turn](internals/agent-turn.md) | What happens inside one agent turn, and the three memory layers (transcript, model context, long-term memory) users conflate. |
| [Security model](internals/security-model.md) | The four security boundaries, from the Android app sandbox down to the `python_exec` guardrails. |
| [Privacy](internals/privacy.md) | What data leaves the device, who it goes to, and what stays local. |
| [WebSocket protocol](reference/websocket.md) | The WebSocket wire protocol used between the WebUI and the gateway, for anyone building their own client. |
| [Peer protocol](internals/peer-protocol.md) | The wire protocol two linked Jennys speak, with test vectors, for anyone building something that links with Jenny. |

### Contribute

| Page | Description |
|---|---|
| [Build from source](contribute/build-from-source.md) | Building and installing the Android app, and running the gateway standalone for development. |
| [Development setup](contribute/development.md) | Setting up a development environment and finding your way around the project layout. |
| [Testing and CI](contribute/testing.md) | Running the test suite, linting, and type checks, and what the CI pipeline blocks on. |
| [Write a tool](contribute/write-a-tool.md) | Adding a new built-in tool to the agent's tool registry. |
| [Write a mini-app](contribute/write-a-mini-app.md) | Building a Jenny App from scratch: manifest, agent instructions, and storage. |
| [Add a provider](contribute/add-a-provider.md) | Implementing support for a new LLM provider. |
| [Code style](contribute/code-style.md) | Style conventions for Python, docstrings, and commit messages. |
| [Publishing a release](contribute/publish-a-release.md) | Cutting a release with `scripts/release.py`: version bump, signed APK, the `latest.json` update manifest, gradual rollout and the kill switch. |
