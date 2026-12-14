"""Le bozze da installare a mano non ci sono più: quelle rimaste si scartano, e
l'utente lo viene a sapere, una volta.

Fino al 14/12/2026 un aiutante che aveva letto qualcosa da fuori non scriveva i
file che Jenny carica da sola (skill, promemoria, ``USER.md``): li lasciava in
bozza, in ``.jenny/staged/<id>/``, con la descrizione in una riga di
``staged_drafts`` (``state.sqlite``), e la casa li mostrava con Installa e
Scarta. Ora quelle scritture vanno dritte, come le altre, e si annullano col
lavoro che le ha fatte; quel che non si annulla lo guarda il moderatore
(``security/moderator.py``).

Le bozze in attesa all'aggiornamento non hanno più una schermata: si dice nella
chat principale quali erano, con frasi del codice (``runtime/user_text.py``),
come ``changed_notice``, poi si tolgono. Se la consegna fallisce, restano e si
riprova al prossimo avvio. Da togliere con la 3.0.0.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

from loguru import logger

STAGED = (".jenny", "staged")
_MAX_NAMES = 8


def left_drafts(workspace: Path) -> list[str]:
    """I file che le bozze rimaste avrebbero cambiato (relativi alla radice)."""
    base = Path(workspace).joinpath(*STAGED)
    if not base.is_dir():
        return []
    targets: list[str] = []
    for meta in sorted(base.glob("*/meta.json*")):
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("target"), str):
            targets.append(data["target"])
    targets.extend(_rows(workspace))
    seen: set[str] = set()
    return [t for t in targets if not (t in seen or seen.add(t))]


def _rows(workspace: Path) -> list[str]:
    """Le righe di ``staged_drafts``, lette senza lo schema che non c'è più."""
    path = _state_file(workspace)
    if path is None or not path.is_file():
        return []
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            found = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='staged_drafts'"
            ).fetchone()
            if not found:
                return []
            return [str(r[0]) for r in conn.execute(
                "SELECT target FROM staged_drafts ORDER BY created_ms")]
        finally:
            conn.close()
    except sqlite3.Error:
        return []


def _state_file(workspace: Path) -> Path | None:
    try:
        from jenny import db

        return db.database_for_workspace(workspace, db.STATE).path
    except Exception:  # noqa: BLE001 — senza database non ci sono righe da leggere
        return None


def discard(workspace: Path) -> None:
    """Toglie le bozze: la cartella e le righe."""
    base = Path(workspace).joinpath(*STAGED)
    shutil.rmtree(base, ignore_errors=True)
    try:
        from jenny import db

        database = db.database_for_workspace(workspace, db.STATE)
        with database.write() as conn:
            found = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='staged_drafts'"
            ).fetchone()
            if found:
                conn.execute("DELETE FROM staged_drafts")
    except Exception:  # noqa: BLE001 — righe rimaste non si leggono più da nessuno
        logger.opt(exception=True).warning("drafts: rows not removed")


def text(targets: list[str], language: str | None = None) -> str:
    from jenny.runtime.user_text import say

    names = ", ".join(f"`{t}`" for t in targets[:_MAX_NAMES])
    if len(targets) > _MAX_NAMES:
        names += say("drafts_gone.more", language, n=len(targets) - _MAX_NAMES)
    return say("drafts_gone.notice", language, files=names)


async def announce_drafts_gone(agent: Any, workspace: Path) -> bool:
    """Dice quali bozze sono state scartate, poi le toglie. ``True`` se ha detto."""
    say_in_chat = getattr(agent, "say_in_chat", None)
    targets = left_drafts(workspace)
    if not targets:
        if Path(workspace).joinpath(*STAGED).exists():
            discard(workspace)
        return False
    if say_in_chat is None:
        return False
    from jenny.session.places import main_place

    await say_in_chat(main_place(workspace).chat_id, text(targets))
    discard(workspace)
    logger.info("drafts: {} pending draft(s) discarded and announced", len(targets))
    return True
