"""Memory system: pure file I/O store and lightweight Consolidator."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterable, Mapping
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from loguru import logger

from jenny.agent.memory_archive import archive_dir, history_archive_dir
from jenny.session.keys import (
    is_personal_session_key,
    is_project_session_key,
    session_kind,
)
from jenny.utils.helpers import (
    CHARS_PER_TOKEN,
    ensure_dir,
    strip_think,
    truncate_text,
)
from jenny.utils.path import append_lines_durable, atomic_write, iter_jsonl

# L'anno e il mese in testa a un ``timestamp`` di ``history.jsonl``.
_MONTH = re.compile(r"\d{4}-\d{2}")

# Chiave nei metadata di sessione: il cursore sotto il quale il diario non entra
# più nel prompt *di quella sessione*.
#
# Esiste perché ``/new`` non azzerava quel che il modello vede. Il comando
# archivia la conversazione scartata in ``history.jsonl``
# (``Consolidator.archive``), e il blocco ``# Recent History`` reinietta ogni
# voce dall'ultimo cursore di Dream: il primo turno della sessione "nuova"
# portava quindi il riassunto di quella appena buttata, più quelli di ogni
# auto-compattazione precedente, finché Dream non passava. Con centinaia di file
# letti prima del reset è esattamente il «continua a citare le note» della issue
# #11 — e la stessa ragione per cui una regola di stile nuova non attaccava: il
# modello aveva sotto gli occhi il riassunto delle proprie risposte vecchie.
#
# **Il cursore di Dream non si tocca**, e questa chiave esiste proprio per non
# toccarlo: spostarlo avrebbe fatto saltare a Dream quelle voci, cioè avrebbe
# pagato la pulizia del prompt con un buco nella memoria di lungo periodo. Qui si
# alza solo il pavimento di *lettura per il prompt*; ``read_unprocessed_history``
# e Dream continuano a vedere tutto.
HISTORY_FLOOR_METADATA_KEY = "_history_floor"


# Il blocco "già registrato" che la fase 4 del piano aggiunge al prompt del
# Consolidator. Tre numeri, e nessuno è arbitrario:
#
# ``_KNOWN_FACTS_MAX_TOKENS`` è **misurato, non stimato**. Era 1.200, scelto
# sommando i tetti dei due file caldi; sul Titan 2 il blocco reale è uscito a
# 5.239 caratteri contro i 4.800 concessi, perché quel conto dimenticava le
# istruzioni in testa e la coda in attesa. 1.600 li copre con margine, e resta
# comunque irrilevante contro la finestra da cui viene sottratto (v.
# ``Consolidator._truncate_to_token_budget``). Il taglio non è lì per il costo:
# è lì per il giorno in cui i tetti dei file si alzano senza che nessuno guardi
# qui.
#
# ``_KNOWN_FACTS_PENDING_ENTRIES`` limita quante voci di history si leggono, e
# ``_KNOWN_FACTS_PENDING_SHARE`` quanto blocco possono occupare. Servono i due
# insieme e per ragioni opposte: la coda è la fonte dominante del difetto — una
# conversazione lunga viene consolidata più volte prima che Dream giri una sola
# — quindi le va garantito uno spazio; ma è anche l'unica delle due sorgenti
# senza un tetto proprio, e un Dream fermo da giorni (cioè esattamente il
# guasto per cui esiste questo piano) le farebbe altrimenti prendere il blocco
# intero, cancellando i file e facendo riestrarre tutto USER.md. La quota è un
# pavimento per la coda, non un soffitto per il resto: ciò che non spende torna
# ai file.
_KNOWN_FACTS_MAX_TOKENS = 1600
_KNOWN_FACTS_PENDING_ENTRIES = 20
_KNOWN_FACTS_PENDING_SHARE = 0.4

# Oltre quante voci in ``memory/archive/`` la crescita della cartella va detta.
#
# L'archivio **non ha ritenzione**, di proposito e documentato: il testo costa
# poco e il punto della fase 2 è che niente sia più irrecuperabile
# (``agent/memory_archive.py``). Ma ``entry_id`` è un hash del contenuto, quindi
# ogni riformulazione dello stesso fatto deposita un file nuovo: la crescita
# segue il churn del review pass, non le rimozioni vere, e nessuno se ne
# accorgerebbe.
#
# 300 non è il punto in cui la cartella diventa pesante — contare 300 dirent costa
# frazioni di millisecondo. È il primo conteggio a cui **l'archivio non sta più in
# una chiamata di ``recall``**: quel tool rende l'indice entro 24.000 caratteri a
# ~90 per voce (v. ``tools/memory_recall.py``), cioè intorno alle 265, e da lì in
# poi il modello non vede più l'archivio intero in una volta — che è la soglia
# oltre la quale il piano prevede un passaggio di selezione sull'indice (fase 7.2).
# Con 41 voci sul device il margine resta di oltre 7 volte.
#
# Il segnale sta **anche qui** e non solo là: ``MemoryRecallTool._list`` logga
# quando *il modello cerca*, cosa che può non succedere per settimane, mentre
# questo passa a ogni system prompt — è l'unico dei due che si accorge da sé.
_ARCHIVE_NOTABLE_ENTRIES = 300

# I mark che il Consolidator scrive davanti a ogni fatto. Elencati qui e non
# dedotti da una regex generica perché questa lista è anche il filtro che tiene
# fuori dal blocco i raw-dump: quando la chiamata LLM fallisce, in history
# finisce una conversazione intera sotto ``[RAW]``, e reiniettarla nel prompt
# della consolidation successiva sarebbe rimettere in circolo esattamente ciò
# che la consolidation esiste per togliere.
_FACT_LINE = re.compile(
    r"^[-*][ \t]+\[(permanent|durable|ephemeral|correction|skip)\][ \t]*(\S.*)$"
)


def _entries_cost(entries: list[str]) -> int:
    return sum(len(entry) + 1 for entry in entries)


def _pack_entries(entries: list[str], budget_chars: int | None) -> tuple[list[str], int]:
    """Le voci che entrano nel budget, intere, e quante ne restano fuori.

    Il taglio a carattere di ``truncate_text_to_tokens`` qui non va bene: mezza
    voce in un elenco di fatti già registrati si legge come un fatto diverso, e
    il modello confronterebbe con qualcosa che nessuno ha mai scritto.
    """
    if budget_chars is None:
        return list(entries), 0
    kept: list[str] = []
    used = 0
    for entry in entries:
        cost = len(entry) + 1
        if used + cost > budget_chars:
            break
        kept.append(entry)
        used += cost
    return kept, len(entries) - len(kept)


# I due segni con cui «Torna a prima» ritira e rimette le righe di un turno
# (``MemoryStore.retract_turn``). Stanno nel campo ``kind`` di una riga vuota.
RETRACT_KIND = "retract"
RESTORE_KIND = "restore"
_TURN_MARKS = (RETRACT_KIND, RESTORE_KIND)


def retracted_turns(entries: Iterable[Mapping[str, Any]]) -> set[str]:
    """I turni le cui righe sono ritirate, letti nell'ordine in cui stanno su disco."""
    gone: set[str] = set()
    for entry in entries:
        turn = entry.get("turn")
        if not isinstance(turn, str):
            continue
        if entry.get("kind") == RETRACT_KIND:
            gone.add(turn)
        elif entry.get("kind") == RESTORE_KIND:
            gone.discard(turn)
    return gone


def iter_fact_lines(text: str) -> list[tuple[str, str]]:
    """I fatti annotati dentro una voce di history, come ``(mark, fact)``.

    Serve a due chiamanti con lo stesso bisogno da lati opposti: il blocco
    "già registrato" li legge per dire cosa è in attesa, e la misura della
    fase 4 li conta per dire quanti ne sono usciti da un run.
    """
    found: list[tuple[str, str]] = []
    for line in (text or "").splitlines():
        match = _FACT_LINE.match(line.strip())
        if match:
            found.append((match.group(1), match.group(2).strip()))
    return found


if TYPE_CHECKING:
    pass


# ---------------------------------------------------------------------------
# MemoryStore — pure file I/O layer
# ---------------------------------------------------------------------------

class MemoryStore:
    """Pure file I/O for memory files: MEMORY.md, history.jsonl, SOUL.md, USER.md."""

    _DEFAULT_MAX_HISTORY = 1000

    def __init__(self, workspace: Path, max_history_entries: int = _DEFAULT_MAX_HISTORY):
        self.workspace = workspace
        self.max_history_entries = max_history_entries
        self.memory_dir = ensure_dir(workspace / "memory")
        self.memory_file = self.memory_dir / "MEMORY.md"
        self.history_file = self.memory_dir / "history.jsonl"
        self.soul_file = workspace / "SOUL.md"
        self.user_file = workspace / "USER.md"
        self._cursor_file = self.memory_dir / ".cursor"
        self._dream_cursor_file = self.memory_dir / ".dream_cursor"
        self._corruption_logged = False  # rate-limit non-int cursor warning
        self._malformed_entry_logged = False  # rate-limit bad history shape warning
        self._oversize_logged = False  # rate-limit oversized-entry warning
        self._archive_size_logged = False  # rate-limit archive-growth notice
        self._append_lock = threading.Lock()  # serialize cursor allocation + append

    # -- generic helpers -----------------------------------------------------

    @staticmethod
    def read_file(path: Path) -> str:
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    # -- MEMORY.md (long-term facts) -----------------------------------------

    def read_memory(self) -> str:
        return self.read_file(self.memory_file)

    # -- context injection (used by context.py) ------------------------------

    def get_memory_context(self) -> str:
        long_term = self.read_memory()
        return f"## Long-term Memory\n{long_term}" if long_term else ""

    def get_memory_pointer_context(self) -> str:
        """Una riga per dire che ``MEMORY.md`` esiste, a chi non lo riceve intero.

        Una conversazione di progetto non riceve piu' il blocco ``Long-term
        Memory`` (il cancello sta in ``ContextBuilder.build_system_prompt``):
        quel file e' l'inventario di *dove altro si lavora*, e misurando le sue
        voci una per una ognuna serve a **un** progetto solo — cioe' appartiene a
        quel progetto, non a tutti.

        Ma toglierlo e basta lo renderebbe irraggiungibile in pratica, ed e'
        esattamente il difetto che :meth:`get_archive_context` esiste per non
        fare: un file che il modello non sa esistere non viene mai aperto, quindi
        dal suo punto di vista non e' "non iniettato", e' cancellato. E ``recall``
        non copre il buco — legge ``memory/archive/``, cioe' il tier *freddo*, i
        fatti che Dream ha **tolto** da ``MEMORY.md``, non il file vivo.

        Da cui questa riga: il percorso, e il tool con cui si apre. Piatta nella
        dimensione del file, come quella dell'archivio, e assente quando il file
        e' vuoto.

        **E dice che non e' materiale di progetto**, per la stessa ragione per cui
        quella dell'archivio dice che li' non si scrive. Senza, il percorso
        nominato davanti alla regola di cattura di ``agent/project.md`` («what the
        user tells you is material») e' un invito a promuovere la vita personale
        dentro la wiki di un progetto: riaprirebbe dal lato della **scrittura** il
        confine che il cancello chiude dal lato della lettura.

        **Al giardiniere non va, e non e' una svista.** I suoi quattro tool di
        lettura hanno ``allowed_dir = wikis/<nome>``
        (``GardenerStore.build_tools``, sotto il commento «Lettura: dentro il
        progetto»), quindi quel percorso la sua cassetta lo rifiuta comunque:
        indicargli un file che non puo' aprire e' peggio dell'assenza. E il suo
        template non nomina ``MEMORY.md`` in nessun punto, quindi togliergli il
        blocco non lascia scoperta nessuna promessa.
        """
        if not self.read_memory().strip():
            return ""
        return (
            "## Long-term Memory\n"
            "The user's long-term memory is in `memory/MEMORY.md`, outside this project, "
            "and is not shown here: it is the inventory of where else they work, and each "
            "fact in it belongs to one project rather than to all of them. Open it with "
            "`read_file` when a question actually turns on something outside this project. "
            "What you read there is background, not this project's material — do not "
            "journal it and do not promote it into a page."
        )

    def get_archive_context(self) -> str:
        """Una riga sola per dire che il tier freddo esiste, o stringa vuota.

        Serve per la stessa ragione dell'elenco delle wiki: **un indice che
        nessuno sa esistere non viene mai aperto**. Un archivio invisibile al
        modello è indistinguibile, dal suo punto di vista, da una cancellazione —
        e allora tanto varrebbe cancellare.

        Tre vincoli, e sono ciò che tiene la riga onesta:

        - **È piatta nella dimensione dell'archivio.** Un abstract per voce
          spenderebbe il budget caldo che questa fase esiste per proteggere. Qui
          c'è un numero, e cresce di zero token quando l'archivio raddoppia.
        - **Sparisce quando l'archivio è vuoto**, così un'installazione nuova non
          paga niente per una cartella che non esiste ancora.
        - **Dice esplicitamente che lì non si scrive.** Il percorso, nominato in un
          prompt che riceve anche Dream, sarebbe altrimenti un invito: la sua
          allowlist non lo comprende, e per lui una scrittura rifiutata non è un
          tentativo a vuoto ma un run intero che non commette niente. La
          degradazione la fa il runtime (v. ``tools/memory_entries.py``), e questa
          riga lo dichiara invece di lasciarlo indovinare.

        **Il conteggio si rifà a ogni build di system prompt, e non è in cache.**
        Non per distrazione: la cartella è fatta di file piccoli e contare le
        dirent costa ~44 µs a 41 voci e ~2,7 ms a 5.000, contro un turno che ne
        spende secondi dal provider. Una cache validata sull'mtime della
        directory risparmierebbe una ``scandir`` pagando uno ``stat``, cioè
        niente, e comprerebbe in cambio una finestra di staleness il cui modo di
        sbagliare è esattamente quello che questa riga esiste per impedire: un
        conteggio stantio a 0 fa **sparire il blocco**, e un modello che non vede
        l'archivio torna a trattare una degradazione come una cancellazione.
        Quando questa cartella diventerà davvero costosa la risposta è la
        ritenzione o un indice (fase 7.2 del piano), non una cache — e
        :data:`_ARCHIVE_NOTABLE_ENTRIES` è il campanello che dice quando.
        """
        directory = archive_dir(self.memory_dir)
        try:
            count = sum(1 for _ in directory.glob("*.md"))
        except OSError:
            return ""
        if not count:
            return ""
        if count >= _ARCHIVE_NOTABLE_ENTRIES and not self._archive_size_logged:
            # Una volta per processo, come gli altri avvisi rate-limitati di
            # questa classe: qui si passa a ogni turno, e un avviso per turno è
            # rumore che si impara a ignorare. Su un telefono il gateway
            # riparte spesso, quindi "una volta per processo" resta una riga che
            # si rivede.
            self._archive_size_logged = True
            logger.info(
                "Memory archive holds {} entries (>= {}): past the point where the "
                "recall index can list them all in one call, so retention or an "
                "index pass over the archive starts to earn its place "
                "(plan phase 7.2). Nothing is lost meanwhile — the directory has "
                "no retention by design",
                count, _ARCHIVE_NOTABLE_ENTRIES,
            )
        return (
            "## Archive\n"
            f"Facts removed from long-term memory are moved to `memory/archive/` "
            f"({count} so far), never deleted — one file each, the fact itself as the body. "
            "The runtime files them there; you never write to that directory. "
            "Use the `recall` tool to read it — not `grep`, which matches on "
            "substrings and so cannot find an Italian fact from an English "
            "question, and skips large files without saying so."
        )

    def get_known_facts_context(
        self,
        *,
        max_tokens: int = _KNOWN_FACTS_MAX_TOKENS,
        pending_entries: int = _KNOWN_FACTS_PENDING_ENTRIES,
        session_key: str | None = None,
    ) -> str:
        """Ciò che la memoria già registra, per il prompt del Consolidator.

        Il difetto che questo blocco chiude (``D5``) è che il Consolidator
        estrae alla cieca: non vede cosa è già stato consolidato, quindi
        riestrae gli stessi fatti a ogni passaggio. Il costo non è teorico — è
        un turno LLM, rumore in ``history.jsonl``, e un batch di soli duplicati
        che a valle si legge come "Dream non ha consolidato niente", che è
        falso e che è la ragione per cui a un certo punto è servita una soglia
        di pressione per indovinarlo.

        ``session_key`` è la sessione del consolidamento per cui il blocco viene
        costruito, e serve solo a filtrare la coda con la stessa regola del
        prompt di turno (:meth:`read_recent_history_for_prompt`): la propria
        coda più quella della conversazione personale, non quella di terzi.
        Omesso, non filtra niente.

        **Per una sessione di progetto il blocco non esiste**, e la ragione non è
        il costo in token. La coda era già filtrata (quella funzione risponde
        lista vuota a un progetto), ma i due file caldi si leggevano comunque:
        il profilo personale finiva nel prompt di consolidamento di un progetto
        insieme all'istruzione che chiede di estrarre un ``[correction]`` verso
        quei fatti. Quel ``[correction]`` non ha dove andare — il riassunto di un
        progetto arriva a ``_last_summary`` nei metadati della sessione e
        ``append_history`` non lo scrive (v. la sua docstring), quindi Dream non
        lo vede mai — cioè una correzione alla memoria di lungo periodo estratta
        qui è una correzione **persa**. Un blocco che invita a produrre qualcosa
        che il percorso poi butta è peggio di un blocco assente.

        L'assenza è anche già prevista dal template: ``consolidator_archive.md``
        dice "if this prompt shows you that memory, use what it shows; if it does
        not, extract the fact and let Dream deduplicate". Niente da riscrivere là.

        **Due sorgenti, e la seconda è quella che conta.** I file caldi dicono
        cosa Dream ha già archiviato; la coda di history oltre il cursore di
        Dream dice cosa è già stato estratto e sta aspettando. Con i soli file,
        una conversazione lunga — consolidata tre volte prima che Dream giri
        una — resterebbe duplicata esattamente come prima, perché al momento
        della seconda estrazione nei file non c'è ancora niente.

        **Quindi la coda si serve per prima, con una quota sua.** Misurato sul
        Titan 2 il 2026-08-19: il blocco stava a 5.239 caratteri contro un
        tetto di 4.800, e il troncamento tagliava proprio le voci in attesa,
        che stavano in fondo — la sorgente dominante nella posizione che si
        perde per prima. Le due quote non sono simmetriche e non devono
        esserlo: se il tetto lo prendesse tutto la coda, un Dream fermo da
        giorni — cioè esattamente il guasto per cui esiste questo piano —
        cancellerebbe i file dal blocco e farebbe riestrarre tutto USER.md.

        **Solo voci intere.** Un fatto tagliato a metà in un elenco che dice
        "questi sono già registrati" è peggio di un fatto assente: si legge
        come un fatto *diverso*, e il confronto che il blocco esiste per
        permettere diventa un confronto con qualcosa che nessuno ha mai
        scritto. Ciò che non entra viene contato in chiaro, così il modello sa
        di leggere un elenco parziale invece di dedurlo.

        **Le istruzioni stanno prima dell'elenco**, e non è impaginazione: ciò
        che si perde per primo dev'essere un fatto in meno da confrontare, mai
        la regola su come confrontarli.

        Stringa vuota quando non c'è niente da mostrare, per la stessa ragione
        di :meth:`get_archive_context`: un'installazione nuova non paga token
        per dichiarare che la memoria è vuota.
        """
        from jenny.agent.tools.memory_entries import entry_id, parse_entries

        # Il gate sta **prima** delle due letture, non dentro il filtro della
        # coda: la coda era già chiusa, i file caldi no, ed è da lì che passava
        # il profilo personale. La chiave ce l'abbiamo in mano.
        if session_key and is_project_session_key(session_key):
            return ""

        seen: set[str] = set()

        pending_facts: list[str] = []
        # Stessa regola di visibilità del prompt di turno, e volutamente la
        # stessa funzione: questo blocco finisce nel prompt di un consolidamento,
        # che appartiene a una sessione precisa. Senza ``session_key`` (chiamate
        # dirette, test) non filtra niente, come prima.
        pending = self.read_recent_history_for_prompt(
            self.get_last_dream_cursor(), session_key=session_key,
        )
        for record in pending[-pending_entries:] if pending_entries > 0 else []:
            for mark, fact in iter_fact_lines(record.get("content", "")):
                # ``[skip]`` non è un fatto registrato: è un fatto che il
                # Consolidator ha già giudicato non degno. Mostrarlo qui
                # direbbe "questo è in memoria", che è il contrario del vero.
                if mark == "skip":
                    continue
                bullet = f"- {fact}"
                fid = entry_id(bullet)
                if fid not in seen:
                    seen.add(fid)
                    pending_facts.append(bullet)

        file_facts: list[str] = []
        for text in (self.read_file(self.user_file), self.read_memory()):
            for entry in parse_entries(text):
                if entry.id not in seen:
                    seen.add(entry.id)
                    file_facts.append(entry.text.strip())

        if not pending_facts and not file_facts:
            return ""

        head = "\n".join([
            "## Already recorded",
            "",
            "These facts are already in long-term memory, or are already extracted and "
            "waiting to be filed. Do not extract them again: a chunk of duplicates costs "
            "a full consolidation turn and is discarded downstream.",
            "",
            "Match on substance, not on wording. Two things are still worth extracting, "
            "and they are why this is a list rather than a blanket \"skip what you have "
            "seen before\":",
            "",
            # Numerate, non puntate: sotto, ogni riga che comincia con un
            # trattino è un fatto registrato, e due istruzioni travestite da
            # voci dell'elenco sarebbero due fatti che la memoria non contiene.
            "1. A fact that **changes or contradicts** one of these. Mark it [correction] "
            "and say what changed — a memory that cannot be updated is worse than one "
            "that repeats itself.",
            "2. A fact that **adds** to one of these: a detail, a limit, a case where it "
            "does not hold. That is new information about a known subject, not a repeat.",
            "",
        ])

        budget = (max_tokens * CHARS_PER_TOKEN - len(head)) if max_tokens > 0 else None
        if budget is not None and budget <= 0:
            return head.rstrip() + "\n"

        pending_budget = None if budget is None else int(budget * _KNOWN_FACTS_PENDING_SHARE)
        kept_pending, dropped = _pack_entries(pending_facts, pending_budget)
        # Ciò che la coda non ha speso torna ai file: la quota è un pavimento
        # per la coda, non un soffitto per il resto.
        file_budget = None if budget is None else budget - _entries_cost(kept_pending)
        kept_files, dropped_files = _pack_entries(file_facts, file_budget)
        dropped += dropped_files

        lines = [head, *kept_pending, *kept_files]
        if dropped:
            # Riga piatta e senza trattino: sopra, un trattino significa "fatto
            # registrato", e questa non lo è.
            lines.append(f"\n({dropped} further recorded facts are not listed here.)")
        return "\n".join(lines)

    # -- history.jsonl — append-only, JSONL format ---------------------------

    def append_history(
        self,
        entry: str,
        *,
        max_chars: int | None = None,
        session_key: str | None = None,
        prompt_visible: bool = True,
        kind: str | None = None,
        about: str | None = None,
        ref: str | None = None,
        untrusted: bool = False,
        page: str | None = None,
        turn: str | None = None,
    ) -> int:
        """Append *entry* to history.jsonl and return its auto-incrementing cursor.

        Entries are passed through `strip_think` to drop template-level leaks
        (e.g. unclosed `<think` prefixes, `<channel|>` markers) before being
        persisted. If the cleaned content is empty but the raw entry wasn't,
        the record is persisted with an empty string rather than falling back
        to the raw leak — otherwise `strip_think`'s guarantees would be
        undone by history replay / consolidation downstream.

        A defensive cap (*max_chars*, default ``_HISTORY_ENTRY_HARD_CAP``) is
        applied as a final safety net: individual callers should cap their own
        content more tightly; this default only exists to catch unintentional
        large writes (e.g. an LLM echoing its input back as a "summary").

        **Una sessione di progetto scrive qui, con la propria chiave** (dall'08/09/2026).
        Fino a quel giorno questo metodo
        rifiutava una chiave ``project:`` e ritornava ``0``, e l'isolamento di un
        progetto era un'*assenza*. Adesso e' **una chiave piu' una destinazione**,
        ed e' un confine piu' stretto e non piu' largo: la chiave tiene la voce
        fuori dal blocco di storia di ogni prompt
        (:meth:`read_recent_history_for_prompt`), e a valle Dream puo' scriverne
        solo in ``USER.md`` (:meth:`build_dream_tools`). **Non** la tiene fuori da
        ``recall_history`` (``tools/memory_recall.py``): dalla chat personale quel
        tool elenca e apre ogni voce del file, qualunque sia la chiave, quindi
        anche i diari dei quaderni (progetti).

        Il cancello e' caduto perche' guardava l'asse sbagliato. La regola del
        confine fra progetti e' «chi sei viaggia, dove altro lavori no» (v.
        ``docs/internals/security-model.md``): e' una regola sulla **categoria del fatto**, e questo era un
        cancello sull'**origine della sessione**. Nel verso in uscita le due
        coincidono, perche' esce solo l'identita'; in entrata no — un fatto
        identitario detto dentro un progetto e' identita', cioe' esattamente la
        classe autorizzata a viaggiare, e veniva fermato lo stesso. Misurato sul
        Titan 2: 39 righe su 72 dei journal di progetto erano fatti sulla persona,
        e 18 su 23 campionati non stavano in nessun file di memoria.

        **Quel che non e' cambiato**: ci passano sempre entrambi gli scrittori —
        il riassunto di ``Consolidator.archive`` e il dump di ``raw_archive``
        quando la chiamata LLM fallisce — e continua a essere un imbuto solo. E
        per una sessione **interna** la scrittura resta voluta, perche' un job
        cron rilegge le proprie voci per ricordarsi dei run passati.

        **E resta l'asimmetria grande** (T7.8): il diario esce ovunque, e di
        proposito. ``SOUL.md``, ``USER.md`` e ``MEMORY.md`` li compone
        ``ContextBuilder`` dalla radice dell'installazione per **ogni** tipo di
        sessione, e ``MemoryRecallTool`` prende l'archivio di quella radice alla
        costruzione ignorando lo scope del workspace. Quel che si chiude sulla
        sessione e' l'inventario fra progetti, non l'identita'.

        ``prompt_visible=False`` scrive la voce **per Dream e non per i prompt**:
        :meth:`read_recent_history_for_prompt` la salta. Serve a ``/new``, che
        archivia qui la conversazione che l'utente ha appena buttato — senza il
        flag quel riassunto tornava nel blocco ``# Recent History`` del turno
        successivo, cioe' il reset restituiva al modello quel che aveva appena
        smesso di ricordare. Il flag e' sulla *voce* e non un cursore da
        aggiornare dopo, perche' l'archiviazione gira in background: qualunque
        seconda scrittura arriverebbe a sessione ormai ricaricata, e salvare
        l'oggetto vecchio vorrebbe dire riscrivere sopra i messaggi del turno
        intanto arrivato. Il flag tocca solo quel blocco: Dream continua a
        vederla, e ``recall_history`` la elenca e la apre dalla chat personale
        come ogni altra voce.

        **Le righe del diario** (dal 12/10/2026): ``kind`` dice che la voce e' una
        riga breve e chi ne e' l'autore (``said``/``inferred`` come nel journal
        dei quaderni), ``about`` di quale quaderno parla, ``ref`` dove sta la
        fonte, ``untrusted`` che e' nata con un risultato non fidato in vista.
        Senza ``kind`` la voce e' una nota del consolidatore, come tutte quelle
        gia' su disco. Come ``prompt_visible``, ogni chiave si scrive solo quando
        dice qualcosa.

        **Le note** (``tools/note.py``, dal 26/11/2026) aggiungono ``page`` — la
        pagina in fondo a cui la riga e' stata scritta, relativa al quaderno — e
        ``turn``, il turno che l'ha scritta: «Torna a prima» di quel turno ritira
        anche la riga, e chi riscrive le pagine alla chiusura sa dove andava.
        """
        limit = max_chars if max_chars is not None else _HISTORY_ENTRY_HARD_CAP
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        raw = entry.rstrip()
        if len(raw) > limit:
            if not self._oversize_logged:
                self._oversize_logged = True
                logger.warning(
                    "history entry exceeds {} chars ({}); truncating. "
                    "Usually means a caller forgot its own cap; "
                    "further occurrences suppressed.",
                    limit, len(raw),
                )
            raw = truncate_text(raw, limit)
        content = strip_think(raw)
        # Cursor allocation and the append must be atomic: concurrent writers
        # could otherwise read the same current cursor and emit duplicates.
        with self._append_lock:
            cursor = self._next_cursor()
            if raw and not content:
                logger.debug(
                    "history entry {} stripped to empty (likely template leak); "
                    "persisting empty content to avoid re-polluting context",
                    cursor,
                )
            record: dict[str, Any] = {
                "cursor": cursor, "timestamp": ts, "content": content,
            }
            if session_key:
                record["session_key"] = session_key
            # Scritto solo quando e' falso: il diario e' append-only e riletto a
            # ogni turno, quindi una chiave in piu' su ogni riga si paga per
            # sempre, e l'assenza vuol dire "visibile" — cioe' come si sono
            # sempre comportate le voci gia' su disco.
            if not prompt_visible:
                record["prompt_visible"] = False
            for key, value in (("kind", kind), ("about", about), ("ref", ref),
                               ("page", page), ("turn", turn)):
                if value:
                    record[key] = value
            if untrusted:
                record["untrusted"] = True
            append_lines_durable(self.history_file, [json.dumps(record, ensure_ascii=False)])
            # Small full-file replacement each append: use the same atomic
            # temp-file+fsync+rename helper as every other on-disk cursor/state
            # file in this codebase (cron store, session manager, sidebar
            # state, ...), rather than a bare write_text with no durability.
            atomic_write(self._cursor_file, str(cursor))
        return cursor

    @staticmethod
    def _valid_cursor(value: Any) -> int | None:
        """Int cursors only — reject bool (``isinstance(True, int)`` is True)."""
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value

    def _iter_valid_entries(self) -> Iterator[tuple[dict[str, Any], int]]:
        """Yield ``(entry, cursor)`` for well-formed entries; warn once on corruption."""
        poisoned: Any = None
        malformed_cursor: int | None = None
        for entry in self._read_entries():
            raw = entry.get("cursor")
            if raw is None:
                continue
            cursor = self._valid_cursor(raw)
            if cursor is None:
                poisoned = raw
                continue
            if not self._valid_history_payload(entry):
                malformed_cursor = cursor
                continue
            yield entry, cursor
        if poisoned is not None and not self._corruption_logged:
            self._corruption_logged = True
            logger.warning(
                "history.jsonl contains a non-int cursor ({!r}); dropping it. "
                "Usually caused by an external writer; further occurrences suppressed.",
                poisoned,
            )
        if malformed_cursor is not None and not self._malformed_entry_logged:
            self._malformed_entry_logged = True
            logger.warning(
                "history.jsonl contains a malformed entry at cursor {}; dropping it. "
                "Usually caused by an external writer; further occurrences suppressed.",
                malformed_cursor,
            )

    @staticmethod
    def _valid_history_payload(entry: dict[str, Any]) -> bool:
        if not isinstance(entry.get("timestamp"), str):
            return False
        if not isinstance(entry.get("content"), str):
            return False
        session_key = entry.get("session_key")
        return session_key is None or isinstance(session_key, str)

    def _next_cursor(self) -> int:
        """Return the next cursor value, robust to a crash between the history
        append and the ``.cursor`` write.

        ``append_history`` fsyncs the new entry *before* atomically rewriting
        ``.cursor``; a process kill in that window (frequent on Android) leaves
        ``.cursor`` one behind the last persisted entry.  Trusting ``.cursor``
        alone would then re-allocate a cursor already on disk, producing
        duplicates that break ``read_unprocessed_history`` and the Dream
        cursor.  So we always consider *both* sources — the ``.cursor`` file
        and the last persisted entry — and take the maximum.  ``max`` also
        preserves monotonicity in the inverse case (history externally
        truncated below a higher ``.cursor``): a cursor is never reused.
        """
        candidates: list[int] = []
        if self._cursor_file.exists():
            with suppress(ValueError, OSError):
                file_cursor = self._valid_cursor(
                    int(self._cursor_file.read_text(encoding="utf-8").strip())
                )
                if file_cursor is not None:
                    candidates.append(file_cursor)
        last = self._read_last_entry() or {}
        entry_cursor = self._valid_cursor(last.get("cursor"))
        if entry_cursor is not None:
            candidates.append(entry_cursor)
        if candidates:
            return max(candidates) + 1
        # Both fast paths unusable — scan the whole file and take ``max``,
        # which stays correct even if the monotonic invariant was broken by
        # external writes.
        return max((c for _, c in self._iter_valid_entries()), default=0) + 1

    def current_history_cursor(self) -> int:
        """Il cursore dell'ultima voce di diario, ``0`` se il diario è vuoto.

        Serve a chi vuole dire «da qui in avanti»: ``/new`` se lo segna come
        pavimento del prompt (:data:`HISTORY_FLOOR_METADATA_KEY`). Passa da
        :meth:`_next_cursor` e non dall'ultima riga del file perché quel metodo è
        già la risposta robusta alla stessa domanda — tiene il massimo fra
        ``.cursor`` e l'ultima voce persistita, che su Android divergono a ogni
        kill fra l'append e la riscrittura del cursore.
        """
        return self._next_cursor() - 1

    def read_unprocessed_history(self, since_cursor: int) -> list[dict[str, Any]]:
        """Return history entries with a valid cursor > *since_cursor*.

        Senza le righe ritirate (:meth:`retract_turn`) e senza i segni che le
        ritirano: per chi legge il registro, quelle non ci sono.
        """
        return [e for e, c in self._live_entries() if c > since_cursor]

    def _live_entries(self) -> list[tuple[dict[str, Any], int]]:
        """Le voci valide meno quelle di un turno ritirato, e meno i segni stessi."""
        entries = list(self._iter_valid_entries())
        gone = retracted_turns(entry for entry, _ in entries)
        return [
            (entry, cursor) for entry, cursor in entries
            if entry.get("kind") not in _TURN_MARKS and entry.get("turn") not in gone
        ]

    def retract_turn(self, turn: str) -> int:
        """Ritira le righe scritte dal turno *turn*; torna quante erano.

        «Torna a prima» di un turno rimette i file, e una nota è anche una riga
        qui: senza ritirarla resterebbe nel diario di chi legge, e chi riscrive
        le pagine alla chiusura la rimetterebbe dove l'utente l'ha appena tolta.
        Il file è append-only: non si cancella niente, si appende un segno, e
        :meth:`restore_turn` ne appende un altro che lo disfa.
        """
        return self._mark_turn(turn, RETRACT_KIND)

    def restore_turn(self, turn: str) -> int:
        """Rimette le righe del turno *turn* dopo un :meth:`retract_turn`."""
        return self._mark_turn(turn, RESTORE_KIND)

    def _mark_turn(self, turn: str, kind: str) -> int:
        rows = sum(
            1 for entry, _ in self._iter_valid_entries()
            if entry.get("turn") == turn and entry.get("kind") not in _TURN_MARKS
        )
        if rows:
            self.append_history("", kind=kind, turn=turn, prompt_visible=False)
        return rows

    @classmethod
    def _is_personal_history_session(cls, session_key: str | None) -> bool:
        """True se la voce di history appartiene alla conversazione personale.

        Whitelist, e non la negazione di :func:`jenny.session.keys.is_internal_session_key`,
        per la ragione spiegata in :func:`jenny.session.keys.is_personal_session_key`:
        chi la usa decide cosa entra nella memoria di lungo periodo, e per quella
        decisione l'elenco giusto è quello di chi *può*, non quello di chi non può.

        Una voce senza ``session_key`` conta come personale. È la convenzione
        conservativa: quel campo è opzionale e assente in tutte le voci scritte
        prima che l'attribuzione esistesse, e trattarle come non-personali
        renderebbe invisibile a Dream la storia già sul disco.
        """
        if not session_key:
            return True
        return is_personal_session_key(session_key)

    @classmethod
    def _history_entry_scope(cls, session_key: str | None) -> str:
        """La categoria di una voce di history: ``personal``, ``project``, ``internal``.

        Il vocabolario e' quello unico di :mod:`jenny.session.keys`; qui si
        aggiunge solo la convenzione su ``None``, che quel modulo non ha perche'
        lavora su chiavi sempre presenti. **Una voce senza chiave conta come
        personale**, ed e' la stessa scelta conservativa di
        :meth:`_is_personal_history_session`: quel campo e' opzionale e assente in
        tutte le voci scritte prima che l'attribuzione esistesse, e trattarle
        altrimenti renderebbe invisibile a Dream la storia gia' sul disco.
        """
        if not session_key:
            return "personal"
        return session_kind(session_key)

    def read_recent_history_for_prompt(
        self,
        since_cursor: int,
        *,
        session_key: str | None,
    ) -> list[dict[str, Any]]:
        """Return unprocessed history entries safe to inject into a turn prompt.

        La regola e' quaternaria, una risposta per categoria:

        - **progetto**: niente, e non "niente di altrui" ma proprio niente. Questa
          coda e' la contabilita della conversazione personale e la finestra e' il
          suo cursore di Dream; un progetto non condivide ne' l'una ne' l'altro,
          quindi il blocco "Recent History" del suo prompt non esiste invece di
          essere filtrato. Un'assenza non si puo' sbagliare, un filtro si.
        - **giardiniere**: le proprie voci, e **non** la conversazione personale
          (T7.8). Vedi sotto: e' l'unico ramo interno con questa restrizione.
        - **interna**: le proprie voci *piu'* la conversazione personale. Il primo
          ramo e' la cura dell'amnesia dei job ricorrenti — un job rilegge i propri run
          — e ha un test che lo nomina
          (``test_cron_recent_history_can_see_own_history_and_unified_context``).
        - **personale**: la conversazione personale.

        Gli ultimi due rami sono la stessa riga, perche' il secondo membro della
        condizione e' la whitelist e non "non e' interna": la differenza si vede
        solo su una voce di progetto, che con la negazione sarebbe entrata in ogni
        prompt. E le voci di progetto esistono: dall'08/09/2026 una sessione di
        progetto scrive in ``append_history`` con la propria chiave (v. li'), e
        a tenerle fuori dal prompt personale e' proprio questa whitelist — il
        primo ramo le toglie al progetto stesso, questo a tutti gli altri.

        **Perche' il giardiniere e' l'eccezione fra gli interni** (T7.8, misurato
        il 23/08). Il ramo interno esiste perche' un job rilegga *i propri* run;
        la conversazione personale ci e' dentro perche' un job che gira nella chat
        personale ne fa parte. Una passata del giardiniere no: gira su **un**
        progetto, la sua cassetta legge dentro quella cartella e scrive solo in
        ``wiki/`` (``GardenerStore.build_tools``), e ``agent/gardener.md`` le dice
        «work only from those» — il diario del progetto, la mappa, l'inventario. Il
        verso che ne veniva era rovesciato: la **conversazione** di quel progetto
        non prende niente da questa coda (primo ramo), mentre la passata di
        manutenzione, che non ha nemmeno un utente con cui parlare, si prendeva la
        meta' personale. Nessun altro ramo cambia, e il giardiniere continua a
        rileggere le proprie voci: quel che sparisce e' solo la coda di qualcun
        altro. Il filtro e non un ``return []`` perche' la semantica vera e'
        «le sue si', quelle personali no»; oggi la chiave della passata porta
        l'orologio, quindi il blocco esce comunque vuoto — ma il giorno in cui
        diventasse stabile un ``return []`` gli negherebbe i propri run in
        silenzio.

        **E la restrizione e' un cancello davanti a un tool, non una tenda**: la
        passata puo' comunque *chiedere* la memoria personale — ``recall`` e i tre
        file di identita' restano dove sono, perche' chi sei viaggia fra
        progetti, dove altro lavori no. Questo ramo toglie quel che arrivava **non
        richiesto** dentro il prompt.
        """
        if session_key is not None and is_project_session_key(session_key):
            return []
        entries = [
            entry
            for entry in self.read_unprocessed_history(since_cursor=since_cursor)
            # Voce scritta "per Dream e non per i prompt" — oggi solo il
            # riassunto che ``/new`` archivia della conversazione buttata. Il
            # gate sta qui, prima di ogni ramo, perche' vale per **tutti** i tipi
            # di sessione: quel riassunto non e' roba di cui nessuno deve essere
            # informato a meta' turno, chiunque stia chiedendo. V.
            # :meth:`append_history` (``prompt_visible``).
            if entry.get("prompt_visible") is not False
            # Le righe del diario hanno il loro blocco (``jenny/agent/diary.py``),
            # brevi e attribuite: qui sarebbero due volte.
            and not entry.get("kind")
        ]
        if session_key is None:
            return entries
        return [
            entry
            for entry in entries
            if (entry_session := entry.get("session_key")) == session_key
            or self._is_personal_history_session(entry_session)
        ]

    def compact_history(self) -> None:
        """Move the oldest entries out of the file past *max_history_entries*.

        The read→rewrite must hold ``_append_lock``: ``append_history`` runs on
        real threads (Consolidator via ``asyncio.to_thread``) and fsyncs a new
        entry before returning. Without the lock, an append landing between our
        ``_read_entries`` and the atomic ``_write_entries`` rewrite would be
        silently dropped by the rename. Holding the lock serializes the two:
        a concurrent append blocks until the rewrite completes, then appends on
        top of the compacted file.

        No self-deadlock: ``_append_lock`` is a non-reentrant ``threading.Lock``
        and nothing under it re-enters ``append_history`` or ``compact_history``
        (``_read_entries`` / ``_write_entries`` are pure file I/O). No caller
        holds the lock when invoking this method.

        **Non taglia quel che Dream deve ancora leggere**.
        Il tetto teneva le ultime *max_history_entries* voci senza
        guardare il cursore di Dream: un Dream indietro — un livelock, o gli ambiti
        alternati che gli davano batch da una voce — perdeva storia mai
        consolidata. Ora una voce personale o di progetto oltre il cursore resta
        anche fuori dal tetto, e il file sfora finché Dream non recupera. È lo
        scambio giusto: un Dream fermo ha già il suo allarme
        (``dream_cycle._alert_stuck``), mentre la storia persa in silenzio non ne
        aveva nessuno. Le voci interne invece si tagliano come prima: Dream non le
        legge, e trattenerle vorrebbe dire non tagliarle mai su un'installazione
        dove parlano solo i job del cron.

        **E quel che esce non si cancella**: va in ``memory/history-archive/
        <AAAA-MM>.jsonl`` (v. :meth:`_archive_history_entries`), dove
        ``recall_history`` lo ritrova. Prima il tetto cancellava: misurato sul
        telefono il 12/10/2026, 498 voci in due mesi a 10–16 al giorno, cioè le
        prime perdite a metà novembre — di appunti che sono l'unica copia del
        dettaglio che Dream non ha tenuto.
        """
        if self.max_history_entries <= 0:
            return
        with self._append_lock:
            entries = self._read_entries()
            if len(entries) <= self.max_history_entries:
                return
            dream_cursor = self.get_last_dream_cursor()
            cut = len(entries) - self.max_history_entries
            kept: list[dict[str, Any]] = []
            dropped: list[dict[str, Any]] = []
            for index, entry in enumerate(entries):
                if index >= cut or self._awaits_dream(entry, dream_cursor):
                    kept.append(entry)
                else:
                    dropped.append(entry)
            if not dropped:
                return
            # Prima l'archivio, poi la riscrittura: un crash in mezzo lascia le
            # voci in tutti e due i posti, e chi legge deduplica per cursore. Al
            # contrario, le perderebbe. Se l'archivio non si scrive, il vivo resta
            # com'è: sforare il tetto costa spazio, cancellare costa la storia.
            try:
                self._archive_history_entries(dropped)
            except OSError as exc:
                logger.warning(
                    "history archive not writable, keeping {} entries in history.jsonl: {}",
                    len(dropped), exc,
                )
                return
            self._write_entries(kept)

    def _archive_history_entries(self, entries: list[dict[str, Any]]) -> None:
        """Accoda *entries* a ``memory/history-archive/<AAAA-MM>.jsonl``, una riga ciascuna.

        Il mese viene dal ``timestamp`` della voce (``"%Y-%m-%d %H:%M"``); una
        voce senza un mese leggibile va in ``unknown.jsonl`` invece di sparire.
        Un file al mese e non all'anno per ``grep``, che è come il modello cerca
        davvero (misurato sull'emulatore il 12/10/2026) e che salta in silenzio i
        file oltre 2 MB: al ritmo del telefono un anno ci arriva, un mese resta
        sui 300 kB. Un append non riscrive mai quel che c'è già.
        """
        by_month: dict[str, list[str]] = {}
        for entry in entries:
            ts = entry.get("timestamp")
            month = ts[:7] if isinstance(ts, str) and _MONTH.match(ts) else "unknown"
            by_month.setdefault(month, []).append(json.dumps(entry, ensure_ascii=False))
        target = ensure_dir(history_archive_dir(self.memory_dir))
        for month, lines in sorted(by_month.items()):
            append_lines_durable(target / f"{month}.jsonl", lines)

    @classmethod
    def _awaits_dream(cls, entry: dict[str, Any], dream_cursor: int) -> bool:
        """True se *entry* è una voce che Dream leggerà e non ha ancora letto."""
        cursor = cls._valid_cursor(entry.get("cursor"))
        if cursor is None or cursor <= dream_cursor:
            return False
        if not cls._valid_history_payload(entry):
            return False
        return (cls._history_entry_scope(entry.get("session_key")) != "internal"
                and cls._dream_reads(entry))

    @staticmethod
    def _dream_reads(entry: dict[str, Any]) -> bool:
        """Una riga ``untrusted`` non va a Dream; le altre sì, note comprese.

        Dream della chat principale (``agent/dream.py``) legge dal registro le
        righe che nessuno ha ancora passato: i riassunti e le note che non
        stanno su una pagina.
        """
        return not entry.get("untrusted")

    # -- JSONL helpers -------------------------------------------------------

    def _read_entries(self) -> list[dict[str, Any]]:
        """Read all entries from history.jsonl."""
        entries: list[dict[str, Any]] = []
        with suppress(FileNotFoundError):
            with open(self.history_file, "r", encoding="utf-8") as f:
                entries = list(iter_jsonl(f))

        return entries

    def _read_last_entry(self) -> dict[str, Any] | None:
        """Read the last entry from the JSONL file efficiently.

        Legge all'indietro a blocchi **finché non trova l'inizio della voce**, e
        non un blocco fisso. Con i soli ultimi 4096 byte una voce più lunga — un
        riassunto del Consolidator arriva a 8.000 caratteri, un dump grezzo a
        16.000 — arrivava tagliata, il JSON non si decodificava e
        :meth:`_next_cursor` restava col solo ``.cursor``: che dopo un kill fra
        l'append e la sua riscrittura è indietro di uno, cioè un cursore
        duplicato. Lo split sui byte ``\\n`` è
        sicuro in UTF-8: quel byte non compare mai dentro un carattere multibyte.
        """
        block = 4096
        try:
            with open(self.history_file, "rb") as f:
                f.seek(0, 2)
                pos = f.tell()
                buf = b""
                while pos > 0:
                    step = min(block, pos)
                    pos -= step
                    f.seek(pos)
                    buf = f.read(step) + buf
                    tail = buf.rstrip()
                    if not tail:
                        continue
                    newline = tail.rfind(b"\n")
                    if newline >= 0:
                        return json.loads(tail[newline + 1:].decode("utf-8"))
                tail = buf.strip()
                if not tail:
                    return None
                return json.loads(tail.decode("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
            return None

    def _write_entries(self, entries: list[dict[str, Any]]) -> None:
        """Overwrite history.jsonl with the given entries (atomic write)."""
        content = "".join(
            json.dumps(entry, ensure_ascii=False) + "\n"
            for entry in entries
        )
        atomic_write(self.history_file, content)

    # -- dream cursor --------------------------------------------------------

    def get_last_dream_cursor(self) -> int:
        if self._dream_cursor_file.exists():
            with suppress(ValueError, OSError):
                return int(self._dream_cursor_file.read_text(encoding="utf-8").strip())
        return 0

    def set_last_dream_cursor(self, cursor: int) -> None:
        # Stesso helper del cursore di history (vedi ``append``): un
        # write_text nudo qui lascerebbe, se il processo muore a metà, un file
        # vuoto o parziale — cioè un cursore che ``get_last_dream_cursor``
        # legge come 0 e Dream ricomincia da capo su tutta la storia.
        atomic_write(self._dream_cursor_file, str(cursor))

    # -- message formatting utility ------------------------------------------

    @staticmethod
    def _format_messages(messages: list[dict]) -> str:
        from jenny.session.history_meta import INJECTED_EVENT_META, PLAN_DRIVER_EVENTS

        lines = []
        for message in messages:
            if not message.get("content"):
                continue
            # Il messaggio di un passo di un piano lo scrive il driver, non
            # l'utente: negli appunti (e da lì a Dream) sarebbe un «USER:» lungo
            # una pagina di istruzioni. Il lavoro del passo resta, nelle risposte.
            if message.get(INJECTED_EVENT_META) in PLAN_DRIVER_EVENTS:
                continue
            tools = f" [tools: {', '.join(message['tools_used'])}]" if message.get("tools_used") else ""
            lines.append(
                f"[{message.get('timestamp', '?')[:16]}] {message['role'].upper()}{tools}: {message['content']}"
            )
        return "\n".join(lines)

    def raw_archive(
        self,
        messages: list[dict],
        *,
        max_chars: int | None = None,
        session_key: str | None = None,
        prompt_visible: bool = True,
    ) -> None:
        """Fallback: dump raw messages to history.jsonl without LLM summarization.

        ``prompt_visible`` viaggia fino a :meth:`append_history` per la stessa
        ragione che vale la': questa e' la strada che ``/new`` prende quando la
        chiamata di riassunto fallisce, e un dump grezzo della conversazione
        appena azzerata nel prompt del turno dopo e' il difetto in versione
        peggiore, non in versione attenuata.
        """
        limit = max_chars if max_chars is not None else _RAW_ARCHIVE_MAX_CHARS
        formatted = truncate_text(self._format_messages(messages), limit)
        self.append_history(
            f"[RAW] {len(messages)} messages\n"
            f"{formatted}",
            session_key=session_key,
            prompt_visible=prompt_visible,
        )
        logger.warning(
            "Memory consolidation degraded: raw-archived {} messages", len(messages)
        )

    # ------------------------------------------------------------------
    # Dream helpers
    # ------------------------------------------------------------------

# Individual history.jsonl writers cap their own payloads tightly; the
# _HISTORY_ENTRY_HARD_CAP at append_history() is a belt-and-suspenders default
# that catches any new caller that forgot to set its own cap.
_RAW_ARCHIVE_MAX_CHARS = 16_000       # fallback dump (LLM failed)
_ARCHIVE_SUMMARY_MAX_CHARS = 8_000    # LLM-produced consolidation summary
_HISTORY_ENTRY_HARD_CAP = 64_000      # emergency cap in append_history


# Consolidator vive in ``consolidator.py`` (importa MemoryStore qui sopra).
# Re-export in coda per preservare l'API storica; a questo punto MemoryStore
# e le costanti sono già definite, quindi l'import di ritorno non trova un
# modulo a metà inizializzazione.
from jenny.agent.consolidator import Consolidator as Consolidator  # noqa: E402
