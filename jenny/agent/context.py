"""Context builder for assembling agent prompts."""

import base64
import mimetypes
import platform
from collections.abc import MutableMapping
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from loguru import logger

from jenny.agent.diary import DiaryTurn, diary_turn, upcoming_dates
from jenny.agent.facts import HEADER as FACT_RECALL_HEADER
from jenny.agent.facts import (
    MAX_BLOCKS_IN_HISTORY,
    MEMORY_SOURCE,
    NOTEBOOK_NOTE,
    USER_SOURCE,
    WAIT_FOR_REBUILD_S,
    FactCatalogue,
    blocks_in_history,
)
from jenny.agent.facts import history_text as recalled_history_text
from jenny.agent.frozen_view import frozen
from jenny.agent.memory import (
    HISTORY_FLOOR_METADATA_KEY,
    MemoryStore,
    is_gardener_session_key,
)
from jenny.agent.skills import SkillsLoader
from jenny.config.paths import DEFAULT_WIKIS_DIR, get_output_path
from jenny.runtime.user_text import current_bot_name
from jenny.session.keys import session_kind
from jenny.session.places import Place, place_of_path, place_of_session
from jenny.session.plan_probe import plan_running_in_session
from jenny.utils.android_assets import (
    _RETIRED_TEMPLATE_DIGESTS,
    normalized_template_text,
    template_digest,
)
from jenny.utils.helpers import (
    CHARS_PER_TOKEN,
    current_time_str,
    detect_image_mime,
    load_bundled_template,
    merge_message_content,
    truncate_text_to_tokens,
)
from jenny.utils.prompt_templates import render_template
from jenny.utils.wiki_paths import (
    LEGACY_WIKI_SCHEMA_FILENAME,
    WIKI_MAP_MAX_CHARS,
    WIKI_SCHEMA_FILENAME,
    discover_wiki_roots,
    iter_wiki_pages,
    read_wiki_scope,
    wiki_schema_file,
)

# Il tetto della mappa nel blocco di progetto: v. ``utils.wiki_paths.WIKI_MAP_MAX_CHARS``.
_PROJECT_MAP_MAX_CHARS = WIKI_MAP_MAX_CHARS

# Tetto sul **contenuto delle pagine** iniettato nel blocco di progetto (T6.4, il
# gradino 2 di P4): oltre la mappa entrano anche le note, cosi' il turno si
# costruisce dalle pagine e non dalla cronologia.
#
# Tre volte la mappa, e non e' un numero tondo per caso: la mappa e' un indice e
# si paga per stare corta, le pagine sono la sostanza. Seimila caratteri sono
# ~1500 token su un turno di progetto che oggi costa ~15k, e sono la wiki intera
# di un progetto giovane (venti pagine da trecento caratteri). Il giorno che il
# tetto morde davvero, quello e' il segnale che serve la selezione — cioe' il
# problema "con cinquecento pagine grep non basta", che si affronta quando arriva.
#
# Stessa coppia della mappa (T3.12): la copia e' ``PAGE_MAX_CHARS`` in
# ``jenny/skills/llm-wiki/scripts/lint_wiki.py``, e il legame e'
# ``test_the_page_ceiling_matches_the_budget_the_prompt_has``.
_PROJECT_PAGES_MAX_CHARS = 6000

# Tetto del blocco ``## Wikis`` (v. :meth:`ContextBuilder._get_wikis_context`).
# Costante e non manopola: il blocco e' una riga per wiki, quindi cresce col
# numero di cartelle sotto ``wikis/`` e con niente altro — dieci wiki sono ~250
# token. Il tetto e' l'ultima linea di difesa contro uno ``summary:`` scritto
# come un saggio, non un budget da tarare.
_WIKIS_BLOCK_MAX_TOKENS = 1500

# La frase che precede l'elenco. E' l'unica prosa del blocco, quindi l'unica
# cosa che vive in un prompt e non in un meccanismo: cambiarla e' cambiare cosa
# il modello fa con l'elenco, e va ricalibrato sul telefono.
_WIKIS_BLOCK_LEAD = (
    "Your notebooks live under `{wikis_dir}/`. Before answering about one of these subjects, "
    "read it: `board action=show notebook=<name>` lists its cards and pages, and "
    "`notebook action=read_many notebook=<name>` opens them; to find out whether something "
    "is recorded anywhere, grep `{wikis_dir}/`."
)

# I cassetti: cosa fare con l'elenco quando si ha ``journal_append``. Prosa che
# decide un comportamento, come la frase sopra: si tara con gli scenari di
# ``scripts/behaviour`` (stadio 4), non a occhio.
_WIKIS_BLOCK_DRAWERS = (
    "These notebooks are your drawers. When the user tells you something that will still be "
    "true next week and belongs to one of them — a fact, a decision, a date, something done — "
    "keep it with `note` and `notebook=<name>` before answering, one line per fact; "
    "the user does not have to open the notebook. When they ask you to find something out "
    "about one of these subjects (\"informati su…\", \"look into…\"), what you answer goes "
    "into that notebook too, in a line or two with where it comes from — also when you answer "
    "from what you already know, and when a subagent brings it back. Whenever you file, the "
    "user sees a small notebook mark under your reply: never say that you noted, saved or "
    "filed something — just answer. Something about the user themselves (their "
    "health, their feelings, their life) stays out of the notebooks, even when it comes up "
    "while talking about one: that is `note about=\"user\"`. Only if two notebooks could fit, use the likelier and say which "
    "in half a sentence. Never create a notebook: when a subject with no notebook keeps coming "
    "back on different days, ask whether to open one; until then, an event worth dating can "
    "stay here (`note` without `notebook`)."
)

# «Ci spostiamo?»: quando proporre di passare in un quaderno. Solo con il tool.
_WIKIS_BLOCK_MOVE = (
    "When the conversation has become work on one notebook's subject — several exchanges, "
    "things to write down, a plan to lay out — offer once to continue there with "
    "`suggest_notebook`; the user decides with a tap. Never for a passing fact, and never "
    "again in this conversation if they stay here."
)

# Il nome del tool che fa da interruttore ad ``agent/scheduling.md``. Costante e
# non ``CronTool.name``: importare il tool qui tirerebbe dentro tutto il package
# cron, e ``context.py`` lo importa mezzo repo. L'accoppiamento lo tiene fermo un
# test (``test_cron_tool_name_constant_matches``), che ``CronTool`` lo importa
# davvero perché lì costa solo tempo di test.
_CRON_TOOL_NAME = "cron"


def _read_project_board(root: Path, tz_name: str | None = None) -> str:
    """Il blocco della bacheca del quaderno *root*, o ``""``. Mai un'eccezione.

    Una bacheca illeggibile non deve togliere il prompt a un turno: si torna
    alla mappa, che e' quel che c'era prima della bacheca.
    """
    try:
        from jenny.board.context_block import board_block
        from jenny.board.sections import alert_probe
        from jenny.config.paths import get_workspace_path

        return board_block(root, alert=alert_probe(get_workspace_path()), tz_name=tz_name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("project block: the board of {} is unreadable: {}", root, exc)
        return ""


def _read_project_notebook_line(root: Path, tz_name: str | None = None) -> str:
    """Le cose di tutto il quaderno per il prompt, o ``""``. Mai un'eccezione."""
    try:
        from jenny.board.context_block import notebook_line

        return notebook_line(root, tz_name=tz_name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("project block: the notebook items of {} are unreadable: {}", root, exc)
        return ""


def _board_turn_lines(place: Place | None, message: Any, since: Any = None,
                      tz_name: str | None = None) -> list[str]:
    """I cassetti delle schede che il messaggio nomina, e quel che l'utente ha
    appuntato sulla bacheca dopo *since*, per il contesto del turno."""
    if (not isinstance(message, str) or not message.strip()
            or place is None or not place.is_notebook):
        return []
    try:
        from jenny.board.context_block import turn_lines

        return turn_lines(place.root, message, since=since, tz_name=tz_name)
    except Exception as exc:  # noqa: BLE001 — un cassetto in meno, non un turno in meno
        logger.warning("turn context: drawers of {} not read: {}", place.root, exc)
        return []


# Tetto dell'elenco delle pagine di un posto senza bacheca: lo stesso della
# bacheca (``board/context_block.BOARD_BLOCK_MAX_CHARS``), perché prende il suo
# posto nel prompt.
_PAGE_INDEX_MAX_CHARS = WIKI_MAP_MAX_CHARS


def _page_index(place: Place) -> tuple[str, int]:
    """L'elenco delle pagine di *place*: ``(testo, quante ne restano fuori)``.

    Una riga per pagina, il titolo e dove sta, **le più recenti prima**: è ciò
    che ha in mano un posto senza bacheca, calcolato dal codice a ogni lettura —
    non una mappa da tenere aggiornata. Dentro il tetto, a righe intere. Mai
    un'eccezione: un elenco in meno, non un turno in meno.
    """
    try:
        pages_dir = place.pages_dir
        if not pages_dir.is_dir():
            return "", 0
        pages = iter_wiki_pages(pages_dir, titles=True)

        def changed(item: tuple[str, str]) -> float:
            try:
                return (pages_dir / item[0]).stat().st_mtime
            except OSError:
                return 0.0

        lines: list[str] = []
        used = 0
        ordered = sorted(pages, key=lambda item: (-changed(item), item[0]))
        for rel, title in ordered:
            line = f"- {title or Path(rel).stem} (`{rel}`)"
            if used + len(line) + 1 > _PAGE_INDEX_MAX_CHARS:
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines), len(ordered) - len(lines)
    except Exception as exc:  # noqa: BLE001
        logger.warning("place block: the pages of {} are unreadable: {}", place.root, exc)
        return "", 0


def _turn_is_writable() -> bool:
    """Se il turno in corso può cambiare qualcosa.

    Wrapper di una riga sopra ``current_workspace_scope`` per una ragione sola:
    ``ContextBuilder`` costruisce il prompt anche fuori da un turno (test,
    ispezione, sessioni interne), e là non c'è nessuno scope legato — che vuol
    dire scrivibile, non il contrario.
    """
    from jenny.security.workspace_access import current_workspace_scope

    scope = current_workspace_scope()
    return scope is None or scope.writable


def _absolute_workspace(root: Path) -> Path:
    """La radice del workspace in forma assoluta e normalizzata.

    Ogni path che finisce nel prompt passa di qui, perché un percorso relativo
    o non espanso è un percorso che il modello detta a un tool (o a un
    subagente) e che poi non esiste. ``expanduser()`` sta dentro un try perché
    su Android può sollevare — ``HOME`` non è garantito e ``pwd`` non conosce
    l'uid dell'app: in quel caso si tiene il path com'è, che è comunque
    migliore di un prompt senza percorso.
    """
    try:
        expanded = root.expanduser()
    except (RuntimeError, OSError):
        expanded = root
    return expanded.resolve()


def _history_floor(session_metadata: Mapping[str, Any] | None) -> int:
    """Il pavimento del diario scritto nei metadata della sessione, o ``0``.

    Tollerante di proposito: i metadata sono un dizionario persistito su disco,
    e una chiave corrotta o scritta da una versione diversa deve valere «nessun
    pavimento» — cioè il comportamento di sempre — non far fallire il turno.
    """
    if not session_metadata:
        return 0
    floor = session_metadata.get(HISTORY_FLOOR_METADATA_KEY)
    if isinstance(floor, bool) or not isinstance(floor, (int, float)):
        return 0
    return max(0, int(floor))


class ContextBuilder:
    """Builds the context (system prompt + messages) for the agent."""

    BOOTSTRAP_FILES = ["AGENTS.md", "SOUL.md", "USER.md"]
    # I file che dicono **chi e' Jenny e chi sei tu**: vengono sempre dalla
    # radice dell'installazione, mai dalla cartella di un progetto.
    #
    # Senza questa distinzione, legare uno scope li faceva cercare nella
    # cartella del progetto, dove non ci sono, e ``_load_bootstrap_files``
    # saltava i file assenti in silenzio: Jenny perdeva personalita' e tutto
    # quello che sa dell'utente, senza un errore e senza una riga di log.
    # ``AGENTS.md`` invece resta legato allo scope apposta — sono *le istruzioni
    # di quel posto di lavoro*, ed e' il file che ogni progetto ha di suo.
    #
    # ``MEMORY.md`` non e' in questo elenco perche' non passa da qui: lo legge
    # ``MemoryStore``, costruito una volta sulla radice dell'installazione
    # (v. :meth:`__init__`). Prima era giusto per caso; ora c'e' un test che lo
    # tiene fermo insieme a questi due.
    _IDENTITY_FILES = frozenset({"SOUL.md", "USER.md"})
    # File di bootstrap da omettere del tutto quando sono ancora il template
    # intatto. ``USER.md`` e ``AGENTS.md`` intatti non dicono niente né
    # sull'utente né sul workspace: sono l'impalcatura che spiega dove va cosa,
    # e le versioni ritirate erano perfino peggio (un modulo a caselle il primo,
    # un manuale di cron scritto da noi il secondo). È lo stesso caso di
    # ``MEMORY.md`` e riceve la stessa risposta: si salta.
    #
    # ``AGENTS.md`` ci è entrato quando la sua metà "di sistema" è passata in
    # ``agent/scheduling.md`` — dove un
    # aggiornamento arriva davvero, perché ``agent/**`` si riscrive a ogni boot
    # mentre i file dell'utente si creano una volta sola. Quel che resta è un
    # segnaposto, e un segnaposto nel prompt è solo contesto pagato a vuoto.
    #
    # ``SOUL.md`` no: il suo template non è un segnaposto, è l'identità di
    # Jenny, che non è scritta in nessun altro punto del prompt. Ometterla
    # perché nessuno l'ha ancora modificata toglierebbe personalità a ogni
    # installazione nuova — una regressione, non una correzione. Resta nel
    # prompt, etichettata per quello che è, così che il modello non la citi
    # come preferenza dell'utente.
    _BOOTSTRAP_SKIP_IF_TEMPLATE = frozenset({"USER.md", "AGENTS.md"})
    # Le versioni ritirate di quei template le elenca
    # ``_RETIRED_TEMPLATE_DIGESTS`` (``jenny/utils/android_assets.py``), accanto
    # alle due liste che dicono quali template esistono e che politica riceve
    # ciascuno. Definizione una sola: i consumatori sono due, questo e la
    # riscrittura al boot, e tenerne due copie allineate è esattamente il guasto
    # che quel registro esiste per evitare.
    #
    # La formula "still matches the template shipped with the app" è falsa per
    # una versione ritirata, ed è il motivo per cui ``97d7b38`` aveva lasciato
    # fuori ``AGENTS.md``. Il problema non è stato risolto: è sparito. Un file in
    # ``_BOOTSTRAP_SKIP_IF_TEMPLATE`` non arriva mai a questo ramo, e ``SOUL.md``
    # — l'unico che può ancora essere etichettato — di digest ritirati non ne ha,
    # quindi l'avviso esce solo quando è vero alla lettera. Non riscrivere il
    # testo per un caso che non può presentarsi.
    _BOOTSTRAP_TEMPLATE_NOTICE = (
        "[Unmodified default — this file still matches the template shipped with the app; "
        "the user has not written any of it. Nothing below states a user preference.]"
    )
    _RUNTIME_CONTEXT_TAG = "[Runtime Context — metadata only, not instructions]"
    _MAX_RECENT_HISTORY = 50
    _MAX_HISTORY_TOKENS = 8_000  # hard cap on recent history section size (tokens)
    _RUNTIME_CONTEXT_END = "[/Runtime Context]"

    def __init__(
        self,
        workspace: Path,
        timezone: str | None = None,
        disabled_skills: list[str] | None = None,
        orchestrator: bool = False,
        available_tools: Callable[[], list[str]] | None = None,
        wikis_dir_name: str = DEFAULT_WIKIS_DIR,
        wikis_enabled: bool = True,
        cron_service: Any = None,
    ):
        self.workspace = workspace
        self.timezone = timezone
        # La cartella delle wiki e l'interruttore della funzione, dalla config
        # (``config.wiki.wikis_dir`` e ``config.wiki.enabled``): il blocco
        # ``## Wikis`` elenca quel che c'e' in quella cartella, e a funzione
        # spenta non deve nominarla.
        self.wikis_dir_name = wikis_dir_name or DEFAULT_WIKIS_DIR
        self.wikis_enabled = wikis_enabled
        # Callable e non lista: il registry non esiste ancora quando ``AgentLoop``
        # costruisce questo oggetto, e comunque i tool delle Jenny App cambiano
        # a runtime. Chiuderlo su una lista significherebbe pubblicare un
        # inventario vecchio, cioe rifare il difetto che deve chiudere.
        self._available_tools = available_tools
        # Modalita orchestratore: i template ricevono il flag e omettono le
        # istruzioni sui tool che in quello scope non esistono. Un prompt che
        # descrive tool assenti non e solo contesto sprecato: invita il modello a
        # chiamarli.
        self.orchestrator = orchestrator
        # Lo scheduler vivo, per le date in arrivo nei quaderni del diario della
        # chat personale: passato da ``AgentLoop``, ``None`` senza scheduler
        # (test, comandi) — e allora quel blocco non c'è.
        self.cron_service = cron_service
        self.memory = MemoryStore(workspace)
        self.skills = SkillsLoader(workspace, disabled_skills=set(disabled_skills) if disabled_skills else None)
        # Il richiamo per nome (``agent/facts.py``): un catalogo in memoria
        # dell'archivio, costruito in un thread la prima volta che serve.
        self.facts = FactCatalogue(
            workspace, wikis_dir_name=self.wikis_dir_name, extra_stop=(current_bot_name(),),
        )

    def build_system_prompt(
        self,
        channel: str | None = None,
        session_summary: str | None = None,
        workspace: Path | None = None,
        include_memory_recent_history: bool = True,
        session_key: str | None = None,
        available_tools: list[str] | None = None,
        orchestrator: bool | None = None,
        history_floor: int = 0,
        diary_section: str = "",
        views: MutableMapping[str, Any] | None = None,
    ) -> str:
        """Build the system prompt from identity, bootstrap files, memory, and skills.

        ``views`` sono i metadata della sessione, quando il prompt è di una
        conversazione: i pezzi che Jenny stessa cambia mentre parla (``USER.md``,
        la bacheca, l'elenco delle pagine) restano com'erano all'inizio
        (``agent/frozen_view.py``).

        ``available_tools`` sono i tool del *turno*. Passarli esplicitamente e
        l'unico modo perche l'inventario descriva un registry sostituito (Dream,
        il giardiniere) invece di quello del loop; la callable del costruttore resta il
        default per chi un registry per-turno non ce l'ha.

        ``orchestrator`` e per-turno per lo stesso motivo, e per un difetto
        gemello: era un flag del costruttore, quindi Dream e il giardiniere — che girano
        con un registry proprio e con la scrittura come unico mestiere — si
        vedevano recapitare il blocco che dice "non puoi scrivere file, delega
        con ``spawn``". Nessuno dei due ha ``spawn``.
        """
        orchestrating = self.orchestrator if orchestrator is None else orchestrator
        root = workspace or self.workspace
        # Lo stesso predicato del contratto dei tool, anche per l'identita' e la
        # policy di piattaforma: «usa `web_search`», «tutto il codice passa da
        # `python_exec`» arrivavano a un orchestratore che non li ha.
        has = self._tool_predicate(self._resolve_tool_names(available_tools))
        parts = [
            self._get_identity(
                channel=channel,
                workspace=root,
                orchestrating=orchestrating,
                session_key=session_key,
                has=has,
            )
        ]

        # Il posto del turno (``session/places.py``): un quaderno, la chat
        # principale, o nessuno per un lavoro interno. Ogni posto riceve lo
        # stesso blocco, ``agent/place.md``: fino al 26/11/2026 lo aveva solo un
        # quaderno, ed era un altro prompt da quello della chat personale.
        place = self._turn_place(root, session_key)
        now = datetime.now()
        # Dentro la cartella di un quaderno le convenzioni della radice
        # (``output/``, i documenti alla radice) non valgono.
        in_project = place is not None and place.is_notebook
        # La passata del giardiniere e' il caso in cui quella domanda sulla
        # cartella da' la risposta giusta a una domanda diversa. **D11.** Un turno
        # interno non ha uno scope legato, quindi ``root`` e' la radice
        # dell'installazione e ``in_project`` e' falso — ma la sua superficie di
        # scrittura e' ``wikis/<nome>/wiki/`` e nient'altro
        # (``GardenerStore.build_tools``), cioe' le convenzioni del workspace su di
        # lei sono false esattamente come dentro una wiki.
        #
        # Cosa costava, misurato sul prompt vero (25/08): le arrivava
        # ``## Which File a Fact Belongs In``, che dice «``memory/MEMORY.md`` —
        # project context: what is going on, what was decided, what is still open».
        # Detto all'unico attore il cui mestiere e' **produrre** quella roba, e la
        # cui cassetta quel file lo rifiuta: un indirizzo giusto verso una porta
        # chiusa, che in piu' nomina come casa dei fatti decisi di un progetto il
        # file da cui il cancello di Fase 1 li ha appena tolti.
        #
        # Il difetto **registrato** come D11 era un altro blocco
        # (``agent/scheduling.md``) ed era gia' chiuso: quel gate legge i tool del
        # turno, e nella cassetta della passata ``cron`` non c'e'. Si vedeva solo
        # dal fixture di un test che il prompt lo costruiva **senza** i tool —
        # 6.348 caratteri che in produzione non ci sono mai stati.
        is_gardener_pass = is_gardener_session_key(session_key)
        if place is not None:
            with suppress(Exception):  # workspace sincronizzato da una versione precedente
                parts.append(render_template(
                    "agent/place.md",
                    has=has,
                    # Con un piano in corsa la ricerca e' del piano: il paragrafo
                    # «quando un aiutante riporta To research, cerca» si spegne
                    # (sul Titan, 26/10, scavalcava il cancello del driver).
                    plan_running=plan_running_in_session(session_key),
                    # Tenere quel che l'utente dice vale per **questo** turno,
                    # quello in cui c'e' un utente. Un aiutante riceve lo stesso
                    # file con ``capture=False`` (``agent/subagent_prompt.py``).
                    #
                    # **In sola lettura la sezione non si rende affatto**:
                    # misurato sul telefono il 22/08, con la regola presente
                    # l'agente ha provato due volte a scrivere comunque. Dare un
                    # ordine e vietarlo due paragrafi dopo e' un invito a cercare
                    # la scappatoia: meglio non darlo.
                    capture=_turn_is_writable(),
                    **self._place_block_vars(place, views, now),
                ))

        # Il blocco sta **prima** del bootstrap, al contrario di
        # ``agent/scheduling.md``: li' la prosa di sistema deve vincere su un
        # ``AGENTS.md`` vecchio, qui deve perdere. L'``AGENTS.md`` di un
        # progetto e' il posto in cui tu — o Jenny — scrivete come si lavora
        # *in questo* progetto, e un'eccezione scritta li' non serve a niente se
        # la regola generale la segue e la sovrascrive.
        bootstrap = self._load_bootstrap_files(root, place=place, views=views, now=now)
        if bootstrap:
            parts.append(bootstrap)

        # ``output_path`` serve anche in modalità orchestratore, dove l'agente
        # non scrive file: è lui a scrivere i prompt dei subagenti con
        # ``spawn``, quindi è lui a dettare loro la destinazione sbagliata se
        # non la conosce. Da qui l'assenza di guardia sul flag.
        #
        # ``has`` è il gate per-tool, e arriva fin qui perché per tre versioni non
        # c'era: questo template si rendeva intero con il solo flag
        # ``orchestrator``, che dice come si lavora e non quali tool esistono. Chi
        # lo pagava era Dream (``orchestrator=False``, quattro tool in tutto), che
        # si prendeva le sezioni su ``python_exec``, ``grep``, i tool web,
        # ``download_file`` e ``message`` — ~6 kB di istruzioni su tool assenti, e
        # non solo contesto sprecato: fra quelle righe c'era "deleting is the one
        # file operation that needs ``python_exec``", detta all'unico agente a cui
        # ``dream_review.md`` chiede di cancellare e che ``python_exec`` non ce
        # l'ha.
        #
        # Stessa semantica del gate di ``agent/scheduling.md`` poco sotto: ``None``
        # vuol dire "non lo so" (nessun registry per-turno, nessuna callable), non
        # "il tool non c'è", e in quel caso ``has`` è vera per tutto — il prompt
        # resta byte-identico a quello di prima.
        tool_names = self._resolve_tool_names(available_tools)
        parts.append(render_template(
            "agent/tool_contract.md",
            orchestrator=orchestrating,
            has=self._tool_predicate(tool_names),
            output_path=str(get_output_path(_absolute_workspace(root))),
            # Due sezioni di quel template parlano del workspace come se fosse
            # sempre la cartella di lavoro: ``output/`` come destinazione di quel
            # che si produce, e i quattro documenti alla radice. Dentro una wiki
            # sono due affermazioni false, e la prima e' quella che ha spedito il
            # file di prova in ``wikis/<nome>/output/``. La pianta giusta la dice
            # ``agent/project.md``, quindi qui quelle due sezioni si spengono
            # invece di essere riscritte: un solo proprietario per regola.
            # v. ``is_gardener_pass``: l'unione, perche' la domanda di questo
            # flag non e' «dove sono» ma «le convenzioni della radice valgono per
            # me», e per la passata la risposta e' no in entrambi i sensi.
            project=in_project or is_gardener_pass,
        ))

        # Dove va un lavoro per dopo: un job del cron, `reminder` o `monitor`. Era
        # nel template di ``AGENTS.md``, cioè in un file che si crea al primo
        # avvio e non si aggiorna mai più — su un telefono aggiornato da mesi
        # restava il testo della versione in cui era stato installato.
        #
        # Guardia sul tool e non sul modo: l'orchestratore `cron` ce l'ha
        # (``CronTool._scopes``), Dream no (``build_dream_tools``), e
        # fin qui si vedevano recapitare l'istruzione di schedulare con un tool
        # che il loro registry non contiene — lo stesso difetto che il parametro
        # `orchestrator` per-turno è nato per chiudere. ``None`` vuol dire "non
        # lo so" (nessun registry per-turno, nessuna callable), non "il tool non
        # c'è": si rende, come faceva ``AGENTS.md``.
        #
        # La posizione è dopo il blocco di bootstrap, e non è cosmesi: v.
        # ``_render_tool_inventory``, la prosa più vicina alla fine è quella che
        # il modello segue quando due istruzioni si contraddicono. Su
        # un'installazione dove l'utente ha scritto *sopra* il vecchio testo di
        # sistema — l'unico caso che nessuna migrazione può raggiungere — è la
        # sola cosa che decide la contraddizione dalla parte giusta.
        if tool_names is None or _CRON_TOOL_NAME in tool_names:
            # v. ``_render_tool_inventory``: workspace di una versione
            # precedente, dove questo template non è ancora stato estratto.
            with suppress(Exception):
                parts.append(render_template("agent/scheduling.md"))

        # Sola lettura: **una riga nel prompt qui se la guadagna**, al contrario
        # del rifiuto dei promemoria (passo 3), che sta solo nel tool. Il
        # criterio è lo stesso e decide al contrario: una regola merita spazio
        # nel blocco quando ci sbatteresti addosso di continuo e ti costringe a
        # ripianificare. Un promemoria è raro e sta in piedi da solo; scrivere è
        # quel che si fa a ogni turno, e scoprirlo a metà lavoro butta la
        # chiamata *e* il piano.
        #
        # Sta in fondo, come ``agent/scheduling.md`` e per la stessa ragione: è
        # la prosa più vicina alla fine a decidere le contraddizioni, e questa
        # deve vincere su qualunque istruzione più su che dica di scrivere —
        # comprese quelle di un ``AGENTS.md`` di progetto.
        if not _turn_is_writable():
            with suppress(Exception):  # workspace sincronizzato da una versione precedente
                parts.append(render_template("agent/readonly.md"))

        if orchestrating:
            # ``phone``: le mani sulle altre app sono dell'orchestratore, non di
            # un aiutante. Va detto qui, perché questo template dice «i tuoi
            # strumenti leggono e trovano» e «tutto il resto è uno spawn», ed è
            # l'ultima prosa del prompt: senza la riga, il telefono sarebbe
            # l'unica cosa che l'orchestratore fa da sé senza che nessuno glielo
            # dica.
            parts.append(render_template(
                "agent/orchestrator.md", phone=self._tool_predicate(tool_names)("phone_do"),
            ))

        # Il blocco memoria ha due sottosezioni con due proprietari distinti:
        # "Long-term Memory" (MEMORY.md, scritto da Dream) e "Wikis" (l'elenco
        # delle wiki, letto dal disco). Vanno composte in modo
        # indipendente: annidare la seconda dentro la guardia della prima
        # farebbe sparire l'elenco ogni volta che MEMORY.md è ancora il
        # template intatto. Heading unico e ordine fisso tengono stabile il
        # prefisso del prompt per la cache del provider.
        memory_sections: list[str] = []
        # Le due specie che non ricevono ``MEMORY.md`` intero, calcolate una volta
        # perche' il cancello della rubrica qui sotto chiede le stesse due.
        is_project = session_kind(session_key or "") == "project"
        is_gardener = is_gardener_pass
        memory = self.memory.get_memory_context()
        if memory and not self._is_template_content(self.memory.read_memory(), "memory/MEMORY.md"):
            # ``MEMORY.md`` **non** e' identita', misurato e non dedotto: contate
            # una per una, le sue voci servono ognuna a **un** progetto — un
            # server a una wiki, un agente interno a un'altra, il repo a una
            # terza — piu' un residuo che non serve a nessuna. Cioe' e'
            # l'inventario di «dove altro lavori», la categoria che la riga di
            # confine chiude, e non «chi sei», che resta in ``SOUL.md`` e
            # ``USER.md`` (:attr:`_IDENTITY_FILES`, sempre dalla radice
            # dell'installazione, per **ogni** specie di sessione: quella meta'
            # del confine questo cancello non la tocca).
            #
            # E un fatto che serve a un progetto ha gia' una casa: la wiki di quel
            # progetto, o il suo ``AGENTS.md``. Spingerlo in **tutti** i progetti
            # e' broadcast, ed e' costato piu' che il posto che occupa: misurato
            # il 24/08 su una chat di progetto, zero voci utili su undici e due
            # dannose — una falsa (un progetto dichiarato chiuso mentre la
            # conversazione lo riapriva) e una che ha fatto inventare al turno un
            # collegamento che l'utente non aveva mai nominato.
            #
            # **Per il giardiniere l'argomento e' piu' forte e non dipende da
            # quella misura**: i suoi quattro tool di lettura hanno
            # ``allowed_dir = wikis/<nome>`` (``GardenerStore.build_tools``),
            # quindi la sua cassetta quel file lo **rifiuta** — il contesto gli
            # spingeva dentro cio' che il suo confinamento gli vieta di aprire, e
            # ``agent/gardener.md`` gli dice «work only from those». Togliendolo,
            # prompt e cassetta dicono la stessa cosa.
            #
            # Il branching per specie di sessione nel percorso di prompt piu'
            # condiviso che c'e' era la cautela da pesare: e' gia' pagata cinque
            # righe sotto, dall'elenco delle wiki. Questo estende un ``if``, non ne apre uno.
            if not (is_project or is_gardener):
                memory_sections.append(memory)
            elif is_project:
                # Non al giardiniere: v. la docstring del metodo.
                memory_sections.append(self.memory.get_memory_pointer_context())
        # L'elenco delle wiki, reso dal disco a ogni build — e **solo nella chat
        # personale**. Li' e' portante: un indice che nessuno sa esistere non
        # viene mai aperto. Dentro un progetto risponde a una domanda gia'
        # risposta — il progetto l'hai scelto tu prima che il turno cominciasse —
        # ed elenca gli altri soggetti, cioe' la versione di lato della fuga che
        # il confine dei progetti chiude (v. il confine del passo 1).
        #
        # Chiuso sulla **sessione** e non sulla cartella: la domanda e' "chi sta
        # parlando", non "dove si lavora". ``MEMORY.md`` qui sopra segue la
        # stessa regola — chi sei viaggia, dove altro lavori no — e cio' che
        # viaggia comunque sono ``SOUL.md`` e ``USER.md``.
        #
        # **E vale anche per il giardiniere** (T7.8), che non e' una
        # conversazione ma ha lo stesso mestiere ristretto: la sua cassetta legge
        # dentro **un** progetto e scrive solo in ``wikis/<nome>/wiki/``
        # (``GardenerStore.build_tools``), e ``agent/gardener.md`` gli dice «you
        # are the gardener of one project». Un elenco di posti che i **suoi**
        # tool non possono aprire, davanti a una passata la cui regola 3 e' «una
        # pagina che nomina una cosa che ha una pagina sua la linka», e' un
        # invito a sbagliare. Il template non nomina l'elenco in nessun punto,
        # quindi togliergliela non lascia una promessa scoperta (T6.12).
        if not is_gardener:
            wikis_block = self._get_wikis_context(drawers=has("note"),
                                                  move=has("suggest_notebook"))
            if wikis_block:
                memory_sections.append(wikis_block)
        # Terza sottosezione, e la piu' economica: una riga che dice che il tier
        # freddo esiste. Senza, l'archivio della fase 2 sarebbe indistinguibile
        # da una cancellazione dal punto di vista di chi deve rispondere — ed e'
        # la stessa ragione per cui l'elenco delle wiki sta qui sopra.
        archive = self.memory.get_archive_context()
        if archive:
            memory_sections.append(archive)
        if memory_sections:
            parts.append("# Memory\n\n" + "\n\n".join(memory_sections))

        always_skills = self.skills.get_always_skills()
        if always_skills:
            always_content = self.skills.load_skills_for_context(always_skills)
            if always_content:
                parts.append(f"# Active Skills\n\n{always_content}")

        hidden_skills = set(always_skills)
        if orchestrating and has("spawn"):
            # Chi delega non legge la guida del subagent che fa il lavoro: la
            # seguirebbe al suo posto (v. ``SkillsLoader.get_helper_skills``).
            hidden_skills |= self.skills.get_helper_skills()
        skills_summary = self.skills.build_skills_summary(exclude=hidden_skills)
        if skills_summary:
            parts.append(render_template("agent/skills_section.md", skills_summary=skills_summary))

        from jenny.apps.summary import build_apps_summary

        # Le app stanno nell'installazione, non nella cartella del turno: in un
        # quaderno si elencano quelle posate sulla sua bacheca (che la chat puo'
        # usare) e, per nome, le altre.
        notebook = place.root if in_project and place is not None else None
        apps_summary = build_apps_summary(self.workspace, notebook_root=notebook)
        if apps_summary:
            parts.append(render_template("agent/apps_section.md", apps_summary=apps_summary,
                                         has=has))

        if diary_section:
            # La vista congelata del diario (``jenny/agent/diary.py``): la costruisce
            # ``build_messages``, che ha la sessione, e qui entra com'e'.
            parts.append(diary_section)

        if include_memory_recent_history:
            # Due pavimenti, e vince il più alto. Quello di Dream dice «queste
            # voci non sono ancora entrate nella memoria di lungo periodo»;
            # ``history_floor`` dice «questa sessione è stata azzerata qui», ed è
            # l'unico che sa che la conversazione a cui quelle voci si
            # riferiscono l'utente l'ha buttata (v.
            # ``memory.HISTORY_FLOOR_METADATA_KEY``).
            entries = self.memory.read_recent_history_for_prompt(
                since_cursor=max(self.memory.get_last_dream_cursor(), history_floor),
                session_key=session_key,
            )
            if entries:
                capped = entries[-self._MAX_RECENT_HISTORY:]
                history_text = self._render_recent_history(capped)
                parts.append("# Recent History\n\n" + history_text)

        if session_summary:
            parts.append(f"[Archived Context Summary]\n\n{session_summary}")

        if inventory := self._render_tool_inventory(available_tools, orchestrating):
            parts.append(inventory)

        return "\n\n---\n\n".join(parts)

    @classmethod
    def _render_recent_history(cls, entries: Sequence[Mapping[str, Any]]) -> str:
        """Il blocco «Recent History», dentro ``_MAX_HISTORY_TOKENS`` e dal fondo.

        Si riempie **dalle voci più nuove** e a voci intere.
        Il taglio stava sul testo intero, dalla fine: oltre il tetto il
        blocco teneva le voci più vecchie e buttava quelle appena scritte, cioè
        proprio quel che esiste per portare — cosa è successo da quando Dream è
        passato l'ultima volta. Solo la più nuova, se da sola supera il tetto, si
        tronca: una voce a metà vale più di un blocco vuoto.
        """
        budget = cls._MAX_HISTORY_TOKENS * CHARS_PER_TOKEN
        lines: list[str] = []
        used = 0
        for entry in reversed(entries):
            line = f"- [{entry['timestamp']}] {entry['content']}"
            cost = len(line) + (1 if lines else 0)
            if used + cost > budget:
                if not lines:
                    lines.append(truncate_text_to_tokens(line, cls._MAX_HISTORY_TOKENS))
                break
            lines.append(line)
            used += cost
        return "\n".join(reversed(lines))

    @staticmethod
    def _tool_predicate(tool_names: list[str] | None) -> Callable[[str], bool]:
        """``has('python_exec')`` per i template, chiuso sui nomi di questo turno.

        Una funzione e non un insieme passato al template: Jinja2 su un ``in`` con
        una variabile assente non solleva, la valuta falsa — cioè un errore di
        battitura nel nome della variabile spegnerebbe in silenzio ogni sezione
        del contratto. Una callable mancante invece fa fallire il render, e un
        render fallito lo si vede.

        ``None`` (nessun registry per-turno e nessuna callable) vuol dire "non lo
        so" e risponde sì a tutto: un percorso che non sa quali tool ha deve
        vedere il contratto intero, non zero sezioni. Stessa scelta del gate di
        ``agent/scheduling.md``.
        """
        if tool_names is None:
            return lambda _name: True
        available = set(tool_names)
        return lambda name: name in available

    def _resolve_tool_names(self, available_tools: list[str] | None) -> list[str] | None:
        """I nomi del turno se ci sono, altrimenti quelli del loop."""
        if available_tools is not None:
            return sorted(available_tools)
        if self._available_tools is None:
            return None
        try:
            return sorted(self._available_tools())
        except Exception:
            return None

    def _render_tool_inventory(
        self, available_tools: list[str] | None = None, orchestrating: bool | None = None,
    ) -> str | None:
        """L'elenco autoritativo dei tool, in coda a tutto il resto.

        Un prompt e cucito da pezzi scritti in momenti diversi — identita,
        contratto dei tool, skill, documenti dell'utente — e nessuno di quei
        pezzi sa quali tool esistono davvero in questo processo. Bastano due
        frasi in disaccordo per farne vincere una a caso: e successo con
        ``grep``, che il contratto dichiarava assente e una skill mostrava in
        cinque esempi.

        Sta in fondo perche la prosa piu vicina alla fine e quella che il
        modello segue quando due istruzioni si contraddicono, e viene dal
        registry perche una lista scritta a mano invecchierebbe come tutte le
        altre.
        """
        names = self._resolve_tool_names(available_tools)
        if not names:
            return None
        try:
            return render_template(
                "agent/tool_inventory.md",
                tool_names=names,
                orchestrator=self.orchestrator if orchestrating is None else orchestrating,
                strip=True,
            )
        except Exception:
            # Workspace di una versione precedente, dove questo template non e
            # ancora stato estratto: si perde l'inventario, non il prompt.
            return None

    def _get_wikis_context(self, drawers: bool = False, move: bool = False) -> str:
        """Il blocco ``## Wikis``: nome e scope di ogni wiki, letti dal disco.

        **Il prompt conosce le wiki per nome e scope; il contenuto si legge.** E'
        l'invariante che sostituisce la rubrica compilata da un modello: quel che
        vale di quella rubrica — l'elenco — era il suo *input*, calcolato qui in
        Python e ricopiato dal modello ogni sei ore. Reso a ogni build e' piu'
        fresco (una wiki creata un minuto fa c'e' gia') e non ha uno stato che
        possa restare indietro.

        Tre scelte, e la ragione di ognuna:

        - **Niente conteggio pagine.** Costerebbe una camminata su ``wiki/`` per
          wiki per turno (12 ms su undici wiki, misurato per il giardiniere); il
          blocco deve essere piatto nel numero di pagine, come la riga
          dell'archivio. Quel che si legge e' una ``listdir`` piu' un ``AGENTS.md``
          per wiki.
        - **Lo scope mancante si stampa cosi' com'e'** — ``(no scope set)``. E' il
          sintomo che fa riempire ``summary:``: una wiki la cui riga non basta a
          decidere se aprirla e' una wiki da spezzare o da descrivere, e
          nasconderlo rimetterebbe al riparo esattamente il calderone che questo
          blocco esiste per rendere visibile.
        - **Ordine alfabetico** (lo da' gia' ``discover_wikis``): il blocco cambia
          solo quando cambia una wiki, e il prefisso del prompt resta stabile per
          la cache del provider.

        Stringa vuota se la funzione e' spenta, se la cartella non c'e' o e'
        vuota: un blocco che dice «nessuna wiki» e' costo senza informazione.
        """
        if not self.wikis_enabled:
            return ""
        try:
            roots = discover_wiki_roots(self.workspace / self.wikis_dir_name)
        except OSError:
            return ""
        if not roots:
            return ""
        lines = [f"- **{name}** — {read_wiki_scope(root)}" for name, root in roots.items()]
        body = _WIKIS_BLOCK_LEAD.format(wikis_dir=self.wikis_dir_name) + "\n" + "\n".join(lines)
        block = "## Wikis\n" + truncate_text_to_tokens(body, _WIKIS_BLOCK_MAX_TOKENS)
        if drawers:
            block += "\n\n" + _WIKIS_BLOCK_DRAWERS
        if move:
            block += " " + _WIKIS_BLOCK_MOVE if drawers else "\n\n" + _WIKIS_BLOCK_MOVE
        return block

    def _get_identity(
        self,
        channel: str | None = None,
        workspace: Path | None = None,
        orchestrating: bool | None = None,
        session_key: str | None = None,
        has: Callable[[str], bool] | None = None,
    ) -> str:
        """Get the core identity section.

        **Due radici, come in :meth:`_load_bootstrap_files`.** ``workspace_path``
        e' la cartella del turno — quella del progetto, quando la sessione ne ha
        uno legato — ma ``memory/``, ``history.jsonl`` e ``skills/`` stanno
        nell'installazione e basta: composti su ``workspace_path`` erano tre
        percorsi **falsi** nelle prime dieci righe del prompt di ogni turno di
        progetto (``.../wikis/<nome>/memory/MEMORY.md``, ``.../wikis/<nome>/skills``).
        Era il resto del lavoro dell'1.2, che aveva sdoppiato la radice dei file
        di bootstrap e non questa. Fuori da un progetto le due radici coincidono
        e il prompt resta byte-identico.

        **E l'elenco dei tre non si rende affatto per il giardiniere.** Quel
        passaggio non e' una conversazione con una radice diversa: i suoi quattro
        tool di lettura hanno ``allowed_dir = wikis/<nome>``
        (``GardenerStore.build_tools``), quindi quei percorsi la sua cassetta li
        **rifiuta** — sono tre indirizzi giusti verso porte chiuse, nelle prime
        dieci righe del prompt, davanti a un attore il cui template gli dice
        «work only from those». Trovato il 25/08 scrivendo il test di un'altra
        correzione, non da un difetto osservato: e' la stessa incoerenza fra
        cassetta e prompt che il cancello di ``MEMORY.md`` ha chiuso, in un blocco
        diverso, e precedeva quel lavoro.

        **La riga ``Your workspace is at:`` resta**, ed e' la parte che va letta
        prima di "semplificare" togliendo tutto il blocco: per la passata quella
        radice e' *vera*, perche' e' la base su cui si risolvono i suoi percorsi
        relativi — quelli che il suo prompt le insegna a scrivere come
        ``wikis/<nome>/...``. Toglierla romperebbe la scrittura invece di stringere
        una lettura.

        **Chiuso sul giardiniere e su nessun altro**, perche' il ragionamento e'
        per attore e non per specie: Dream monta ``allowed_dir=workspace``
        (l'installazione) piu' ``skills/``, un
        subagent ha la radice di lettura dell'installazione (T4.5), e una
        conversazione di progetto legge ovunque per contratto di
        ``agent/project.md``. Per tutti quelli i tre percorsi sono raggiungibili, e
        per la chat personale sono anche l'unico posto in cui ``history.jsonl`` e'
        nominato.
        """
        root = workspace or self.workspace
        workspace_path = str(_absolute_workspace(root))
        runtime = f"Android, Python {platform.python_version()}"
        # Il nome che l'utente le ha dato (``agents.defaults.bot_name``), riletto
        # a ogni prompt: lo si cambia da Impostazioni e vale dal turno dopo, senza
        # riavvio. Col nome di default il template non aggiunge niente, e il
        # prompt resta byte-identico a prima.

        has = has or (lambda _name: True)
        return render_template(
            "agent/identity.md",
            workspace_path=workspace_path,
            install_path=str(_absolute_workspace(self.workspace)),
            runtime=runtime,
            platform_policy=render_template("agent/platform_policy.md", has=has),
            has=has,
            channel=channel or "",
            orchestrator=self.orchestrator if orchestrating is None else orchestrating,
            installation_files=not is_gardener_session_key(session_key),
            bot_name=current_bot_name(),
        )

    @staticmethod
    def _build_runtime_context(
        channel: str | None,
        chat_id: str | None,
        timezone: str | None = None,
        sender_id: str | None = None,
        supplemental_lines: Sequence[str] | None = None,
    ) -> str:
        """Build untrusted runtime metadata block appended after user content."""
        lines = [f"Current Time: {current_time_str(timezone)}"]
        if channel and chat_id:
            lines += [f"Channel: {channel}", f"Chat ID: {chat_id}"]
        if sender_id:
            lines += [f"Sender ID: {sender_id}"]
        if supplemental_lines:
            lines.extend(supplemental_lines)
        return ContextBuilder._RUNTIME_CONTEXT_TAG + "\n" + "\n".join(lines) + "\n" + ContextBuilder._RUNTIME_CONTEXT_END

    def _turn_place(self, root: Path, session_key: str | None) -> Place | None:
        """Il posto di un prompt: un quaderno, la chat principale, o ``None``.

        Un quaderno si riconosce dalla **cartella** del turno, perché chi ne ha
        bisogno è anche un aiutante, che riceve la cartella e la chiave di
        sessione non ce l'ha. La chat principale dalla **sessione**: la sua
        cartella è la radice, dove lavora anche chi la chat principale non è (un
        promemoria personale, un passaggio interno) e non ha un posto.
        """
        if root != self.workspace:
            by_path = place_of_path(self.workspace, root)
            if by_path is not None and by_path.is_notebook and by_path.exists:
                return by_path
            # Una cartella da quaderno fuori da ``wikis/`` (uno scope scelto a mano).
            here = Place(kind="notebook", name=root.name, workspace=self.workspace,
                         root=root, work_root=root)
            if here.exists:
                return here
        by_session = place_of_session(self.workspace, session_key)
        return by_session if by_session is not None and by_session.is_main else None

    def _place_block_vars(
        self, place: Place, views: MutableMapping[str, Any] | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Le variabili con cui ``agent/place.md`` dice dove si è e cosa c'è.

        **Un posto solo che le nomina, perché il template ha due chiamanti**:
        l'agente principale (``build_system_prompt``) e un aiutante
        (``SubagentManager._build_subagent_prompt``). Jinja valuta falso un
        ``{% if %}`` su una variabile assente, quindi una sezione non alimentata
        sparisce in silenzio: il cancello è
        ``tests/agent/test_place_block_is_fed.py``, che confronta i nomi che il
        template dichiara con quelli che questo metodo passa.

        **Le pagine non entrano più** (dal 26/11/2026): entravano intere, fino a
        seimila caratteri a turno, ed è da lì che venivano il tetto per pagina,
        la regola di divisione e la mappa da potare. In mano resta l'indice — una
        riga per scheda, o l'elenco delle pagine dove non c'è bacheca — e le
        pagine si aprono quando servono.

        *views* sono i metadata della sessione: la vista locale resta ferma per
        la conversazione (``agent/frozen_view.py``). Senza, si legge dal disco.
        """
        when = now or datetime.now()
        board = ""
        whole = ""
        if place.is_notebook:
            # Il fuso lo sa il costruttore: il blocco non rilegge la config.
            board = _read_project_board(place.root, self.timezone)
            whole = _read_project_notebook_line(place.root, self.timezone)
        pages, more = ("", 0) if board else _page_index(place)
        return {
            "place_kind": place.kind,
            "place_name": place.name,
            "place_path": str(_absolute_workspace(place.root)),
            "pages_path": str(_absolute_workspace(place.pages_dir)),
            # La bacheca del quaderno: una riga per scheda, il suo «in breve»,
            # l'attesa più vicina, il segnale (``jenny/board/context_block.py``).
            "place_board": frozen(views, "board", board, now=when),
            # I promemoria e i cron di tutto il quaderno, non legati a una scheda.
            "place_board_notebook": frozen(views, "board_notebook", whole, now=when),
            # Dove non c'è una bacheca con delle schede: l'elenco delle pagine.
            "place_pages": frozen(views, "pages", pages, now=when),
            "place_pages_more": more if pages else 0,
        }

    def _load_bootstrap_files(
        self, workspace: Path | None = None, *, place: Place | None = None,
        views: MutableMapping[str, Any] | None = None, now: datetime | None = None,
    ) -> str:
        """Load all bootstrap files from workspace.

        **In un quaderno le istruzioni sono due** (dal 26/11/2026): quelle
        generali — l'``AGENTS.md`` della radice, le preferenze che valgono
        ovunque — e quelle del quaderno, **dopo**, perché dove si contraddicono
        vince il quaderno. Prima il secondo sostituiva il primo, e una preferenza
        scritta per tutto non valeva più appena si entrava in un quaderno.

        ``USER.md`` resta fermo per la conversazione (*views*,
        ``agent/frozen_view.py``): una nota su di te presa in questo turno non
        deve cambiare il prefisso in cache di chi l'ha presa.

        Un file di bootstrap ancora identico al template che il primo avvio ha
        copiato nel workspace non è roba scritta dall'utente, e finora entrava
        nel prompt come se lo fosse — mentre ``MEMORY.md`` ha la sua guardia
        (``_is_template_content``, sopra). Qui però la risposta giusta non è la
        stessa per tutti e tre, perché i tre template non sono la stessa cosa:
        vedi ``_BOOTSTRAP_SKIP_IF_TEMPLATE``.

        **Due radici, non una.** ``workspace`` e' la cartella del turno — quella
        del progetto, quando la sessione ne ha uno legato — e da li' viene
        ``AGENTS.md``, che e' le istruzioni di *quel* posto. L'identita'
        (:attr:`_IDENTITY_FILES`) viene invece sempre dalla radice
        dell'installazione: e' chi e' Jenny e chi e' l'utente, e non cambia
        perche' si sta lavorando dentro una cartella diversa. Senza scope legato
        le due radici coincidono e non cambia niente.

        **Questa e' la meta' del confine che vale in un verso solo** (T7.8, e
        prima T7.1). Un progetto non entra nel diario personale — un imbuto solo,
        ``MemoryStore.append_history`` — mentre l'identita' esce *sempre* da qui,
        anche verso una passata interna il cui unico posto scrivibile e'
        ``wikis/<nome>/wiki/``. Non e' una dimenticanza: e' la riga «chi sei
        viaggia, dove altro lavori no», e quel che si chiude sulla sessione e'
        l'inventario fra progetti (l'elenco delle wiki, e la coda di
        ``read_recent_history_for_prompt``), non i tre file di identita'. Chi
        arriva qui pensando di simmetrizzare il confine tenga presente
        che togliere l'identita' a un attore vuol dire
        filarci la specie di sessione dentro il percorso di prompt piu'
        condiviso che c'e', e lasciare l'unico attore senza identita' a scrivere
        pagine che l'utente legge.
        """
        parts = []
        project_root = workspace or self.workspace
        in_notebook = place is not None and place.is_notebook

        for filename in self.BOOTSTRAP_FILES:
            # Il ramo si sceglie sul **nome**, non sulla radice: senza uno scope
            # legato le due radici sono lo stesso oggetto, e una guardia
            # sull'identita' del path mandava anche ``SOUL.md`` e ``USER.md``
            # dentro la ricerca del file di istruzioni — cioe' via dal prompt.
            if filename in self._IDENTITY_FILES:
                file_path = self.workspace / filename
            else:
                if in_notebook:
                    general = self._general_instructions()
                    if general:
                        parts.append(general)
                file_path = self._instructions_file(project_root, notebook=in_notebook)
            if file_path is None or not file_path.exists():
                continue
            # Il nome vero del file letto, che dentro una wiki puo' essere
            # ``CLAUDE.md``: sotto un nome che sul disco non c'e', ogni ``edit``
            # che il modello prova manca il bersaglio.
            filename = file_path.name
            try:
                # ``errors="replace"``: un byte non UTF-8 in ``USER.md`` (file
                # copiato via adb, backup di un altro device) non deve spegnere
                # ogni turno dell'installazione — i tre file di identita' si
                # leggono per ogni specie di sessione. Stessa scelta gia' fatta
                # per la mappa della wiki in ``_wiki_index_text``.
                content = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                logger.warning("Bootstrap file {} is unreadable, skipped: {}", file_path, exc)
                continue
            if not content.strip():
                # File esistente ma senza contenuto: un heading con sotto il
                # nulla, pagato a ogni turno e senza nemmeno dire cosa manca.
                # Non è ipotetico: ``agent/dream_review.md`` ordina di
                # cancellare "l'introduzione che spiega a cosa serve il file",
                # e il template di ``USER.md`` è fatto solo di quella — una
                # revisione che lo esegue alla lettera lascia il file vuoto.
                #
                # La guardia sta *prima* di ``_is_template_content`` perché
                # quel confronto legge il vuoto in due modi opposti a seconda
                # di com'è il template bundled: oggi ``False`` (vuoto = scritto
                # dall'utente, ramo che lo inietta nudo), e ``True`` appena un
                # template bundled diventa vuoto a sua volta (ramo che lo
                # etichetta come default intatto, avviso senza testo sotto).
                # Qui a monte le due letture sono entrambe innocue: comunque la
                # si legga, un file vuoto nel prompt non ci entra.
                continue
            if filename == self.memory.user_file.name:
                content = frozen(views, "user", content, now=now or datetime.now())
            if not self._is_template_content(content, filename):
                heading = (f"## {filename} — this notebook's own; where it disagrees with the "
                           "general one above, this wins"
                           if in_notebook and filename not in self._IDENTITY_FILES
                           else f"## {filename}")
                parts.append(f"{heading}\n\n{content}")
                continue
            if filename in self._BOOTSTRAP_SKIP_IF_TEMPLATE:
                continue
            parts.append(f"## {filename}\n\n{self._BOOTSTRAP_TEMPLATE_NOTICE}\n\n{content}")

        return "\n\n".join(parts) if parts else ""

    def _general_instructions(self) -> str:
        """L'``AGENTS.md`` della radice, per il prompt di un quaderno; ``""`` se non dice niente."""
        path = self.workspace / WIKI_SCHEMA_FILENAME
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        if not content.strip() or self._is_template_content(content, WIKI_SCHEMA_FILENAME):
            return ""
        return f"## {WIKI_SCHEMA_FILENAME} — general, valid everywhere\n\n{content}"

    def _instructions_file(self, root: Path, *, notebook: bool = False) -> Path | None:
        """Il file di istruzioni di ``root``: ``AGENTS.md``, e nient'altro.

        Il ripiego sul nome vecchio e' stato tolto nel **7.5**: la migrazione
        rinomina le wiki a ogni avvio (``utils/wiki_migration.py``), quindi due
        nomi accettati qui sarebbero due nomi da tenere allineati per sempre in
        quattro lettori.

        Resta il caso in cui l'utente continua a modificare il file col nome
        vecchio senza accorgersi che non entra piu' nel prompt: lo si dice, ed e'
        l'unico segnale che lo distingue da un file inerte.
        """
        if not notebook:
            return root / WIKI_SCHEMA_FILENAME
        leftover = root / LEGACY_WIKI_SCHEMA_FILENAME
        if leftover.is_file():
            logger.warning(
                "{}: {} is still there — it does not enter the prompt, and the migration "
                "renames it on the next start", root, leftover.name,
            )
        return wiki_schema_file(root)

    @staticmethod
    def _is_template_content(content: str, template_path: str) -> bool:
        """Check if *content* is identical to a bundled template (user hasn't customized it).

        "Bundled" include le versioni ritirate: quello che si vuole sapere qui
        è se il file l'ha scritto l'utente, e un template che spediva una
        release fa non l'ha scritto più di quello di oggi (v.
        ``_RETIRED_TEMPLATE_DIGESTS``).

        La normalizzazione dei due lati sta in ``normalized_template_text``, con
        la riscrittura del boot: un BOM UTF-8 sopravvive a ``strip()`` e faceva
        smettere di combaciare un template che l'utente non ha mai scritto.
        """
        stripped = normalized_template_text(content)
        tpl = load_bundled_template(template_path)
        if tpl is not None and stripped == normalized_template_text(tpl):
            return True
        retired = _RETIRED_TEMPLATE_DIGESTS.get(template_path)
        if not retired:
            return False
        return template_digest(content) in retired

    def build_messages(
        self,
        history: list[dict[str, Any]],
        current_message: str,
        media: list[str] | None = None,
        channel: str | None = None,
        chat_id: str | None = None,
        current_role: str = "user",
        sender_id: str | None = None,
        session_summary: str | None = None,
        session_metadata: Mapping[str, Any] | None = None,
        current_runtime_lines: Sequence[str] | None = None,
        workspace: Path | None = None,
        include_memory_recent_history: bool = True,
        session_key: str | None = None,
        available_tools: list[str] | None = None,
        orchestrator: bool | None = None,
        board_since: str | None = None,
        recall_names: bool = False,
    ) -> list[dict[str, Any]]:
        """Build the complete message list for an LLM call.

        ``board_since`` is when the conversation last moved (its last persisted
        message): in a notebook, what the user pinned on the board after that is
        said in this turn.

        ``recall_names`` turns on the recall by name (``agent/facts.py``): only
        the user's own turn sets it, never a helper's result or an internal run.
        """
        root = workspace or self.workspace
        extra: list[str] = []
        if current_runtime_lines:
            extra.extend(line for line in current_runtime_lines if line)
        diary = self._diary_turn(session_key, session_metadata, history) \
            if include_memory_recent_history else None
        if diary is not None:
            extra.extend(diary.new_lines)
        # In un quaderno, il cassetto della scheda di cui si parla: qui e non nel
        # prompt di sistema, che e' il prefisso in cache e non deve dipendere
        # dal messaggio.
        if current_role == "user":
            extra.extend(_board_turn_lines(
                self._turn_place(root, session_key), current_message, board_since,
                self.timezone))
        if recall_names and current_role == "user":
            extra.extend(self._fact_recall_lines(
                session_key, current_message, history,
                diary.section if diary is not None else "",
            ))
        runtime_ctx = self._build_runtime_context(
            channel,
            chat_id,
            self.timezone,
            sender_id=sender_id,
            supplemental_lines=extra or None,
        )
        user_content = self._build_user_content(current_message, media)

        # Merge runtime context and user content into a single user message
        # to avoid consecutive same-role messages that some providers reject.
        # Runtime context is appended to keep the user-content prefix stable
        # for prompt-cache hits (the context changes every turn due to time).
        # Il blocco non si toglie piu' dopo: la riga di storia ricorda il testo
        # com'e' partito (``SENT_CONTENT_META``) e il turno dopo lo rimanda
        # uguale, cosi' la cache arriva fino in fondo al turno prima.
        if isinstance(user_content, str):
            merged = f"{user_content}\n\n{runtime_ctx}"
        else:
            merged = user_content + [{"type": "text", "text": runtime_ctx}]
        messages = [
            {
                "role": "system",
                "content": self.build_system_prompt(
                    channel=channel,
                    session_summary=session_summary,
                    workspace=root,
                    include_memory_recent_history=include_memory_recent_history,
                    session_key=session_key,
                    available_tools=available_tools,
                    orchestrator=orchestrator,
                    history_floor=_history_floor(session_metadata),
                    diary_section=diary.section if diary is not None else "",
                    views=(session_metadata if isinstance(session_metadata, MutableMapping)
                           else None),
                ),
            },
            *history,
        ]
        if messages[-1].get("role") == current_role:
            last = dict(messages[-1])
            last["content"] = merge_message_content(last.get("content"), merged)
            messages[-1] = last
            return messages
        messages.append({"role": current_role, "content": merged})
        return messages

    def _fact_recall_lines(self, session_key: str | None, message: str,
                           history: Sequence[Mapping[str, Any]], diary_section: str) -> list[str]:
        """Le formulazioni archiviate che il messaggio richiama per nome, con la testa.

        Solo nella chat personale e in quella di un quaderno: mai un turno
        interno (cron, Dream, giardiniere, aiutanti, altre Jenny). In un quaderno
        solo quel che veniva da ``USER.md`` — chi sei viaggia, dove altro lavori
        no — con l'avviso di non metterlo nel journal. Un catalogo non pronto, o
        che solleva, costa le righe e mai il turno.
        """
        if not session_key or not message:
            return []
        kind = session_kind(session_key)
        personal = kind == "personal"
        if kind not in ("personal", "project"):
            return []
        try:
            if self.facts.stale():
                self.facts.refresh_async()
                self.facts.wait(WAIT_FOR_REBUILD_S)
            if not self.facts.ready or blocks_in_history(history) >= MAX_BLOCKS_IN_HISTORY:
                return []
            files = [self.memory.read_file(self.memory.user_file),
                     self.memory.read_file(self.memory.soul_file)]
            if personal:
                files.append(self.memory.read_memory())
            known = "\n".join([*files, diary_section, message, recalled_history_text(history)])
            sources = (USER_SOURCE, MEMORY_SOURCE) if personal else (USER_SOURCE,)
            lines = self.facts.recall_lines(message, known=known, sources=sources,
                                            history=history)
        except Exception as exc:  # noqa: BLE001 — v. la docstring
            logger.warning("fact recall: skipped for {}: {}", session_key, exc)
            return []
        if not lines:
            return []
        head = [FACT_RECALL_HEADER] if personal else [FACT_RECALL_HEADER, NOTEBOOK_NOTE]
        return [*head, *lines]

    def _diary_turn(self, session_key: str | None, session_metadata: Mapping[str, Any] | None,
                    history: Sequence[Mapping[str, Any]]) -> DiaryTurn | None:
        """Il diario del turno (``jenny/agent/diary.py``), o ``None``.

        Lo stato della vista congelata si scrive nei metadata della sessione —
        l'unico effetto di ``build_messages`` fuori dai messaggi che restituisce,
        e per questo solo quando sono il dizionario vero della sessione. Un
        diario illeggibile non fa fallire il turno: e' un di piu'.
        """
        if not session_key:
            return None
        holder = session_metadata if isinstance(session_metadata, MutableMapping) else None
        try:
            now = datetime.now()
            entries = self.memory.read_unprocessed_history(since_cursor=0)
            dates = upcoming_dates(
                self.cron_service, discover_wiki_roots(self.workspace / self.wikis_dir_name),
                now=now, tz_name=self.timezone,
            ) if self.cron_service is not None and session_kind(session_key) == "personal" else []
            return diary_turn(entries, session_key, holder, history, now=now, dates=dates)
        except Exception as exc:  # noqa: BLE001 — v. la docstring
            logger.warning("diary: cannot build the view for {}: {}", session_key, exc)
            return None

    def _build_user_content(self, text: str, media: list[str] | None) -> str | list[dict[str, Any]]:
        """Build user message content with optional base64-encoded images."""
        if not media:
            return text

        images = []
        for path in media:
            p = Path(path)
            if not p.is_file():
                continue
            raw = p.read_bytes()
            mime = detect_image_mime(raw) or mimetypes.guess_type(path)[0]
            if not mime or not mime.startswith("image/"):
                continue
            b64 = base64.b64encode(raw).decode()
            images.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
                "_meta": {"path": str(p)},
            })

        if not images:
            return text
        return images + [{"type": "text", "text": text}]
