"""Fin dove il diario di un quaderno è stato letto, e cosa resta da leggere.

Risponde a una domanda sola — *«di questo diario, cosa non ho ancora messo in
ordine?»* — e tiene su disco la risposta. La legge Dream alla chiusura di una
conversazione (``agent/dream.py``) e la bacheca, per dire se una nota di scheda
è già stata passata (``board/sections.py``).

Lo stato vive in ``<quaderno>/.jenny/gardener.json``. Il nome è quello del
giardiniere, che fino al 27/11/2026 era chi leggeva il diario: il file sta sui
telefoni e il suo cursore vale ancora, quindi nome e formato non cambiano. La
cartella nascosta sta fuori da tutto senza che nessuno debba impararlo:
``iter_wiki_pages`` cammina solo ``wiki/`` e salta i file nascosti.

**Righe, non byte.** Un conteggio di righe è significativo *perché* il diario è
solo-aggiunta, e sopravvive a un editor che riscrive la coda del file; un offset
in byte no. E il conteggio è di righe **fisiche**, così il cursore resta una cosa
che si verifica con ``wc -l`` (v. :func:`journal_lines`).

**Il numero da solo non basta: porta un testimone.** Cancellata *una* riga già
letta da un giorno che resta più lungo del cursore, il conteggio torna plausibile
e la prima riga non letta scivola sotto il cursore: persa in silenzio. Da cui il
digest del prefisso consumato, salvato accanto al conteggio: se non torna, quel
giorno si rilegge da riga zero.

**Perso il cursore si rilegge da capo**, con un tetto: una rilettura da zero su
mesi di diario non deve poter diventare un prompt da diecimila righe.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from loguru import logger

from jenny.utils.path import atomic_write, read_json
from jenny.utils.wiki_paths import wiki_journal_dir

# Lo stato, relativo alla radice del quaderno.
JOURNAL_CURSOR_REL = ".jenny/gardener.json"

_STATE_VERSION = 2

# Quanto del digest si tiene. Sedici cifre esadecimali sono 64 bit: il testimone
# non difende da una collisione cercata — chi può riscrivere il diario può anche
# cancellare lo stato — ma da un editor distratto, e per quello 64 bit sono
# abbondanti. Il resto sarebbe rumore in un file che si legge a occhio.
_WITNESS_CHARS = 16

# Quante voci di diario può portarsi una passata. Il caso che questo tetto
# difende non è il diario di una giornata parlante — sono venti righe — ma la
# rilettura da capo dopo un cursore perso: mesi di diario in un prompt solo.
# Duecento voci sono una settimana molto densa, e quel che resta torna al giro
# dopo (v. ``JournalDelta.left_behind``, che il chiamante *deve* dire nel prompt:
# troncare zitti è il difetto che questo ramo ha già pagato due volte).
MAX_DELTA_LINES = 200


def journal_lines(text: str) -> list[str]:
    """Le righe **fisiche** di *text*, contate come le conta ``wc -l``.

    Sostituisce ``str.splitlines()``, che divide anche su ``\\v``, ``\\f``,
    ``\\x1c``-``\\x1e``, ``\\x85``, U+2028 e U+2029: una riga di diario che
    contenga uno di quei caratteri diventava **due** voci, e il cursore smetteva
    di essere il numero che una persona verifica con ``wc -l`` — che è la
    proprietà su cui poggia la scelta «righe, non byte» (v. la docstring del
    modulo). Nessuno scrittore di Jenny li produce (``journal_append``
    normalizza con ``str.split()``, che li mangia tutti), ma il diario è
    scrivibile da un turno con ``write_file``, e il diario è testo copiato da
    mezzo mondo.

    Tre dettagli, e ognuno risponde a una domanda che l'implementazione ovvia
    sbaglia:

    * **si divide su ``"\\n"`` e basta**, quindi ``\\v`` e U+2028 restano dentro
      la riga in cui si trovano, che è dove il file li ha messi;
    * **l'ultima riga vuota di un file che finisce con ``\\n`` non si conta.**
      È il punto in cui ``text.split("\\n")`` nudo sarebbe stato *peggio* di
      ``splitlines()``: su un file normale di cinque righe darebbe sei elementi,
      cioè un cursore di sei dove ``wc -l`` dice cinque — l'esatto contrario di
      quel che si sta riparando;
    * **un ``\\r`` finale si toglie**, così su un file CRLF il conteggio e il
      contenuto delle righe restano identici a quelli di ``splitlines()``: il
      testimone di un diario già letto non cambia per il solo aggiornamento, e
      nessun progetto si rilegge da capo per niente.

    Resta una differenza dichiarata: un file con righe terminate dal solo ``\\r``
    (Mac OS 9) qui è una riga sola. Non è raggiungibile da nessuno scrittore di
    questo albero, e la strada in cui finisce — una voce lunghissima — è visibile,
    al contrario di una voce inventata.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def journal_witness(lines: Sequence[str]) -> str:
    """Il testimone del prefisso *lines*: cambia se una di quelle righe cambia.

    Sul **prefisso consumato**, non sul file intero: un digest di tutto il file
    non distinguerebbe «cresciuto» — che è il caso normale, ogni voce nuova — da
    «riscritto». È la stessa ragione per cui il lint del diario tiene un
    ``head_digest`` invece del digest della pagina
    (``jenny/skills/llm-wiki/scripts/lint_wiki.py``).

    Sul prefisso **intero** e non sull'ultima riga consumata: l'ultima riga da
    sola vede le cancellazioni — cancellare fa scorrere in su tutto il resto —
    ma non una riga già letta *modificata* al centro, che è il caso in cui una
    pagina promossa resta a dire quel che il diario non dice più. Il costo è
    nullo in pratica: il file è già stato letto per intero e diviso in righe
    poche istruzioni prima, quindi il testimone aggiunge uno SHA-256 su qualche
    kilobyte per giorno di diario.

    Il conteggio entra nel materiale insieme al testo: così il testimone lega
    prefisso *e* lunghezza, e nessuna coppia diversa può presentarsi come la
    stessa.
    """
    material = f"{len(lines)}\n" + "\n".join(lines)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:_WITNESS_CHARS]


@dataclass(frozen=True)
class JournalFileDelta:
    """Le voci non ancora lette di **un** giorno di diario."""

    path: str
    """Percorso relativo alla radice del progetto, POSIX: ``raw/journal/20260822.md``."""

    lines: tuple[str, ...]
    """Le voci, già ripulite: nessuna riga vuota, nessuna intestazione."""

    cursor_after: int
    """Righe fisiche del file consumate da questo delta — il cursore che ne esce."""

    witness_after: str = ""
    """Il testimone delle ``cursor_after`` righe consumate. Vuoto vale «non
    verificabile», cioè rilettura da capo al giro dopo: mai un cursore creduto
    sulla parola."""


@dataclass(frozen=True)
class JournalDelta:
    """Quel che una passata ha da leggere, in ordine cronologico."""

    files: tuple[JournalFileDelta, ...] = ()
    left_behind: int = 0
    """Voci che il tetto ha lasciato fuori. Va **detto**, non ingoiato."""

    @property
    def line_count(self) -> int:
        return sum(len(f.lines) for f in self.files)

    @property
    def is_empty(self) -> bool:
        return not self.files

    def cursor(self) -> dict[str, int]:
        """Il cursore che questo delta produce, una volta consumato."""
        return {f.path: f.cursor_after for f in self.files}

    def witnesses(self) -> dict[str, str]:
        """I testimoni che questo delta produce. I vuoti non si salvano: uno
        stato senza testimone dice «rileggi», e va detto togliendo la voce, non
        scrivendoci una stringa vuota."""
        return {f.path: f.witness_after for f in self.files if f.witness_after}


@dataclass(frozen=True)
class JournalCursor:
    """Fin dove il diario di un quaderno è stato letto, e quando."""

    cursor: dict[str, int] = field(default_factory=dict)
    last_run_at: str | None = None
    witness: dict[str, str] = field(default_factory=dict)
    """Il testimone del prefisso consumato, per giorno. Una voce assente vale
    «non verificabile», cioè rilettura da capo di quel giorno."""

    def advanced(self, delta: JournalDelta, *, at: datetime | None = None) -> "JournalCursor":
        """Lo stesso stato con *delta* consumato.

        Il cursore si **fonde**, non si sostituisce: un delta tocca i giorni che
        hanno righe nuove, e gli altri restano fin dove erano. I testimoni allo
        stesso modo, e quello di un giorno che avanza si butta prima di
        riscriverlo: un conteggio nuovo non resta appaiato a un testimone vecchio.
        """
        merged = dict(self.cursor)
        merged.update(delta.cursor())
        seals = {rel: seal for rel, seal in self.witness.items() if rel not in delta.cursor()}
        seals.update(delta.witnesses())
        # Senza ``timespec``: ``journal_has_news`` confronta quest'ora con le
        # date dei file, e troncata al secondo una riga scritta nello stesso
        # secondo risulterebbe più nuova della lettura che l'ha già contata.
        stamp = (at or datetime.now()).isoformat()
        return JournalCursor(cursor=merged, last_run_at=stamp, witness=seals)

    def payload(self) -> dict[str, object]:
        return {
            "version": _STATE_VERSION,
            "cursor": dict(sorted(self.cursor.items())),
            "last_run_at": self.last_run_at,
            "witness": dict(sorted(self.witness.items())),
        }


def journal_cursor_file(root: Path) -> Path:
    """Il file del cursore per *root*. Non garantisce che esista."""
    return root / JOURNAL_CURSOR_REL


def read_cursor(root: Path) -> JournalCursor:
    """Il cursore su disco, o uno vuoto.

    Uno stato illeggibile — troncato, JSON invalido, di una versione che non
    conosciamo — vale **vuoto**, cioè rilettura da capo: ripassare righe già
    viste è innocuo, indovinare un cursore da un file rotto ne salterebbe. I
    campi che il giardiniere teneva in più (tentativi, insuccessi, la misura
    della mappa) si ignorano: un file scritto da lui si legge com'è.
    """
    path = journal_cursor_file(root)
    data = read_json(path)
    if not isinstance(data, dict) or data.get("version") != _STATE_VERSION:
        if data:
            logger.warning("journal: unrecognized cursor in {}, re-reading from the start", path)
        return JournalCursor()
    raw = data.get("cursor")
    cursor = {
        key: value
        for key, value in (raw.items() if isinstance(raw, dict) else ())
        if isinstance(key, str) and isinstance(value, int) and not isinstance(value, bool)
        and value >= 0
    }
    seals = data.get("witness")
    # Un testimone che non è una stringa non è un testimone: si scarta, e il
    # giorno si rilegge.
    witness = {
        key: value
        for key, value in (seals.items() if isinstance(seals, dict) else ())
        if isinstance(key, str) and isinstance(value, str) and value
    }
    stamp = data.get("last_run_at")
    return JournalCursor(
        cursor=cursor, last_run_at=stamp if isinstance(stamp, str) else None, witness=witness)


def write_cursor(root: Path, state: JournalCursor) -> None:
    """Salva il cursore, potato dei giorni che non esistono più.

    ``atomic_write``: uno stato troncato a metà si rilegge come JSON invalido,
    cioè una rilettura da capo che nessuno ha chiesto. Si pota solo quel che non
    c'è più: buttare la voce di un giorno che esiste ancora vorrebbe dire
    rileggerlo.
    """
    pruned = {rel: seen for rel, seen in state.cursor.items() if (root / rel).is_file()}
    seals = {rel: seal for rel, seal in state.witness.items() if rel in pruned}
    payload = JournalCursor(
        cursor=pruned, last_run_at=state.last_run_at, witness=seals).payload()
    atomic_write(
        journal_cursor_file(root), json.dumps(payload, ensure_ascii=False, indent=2)
    )


def read_journal_delta(
    root: Path,
    state: JournalCursor,
    *,
    max_lines: int = MAX_DELTA_LINES,
) -> JournalDelta:
    """Le voci di diario di *root* che *state* dichiara non lette.

    In ordine cronologico, che qui è l'ordine alfabetico dei nomi
    (``AAAAMMGG.md``) — è la ragione per cui il nome del file è fatto così.
    """
    journal = wiki_journal_dir(root)
    if not journal.is_dir():
        return JournalDelta()

    budget = max(0, max_lines)
    files: list[JournalFileDelta] = []
    left_behind = 0

    for page in sorted(journal.glob("*.md")):
        if page.name.startswith("."):
            continue
        rel = page.relative_to(root).as_posix()
        try:
            physical = journal_lines(page.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            # ``UnicodeDecodeError`` **non** e' un ``OSError``, ed e' l'eccezione
            # piu' probabile delle due: un diario e' testo scritto da un modello e
            # copiato a mano da mezzo mondo. Senza questo ramo un solo file mal
            # codificato non saltava una pagina — faceva cadere la passata intera,
            # e quindi congelava il giardiniere su quel progetto per sempre.
            logger.warning("journal: unreadable day {}: {}", rel, exc)
            continue

        seen = state.cursor.get(rel, 0)
        if seen > len(physical):
            # Il file si è accorciato: qualcuno ha riscritto un diario, che
            # l'append-only vieta. Non si rilegge da capo — rileggere
            # ripromuoverebbe roba già promossa — e non si tace: il lint
            # (T5) è il posto che deve trovarlo, questo è il posto che lo
            # racconta.
            #
            # L'asimmetria col testimone qui sotto è voluta: là, sotto il
            # cursore, ci sono righe **non lette** che il conteggio sbagliato
            # farebbe saltare, e allora la ripromozione è il prezzo giusto.
            # Qui il file finisce prima del cursore: non c'è niente da
            # perdere, quindi rileggere sarebbe solo un costo.
            logger.warning(
                "journal: {} is shorter than the cursor ({} lines, cursor {}): "
                "the journal's append-only rule was violated",
                rel, len(physical), seen,
            )
            continue

        # **Il testimone si verifica anche a file finito** (``seen ==
        # len(physical)``), e prima quel caso si saltava di corsa. Il buco che ne
        # nasceva: un file salvato **senza newline finale** — cosa che
        # ``journal_append`` non fa mai ma un ``write_file`` sì — ha la sua ultima
        # riga incompleta, e quella riga viene letta e consumata. Il primo
        # ``journal_append`` successivo la *completa* incollandosi in coda
        # (``- 09:00 — a`` e ``- 11:00 — b`` sulla stessa riga fisica): il
        # conteggio non si muove, quindi il vecchio ``seen >= len`` saltava il
        # giorno e **il fatto appena catturato non veniva promosso mai**. Il
        # testimone è esattamente il meccanismo per questo — «il prefisso non è
        # più quello di allora» — e gli mancava solo il permesso di parlare
        # sull'ultima riga.
        #
        # **Ma a file finito un testimone *assente* non vale un dubbio**, ed è
        # l'unico punto in cui la regola «non verificabile vuol dire rileggi»
        # non si applica: è la stessa asimmetria del ramo qui sopra — sotto il
        # cursore non c'è niente da perdere — e senza questa clausola ogni
        # cursore scritto da una versione senza testimoni si sarebbe fatto
        # ripromuovere un diario intero, una volta, per niente.
        recorded = state.witness.get(rel)
        finished = seen == len(physical)
        if finished and recorded is None:
            continue
        if seen and journal_witness(physical[:seen]) != recorded:
            # Il prefisso consumato non è più quello di allora: il file è stato
            # riscritto *sopra* il cursore, e restando più lungo del cursore non
            # se n'era accorto nessuno. Da qui il conteggio non vuol dire niente
            # — la prima riga non letta può essere già scivolata sotto — quindi
            # si riparte da zero. È una ripromozione, che la passata sa
            # assorbire, al posto di una riga persa, che non torna più.
            #
            # Testimone assente vale allo stesso modo: «non posso verificare» è
            # una rilettura, non un cursore creduto sulla parola. È anche il caso
            # del primo giro dopo l'aggiornamento (stato di una versione che il
            # testimone non lo teneva), e si ripaga da sé — la passata dopo il
            # testimone c'è.
            logger.warning(
                "journal: the read prefix of {} does not match (cursor {}): "
                "the journal was rewritten over the cursor, re-reading from the start",
                rel, seen,
            )
            seen = 0
        elif seen == len(physical):
            # Letto fino in fondo e il prefisso torna: è il caso normale di ogni
            # giorno già digerito, e costa un digest.
            continue

        taken: list[str] = []
        consumed = seen
        stop = len(physical)
        for index in range(seen, len(physical)):
            line = physical[index].strip()
            if not line or line.startswith("#"):
                # Vuoto e intestazione non sono voci: si consumano senza
                # spendere budget e senza finire nel prompt.
                consumed = index + 1
                continue
            if not budget:
                # **Si esce**, non si continua a scorrere. Continuando, una riga
                # vuota dopo questo punto avrebbe fatto avanzare ``consumed``
                # oltre una voce non letta: quella voce sarebbe finita sotto il
                # cursore senza essere mai stata promossa, cioè persa in
                # silenzio. Il tetto deve fermare la lettura, non filtrarla.
                stop = index
                break
            taken.append(line)
            consumed = index + 1
            budget -= 1

        left_behind += sum(
            1 for raw in physical[stop:] if raw.strip() and not raw.strip().startswith("#")
        )

        if taken:
            files.append(JournalFileDelta(
                path=rel,
                lines=tuple(taken),
                cursor_after=consumed,
                witness_after=journal_witness(physical[:consumed]),
            ))

    delta = JournalDelta(files=tuple(files), left_behind=left_behind)
    if left_behind:
        logger.info(
            "journal: delta for {} truncated to {} entries, {} left for the next round",
            root.name, delta.line_count, left_behind,
        )
    return delta


def journal_has_news(root: Path, state: JournalCursor | None = None) -> bool:
    """Se nel diario di *root* può esserci qualcosa di non letto, **senza leggerlo**.

    Guarda solo le date dei file: un giorno toccato dopo l'ultima lettura
    registrata, o un diario mai letto che ha almeno un file. Serve a chi passa
    spesso (il giro delle conversazioni chiuse) per non aprire ogni diario ogni
    volta; nel dubbio dice sì, e la lettura vera decide.
    """
    journal = wiki_journal_dir(root)
    if not journal.is_dir():
        return False
    state = state if state is not None else read_cursor(root)
    try:
        days = [page for page in journal.glob("*.md") if not page.name.startswith(".")]
        if not days:
            return False
        if not state.last_run_at:
            return True
        read_at = datetime.fromisoformat(state.last_run_at).timestamp()
        return any(page.stat().st_mtime > read_at for page in days)
    except (OSError, ValueError):
        return True
