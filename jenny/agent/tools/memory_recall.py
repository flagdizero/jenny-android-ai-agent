"""Recupero dal tier freddo: come si ritrova un fatto che è stato degradato.

La fase 2 ha reso la cancellazione una degradazione, e ha mantenuto la promessa
sul disco — 16 voci spostate in un solo pomeriggio, zero perse. Ma "non è perso"
è un'affermazione sul filesystem, non su ciò che Jenny sa.

**Due modi di entrare, e nessuno sostituisce l'altro.** Senza ``query`` l'elenco
torna intero, a pagine, e a scegliere è il modello: è il modo che regge il
bilinguismo, perché un fatto scritto in italiano si riconosce anche da una
domanda in inglese. Con ``query`` il tool cerca per sottostringa le parole che il
modello passa, in tutte e due le lingue (v. ``jenny.agent.memory_search``). La
ricerca è arrivata quando l'elenco ha smesso di bastare: sul telefono, il
12/10/2026, la prima pagina mostrava 119 fatti archiviati su 479, gli ultimi
otto giorni. Una ricerca vuota non dice mai "non c'è": dice di provare altre
parole, o di sfogliare.

**Una riga per fatto, non per formulazione.** Una voce riscritta lascia in
archivio la versione vecchia, legata alla nuova (``superseded_by``): 271 file su
479 erano versioni di 65 fatti. L'elenco ne mostra la più recente, col numero
delle precedenti; aprirla le mostra tutte, e la formulazione viva se c'è. Un
fatto smentito (``retracted``) si presenta come tale.

**Nessun secondo modello, e niente ``spawn``.** ``spawn`` è asincrono per
contratto, e un recupero che risponde tre turni dopo non è un recupero.

**Nessun indice su disco.** L'elenco si deriva dalla cartella a ogni chiamata:
un file di indice sarebbe una seconda verità da tenere allineata.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent.memory import RESTORE_KIND, RETRACT_KIND, retracted_turns
from jenny.agent.memory_archive import (
    ArchiveChain,
    ArchivedEntry,
    archive_chains,
    history_archive_dir,
    list_archived,
    lost_details,
)
from jenny.agent.memory_search import query_terms, search
from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.memory_entries import MEMORY_TARGETS, parse_entries
from jenny.agent.tools.schema import (
    ArraySchema,
    IntegerSchema,
    StringSchema,
    tool_parameters_schema,
)
from jenny.security.workspace_access import current_tool_workspace
from jenny.utils.helpers import clip
from jenny.utils.path import iter_jsonl

# Una pagina dell'elenco, in caratteri. Sotto i 16.000 di ``max_tool_result_chars``
# di proposito: oltre, il risultato finisce in un file e il modello ne vede solo
# l'anteprima — successo sull'emulatore il 12/10/2026 con la pagina da 24.000.
_INDEX_MAX_CHARS = 12_000

# Quante voci trovate si mostrano al più: le altre si dicono, non si tacciono.
_SEARCH_MAX_RESULTS = 40

# Quanti nomi persi si elencano accanto a una voce trovata: gli altri si contano.
_LOST_NAMED = 6

_QUERY_DESCRIPTION = (
    "Words to search for. Give them in both Italian and English, with synonyms "
    "(e.g. [\"boat\", \"barca\", \"sailing\", \"vela\"]): matching is by word, "
    "and the memory is written in both languages. Omit to browse instead."
)
_PAGE_DESCRIPTION = "Page of the full list when browsing without a query, from 1 (the newest)."
_NO_MATCH = (
    "Nothing matched {terms}. That does not mean it was never said: try other words, "
    "the other language, or browse the list without a query."
)


def _first_line(text: str) -> str:
    stripped = text.strip()
    return stripped.splitlines()[0] if stripped else ""


def _status(entry: ArchivedEntry) -> str:
    if entry.retracted:
        return " [RETRACTED: the user said this was never true]"
    if entry.superseded_by:
        return " [replaced by a newer wording]"
    return ""


def _index_line(chain: ArchiveChain) -> str:
    """Una riga per fatto: l'id per aprirlo, e la formulazione più recente.

    Il fatto viene troncato a riga, non a carattere: una voce multi-riga si
    presenta con la prima, che è quella che la introduce.
    """
    entry = chain.latest
    when = f" [{entry.demoted}]" if entry.demoted else ""
    older = len(chain.versions) - 1
    more = f" (+{older} earlier wording{'s' if older > 1 else ''})" if older else ""
    return f"- {entry.id}{when} {_first_line(entry.text)}{more}{_status(entry)}"


def _render_entry(entry: ArchivedEntry) -> str:
    """Una voce aperta, col suo indirizzo di provenienza e il suo stato."""
    where = " › ".join(p for p in (entry.source, entry.heading) if p)
    head = f"{entry.id}"
    if where:
        head += f" — from {where}"
    if entry.demoted:
        head += f", demoted {entry.demoted}"
    return f"{head}{_status(entry)}\n{entry.text.strip()}"


def _pages(lines: list[str]) -> list[list[str]]:
    pages: list[list[str]] = [[]]
    used = 0
    for line in lines:
        if pages[-1] and used + len(line) + 1 > _INDEX_MAX_CHARS:
            pages.append([])
            used = 0
        pages[-1].append(line)
        used += len(line) + 1
    return pages


def _page_number(page: Any) -> int:
    try:
        return max(1, int(page))
    except (TypeError, ValueError):
        return 1


class _RecallTool(Tool):
    """Quel che ``recall`` e ``recall_history`` hanno in comune: dove leggono e chi li ha.

    Solo l'agente principale. È lì che succede "ti ricordi quando…", e sono
    tool di sola lettura. A Dream non vanno: il suo prompt si è già dimostrato
    sensibile alla superficie che gli si aggiunge, e la cronologia ce l'ha in
    ingresso.
    """

    _scopes = {"core", "orchestrator"}

    def __init__(self, workspace: str | Path):
        self._root = Path(workspace)
        self._memory_dir = self._root / "memory"

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(workspace=ctx.workspace)

    @property
    def read_only(self) -> bool:
        return True


@tool_parameters(
    tool_parameters_schema(
        query=ArraySchema(StringSchema("A word to search for"), description=_QUERY_DESCRIPTION),
        ids=ArraySchema(
            StringSchema("An entry id from the list"),
            description="Ids to open in full, with every earlier wording.",
        ),
        page=IntegerSchema(description=_PAGE_DESCRIPTION, minimum=1),
    )
)
class MemoryRecallTool(_RecallTool):
    """Cerca o sfoglia l'archivio, e apre le voci che il modello ha riconosciuto."""

    @property
    def name(self) -> str:
        return "recall"

    @property
    def description(self) -> str:
        return (
            "Search long-term memory for facts that were removed from the active "
            "files and moved to the archive. Pass `query` with words in both Italian "
            "and English to search it; omit it to browse every archived fact, one "
            "line each, newest first, a page at a time. Then call it again with the "
            "ids you want in full. "
            "Use it before telling the user you do not remember something, and "
            "whenever a question is about the past — what was decided, what "
            "something used to be, why a thing was set up that way. "
            "A fact marked RETRACTED was never true; one marked as replaced has a "
            "newer wording, and a found line also names what its older wordings say that "
            "no live file says any more. "
            "This holds facts that were kept and later demoted; for details of a "
            "past conversation that Dream did not keep, use recall_history."
        )

    async def execute(
        self,
        ids: list[str] | None = None,
        query: list[str] | None = None,
        page: int | None = None,
        **kwargs: Any,
    ) -> str:
        # Una catena che l'utente ha tolto (``forgotten`` su una qualunque delle
        # sue versioni) non c'è per questo tool: né nell'elenco, né in una
        # ricerca, né aperta per id. È la stessa regola del richiamo per nome
        # (``agent/facts.py``), e per la stessa ragione: tolta vuol dire che non
        # torna.
        chains = [
            chain for chain in archive_chains(list_archived(self._memory_dir))
            if not any(v.forgotten for v in chain.versions)
        ]
        if not chains:
            return (
                "The memory archive is empty: no fact has been demoted yet. "
                "Nothing was lost — there is simply nothing here to recall."
            )
        if ids:
            return self._open(chains, ids)
        if query:
            return self._search(chains, query)
        return self._list(chains, _page_number(page))

    def _live_entries(self) -> dict[str, tuple[str, str]]:
        """Le voci vive dei due file a voci: id → (file, testo)."""
        out: dict[str, tuple[str, str]] = {}
        for rel in MEMORY_TARGETS.values():
            try:
                text = (self._root / rel).read_text(encoding="utf-8")
            except OSError:
                continue
            for entry in parse_entries(text):
                out[entry.id] = (rel, entry.text)
        return out

    def _open(self, chains: list[ArchiveChain], ids: list[str]) -> str:
        wanted = [str(i).strip() for i in ids if str(i).strip()]
        by_id = {e.id: chain for chain in chains for e in chain.versions}
        live = self._live_entries()
        parts: list[str] = []
        opened: set[int] = set()
        for i in wanted:
            chain = by_id.get(i)
            if chain is None or id(chain) in opened:
                continue
            opened.add(id(chain))
            block = [_render_entry(chain.latest)]
            current = live.get(chain.latest.superseded_by)
            if current is not None:
                block.append(f"Current wording, in {current[0]}: {current[1].lstrip('-* ').strip()}")
            if len(chain.versions) > 1:
                block.append("Earlier wordings, newest first:")
                block += [_render_entry(e) for e in chain.versions[1:]]
            parts.append("\n".join(block))
        missing = [i for i in wanted if i not in by_id]
        if missing:
            # Un id che non esiste si dice, non si ignora: silenziosamente
            # restituire "solo le altre" farebbe concludere al modello che quel
            # fatto non c'è, che è la bugia precisa da cui parte tutto questo.
            parts.append(
                f"No archived entry has id {', '.join(missing)}. "
                "Call recall with no arguments to see the current ids."
            )
        return "\n\n".join(parts)

    def _search(self, chains: list[ArchiveChain], query: list[str]) -> str:
        terms = query_terms(query)
        if not terms:
            return "The query has no word of three letters or more to search for."
        # Un documento per catena, con tutte le sue formulazioni: un fatto si
        # trova anche se la parola c'era solo in una versione vecchia.
        docs = ["\n".join(e.text for e in chain.versions) for chain in chains]
        ranked = search(docs, terms)
        if not ranked:
            return _NO_MATCH.format(terms=", ".join(terms))
        hits = [chains[i] for i, _, _ in ranked[:_SEARCH_MAX_RESULTS]]
        lost = self._lost_details(chains, hits)
        shown = [_index_line(chain) + lost.get(id(chain), "") for chain in hits]
        header = (
            f"{len(ranked)} of {len(chains)} archived facts match {', '.join(terms)}, "
            "best match first. Call recall again with the ids you want in full."
        )
        if len(ranked) > len(shown):
            header += f" Only the first {len(shown)} are listed."
        return header + "\n\n" + "\n".join(shown)

    def _lost_details(self, chains: list[ArchiveChain],
                      hits: list[ArchiveChain]) -> dict[int, str]:
        """Per ogni catena trovata, i nomi e i numeri che solo l'archivio ha ancora.

        La riga dell'indice mostra la formulazione più recente, e in una catena
        di riscritture sempre più corte la più recente è la più povera: «mesi da
        Oreste» nasconde il «a Cremona» di tre versioni prima. Qui si dice cosa
        le versioni vecchie nominano che nessun file vivo nomina più, così il
        dettaglio si vede senza aprire la voce. La misura è
        :func:`memory_archive.lost_details`; una misura che non riesce toglie
        solo l'aggiunta.
        """
        wanted = {id(chain) for chain in hits}
        try:
            live = "\n".join(text for _, text in self._live_entries().values())
            found = lost_details(
                chains, live, only={i for i, c in enumerate(chains) if id(c) in wanted},
            )
        except Exception:  # noqa: BLE001 — v. la docstring
            logger.opt(exception=True).warning("recall: could not compare with the live files")
            return {}
        out: dict[int, str] = {}
        for index, details in found.items():
            names = ", ".join(d.shown for d in details[:_LOST_NAMED])
            extra = len(details) - _LOST_NAMED
            more = f" and {extra} more" if extra > 0 else ""
            out[id(chains[index])] = f" — in no live file any more: {names}{more}"
        return out

    def _list(self, chains: list[ArchiveChain], page: int) -> str:
        pages = _pages([_index_line(c) for c in chains])
        page = min(page, len(pages))
        lines = pages[page - 1]
        header = (
            f"{len(chains)} facts have been moved out of the active memory files "
            "and kept here. Newest first. Call recall again with the ids you want "
            "in full, or with `query` to search."
        )
        if len(pages) > 1:
            # Mai troncare in silenzio: un elenco tagliato senza dirlo è
            # indistinguibile da un archivio più piccolo.
            header += f" Page {page} of {len(pages)}; pass `page` for the others."
            if page == 1:
                logger.info(
                    "Memory archive index spans {} pages over {} facts", len(pages), len(chains),
                )
        return header + "\n\n" + "\n".join(lines)


# ---------------------------------------------------------------------------
# Gli appunti sulla conversazione: history.jsonl
# ---------------------------------------------------------------------------
#
# Perché serve un secondo tool e non basta ``recall``. Sono due popolazioni
# diverse, e la differenza si misura sul telefono: l'archivio contiene **fatti
# retrocessi** dai file di identità (``source: USER.md``, ``demoted:`` nel
# frontmatter), cioè roba che Dream ha guardato, giudicato degna e poi spostata
# quando il file cresceva. ``history.jsonl`` sono gli appunti del consolidatore,
# una voce per ogni tratto di conversazione compattato: riassunti e non le parole
# dette, ma presi prima del giudizio di Dream.
#
# E il pezzo che nessuno legge è il **secondo**, non il primo. Le voci oltre il
# cursore di Dream finiscono già nel prompt di ogni turno
# (``read_recent_history_for_prompt``, tetto a 50 voci / 8.000 token); misurato
# il 29/08 erano 2 su 108. Le altre 106 stanno sotto il cursore: fuori dal
# prompt, e non nell'archivio, perché l'archivio non raccoglie righe di
# cronologia. Sono il verbale di ciò che è stato detto dopo che Dream ne ha
# tratto una sintesi — ed è lì che vive il dettaglio che la sintesi ha perso.
#
# **Cerca anche per parola, ma non solo.** Come ``recall``: con ``query`` cerca le
# parole che il modello passa fra le singole note — la nota che contiene la
# parola, non la prima della voce, che è quella che l'indice mostra — e senza
# ``query`` l'elenco torna intero, a pagine, perché una voce scritta in italiano
# resti riconoscibile a una domanda posta in inglese.

_HISTORY_ENTRY_MAX_CHARS = 12_000
_HISTORY_SNIPPET_CHARS = 110
# Una nota trovata si mostra intera fino a qui: le note sono righe del
# consolidatore, di solito sotto i 300 caratteri.
_HISTORY_NOTE_MAX_CHARS = 600


def _read_history(memory_dir: Path) -> list[dict[str, Any]]:
    """Legge la cronologia intera, dalla voce più recente alla più vecchia.

    Intera vuol dire ``history.jsonl`` più ``history-archive/*.jsonl``, dove
    ``MemoryStore.compact_history`` sposta quel che esce dal tetto: per chi
    chiede "ti ricordi?" sono la stessa cronologia, e un cursore archiviato
    che risponde "non esiste" sarebbe una bugia. Un cursore presente in tutti e
    due i posti (un crash fra l'archiviazione e la riscrittura) conta una volta.

    Lettore locale e non ``MemoryStore``: l'unico che quella classe espone è
    ``read_recent_history_for_prompt``, che è sagomato per il blocco del prompt
    (parte da un cursore, filtra per tipo di sessione, applica i suoi tetti).
    Qui serve tutto.

    Una riga illeggibile si salta invece di far fallire la lettura: un file
    append-only troncato a metà da uno spegnimento non deve nascondere le
    centoquattro righe sane che lo precedono.
    """
    memory_dir = Path(memory_dir)
    paths = sorted(history_archive_dir(memory_dir).glob("*.jsonl"))
    paths.append(memory_dir / "history.jsonl")
    by_cursor: dict[Any, dict[str, Any]] = {}
    marks: list[dict[str, Any]] = []
    for path in paths:
        if not path.exists():
            continue
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.warning("{} illeggibile: {}", path.name, exc)
            continue
        for rec in iter_jsonl(raw.splitlines()):
            if rec.get("content"):
                by_cursor[rec.get("cursor")] = rec
            elif rec.get("kind") in (RETRACT_KIND, RESTORE_KIND):
                marks.append(rec)
    # Le righe di un turno a cui l'utente è tornato prima («Torna a prima»): per
    # chi cerca nel registro non ci sono (``MemoryStore.retract_turn``).
    gone = retracted_turns(sorted(marks, key=_cursor_key))
    out = [rec for rec in by_cursor.values() if rec.get("turn") not in gone]
    out.sort(key=_cursor_key, reverse=True)
    return out


def _cursor_key(rec: dict[str, Any]) -> int:
    cursor = rec.get("cursor")
    return cursor if isinstance(cursor, int) else 0


def _history_index_line(rec: dict[str, Any]) -> str:
    """Una riga per voce: il cursore per riaprirla, e abbastanza per riconoscerla."""
    content = str(rec.get("content", "")).strip()
    notes = [n.strip() for n in content.splitlines() if n.strip()]
    head = notes[0] if notes else ""
    head = head.lstrip("- ").strip()
    head = clip(head, _HISTORY_SNIPPET_CHARS)
    # Il conteggio delle altre note non è decorazione: tre quarti delle voci ne
    # hanno più di una (74 su 108, misurate), quindi senza questo il modello
    # crederebbe che la voce sia solo la sua prima riga.
    extra = f" (+{len(notes) - 1})" if len(notes) > 1 else ""
    return f"[{rec.get('cursor', '?')}] {rec.get('timestamp', '')}{_diary_tag(rec)} {head}{extra}"


def _diary_tag(rec: dict[str, Any]) -> str:
    """Per una riga del diario: dove e di chi. Una nota del consolidatore non ha tag."""
    kind = rec.get("kind")
    if not kind:
        return ""
    where = f"notebook {rec['about']}" if rec.get("about") else "chat"
    who = {"said": "the user said", "inferred": "you noted"}.get(str(kind), str(kind))
    return f" ({where}, {who})"


# Le righe vere attorno a quella che una riga del diario indica: il giro di
# ReadAgent, dall'indice alla pagina, senza che il modello debba cercare il file.
_SOURCE_CONTEXT_LINES = 3


def _source_excerpt(root: Path, ref: Any) -> str:
    """Le righe del journal attorno a ``ref`` (``percorso:riga``), o ``""``.

    Solo dentro l'installazione: ``ref`` sta in un file che chiunque puo'
    riscrivere a mano, e non deve diventare un modo di leggere fuori.
    """
    if not isinstance(ref, str) or ":" not in ref:
        return ""
    rel, _, number = ref.rpartition(":")
    try:
        line_no = int(number)
        path = (root / rel).resolve()
        path.relative_to(root.resolve())
        lines = path.read_text(encoding="utf-8").splitlines()
    except (ValueError, OSError):
        return ""
    start = max(1, line_no - _SOURCE_CONTEXT_LINES)
    end = min(len(lines), line_no + _SOURCE_CONTEXT_LINES)
    body = "\n".join(lines[start - 1:end])
    return f"Source, {rel} lines {start}-{end}:\n{body}"


@tool_parameters(
    tool_parameters_schema(
        query=ArraySchema(StringSchema("A word to search for"), description=_QUERY_DESCRIPTION),
        cursors=ArraySchema(
            StringSchema("Cursor of an entry from the index, e.g. '120'"),
            description="Open these entries in full.",
        ),
        page=IntegerSchema(description=_PAGE_DESCRIPTION, minimum=1),
    )
)
class HistoryRecallTool(_RecallTool):
    """Elenca gli appunti della conversazione, e apre le voci che il modello ha riconosciuto."""

    @property
    def name(self) -> str:
        return "recall_history"

    @property
    def description(self) -> str:
        return (
            "Search the notes taken on the personal conversation: one entry per stretch "
            "that was compacted, written before Dream chose what to keep. They are "
            "summaries, not the exact words said. Pass `query` with words in both Italian "
            "and English to get the notes that contain them; omit it to browse the index, "
            "one line per entry, newest first, a page at a time. Then call it again with "
            "the cursors you want in full. Use it when recall came back with nothing and "
            "the question is about a detail rather than a fact: a number, a decision, what "
            "was tried before. recall holds facts that were kept and later demoted from the "
            "identity files; this holds the notes on everything, kept or not."
        )

    async def execute(
        self,
        cursors: list[str] | None = None,
        query: list[str] | None = None,
        page: int | None = None,
        **kwargs: Any,
    ) -> str:
        if (refusal := self._project_refusal()) is not None:
            return refusal
        entries = _read_history(self._memory_dir)
        if not entries:
            return (
                "The conversation log is empty: there is no history.jsonl yet, or it holds "
                "no entries. Nothing was lost — there is simply nothing here to read."
            )
        if cursors:
            return self._open(entries, cursors)
        if query:
            return self._search(entries, query)
        return self._list(entries, _page_number(page))

    def _project_refusal(self) -> str | None:
        """Dentro un progetto questo tool tace, e lo dice.

        Non è privacy — è lo stesso utente da entrambe le parti. È che una
        sessione di progetto **scrive dentro il progetto**: pagine di wiki,
        diario, file che restano e che a volte stanno in un repository pubblico.
        ``recall`` può viaggiare perché restituisce fatti che Dream ha filtrato e
        ritenuto durevoli; gli appunti non passano da quel filtro, e comprendono
        quello che è stato detto di sfuggita.

        È anche la direzione in cui il resto del codice si muove già: il ramo
        progetto di ``read_recent_history_for_prompt`` toglie questa coda dal
        prompt di un progetto, e la modifica al giardiniere del 23/08 le ha
        tolto la metà personale per la stessa forma di problema.

        Allargare dopo è una riga; restringere dopo è togliere qualcosa a cui ci
        si è abituati.
        """
        scoped = current_tool_workspace(self._root).project_path
        if scoped is None:
            return None
        try:
            same = Path(scoped).resolve() == self._root.resolve()
        except OSError:
            same = False
        if same:
            return None
        return (
            "recall_history only reads the personal conversation, and this turn is scoped to "
            "a project. Use recall for durable facts, or ask in the personal chat if the "
            "exact wording matters."
        )

    def _open(self, entries: list[dict[str, Any]], cursors: list[str]) -> str:
        wanted = [str(c).strip() for c in cursors if str(c).strip()]
        by_cursor = {str(e.get("cursor")): e for e in entries}
        parts: list[str] = []
        used = 0
        shown: list[str] = []
        for c in wanted:
            rec = by_cursor.get(c)
            if rec is None:
                continue
            block = (f"[{rec.get('cursor')}] {rec.get('timestamp', '')}{_diary_tag(rec)}\n"
                     f"{rec.get('content', '')}")
            if excerpt := _source_excerpt(self._root, rec.get("ref")):
                block += "\n\n" + excerpt
            if used + len(block) > _HISTORY_ENTRY_MAX_CHARS:
                parts.append(
                    f"(stopped at {len(shown)} of {len(wanted)} entries: the rest would not "
                    "fit in one answer — ask for fewer cursors)"
                )
                break
            parts.append(block)
            used += len(block)
            shown.append(c)
        missing = [c for c in wanted if c not in by_cursor]
        if missing:
            # Un cursore che non esiste si dice, non si ignora: restituire in
            # silenzio "solo le altre" fa concludere che quella voce non c'è.
            parts.append(
                f"No entry has cursor {', '.join(missing)}. "
                "Call recall_history with no arguments to see the current index."
            )
        return "\n\n".join(parts) if parts else "Nothing to show."

    def _search(self, entries: list[dict[str, Any]], query: list[str]) -> str:
        terms = query_terms(query)
        if not terms:
            return "The query has no word of three letters or more to search for."
        # Il documento è la nota, non la voce: una voce porta tre o quattro fatti
        # diversi, e chi cerca il veterinario vuole la riga del veterinario.
        notes: list[tuple[int, str]] = []
        for index, rec in enumerate(entries):
            for line in str(rec.get("content", "")).splitlines():
                if line.strip():
                    notes.append((index, line.strip()))
        ranked = search([text for _, text in notes], terms)
        if not ranked:
            return _NO_MATCH.format(terms=", ".join(terms))
        by_entry: dict[int, list[str]] = {}
        for i, _, _ in ranked:
            index, text = notes[i]
            by_entry.setdefault(index, []).append(text)
        blocks: list[str] = []
        used = 0
        for index, found in by_entry.items():  # nell'ordine della nota migliore
            rec = entries[index]
            block = f"[{rec.get('cursor', '?')}] {rec.get('timestamp', '')}\n" + "\n".join(
                n[:_HISTORY_NOTE_MAX_CHARS] for n in found
            )
            if blocks and used + len(block) > _INDEX_MAX_CHARS:
                break
            blocks.append(block)
            used += len(block)
        header = (
            f"{len(ranked)} notes in {len(by_entry)} of {len(entries)} turns match "
            f"{', '.join(terms)}, best match first; each turn shows only its matching notes. "
            "Call recall_history again with the cursors you want in full."
        )
        if len(blocks) < len(by_entry):
            header += f" Only the first {len(blocks)} turns fit here."
        return header + "\n\n" + "\n\n".join(blocks)

    def _list(self, entries: list[dict[str, Any]], page: int) -> str:
        pages = _pages([_history_index_line(rec) for rec in entries])
        page = min(page, len(pages))
        header = (
            f"The conversation log holds {len(entries)} turns, newest first. "
            "Each line is one turn: [cursor] timestamp, the first note, and how many more "
            "it carries. Call recall_history again with the cursors you want in full, or "
            "with `query` to search every note."
        )
        if len(pages) > 1:
            # Il taglio si dice: una pagina sola senza dirlo è indistinguibile da
            # una cronologia più corta.
            header += f" Page {page} of {len(pages)}; pass `page` for older turns."
        return header + "\n\n" + "\n".join(pages[page - 1])


# ---------------------------------------------------------------------------
# recall_chat: le parole esatte dette in chat
# ---------------------------------------------------------------------------
#
# Il terzo posto dove ricordare, dopo i fatti (``recall``) e gli appunti
# (``recall_history``): le parole della chat come la WebUI le ha mostrate,
# cercate nell'indice di ``webui.chat_index``. Serve per quel che un riassunto
# perde — un numero, un nome, un link, la frase precisa — e per quel che non è
# finito negli appunti. Come Hermes (``session_search``), il prompt dice di
# cercare qui prima di chiedere all'utente di ripetere.
#
# **Il recinto è quello di ``recall_history``**: dalla chat di un quaderno si
# vede solo quella chat, perché una sessione di progetto scrive nel progetto
# (pagine, diario, a volte un repository pubblico) e la chat personale non ci
# deve finire. Dalla chat personale si cerca in tutte: è lo stesso utente.

_CHAT_HITS = 40
_CHAT_TURN_MAX_CHARS = 12_000
_CHAT_USER_LINE_CHARS = 200
_CHAT_MESSAGE_MAX_CHARS = 2_000


def _chat_label(key: str) -> str:
    from jenny.session.keys import project_name, webui_chat_id

    name = project_name(webui_chat_id(key))
    return f"notebook {name}" if name else "personal chat"


def _chat_when(at: Any) -> str:
    from datetime import datetime

    if not isinstance(at, int) or isinstance(at, bool):
        return "date unknown"
    return datetime.fromtimestamp(at / 1000).strftime("%Y-%m-%d %H:%M")


def _chat_cursor(key: str, turn: int) -> str:
    return f"{turn}@{key}"


def _parse_chat_cursor(cursor: str) -> tuple[str, int] | None:
    turn, _, key = str(cursor).strip().partition("@")
    try:
        return key, int(turn)
    except ValueError:
        return None


@tool_parameters(
    tool_parameters_schema(
        query=ArraySchema(StringSchema("A word to search for"), description=_QUERY_DESCRIPTION),
        cursors=ArraySchema(
            StringSchema("Cursor of an exchange from a search, e.g. '412@websocket:default'"),
            description="Open these exchanges in full, with the one before and after.",
        ),
    )
)
class ChatRecallTool(_RecallTool):
    """Cerca le parole dette in chat, e apre gli scambi che il modello ha riconosciuto."""

    @property
    def name(self) -> str:
        return "recall_chat"

    @property
    def description(self) -> str:
        return (
            "Search the exact words of past chats with the user: what they wrote and what you "
            "answered, as the chat showed them, back to the first conversation. Pass `query` "
            "with words in both Italian and English (each word also matches longer words that "
            "start with it); you get the matching exchanges, best first, each with its date, "
            "its chat and a cursor. Call it again with `cursors` to read those exchanges in "
            "full. It comes last: first recall (facts), then recall_history (the notes on past "
            "conversations, where most details are, names and numbers included); use this one "
            "when those two found nothing, or for the exact wording, and before asking the user "
            "to repeat something they take for granted. In a notebook's chat it searches only "
            "that notebook's chat."
        )

    async def execute(
        self,
        query: list[str] | None = None,
        cursors: list[str] | None = None,
        **kwargs: Any,
    ) -> str:
        import asyncio

        keys = self._keys()
        if cursors:
            return await asyncio.to_thread(self._open, cursors, keys)
        if query:
            return await asyncio.to_thread(self._search, query, keys)
        return "Pass `query` with the words to look for, or `cursors` from a search to open."

    def _keys(self) -> list[str] | None:
        """Le chat che questo turno può leggere: ``None`` vuol dire tutte."""
        from jenny.session.keys import project_session_key, webui_transcript_key

        scoped = current_tool_workspace(self._root).project_path
        if scoped is None:
            return None
        try:
            same = Path(scoped).resolve() == self._root.resolve()
        except OSError:
            same = False
        if same:
            return None
        return [webui_transcript_key(project_session_key(Path(scoped).name))]

    def _search(self, query: list[str], keys: list[str] | None) -> str:
        from jenny.webui import chat_index

        terms = query_terms(query)
        if not terms:
            return "The query has no word of three letters or more to search for."
        total, hits = chat_index.search(self._root, terms, keys=keys, limit=_CHAT_HITS)
        if not hits:
            return _NO_MATCH.format(terms=", ".join(terms)).replace(
                "or browse the list without a query", "or try recall_history for the notes")
        by_turn: dict[tuple[str, int], list[Any]] = {}
        for hit in hits:
            by_turn.setdefault((hit.key, hit.turn), []).append(hit)
        asked: dict[tuple[str, int], str] = {}
        for key in {k for k, _t in by_turn}:
            turns = [t for k, t in by_turn if k == key]
            for text in chat_index.turn_texts(self._root, key, turns):
                if text.role == chat_index.USER:
                    asked.setdefault((key, text.turn), text.text)
        blocks: list[str] = []
        used = 0
        for (key, turn), found in by_turn.items():
            lines = [f"[{_chat_cursor(key, turn)}] {_chat_when(found[0].at)}, {_chat_label(key)}"]
            if (key, turn) in asked and not any(h.role == chat_index.USER for h in found):
                lines.append(f"  user: {clip(asked[(key, turn)], _CHAT_USER_LINE_CHARS)}")
            for hit in found:
                who = "user" if hit.role == chat_index.USER else "you"
                lines.append(f"  {who}: {hit.snippet}")
            block = "\n".join(lines)
            if blocks and used + len(block) > _INDEX_MAX_CHARS:
                break
            blocks.append(block)
            used += len(block)
        header = (
            f"{total} messages match {', '.join(terms)}; the best {len(hits)} are in "
            f"{len(by_turn)} exchanges, best first, matching words in [brackets]. Call "
            "recall_chat again with the cursors you want in full."
        )
        if len(blocks) < len(by_turn):
            header += f" Only the first {len(blocks)} exchanges fit here."
        return header + "\n\n" + "\n\n".join(blocks)

    def _open(self, cursors: list[str], keys: list[str] | None) -> str:
        from jenny.webui import chat_index

        parts: list[str] = []
        used = 0
        bad: list[str] = []
        for raw in cursors:
            parsed = _parse_chat_cursor(raw)
            if parsed is None or (keys is not None and parsed[0] not in keys):
                bad.append(str(raw))
                continue
            key, turn = parsed
            texts = chat_index.turn_texts(self._root, key, [turn - 1, turn, turn + 1])
            if not any(t.turn == turn for t in texts):
                bad.append(str(raw))
                continue
            lines = [f"[{_chat_cursor(key, turn)}] {_chat_label(key)}, with the exchange "
                     "before and after:"]
            for text in texts:
                who = "user" if text.role == chat_index.USER else "you"
                mark = " <<" if text.turn == turn else ""
                lines.append(f"{_chat_when(text.at)} {who}{mark}: "
                             f"{clip(text.text, _CHAT_MESSAGE_MAX_CHARS)}")
            block = "\n".join(lines)
            if parts and used + len(block) > _CHAT_TURN_MAX_CHARS:
                parts.append("(stopped here: the rest would not fit in one answer — ask for "
                             "fewer cursors)")
                break
            parts.append(block)
            used += len(block)
        if bad:
            # Un cursore che non c'è si dice: tacerlo fa concludere che lo scambio non esiste.
            parts.append(f"No exchange to open for {', '.join(bad)}: use the cursors a search "
                         "of this chat returned.")
        return "\n\n".join(parts)


TOOLS = [MemoryRecallTool, HistoryRecallTool, ChatRecallTool]
