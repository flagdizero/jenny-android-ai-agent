"""Quel che succede in un quaderno, per le app che lo vogliono sapere: gli **eventi**.

Un'app di quaderno può chiedere che una sua funzione giri quando succede qualcosa nel
quaderno dove vive, non solo all'ora (``"on": ["turn"]`` sulla funzione, nel suo
``app.json``). È nato per la seduta di «Come sto» (02/12/2026): «a 15 scambi chiedi se
continuare, a 30 chiudi» non si può lasciare al modello, che non conta i turni; lo conta
il codice dell'app, e Jenny lo legge (``jenny/apps/tell.py``).

Le regole, che valgono per ogni tipo nuovo:

1. **Gli eventi li registra il codice di Jenny, mai il modello.** Un evento è un fatto
   (un turno è finito), non una scelta.
2. **Un evento non porta contenuto**: un tipo e un'ora. Il codice di un'app (preso dalla
   bottega, o scritto da un modello dopo aver letto il web) non vede mai le parole
   dell'utente né quelle di Jenny.
3. **Le app non sanno di Jenny.** Una funzione riceve ``ctx.events(kind, since)``: una lista
   di ``{"at"}``; quel che ne fa è affar suo. Il motore non sa niente di sedute.
4. **Fuori dal registro dell'annulla**: un evento è il tempo che passa, non una modifica
   dell'utente; annullare un turno non toglie che quel turno ci sia stato.

**Aggiungere un tipo** è una riga in :data:`EVENT_KINDS` più chi lo registra (una chiamata a
:func:`fire` nel punto del codice dove il fatto accade). Tipi che hanno senso, non ancora
fatti: ``open`` (si apre lo schermo dell'app), ``day`` (il primo turno del giorno nel
quaderno), ``job`` (un job del quaderno ha girato). La chat personale non ha eventi: le
app generali non vivono in un quaderno; se un giorno servirà, il registro andrà in
``workspace/.jenny/`` con le stesse regole.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from loguru import logger

# I tipi di evento che una funzione può ascoltare (``on`` in ``app.json``), con chi li
# registra. Uno sconosciuto nel manifest è un errore che dice questa lista.
EVENT_KINDS: dict[str, str] = {
    "turn": "a user turn of the notebook's chat ended (AgentLoop._apps_turn_ended; "
            "not the turn of a job)",
}

# Il registro di un quaderno: le ultime righe, il resto si butta. 500 turni sono settimane
# di una chat vissuta; una funzione che conta una seduta guarda le ultime ore.
MAX_EVENTS = 500
EVENTS_FILE = "app-events.jsonl"


def log_path(notebook_root: Path) -> Path:
    """Il registro degli eventi del quaderno in *notebook_root* (``.jenny/``, accanto agli
    altri file di servizio del quaderno)."""
    return Path(notebook_root) / ".jenny" / EVENTS_FILE


def _notebook_root(workspace: Path, notebook: str) -> Path | None:
    from jenny.session.places import notebook_place

    try:
        place = notebook_place(Path(workspace), notebook)
    except (ValueError, OSError):
        return None
    return place.root if place is not None and place.exists else None


def _read(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("kind"), str) \
                and isinstance(row.get("at"), str):
            rows.append(row)
    return rows


def record(workspace: Path, notebook: str, kind: str, at: datetime | None = None) -> bool:
    """Scrive un evento nel registro del quaderno; ``False`` se il quaderno non c'è.

    Scrittura atomica (un file nuovo e ``os.replace``), tenendo le ultime
    :data:`MAX_EVENTS` righe: il registro non cresce senza fine.
    """
    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown event kind {kind!r}")
    root = _notebook_root(workspace, notebook)
    if root is None:
        return False
    path = log_path(root)
    when = (at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    rows = _read(path)[-(MAX_EVENTS - 1):]
    rows.append({"kind": kind, "at": when.isoformat(timespec="seconds")})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)
    return True


def events(workspace: Path, notebook: str | None, kind: str,
           since: str | None = None) -> list[dict[str, str]]:
    """Gli eventi *kind* del quaderno, dal più vecchio, dopo *since* (un'ora ISO) se c'è.

    Quel che una funzione riceve con ``ctx.events``: solo ``{"at"}``. Senza quaderno (un'app
    generale) la lista è vuota.
    """
    if not notebook:
        return []
    root = _notebook_root(workspace, notebook)
    if root is None:
        return []
    start = _parse(since) if since else None
    out = []
    for row in _read(log_path(root)):
        if row["kind"] != kind:
            continue
        when = _parse(row["at"])
        if when is None or (start is not None and when <= start):
            continue
        out.append({"at": row["at"]})
    return out


def _parse(value: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def listeners(workspace: Path, notebook: str, kind: str) -> list[str]:
    """Le app posate sulla bacheca del quaderno con una funzione che ascolta gli eventi *kind*."""
    from jenny.apps.manifest import find_app
    from jenny.board.placements import placed_slugs

    root = _notebook_root(workspace, notebook)
    if root is None:
        return []
    out = []
    for slug in sorted(placed_slugs(root)):
        app = find_app(Path(workspace), slug)
        if app is None or app.broken or app.manifest is None:
            continue
        if app.manifest.listening(kind):
            out.append(slug)
    return out


def fire(workspace: Path, notebook: str, kind: str) -> list[str]:
    """È successo *kind* nel quaderno: lo registra e fa girare subito le funzioni che lo
    ascoltano, ognuna per questo quaderno. Torna le app avvisate.

    La funzione gira un attimo dopo, fuori dal turno (``functions.schedule``); chi costruisce
    il turno dopo la aspetta con ``functions.settle_notebook``, così il conto che Jenny legge
    comprende già questo evento.
    """
    from jenny.apps.functions import schedule

    if not record(workspace, notebook, kind):
        return []
    slugs = listeners(workspace, notebook, kind)
    for slug in slugs:
        try:
            schedule(Path(workspace), slug, notebook, event=kind, delay=0)
        except Exception:  # noqa: BLE001 — un'app non deve far cadere il turno di nessuno
            logger.exception("apps: {} could not be told about {} in {}", slug, kind, notebook)
    return slugs
