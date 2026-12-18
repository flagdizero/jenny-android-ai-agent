---
title: Scheduling and proactivity
source: docs/using/scheduling.md
---

# Scheduling and proactivity

Jenny can remind you of things once or on a schedule, keep an eye on something in the background and speak only when it matters, and delegate side work to a helper agent — all set up by asking in chat. **Settings → Reminders** and each notebook's board show your scheduled jobs, and let you pause, resume or delete them.

## The one thing to know before you rely on this

**Everything in this page lives inside the app's own gateway process.** There is no server in the cloud keeping time for you. If Android kills the app (or you swipe it away, or the battery optimizer freezes it) at the moment a reminder was supposed to fire, here is what actually happens:

- A **one-shot reminder** ("remind me at 6pm") whose time passed while the app was dead now fires **late, once**, shortly after the app comes back. Before 0.6.6 it was lost forever and silently: recomputing the next run of a one-shot whose time had already passed came back empty, and the job sat there enabled but unrunnable — never retried, never reported missed, nothing telling you it hadn't happened. Late delivery is deliberate: for a reminder, hours late beats never. The same holds when the app is up but the reminder could not be delivered — the provider failed, or Jenny was not set up yet: the one-shot stays and is retried every five minutes, for up to a day past its time, and only then is it dropped, with an error in the log.
- A **recurring reminder** ("every 30 minutes", "every day") keeps its deadline across restarts, and *does* catch up: a daily reminder that came due at 9am while the app was dead fires shortly after the app comes back, not 24 hours later. Before 0.6.0 this was not the case — every restart reset the interval to "now + interval", so on a phone that restarts the app often, a long interval could go indefinitely without ever firing. The same fix covers the built-in jobs below.
- **Catch-up is not the same as punctuality**, and until 0.6.6 it wasn't even close. A foreground service keeps the *process* alive, not the *processor*: with the screen off the phone suspends, and the timer a job was sleeping on stops advancing along with the CPU. It didn't run late because anything was slow — the clock had stopped. On a test device a 30-minute job was observed firing between 30 and 83 minutes apart for exactly that reason.

### What 0.6.6 changed, and what it didn't

Two mechanisms address the frozen-clock problem directly:

- **The deadline now lives on Android's clock, not on Jenny's.** Alongside the in-process timer, the scheduler asks the OS to wake the phone at the next job's real deadline (`power.alarmDrivenCron`, on by default). An OS alarm fires through Doze; a suspended timer does not. So a due job no longer has to wait for the phone to wake up on its own.
- **The CPU is held awake around the work itself.** By default (`power.keepAwake: "turns"`, shown as **While working** **Settings → Workshop → Background activity → Keep the CPU awake**, where the other choices are **Never** and **Always**) Jenny takes a wake lock for the duration of a turn, a scheduled job or an SSH command, and releases it straight after. A change there applies from the next Jenny restart, and the same card shows whether the CPU is being held awake right now. Without it a job could fire on time and then freeze halfway through — mid-provider-call, mid-tool, mid-write.

And when the process is killed rather than merely frozen, several nets try to bring it back: a self-chaining watchdog alarm (`power.watchdogEnabled`, base 15 minutes, spaced out in Doze), a 15-minute periodic worker, an 8-hourly alarm-clock wake-up, plus opportunistic restarts when the network returns or you open the app. The gateway also comes back by itself after an app update, which it previously did not — it used to stay down until you next opened Jenny by hand.

What none of that fixes, and you should plan around:

- **A missed cron-expression occurrence is still dropped.** A `0 9 * * *` job that came due while the app was dead is recomputed from now, so that morning's run is skipped without a word; the next one arrives normally. Only one-shot and interval schedules catch up.
- **A recovered one-shot arrives with no sense of how late it is.** It fires whenever the app next comes up — hours or days after the fact — and the message is the one you wrote, unchanged. If that would be worse than silence for a particular reminder, a one-shot is the wrong tool for it.
- **After a reboot, nothing runs until you unlock the phone.** Jenny's workspace, config and runtime live in storage that Android keeps encrypted until the first unlock, so the gateway cannot start before it — deliberately, since the alternative is keeping your API keys and memory outside that encryption. A phone that reboots at 3am and sits locked until 8 is a phone with a five-hour hole in it.
- **Exact alarms can be switched off.** If Android's "Alarms & reminders" permission isn't granted, Jenny falls back to inexact alarms: they still fire in Doze, but they slip. **Settings → Workshop → Background activity** tells you which of the two you're getting, and offers a button to grant the permission.
- **Your phone's own battery manager outranks all of it.** Samsung, Xiaomi/MIUI, Huawei/Honor, Oppo and Vivo kill background apps on their own terms, and no application code can prevent it. What Jenny can now do is *notice*: a stretch of downtime longer than `power.gapWarningMin` (default 60 minutes) is recorded and listed **Settings → Workshop → Background activity**, with the manufacturer-specific advice for turning the restriction off.

So: intervals are still a floor, not a promise — but the floor moved a long way up. Measured on the development phone (Unihertz Titan 2, Android 16), unplugged and idle for nine hours overnight, with both the battery exemption and the "Alarms & reminders" permission granted: a 30-minute job fired 19 times in a row and **every single interval landed between 30m00s and 30m02s**, including right through an uninterrupted four-hour stretch of deep Doze with no maintenance windows at all. The gateway was never killed and never restarted; the battery went from 80% to 77% over 9.4 hours.

Read that for what it is: one phone, in the configuration where everything is granted. It says nothing about a phone where you grant neither permission, and since nothing killed the gateway during the run, the watchdog's repair path was never actually exercised. Your manufacturer's battery manager remains the variable nobody's code can control.

If reminders matter to you, the practical measures are unchanged:

- Grant the battery-optimization exemption Jenny offers during first-run setup (or later **Settings → Workshop → Background activity**, or from Android's own battery settings) so the OS is less likely to freeze the background service.
- Keep the phone charged and connected when a reminder is close to due.
- Treat one-time reminders as best-effort, not guaranteed alarms — for anything truly time-critical, use your phone's own alarm clock as a backup.

## What you can schedule (the `cron` tool)

You don't create these from a screen — you just ask, in plain language, and Jenny translates it into a scheduled job:

- "Remind me to take the pizza out in 20 minutes."
- "Remind me to renew the passport in March."
- "Every day at 9am, ask me how I slept."
- "Every 2 hours, check if my site is up and tell me only if it's down."
- "When I get to the station, tell me which platform my train leaves from."
- "List my reminders."
- "Cancel the pizza reminder."

Everything Jenny does for you later is one of **two kinds of job**, and both live in the same list (in Jenny's state database, see Where the list lives (page using/scheduling#where-the-list-lives)):

| Kind | How you'd phrase it | Behavior |
|---|---|---|
| One-time (`date`, and `time` if you said one) | "remind me at 6pm", "in 20 minutes", "on 3 March", "around March" | Fires once, then the job deletes itself. With a time, it fires at that time; with only a day it rings at **09:00** that day, and with only a month at 09:00 on the 1st. The list shows a day-only job as a date with no time, and a month-only one as "March 2027". Cannot be a monitor (see below). |
| Recurring, by interval (`every_seconds`) | "every 30 minutes", "every 6 hours" | Repeats at a fixed interval, counted from when the job was (re)armed — not from a fixed clock time. Forever, unless you gave it an end ("every 15 minutes until 10:35", "every hour until Friday"): after its end the job goes away by itself. |
| Recurring, by clock (`cron_expr`) | "every day at 9am", "every Monday at 8" | Standard 5-field cron syntax (e.g. `0 9 * * *`); accepts an optional IANA timezone (e.g. `America/Vancouver`) for that one job, which holds until the phone changes timezone (see below). |

The timezone used when you don't specify one is your **device's timezone** (UTC if it can't be determined). A timezone override only applies to cron-expression schedules — one-time and interval schedules always use the device timezone.

**Reminders follow the phone when it changes timezone.** A time on a reminder is a time on your clock, wherever you are: land in Tokyo and "every day at 7" rings at 7 in Tokyo, and "14 April at 9:00", set at home weeks before, rings at 9:00 there. The change is picked up the moment Android switches timezone, or at the next start if the app was not running. Every reminder moves: a job given another timezone moves too, and so does the end of a recurring job or of an arrival. The one thing that stays put is a moment an app running a notebook gave in the timezone of a place — the arrival of a flight is one instant, wherever the phone is (Notebooks run by an app (page using/flows)). Three things to know:

- An interval ("every 30 minutes") is not a clock time and keeps counting as it was.
- A one-time reminder whose clock time is already past in the new timezone rings at once, late, instead of being lost.
- A short timer set just before the change ("in 20 minutes") is a clock time like the others, so it moves with them. Daylight saving is not a change of timezone and moves nothing.

When a reminder fires — a plain reminder, that is, the default mode described in Two modes (page using/scheduling#two-modes-one-that-always-speaks-one-that-speaks-only-if-it-has-to) below — it runs as a completely normal agent turn in the chat it belongs to, seeded with an instruction along the lines of "the scheduled time has arrived, execute this job and report the result." The reply lands in your chat exactly like any other message from Jenny — and, if the app isn't in the foreground at that moment, it also rings as an Android notification titled with Jenny's name, "⏰ Reminder" and the job's name (see Notifications (page using/scheduling#android-notifications) below). If a reminder fires while you're already mid-conversation with Jenny on that same chat, it politely waits and delivers once your current turn is idle, rather than interrupting it.

A few smaller things worth knowing:

- A reminder job cannot schedule further jobs from inside its own execution — this only matters if you ask Jenny to "set up a reminder that then sets another reminder" in one step.
- Jenny gives the job a short name in your language when she creates it (it is what the notification title shows). A job without a name has none: its notification title is just "⏰ Reminder".
- You can list, pause, resume and remove jobs by asking (e.g. "what reminders do I have?", "pause the rain check", "remove job xyz"). You create them only by asking.
- In the home, **Settings → Reminders** lists every reminder of yours: those you asked for and those Jenny set on her own in the personal chat, then one group per notebook, with **Open** to go to its board. Each has its next run (*next in 7 hours*), a switch to pause it and a trash button. Removing is immediate, with **Undo** for a few seconds: it puts back the same reminder, with its history, counting its next run from now. The "too many wake-ups" pill's **All reminders** opens this room. System jobs stay out.
- **Settings → Reminders** lists them too, and tapping one opens its detail with **Pause** and **Delete**. On a paused one the buttons are **Resume** and **Delete**. Pausing needs no confirmation because resuming undoes it. Deleting asks first. A resumed job counts from the moment you resume it and does not catch up on the runs it missed: an hourly one runs an hour later, a daily 8:00 one at the next 8:00. A one-time job whose time passed while it was paused can only be deleted, because resuming it would fire it at once, late. System jobs have no buttons, since their switch lives in their own settings. There is no "run now": that would start an agent turn, which costs tokens and may message you.
- Jenny still sees a paused job when she lists them, marked as paused, so she won't set it up again thinking it's gone.

### Two modes: one that always speaks, one that speaks only if it has to

Every recurring job also has a **mode**, and it isn't something you type — you describe what you want and Jenny picks it. The difference is whether a run that has nothing to say still writes into your chat.

| Mode | How you'd ask for it | What each run does |
|---|---|---|
| Reminder (default) | "Remind me to take the pizza out in 20 minutes", "Every day at 9am, ask me how I slept", "Every 2 hours, tell me the temperature" | Runs in the chat it belongs to and **always** replies — even when the answer amounts to "nothing to report". |
| Monitor | "Every 10 minutes check if my site is back up and tell me when it is", "Keep an eye on that page every hour and only ping me if the price drops", "Check the backup job each morning and only tell me if it failed" | Runs out of sight and stays quiet, unless the check actually turns up something worth your attention. When it does, it messages you deliberately. |

The wording that tips Jenny toward a monitor is *only* / *just if* / *let me know when it changes*; the wording that keeps it an ordinary reminder is asking to be told something at a time, full stop. If she guesses wrong, say so ("no, only write to me if it's actually down") and she can recreate the job the other way.

A monitor runs in a private session of its own, kept apart from your conversation. That has two consequences worth understanding:

- Your chat doesn't fill up with hourly "still down" replies you never asked to read.
- The job remembers its own previous checks, and that memory is precisely what lets it tell you **when something changed** instead of repeating the same sentence every cycle. That private history is trimmed to the last handful of checks, so it can't grow without bound.

When a monitor does decide to speak, the delivery is proactive: it reaches the WebUI chat and, if you've paired a Telegram bot, that chat too — not just whichever one you happen to be looking at. A notebook's monitor speaks in that notebook's chat, and its Telegram copy starts with the notebook's name in brackets (`[plants] …`) so you can tell where it comes from.

**A monitor may stay silent forever, and that is the feature working, not failing.** "I set up a check and never hear anything" is the expected outcome when nothing noteworthy ever happens. To confirm it's alive, ask Jenny to list your reminders: a run that had nothing to report is recorded as `Last run: … — silenced`. That is the healthy line to see; `error` is the unhealthy one. A monitor's run is silent by construction — what Jenny writes as its answer is delivered nowhere, and the only way it reaches you is Jenny sending you a message on purpose — and she has a `nothing_to_report` step to *declare* the silence, so that a small model doesn't express "nothing to say" by sending you a placeholder word.

**A check that couldn't run is not the same as a check that found nothing**, and Jenny keeps them apart. When a cycle can't actually perform its check — a script is missing, a device is unreachable, a tool broke — the run is recorded as `could_not_check` rather than `silenced`, and the listing adds a line like `Could not check: 3 consecutive run(s), since …`. She still says nothing the first couple of times, because a check that fails once is usually just a network blip. After **three cycles in a row** with no check at all she writes to you once, in plain terms, and then goes quiet again until something changes. So a monitor that has quietly broken can no longer look exactly like a healthy one, and a healthy one still costs you nothing.

**A check handed to a helper waits for the helper.** Jenny can't run code or read the web herself, so a monitor that needs to often hands its check to a helper (page using/scheduling#helpers-spawn). That run is recorded as `delegated` until the helper's result comes back; Jenny judges it then, and the run becomes `silenced`, `ok` or `could_not_check` like any other. A verdict that never comes back is closed by the next run.

**Silence saves you the notification, not the tokens.** Every monitor cycle is still a real agent turn against your provider — the check has to actually run before anything can conclude there's nothing to say. A monitor every 10 minutes is ~144 turns a day whether or not it ever speaks a word, so pick the widest interval that still catches what you care about, and remove the job once the thing you were watching is settled.

Monitor mode only makes sense on a repeating schedule, so **it cannot be combined with a one-time job** ("remind me at 6pm"): a single firing that might decide to say nothing would simply never reach you. Jenny refuses that combination outright rather than schedule something that can silently do nothing.

### Conditions on an app's value

When what you are waiting for is a number one of your apps (page using/board#app) already reads — the soil humidity of a plant, a price, a sensor — a recurring job can carry a **condition** on it: "every 6 hours, check whether the basil's humidity is below 15 and tell me". At each run the app is read and compared **in code**, before any model call: while the condition is false the run ends there and costs nothing. When it becomes true, one turn starts with the value just read, and the job then stays quiet until the condition goes back to false — you are told once, not every six hours. The cadence is yours: if you don't say how often to check, Jenny asks. The list shows the condition in front of the schedule, like "humidity < 15 · every 6 hours".

### Arriving at a place

Some things are about *where*, not *when*: "when I get to the station, tell me the platform", "every time I'm at the supermarket, read me the shopping list". For these Jenny arms a **zone**: a circle around a place (200 m by default, wider for a park or a district), found with `find_place` or taken from where you are now. When the phone arrives inside it, the job fires like a reminder, and Jenny's message says where you arrived.

- **Once or every time.** By default a zone fires on the first arrival and goes away, and it expires at the end of the day (the next day if you ask late in the evening); you can give it an end date. "Every time" zones fire at each arrival, after you have left and come back, and may never expire.
- **Already there.** A zone armed while you are inside it does not fire until you leave and come back: "when I get to the supermarket", said at the supermarket, does not ring at once.
- **No model in the loop.** The position is compared with the zones in code, at no cost; Jenny wakes up only on an arrival. With no zone armed the position is never read for this.
- **Big places.** A zone armed by an app that runs a notebook for a boulevard, a park or an airport is not a circle: it is the whole street or the place's outline (see Notebooks run by an app (page using/flows#places)).
- **How often it looks.** The cadence follows the distance: rarely when the nearest zone is far (at most every 30 minutes), every 2 minutes when you are close. While the phone lies still, it looks less and less, and the phone's motion sensor wakes it as soon as you move. It reads the position from the network first (Wi-Fi and cell towers, cheap) and switches the GPS on only when that is not precise enough. Expect an arrival to be noticed within a couple of minutes; indoors, where the GPS does not reach, it can take longer.
- **No network on arrival.** If the message cannot go out (no connection, the model not answering), it is tried again every 5 minutes for an hour, and the message says how late it is. After that the zone stays armed for the next arrival.
- **On hold after a restart.** Android lets Jenny read the position with the screen off only after the app has been opened once since the phone (or Jenny) restarted. Until then zones are on hold: the reminders list and the board say so, and after 30 minutes a notification asks you to open Jenny. Opening it is enough.
- **Limits.** At most 20 zones at a time. A morning job may arm the day's zones itself (see What Jenny sets on her own (page using/scheduling#what-jenny-sets-on-her-own)). The board shows a one-time zone as a sticky-note line ("on arrival at…"), an "every time" zone as an automation; from the board you can change its text, while its place is changed by asking Jenny. An older version of the app opening the same data drops the zones' circles.

Zones use the location permission Jenny already has: nothing new to grant. See Location (page using/location).

### What Jenny sets on her own

When a job wakes her, Jenny may set other jobs herself: a morning job that reads the day's plan can set the alert for the afternoon train, a check on a flight every fifteen minutes until it leaves, an arrival at each of the day's stops. Nothing stops her and nothing asks you first — the same freedom you have when you ask in chat for a job every minute.

What you get instead is that it shows:

- **A signature.** A job Jenny set on her own is marked "by Jenny" wherever jobs are listed (**Settings → Reminders**, a notebook's automations). You pause or remove it like any other.
- **An end.** A recurring job can carry one, and Jenny is told to give it whenever the thing ends by itself, so a flight check does not outlive the flight.
- **A count of wake-ups.** Every time a job starts a run of the model, it is counted. When the last 24 hours hold 50 or more, a pill appears above the message field: **"N wake-ups today · Check"**. Tapping it opens a sheet with the jobs that wake Jenny most, in order, each with a pause button (tap a row to remove it instead). **That's fine** closes the pill until the count doubles; it comes back by itself the next time the count climbs past 50 after having dropped below.

The count covers your jobs and hers alike, but only those still on: once you remove or pause a job, its wake-ups stop counting, so the pill goes away as soon as nothing is left to check. A one-time job that keeps setting another one just like it ("check again in 10 minutes") counts as one, as long as the last one is waiting. It is a notice, not a limit: a job that runs every minute because you asked for it keeps running. What the notice cannot do is stop a mistake while you sleep — it tells you the next time you look.

### When the moderator stops a reminder

A reminder runs with nobody in front of it, so what can't be undone — opening an address, code that calls a server, an app that sends something — is looked at by the moderator (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once) with the reminder's text in place of your words. When it says no, the reminder does not try another way, and a card appears **in the chat the reminder belongs to** — the personal chat, or its notebook's — even when the reminder is a check that otherwise stays silent: **Reminder stopped**, its name and time, what it did not do, and the same two buttons as in chat. On Telegram the same card arrives with its buttons, wherever the reminder's messages reach it.

- **Yes, just this once** runs the reminder again right away, and the actions on the card go through once, in that run only: not in a chat turn, not in another reminder. Nothing is written in the chat. If the reminder no longer exists (a one-time reminder that already rang), the button opens a turn in that chat instead, as for a card under a reply.
- **Yes, and don't ask again for** also saves the rules shown, and from then on the reminder passes by them every day. **Settings** lists such a rule as made "From the reminder «name»" ("From a reminder" once the reminder is gone).

The card's button lasts 24 hours and stays when you write something else in the chat; the next stop of the same reminder replaces it. A helper the reminder started puts its stops on the same card. After Jenny restarts, a card from before answers **Expired**. A reminder created by another of your Jennys gets no card: its stops are reported to her.

### Notebook crons

A job belongs either to the personal chat or to a notebook (page using/projects), and inside a notebook to **one card** or to the **whole notebook**. **Jenny decides which** from what you asked, without asking you: tied to the card it is about, or to the whole notebook when it concerns all of it, several cards or nothing on the board. You can ask for a notebook's job from any chat. It runs inside the notebook (it can write only there, like the notebook's chat), delivers in the notebook's chat with the usual notifications when it has something to say — and, if you've paired a Telegram (page using/telegram) bot, a copy there too, starting with the notebook's name in brackets (`[plants] …`), reminders included — and shows on the notebook's board (page using/board). It may also point to the notebook page that explains why it exists, and then the message says what is due *and why*, from that page. In a notebook, *list* and *remove* see only that notebook's jobs. However it is removed — from the board, from Settings, from any chat — what it left on the board goes with it. The personal chat's own jobs stay where they are.

### Protected system jobs

When you ask Jenny to list reminders, you'll also see jobs you didn't create: the notebook clock (`reminders`) and the update check, plus the jobs of what you switched on (the link to another Jenny, the copy on Drive). These are system-managed and will show up as protected — visible for inspection, but Jenny will refuse to remove them if asked (a removal attempt gets a reply along the lines of "this is a protected system-managed cron job" and cannot be removed). The way to stop one is its config switch, not the reminder list: the notebook clock's and the update check's are in `config.json`.

| Job | Runs | Config | What it costs you |
|---|---|---|---|
| `reminders` | every **15 minutes** | registered when `wiki.enabled` is on (default on) | Nothing from your provider: it runs the app functions that are on a timer, notes when an app placed on a board changes state, and clears cards removed more than a week ago. Despite the name it announces nothing — a notebook's reminders are ordinary jobs in the list above. See Reminders (page using/board#reminders). |
| `update_check` | every **24 hours** | `updates.enabled` (default on), `updates.checkIntervalH` (default `24`) | One small HTTP request to the update manifest; a real turn only on the day a new version is first announced in chat (`updates.notifyInChat`). See Updates (page using/webui-tour#updates). |

**Dream is not in this list.** Until version 2.0.0 two more jobs were, `dream` every two hours and `gardener` every half hour; both are gone. Dream now runs when a conversation goes quiet, not on a schedule — see Memory and Dream (page using/memory) and The gardener (page using/gardener) for what replaced them.

Earlier versions also had a **heartbeat**: a checklist in `HEARTBEAT.md` that one built-in job went through every 30 minutes. It is gone. Each of those checks is now a recurring job of its own, usually a monitor, with its own interval — ask Jenny to set one up for each line you still want. A `HEARTBEAT.md` left in your workspace is no longer run: the first time a scheduled job runs after the update, Jenny tells you once in chat which checks it held and asks which ones you want back, and the file is renamed `HEARTBEAT.md.retired`.

### Where the list lives

Your jobs live in Jenny's state database (`state.sqlite`, next to the workspace), not in a file of their own. Every change is saved whole or not at all, so a killed process or a full disk cannot leave half a list behind. The database travels with every snapshot, the copy on Google Drive and the backup file: restoring any of them brings your reminders back as they were at that moment.

Versions before the database kept the list in `cron/jobs.json` in the workspace. The first start after the update moves it into the database and leaves the old folder as `cron.migrated/` for 30 days, in case you go back to the older app. That folder stays on the phone: snapshots and backup files leave it out, since the database already carries the same jobs.

A job that cannot be read back is skipped and logged; it never stops Jenny from starting. An old `cron/jobs.json` that cannot be read during the move is tried from its `.bak` copy, and otherwise stays in `cron.migrated/` with the rest of the folder.

## Helpers (`spawn`)

**Delegation is not the exception, it is how Jenny works.** With `agents.defaults.orchestratorMode` at its default of `true`, the agent you talk to is an *orchestrator*: it can read files, search, schedule, message you and drive helpers, but it cannot write files, run code, or touch the web itself. Anything in those categories reaches a helper by definition, not because Jenny judged the task big enough. What is left to judgment is *how* the work is split, not whether to split it.

The reason is context. Everything the main agent does stays in your conversation permanently, and a page fetch or a test run is exactly the kind of large, low-value output that would sit there forever. A helper's tool output lives and dies with the helper; only its conclusion comes back.

### The eight kinds of helper

`spawn` picks a **type**, and the type decides which tools that helper gets. The split is a safety boundary, not a convenience: whoever reads untrusted web pages is never also the one who runs code.

| Type | For | Notably cannot |
|---|---|---|
| `researcher` | Gathering material online | Run code |
| `writer` | Docs and synthesis from material already gathered, outside a notebook | Reach the network at all |
| `coder` | Writing and changing code, running tests | Search or read the web (its code can still call a public site through `http_get`/`http_post`) |
| `analyst` | Computation, data, charts | Search or read the web (same `python_exec` network as `coder`) |
| `sysadmin` | Remote machines over SSH | Use the web, or run code locally |
| `app-builder` | Writing and testing a new version of one of your apps | Use the web, or publish what it wrote |
| `notebook-editor` | Changing a notebook as you asked: pages, map, board | Reach the network, or run code |
| `operator` | Everything else — the default | (holds the general helper toolset) |

Full tool lists and sampling defaults are in the Tool reference (page reference/tools).

### What a helper may do

A helper writes like Jenny: a skill, a reminder, a note in `USER.md`, a page — whatever it read before. Every write is in its undo journal, so **Stop and undo her changes** on its bubble puts the files back. What can't be undone — opening an address, a command on a server, an app action that sends something out — passes the moderator first, which is told the helper's task and the words of the turn that started it, and never what the helper read. What it stops is reported in the helper's result. Until 14 December 2026 a helper that had read a web page left drafts for you to install. See Security model (page internals/security-model#the-moderator-what-cant-be-undone-is-looked-at-once).

### Watching and steering the work

Because a helper can run for minutes, the chat shows it while it works, where each helper is a *mini-me* of Jenny's: a bubble saying what she is doing ("I sent a mini-me: …"), a short note when she is done, and, if she gets stuck, the reason and a button to continue or start her again. From the bubble you can also stop her, and put back the files she changed. See Helpers: stop, undo, continue (page using/helpers) and Chat basics (page using/chat#the-helpers-bubble).

Jenny has the same controls from her side: she can check on a helper's status, send it a correction mid-run ("no, use the other table") without restarting it, relaunch a failed one, and cancel one that's going nowhere. Those tools exist only in orchestrator mode and are never given to a helper — a helper cannot drive its siblings.

### How a delegation behaves

- You'll see this happen as a short confirmation in chat, in Jenny's words — she tells you the job started, and her turn ends there: it does not wait for the helper, so the chat is free for you to keep talking about anything else. On Telegram that means two messages, the confirmation now and the result later.
- When the helper finishes, its result is fed back in as a fresh turn of the main conversation (or folded into the turn already running, if you are talking to her at that moment): Jenny reads the outcome and summarizes it for you naturally (the announcement is explicitly told not to mention "subagent" or task IDs in the final reply, so it may just read like an ordinary answer).
- By default up to **3** helpers can run at a time (`agents.defaults.maxConcurrentSubagents`, default `3`), and one slot is always kept free for a short job — so an ordinary delegation is refused once two are already running. Asking for one past the limit gets a plain "concurrency limit reached" reply instead of being queued.
- A helper is **blind to your conversation** — it only knows what task text it was handed. If a delegated task comes back disappointing, the usual cause is that the task description didn't carry enough context, not that the helper "misunderstood."
- Helpers use the same model/provider as your main agent and consume tokens like a full turn — delegating is not free.
- `/stop` leaves running helpers alone: it ends the current turn, and each helper is stopped from its own bubble. `/stop all` also stops every helper running for that chat, as stopped by you. It undoes nothing: the files they already changed stay, and the bubble of one that had changed files offers to put them back (see Helpers (page using/helpers)). A helper that does not stop within a couple of seconds is abandoned, and if it finishes anyway its stale result is silently discarded rather than injected into the chat.
- A helper that goes quiet for longer than `agents.defaults.subagentStallThresholdSeconds` (default 180s) is flagged as stalled. It is never cancelled for you: relaunching is a decision, and a helper that starts making progress again is un-flagged on its own.
- If the app process dies while a helper is working, its conversation is saved every 30 seconds or so as it works, and the home chat offers **Let her continue** from the last saved point, for up to 6 hours (an `app-builder` is the exception: it starts over). Besides that, a small record of each attempt (task, outcome, result summary) stays in Jenny's state database, for the last 20 attempts per chat and 7 days. See Helpers (page using/helpers#when-a-helper-is-interrupted).

## Android notifications

None of the proactive messages above are guaranteed to make a sound — whether a notification fires depends entirely on whether the app is in the foreground at the moment the message is delivered:

- **App in the foreground:** no notification at all — you're already looking at the message as it streams in.
- **App in the background or closed:** a system notification is posted on a dedicated channel named **"Alerts"** (**"Avvisi"** on a phone set to Italian: the channel name is an Android string resource and follows the phone's language, not Jenny's). The title starts with the name you gave Jenny (Settings → the bot name; `Jenny` by default) and, after it, what kind of notice it is, in Jenny's language (`agents.defaults.language`): reminders and monitors show `Jenny · ⏰ Reminder · <job name>` (no job name when the job has none), an announcement of a new version shows `Jenny · Update`, a reply delivered in a notebook's chat shows `Jenny · <notebook>`, and anything else uses the plain name. The notification body is the message as plain text — Markdown marks (bold, headings, list bullets, link targets) are removed — collapsed to a single line and capped at **200 characters** (cut off with an ellipsis beyond that).
- Notifications on this channel use high importance (sound and vibration by default), and you can customize or silence that from Android's own per-app notification settings — there is no volume/sound toggle inside Jenny itself. This channel is separate from the silent, persistent "Jenny is running" notification the foreground service keeps up at all times.
- **You can answer from the notification.** An alert carries a **Reply** field — except one from a notebook, whose answer would land in the personal chat instead: what you type there goes to Jenny as an ordinary message in the one conversation, and her answer comes back as a system alert. If she was not running and the reply could not be delivered, a second notification, "Jenny didn't get your message", offers **Send again** with your text kept. The floating mascot has its own bubble; when it already holds a conversation its button reads **Continue in the app** and opens the app on it.
- Two notifications from the same source (e.g. the same reminder firing twice in a row) replace each other rather than stacking — you'll only ever see the latest one for that job. Each notebook has its own notifications, separate from the personal chat's and from the other notebooks'.
- Tapping a notification opens the chat where the message is: the personal conversation, raised over the page you were on, or — for a message delivered in a notebook, a reply or a notebook cron — that notebook, with its board underneath and its chat on top. A notebook deleted in the meantime falls back to the personal chat. Pending Jenny alerts are cleared when their own conversation is actually on screen: tapping one, or coming back to the app while that chat is showing. Opening the app on another page, or on another conversation, leaves them in place.
- **The chat message is always there regardless.** Whether or not a notification actually rang, the reply from a reminder, a monitor, or a completed helper is written into the chat exactly the same way — the notification is only ever an added ping layered on top of a delivery that already happened.
- On Android 13 and newer, posting notifications requires the runtime `POST_NOTIFICATIONS` permission, which the app requests automatically the first time it starts. If you deny it, everything above still happens in chat — you simply never get the ringing/vibrating notification for it.

## Related pages

- Memory and Dream (page using/memory) — notes, and Dream at the close of a conversation (not a scheduled job).
- Notebook board (page using/board) — where a notebook's jobs show, and the `reminders` job that keeps its apps fresh.
- Telegram bridge (page using/telegram) — how proactive deliveries (reminders, monitors) reach a paired Telegram chat.
- Troubleshooting (page using/troubleshooting) — what to check when a reminder never arrives, and how to tell a silent monitor apart from a broken one.
- Slash commands (page using/slash-commands) — full reference for `/stop` and the rest.
- Android permissions (page reference/android-permissions) — the full permission table, including `POST_NOTIFICATIONS` and battery-optimization exemption.
- Configuration reference (page reference/configuration) — `agents.defaults.timezone`, `agents.defaults.maxConcurrentSubagents`, and related keys; the anti-doze knobs are under `power` (page reference/configuration#power).
- Environment variables (page reference/environment-variables) — the `JENNY_*` knobs.
