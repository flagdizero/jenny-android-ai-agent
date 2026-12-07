"""Una funzione in background ha finito: sveglia Jenny, se la funzione lo chiede.

``"background": true`` fa tornare subito la chiamata; con ``"wake": true`` alla
fine nasce un turno nella chat da cui la funzione è partita (quella del quaderno
per un'app di quaderno, la personale altrimenti), con quel che la funzione ha
tornato. Senza ``wake`` l'esito lo dicono lo stato dell'app e lo schermo.

Il manifest non concede ``wake`` a una funzione che va in rete
(``manifest._parse_function``): quel che arriva da fuori non apre un turno da sé.

Il bus lo lega il composition root (:func:`set_bus`); senza, non si sveglia nessuno.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

# Quanto del risultato entra nel turno: il resto Jenny lo legge dall'app.
MAX_TEXT = 600
_bus: Any = None


def set_bus(bus: Any) -> None:
    global _bus
    _bus = bus


def summary(result: Any) -> str:
    """Il risultato di una funzione in una riga, per il turno che sveglia Jenny."""
    try:
        text = json.dumps(result, ensure_ascii=False)
    except (TypeError, ValueError):
        return ""
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT - 1] + "…"


async def wake(workspace: Path, app_name: str, fn: str, *, ok: bool, text: str,
               notebook: str | None, session_key: str | None = None) -> bool:
    """Apre il turno. ``False`` se non c'è un bus."""
    if _bus is None:
        return False
    from jenny.bus.events import InboundMessage
    from jenny.session.history_meta import APP_DONE_EVENT, INJECTED_EVENT_META
    from jenny.session.places import main_place, notebook_place, place_of_session
    from jenny.utils.prompt_templates import render_template

    # La chat del posto: il quaderno dell'app, o quello da cui la funzione è partita;
    # da qualunque altra parte (un job, un aiutante) la personale.
    place = notebook_place(workspace, notebook) if notebook else None
    place = place or place_of_session(workspace, session_key) or main_place(workspace)
    key, chat_id = place.session_key, place.chat_id
    try:
        prompt = render_template("agent/app_done.md", strip=True, app=app_name, fn=fn, ok=ok,
                                 text=" ".join(text.split())[:MAX_TEXT])
        await _bus.publish_inbound(InboundMessage(
            channel="system", sender_id="app", chat_id=f"websocket:{chat_id}", content=prompt,
            session_key_override=key, metadata={INJECTED_EVENT_META: APP_DONE_EVENT}))
    except Exception:  # noqa: BLE001 — un risveglio mancato non è un guasto della funzione
        logger.exception("apps: could not wake Jenny after {}", fn)
        return False
    return True
