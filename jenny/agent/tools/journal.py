"""Il diario di un quaderno, e la proposta di spostarsi in un quaderno.

Le righe del diario le scrive ``note`` (``tools/note.py``): qui restano i due
modi di aggiungerne una — :func:`append_journal_line` e
:func:`append_journal_entry`, che usano anche i piani e la bacheca — e i segni
di chi l'ha detta. Il diario è **solo in coda**: una riga non si riscrive, e
chi lo legge tiene un cursore sul numero di righe (``agent/journal_cursor.py``).

``suggest_notebook`` è l'altro strumento del modulo: propone all'utente di
continuare in un quaderno, senza spostare niente da sé.
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import date, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.context import current_request_context
from jenny.agent.tools.schema import StringSchema, tool_parameters_schema
from jenny.bus.events import WEBSOCKET_CHANNEL
from jenny.security.subagent_policy import (
    current_subagent_policy,
    current_turn_taint,
    journal_touch,
)
from jenny.security.workspace_access import (
    current_place,
)
from jenny.session.keys import UNIFIED_SESSION_KEY
from jenny.utils.helpers import clip
from jenny.utils.path import append_with_header
from jenny.utils.wiki_paths import journal_page_name, wiki_journal_dir

# ── Attribuzione: di chi e' il fatto che la riga registra ────────────────────
#
# Il difetto che questi due token chiudono (**D1**): il 24/08 Jenny ha chiesto
# «il telescopio te lo porti, *o quello resta a casa*?», l'utente ha risposto «il
# telescopio che cenrtra?» — una domanda, nessuna scelta — e la cattura ha
# registrato «Il telescopio non c'entra col viaggio — **resta a casa**». Cioe'
# l'opzione B della domanda di Jenny, scritta come decisione dell'utente. Poi il
# giardiniere l'ha promossa a ``state: decided`` e la mappa l'ha messa sotto
# «Decided», dove entra a ogni turno. Nessuno dei due messaggi dell'utente
# contiene la parola «casa».
#
# **Perche' un bit dichiarato e non una verifica.** Tre varianti di «controlla la
# citazione contro le parole dell'utente» sono state provate su quel caso e
# cadono tutte, l'ultima in modo istruttivo: chiedere che le parole di contenuto
# della pagina compaiano nei messaggi dell'utente boccia la fabbricazione **e**
# boccia ``fibra.md``, che registra una decisione vera e detta chiaramente, solo
# parafrasata. La parafrasi e' legittima e pervasiva, quindi nessun controllo a
# livello di stringa separa una parafrasi onesta da una fabbricazione: chi vuole
# "rafforzare" questo con un confronto di stringhe boccerebbe proprio le
# parafrasi oneste.
#
# **Perche' qui e non a valle.** La cattura e' l'unico momento in cui chi giudica
# ha davanti la **propria domanda** e la risposta dell'utente insieme. A valle chi
# rilegge vede solo la riga, dove le due cose sono tipograficamente identiche.
SAID_MARKER = "[said]"
INFERRED_MARKER = "[inferred]"

# Quanto di una riga si porta nel messaggio di una proposta.
_MIRROR_MAX_CHARS = 300


def notebook_roots(workspace: Path) -> dict[str, Path]:
    """I quaderni che ci sono: ``{nome: cartella}``. Vuoto se non si leggono."""
    from jenny.config.paths import get_wikis_path
    from jenny.utils.wiki_paths import discover_wiki_roots

    with suppress(OSError):
        return discover_wiki_roots(get_wikis_path(workspace))
    return {}


def append_journal_entry(page: Path, day: date, entry: str) -> int:
    """Appende *entry* (una riga già formata) alla pagina di diario *page*.

    Restituisce il numero di righe fisiche del file dopo l'aggiunta, cioè il
    numero della riga appena scritta contato come lo conta il cursore del
    diario (``agent/journal_cursor.py``): chi scrive una riga per conto dell'utente (una nota della
    bacheca) ci lega «quando questa riga è stata letta».

    Append in ``a``, e non "leggi-modifica-riscrivi": il contratto append-only
    vale anche contro se stessi, e una riscrittura potrebbe perdere quel che un
    altro scrittore ha appeso nel frattempo.
    """
    append_with_header(page, entry, header=f"# {day.isoformat()}\n\n")
    with page.open(encoding="utf-8") as fh:
        return sum(1 for _ in fh)


def append_journal_line(root: Path, stamp: datetime, line: str, *,
                        day: date | None = None) -> tuple[Path, int]:
    """La riga ``- HH:MM — line`` nel diario del quaderno *root*; torna pagina e numero.

    L'unica strada per una riga scritta dal codice o dal tool: la pagina del
    giorno (*day*, di serie quello di *stamp*), il «prima» per l'annulla di un
    aiutante (``journal_touch``) e :func:`append_journal_entry`. La usano il tool
    ``journal_append`` e le righe della bacheca (``board/sections.py``).
    """
    day = day or stamp.date()
    page = wiki_journal_dir(root) / journal_page_name(day)
    # Dentro un aiutante: il «prima» per l'annulla (``agent.write_journal``).
    journal_touch(page)
    return page, append_journal_entry(page, day, f"- {stamp.strftime('%H:%M')} — {line}\n")


# ── «Ci spostiamo?» ──────────────────────────────────────────────────────────
#
# Dalla chat personale, quando la conversazione e' diventata lavoro su un
# quaderno, Jenny propone di passarci: un tasto sotto la risposta, e decide
# l'utente (scelta del 12/10/2026: proposta, non spostamento automatico). Il
# passaggio porta con se' il contesto: una riga di diario che parla di quel
# quaderno, e che il quaderno vede nel suo blocco «Diary» — sa da dove venite.

_SUGGEST_PARAMETERS = tool_parameters_schema(
    notebook=StringSchema("The notebook to offer, by its name in the Wikis list."),
    context=StringSchema(
        "One line for the notebook to pick up from: what you and the user were working on, "
        "and where you had got to. It is what you will find there if they accept."
    ),
    required=["notebook", "context"],
)


@tool_parameters(_SUGGEST_PARAMETERS)
class SuggestNotebookTool(Tool):
    """Offer to move the conversation into a notebook: a button under the reply."""

    # Solo l'agente con cui l'utente parla: un subagent non decide dove si
    # conversa.
    _scopes = {"core", "orchestrator"}

    def __init__(self, memory_store: Any = None) -> None:
        self._memory = memory_store

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return getattr(ctx, "memory_store", None) is not None

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(memory_store=getattr(ctx, "memory_store", None))

    @property
    def name(self) -> str:
        return "suggest_notebook"

    @property
    def description(self) -> str:
        return (
            "Offer to continue in one of the user's notebooks: a button to open it appears "
            "under your reply, and the user decides. Use it only when the conversation has "
            "become work on that notebook's subject — several exchanges, pages or a board to "
            "write — never for a passing fact (keep that with note). Offer it once: "
            "if the user stays here, go on here. In the app only."
        )

    async def execute(self, notebook: str = "", context: str = "", **_: Any) -> str:
        name = (notebook or "").strip()
        line = " ".join((context or "").split())
        request = current_request_context()
        here = current_place()
        if here is not None and here.is_notebook and here.name == name:
            return "You are already in that notebook: there is nowhere to move. Nothing was offered."
        if request is not None and request.channel != WEBSOCKET_CHANNEL:
            return ("A notebook opens only in the app, not from here. Nothing was offered: "
                    "go on in this conversation.")
        if current_subagent_policy() is not None:
            return "A subagent cannot move the user's conversation. Nothing was offered."
        roots = notebook_roots(Path(getattr(self._memory, "workspace", "") or "."))
        if name not in roots:
            known = ", ".join(sorted(roots)) or "none"
            return f"No notebook named '{name}' (existing: {known}). Nothing was offered."
        if not line:
            return "Say in `context` what you were working on: it is what the notebook picks up."
        line = clip(line, _MIRROR_MAX_CHARS)
        try:
            came_from = f"the notebook '{here.name}'" if here and here.is_notebook else "the main chat"
            await asyncio.to_thread(
                self._memory.append_history, f"From {came_from}: {line}",
                session_key=(request.session_key if request is not None else None)
                or UNIFIED_SESSION_KEY,
                kind="inferred", about=name, untrusted=bool(current_turn_taint()),
            )
        except Exception as exc:  # noqa: BLE001 — il tasto vale anche senza la riga
            logger.warning("suggest_notebook: handoff line not written: {}", exc)
        return (
            f"The user now sees a button under your reply that opens the notebook '{name}'; "
            "there the conversation picks up from what you wrote in `context`. Do not repeat "
            "the offer in this conversation, and do not move anything yourself: if they stay "
            "here, go on here."
        )


# ``JournalAppendTool`` non è più nella lista: l'agente e gli aiutanti tengono le
# cose con ``note`` (``tools/note.py``), che ne porta anche il nome vecchio. La
# classe resta finché la monta, a mano, chi costruisce una cassetta sua.
TOOLS = [SuggestNotebookTool]
