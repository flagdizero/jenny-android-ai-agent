# Failure map: the phone (Android)

**What it does.** Jenny runs inside an Android app: Kotlin starts the Python gateway,
keeps it alive in the background and gives it the phone's services (notifications,
alarms, location, accessibility).

**Where the state lives.** How each run ended is Android's own record
(`debug action=exits`: crash, ANR, killed for memory, stopped by the user, updated).
Kotlin crashes are written to `logs/crash-kotlin-*.txt`; the app's logcat around an
abnormal exit is saved in `logs/logcat/`. Both are in `debug source=android`. The
phone's settings that matter are in the report's `phone` line.

**Names in the logs.** `jenny.android_entry`, `jenny.runtime.container`,
`jenny.runtime.exits`; in logcat, Kotlin tags such as `GatewayService`,
`AndroidRuntime` (a Java crash), `DEBUG` (a native crash).

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| "Jenny stopped" / restarted by herself | `debug action=exits`: `crash`, `crash_native`, `anr`, `python_crash` | A bug; the trace is in the exit or in `source=android` | What crashed, when, and that it restarted; nothing to do unless it repeats |
| Gone in the background | exits `low_memory`, `freezer`, `excessive_resource_usage` | Android closed her to save memory or battery | Set battery to Unrestricted for Jenny; some phones also need the app locked in recents |
| Home screen reloads after "Clear all" in Recents | exits `user_requested` or `other` at that moment; the version | Up to 2.1.0 a card of Jenny could stay in Recents while she is the launcher, and on Xiaomi/Poco (HyperOS) clearing it closes the whole app; newer versions remove those cards | Update; until then, don't clear Jenny's card. See (page start/launcher-setup) |
| Tapping a card in Recents does nothing (Xiaomi/Poco) | phone line: manufacturer | A HyperOS fault with any launcher other than Xiaomi's own, not Jenny's | Open the app from the Apps page; it doesn't happen with the stock launcher |
| Reminders and replies stop at night | phone line: battery optimisation on, exact alarms off | Doze holds background work | Same; see (page using/troubleshooting) |
| No notifications | phone line: notifications off | Turned off for the app | Turn them on in Android settings |
| Many starts in a day | report: `started N time(s) in the last 24 h` | Crashes, or the system killing her | Read the exits to tell which |
| Normal exits | `user_requested`, `user_stopped`, `package_updated` | The user closed her, or an update | Nothing is wrong |

Jenny says it in the personal chat after an abnormal exit (once a day at most).
