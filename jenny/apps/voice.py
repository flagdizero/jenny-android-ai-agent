"""Un'app che sveglia Jenny: il turno che nasce da un ``say``.

Una funzione che nessuno ha chiamato (un momento che l'app aspettava, un turno, una
scrittura dallo schermo) può tornare ``say``: una delle frasi di ``says``, coi suoi
valori (``jenny/apps/says.py``). Allora nasce un turno nella chat del quaderno, e Jenny
lo scrive all'utente con parole sue. Senza ``say`` il codice ha fatto il suo e il modello
non parte: è per questo che un'app può aspettare cento momenti senza costare un token.

Tre regole, tutte qui:

- **un tetto**: al più :data:`MAX_PER_DAY` turni al giorno per app e quaderno. Un'app
  scritta male, che si sveglia da sola in tondo, si ferma lì, e l'utente lo legge una
  volta in chat;
- **di notte tace**: dalle 22 alle 7 il turno si scrive in chat senza far suonare il
  telefono, a meno che l'app non dica ``ring`` (la sveglia del volo delle 5);
- **un guasto si dice**: una funzione che fallisce quando toccava a lei non resta un
  silenzio (:func:`tell_failure`).

Il bus e la consegna li lega il composition root (:func:`bind`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.apps.manifest import LoadedApp
from jenny.apps.summary_view import run_dir
from jenny.utils.path import read_json_dict, write_json

MAX_PER_DAY = 40
VOICE_FILE = "voice.json"
# Le ore in cui un turno nato dall'orologio non fa suonare il telefono (ora dell'utente).
QUIET_FROM, QUIET_TO = 22, 7
# Nei metadati del turno: la consegna non suona (``runtime/notifier.py``).
NO_ALERT_META = "_no_alert"

_bus: Any = None
_say_in_chat: Callable[..., Awaitable[None]] | None = None


def bind(*, bus: Any = None, say_in_chat: Callable[..., Awaitable[None]] | None = None) -> None:
    global _bus, _say_in_chat
    _bus = bus
    _say_in_chat = say_in_chat


def is_night(now: datetime) -> bool:
    """*now* (ora dell'utente) cade nelle ore di silenzio."""
    return now.hour >= QUIET_FROM or now.hour < QUIET_TO


def _home(workspace: Path, app: LoadedApp, notebook: str | None) -> Path | None:
    from jenny.apps.data_home import readings_dir

    return readings_dir(workspace, app, notebook)


def take_turn(home: Path, now: datetime) -> str:
    """Conta un turno di oggi per l'app in *home*: ``ok``, ``last`` (è l'ultimo che il
    tetto concede: da qui in poi tace) o ``over``."""
    path = run_dir(home) / VOICE_FILE
    data = read_json_dict(path)
    day = now.date().isoformat()
    count = int(data.get("n") or 0) if data.get("day") == day else 0
    if count >= MAX_PER_DAY:
        return "over"
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"day": day, "n": count + 1})
    return "last" if count + 1 >= MAX_PER_DAY else "ok"


def prompt(app: LoadedApp, text: str, *, cron: bool = False, arrived: bool = False,
           minutes_late: int = 0) -> str:
    """Il testo del turno: di chi è, e la frase dell'app. *arrived*: il job è un arrivo
    in un posto, non un'ora; *minutes_late*: da quanto, se la consegna è in ritardo."""
    from jenny.utils.prompt_templates import render_template

    assert app.manifest is not None
    return render_template("agent/app_say.md", strip=True, app=app.manifest.name,
                           text=text, cron=cron, arrived=arrived, minutes_late=minutes_late)


def metadata(now: datetime, *, ring: bool) -> dict[str, Any]:
    return {NO_ALERT_META: True} if is_night(now) and not ring else {}


async def _chat(workspace: Path, notebook: str | None) -> tuple[str, str]:
    from jenny.session.places import main_place, notebook_place

    place = notebook_place(workspace, notebook) if notebook else None
    place = place or main_place(workspace)
    return place.session_key, place.chat_id


async def say(workspace: Path, app: LoadedApp, notebook: str | None, text: str, *,
              ring: bool = False, now: datetime | None = None) -> bool:
    """Apre un turno nella chat del quaderno con la frase *text* (già resa).

    Per una funzione partita da un evento che non è un job (un turno, una scrittura
    dallo schermo, l'orologio): un job dello scheduler il suo turno ce l'ha già
    (``jenny/apps/hooks.py``). ``False`` se il turno non nasce: niente bus, o il tetto.
    """
    from jenny.apps.wants import user_tz

    home = _home(workspace, app, notebook)
    current = now or datetime.now(user_tz())
    if _bus is None or home is None:
        return False
    took = take_turn(home, current)
    if took == "over":
        return False
    from jenny.bus.events import InboundMessage
    from jenny.session.history_meta import APP_DONE_EVENT, INJECTED_EVENT_META

    key, chat_id = await _chat(workspace, notebook)
    try:
        await _bus.publish_inbound(InboundMessage(
            channel="system", sender_id="app", chat_id=f"websocket:{chat_id}",
            content=prompt(app, text), session_key_override=key,
            metadata={INJECTED_EVENT_META: APP_DONE_EVENT, **metadata(current, ring=ring)}))
    except Exception:  # noqa: BLE001 — un turno mancato non è un guasto della funzione
        logger.exception("apps: {} could not wake Jenny in {}", app.slug, notebook)
        return False
    if took == "last":
        await tell_user(workspace, notebook, "apps.too_many_wakes",
                        app=_name(app), count=MAX_PER_DAY)
    return True


async def heard(workspace: Path, notebook: str, text: str, *, origin: str,
                thread: str | None = None) -> bool:
    """L'utente ha risposto a una notifica di *notebook*, senza aprirlo.

    Un'app che conduce la si incontra dalle notifiche: «fatto il check-in?», «com'è
    andata oggi?». La risposta scritta lì cadrebbe nella chat personale, dove Jenny non
    ha né la domanda né l'app davanti. Qui entra nella chat del quaderno: la frase
    compare come una bolla dell'utente, e Jenny si sveglia lì con la guida dell'app,
    come per un messaggio scritto in quella chat. *thread* è il tag della notifica: la
    risposta torna su quella. È un messaggio dell'utente: non conta nel tetto dei turni
    dell'app.

    ``False`` se nessuna app conduce il quaderno: allora la frase segue la strada di
    sempre, verso la chat personale.
    """
    from jenny.apps.conduct import conductor
    from jenny.session.places import notebook_place

    place = notebook_place(workspace, notebook) if notebook else None
    if _bus is None or place is None:
        return False
    app = conductor(workspace, place.root)
    if app is None or app.broken or app.manifest is None:
        return False
    from jenny.bus.events import WEBSOCKET_CHANNEL, InboundMessage, OutboundMessage
    from jenny.runtime.native_input import NATIVE_THREAD_KEY
    from jenny.session.history_meta import APP_DONE_EVENT, INJECTED_EVENT_META
    from jenny.utils.prompt_templates import render_template

    await _bus.publish_outbound(OutboundMessage(
        channel=WEBSOCKET_CHANNEL, chat_id=place.chat_id, content=text,
        metadata={"_user_echo": True, "origin_channel": origin}))
    meta: dict[str, Any] = {INJECTED_EVENT_META: APP_DONE_EVENT}
    if thread:
        meta[NATIVE_THREAD_KEY] = thread
    await _bus.publish_inbound(InboundMessage(
        channel="system", sender_id="app", chat_id=f"websocket:{place.chat_id}",
        content=render_template("agent/app_reply.md", strip=True, app=app.manifest.name,
                                text=text),
        session_key_override=place.session_key, metadata=meta))
    return True


def _name(app: LoadedApp) -> str:
    return app.manifest.name if app.manifest is not None else app.slug


async def tell_user(workspace: Path, notebook: str | None, key: str, **fields: Any) -> bool:
    """Una frase del codice nella chat del quaderno: senza notifica, resta lì."""
    if _say_in_chat is None:
        return False
    from jenny.runtime.user_text import say as user_say

    _key, chat_id = await _chat(workspace, notebook)
    try:
        await _say_in_chat(chat_id, user_say(key, **fields))
    except Exception:  # noqa: BLE001 — l'avviso è una cortesia
        logger.exception("apps: could not tell the user ({}) in {}", key, notebook)
        return False
    return True


async def tell_failure(workspace: Path, app: LoadedApp, notebook: str | None,
                       what: str) -> bool:
    """L'app non ha risposto quando toccava a lei: l'utente lo legge in chat."""
    return await tell_user(workspace, notebook, "apps.event_failed", app=_name(app), what=what)
