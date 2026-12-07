"""Registry dei tipi di agente: prompt + allowlist di tool + default.

Un "tipo" e la sola cosa che distingue un subagent da un altro: il prompt di
ruolo, l'insieme di tool che puo vedere e i default di campionamento. Vive in un
modulo foglia (nessun import da ``jenny.agent.*``) perche lo leggono tre livelli
diversi — :class:`~jenny.agent.subagent_records.SubagentSpec` per validare,
:class:`~jenny.agent.subagent.SubagentManager` per costruire il registry dei
tool, e il tool ``spawn`` per pubblicarne l'enum al modello.

La separazione fra i tipi non e decorativa: ``researcher`` legge il web e NON
puo eseguire codice, ``writer`` scrive testo e NON ha rete. Chi ha letto pagine
non fidate non e lo stesso che poi esegue codice, e allargare una di queste due
allowlist lo cancella. Ma non e il confine che regge da solo: ``operator`` ha
tutto lo scope, e ``python_exec`` porta la rete a ``coder`` e ``analyst``. Il
confine vero e la politica per lavoro di ``security.subagent_policy`` (dall'11/10/2026),
che non toglie tool a nessun tipo: blocca l'uscita dei dati solo all'incrocio
fra contenuto non fidato e dati personali, e mette in bozza le scritture ai file
che Jenny carica da sola.
"""

from __future__ import annotations

from dataclasses import dataclass

from loguru import logger

# Tipo di fallback: usato quando il chiamante non ne indica uno e quando un
# record vecchio su disco porta un tipo che non esiste piu.
DEFAULT_AGENT_TYPE = "operator"


class UnknownAgentTypeError(ValueError):
    """Tipo di agente inesistente, sollevata alla costruzione della spec.

    Il messaggio elenca i tipi validi: il chiamante tipico e un LLM che si e
    inventato il nome, e un errore senza l'elenco lo fa solo indovinare di
    nuovo.
    """

    def __init__(self, name: object) -> None:
        self.requested = name
        super().__init__(
            f"unknown agent_type {name!r}: valid types are "
            + ", ".join(AGENT_TYPE_NAMES)
        )


@dataclass(frozen=True, slots=True)
class AgentType:
    """Definizione di un tipo di agente.

    ``tools`` e l'allowlist per nome passata a ``ToolLoader.load(allow=...)``;
    ``None`` significa "tutto lo scope subagent" e non e la stessa cosa di un
    set vuoto. ``max_iterations``/``model`` sono default: se ``None`` vale
    quello del manager, e un valore esplicito passato allo spawn vince sempre
    su quello del tipo. La temperatura non e piu del tipo (fino al 30/11/2026
    lo era, da 0.0 a 0.5): i modelli che ragionano la ignorano, e sugli altri
    il default del fornitore e quello per cui sono tarati.

    ``requires`` sono i tool senza i quali il tipo non ha piu senso: se
    *nessuno* di questi e disponibile, lo spawn viene rifiutato invece di far
    partire un agente che improvvisera (vedi
    ``SubagentManager._check_capabilities``). Non e un secondo filtro — quel che
    il tipo puo vedere resta ``tools`` — ed e volutamente un sottoinsieme di
    ``tools``: non si puo pretendere cio che non si e nemmeno chiesto.
    ``None`` significa "nessun tool e indispensabile".

    ``scopes`` sono gli scope di ``Tool._scopes`` da cui il tipo puo pescare.
    Quasi tutti si accontentano del solo ``subagent``; un tipo che ne elenca di
    piu li carica tutti (vedi ``SubagentManager._build_tools``). Serve perche
    ``tools=None`` significa "tutto lo scope subagent": un tool tenuto fuori da
    quello scope non puo essere ereditato per distrazione da ``operator``, va
    concesso nominando il suo scope qui.
    """

    name: str
    tools: frozenset[str] | None
    max_iterations: int | None = None
    # I passi quando chi lancia non ne chiede (``spawn steps``); ``None`` = il
    # tetto. Il tetto resta ``max_iterations``: ``steps`` non lo supera mai.
    default_iterations: int | None = None
    model: str | None = None
    scopes: tuple[str, ...] = ("subagent",)
    requires: frozenset[str] | None = None

    @property
    def prompt_template(self) -> str:
        """Template del prompt di ruolo, incluso nel base ``subagent_system.md``."""
        return f"agent/types/{self.name}.md"


# Insieme dei tool del filesystem "scrivibile" (il modulo filesystem completo).
_FS_ALL = ("read_file", "write_file", "edit_file", "list_dir")
_FS_READ = ("read_file", "list_dir")

_AGENT_TYPES: tuple[AgentType, ...] = (
    # Raccoglie materiale dal web. Nessuna esecuzione di codice: e il tipo piu
    # esposto a contenuto non fidato, e un web fetch che finisce in python_exec
    # e il percorso piu corto da "pagina ostile" a "codice eseguito".
    AgentType(
        name="researcher",
        tools=frozenset((
            "web_search", "web_fetch",
            # Sessione interattiva: e' qui che serve, perche' e' qui che si
            # incontrano i muri dei cookie e i moduli di ricerca interni. Non
            # sta in ``requires``: fuori da Android non esiste, e un researcher
            # senza deve restare valido.
            "browser_open", "browser_snapshot", "browser_do", "browser_read", "browser_close",
            *_FS_READ, "write_file",
        )),
        # 60 è il tetto, non l'obiettivo: il 04/11/2026 un piano «3 telefoni sotto
        # 300 €» ha fatto 24-55 passi per aiutante e 163 pagine. Il budget lo
        # sceglie chi lancia (``spawn steps``), proporzionato alla domanda.
        max_iterations=60,
        default_iterations=25,
        requires=frozenset(("web_search", "web_fetch")),
    ),
    # Sintesi/wiki/docs da materiale gia raccolto: nessuna rete, ne diretta
    # (web_*) ne indiretta (download_file, python_exec). Chi scrive il
    # documento finale non deve poter andare a ripescare la fonte non fidata.
    AgentType(
        name="writer",
        tools=frozenset((*_FS_READ, "write_file", "apply_patch")),
        max_iterations=40,
        requires=frozenset(("read_file", "write_file")),
    ),
    # Scrive e modifica codice: filesystem completo, patch, esecuzione e sessioni
    # exec. ``find_files``/``grep`` sono inclusi deliberatamente (vedi report di
    # fase): senza ricerca un coder reimplementa grep in python_exec, con output
    # peggiore. I log di Jenny non più (fino al 04/12/2026 aveva
    # ``get_recent_logs``): hanno dati di tutte le chat, e un coder ha la rete di
    # ``python_exec``. Li legge il ``debugger``.
    AgentType(
        name="coder",
        tools=frozenset((
            *_FS_ALL,
            "apply_patch",
            "python_exec",
            "list_exec_sessions",
            "write_stdin",
            "find_files",
            "grep",
        )),
        max_iterations=120,
        requires=frozenset(("read_file", "write_file")),
    ),
    # Calcolo, dati, grafici. Nessun tool del web; la rete c'e' comunque, con
    # ``http_get``/``http_post`` di ``python_exec`` (fino all'11/10/2026 questo
    # commento diceva «nessuna rete», e non era vero). Il confine che regge e'
    # la politica per lavoro di ``security.subagent_policy``, non l'allowlist.
    AgentType(
        name="analyst",
        tools=frozenset(("python_exec", *_FS_READ, "write_file")),
        max_iterations=60,
        requires=frozenset(("python_exec", "read_file")),
    ),
    # Amministra macchine remote via SSH. E l'unico tipo che esce dal telefono
    # verso una macchina terza, e per questo e anche il piu stretto:
    #
    # * niente ``web_search``/``web_fetch``/``download_file``. Vale la regola
    #   enunciata in cima a questo modulo — chi ha letto pagine non fidate non e
    #   chi poi esegue — ma qui la catena e piu corta e peggiore: da "pagina
    #   ostile" a "shell su un server di produzione" ci sarebbe un passo solo.
    # * niente ``python_exec``: l'esecuzione che questo tipo puo fare e gia
    #   quella remota, e sommarci quella locale rifarebbe l'operator.
    # * ``write_file`` c'e perche serve al lavoro: preparare i file da caricare
    #   con ``ssh_transfer`` e salvare i log scaricati.
    #
    # Gli ``ssh_*`` vivono nello scope ``remote``, non in ``subagent``: e cio che
    # impedisce a ``operator`` (``tools=None``, cioe tutto lo scope subagent) di
    # ereditarli e ritrovarsi web, esecuzione locale e shell remota insieme.
    AgentType(
        name="sysadmin",
        tools=frozenset((
            "ssh_hosts",
            "ssh_exec",
            "ssh_job",
            "ssh_transfer",
            *_FS_READ,
            "write_file",
        )),
        max_iterations=60,
        scopes=("subagent", "remote"),
        requires=frozenset(("ssh_hosts", "ssh_exec", "ssh_job", "ssh_transfer")),
    ),
    # Scrive e prova le app dell'utente: il tool ``app`` nella sua faccia di
    # costruttore (scope ``apps``), che scrive solo bozze e le prova sui dati veri;
    # a pubblicarle e' l'agente principale. Nato il 07/10/2026, per decisione
    # dell'utente: l'orchestratore scriveva file interi dentro argomenti JSON, e
    # restavano nella conversazione del quaderno.
    #
    # Niente web e niente ``python_exec``: le funzioni si provano con ``app run``,
    # nel suo ambiente vero (``ctx.http``), e chi ha letto pagine non fidate non
    # e' chi scrive codice che gira da solo ogni mezz'ora. Lo scope a parte e'
    # cio' che tiene ``app`` fuori da ``operator``, come gli ``ssh_*``.
    AgentType(
        name="app-builder",
        tools=frozenset(("app", *_FS_READ, "grep")),
        max_iterations=40,
        scopes=("subagent", "apps"),
        requires=frozenset(("app",)),
    ),
    # Cambia un quaderno come l'ha chiesto l'utente: pagine, mappa e bacheca (il
    # tool ``board``, scope ``notebook``), cassetti compresi. Nato il 09/10/2026,
    # per decisione dell'utente: un quaderno si modifica tutto su richiesta, da
    # un editore solo (allora il giardiniere restava a fare manutenzione e
    # proposte; dalla 2.0.0 la manutenzione e' di Dream, alla chiusura). Le sue
    # scritture sulla bacheca valgono come dell'utente, quindi la manutenzione
    # non le disfa.
    #
    # Niente rete e niente ``python_exec``, come ``writer``: chi scrive il
    # quaderno non va a prendersi contenuto non fidato. Lo scope a parte tiene
    # ``board`` fuori da ``operator``, come ``app`` e gli ``ssh_*``. Il tool
    # ``notebook`` (la faccia dello scope ``notebook``) gli dà le letture in
    # blocco e ``remove_pages``: dal 24/10/2026, dopo una prova in cui l'editore
    # ha fatto 39 ``read_file`` uno per iterazione e non poteva cancellare.
    AgentType(
        name="notebook-editor",
        tools=frozenset(("board", "notebook", *_FS_ALL, "apply_patch", "grep")),
        max_iterations=60,
        scopes=("subagent", "notebook"),
        requires=frozenset(("board",)),
    ),
    # Indaga su un intoppo di Jenny: legge i suoi log per intero (``debug``) e i
    # file, e riporta la causa. Nato il 04/12/2026, per decisione dell'utente: i log
    # li legge un aiutante solo se **non ha nessuna uscita** — niente web, rete,
    # ``python_exec``, SSH, scritture né aiutanti propri — perché hanno dati di tutte
    # le chat e testo non fidato insieme. Lo scope ``debug`` tiene il tool fuori da
    # ``operator``, come ``app`` e gli ``ssh_*``. Serve per le indagini lunghe: le
    # pagine di log restano nella sua conversazione, non in quella dell'utente.
    AgentType(
        name="debugger",
        tools=frozenset(("debug", *_FS_READ)),
        max_iterations=40,
        default_iterations=20,
        scopes=("subagent", "debug"),
        requires=frozenset(("debug",)),
    ),
    # Fallback per cio che non rientra negli altri: l'intero scope ``subagent``,
    # cioe esattamente il subagent generico che esisteva prima dei tipi. Resta
    # ``tools=None`` di proposito, ed e il motivo per cui i tool SSH stanno in
    # uno scope a parte: qualunque cosa entri nello scope ``subagent`` finisce
    # qui dentro automaticamente, senza che nessuno debba deciderlo.
    AgentType(name="operator", tools=None),
)

AGENT_TYPES: dict[str, AgentType] = {t.name: t for t in _AGENT_TYPES}
AGENT_TYPE_NAMES: tuple[str, ...] = tuple(AGENT_TYPES)

# Gli aiutanti che un turno di pianificazione può lanciare: solo l'editore, che
# legge pagine, bacheca e fonti — l'inventario di un quaderno grande — e in un
# turno in sola lettura non scrive niente (eredita lo scope). Non ``researcher``
# né i tipi con la rete (``operator``, e ``python_exec`` per ``coder`` e
# ``analyst``): il loro risultato porterebbe contenuto del web nella sessione,
# e ogni aiutante lanciato dopo dai passi del piano nascerebbe contaminato, con
# le scritture su ``AGENTS.md`` in bozza a metà piano. Cosa cercare lo decide la
# pianificazione; cercarlo è un passo ``research`` del piano.
PLANNING_HELPER_TYPES: frozenset[str] = frozenset({"notebook-editor"})


@dataclass(frozen=True, slots=True)
class HelperChoices:
    """Quel che vale per un lavoro di un mestiere, dopo le scelte dell'utente.

    ``None`` in un campo vuol dire «nessuno ha scelto»: il chiamante usa il suo
    default (il modello di Jenny, il ragionamento del provider, nessuna
    finestra, il tetto del gestore).
    """

    model: str | None = None
    reasoning_effort: str | None = None
    context_window_tokens: int | None = None
    max_iterations: int | None = None


def helper_choices(agent_type: AgentType, helpers: object | None) -> HelperChoices:
    """Le scelte per *agent_type*: prima il mestiere, poi «per tutti», poi il tipo.

    *helpers* è ``config.agents.defaults.helpers`` (letto per attributi, così
    questo modulo non importa lo schema); ``None`` vuol dire nessuna scelta.
    Il ragionamento non ha un «per tutti» qui: quello è ``reasoning_effort``
    dei default, che il provider applica da sé a chi non ne porta uno.
    """
    types = getattr(helpers, "types", None) or {}
    own = types.get(agent_type.name)

    def pick(field: str) -> object | None:
        for source in (own, helpers):
            value = getattr(source, field, None)
            if value:
                return value
        return None

    model = pick("model")
    window = pick("context_window_tokens")
    steps = pick("max_iterations")
    effort = getattr(own, "reasoning_effort", None) or None
    return HelperChoices(
        model=model if isinstance(model, str) else agent_type.model,
        reasoning_effort=effort if isinstance(effort, str) else None,
        context_window_tokens=window if isinstance(window, int) else None,
        max_iterations=steps if isinstance(steps, int) else None,
    )


def get_agent_type(name: str | None) -> AgentType:
    """Risolve un tipo per nome. Solleva :class:`UnknownAgentTypeError`.

    Usata sui percorsi in cui il tipo arriva da fuori (tool ``spawn``, cron,
    codice): un nome sbagliato deve fallire subito e in modo leggibile.
    """
    key = name or DEFAULT_AGENT_TYPE
    try:
        return AGENT_TYPES[key]
    except KeyError:
        raise UnknownAgentTypeError(name) from None


def validate_agent_type(name: str | None) -> str:
    """Ritorna il nome del tipo se valido, altrimenti solleva."""
    return get_agent_type(name).name


def coerce_agent_type(name: object) -> str:
    """Come :func:`validate_agent_type` ma degrada su ``operator``.

    Solo per i record riletti da disco: un record scritto da una versione che
    aveva un tipo poi rimosso non deve rendere impossibile il rilancio del
    lavoro — meglio un operator generico che un lineage irrilanciabile.
    """
    if isinstance(name, str) and name in AGENT_TYPES:
        return name
    logger.warning(
        "Unknown agent_type {!r} in persisted subagent record; degrading to {}",
        name, DEFAULT_AGENT_TYPE,
    )
    return DEFAULT_AGENT_TYPE
