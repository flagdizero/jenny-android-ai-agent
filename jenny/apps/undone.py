"""Dopo un annulla: le app i cui dati sono tornati indietro si rimettono in pari.

Quel che un'app scrive su richiesta di Jenny (``use_app``) entra nel registro
dell'annulla del turno (``storage.note_write``), e l'annulla lo rimette: le
collezioni record per record, l'elenco di quel che l'app aspetta voce per voce
(``agent.write_journal._merge_kind``). Ma un'app non è solo i suoi file: i job
che il suo elenco chiede stanno nello scheduler, e lo stato che calcola dai dati
è di una funzione sua. Qui, dopo ogni annulla che ha toccato i dati di un'app:

* i job tornano quelli dell'elenco di adesso (``wants.reconcile``);
* le funzioni che ascoltano ``write`` rigirano, con ``ctx.event["by"] == "undo"``:
  i dati sono cambiati, e chi ne deriva qualcosa lo ricalcola;
* la WebUI si rilegge, bacheca e percorso del quaderno compresi.

L'annulla gira in un thread: da lì si chiede al loop del gateway
(:func:`bind`). Un annulla finito all'avvio, prima che il loop ci sia, non passa
di qui: i job li riallinea comunque ``wants.reconcile_all`` all'avvio.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from loguru import logger

BY_UNDO = "undo"

_loop: asyncio.AbstractEventLoop | None = None
_workspace: Path | None = None
# I giri in corso, tenuti perché il loop tiene solo un riferimento debole ai task.
_tasks: set[asyncio.Task] = set()


def touched(paths: Iterable[str]) -> list[tuple[str | None, str]]:
    """Le app (``(quaderno, slug)``, il quaderno ``None`` per un'app generale) che
    hanno un file dei dati fra *paths*, nell'ordine in cui compaiono."""
    from jenny.agent.write_journal import app_data_file

    seen: dict[tuple[str | None, str], None] = {}
    for rel in paths:
        hit = app_data_file(rel)
        if hit is not None:
            seen[(hit[0], hit[1])] = None
    return list(seen)


async def catch_up(workspace: Path, pairs: Iterable[tuple[str | None, str]]) -> None:
    """Rimette in pari le app di *pairs* coi loro dati di adesso (vedi il modulo)."""
    from jenny.apps import functions, wants
    from jenny.apps.manifest import ON_WRITE, find_app
    from jenny.apps.notify import data_changed

    for notebook, slug in pairs:
        try:
            app = find_app(workspace, slug)
            if app is None or app.broken or app.manifest is None:
                continue
            if notebook:
                await wants.reconcile(workspace, app, notebook)
                # Il percorso e le schedine possono essere tornati indietro.
                from jenny.board.notify import board_changed

                await board_changed(notebook)
            if not functions.schedule(workspace, slug, notebook, event=ON_WRITE, by=BY_UNDO):
                # Nessuna funzione ricalcola: lo schermo si rilegge subito.
                await data_changed(slug)
        except Exception:  # noqa: BLE001 — un'app che non si rimette in pari non disfa l'annulla
            logger.exception("apps: {} not caught up after an undo", slug)


def _on_undone(root: Path, report: Any) -> None:
    loop, workspace = _loop, _workspace
    if loop is None or workspace is None or loop.is_closed():
        return
    if Path(root).resolve() != workspace:
        return
    pairs = touched(getattr(report, "restored", ()) or ())
    if not pairs:
        return

    def start() -> None:
        task = loop.create_task(catch_up(workspace, pairs))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)

    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        start()
    else:
        loop.call_soon_threadsafe(start)


def bind(workspace: Path, loop: asyncio.AbstractEventLoop | None) -> None:
    """Dal composition root, col loop del gateway. ``None`` stacca (i test)."""
    global _loop, _workspace
    from jenny.agent.write_journal import on_undone

    _loop = loop
    _workspace = Path(workspace).resolve() if loop is not None else None
    on_undone(_on_undone)


async def settle() -> None:
    """Aspetta i giri in corso (i test, e chi legge subito dopo un annulla)."""
    while _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)
