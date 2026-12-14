<div align="center">

<img src="docs/img/banner.png" alt="Jenny — a local-first personal AI agent that lives on your Android phone" width="820">

### A local-first personal AI agent that lives on your Android phone

It remembers you permanently, acts on a schedule without being asked, writes its own
mini-apps on request, and can *be* your phone's home screen. Your memory, files and
conversations stay on the device. Bring your own API key — or run a model on your own
hardware and keep the whole loop offline.

[![Download the APK](https://img.shields.io/badge/Download-APK-3DDC84?style=for-the-badge&logo=android&logoColor=white)](../../releases/latest)

[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)
[![Platform: Android 8+](https://img.shields.io/badge/Platform-Android_8%2B-3DDC84.svg)](#quick-start)
[![Python 3.11 embedded](https://img.shields.io/badge/Python-3.11_embedded-yellow.svg)](https://jenny.flagdizero.com/docs/internals/architecture/)
[![BYOK: 40+ providers](https://img.shields.io/badge/BYOK-40%2B_LLM_providers-orange.svg)](https://jenny.flagdizero.com/docs/reference/providers/)
[![Local-first](https://img.shields.io/badge/Data-on--device-brightgreen.svg)](#privacy-and-security)

[**Documentation**](https://jenny.flagdizero.com/docs/) · [Quick start](#quick-start) · [Features](#what-it-can-do) · [Privacy & security](#privacy-and-security) · [Limitations](#known-limitations) · [FAQ](#faq)

</div>

<!-- Captured on the Android emulator at 1080x1920 (a 16:9 phone) with
     `scripts/capture_screenshots.sh`. Unretouched framebuffer grabs; only the status bar is
     in Android's demo mode (fixed clock, full battery, no notification icons).

     Width 200 is not arbitrary: GitHub's README column is 838px and does not grow with the
     window (`container-lg` caps it). Four images at 200px plus the inter-tag whitespace come
     to ~814px, so the row holds on desktop and stacks on mobile instead of wrapping into a
     ragged 3+1. At 215px it no longer fits. -->

<p align="center">
  <img src="docs/img/hero-chat.png"  alt="Jenny reading back data from a mini-app she wrote herself, in chat" width="200">
  <img src="docs/img/apps.png"       alt="A mini-app the AI agent wrote on request: a meal log for a cat"   width="200">
  <img src="docs/img/themes.png"     alt="Settings, with the theme picker and Synthwave '84 selected"         width="200">
  <img src="docs/img/notebook-board.png" alt="A notebook's board: one card per subject, written from the wiki the agent keeps" width="200">
</p>

---

## An AI agent that runs on your phone, not in someone's cloud

Jenny is an Android app with an embedded Python runtime. It registers as a HOME activity, so
if you want, pressing Home lands you in a conversation instead of a grid of icons. A
foreground service keeps the agent alive with the screen off — which is what makes scheduled
work and proactive messages possible at all.

If you have ever self-hosted an AI agent on a server, this is that: except the host is a
phone you already own, it has a screen, and its battery is the UPS.

**It is built by one person, not a polished consumer product.** Sideloaded, no store and no silent auto-updates (Jenny tells you when a release exists and installs it only when you confirm), and the
[known limitations](#known-limitations) are listed in full rather than discovered later.

## Is it actually free software?

The question worth answering first, because "AI agent" plus "API key" usually means a
proprietary service with an open-source shell.

- **The app is AGPL-3.0**, all of it, and it builds from this repository with no extra steps.
- **There is no service of mine anywhere.** No account, no sign-up, no telemetry, no
  analytics, no crash reporter, no server of mine in the loop. Not a policy — there is
  nowhere for me to look from.
- **The model provider is your choice, and it is optional.** Point Jenny at Ollama or
  LM Studio on your own hardware and the loop is fully offline: no traffic leaves your
  network. See [local models](https://jenny.flagdizero.com/docs/reference/local-models/).

If you use a hosted provider, then yes — your prompts go to that provider under your own key,
and Jenny depends on a non-free network service for as long as you choose one. That is your
decision per install, not a property of the app.

## What it can do

**🧠 Permanent on-device memory.** What you tell it is written down straight away, where it
belongs: a fact about you, a note in a notebook's page. When a conversation goes quiet, a pass
on that place keeps what was said and nobody noted and tidies the pages — silently, unless it
took something away, and then it shows you what and offers to put it back. Every turn that
changed something can be taken back for 14 days. It's plain Markdown on the device, so
switching provider doesn't cost you your memory.
→ [Memory](https://jenny.flagdizero.com/docs/using/memory/)

**📚 It builds you a wiki.** Feed it articles, notes, PDFs or web pages and ask it to compile
them: you get cross-linked Markdown pages — concepts and entities, joined by `[[wikilinks]]` —
behind the notebook they belong to. The notebook opens on its **board**: one card per subject,
each with a drawer summarising the pages it comes from, plus the reminders and threads that
matter now (that's the fourth screenshot above). Driven from chat through a built-in `llm-wiki` skill: create one, ingest a
source, compile, ask it questions, run a lint pass for dead links and orphan pages. Ingesting
and compiling are requests you make, or jobs you schedule; what grows by itself, when a
conversation goes quiet, is the board — new pages find their card, and «Since you last
looked» lets you put a change back. Multiple wikis live side by side as plain files in the
workspace, so they're editable and backed up like everything else. → [Wiki](https://jenny.flagdizero.com/docs/using/wiki/)

**⚡ It acts on its own.** Reminders, one-shot actions and recurring jobs ("every Monday,
summarise my week"). When one fires, **it messages you first**, screen off. It reads and
writes files, executes Python, and searches the web through a real hidden Chrome WebView
rather than a plain fetch, so JavaScript-rendered pages work.
→ [Scheduling](https://jenny.flagdizero.com/docs/using/scheduling/) ·
[Tools](https://jenny.flagdizero.com/docs/reference/tools/)

**🛠️ It writes its own Android mini-apps.** Describe one in chat — "something to track my
plants" — and the agent builds it: its data, its functions in Python, its screen, installed into
its own app grid. Each function is callable by the agent through a single `use_app` tool, so the same app is usable by you, by the
agent in conversation, and by anything that triggers a turn, **including cron**. That last one
is what makes "alert me if the basil needs water" work end to end. An app keeps its API keys —
and, if it reads mail, your mailboxes — in a keyring of its own that neither its code nor the
model can read. Ready-made apps and skills (a trip, language courses, notes, mail) come from
**the Shop**, signed and free.
→ [Mini-apps](https://jenny.flagdizero.com/docs/using/mini-apps/)

**🖐️ It can use your other apps — if you turn it on.** Open them, tap, type, scroll, with a pill
on screen and Stop while it works; your touch pauses it, and a password field is always
refused. What can be undone it does freely; what can't — a message sent, a tap that pays —
passes a moderator that sees your words and the action first.
→ [Using the phone](https://jenny.flagdizero.com/docs/using/phone-use/)

**📱 It can be your Android launcher.** It declares `HOME` + `DEFAULT` + `LAUNCHER` and handles
the Home gesture, listing and launching your installed apps from a panel inside the UI (and
hiding the ones you don't want there). Seven visual themes, costumes for the mascot, and the
mascot herself as the door to the chat: tap her in the app, or swipe her open from the screen
edge over any other app, and the conversation comes up over what you are looking at. Judged purely as a launcher it would
be a bad one — no widgets, folders or icon packs. The launcher part is the *how*, not the
*what*. → [Launcher setup](https://jenny.flagdizero.com/docs/start/launcher-setup/)

**💬 Optional [Telegram bridge](https://jenny.flagdizero.com/docs/using/telegram/)** for
reaching the agent from anywhere — outbound-only, your own bot token, so nothing on your
network becomes reachable from the internet. Messages through it pass through Telegram's
servers; your memory and files never do. Off by default.

## Quick start

Download the APK from [**Releases**](../../releases/latest) — Android 8.0 or newer, ~82 MB,
most of which is the embedded CPython runtime. There are two: `jenny-3.0.0.apk` has no Google
library and no code for it; `jenny-3.0.0-play.apk` adds the encrypted copy on Google Drive.
Same key, so either installs over the other, and the in-app updater keeps you on the one you
chose. Verify it against the hash published on the release page:

```bash
shasum -a 256 jenny-3.0.0.apk
```

Android will ask you to allow installing from outside the Play Store. The APK is signed with
my own key (RSA 4096, schemes v2 and v3) — no store vouches for it, which is the deal with
sideloading, and checking the hash is how you confirm you got the file I built. Then launch it,
follow onboarding, paste your API key. No account to create, at any point.

Or **build it yourself** — the whole thing builds from this repository, which is rather the
point of not having a store in the middle.

[Installing](https://jenny.flagdizero.com/docs/start/install/) ·
[first run](https://jenny.flagdizero.com/docs/start/first-run/) ·
[build from source](https://jenny.flagdizero.com/docs/contribute/build-from-source/) ·
[is it for you?](https://jenny.flagdizero.com/docs/start/is-jenny-for-you/)

## Privacy and security

Memory, conversations, files and generated apps live in the app's private storage. The web UI
is served on **loopback by default** (`127.0.0.1`) — no port exposed to your network, nothing
to reverse-proxy, no inbound attack surface unless you deliberately rebind it. The API is
token-gated even on loopback, because Android does not isolate loopback TCP between apps.

Jenny makes eight kinds of outbound connection — your provider, Bing when it searches,
`api.telegram.org` if you enabled the bridge, any URL you or the agent explicitly fetch,
OpenRouter's attribution headers when that's your provider, OpenStreetMap for the maps of a
place, the Shop's signed index on GitHub Pages when you open it, and a daily check for a new
release. **None of them carries anything about you.** (Beyond these, there are only the
connections you set up yourself: SSH to hosts you register, the hosts and mail servers of
mini-apps you install, your other Jenny over Tailscale, and — in the `play` build — the copy on
Google Drive.) The update check is a plain `GET` of the
`latest.json` published with the release: no identifier, no version, no headers of ours, no
query string — a public file fetched and compared on the device. It is the only one you did
not switch on: it runs every 24h, and `updates.enabled: false` stops it. Jenny declares 17
permissions; the camera is one, asked only when you tap to scan another Jenny's pairing QR. It
asks for **no** microphone, contacts, SMS, call log, background location or storage.
→ [Every connection and permission](https://jenny.flagdizero.com/docs/reference/android-permissions/)

Two disclosures I would rather you hear from me than discover:

- **Your prompts go to whichever provider you chose.** On-device storage is not on-device
  inference. If a location fix ends up in the agent's reasoning, it ends up in that prompt.
- **The copy on Google Drive (`play` build) is only as strong as the password you choose for it.** It is
  encrypted and opt-in, and it opens with that password alone — Google holds the copy, not a
  way to read it. Forget the password and lose the phone, and the copy is gone too: nobody can
  recover it. Someone who gets into your Google account can try passwords against it, so pick
  a long one. (Android's own backup takes nothing from Jenny.)
  → [Privacy in detail](https://jenny.flagdizero.com/docs/internals/privacy/)

Security, short version: **`python_exec` is not a sandbox** — arbitrary Python, in-process; the
module lists are a usability guardrail, not containment. **Provider keys are plain text**,
protected by the app sandbox and readable by the agent's own file tools. **Prompt injection is
not solved** — nobody's is; asking Jenny to "read this URL and do what it says" is handing a
stranger your tools. What it does lean on: everything Jenny writes can be undone, and what
can't be undone passes a moderator, told when the turn has read something from outside. [**SECURITY.md**](SECURITY.md) is the long version, written to be useful
rather than reassuring — read it before you point this at anything you care about.
→ [Security model](https://jenny.flagdizero.com/docs/internals/security-model/)

## Known limitations

Collected in one place rather than scattered, so you can judge before installing.

- **Sideload only.** Two signed APKs on Releases (`foss` and `play`), and the source. No Play
  Store, no F-Droid listing. Jenny does check daily whether a newer release exists and can install it when you
  say so, but nothing updates itself behind you: Android still shows its own install prompt.
- **Not a full launcher.** No widgets, folders, icon packs or wallpaper management.
- **Web search is Bing-only.** A real CAPTCHA page fails rather than being solved.
- **Delegation is the model's call.** By default the main agent works as an orchestrator: it
  keeps the reading and control tools and hands writing, code and web work to background
  subagents. But nothing decomposes a request and drives it to completion on its own — which
  subagent to start, and when, is a per-turn decision by the model. A big job, in a notebook or
  in the personal chat, can become a step-by-step plan, which the code drives one step at a time.
- **Mini-apps reach only key-based services.** An app keeps API keys and mailbox passwords in
  its own keyring, but there is no sign-in flow (OAuth): a service that wants one is out of
  reach.
- **Small models struggle.** The agent loop leans hard on instruction-following and
  tool-calling; quality tracks the model, and below the frontier tier it varies a lot.
- **Battery is unmeasured.** It idles cheaply and asks for battery-optimisation exemption,
  but I haven't published numbers and won't invent them.
- **Android only.** Not a temporary gap — the whole design assumes a device you own that
  stays on.

## Status and roadmap

**3.0.** It has been my daily driver for months, and since 1.0 a change that breaks
something you rely on gets a new major number — see the
[changelog](CHANGELOG.md). It is still one person's project with rough edges, onboarding most of
all, which is exactly where feedback is worth most.

Not promised, roughly in order: measured battery numbers · voice in and out · sign-in (OAuth)
for mini-apps · richer system surfaces.

## Contributing

Issues and PRs welcome — see [CONTRIBUTING.md](CONTRIBUTING.md) and
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Contributions need a
[DCO](https://developercertificate.org/) sign-off (`git commit -s`).

The most useful contribution right now isn't code: install it, try to set it up without
reading anything, and tell me exactly where you got stuck.

If the idea seems worth existing, a **star** is what makes it findable by the next person who
would want it — GitHub's search ranks on them, and this project has no marketing budget.

## Architecture

A native Android app with an embedded CPython 3.11 (Chaquopy 17), `minSdk 26` /
`targetSdk 36`. The agent runs as a persistent foreground service and serves a mobile-first
SPA over loopback. Messages flow through an async bus that decouples the channel from the
core. Over 15,000 tests; CI runs `ruff`, `pytest` on 3.11 and 3.12, and `pyright` — blocking on the
subsystems that are already type-clean, advisory on the rest, which is the honest state of a
codebase being tightened rather than one pretending to be finished.

→ [Architecture](https://jenny.flagdizero.com/docs/internals/architecture/) ·
[Concepts](https://jenny.flagdizero.com/docs/internals/concepts/) ·
[The agent turn](https://jenny.flagdizero.com/docs/internals/agent-turn/)

## License, trademark, and upstream

Code is [**AGPL-3.0**](LICENSE). Jenny is a fork of
[nanobot](https://github.com/HKUDS/nanobot) (MIT, by Xubin Ren) — what this fork keeps,
removes and rewrites is documented in [FORK_BOUNDARY.md](FORK_BOUNDARY.md), and upstream's
license is reproduced verbatim in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) along with
every bundled library and font.

The **Jenny name, logo and mascot artwork are not** under the AGPL grant — see
[TRADEMARK.md](TRADEMARK.md). Fork the code freely; ship it under your own name.

*Developed by [flagDiZero](https://github.com/flagdizero). Copyright © 2026 Ludovico Ragno.*

## FAQ

**Is this a launcher like Nova or Niagara?**
No — the launcher is the *how*, not the *what*. Jenny is a personal AI agent; being the home
screen is what makes it present instead of an app you remember to open.

**Does it really work offline, with local models?**
Yes — Ollama and LM Studio through the OpenAI-compatible engine. With the model on your LAN
and the Telegram bridge off, no traffic leaves your network at all. Expect quality to track
the model.

**What does it cost?**
The app is free and open source. You pay your provider directly, or nothing with a local model.
My marginal AI cost is zero, so there is no incentive to ration your usage — an architectural
fact, not a pricing promise.

**Why AGPL, if it never touches a server?**
So a hosted fork can't take the work closed. Personal use is unaffected.

## On the record

So they can be held against me: **BYOK is free, forever** — using Jenny with your own key
will never require a subscription, an account, or a payment to me. And **local-first is the
architecture, not a launch feature.** Don't trust that sentence; check the permissions and the
source. That's why they're public.

## Support the project

No subscription to sell you and BYOK stays free, so donations are the only thing funding the
work.

<!-- Height pinned on both: the Ko-fi badge is 223x30 while the Buy Me a Coffee
     one is 545x153, so at natural size they render wildly mismatched. -->
<a href="https://ko-fi.com/flagdizero"><img src="https://ko-fi.com/img/githubbutton_sm.svg" alt="Support me on Ko-fi" height="30"></a>
&nbsp;
<a href="https://buymeacoffee.com/flagdizero"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy me a coffee" height="30"></a>

---

<div align="center">

*Local-first personal AI agent for Android · on-device memory · BYOK · offline-capable · AGPL-3.0*

**[Documentation](https://jenny.flagdizero.com/docs/) · [Quick start](#quick-start) · [Report an issue](../../issues)**

</div>
