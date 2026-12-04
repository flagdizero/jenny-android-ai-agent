"""Dream alla chiusura: mette in ordine un posto quando la conversazione tace.

Fino al 27/11/2026 le cose dette diventavano pagine per opera di tre lavori a
orario — il giardiniere, la passata della bacheca, Dream — che giravano in
sottofondo, scrivevano dove nessuno guardava e si sorvegliavano a vicenda con
timbri, tetti e lint. Ora le note le scrive Jenny nel turno (``tools/note.py``),
e quel che resta da fare è poco e ha un solo momento: quando una conversazione
si chiude, un passaggio su **quel posto** che

1. tiene quel che è stato detto e nessuno ha tenuto;
2. scrive nelle pagine le note che aspettano in fondo;
3. porta la bacheca al pari delle pagine toccate.

In coda, fuori dal turno del modello, **la bacheca cresce**
(``agent/board_close.py``): le pagine nuove trovano una scheda, e un quaderno
che non ne ha riceve la sua prima bacheca. È un passo a parte perché un compito
in più nel prompt qui sopra è un compito che un modello piccolo sbaglia.

**Cosa non può fare, per costruzione.** La cassetta è chiusa
(:func:`build_tools`): leggere, ``note``, ``page``, e della bacheca solo
``show`` e ``write_drawer``. Niente aiutanti, niente web, niente codice, niente
strumenti dei file: una cascata di aiutanti come quella del 25/11 non ha una
strada. ``page`` cambia una sezione alla volta e mai una pagina intera, su non
più di :data:`MAX_PAGES` pagine a passaggio, e solo se c'è una nota a chiederlo.

**Si vede e si annulla.** Il passaggio è un turno col suo registro
(``agent/turn_work.py``): quel che ha cambiato lo dice un messaggio costruito
dal codice nella chat di quel posto, col cartellino «Torna a prima» di ogni
altro turno. Se non ha cambiato niente tace.

**Cede il passo.** Se l'utente scrive in quel posto mentre gira, la scrittura
dopo è rifiutata e il segno non avanza: riprova alla chiusura seguente.

**I segnalibri sono quelli di prima.** Fin dove la conversazione è stata letta
sta nella sessione (``CLOSED_UNTIL_METADATA_KEY``); le righe del diario di un
quaderno nel cursore che teneva il giardiniere (``agent/journal_cursor.py``); il
registro della chat principale in ``memory/.dream_cursor``. Così quel che su un
telefono era in sospeso il giorno del passaggio non si perde e non si migra.
"""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent import anchors, board_close, dream_card
from jenny.agent.internal_run import (
    internal_run_completed,
    prune_internal_sessions,
    run_internal_turn,
)
from jenny.agent.journal_cursor import (
    JournalDelta,
    journal_has_news,
    read_cursor,
    read_journal_delta,
    write_cursor,
)
from jenny.agent.turn_types import MAX_ITERATIONS_META
from jenny.board import grow
from jenny.bus.events import WEBUI_TURN_METADATA_KEY
from jenny.session.history_meta import INJECTED_EVENT_META, is_undone_row
from jenny.session.keys import DREAM_SESSION_PREFIX
from jenny.session.manager import CLOSED_UNTIL_METADATA_KEY, DIARY_HARVEST_METADATA_KEY
from jenny.session.places import Place
from jenny.utils.helpers import content_text
from jenny.utils.page_notes import page_body, pending_notes
from jenny.utils.path import atomic_write
from jenny.utils.prompt_templates import render_template
from jenny.utils.wiki_paths import is_private_notebook, iter_wiki_pages

# Quante pagine può cambiare un passaggio. Cinque sono una conversazione
# ricca; il resto aspetta la chiusura dopo, e si dice.
MAX_PAGES = 5

# Quanti passaggi al giorno per posto, quando la config non lo dice. Il tetto
# non serve all'uso normale — una chiusura è un quarto d'ora di silenzio — ma a
# un difetto che facesse ripartire il passaggio a ogni giro.
MAX_PASSES_PER_DAY = 12

# Il tetto di quel che Jenny ha in mano su di te, quando la config non lo dice.
USER_IN_HAND_CHARS = 4000

# Quanti passaggi automatici in un'ora, su tutti i posti insieme, e mai due
# nello stesso momento. Il primo avvio su un telefono con sedici quaderni trova
# sedici arretrati: senza questo partirebbero tutti al primo giro, sedici
# conversazioni col modello in parallelo che nessuno ha chiesto. Così ogni posto
# smaltisce il suo quando tocca a lui, in qualche ora.
MAX_PASSES_PER_HOUR = 4

# Dopo quanti fallimenti di fila lo si dice all'utente, una volta.
FAILURES_ARE_NOTABLE = 3

# Per quanti giorni resta in ``raw/replaced/`` il testo di prima di una pagina
# che un passaggio ha cambiato.
REPLACED_KEPT_DAYS = 30

# Nei metadati del turno interno: le parole dell'utente nel tratto che il
# passaggio legge. Le prende ``agent/turn_origin.py``, perché una nota scritta
# qui su quelle parole è «detta da te» come una scritta nel turno.
DREAM_SAID_META = "_dream_said"
# Le chiamate al modello di una passata: cinque pagine, le loro letture e le
# note stanno larghe in 40. Il tetto della chat (200) lasciava a un modello che
# gira a vuoto un'ora di passata da pagare.
MAX_ITERATIONS = 40

# Un messaggio più corto di così non porta un fatto da tenere («ok», «grazie»,
# «sì dai»): un tratto fatto solo di quelli non vale una chiamata al modello.
_WORTH_READING_CHARS = 25

_SAID_MAX_CHARS = 6000
_REPLY_CLIP = 400
_USER_CLIP = 1500
_WAITING_PAGES_SHOWN = 12
_LOOSE_SHOWN = 40
_LOOSE_CLIP = 300
_DAY_KEY = "_dream_day"
# Nella sessione: il passaggio si è fermato al tetto delle pagine e altre aspettano.
_MORE_KEY = "_dream_more"
# In ``memory/``: il cursore del registro al primo passaggio di questo Dream.
_LEGACY_FILE = ".dream_legacy_until"
_OWN_FILES = ("USER.md", "AGENTS.md", "SOUL.md")
_MARKER_RE = re.compile(r"^\[[a-z]+\]\s+")

# ``- 14:05 — testo`` (diario) e ``- 2026-11-26 14:05 — testo`` (in fondo a una
# pagina): la stessa riga, con e senza il giorno davanti.
_STAMP_RE = re.compile(r"^-\s+(?:\d{4}-\d{2}-\d{2}\s+)?\d{1,2}:\d{2}\s+—\s+")

_TELL_RE = re.compile(r"^[ \t>*_`#-]*TELL:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
_TELL_MAX_CHARS = 300
# Quante frasi spostate si nominano nel messaggio; le altre si contano.
_SHELVED_NAMED = 4

# I posti con un passaggio in corso, per id. Un insieme e non un lock: chi
# arriva secondo non si mette in coda, torna indietro.
_IN_FLIGHT: set[str] = set()

# Quando sono partiti gli ultimi passaggi automatici (``time.monotonic``).
_RECENT_PASSES: list[float] = []

# Fallimenti di fila per posto. In memoria: un riavvio riparte da zero, e va
# bene — serve a dire «non ci riesco» dopo tre tentativi, non a tenere un conto.
_FAILURES: dict[str, int] = {}


def failing_places() -> dict[str, int]:
    """I luoghi la cui passata è fallita di fila, con quante volte (il rapporto di salute)."""
    return dict(_FAILURES)


def in_flight() -> frozenset[str]:
    """Gli id dei posti con un passaggio in corso adesso."""
    return frozenset(_IN_FLIGHT)


def dream_session_key(place: Place) -> str:
    """``dream:nb:piante:20261127-101500``: il posto sta nella chiave."""
    return f"{DREAM_SESSION_PREFIX}{place.id}:{datetime.now():%Y%m%d-%H%M%S}"


def _bare(line: str) -> str:
    """La riga senza trattino e ora: quel che conta per dire «è la stessa»."""
    return " ".join(_STAMP_RE.sub("", line.strip()).split())


@dataclass(frozen=True)
class Material:
    """Quel che un passaggio ha da leggere, raccolto dal codice prima del modello."""

    place: Place
    said: tuple[tuple[str, str], ...] = ()
    """Lo scambio dal segno in poi: ``("user"|"jenny", testo)``."""

    span_end: int = 0
    """Quanti messaggi aveva la sessione quando è stata letta."""

    last_message: Any = None
    """L'ultimo messaggio letto, per accorgersi che la sessione è cambiata."""

    waiting: tuple[tuple[str, str, tuple[str, ...]], ...] = ()
    """Le pagine con note in fondo: ``(titolo, percorso dal workspace, note)``."""

    loose: tuple[str, ...] = ()
    """Le note che non stanno su nessuna pagina."""

    delta: JournalDelta | None = None
    history_cursor: int | None = None

    board: grow.Pending = grow.Pending()
    """Quel che la bacheca del quaderno aspetta: pagine nuove senza scheda, o
    la prima bacheca."""

    @property
    def user_texts(self) -> list[str]:
        return [text for who, text in self.said if who == "user"]

    @property
    def spoke(self) -> bool:
        """Se l'utente ha detto qualcosa che vale una lettura."""
        return any(len(text) >= _WORTH_READING_CHARS for text in self.user_texts)

    @property
    def has_notes(self) -> bool:
        return bool(self.waiting or self.loose)

    @property
    def reads(self) -> bool:
        """Se c'è qualcosa da far leggere al modello nel suo turno."""
        return self.spoke or self.has_notes

    @property
    def has_work(self) -> bool:
        return self.reads or self.board.asks_a_model


@dataclass(frozen=True)
class Outcome:
    """Com'è andato un passaggio.

    ``status``: ``nothing`` (niente da leggere), ``done``, ``held`` (non era il
    momento: un piano, un aiutante, l'utente, il tetto), ``yielded`` (l'utente è
    tornato mentre girava), ``failed``.
    """

    status: str
    detail: str = ""
    pages: tuple[str, ...] = ()
    notes: int = 0
    lost: dict[str, tuple[str, ...]] = field(default_factory=dict)
    parts: dict[str, dict[str, Any]] = field(default_factory=dict)
    """Per pagina di ``lost``, le parti sparite con le loro parole
    (``dream_card.lost_parts``): quel che la scheda mostra."""
    tell: str = ""
    turn: str = ""
    shelved: tuple[str, ...] = ()
    """Le frasi su di te uscite dalla mano in questa chiusura (solo nel registro)."""
    board: board_close.Growth = board_close.Growth()
    """Quel che è cambiato in bacheca: schede nate, pagine entrate in una scheda."""

    @property
    def closed(self) -> bool:
        """Se la conversazione è in ordine fin dove era stata letta."""
        return self.status in ("nothing", "done")

    @property
    def changed(self) -> bool:
        return bool(self.pages or self.notes or self.shelved or self.board.changed)

    @property
    def needs_the_user(self) -> bool:
        """Se un passaggio che nessuno ha chiesto ha qualcosa da dire.

        Il riordino di ogni giorno tace: una pagina aggiornata si vede aprendola.
        Parla quando serve l'utente — una riscrittura ha perso un nome o un
        numero, il modello ha una cosa che solo lui può decidere, o il passaggio
        non riesce.
        """
        return bool(self.lost or self.tell) or self.status == "failed"


# ── raccolta ────────────────────────────────────────────────────────────


def _mark_of(session: Any) -> int:
    """Da dove leggere: il segno di Dream, o — la prima volta — quel che la
    raccolta del diario e la compattazione avevano già letto."""
    best = 0
    for key in (CLOSED_UNTIL_METADATA_KEY, DIARY_HARVEST_METADATA_KEY):
        value = session.metadata.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            best = max(best, value)
    if CLOSED_UNTIL_METADATA_KEY not in session.metadata:
        best = max(best, int(getattr(session, "last_consolidated", 0) or 0))
    return max(0, min(best, len(session.messages)))


def _exchange(messages: Sequence[dict[str, Any]]) -> tuple[tuple[str, str], ...]:
    """Le parole dell'utente e le risposte di Jenny in *messages*, dal fondo.

    Solo quel che è stato scritto davvero: il rientro di un aiutante o il passo
    di un piano hanno ruolo ``user`` ma non sono parole dell'utente, e i
    risultati degli strumenti non entrano — sono contenuto letto, non detto.
    Nemmeno le righe di un turno che l'utente ha annullato con «Torna a prima»
    (``UNDONE_META``): rilette qui, il fatto tolto tornava in memoria alla
    chiusura (29/11/2026).
    Il tetto toglie dalla testa: i messaggi recenti sono quelli che il turno
    può aver lasciato cadere.
    """
    rows: list[tuple[str, str]] = []
    total = 0
    for row in reversed(messages):
        if is_undone_row(row):
            continue
        role = row.get("role")
        if role == "user" and not row.get(INJECTED_EVENT_META):
            who, clip = "user", _USER_CLIP
        elif role == "assistant" and not row.get("tool_calls"):
            who, clip = "jenny", _REPLY_CLIP
        else:
            continue
        text = " ".join(content_text(row.get("content")).split())
        if not text:
            continue
        if len(text) > clip:
            text = text[:clip].rstrip() + "…"
        total += len(text)
        if total > _SAID_MAX_CHARS and rows:
            break
        rows.append((who, text))
    rows.reverse()
    # Una risposta di Jenny in testa, senza la domanda, non dice niente.
    while rows and rows[0][0] == "jenny":
        rows.pop(0)
    return tuple(rows) if any(who == "user" for who, _ in rows) else ()


def _waiting_pages(place: Place) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """Le pagine del posto con note in fondo, più recenti prima."""
    found: list[tuple[float, str, str, tuple[str, ...]]] = []
    pages_dir = place.pages_dir
    if not pages_dir.is_dir():
        return ()
    for page_rel, title in iter_wiki_pages(pages_dir):
        path = pages_dir / page_rel
        try:
            notes = pending_notes(path.read_text(encoding="utf-8"))
            changed = path.stat().st_mtime
        except (OSError, UnicodeDecodeError):
            continue
        if notes:
            rel = path.relative_to(place.workspace).as_posix()
            found.append((changed, title or page_rel, rel, tuple(notes)))
    found.sort(key=lambda item: item[0], reverse=True)
    return tuple((title, rel, notes) for _, title, rel, notes in found)


def _main_ledger(memory: Any) -> tuple[tuple[str, ...], int | None]:
    """Le righe del registro della chat principale che nessuno ha ancora passato."""
    from jenny.session.keys import UNIFIED_SESSION_KEY

    try:
        cursor = int(memory.get_last_dream_cursor())
        entries = memory.read_unprocessed_history(cursor)
        head = int(memory.current_history_cursor())
    except Exception:  # noqa: BLE001 — senza registro il passaggio lavora sulla conversazione
        logger.opt(exception=True).warning("dream: the ledger could not be read")
        return (), None
    legacy_until = _legacy_until(memory)
    lines = [
        " ".join(str(entry.get("content") or "").split())[:_LOOSE_CLIP]
        for entry in entries
        if entry.get("session_key") in (None, "", UNIFIED_SESSION_KEY)
        and not entry.get("about") and not entry.get("page")
        and not entry.get("untrusted")
        # Un fatto su di te o una regola sono già nel loro file: la riga del
        # registro ne è la traccia, non una nota da sistemare.
        and not str(entry.get("ref") or "").endswith(_OWN_FILES)
        and (entry.get("kind") or legacy_until is None
             or int(entry.get("cursor") or 0) <= legacy_until)
    ]
    return tuple(line for line in lines if line), head


def _legacy_file(memory: Any) -> Path:
    return Path(memory.memory_dir) / _LEGACY_FILE


def _legacy_until(memory: Any) -> int | None:
    """Fin dove i riassunti del registro sono **arretrato** da leggere, o ``None``
    se questo Dream non è ancora mai passato.

    Il Dream a orario leggeva i riassunti delle conversazioni compattate; questo
    legge la conversazione prima che si compatti, quindi un riassunto scritto
    dopo è materia che ha già visto. Quelli rimasti in sospeso il giorno del
    passaggio invece no: li legge una volta, fino a questo cursore.
    """
    try:
        return int(_legacy_file(memory).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def due(agent: Any, place: Place) -> bool:
    """Se vale la pena raccogliere il materiale di *place*: un controllo che
    non apre né pagine né diari.

    Il giro delle conversazioni chiuse passa su ogni posto più volte l'ora, e
    quasi sempre non c'è niente: qui si guardano la sessione (già in memoria),
    le date dei file del diario e i due cursori del registro. Ogni nota
    scritta da ``note`` lascia una riga in uno di quei due posti, quindi una
    pagina con note in attesa non resta mai fuori.
    """
    sessions = agent.sessions
    if sessions.read_session_metadata(place.session_key) is not None:
        session = sessions.get_or_create(place.session_key)
        if session.metadata.get(_MORE_KEY):
            return True
        said = _exchange(list(session.messages)[_mark_of(session):])
        if any(who == "user" and len(text) >= _WORTH_READING_CHARS for who, text in said):
            return True
    if place.is_notebook:
        return journal_has_news(place.root) or _board_waits(place)
    memory = getattr(getattr(agent, "context", None), "memory", None)
    try:
        return memory is not None and (
            memory.current_history_cursor() > memory.get_last_dream_cursor())
    except Exception:  # noqa: BLE001 — nel dubbio si guarda
        return True


def _board_waits(place: Place) -> bool:
    """Se la bacheca del quaderno aspetta qualcosa: non apre pagine."""
    try:
        return bool(board_close.waiting(place.root))
    except Exception:  # noqa: BLE001 — una bacheca illeggibile non fa partire un passaggio
        logger.opt(exception=True).debug("dream: the board of {} could not be read", place.id)
        return False


def _board_of(place: Place) -> grow.Pending:
    """Quel che la bacheca aspetta dal modello. Una bacheca che non è mai
    cresciuta da sola qui viene solo segnata (:func:`jenny.board.grow.start`):
    le pagine che ha già fuori restano dove sono, e non c'è niente da chiedere."""
    try:
        todo = board_close.waiting(place.root)
        if todo.kind == grow.START:
            grow.start(place.root)
            todo = board_close.waiting(place.root)
        return todo if todo.asks_a_model else grow.Pending()
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).warning("dream: the board of {} was not looked at", place.id)
        return grow.Pending()


def gather(agent: Any, place: Place) -> Material:
    """Legge il posto e la sua conversazione: niente modello, niente scritture."""
    sessions = agent.sessions
    said: tuple[tuple[str, str], ...] = ()
    span_end, last = 0, None
    if sessions.read_session_metadata(place.session_key) is not None:
        session = sessions.get_or_create(place.session_key)
        messages = list(session.messages)
        span_end = len(messages)
        last = messages[-1] if messages else None
        said = _exchange(messages[_mark_of(session):])
    waiting = _waiting_pages(place)
    on_pages = {_bare(note) for _, _, notes in waiting for note in notes}
    delta: JournalDelta | None = None
    history_cursor: int | None = None
    board = grow.Pending()
    if place.is_notebook:
        delta = read_journal_delta(place.root, read_cursor(place.root))
        loose = tuple(
            line for day in delta.files for line in day.lines if _bare(line) not in on_pages
        )
        board = _board_of(place)
    else:
        memory = getattr(getattr(agent, "context", None), "memory", None)
        loose, history_cursor = _main_ledger(memory) if memory is not None else ((), None)
    return Material(
        place=place, said=said, span_end=span_end, last_message=last, waiting=waiting,
        loose=loose, delta=delta, history_cursor=history_cursor, board=board,
    )


# ── il prompt ────────────────────────────────────────────────────────────


def _has_board(place: Place) -> bool:
    if not place.is_notebook:
        return False
    from jenny.board.store import read_board

    board = read_board(place.root)
    return bool(board and board.get("cards"))


def build_prompt(material: Material) -> str:
    place = material.place
    said = "\n".join(
        f"{'User' if who == 'user' else 'Jenny'}: {text}" for who, text in material.said
    ) if material.spoke else ""
    blocks: list[str] = []
    for title, rel, notes in material.waiting[:_WAITING_PAGES_SHOWN]:
        lines = "\n".join(f"  {n}. {_bare(note)}" for n, note in enumerate(notes, 1))
        blocks.append(f"- [[{title}]] (`{rel}`)\n{lines}")
    hidden = len(material.waiting) - _WAITING_PAGES_SHOWN
    if hidden > 0:
        blocks.append(f"- …and {hidden} more pages, for the next time.")
    loose = [f"- {_bare(line)}" for line in material.loose[:_LOOSE_SHOWN]]
    if len(material.loose) > _LOOSE_SHOWN:
        loose.append(f"- …and {len(material.loose) - _LOOSE_SHOWN} more, for the next time.")
    return render_template(
        "agent/dream.md",
        strip=True,
        where=f"the notebook **{place.name}**" if place.is_notebook else "the main chat",
        said=said,
        waiting="\n".join(blocks),
        loose="\n".join(loose),
        has_board=_has_board(place),
        max_pages=MAX_PAGES,
        # Un quaderno privato non manda niente a ``USER.md``: il passo che chiede
        # i fatti sulla persona non c'è, e ``_Limits`` rifiuta comunque.
        private=is_private_notebook(place),
    )


# ── la cassetta ───────────────────────────────────────────────────────────


class _Limits:
    """Quel che il passaggio può ancora fare, contato mentre lo fa."""

    def __init__(self, material: Material, user_is_back: Callable[[], bool] | None) -> None:
        self._place = material.place
        self._loose = bool(material.loose)
        self._said = material.spoke
        self._user_is_back = user_is_back
        # Letto una volta: il segno sta nell'``AGENTS.md`` del quaderno, che il
        # passaggio non può scrivere.
        self._private = is_private_notebook(material.place)
        self.pages: set[str] = set()
        self.yielded = False
        # I nomi e i numeri di ogni nota che c'è già: quelle senza pagina e
        # quelle che aspettano in fondo a una pagina. Una nota del passaggio
        # che non porta niente di nuovo è un doppione (prova sui dati del Titan,
        # 27/11/2026: il fatto detto nel turno, già notato da Jenny, il
        # passaggio lo rinotava, e il diario lo aveva due volte).
        noted = [*material.loose, *(n for _, _, notes in material.waiting for n in notes)]
        self._noted = [a for a in (anchors.extract(_bare(x)) for x in noted) if a]

    def _has_waiting_notes(self, name: str) -> bool:
        """Se la pagina *name* ha note in fondo **adesso**: anche una che il
        passaggio ha appena scritto con ``note``."""
        from jenny.agent.tools.place_files import find_page

        try:
            path, _ = find_page(self._place.root, name)
            return path is not None and bool(pending_notes(path.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            return False

    def refusal(self, name: str, params: dict[str, Any]) -> str | None:
        if name not in ("note", "page", "board") or (
            name == "board" and params.get("action") == "show"
        ):
            return None
        if self.yielded or (self._user_is_back is not None and self._user_is_back()):
            self.yielded = True
            return ("The user is writing here again: stop now. Write nothing more and end "
                    "with DONE; this will be picked up the next time.")
        other = " ".join(str(params.get("notebook") or "").split())
        if other and not (self._place.is_notebook and other == self._place.name):
            return ("This pass works only in the place it was started for. Nothing was "
                    "written: leave `notebook` empty.")
        if name == "note":
            if self._private and str(params.get("about") or "").strip().lower() == "user":
                from jenny.agent.tools.note import PRIVATE_NOTEBOOK_REFUSAL

                return PRIVATE_NOTEBOOK_REFUSAL
            return self._already_noted(str(params.get("text") or ""))
        if name != "page":
            return None
        name = " ".join(str(params.get("page") or "").split())
        page = name.casefold()
        if params.get("action") == "split":
            return "Pages are not split from here: tell the user with a TELL line."
        if params.get("action") == "create" and not (self._loose or self._said):
            return "No note asks for a new page. Nothing was written."
        # Una pagina che il passaggio ha già riscritto resta sua fino alla fine:
        # la seconda riscrittura rimette quel che la prima ha perso, come il
        # risultato di ``page`` invita a fare. Senza questo, chiusa la nota la
        # riparazione era rifiutata (Titan, 30/11/2026: due passaggi su quattro,
        # che per passare si sono inventati una nota).
        if (params.get("action") == "replace_section" and not self._loose
                and page not in self.pages and not self._has_waiting_notes(name)):
            return ("No note waits on that page, so it is not rewritten from here. "
                    "Nothing was written.")
        if params.get("action") == "replace_section":
            refusal = self._no_such_section(name, str(params.get("heading") or ""))
            if refusal:
                return refusal
        if page not in self.pages and len(self.pages) >= MAX_PAGES:
            return (f"{MAX_PAGES} pages were changed already: the rest waits for the next "
                    "time. End now.")
        self.pages.add(page)
        return None


    def _already_noted(self, text: str) -> str | None:
        """Rifiuta una nota i cui nomi e numeri stanno già tutti in una nota.

        Una riga senza nomi né numeri passa: il codice non sa giudicarla, e lo
        dice il prompt. Una che passa entra fra le note, così il passaggio non
        la ripete due volte.
        """
        found = anchors.extract(" ".join(text.split()))
        if not found:
            return None
        if any(found <= old for old in self._noted):
            return ("That is already noted: a note below has the same names and numbers. "
                    "Nothing was written.")
        self._noted.append(found)
        return None

    def _no_such_section(self, name: str, heading: str) -> str | None:
        """Il passaggio riscrive una sezione che la pagina ha già, mai una nuova.

        Sui dati del Titan (27/11/2026) un passaggio ha aggiunto una sezione
        «In pratica» che ripeteva fatti già nella pagina: un riassunto in più,
        che nessuna nota chiedeva. Una sezione nuova la fa Jenny quando
        l'utente lo chiede.
        """
        from jenny.agent.tools.place_files import find_page
        from jenny.utils.page_notes import split_notes
        from jenny.utils.page_sections import SectionNotFoundError, find_section, headings

        try:
            path, _ = find_page(self._place.root, name)
            if path is None:
                return None
            body, _ = split_notes(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return None
        try:
            find_section(body, " ".join(heading.split()))
        except SectionNotFoundError:
            listed = ", ".join(f"«{h}»" for h in headings(body)) or "none"
            return (f"«{heading}» is not a section of that page (its sections: {listed}). "
                    "Put the notes into the section they belong to; this pass does not add "
                    "sections. Nothing was written.")
        return None


def build_tools(agent: Any, material: Material, limits: _Limits) -> Any:
    """La cassetta chiusa del passaggio: leggere, ``note``, ``page``, la bacheca.

    **Questa funzione è il confinamento.** L'elenco è chiuso — nessun ``spawn``,
    nessun ``python_exec``, nessun web, nessun ``message``, nessuno strumento dei
    file che scriva — e le tre scritture passano da :class:`_Limits` prima di
    partire. Il posto lo danno lo scope del turno (``WorkspaceScopeResolver``)
    e la chiave della sessione, non un parametro che il modello possa cambiare:
    un ``notebook=`` diverso è rifiutato da ``place_for``, perché l'utente non
    l'ha nominato.
    """
    from jenny.agent.tools.board import BoardTool
    from jenny.agent.tools.file_state import FileStates
    from jenny.agent.tools.filesystem import ListDirTool, ReadFileTool
    from jenny.agent.tools.note import NoteTool
    from jenny.agent.tools.page import PageTool
    from jenny.agent.tools.registry import ToolRegistry
    from jenny.agent.tools.search import GrepTool

    place = material.place
    root = place.workspace.resolve()
    timezone = getattr(getattr(agent, "context", None), "timezone", None)
    memory = getattr(getattr(agent, "context", None), "memory", None)

    class _Fenced(ToolRegistry):
        # In ``prepare_call`` e non in ``execute``: il runner risolve la
        # chiamata da qui e poi invoca lo strumento diretto, senza passare da
        # ``execute`` (v. la nota in ``ToolRegistry.prepare_call``).
        def prepare_call(self, name: str, params: Any) -> tuple[Any, Any, str | None]:
            tool, cast, error = super().prepare_call(name, params)
            if error is None and tool is not None:
                refusal = limits.refusal(tool.name, cast if isinstance(cast, dict) else {})
                if refusal is not None:
                    return None, cast, refusal
            return tool, cast, error

    tools = _Fenced()
    file_states = FileStates()
    for read_tool in (ReadFileTool, ListDirTool, GrepTool):
        tools.register(read_tool(
            workspace=root, allowed_dir=root, file_states=file_states, read_media_dir=False))
    tools.register(NoteTool(workspace=root, memory_store=memory, timezone=timezone))
    tools.register(PageTool(workspace=root))
    if _has_board(place):
        tools.register(BoardTool(
            timezone=timezone, workspace=root, actions=("show", "write_drawer")))
    return tools


# ── dopo il modello ─────────────────────────────────────────────────────────


def _tell(resp: Any) -> str:
    text = getattr(resp, "content", None)
    match = _TELL_RE.search(text) if isinstance(text, str) else None
    return " ".join(match.group(1).split())[:_TELL_MAX_CHARS] if match else ""


def _work_of(
    place: Place, turn: str,
) -> tuple[tuple[str, ...], dict[str, tuple[str, ...]], dict[str, dict[str, Any]]]:
    """Le pagine che il passaggio ha cambiato, i nomi e numeri che ne sono caduti,
    e le parti sparite che li portavano (``dream_card.lost_parts``).

    Letto dal registro del turno e non dal racconto del modello: il prima è il
    contenuto che il registro ha salvato, il dopo è il file.
    """
    from jenny.agent.turn_work import turn_journal_key
    from jenny.agent.write_journal import journal_for

    pages: list[str] = []
    lost: dict[str, tuple[str, ...]] = {}
    parts: dict[str, dict[str, Any]] = {}
    try:
        journal = journal_for(place.workspace, turn_journal_key(turn))
        entries = journal.entries()
    except Exception:  # noqa: BLE001 — senza registro si dice meno, non si rompe
        logger.opt(exception=True).warning("dream: the turn's journal could not be read")
        return (), {}, {}
    pages_dir = place.pages_dir.resolve()
    first: dict[str, Any] = {}
    for entry in entries:
        first.setdefault(str(entry.get("path") or ""), entry.get("before"))
    for rel, before_sha in first.items():
        path = (place.workspace / rel).resolve()
        if not rel.endswith(".md") or pages_dir not in path.parents or not path.is_file():
            continue
        title = _title_of(place, path)
        pages.append(title)
        raw = journal.saved_content(before_sha) if isinstance(before_sha, str) else None
        if raw is None:
            continue
        try:
            before, after = raw.decode("utf-8"), path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if before.strip() != after.strip():
            _keep_replaced(place, title, before)
        dropped, _ = anchors.delta(_facts(before), _facts(after))
        if dropped:
            forms = anchors.surface_forms([before])
            lost[title] = tuple(sorted(forms.get(key, key) for key in dropped))
            parts[title] = dream_card.lost_parts(before, after, dropped)
    return tuple(pages), lost, parts


def _facts(text: str) -> str:
    """Il testo di una pagina senza le date delle note in fondo: una nota che
    entra nel corpo perde la sua ora, e non è un nome caduto."""
    notes = pending_notes(text)
    return "\n".join([page_body(text), *(_bare(note) for note in notes)])


def _title_of(place: Place, path: Path) -> str:
    from jenny.agent.tools.place_files import page_title

    try:
        return page_title(place.root, path)
    except Exception:  # noqa: BLE001
        return path.stem


def _keep_replaced(place: Place, title: str, before: str) -> None:
    """Il testo di prima di una pagina che il passaggio ha cambiato.

    In ``raw/replaced/<giorno>.md`` del posto, per :data:`REPLACED_KEPT_DAYS`
    giorni. È la via di ritorno di un passaggio che non ha detto niente: Jenny
    lo legge quando l'utente chiede com'era, o di rimetterlo.
    """
    target = place.root / "raw" / "replaced" / f"{datetime.now():%Y%m%d}.md"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        oldest = f"{datetime.now() - timedelta(days=REPLACED_KEPT_DAYS):%Y%m%d}"
        for old in target.parent.glob("*.md"):
            if old.stem.isdigit() and len(old.stem) == 8 and old.stem < oldest:
                old.unlink(missing_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(f"## {title} — before {datetime.now():%H:%M}\n\n{before.rstrip()}\n\n")
    except OSError as exc:
        logger.warning("dream: the replaced text of {} was not kept: {}", title, exc)


def _notes_of(agent: Any, turn: str) -> int:
    memory = getattr(getattr(agent, "context", None), "memory", None)
    if memory is None:
        return 0
    try:
        return sum(1 for entry in memory.read_unprocessed_history(0) if entry.get("turn") == turn)
    except Exception:  # noqa: BLE001
        return 0


def _commit(agent: Any, material: Material, *, turn: str = "", more: bool = False) -> bool:
    """Fa avanzare i segnalibri su quel che il passaggio ha letto.

    La sessione avanza solo se è ancora quella letta: se nel frattempo è stata
    azzerata o accorciata, un indice scritto su messaggi diversi salterebbe i
    nuovi. *more* dice che il passaggio si è fermato al tetto delle pagine: il
    prossimo giro riparte da solo. Con *turn*, i cursori passano anche sopra le
    righe che il passaggio stesso ha scritto — altrimenti ogni passaggio che
    tiene una nota ne farebbe partire un altro, a vuoto. Vero se ogni segno è
    andato su disco.
    """
    place = material.place
    ok = True
    sessions = agent.sessions
    if sessions.read_session_metadata(place.session_key) is not None:
        session = sessions.get_or_create(place.session_key)
        same = (not material.span_end or (
            len(session.messages) >= material.span_end
            and session.messages[material.span_end - 1] == material.last_message))
        changed = bool(session.metadata.get(_MORE_KEY)) != more
        if same and material.span_end:
            changed = changed or session.metadata.get(CLOSED_UNTIL_METADATA_KEY) != material.span_end
            session.metadata[CLOSED_UNTIL_METADATA_KEY] = material.span_end
        if more:
            session.metadata[_MORE_KEY] = True
        else:
            session.metadata.pop(_MORE_KEY, None)
        if changed:
            sessions.save(session)
        ok = same
    try:
        if material.delta is not None:
            state = read_cursor(place.root)
            if not material.delta.is_empty:
                state = state.advanced(material.delta)
            own = read_journal_delta(place.root, state) if turn else None
            if own is not None and not own.is_empty and _all_mine(agent, turn, own):
                state = state.advanced(own)
            # Anche a delta vuoto: l'ora dell'ultima lettura è quel che
            # ``journal_has_news`` confronta con le date dei file.
            write_cursor(place.root, state.advanced(JournalDelta()))
        if material.history_cursor is not None:
            memory = agent.context.memory
            head = material.history_cursor
            if turn:
                later = memory.read_unprocessed_history(head)
                if later and all(entry.get("turn") == turn for entry in later):
                    head = int(memory.current_history_cursor())
            if _legacy_until(memory) is None:
                atomic_write(_legacy_file(memory), str(material.history_cursor))
            if head > memory.get_last_dream_cursor():
                memory.set_last_dream_cursor(head)
                # Il taglio del registro: le voci più vecchie del tetto vanno
                # nell'archivio per mese. Lo faceva la fine del ciclo a orario;
                # ora è qui, quando il cursore avanza, perché il taglio tiene
                # quel che sta oltre il cursore.
                memory.compact_history()
    except OSError as exc:
        logger.error("dream: {} was tidied but its bookmark was not written: {}", place.id, exc)
        ok = False
    return ok


def _all_mine(agent: Any, turn: str, delta: JournalDelta) -> bool:
    """Se ogni riga di *delta* è una nota scritta dal passaggio *turn*."""
    memory = getattr(getattr(agent, "context", None), "memory", None)
    if memory is None:
        return False
    try:
        mine = {
            " ".join(str(entry.get("content") or "").split())
            for entry in memory.read_unprocessed_history(0) if entry.get("turn") == turn
        }
    except Exception:  # noqa: BLE001
        return False
    lines = [_MARKER_RE.sub("", _bare(line)) for day in delta.files for line in day.lines]
    return bool(lines) and all(line in mine for line in lines)


def _today(agent: Any) -> str:
    from jenny.utils.clock import local_now

    timezone = getattr(getattr(agent, "context", None), "timezone", None)
    return local_now(timezone).strftime("%Y-%m-%d")


def _passes_today(agent: Any, place: Place, *, count: bool) -> int:
    """Quanti passaggi ha fatto oggi questo posto; con *count* ne segna uno."""
    sessions = agent.sessions
    if sessions.read_session_metadata(place.session_key) is None:
        return 0
    session = sessions.get_or_create(place.session_key)
    today = _today(agent)
    raw = session.metadata.get(_DAY_KEY)
    done = int(raw.get("passes", 0)) if isinstance(raw, dict) and raw.get("day") == today else 0
    if count:
        session.metadata[_DAY_KEY] = {"day": today, "passes": done + 1}
        sessions.save(session)
        return done + 1
    return done


def _settings() -> tuple[bool, int]:
    try:
        from jenny.config.loader import load_config

        cfg = load_config().agents.defaults.dream
        return bool(cfg.enabled), int(getattr(cfg, "max_passes_per_day", MAX_PASSES_PER_DAY))
    except Exception:  # noqa: BLE001 — una config illeggibile non spegne il passaggio
        return True, MAX_PASSES_PER_DAY


def enabled() -> bool:
    return _settings()[0]


def _in_hand_budget() -> int:
    try:
        from jenny.config.loader import load_config

        return int(load_config().agents.defaults.dream.user_in_hand_chars)
    except Exception:  # noqa: BLE001 — senza config, il tetto di serie
        return USER_IN_HAND_CHARS


def _shelve(place: Place) -> tuple[str, ...]:
    """Le frasi su di te che escono dalla mano perché non c'è più posto.

    Alla chiusura di ogni posto, perché un fatto su di te si annota da ovunque.
    Non è il modello a scegliere: v. ``memory_service.shelve_over_budget``.
    """
    from jenny.agent import memory_locks
    from jenny.agent.memory_service import shelve_over_budget

    try:
        # Prima i segni delle frasi fissate si riallineano ai file: una frase
        # che l'utente ha cambiato dall'officina porta con sé il suo segno, e
        # una che ha tolto lo perde. Lo faceva l'inizio del ciclo a orario.
        memory_locks.reconcile(place.workspace)
        moved = shelve_over_budget(place.workspace, _in_hand_budget())
    except Exception:  # noqa: BLE001 — la chiusura non fallisce per questo
        logger.opt(exception=True).warning("dream: USER.md was not brought under its budget")
        return ()
    return tuple(str(row["text"]) for row in moved)


def _held_by(agent: Any, place: Place) -> str:
    """Perché adesso non è il momento, o ``""``."""
    if place.session_key in set(_active(agent)):
        return "the user or a helper is working here"
    if place.is_notebook:
        try:
            from jenny.plan.model import HELD_STATUSES
            from jenny.plan.store import PlanStore

            plans = PlanStore.for_workspace(place.workspace).list_all()
            if any(p.notebook == place.name and p.status in HELD_STATUSES for p in plans):
                return "a plan holds this notebook"
        except Exception:  # noqa: BLE001 — i piani illeggibili non fermano il passaggio
            logger.warning("dream: plans unreadable, {} not skipped for a plan", place.id)
    return ""


def _active(agent: Any) -> Sequence[str]:
    """Le sessioni in cui qualcuno lavora adesso: un turno, o un aiutante
    lanciato da lì che non ha ancora finito."""
    keys: list[str] = []
    active = getattr(agent, "active_session_keys", None)
    helpers = getattr(getattr(agent, "subagents", None), "active_origin_session_keys", None)
    for source in (active, helpers):
        try:
            keys.extend(source() or ()) if callable(source) else None
        except Exception:  # noqa: BLE001 — un segnale illeggibile non ferma il passaggio
            continue
    return tuple(keys)


# ── il passaggio ───────────────────────────────────────────────────────────


async def run_dream(
    agent: Any,
    place: Place,
    *,
    manual: bool = False,
    say: Callable[[Place, Outcome], Awaitable[None]] | None = None,
    material: Material | None = None,
) -> Outcome:
    """Un passaggio su *place*. Unico ingresso: la chiusura e ``/dream``.

    *manual* è ``/dream``: l'ha chiesto l'utente, quindi non cede il passo a un
    suo messaggio, non conta sul tetto del giorno e risponde lui a chi l'ha
    chiesto. *say* porta l'esito nella chat del posto solo quando serve
    l'utente (:attr:`Outcome.needs_the_user`): il riordino di ogni giorno tace.
    *material* è quel che c'era da leggere, raccolto da chi sta per buttarlo:
    ``/new`` azzera la conversazione, e la chiude prima.
    """
    if place.id in _IN_FLIGHT:
        return Outcome("held", "a pass is already running here")
    _IN_FLIGHT.add(place.id)
    try:
        if not place.exists:
            return Outcome("nothing")
        if material is None:
            if not manual and not due(agent, place):
                return _nothing_to_read(place)
            material = gather(agent, place)
        if not material.has_work:
            _commit(agent, material)
            return _nothing_to_read(place)
        if not manual:
            held = _held_by(agent, place)
            if held:
                return Outcome("held", held)
            if _passes_today(agent, place, count=False) >= _settings()[1]:
                return Outcome("held", "today's passes for this place are used up")
            if len(_IN_FLIGHT) > 1:
                return Outcome("held", "another place is being put in order")
            now = time.monotonic()
            _RECENT_PASSES[:] = [t for t in _RECENT_PASSES if now - t < 3600]
            if len(_RECENT_PASSES) >= MAX_PASSES_PER_HOUR:
                return Outcome("held", "this hour's passes are used up")
            _RECENT_PASSES.append(now)
        outcome = await _pass(agent, material, manual=manual)
        if outcome.status == "failed":
            failures = _FAILURES[place.id] = _FAILURES.get(place.id, 0) + 1
            logger.warning("dream: {} failed ({} in a row): {}", place.id, failures,
                           outcome.detail)
            if failures != FAILURES_ARE_NOTABLE:
                return outcome
        else:
            _FAILURES.pop(place.id, None)
        if outcome.closed:
            outcome = replace(outcome, shelved=_shelve(place))
        if say is not None and not manual and outcome.needs_the_user:
            await _deliver(say, place, outcome)
        return outcome
    finally:
        _IN_FLIGHT.discard(place.id)


def _nothing_to_read(place: Place) -> Outcome:
    """La chiusura di un posto in cui non c'è niente da leggere.

    Resta una cosa che non chiede un modello: quel che Jenny ha in mano su di
    te può essere oltre il suo tetto, per una nota presa altrove. Non lo dice
    in chat: le frasi uscite dalla mano si leggono nella pagina Memoria.
    """
    return Outcome("nothing", shelved=_shelve(place))


async def _deliver(say: Callable[[Place, Outcome], Awaitable[None]], place: Place,
                   outcome: Outcome) -> None:
    try:
        await say(place, outcome)
    except Exception:  # noqa: BLE001 — il lavoro è fatto anche se non si è detto
        logger.opt(exception=True).warning("dream: the outcome was not delivered")


async def _pass(agent: Any, material: Material, *, manual: bool) -> Outcome:
    place = material.place
    turn = uuid.uuid4().hex
    session_key = dream_session_key(place)
    user_is_back = None if manual else (lambda: place.session_key in set(_active(agent)))
    limits = _Limits(material, user_is_back)
    started = time.monotonic()
    resp: Any = None
    if not manual:
        _passes_today(agent, place, count=True)
    if material.reads:
        try:
            tools = build_tools(agent, material, limits)
            resp = await run_internal_turn(
                agent, build_prompt(material), session_key=session_key, tools=tools,
                metadata={WEBUI_TURN_METADATA_KEY: turn, DREAM_SAID_META: material.user_texts,
                          MAX_ITERATIONS_META: MAX_ITERATIONS},
            )
        except Exception as exc:  # noqa: BLE001 — l'esito viaggia nell'Outcome
            logger.exception("dream: the pass over {} failed", place.id)
            return Outcome("failed", str(exc), turn=turn)
        finally:
            _prune(agent)
    pages, lost, parts = _work_of(place, turn)
    notes = _notes_of(agent, turn)
    if limits.yielded:
        logger.info("dream: {} yielded to the user after {:.1f}s ({} pages, {} notes)",
                    place.id, time.monotonic() - started, len(pages), notes)
        return Outcome("yielded", pages=pages, notes=notes, lost=lost, parts=parts,
                       turn=turn)
    if material.reads and not internal_run_completed(resp):
        return Outcome("failed", "the pass did not finish", pages=pages, notes=notes,
                       lost=lost, parts=parts, turn=turn)
    more = len(limits.pages) >= MAX_PAGES and bool(_waiting_pages(place))
    _commit(agent, material, turn=turn, more=more)
    # Dopo i segnalibri: quel che il turno ha letto è al sicuro anche se la
    # bacheca non cresce. Le pagine le guarda da capo, perché il turno può
    # averne appena fatta una.
    growth = await board_close.grow_board(
        agent, place, turn=turn, session_key=session_key, stop=user_is_back)
    logger.info("dream: {} — {} pages, {} notes, board {}+{}+{} in {:.1f}s", place.id,
                len(pages), notes, growth.born, len(growth.cards), len(growth.placed),
                time.monotonic() - started)
    return Outcome("done", pages=pages, notes=notes, lost=lost, parts=parts,
                   tell=_tell(resp), turn=turn, board=growth)


def _prune(agent: Any) -> None:
    """Tiene le ultime sessioni di passaggio e butta le altre, con le loro cache."""
    try:
        removed = prune_internal_sessions(agent.sessions, DREAM_SESSION_PREFIX.rstrip(":"))
        evict = getattr(agent, "evict_pruned_sessions", None)
        if removed and callable(evict):
            evict(removed)
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).debug("dream: old pass sessions not pruned")


# ── dirlo ───────────────────────────────────────────────────────────────────


def describe(outcome: Outcome, *, asked: bool = True) -> str:
    """Il messaggio per l'utente, costruito dal codice e nella sua lingua.

    *asked* è ``/dream``: chi l'ha chiesto legge tutto quel che è cambiato. Un
    passaggio partito da solo dice solo quel per cui serve l'utente.
    """
    from jenny.runtime.user_text import say as text

    if outcome.status == "failed":
        return text("dream.failed")
    if outcome.status == "held":
        return text("dream.held")
    if outcome.status == "yielded":
        return text("dream.yielded")
    if not asked:
        lines = [_lost_line(outcome, title) for title in outcome.lost]
        if outcome.tell:
            lines.append(outcome.tell)
        return "\n\n".join(lines)
    parts: list[str] = []
    if outcome.pages:
        listed = ", ".join(f"[[{title}]]" for title in outcome.pages)
        parts.append(text("dream.pages_one" if len(outcome.pages) == 1 else "dream.pages_many",
                          count=len(outcome.pages), pages=listed))
    if outcome.notes:
        parts.append(text("dream.notes_one" if outcome.notes == 1 else "dream.notes_many",
                          count=outcome.notes))
    parts.extend(_board_parts(outcome.board))
    lines = [text("dream.did", what=" · ".join(parts))] if parts else []
    for title in outcome.lost:
        lines.append(_lost_line(outcome, title))
    if outcome.shelved:
        listed = "; ".join(f"«{fact}»" for fact in outcome.shelved[:_SHELVED_NAMED])
        more = len(outcome.shelved) - _SHELVED_NAMED
        if more > 0:
            listed += text("dream.shelved_more", count=more)
        lines.append(text("dream.shelved_one" if len(outcome.shelved) == 1
                          else "dream.shelved_many", count=len(outcome.shelved), facts=listed))
    if outcome.tell:
        lines.append(outcome.tell)
    return "\n\n".join(lines) if lines else text("dream.nothing")


def _board_parts(growth: board_close.Growth) -> list[str]:
    """Cosa è cambiato in bacheca, per il messaggio di chi ha chiesto ``/dream``."""
    from jenny.runtime.user_text import say as text

    parts: list[str] = []
    if growth.born:
        parts.append(text("dream.board_born", count=growth.born))
    if growth.cards:
        listed = ", ".join(f"«{title}»" for title in growth.cards)
        parts.append(text("dream.cards_one" if len(growth.cards) == 1 else "dream.cards_many",
                          count=len(growth.cards), cards=listed))
    if growth.placed:
        listed = ", ".join(f"[[{title}]]" for title in growth.placed)
        parts.append(text("dream.placed_one" if len(growth.placed) == 1 else "dream.placed_many",
                          count=len(growth.placed), pages=listed))
    return parts


def _lost_line(outcome: Outcome, title: str) -> str:
    """Cosa manca in *title*, con le parole delle parti sparite quando ci sono.

    È il testo del messaggio sotto la scheda: chi non la disegna (la tendina, la
    cronologia di Jenny) legge «3. Ragù della domenica», non «3».
    """
    from jenny.runtime.user_text import say as text

    items = (outcome.parts.get(title) or {}).get("items") or ()
    heads = [f"«{item['head']}»" for item in items
             if item.get("kind") != "names" and item.get("head")]
    names = "; ".join(heads) if heads else ", ".join(outcome.lost.get(title, ()))
    return text("dream.lost", page=title, names=names)
