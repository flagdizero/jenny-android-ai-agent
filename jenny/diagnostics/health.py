"""Il rapporto di salute: quel che Jenny guarda per primo quando qualcosa non va.

``debug action=report`` mette in fila un controllo per sottosistema e dice, per
ognuno, se va (``ok``), se c'è qualcosa da guardare (``attention``) o se è rotto
(``fault``), con dove cercare dopo. I controlli **leggono solo** oggetti che
esistono già (il cron, gli aiutanti, i piani, il collegamento con le altre
Jenny, i file di log, il telefono): nessuno scrive, nessuno chiama il modello.

Il registro lo riempie il container (``runtime/container.py``), che ha in mano
gli oggetti; un'estensione aggiunge i suoi con ``Extension.health_checks``
(``jenny/extensions.py``) senza che il core la nomini. Ogni controllo ha
:data:`CHECK_TIMEOUT_S` e un ``try``: uno lento o rotto diventa una riga del
rapporto, non un rapporto mancato.

Fuori dal telefono (o prima che il container parta) il registro è vuoto e il
tool usa :func:`basic_checks`, che leggono solo i file di log.
"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LEVELS = ("ok", "attention", "fault")
CHECK_TIMEOUT_S = 2.0
DAY_S = 86_400


@dataclass(frozen=True)
class Finding:
    """Una riga del rapporto."""

    level: str
    text: str
    #: Dove guardare dopo: un'azione di ``debug`` o un posto dell'app.
    where: str = ""


Check = Callable[[], Awaitable[list[Finding]]]

_CHECKS: dict[str, Check] = {}


def register(name: str, check: Check) -> None:
    """Aggiunge (o sostituisce) il controllo *name*."""
    _CHECKS[name] = check


def clear() -> None:
    """Svuota il registro (un container nuovo, o un test)."""
    _CHECKS.clear()


def registered() -> dict[str, Check]:
    return dict(_CHECKS)


async def _run_one(name: str, check: Check, timeout: float) -> list[Finding]:
    try:
        found = await asyncio.wait_for(check(), timeout)
    except asyncio.TimeoutError:
        return [Finding("attention", f"the check did not answer within {timeout:g} s")]
    except Exception as exc:  # noqa: BLE001 — un controllo rotto è una riga, non un buco
        from jenny.security.redact import redact

        return [Finding("attention", redact(f"the check itself failed: "
                                            f"{type(exc).__name__}: {exc}")[:300])]
    return [f for f in (found or []) if isinstance(f, Finding)]


async def run_checks(
    checks: dict[str, Check] | None = None, *, timeout: float = CHECK_TIMEOUT_S,
) -> list[tuple[str, list[Finding]]]:
    """Esegue i controlli in parallelo; torna ``(nome, righe)`` nell'ordine del registro."""
    chosen = registered() if checks is None else checks
    names = list(chosen)
    results = await asyncio.gather(*(_run_one(n, chosen[n], timeout) for n in names))
    return list(zip(names, results, strict=True))


_MARK = {"fault": "FAULT", "attention": "LOOK ", "ok": "ok   "}


def render(results: list[tuple[str, list[Finding]]], *, now: float | None = None) -> str:
    """Il rapporto come testo per il modello: prima i guasti, poi il resto."""
    now = time.time() if now is None else now
    counts = Counter(f.level for _n, found in results for f in found)
    head = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    summary = (
        f"{counts['fault']} fault(s), {counts['attention']} thing(s) to look at"
        if counts["fault"] or counts["attention"] else "nothing wrong found"
    )
    lines = [f"Health report, {head}: {summary}."]
    quiet: list[str] = []
    for level in ("fault", "attention", "ok"):
        for name, found in results:
            for f in found:
                if f.level != level:
                    continue
                line = f"{_MARK[level]} {name}: {f.text}"
                if f.where and level != "ok":
                    line += f"  → {f.where}"
                lines.append(line)
    for name, found in results:
        if not found:
            quiet.append(name)
    if quiet:
        lines.append(f"(nothing to say: {', '.join(quiet)})")
    lines.append(
        "A finding is a lead, not a verdict: check it in the logs (read, grep) before "
        "telling the user the cause."
    )
    return "\n".join(lines)


def _hm(stamp: float, now: float) -> str:
    when, today = time.localtime(stamp), time.localtime(now)
    if (when.tm_year, when.tm_yday) == (today.tm_year, today.tm_yday):
        return time.strftime("%H:%M", when)
    return time.strftime("%d/%m %H:%M", when)


def _short(text: Any, limit: int = 160) -> str:
    one = " ".join(str(text or "").split())
    return one if len(one) <= limit else one[: limit - 1] + "…"


# ---------------------------------------------------------------------------
# I controlli
# ---------------------------------------------------------------------------


def life_check(logs_dir: Path | None, *, now: Callable[[], float] = time.time) -> Check:
    """Versione, avvii nelle ultime 24 h, uscite anomale (``logs/exits.jsonl``)."""

    async def run() -> list[Finding]:
        from jenny import __version__
        from jenny.diagnostics import logfiles
        from jenny.runtime.exits import ABNORMAL, describe, read_exits

        t = now()
        out: list[Finding] = []
        boots = 0
        if logs_dir is not None:
            lines = await asyncio.to_thread(logfiles.read_source, logs_dir, "jenny")
            for line in lines:
                if " - BOOT jenny " in line:
                    stamp, _level = logfiles.parse_line(line)
                    if stamp is not None and t - stamp < DAY_S:
                        boots += 1
        text = f"Jenny {__version__}"
        if boots:
            text += f", started {boots} time(s) in the last 24 h"
        out.append(Finding("attention" if boots >= 4 else "ok", text,
                           "debug action=exits" if boots >= 4 else ""))
        if logs_dir is None:
            return out
        rows = await asyncio.to_thread(read_exits, logs_dir)
        bad = [r for r in rows if r.get("reason") in ABNORMAL
               and t - float(r["timestamp"]) / 1000 < 7 * DAY_S]
        for row in bad[-3:]:
            recent = t - float(row["timestamp"]) / 1000 < DAY_S
            out.append(Finding("fault" if recent else "attention",
                               "a run ended abnormally: " + _short(describe(row), 200),
                               "debug action=exits; debug action=grep source=android"))
        return out

    return run


def provider_check(*, now: Callable[[], float] = time.time) -> Check:
    """Le chiamate al modello finite male (dopo i tentativi) in questo processo."""

    async def run() -> list[Finding]:
        from jenny.providers.base import last_ok_at, recent_errors

        t = now()
        errors = [e for e in recent_errors() if t - e["at"] < DAY_S]
        if not errors:
            return [Finding("ok", "no failed model call since this start")]
        last = errors[-1]
        what = _short(f"{last['kind'] or 'error'}: {last['text']}", 200)
        if last["at"] > last_ok_at() and t - last["at"] < 3600:
            return [Finding("fault",
                            f"the last model call failed at {_hm(last['at'], t)} "
                            f"({last['model'] or 'model'}) — {what}",
                            "debug action=grep source=errors pattern=LLM")]
        return [Finding("attention",
                        f"{len(errors)} model call(s) failed in the last 24 h, the last at "
                        f"{_hm(last['at'], t)} — {what}; later calls worked",
                        "debug action=grep source=errors pattern=LLM")]

    return run


def tools_check(get_agent: Callable[[], Any]) -> Check:
    """I tool spenti all'avvio (``ToolLoader.failures``)."""

    async def run() -> list[Finding]:
        agent = get_agent()
        if agent is None:
            return [Finding("attention", "the agent is not running (no model configured yet?)")]
        failures = list(getattr(agent, "tool_load_failures", None) or [])
        return [
            Finding("fault",
                    f"tool {f.tool} is off for this run ({f.stage} failed: "
                    f"{_short(f.error, 160)})",
                    "debug action=grep source=errors pattern=" + str(f.tool))
            for f in failures
        ]

    return run


def reminders_check(
    get_cron: Callable[[], Any], *, now: Callable[[], float] = time.time,
    late_after_s: float = 15 * 60,
) -> Check:
    """Promemoria: l'ultimo giro fallito, quelli in ritardo, i troppi risvegli."""

    async def run() -> list[Finding]:
        from jenny.cron.types import job_display_name
        from jenny.webui.cron_api import WAKES_ALERT, WAKES_WINDOW_MS

        cron = get_cron()
        if cron is None:
            return [Finding("attention", "the scheduler is not running")]
        t = now()
        t_ms = int(t * 1000)
        out: list[Finding] = []
        jobs = cron.list_jobs(include_disabled=False)
        for job in jobs:
            name = job_display_name(job)
            system = job.payload.kind == "system_event"
            state = job.state
            if state.last_status == "error":
                when = _hm((state.last_run_at_ms or 0) / 1000, t) if state.last_run_at_ms else "?"
                out.append(Finding(
                    "attention" if system else "fault",
                    f"{'system job' if system else 'reminder'} '{name}' failed at {when}: "
                    f"{_short(state.last_error, 160)}",
                    f"debug action=grep pattern={job.id}"))
            nxt = state.next_run_at_ms
            if nxt and t_ms - nxt > late_after_s * 1000:
                out.append(Finding(
                    "attention",
                    f"'{name}' should have run at {_hm(nxt / 1000, t)} and has not yet "
                    "(the phone may be holding Jenny back)",
                    "debug action=report (phone); debug action=grep pattern=cron"))
            if state.consecutive_could_not_check >= 3:
                out.append(Finding(
                    "attention",
                    f"check '{name}' could not look {state.consecutive_could_not_check} "
                    "times in a row", f"debug action=grep pattern={job.id}"))
        try:
            wakes = cron.wakes(t_ms - WAKES_WINDOW_MS)
        except Exception:  # noqa: BLE001 — uno store senza la tabella non ferma il resto
            wakes = []
        total = sum(int(w.get("n") or 0) for w in wakes)
        if total > WAKES_ALERT:
            top = ", ".join(f"'{w.get('name') or w.get('job_id')}' ×{w.get('n')}"
                            for w in wakes[:3])
            out.append(Finding("attention",
                               f"scheduled jobs woke the model {total} times in 24 h ({top})",
                               "the cron tool: list"))
        if not out:
            user = sum(1 for j in jobs if j.payload.kind != "system_event")
            out.append(Finding("ok", f"{user} reminder(s) on, none failing or late"))
        return out

    return run


_HELPER_BAD = ("failed", "stalled", "budget")


def helpers_check(get_agent: Callable[[], Any], *, now: Callable[[], float] = time.time) -> Check:
    """Gli aiutanti finiti male nelle ultime 24 h."""

    async def run() -> list[Finding]:
        agent = get_agent()
        manager = getattr(agent, "subagents", None) if agent is not None else None
        if manager is None:
            return []
        t = now()
        records = await asyncio.to_thread(manager.list_records)
        bad = [r for r in records if r.state in _HELPER_BAD and t - r.ended_at < DAY_S]
        out = []
        for r in bad[-5:]:
            label = getattr(r.spec, "label", "") or r.lineage_id
            why = r.error or r.stop_reason or r.state
            out.append(Finding("attention",
                               f"helper '{_short(label, 60)}' ended {r.state} at "
                               f"{_hm(r.ended_at, t)}: {_short(why, 160)}",
                               "the subagent tools; debug action=grep pattern=" + r.lineage_id))
        return out

    return run


def plans_check(get_plans: Callable[[], Any]) -> Check:
    """I piani fermi su qualcosa."""

    async def run() -> list[Finding]:
        store = get_plans()
        if store is None:
            return []
        plans = await asyncio.to_thread(store.list_all)
        out = []
        for plan in plans:
            if plan.status != "blocked":
                continue
            blocked = plan.blocked or {}
            why = blocked.get("kind") or "?"
            detail = blocked.get("reason") or blocked.get("message") or ""
            out.append(Finding("attention",
                               f"plan '{_short(plan.title, 60)}' is blocked ({why})"
                               + (f": {_short(detail, 140)}" if detail else ""),
                               "the plan card in its chat"))
        return out

    return run


def peers_check(get_link: Callable[[], Any], *, now: Callable[[], float] = time.time) -> Check:
    """Le altre Jenny: messaggi che non partono."""

    async def run() -> list[Finding]:
        link = get_link()
        if link is None:
            return []
        status = await link.status()
        t = now()
        out = []
        for peer in status.get("peers") or []:
            queued = int(peer.get("queued") or 0)
            error = peer.get("last_error") or ""
            if queued and error:
                seen = peer.get("last_seen_ms") or 0
                since = f", last reached {_hm(seen / 1000, t)}" if seen else ", never reached"
                out.append(Finding("attention",
                                   f"{queued} message(s) waiting for {peer.get('name')}"
                                   f"{since}: {_short(error, 120)}",
                                   "debug action=grep pattern=peers"))
        return out

    return run


def dream_check() -> Check:
    """I luoghi che Dream non riesce a mettere in ordine."""

    async def run() -> list[Finding]:
        from jenny.agent.dream import failing_places

        return [
            Finding("attention" if n < 3 else "fault",
                    f"putting {place} in order failed {n} time(s) in a row",
                    "debug action=grep source=errors pattern=dream")
            for place, n in sorted(failing_places().items())
        ]

    return run


#: Sotto questo spazio libero il telefono non salva più (database, snapshot, log).
LOW_SPACE_FAULT = 300 * 1024 * 1024
LOW_SPACE_ATTENTION = 1024 * 1024 * 1024


def storage_check(root: Path | None) -> Check:
    """Lo spazio libero dove Jenny scrive."""

    async def run() -> list[Finding]:
        if root is None:
            return []
        usage = await asyncio.to_thread(shutil.disk_usage, root)
        free_mb = usage.free // (1024 * 1024)
        if usage.free < LOW_SPACE_FAULT:
            return [Finding("fault", f"only {free_mb} MB free: saving can fail",
                            "tell the user to free some space")]
        if usage.free < LOW_SPACE_ATTENTION:
            return [Finding("attention", f"{free_mb} MB free", "")]
        return [Finding("ok", f"{free_mb // 1024} GB free")]

    return run


def phone_check() -> Check:
    """Lo stato del telefono che conta per Jenny (``DiagnosticsBridge.health``)."""

    async def run() -> list[Finding]:
        from jenny.runtime.exits import device_health

        health = await device_health()
        if not health:
            return []
        out = []
        if health.get("notifications") is False:
            out.append(Finding("fault", "notifications are off for Jenny: reminders and "
                                        "alerts cannot reach the user",
                               "Android settings → Apps → Jenny → Notifications"))
        if health.get("battery_exempt") is False:
            out.append(Finding("attention", "battery optimisation is on for Jenny: Android may "
                                            "delay reminders and stop her in the background",
                               "Android settings → Battery → Jenny → Unrestricted"))
        if health.get("exact_alarms") is False:
            out.append(Finding("attention", "exact alarms are not allowed: reminders can run "
                                            "minutes late",
                               "Android settings → Apps → Jenny → Alarms & reminders"))
        acc = health.get("accessibility") or {}
        parts = [
            f"Android {health.get('release')} (API {health.get('sdk')})",
            f"{health.get('device')}",
            f"app {health.get('app_version')}",
            f"screen reading {'on' if acc.get('screen') else 'off'}",
            f"phone use {'on' if acc.get('hands') else 'off'}",
            f"floating Jenny {'allowed' if health.get('overlay') else 'not allowed'}",
            f"location {'allowed' if health.get('location') else 'not allowed'}",
        ]
        out.append(Finding("ok", ", ".join(parts)))
        return out

    return run


#: Quanti moduli si nominano fra quelli con errori.
TOP_MODULES = 5


def errors_check(logs_dir: Path | None, *, now: Callable[[], float] = time.time) -> Check:
    """Gli ERROR delle ultime 24 h in ``errors.log``, per modulo."""

    async def run() -> list[Finding]:
        from jenny.diagnostics import logfiles

        if logs_dir is None:
            return []
        t = now()
        lines = await asyncio.to_thread(logfiles.read_source, logs_dir, "errors")
        errors: Counter[str] = Counter()
        warnings = 0
        last: dict[str, str] = {}
        for line in lines:
            stamp, level = logfiles.parse_line(line)
            if stamp is None or t - stamp >= DAY_S:
                continue
            if level == "WARNING":
                warnings += 1
                continue
            if level not in ("ERROR", "CRITICAL"):
                continue
            where, _sep, message = line.partition(" - ")
            module = where.rsplit("|", 1)[-1].strip().split(":", 1)[0]
            errors[module] += 1
            last[module] = message
        if not errors:
            return [Finding("ok", f"no errors in the last 24 h ({warnings} warning(s))")]
        out = []
        for module, n in errors.most_common(TOP_MODULES):
            out.append(Finding("attention",
                               f"{n} error(s) from {module} in 24 h, the last: "
                               f"{_short(last[module], 160)}",
                               f"debug action=grep source=errors pattern={module}"))
        rest = len(errors) - TOP_MODULES
        if rest > 0:
            out.append(Finding("attention", f"and errors from {rest} more module(s)",
                               "debug action=read source=errors"))
        return out

    return run


def basic_checks(logs_dir: Path | None) -> dict[str, Check]:
    """I controlli che bastano i file di log: per quando il registro è vuoto."""
    return {
        "life": life_check(logs_dir),
        "model": provider_check(),
        "errors": errors_check(logs_dir),
        "storage": storage_check(logs_dir if logs_dir and logs_dir.exists() else None),
    }


async def report(logs_dir: Path | None) -> str:
    """Il testo di ``debug action=report``."""
    checks = registered() or basic_checks(logs_dir)
    return render(await run_checks(checks))
