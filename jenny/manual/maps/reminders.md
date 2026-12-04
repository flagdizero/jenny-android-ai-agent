# Failure map: reminders and scheduled jobs

**What it does.** Everything Jenny does later is a job of the scheduler: one-time
reminders, recurring ones, checks (`monitor` jobs that stay quiet unless something
changed), arrivals at a place (`zone` jobs) and Jenny's own system jobs. A job that
wakes the model runs a turn in its own session (`cron:<job id>`).

**Where the state lives.** The jobs are rows of `state.sqlite` (table `cron_jobs`);
each keeps `last_status` (`ok`, `error`, `skipped`, `silenced`), `last_error`,
`next_run_at_ms` and its run history. Every model turn a job started is a row of
`cron_wakes`. The `cron` tool lists them; `debug action=report` names the failing and
the late ones.

**Names in the logs.** `jenny.cron.service`, `jenny.runtime.cron_dispatch`,
`jenny.cron.zone_watch`.

| Symptom | Look for | Likely cause | Tell the user |
|---|---|---|---|
| A reminder did not fire at all | `Cron: executing job '<name>'` near the time; `debug action=exits` around it | No line: the phone held Jenny back (Doze, battery optimisation, Jenny stopped by the system). Check the phone line of the report | Allow Jenny to run unrestricted (battery) and allow exact alarms; reminders come late, not lost, otherwise |
| It fired, but the user did not see it | `Cron: job '<name>' completed` near the time, then `no active subscribers for chat_id=project:<name>` | It ran and answered in the notebook's chat, where the user was not looking; the notification may have been missed or notifications are off | It is in the notebook's chat; see (page maps/delivery) |
| It fired late | `Cron: executing job` with a time after `next_run_at_ms` | The phone woke Jenny late; exact alarms off | Same as above; late by minutes is Android saving battery |
| It fired but said nothing | `Cron: job '<name>' completed silently` | A `monitor` job found nothing new: that is its normal outcome | Nothing is broken; the check runs and stays quiet until something changes |
| It failed | `Cron: job '<name>' failed` with a traceback; `last_error` in the report | The turn crashed, the model call failed, or a tool it used failed | Say what failed in plain words; offer to run it now |
| Skipped | `Cron: job '<name>' skipped: <reason>`, `skipped job '<name>' - no provider configured` | No model configured, or the job's place is gone | Configure the model, or move/recreate the job |
| A check says it could not look | `consecutive_could_not_check` in the report | The page or service it checks did not answer | Say since when, and what it checks |
| Too many wake-ups | report: `scheduled jobs woke the model N times` | A recurring job too frequent, often created by another job | Propose to slow it down or end it (`schedule.until_ms`) |
| Wrong hour after a trip | `Cron: timezone <a> -> <b>, N job(s) moved` | Jobs keep their wall-clock time in the new zone, by design | Times follow the phone's clock where it is now |

Zone jobs: `Cron: arrived in zone '<name>'` is the arrival. No such line while the
user was there: location permission off, or the position never came close enough.
