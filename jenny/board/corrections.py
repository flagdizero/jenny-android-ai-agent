"""Le correzioni dal cassetto: una riga detta dall'utente, non una scrittura.

«Correggi» su una sezione del cassetto **non scrive il riassunto**: il riassunto
viene dalle pagine, e le pagine sono la fonte di verità. La correzione è una
cosa che l'utente ha detto, e prende la strada di ogni altra cosa detta:

- una riga ``[said]`` nel diario del quaderno, che nomina la scheda e la sezione;
- la stessa riga in fondo alla pagina da cui la sezione viene, fra le note che
  aspettano (``utils/page_notes.py``).

Alla chiusura della conversazione Dream la scrive nella pagina e rifà il
cassetto (``agent/dream.py``). Fino al 27/11/2026 era una segnalazione in
``audit/``, che la passata della bacheca applicava e chiudeva: un terzo modo di
dire una cosa a Jenny, con un suo formato e un suo lettore.

**Cosa resta sul cassetto.** La graffetta «in attesa» e la ✓ «integrata» si
leggono da ``board/corrections.json`` e dal cursore del diario
(``agent/journal_cursor.py``): una correzione è integrata quando la sua riga è
sotto il cursore, come una nota di scheda. Il file tiene le ultime
:data:`MAX_KEPT`.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from jenny.utils.path import atomic_write, read_json

CORRECTIONS_FILE = "corrections.json"
MAX_KEPT = 60
_MAX_TEXT = 1000


def _file(project_root: Path) -> Path:
    from jenny.board.store import board_dir

    return board_dir(project_root) / CORRECTIONS_FILE


def _read(project_root: Path) -> list[dict[str, Any]]:
    raw = read_json(_file(project_root))
    rows = raw.get("corrections") if isinstance(raw, dict) else None
    return [row for row in rows or [] if isinstance(row, dict)]


def create_correction(
    project_root: Path,
    *,
    card_id: str,
    card_title: str,
    section: str,
    sources: list[str],
    correction: str,
    timezone_name: str | None = None,
) -> dict[str, Any]:
    """Registra una correzione fatta dal cassetto, dove Dream la troverà.

    *sources* sono le pagine da cui viene la sezione: la riga va in fondo alla
    prima che esiste. Solleva ``FileNotFoundError`` se non ne esiste nessuna:
    una correzione senza una pagina a cui appartenere non ha dove andare.
    """
    from jenny.agent.tools.journal import SAID_MARKER, append_journal_line
    from jenny.utils.clock import local_now
    from jenny.utils.page_notes import add_note, format_note

    target = next((p for p in sources if (project_root / "wiki" / p).is_file()), None)
    if target is None:
        raise FileNotFoundError("the section has no source page")
    text = " ".join(correction.split())[:_MAX_TEXT]
    stamp = local_now(timezone_name)
    line = f"{SAID_MARKER} Correction to «{card_title}», section «{section}»: {text}"
    journal, number = append_journal_line(project_root, stamp, line)
    page = project_root / "wiki" / target
    atomic_write(page, add_note(page.read_text(encoding="utf-8"), format_note(stamp, line)))

    entry = {
        "id": uuid.uuid4().hex[:12],
        "card": card_id,
        "section": section,
        "text": text,
        "target": target,
        "journalLine": f"{journal.relative_to(project_root).as_posix()}:{number}",
        "at": stamp.isoformat(timespec="seconds"),
    }
    rows = [*_read(project_root), entry][-MAX_KEPT:]
    atomic_write(_file(project_root), json.dumps({"corrections": rows}, ensure_ascii=False,
                                                 indent=2))
    return {"id": entry["id"], "target": target}


def list_corrections(project_root: Path, card_id: str) -> list[dict[str, Any]]:
    """Le correzioni di una scheda: in attesa (graffetta) o integrate (✓)."""
    from jenny.agent.journal_cursor import journal_cursor_file, read_cursor

    rows = [row for row in _read(project_root) if row.get("card") == card_id]
    if not rows:
        return []
    state = read_cursor(project_root)
    try:
        done_at = datetime.fromtimestamp(
            journal_cursor_file(project_root).stat().st_mtime).astimezone()
    except OSError:
        done_at = None
    out = []
    for row in rows:
        ref = str(row.get("journalLine") or "")
        path, _, number = ref.rpartition(":")
        integrated = number.isdigit() and state.cursor.get(path, 0) >= int(number)
        # Una correzione integrata mostra la sua ✓ fino alla prossima apertura
        # del cassetto: l'ora è quella in cui il diario è stato letto.
        at = (done_at.isoformat(timespec="seconds") if integrated and done_at is not None
              else str(row.get("at") or ""))
        out.append({
            "id": str(row.get("id") or ""),
            "section": str(row.get("section") or ""),
            "text": str(row.get("text") or ""),
            "target": str(row.get("target") or ""),
            "status": "done" if integrated else "pending",
            "at": at,
        })
    return out
