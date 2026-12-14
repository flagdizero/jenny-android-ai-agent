"""La nota rapida dal polso: la scrive il codice nell'app Note, senza un turno.

Sull'orologio la voce «Jenny · Nota» (l'alias ``NoteActivity`` dell'app per
orologio, che si assegna a un tasto) ascolta e manda la frase con
``"kind":"note"``; il telefono la porta qui come sorgente ``wear_note``
(``native_input.SOURCE_WEAR_NOTE``). Niente modello: una nota detta al polso è
già quello che l'utente vuole tenere, e farla passare da un turno costerebbe una
chiamata e lascerebbe a Jenny la scelta di dove metterla.

**Dove va.** Nell'app **Note** della bottega (``jenny.note``), se è installata e
si carica: un record di ``notes`` per nota, che l'utente vede nella schermata di
Note e toglie con il suo Annulla. Lo scrive :func:`call_function` per conto
dell'utente (``BY_WATCH``), come un tasto: niente journal di annullamento.

**Se Note non c'è** (mai presa, nel cestino, rotta, o la scrittura rifiutata): la
frase va nella chat personale come messaggio del codice, con sotto la scheda di
Note per installarla (``ChannelDeliverer.say_in_chat``: niente notifica, niente
Telegram). Note non diventa di serie apposta: l'APK non porta app
(``jenny/store/catalog.py``). Le note rimaste in chat non si spostano quando poi
la si installa.

In entrambi i casi l'orologio riceve una riga che dice dove è finita, sulla
stessa strada della risposta a una domanda (``runtime.wear.send_reply``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

# L'id del pacchetto nella bottega (``jenny-store``, ``catalog/jenny.note``).
NOTES_ID = "jenny.note"

# Oltre questa lunghezza il titolo è l'inizio della frase, e la frase intera
# va nel testo della nota. È la misura di un titolo nella griglia di Note.
TITLE_MAX_CHARS = 60

# Esiti di :func:`take_note`.
IN_NOTES = "notes"
IN_CHAT = "chat"

SayInChat = Callable[..., Awaitable[None]]


def split_title(text: str) -> tuple[str, str]:
    """``(titolo, testo)`` di una nota detta. Corta: tutta nel titolo e testo vuoto.
    Lunga: le prime parole fino a :data:`TITLE_MAX_CHARS` con «…», e la frase intera
    nel testo, così niente si perde nel taglio."""
    clean = " ".join(text.split())
    if len(clean) <= TITLE_MAX_CHARS:
        return clean, ""
    cut = clean[:TITLE_MAX_CHARS].rsplit(" ", 1)[0] or clean[:TITLE_MAX_CHARS]
    return cut.rstrip(" ,;:.") + "…", clean


def notes_slug(workspace: Path) -> tuple[str | None, str]:
    """La cartella di Note installata e utilizzabile, o ``(None, perché no)``."""
    from jenny.apps.manifest import find_app
    from jenny.store import ledger

    try:
        item = ledger.get(workspace, NOTES_ID)
    except Exception as exc:  # noqa: BLE001 — un registro illeggibile vale «non c'è»
        return None, f"shop register unreadable ({exc.__class__.__name__})"
    if item is None or item.kind != "app":
        return None, "Notes is not installed"
    if item.trash_id is not None:
        return None, "Notes is in the trash"
    app = find_app(workspace, item.folder)
    if app is None:
        return None, "the Notes folder is missing"
    if app.broken or app.manifest is None:
        return None, "Notes does not load"
    return item.folder, ""


def note_record(text: str, now: datetime) -> dict[str, Any]:
    """I campi di ``notes.add`` per *text* (v. ``AGENT.md`` dell'app: ``updated``
    sempre, con l'offset)."""
    title, body = split_title(text)
    return {
        "title": title,
        "text": body,
        "kind": "note",
        "folder": "",
        "pinned": False,
        "updated": now.isoformat(timespec="seconds"),
    }


async def take_note(
    workspace: str | Path,
    text: str,
    address: str | None,
    *,
    say_in_chat: SayInChat,
    now: datetime | None = None,
) -> str:
    """Tiene la nota *text* e lo dice all'orologio di *address*. Torna :data:`IN_NOTES`
    o :data:`IN_CHAT`.

    Solleva solo se anche la chat fallisce: allora ``native_input`` fa entrare la
    frase come una domanda dal polso, perché le parole non si perdono.
    """
    from jenny.apps.executor import BY_WATCH, call_function
    from jenny.board.cron_link import user_timezone
    from jenny.runtime.user_text import say
    from jenny.runtime.wear import send_reply
    from jenny.session.places import main_place
    from jenny.utils.clock import local_now

    ws = Path(workspace)
    slug, why = notes_slug(ws)
    if slug is not None:
        record = note_record(text, now or local_now(user_timezone()))
        try:
            await call_function(ws, slug, "notes.add", record, by=BY_WATCH)
        except Exception as exc:  # noqa: BLE001 — AppFunctionError o peggio: ripiego in chat
            why = f"Notes refused the write ({exc})"
        else:
            logger.info("Watch note saved in Notes (chars={})", len(text))
            await send_reply(say("wear_note.saved"), address)
            return IN_NOTES
    logger.warning("Watch note kept in chat: {}", why)
    await say_in_chat(main_place(ws).chat_id, say("wear_note.in_chat", text=" ".join(text.split())))
    await send_reply(say("wear_note.in_chat_watch"), address)
    return IN_CHAT
