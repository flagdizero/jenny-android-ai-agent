"""Runtime context for tool construction."""
from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from jenny.agent.tools.file_state import FileStates

_CURRENT_REQUEST_CONTEXT: ContextVar["RequestContext | None"] = ContextVar(
    "jenny_tool_request_context",
    default=None,
)

# Identita del turno in corso, legata dall'``AgentLoop`` (vedi
# :func:`bind_turn_id`). ContextVar e non parametro perche il contesto dei tool
# viene ricostruito in piu punti del turno — a inizio turno e a ogni iterazione
# dal progress hook — e il turno e informazione *ambiente* al task che lo esegue.
_CURRENT_TURN_ID: ContextVar[str | None] = ContextVar(
    "jenny_tool_turn_id",
    default=None,
)


@dataclass(frozen=True)
class RequestContext:
    """Per-request context injected into tools at message-processing time."""
    channel: str
    chat_id: str
    message_id: str | None = None
    session_key: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    # Identita del turno che sta eseguendo il tool. Distinta da ``message_id``:
    # quello e un id di *routing* scelto dal canale (reply/announce) e i
    # messaggi della WebUI non ne hanno alcuno, mentre questa c'e per ogni
    # turno. E cio su cui si delimitano le guardie per-turno dei tool.
    turn_id: str | None = None


@runtime_checkable
class ContextAware(Protocol):
    def set_context(self, ctx: RequestContext) -> None:
        ...


def bind_request_context(ctx: RequestContext) -> Token[RequestContext | None]:
    return _CURRENT_REQUEST_CONTEXT.set(ctx)


def reset_request_context(token: Token[RequestContext | None]) -> None:
    _CURRENT_REQUEST_CONTEXT.reset(token)


def current_request_context() -> RequestContext | None:
    return _CURRENT_REQUEST_CONTEXT.get()


def current_request_session_key() -> str | None:
    ctx = current_request_context()
    return ctx.session_key if ctx else None


def bind_turn_id(turn_id: str) -> Token[str | None]:
    """Lega l'identita del turno in corso al task che lo esegue.

    Un *turno* e una dispatch dell'``AgentLoop``: il messaggio in ingresso piu
    tutte le iterazioni LLM, le tool call e le injection che ne discendono. E
    l'unita su cui ragionano le guardie per-turno dei tool (vedi
    ``tools/subagent_control.py``), e la stessa stringa che i log mostrano come
    ``[turn unified:default:<ns>]``.

    Perche non ``RequestContext.message_id``: quello e un id di routing che il
    canale e libero di non mandare, e nessun messaggio della WebUI ne porta uno
    — cioe nessun messaggio reale dell'utente. Una guardia che vi si appoggia
    esiste solo nei test.

    Ogni turno gira nel proprio task, quindi il valore legato qui non puo
    contaminare turni concorrenti su altre sessioni.
    """
    return _CURRENT_TURN_ID.set(turn_id)


def reset_turn_id(token: Token[str | None]) -> None:
    _CURRENT_TURN_ID.reset(token)


def current_turn_id() -> str | None:
    """Identita del turno in corso, o ``None`` fuori da un turno."""
    return _CURRENT_TURN_ID.get()


# ── Chi ha aperto il turno, e con quali parole ───────────────────────────────
#
# Due domande che uno strumento di scrittura deve poter fare e che il contesto
# della richiesta non sa dire: «questo turno l'ha aperto l'utente?» e «l'utente
# l'ha scritto lui?». Senza, «detto da te» era una dichiarazione del modello
# (``journal_append attribution=said``), e il 24/08 ha certificato come scelta
# dell'utente l'opzione di una domanda di Jenny. Qui la risposta è del codice.

USER_ORIGIN = "user"
INTERNAL_ORIGIN = "internal"


@dataclass
class TurnFacts:
    """L'origine del turno in corso e le parole dell'utente che contiene.

    ``origin`` è ``"user"`` solo per un turno aperto da un messaggio
    dell'utente in una sua conversazione; un promemoria che scatta, il passo di
    un piano, il rientro di un aiutante, Dream sono ``"internal"``. ``user_texts``
    sono il messaggio che ha aperto il turno e quelli arrivati mentre girava;
    ``before`` è lo scambio appena precedente (l'ultimo messaggio dell'utente e
    la risposta), per un «sì, mettilo lì» che risponde a una proposta.
    """

    origin: str = INTERNAL_ORIGIN
    user_texts: list[str] = field(default_factory=list)
    before: tuple[str, ...] = ()
    # Il turno è lavoro di un passo di un piano che l'utente ha approvato: non
    # sono parole sue, ma il piano dice già dove si lavora.
    plan_step: bool = False
    # Falso quando le parole dell'utente sono di una conversazione già chiusa
    # (un passaggio di Dream): bastano a dire «l'ha detto lui», non a fare quel
    # che solo l'utente presente decide — cambiare una voce che ha corretto a
    # mano, scrivere in un altro quaderno.
    live: bool = True
    # Le parole di ogni nota presa in questo turno, piegate (``anchors.words``),
    # e i nomi e numeri dell'utente di cui si è già detto «non stanno in nessuna
    # nota»: ``tools/note.py`` li usa per dirlo una volta sola.
    noted_words: set[str] = field(default_factory=set)
    told_missing: set[str] = field(default_factory=set)
    # Per un turno che non ha aperto l'utente: chi l'ha aperto (``reminder``,
    # ``peer``, ``plan``, ``system``) e con quale testo — il promemoria, la
    # richiesta dell'altra Jenny. Non sono parole dell'utente: il moderatore
    # (``security/moderator.py``) le legge come «quello che è stato chiesto».
    asker: str = ""
    asked: str = ""
    # La conversazione del turno: il moderatore ci tiene la domanda che ha fatto
    # all'utente quando non ha potuto decidere, per riconoscere il «sì» che segue.
    session: str = ""
    # Lo scambio prima, con le due voci separate: il moderatore deve sapere quali
    # parole sono dell'utente e quali di Jenny, che può ripetere quel che ha letto.
    said_before: str = ""
    replied_before: str = ""

    @property
    def by_user(self) -> bool:
        return self.origin == USER_ORIGIN

    def add_user_text(self, text: str) -> None:
        if text and self.by_user:
            self.user_texts.append(text)

    def said(self) -> str:
        """Le parole dell'utente in questo turno, in un testo solo."""
        return "\n".join(self.user_texts)

    def exchange(self) -> str:
        """Le parole di questo turno e dello scambio appena precedente."""
        return "\n".join((*self.before, *self.user_texts))

    def own_words(self) -> str:
        """Solo le parole dell'utente: il suo messaggio prima e quelli di questo turno.

        Senza la risposta di Jenny in mezzo: un indirizzo che lei ha scritto (magari
        copiandolo da una pagina) non è un indirizzo che l'utente ha nominato.
        """
        return "\n".join(t for t in (self.said_before, *self.user_texts) if t)


_CURRENT_TURN_FACTS: ContextVar[TurnFacts | None] = ContextVar(
    "jenny_tool_turn_facts",
    default=None,
)


def bind_turn_facts(facts: TurnFacts) -> Token[TurnFacts | None]:
    return _CURRENT_TURN_FACTS.set(facts)


def reset_turn_facts(token: Token[TurnFacts | None]) -> None:
    _CURRENT_TURN_FACTS.reset(token)


def turn_facts_bound() -> bool:
    """Se questo turno ha già i suoi fatti legati (v. ``agent.turn_origin``)."""
    return _CURRENT_TURN_FACTS.get() is not None


def current_turn_facts() -> TurnFacts:
    """I fatti del turno in corso. Fuori da un turno: origine interna, nessuna parola.

    Il default è il lato prudente: chi non sa di chi è il turno non può
    scrivere «detto da te».
    """
    return _CURRENT_TURN_FACTS.get() or TurnFacts()


@dataclass
class ToolContext:
    config: Any
    workspace: str
    bus: Any | None = None
    subagent_manager: Any | None = None
    cron_service: Any | None = None
    sessions: Any | None = None
    # Lo stato file di *una* sessione, non il ``FileStateStore`` che le contiene
    # tutte: chi lo legge (``_FsTool``) chiama ``record_write``/``check_read``,
    # che il contenitore non ha. Lo valorizzano solo i runner isolati (subagent);
    # l'agente principale lo lascia a ``None`` e i tool risolvono la sessione
    # corrente dal ContextVar legato in ``AgentLoop`` — vedi
    # ``file_state.current_file_states``.
    file_states: FileStates | None = field(default=None)
    timezone: str = "UTC"
    runtime_events: Any | None = None
    android_context: Any | None = None
    ui_query_service: Any | None = None
    # Vero quando il registry e quello dell'agente principale in modalita
    # orchestratore. Serve ai tool che esistono in entrambi i mondi ma devono
    # restare economici in questo: tutto cio che l'orchestratore produce resta
    # nella conversazione per sempre, mentre l'output di un subagent no.
    orchestrator: bool = False
    # La conversazione dell'utente per cui lavora un subagent: dentro il suo giro
    # la sessione di richiesta e' la sua, e il tool ``app`` deve sapere che il
    # lavoro viene da una chat dell'utente (non da un cron o da Dream).
    origin_session_key: str | None = None
    # Il lineage del subagent che usa questi tool: l'``app-builder`` lo lascia
    # sull'app che sta cambiando, cosi' un ritocco torna da lui (``spawn``).
    subagent_lineage_id: str | None = None
    # Registry in costruzione, valorizzato da ``ToolLoader.load``. Lo legge solo
    # chi deve osservare l'attivita degli *altri* tool dello stesso agente (la
    # guardia anti-polling di ``subagent_status``), non per chiamarli.
    registry: Any | None = None
    # Il ``MemoryStore`` dell'agente principale, il solo: il lock che da' i
    # cursori del diario e' per istanza, e una seconda istanza ne darebbe di
    # doppi. Lo legge ``journal_append`` per specchiare le righe nel diario;
    # un subagent non ce l'ha.
    memory_store: Any | None = None
    # Il ``SkillsLoader`` dell'agente principale: chi spegne una skill dell'app
    # (``skill``) aggiorna il suo insieme vivo, letto altrimenti solo all'avvio.
    skills: Any | None = None
