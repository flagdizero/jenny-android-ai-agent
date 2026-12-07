"""Il loop e le app che sentono i turni: i tre punti in cui si toccano.

``AgentLoop`` chiama solo queste funzioni, una riga ciascuna, così il loop non sa
niente di eventi, funzioni e righe delle app:

- :func:`turn_ended`, a fine turno: un turno
  dell'utente in un quaderno è un evento ``turn`` (``jenny/apps/events.py``);
- :func:`settle`, prima di costruire il turno dopo: aspetta le funzioni partite;
- :func:`runtime_lines`, nelle righe del turno: quel che le app dicono a Jenny
  (``jenny/apps/tell.py``);
- :func:`asides`: i tool il cui testo d'accompagnamento, in questa chat, non è per
  l'utente.

Il quaderno si ricava dalla chiave della sessione: ``project:<nome>`` per la chat del
quaderno, ``cron:nb:<nome>/<job>`` per un job del quaderno che gira fuori dalla chat.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from loguru import logger


def notebook_of(workspace: Path, session_key: str | None) -> str | None:
    """Il quaderno di una sessione (la sua chat, un suo job, una passata di Dream), o
    ``None``: il posto lo dice ``session/places.py``, l'unica risposta a «dove sono»."""
    from jenny.session.places import place_of_session

    place = place_of_session(workspace, session_key)
    return place.name if place is not None and place.is_notebook else None


def _chat_notebook(workspace: Path, session_key: str) -> str | None:
    """Il quaderno se *session_key* è proprio la sua chat (non un job, non Dream)."""
    from jenny.session.places import place_of_session

    place = place_of_session(workspace, session_key)
    if place is None or not place.is_notebook or place.session_key != session_key:
        return None
    return place.name


def asides(workspace: Path, session_key: str | None) -> frozenset[str]:
    """I tool il cui testo d'accompagnamento non va all'utente, in questa chat.

    Nella chat di un quaderno che un'app conduce, ``use_app``: quel che il modello scrive
    accanto a un salvataggio («Saving that, one sec.») è una nota a se stesso, spesso in
    un'altra lingua. Fuori di lì niente, e il testo esce a pezzi come sempre
    (``AgentProgressHook._hold_text_for``).
    """
    if not session_key:
        return frozenset()
    try:
        notebook = _chat_notebook(Path(workspace), session_key)
        if not notebook:
            return frozenset()
        from jenny.agent.tools.app_actions import USE_APP_TOOL
        from jenny.apps.conduct import conductor
        from jenny.session.places import place_of_session

        place = place_of_session(Path(workspace), session_key)
        running = place is not None and conductor(Path(workspace), place.root) is not None
    except Exception:  # noqa: BLE001 — un'app illeggibile non ferma il turno
        return frozenset()
    return frozenset({USE_APP_TOOL}) if running else frozenset()


def turn_ended(workspace: Path, session_key: str, metadata: Mapping[str, Any] | None) -> None:
    """Un turno della chat di un quaderno è finito: un evento ``turn``.

    Solo i turni dell'utente: un job (il controllo serale, la seduta fissa che chiede «ti
    va?») non è uno scambio, e non conta. Un errore qui si scrive nel log e basta: un'app
    non deve mai far cadere la fine di un turno.
    """
    from jenny.cron.session_turns import is_cron_turn

    if is_cron_turn(dict(metadata or {})):
        return
    notebook = _chat_notebook(Path(workspace), session_key)
    if not notebook:
        return
    try:
        from jenny.apps.events import fire

        fire(Path(workspace), notebook, "turn")
    except Exception:  # noqa: BLE001
        logger.exception("apps: the turn event of {} failed", notebook)


async def settle(workspace: Path, session_key: str | None) -> None:
    """Prima di un turno di quaderno: le funzioni partite dal turno prima hanno finito."""
    notebook = notebook_of(Path(workspace), session_key)
    if not notebook:
        return
    from jenny.apps.functions import settle_notebook

    try:
        await settle_notebook(Path(workspace), notebook)
    except Exception:  # noqa: BLE001 — si parte comunque
        logger.warning("apps: waiting for the functions of {} failed", notebook)


def runtime_lines(workspace: Path, session_key: str | None) -> list[str]:
    """Le righe che le app del quaderno dicono a Jenny in questo turno (anche in un job)."""
    from jenny.apps.tell import personal_lines, tell_lines
    from jenny.session.places import place_of_session

    notebook = notebook_of(Path(workspace), session_key)
    try:
        if not notebook:
            # Chi è in giro arriva nella chat personale (la mascotte, una notifica): dove
            # le app lo aspettano, e come dirlo. Solo lì: non in un promemoria, non in Dream.
            place = place_of_session(Path(workspace), session_key)
            personal = place is not None and place.is_main and place.session_key == session_key
            return personal_lines(Path(workspace)) if personal else []
        return tell_lines(Path(workspace), notebook)
    except Exception:  # noqa: BLE001 — un'app illeggibile non toglie il turno
        logger.warning("apps: the lines of {} could not be read", notebook)
        return []
