"""«Un quaderno ha scritto mentre non c'eri»: i quaderni con risposte non lette.

Un promemoria di quaderno risponde nella chat del quaderno, e lì resta: la
notifica Android passa e si scorre via, e nella casa non c'era nessun segno di
quel messaggio. Questo registro è quel segno. Una riga per quaderno — quante
risposte sono arrivate nella sua chat da quando l'utente non la guarda, quando
la prima e l'ultima, l'inizio dell'ultima e il promemoria che l'ha scritta —
da cui la casa disegna la pastiglia sopra il campo, il pallino sulla fila e il
bollino sulla copertina (``home-inbox.js``).

**Chi scrive**: il canale WebSocket, a ogni risposta consegnata nella chat di un
quaderno (``WebSocketSender.note_inbox``), per qualunque via ci arrivi — un
promemoria, una passata di Dream, la risposta a un messaggio che l'utente ha
scritto prima di uscire. **Chi cancella**: la casa, quando la chat di quel
quaderno è a schermo (``inbox.seen``). Una risposta che arriva mentre la chat è
a schermo entra e ne esce subito: la casa la vede arrivare, rilegge e la segna.

Non è un messaggio: non entra in nessuna conversazione né nel contesto del
modello, e non lo legge nessun tool. Sta in ``state.sqlite`` perché deve
sopravvivere a un riavvio del gateway, come il messaggio che segnala.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from jenny.bus.events import WEBUI_MESSAGE_SOURCE_METADATA_KEY
from jenny.db.schema import Schema
from jenny.session.keys import is_project_chat_id, is_valid_project_name, project_name
from jenny.utils.clock import now_ms
from jenny.utils.helpers import clip
from jenny.utils.plain_text import plain_text

# L'inizio dell'ultima risposta, per il foglio «Hanno scritto»: due righe su un
# telefono. Il resto si legge nel quaderno.
PREVIEW_CHARS = 160

SCHEMA = Schema(
    "notebook_inbox",
    (
        """
        CREATE TABLE notebook_inbox (
          name TEXT PRIMARY KEY,
          count INTEGER NOT NULL,
          first_at INTEGER NOT NULL,
          last_at INTEGER NOT NULL,
          preview TEXT NOT NULL DEFAULT '',
          label TEXT NOT NULL DEFAULT ''
        );
        """,
    ),
)


def _db(workspace: Path | None):
    from jenny import db
    from jenny.webui.transcript_store import _workspace

    # Lo stesso workspace dei verbali: il registro dice di righe che stanno lì.
    return db.store_database(workspace if workspace else _workspace(), db.STATE, SCHEMA)


def _label(metadata: Mapping[str, Any] | None) -> str:
    """Il nome del promemoria che ha scritto, se è un promemoria con un nome."""
    source = (metadata or {}).get(WEBUI_MESSAGE_SOURCE_METADATA_KEY)
    if not isinstance(source, dict) or source.get("kind") != "cron":
        return ""
    label = source.get("label")
    return label.strip() if isinstance(label, str) else ""


def notebook_of_chat(chat_id: str) -> str | None:
    """Il quaderno della chat WebUI *chat_id*, o ``None`` per ogni altra chat."""
    if not is_project_chat_id(chat_id):
        return None
    name = project_name(chat_id)
    return name if name and is_valid_project_name(name) else None


def note(
    chat_id: str,
    text: str,
    metadata: Mapping[str, Any] | None = None,
    *,
    workspace: Path | None = None,
    at: int | None = None,
) -> str | None:
    """Conta una risposta consegnata nella chat *chat_id*.

    Torna il nome del quaderno se l'ha contata, ``None`` se la chat non è di un
    quaderno (la personale ha la sua conversazione sotto gli occhi, e i suoi
    avvisi passano dalla notifica di sempre).
    """
    name = notebook_of_chat(chat_id)
    if name is None:
        return None
    when = int(at if at is not None else now_ms())
    preview = clip(" ".join(plain_text(text or "").split()), PREVIEW_CHARS)
    with _db(workspace).write() as conn:
        conn.execute(
            "INSERT INTO notebook_inbox(name, count, first_at, last_at, preview, label) "
            "VALUES (?, 1, ?, ?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET count = count + 1, last_at = excluded.last_at, "
            "preview = excluded.preview, label = excluded.label",
            (name, when, when, preview, _label(metadata)),
        )
    return name


def seen(name: str, *, workspace: Path | None = None) -> bool:
    """L'utente ha la chat di *name* a schermo: le sue risposte sono lette."""
    with _db(workspace).write() as conn:
        cur = conn.execute("DELETE FROM notebook_inbox WHERE name = ?", (name,))
    return cur.rowcount > 0


def entries(
    *,
    workspace: Path | None = None,
    exists: Callable[[str], bool] | None = None,
) -> list[dict[str, Any]]:
    """I quaderni con risposte non lette, dall'ultimo che ha scritto.

    *exists* dice se un quaderno c'è ancora: le righe di uno cancellato o
    rinominato si tolgono qui, alla prima lettura, invece di insegnare a ogni
    cancellazione l'esistenza di questo registro.
    """
    database = _db(workspace)
    rows = database.read(
        "SELECT name, count, first_at, last_at, preview, label FROM notebook_inbox "
        "ORDER BY last_at DESC, name"
    )
    out: list[dict[str, Any]] = []
    gone: list[str] = []
    for row in rows:
        name = row["name"]
        if exists is not None and not exists(name):
            gone.append(name)
            continue
        out.append({
            "name": name,
            "count": int(row["count"]),
            "first_at": int(row["first_at"]),
            "last_at": int(row["last_at"]),
            "preview": row["preview"] or "",
            "label": row["label"] or "",
        })
    if gone:
        with database.write() as conn:
            conn.executemany("DELETE FROM notebook_inbox WHERE name = ?", [(n,) for n in gone])
    return out
