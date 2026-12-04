"""Dopo un crash, Jenny lo dice da sola: una riga nella chat personale.

Decisione dell'utente del 04/12/2026: «sì, una riga al primo messaggio». La riga
è costruita dal codice (``runtime/user_text.py``), mai dal modello, e arriva come
l'avviso di ``changed_notice``: nella chat, senza notifica né Telegram
(``ChannelDeliverer.say_in_chat``), al primo lavoro del cron dopo l'avvio.

**Non diventa rumore.** Su Android il processo lo chiude quasi sempre il sistema
(memoria, un aggiornamento, l'utente che ferma l'app): quelle uscite non si dicono.
Si parla solo per i guasti (:data:`jenny.runtime.exits.ABNORMAL`: crash Java o
nativo, ANR, avvio fallito, crash del gateway Python), al massimo **una volta al
giorno**: se ce ne sono stati altri nel frattempo, la riga dopo li riassume.

Cosa è stato detto sta in ``cron_meta`` (``crash_notice``): l'ora dell'ultima uscita
raccontata e quella dell'ultimo messaggio. Una prima installazione parte dalle
uscite di adesso, non da quelle di sempre.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from loguru import logger

META_KEY = "crash_notice"
DAY_S = 86_400
#: Un guasto più vecchio di così non si racconta più: l'utente ha già visto Jenny
#: tornare, e una riga su una cosa di dieci giorni fa confonde.
MAX_AGE_S = 3 * DAY_S


def _state(cron: Any) -> dict[str, float] | None:
    raw = cron.meta(META_KEY)
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    return {"until": float(data.get("until") or 0), "said": float(data.get("said") or 0)}


def _save(cron: Any, until_ms: float, said_s: float) -> None:
    cron.set_meta(META_KEY, json.dumps({"until": until_ms, "said": said_s}))


def _when(stamp_ms: float, now: float) -> str:
    when = time.localtime(stamp_ms / 1000)
    today = time.localtime(now)
    if when.tm_yday == today.tm_yday and when.tm_year == today.tm_year:
        return time.strftime("%H:%M", when)
    return time.strftime("%d/%m %H:%M", when)


def notice_text(rows: list[dict[str, Any]], now: float, language: str | None = None) -> str:
    """La riga per *rows* (uscite anomale, dalla più vecchia)."""
    from jenny.runtime.user_text import say

    reasons: list[str] = []
    for row in rows:
        name = say(f"crash.reason.{row.get('reason')}", language)
        if name not in reasons:
            reasons.append(name)
    what = ", ".join(reasons)
    if len(rows) == 1:
        return say("crash.one", language, when=_when(rows[0]["timestamp"], now), what=what)
    return say("crash.many", language, since=_when(rows[0]["timestamp"], now),
               count=len(rows), what=what)


def pending(
    rows: list[dict[str, Any]], state: dict[str, float] | None, now: float
) -> list[dict[str, Any]]:
    """Le uscite anomale ancora da dire (dalla più vecchia), o ``[]`` se non è il momento."""
    from jenny.runtime.exits import ABNORMAL

    if state is None:
        return []
    if now - state["said"] < DAY_S:
        return []
    oldest_ms = (now - MAX_AGE_S) * 1000
    return [
        r for r in rows
        if r.get("reason") in ABNORMAL
        and float(r["timestamp"]) > state["until"]
        and float(r["timestamp"]) >= oldest_ms
    ]


async def announce_crashes(
    agent: Any, workspace: Path, cron: Any, logs_dir: Path | None, *, now: float | None = None,
) -> bool:
    """Dice i guasti nuovi, se è il momento. Torna se ha parlato. Non solleva sul resto.

    Se la consegna solleva, niente si segna: si riprova al prossimo avvio.
    """
    from jenny.runtime.exits import collect_exits, read_exits

    if logs_dir is None:
        return False
    now = time.time() if now is None else now
    await collect_exits(logs_dir)
    rows = read_exits(logs_dir)
    state = _state(cron)
    if state is None:
        # Prima volta: si parte da adesso, il passato non si racconta. Mai oltre
        # adesso: un'uscita con l'ora nel futuro (l'orologio del telefono spostato
        # avanti e poi rimesso, come su jenny_s22) avrebbe zittito ogni guasto fino
        # a quella data.
        latest = max((float(r["timestamp"]) for r in rows), default=now * 1000)
        _save(cron, min(latest, now * 1000), 0.0)
        return False
    todo = pending(rows, state, now)
    if not todo:
        return False
    say_in_chat = getattr(agent, "say_in_chat", None)
    if say_in_chat is None:
        return False
    from jenny.session.places import main_place

    await say_in_chat(main_place(workspace).chat_id, notice_text(todo, now))
    _save(cron, max(float(r["timestamp"]) for r in todo), now)
    logger.info("crash notice delivered ({} abnormal exits)", len(todo))
    return True
