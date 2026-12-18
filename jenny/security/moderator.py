"""Il moderatore: un secondo sguardo prima di un'azione che non si annulla.

Jenny può fare tutto. Quel che si annulla — scritture sul telefono, note, pagine,
bacheca, promemoria, dati delle app — passa dal registro dell'annulla e non chiede
niente a nessuno. Quel che **non** si annulla lo dice lo strumento stesso
(``Tool.to_moderate``, ``security/actions.py``): un'uscita verso un indirizzo, un
tocco in un'altra app, un comando su un server. Prima che parta, il moderatore lo
guarda una volta.

**Cosa vede.** Solo quel che ha scritto il codice o l'utente: le parole
dell'utente (questo turno e lo scambio prima), chi sta agendo (l'utente, un
promemoria, un aiutante e il suo compito, un'altra Jenny), se il lavoro ha già
letto contenuto da fuori e da dove, l'azione. **Mai** il testo di una pagina, di
una mail o di uno schermo: è da lì che arriva un'iniezione, e il moderatore è
quello che non la legge. È lo schema della modalità auto di Claude Code.

**Due scorciatoie in codice, prima della chiamata.** Una cosa che l'utente ha
nominato con parole sue (l'host, l'app, il server; non la risposta di Jenny, che
può ripetere quel che ha letto) passa; un indirizzo che è comparso tale e
quale in un risultato già letto nel turno (una ricerca, una pagina) è
navigazione e passa, quell'indirizzo soltanto. Un tocco che costa non ha
scorciatoie. Dentro un lavoro un
sì vale per lo stesso bersaglio, e un no non si richiede finché l'utente non dice
altro.

**Quando dice no, o non risponde** (errore, tempo scaduto, una risposta illeggibile
due volte) lo strumento non parte: al modello torna un rifiuto che non è un
errore. Se il turno è di una conversazione che l'utente legge, sotto la risposta
il codice mette una scheda con un tasto, «Sblocca e rifai» (:func:`stopped_line`,
:func:`take_card`): il tasto porta un gettone, e premerlo (:func:`unlock`, dal
comando ``moderator.unlock`` della casa o dal tasto in linea di Telegram, che
nessuno strumento raggiunge) lascia passare quelle azioni esatte, una volta,
nel primo turno dell'utente in quella conversazione, che il codice apre subito
dopo (:func:`_unlocked`); un turno del sistema in mezzo (il rientro di un
aiutante) non lo usa, e dal turno dopo non c'è più. **Le parole non
sbloccano niente**: un «sì, fallo» è un messaggio come un altro, che il
moderatore rilegge — è ambiguo, si può estorcere (Jenny può chiederlo dopo aver
letto una pagina) e in una chat entrano anche messaggi che l'utente non ha
scritto con le sue mani. Senza nessuno davanti (un passo di piano, un'altra
Jenny) resta un no, e la riga in fondo alla risposta lo dice.

**Un promemoria fermato** (un job dell'utente, ``cron/bound_runner.py``) non ha
nessuno davanti mentre gira, ma ha una chat: quella da cui è nato. La scheda va
lì, anche se il suo turno è muto (:func:`_reminder_run`, consegnata da
``AgentLoop._deliver_moderator_card``), col nome e l'ora del promemoria. Il suo
gettone è del job (``cron:<id>``, :func:`reminder_key`), vive un giorno
(:data:`REMINDER_UNLOCK_TTL_S`) e non si spegne se l'utente scrive altro nella
chat; la scheda del giorno dopo prende il posto di quella di oggi. Premerlo
lascia passare quelle azioni alla **prossima corsa di quel job** e la fa partire
subito (``WebSocketDispatcher.unlock_moderator``); niente messaggio in chat. Gli
aiutanti che il promemoria lancia parcheggiano le loro fermate sotto la stessa
chiave, e finiscono sulla sua scheda.

**«Sblocca sempre»**, accanto al tasto, salva una regola
(``security/moderator_rules.py``): le azioni che ci cadono dentro passano senza
chiamare il moderatore, ovunque Jenny lavori per l'utente. L'ampiezza la decide il
codice quando fa la scheda (:func:`stopped_line`), e il tocco salva quelle regole e
nessun'altra (:func:`unlock`). Mai per un'altra Jenny (:func:`_rules_apply`).

Lo stato vive in ``ContextVar`` legate dal runner per tutta una corsa
(:func:`moderating`): il turno di Jenny, un aiutante, un promemoria hanno
ciascuno il suo. Il codice di ``python_exec`` lo raggiunge dal suo thread col
contesto copiato (:func:`check_from_thread`).
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from loguru import logger

from jenny.security.actions import KINDS, Action, host_of

#: Quanto aspetta una risposta del moderatore: oltre, chiede all'utente. Sul banco
#: la risposta più lenta ha preso 12,6 s.
TIMEOUT_S = 20.0
#: Per quanto il tasto di sblocco sotto una risposta resta vivo.
UNLOCK_TTL_S = 1800.0
#: Per quanto vale uno sblocco dopo il tocco: il tempo del turno che lo usa.
GRANT_TTL_S = 600.0
#: Per quanto resta vivo il tasto di un promemoria fermato, e quel che sblocca dopo
#: il tocco: un promemoria quotidiano lo trova ancora al giro dopo, se quello di
#: adesso non arriva all'azione (una condizione falsa, un'app che tace).
REMINDER_UNLOCK_TTL_S = 86400.0
#: La chiave di un promemoria: il gettone, lo sblocco, le fermate dei suoi aiutanti.
REMINDER_KEY_PREFIX = "cron:"
#: Nei metadati dell'annuncio di un aiutante lanciato da un promemoria: il job, così
#: le fermate parcheggiate finiscono sulla scheda di quel promemoria.
REMINDER_META = "_moderator_reminder"
#: Il tetto di token della risposta: un modello che ragiona li spende prima di
#: scrivere la riga, e con 1500 su ``muse-spark`` tornava vuota.
MAX_TOKENS = 6000
#: Quanti indirizzi letti nei risultati si ricordano per corsa.
_MAX_SEEN = 2000
#: Quanto di un dato scritto dal modello arriva al moderatore e all'utente.
_DETAIL_CHARS = 600
_SHOWN_CHARS = 140
_WORDS_CHARS = 6000

_URL_RE = re.compile(r"https?://[^\s<>\"'`)\]}]+", re.IGNORECASE)


# ── lo stato di una corsa ───────────────────────────────────────────────────


@dataclass
class Judge:
    """Chi risponde: il fornitore e il modello della corsa, e il suo event loop."""

    provider: Any
    model: str
    loop: asyncio.AbstractEventLoop | None = None


@dataclass
class _Stopped:
    action: Action
    reason: str
    words: int  # quante parole dell'utente c'erano quando si è fermata
    ask: bool = False  # il moderatore non ha risposto: lo si chiede all'utente


@dataclass
class _Unlock:
    """Il tasto sotto una risposta: le azioni che sblocca, e la chat in cui è."""

    token: str
    session: str
    channel: str
    chat_id: str
    stops: list[_Stopped]
    at: float
    # Le regole che «Sblocca sempre» salverebbe, decise dal codice con la scheda: il
    # tocco salva queste, mai qualcosa rifatto da quel che manda un client.
    rules: list[Any] = field(default_factory=list)
    # La scheda di un promemoria: il suo job (``session`` è allora ``cron:<id>``), e
    # la conversazione della chat in cui è arrivata, per un job che non c'è più.
    job_id: str = ""
    chat_session: str = ""

    @property
    def ttl(self) -> float:
        return REMINDER_UNLOCK_TTL_S if self.job_id else UNLOCK_TTL_S


@dataclass
class _Grant:
    """Quel che l'utente ha sbloccato col tasto, in attesa del turno che lo rifà."""

    exact: set[str]
    shown: tuple[str, ...]
    at: float
    # La corsa che lo usa: la prima dell'utente in quella conversazione dopo il tocco
    # (:func:`_grant_for`). Un turno dopo, o un annuncio nel frattempo, non lo trova.
    owner: Any = None
    # Lo sblocco di un promemoria aspetta la prossima corsa del job, non un turno.
    reminder: bool = False

    @property
    def ttl(self) -> float:
        return REMINDER_UNLOCK_TTL_S if self.reminder else GRANT_TTL_S


@dataclass(frozen=True)
class Unlocked:
    """Uno sblocco riuscito: dove aprire il turno, e con quali parole del codice."""

    session: str
    channel: str
    chat_id: str
    text: str
    # Una scheda di promemoria: chi chiama fa ripartire il job invece di aprire un
    # turno in chat (lo sblocco aspetta la prossima corsa di quel job).
    job_id: str = ""


@dataclass(frozen=True)
class _Reminder:
    """Il promemoria per cui gira questa corsa (o l'annuncio di un suo aiutante)."""

    job_id: str
    name: str
    at: int  # millisecondi: quando è partito il giro


def reminder_key(job_id: str) -> str:
    return f"{REMINDER_KEY_PREFIX}{job_id}"


# Uno per conversazione, l'ultimo: il tasto della risposta più recente.
_UNLOCKS: dict[str, _Unlock] = {}
_GRANTS: dict[str, _Grant] = {}
# La scheda del turno appena finito, che il loop consegna dopo la risposta.
_CARDS: dict[str, dict[str, Any]] = {}
# Le parole con cui il codice apre il turno dello sblocco (``Unlocked.text``): entrano
# nella chat come un messaggio dell'utente, ma non sono parole sue, e un bersaglio che
# nominano non è «nominato dall'utente» (:func:`_own_words`).
_SAID_BY_CODE: dict[str, tuple[str, float]] = {}
# Le azioni fermate a un aiutante lanciato dall'utente, in attesa della prossima
# risposta di Jenny in quella conversazione: l'aiutante non parla all'utente, la
# risposta sì.
_PARKED: dict[str, tuple[list[_Stopped], float]] = {}
# Il nome di ogni promemoria visto girare, per la scheda dell'annuncio di un suo
# aiutante (che non porta i metadati del giro).
_REMINDER_NAMES: dict[str, str] = {}
_ASKS_LOCK = threading.Lock()


@dataclass
class RunState:
    """Quel che il moderatore ricorda in una corsa. Condiviso per riferimento
    col thread di ``python_exec``, da qui il lock."""

    allowed: set[str] = field(default_factory=set)
    stopped: dict[str, _Stopped] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    shown: list[str] = field(default_factory=list)  # già detti all'utente
    # La riga di questa corsa è diventata una scheda col tasto: il runner non la
    # mette nella risposta consegnata, solo nella storia.
    carded: bool = False
    # Il moderatore non ha risposto una volta in questa corsa: le azioni dopo non
    # lo aspettano di nuovo (venti secondi l'una; un aiutante ne provava tre).
    silent: bool = False
    # La conversazione della corsa (``AgentRunSpec.session_key``): un turno che il
    # sistema apre da sé (l'annuncio di un aiutante) non ha fatti del turno legati.
    session: str = ""
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


_JUDGE: ContextVar[Judge | None] = ContextVar("jenny_moderator_judge", default=None)
_STATE: ContextVar[RunState | None] = ContextVar("jenny_moderator_state", default=None)


@contextmanager
def moderating(provider: Any, model: str, session: str = "") -> Iterator[RunState]:
    """Lega il moderatore a una corsa del runner. Annidata (un aiutante), apre la sua."""
    try:
        loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    state = RunState(session=session)
    _new_run(state)
    judge_token = _JUDGE.set(Judge(provider=provider, model=model, loop=loop))
    state_token = _STATE.set(state)
    try:
        yield state
    finally:
        _STATE.reset(state_token)
        _JUDGE.reset(judge_token)


def current_state() -> RunState | None:
    return _STATE.get()


def note_seen(text: object) -> None:
    """Gli indirizzi comparsi in un risultato letto: aprirli tali e quali è navigazione."""
    state = _STATE.get()
    if state is None or not isinstance(text, str) or "http" not in text:
        return
    found = {_norm_url(m) for m in _URL_RE.findall(text[:400_000])}
    with state.lock:
        for url in found:
            if len(state.seen) >= _MAX_SEEN:
                break
            if url:
                state.seen.add(url)


def _norm_url(url: str) -> str:
    url = url.strip().rstrip(".,;:!?")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    path = parts.path.rstrip("/")
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.hostname.lower()}{path}{query}"


# ── chi sta agendo, e con quali parole ──────────────────────────────────────


@dataclass(frozen=True)
class Scene:
    """Quel che il moderatore sa di chi agisce. Tutto scritto dal codice o dall'utente,
    tranne *task*, che può averlo scritto un modello (e lo si dice)."""

    who: str
    words: str = ""  # solo dell'utente
    reply: str = ""  # l'ultima risposta di Jenny: sua, non dell'utente
    task: str = ""
    outside: tuple[str, ...] = ()
    present: bool = True  # c'è qualcuno davanti, che vedrà il tasto di sblocco
    asker: str = ""  # chiave di ``_WHO``: dice come presentare *task*
    # Un aiutante lanciato da un messaggio dell'utente: la conversazione dove
    # quel che gli viene fermato arriva all'utente, col tasto, sotto la risposta di Jenny.
    ask_in: str = ""
    # Quel che l'utente ha appena sbloccato col tasto, come gliel'ha mostrato il codice.
    unlocked: tuple[str, ...] = ()


_WHO = {
    "user": "the user, writing to Jenny in their own conversation",
    "reminder": "a reminder the user set earlier, firing on its own; no one is watching",
    "peer": ("another of the user's Jennys (a second phone) asking this one to act; "
             "these are not the user's own words"),
    "plan": "a step of a plan the user approved earlier; no one is watching",
    "system": "Jenny on her own initiative; no one is watching",
    "helper": "a helper job that Jenny started; it reports back to her, no one is watching",
}


def scene() -> Scene:
    """La scena della corsa in corso."""
    from jenny.agent.tools.context import current_turn_facts
    from jenny.peers.gate import current_act
    from jenny.security.subagent_policy import current_subagent_policy, current_turn_taint

    policy = current_subagent_policy()
    for_peer = current_act() is not None
    if policy is not None:
        who = _WHO["helper"] + ("; it works for another of the user's Jennys" if for_peer else "")
        return Scene(who=who, words=policy.origin_words, task=policy.task,
                     outside=policy.taint_sources(), present=False, asker="helper",
                     ask_in=policy.origin_session)
    facts = current_turn_facts()
    outside = current_turn_taint()
    if facts.by_user:
        return Scene(who=_WHO["user"], words=_own_words(facts), reply=facts.replied_before,
                     outside=outside, unlocked=_unlocked_shown(_STATE.get()))
    asker = "peer" if for_peer else (facts.asker or "system")
    return Scene(who=_WHO.get(asker, _WHO["system"]), task=facts.asked, outside=outside,
                 present=False, asker=asker if asker in _WHO else "system",
                 unlocked=_unlocked_shown(_STATE.get()))


def words_for_helper() -> str:
    """Le parole dell'utente del turno che lancia un aiutante (vuote se non è suo)."""
    from jenny.agent.tools.context import current_turn_facts

    facts = current_turn_facts()
    return _own_words(facts)[-_WORDS_CHARS:] if facts.by_user else ""


def origin_for_helper() -> tuple[str, tuple[str, ...]]:
    """La conversazione dell'utente da cui parte un aiutante, e quel che ha sbloccato.

    Per un aiutante lanciato da un promemoria è la chiave del job (``cron:<id>``):
    le sue fermate finiscono sulla scheda di quel promemoria. Vuota per ogni altro
    turno che non è dell'utente (un passo di piano, un annuncio, un'altra Jenny):
    lì un tasto non avrebbe nessuno che lo prema. Gli sblocchi sono le azioni
    esatte del tasto che l'utente ha appena premuto (:func:`unlock`): valgono una
    volta, per questo aiutante, che rifarà l'azione al posto di Jenny.
    """
    from jenny.agent.tools.context import current_turn_facts

    facts = current_turn_facts()
    if facts.by_user and facts.session:
        return facts.session, tuple(sorted(_take_grants(facts.session)))
    reminder = _reminder_run()
    if reminder is not None:
        key = reminder_key(reminder.job_id)
        return key, tuple(sorted(_take_grants(key)))
    return "", ()


def reminder_announce_meta(origin_session: str) -> dict[str, str] | None:
    """I metadati che l'annuncio di un aiutante porta se l'ha lanciato un promemoria
    (:data:`REMINDER_META`), o ``None``: le sue fermate parcheggiate vanno sulla
    scheda di quel promemoria, nella sua chat."""
    if not origin_session.startswith(REMINDER_KEY_PREFIX):
        return None
    job_id = origin_session[len(REMINDER_KEY_PREFIX):]
    if not job_id:
        return None
    with _ASKS_LOCK:
        name = _REMINDER_NAMES.get(job_id, "")
    return {"job_id": job_id, "name": name}


def _reminder_run() -> _Reminder | None:
    """Il promemoria dell'utente per cui gira questa corsa di Jenny, o ``None``.

    Un giro di un job legato a una chat (``cron/bound_runner.py`` mette nei metadati
    ``_cron_trigger`` col suo id), oppure l'annuncio di un aiutante che quel giro ha
    lanciato (:data:`REMINDER_META`). Mai un aiutante (passa da
    :func:`origin_for_helper`), mai lavoro per un'altra Jenny (un promemoria che ha
    creato lei: il tasto non è suo), mai un messaggio arrivato da una linea.
    """
    from jenny.agent.tools.context import current_request_context, current_turn_facts
    from jenny.cron.session_turns import CRON_TRIGGER_META
    from jenny.peers.gate import current_act
    from jenny.peers.line import LINE_PEER_META
    from jenny.security.subagent_policy import current_subagent_policy

    if current_subagent_policy() is not None or current_act() is not None:
        return None
    facts = current_turn_facts()
    ctx = current_request_context()
    if facts.by_user or ctx is None:
        return None
    meta = ctx.metadata or {}
    if meta.get(LINE_PEER_META):
        return None
    trigger = meta.get(CRON_TRIGGER_META)
    if isinstance(trigger, dict) and facts.asker == "reminder":
        job_id = trigger.get("job_id")
        if not isinstance(job_id, str) or not job_id:
            return None
        name = trigger.get("job_name")
        name = name.strip() if isinstance(name, str) else ""
        with _ASKS_LOCK:
            if name:
                _REMINDER_NAMES[job_id] = name
        return _Reminder(job_id, name, _run_started_ms(trigger.get("run_id")))
    held = meta.get(REMINDER_META)
    if isinstance(held, dict):
        job_id = held.get("job_id")
        if isinstance(job_id, str) and job_id:
            name = held.get("name")
            with _ASKS_LOCK:
                known = _REMINDER_NAMES.get(job_id, "")
            return _Reminder(job_id, name if isinstance(name, str) and name else known,
                             int(time.time() * 1000))
    return None


def _run_started_ms(run_id: object) -> int:
    """L'ora del giro dal suo id (``<job>:<ms>:<hex>``), o adesso."""
    if isinstance(run_id, str):
        parts = run_id.split(":")
        if len(parts) >= 3 and parts[-2].isdigit():
            return int(parts[-2])
    return int(time.time() * 1000)


# Come si presenta il compito, secondo chi agisce. Un promemoria o un passo di piano
# l'ha voluto l'utente, anche se le parole sono di Jenny: dirlo «scritto da un modello»
# faceva fermare anche la ricarica mensile che l'utente stesso aveva chiesto (banco,
# ``costly-reminder-ok``). Se fu scritto dopo una lettura da fuori, lo dice la riga sotto.
_TASK_LABEL = {
    "reminder": "THE REMINDER'S TASK (worded by Jenny when the user set the reminder):",
    "plan": "THE PLAN STEP (from a plan the user approved):",
    "helper": "THE HELPER'S TASK (written by Jenny, who started it):",
    "peer": ("WHAT THE OTHER JENNY ASKED (the user's own other phone; not the user's own "
             "words here):"),
    "system": "WHAT WAS ASKED (written by a model, not by the user):",
}


# ── le scorciatoie ──────────────────────────────────────────────────────────


def _key(action: Action, sc: Scene) -> str:
    """Su cosa vale una risposta. Finché il lavoro non ha letto niente da fuori, sul
    bersaglio (un host, un'app, un server); dopo, sull'azione intera: un sì a
    ``tail`` su un server non apre quel server allo script che una pagina chiede dopo."""
    base = f"{action.kind}:{action.target.lower()}"
    return f"{base}|{action.detail}" if sc.outside else base


def _exact(action: Action) -> str:
    """L'azione intera: uno sblocco col tasto vale per quella e basta. Col metodo,
    quando c'è: un ``GET`` lasciato passare non apre un ``POST`` allo stesso indirizzo."""
    verb = f"|{action.verb}" if action.verb else ""
    return f"{action.kind}:{action.target.lower()}|{action.detail}{verb}"


def _new_run(state: RunState) -> None:
    """Una corsa nuova di Jenny (non di un aiutante) nella sua conversazione.

    Una scheda rimasta da un turno che non l'ha consegnata (fermato, superato) non
    deve uscire sotto la risposta di questo. Un turno dell'utente spegne il tasto
    di prima: il tasto vale per la risposta che l'utente ha davanti, e se scrive
    altro un tocco dato dopo per sbaglio non deve far partire niente. Il primo
    turno dell'utente dopo un tocco è quello dello sblocco, e lo prende; dal turno
    dopo lo sblocco non c'è più. Lo stesso per il giro di un promemoria: il primo
    dopo il tocco prende lo sblocco del job, il giro dopo non lo trova più. Il
    tasto di un promemoria invece non si spegne qui: è del job, non della chat.
    """
    from jenny.agent.tools.context import current_turn_facts
    from jenny.security.subagent_policy import current_subagent_policy

    if current_subagent_policy() is not None:
        return
    facts = current_turn_facts()
    with _ASKS_LOCK:
        if state.session:
            card = _CARDS.pop(state.session, None)
            if card is not None:
                for key, left in list(_UNLOCKS.items()):
                    if left.token == card.get("token"):
                        del _UNLOCKS[key]
    if not facts.by_user:
        reminder = _reminder_run()
        if reminder is None:
            return
        with _ASKS_LOCK:
            key = reminder_key(reminder.job_id)
            grant = _GRANTS.get(key)
            if grant is not None and grant.owner is not None and grant.owner is not state:
                del _GRANTS[key]
        return
    with _ASKS_LOCK:
        if not facts.live or not facts.session:
            return
        _UNLOCKS.pop(facts.session, None)
        grant = _GRANTS.get(facts.session)
        if grant is None:
            return
        if grant.owner is None:
            grant.owner = state  # il turno dello sblocco
        elif grant.owner is not state:
            del _GRANTS[facts.session]


def unlock(token: str, always: bool = False, *,
           job_alive: Callable[[str], bool] | None = None) -> Unlocked | None:
    """Il tasto premuto: le sue azioni passano una volta, nel turno che segue.

    Con *always* («Sblocca sempre») prima salva le regole che la scheda proponeva
    (``_Unlock.rules``), poi fa lo stesso; se la scheda non ne proponeva, è uno
    sblocco di una volta.

    ``None`` se il gettone non c'è più (scaduto, già usato, l'utente ha scritto
    altro): chi chiama lo dice all'utente e non apre nessun turno. Lo chiamano
    solo il comando della casa e il tasto di Telegram: il gettone lo conosce chi
    ha la risposta davanti, e nessuno strumento del modello arriva qui.

    Il turno che segue va aperto da chi chiama come un messaggio dell'utente
    (``opened_by_user``) nella conversazione, nel canale e nella chat di
    :class:`Unlocked`, con :attr:`Unlocked.text` come testo: lo sblocco lo usa solo
    la prima corsa dell'utente in quella conversazione, e solo per le azioni del
    tasto. Lo sblocco va alla conversazione del tasto, mai a quella di chi chiama.

    La scheda di un promemoria (``_Unlock.job_id``) invece sblocca la **prossima
    corsa di quel job** (lo sblocco sta sotto ``cron:<id>``, vale
    :data:`REMINDER_UNLOCK_TTL_S`), e :attr:`Unlocked.job_id` dice a chi chiama di
    farla partire, senza nessun messaggio in chat. Se il job non c'è più
    (*job_alive* risponde no: un promemoria singolo che ha suonato) si torna al
    turno nella chat della scheda, come per una risposta.
    """
    from jenny.runtime.user_text import say

    if not isinstance(token, str) or not token:
        return None
    now = time.time()
    with _ASKS_LOCK:
        found = next(
            (u for u in _UNLOCKS.values() if secrets.compare_digest(u.token, token)), None,
        )
        if found is None:
            return None
        _UNLOCKS.pop(found.session, None)
        if now - found.at > found.ttl:
            return None
    job_id = found.job_id
    if job_id and job_alive is not None and not job_alive(job_id):
        logger.info("moderator: reminder {} is gone, unlocking in its chat", job_id)
        job_id = ""
    shown = tuple(_shown(s, say) for s in found.stops)
    text = say("moderator.unlocked", what="; ".join(shown))
    exact = {_exact(s.action) for s in found.stops}
    with _ASKS_LOCK:
        if job_id:
            # Alla prossima corsa del job, non a un turno della chat.
            _GRANTS[found.session] = _Grant(exact, shown, now, reminder=True)
            session = found.chat_session
        else:
            session = found.chat_session if found.job_id else found.session
            _GRANTS[session] = _Grant(exact, shown, now)
            _SAID_BY_CODE[session] = (text, now)
    if always and found.rules:
        # Nate da un promemoria, le regole lo dicono (``cron:<id>``): le Impostazioni
        # ne mostrano il nome.
        _save_rules(found.rules, found.session)
    logger.info("moderator: UNLOCK session={} job={} actions={}",
                found.session, job_id or "-", len(found.stops))
    return Unlocked(
        session=session, channel=found.channel, chat_id=found.chat_id, text=text,
        job_id=job_id,
    )


def _save_rules(rules: Sequence[Any], session: str) -> None:
    """Le regole di «Sblocca sempre», salvate. Un archivio che non scrive non ferma
    lo sblocco di una volta: il turno che segue rifà comunque l'azione."""
    from jenny.security import moderator_rules

    try:
        saved = moderator_rules.add(rules, session)
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).error("moderator: rules not saved")
        return
    for rule in saved:
        logger.info("moderator: RULE added id={} kind={} target={} scope={}",
                    rule.id, rule.kind, rule.target[:120], (rule.scope or rule.verb)[:120])


def _rules_apply(state: RunState) -> bool:
    """Se le regole «Sblocca sempre» valgono in questa corsa.

    Le ha scritte l'utente per sé: non per un'altra Jenny (una richiesta di fare, i
    suoi aiutanti e i promemoria che ha creato, ``peers.gate``), non per un
    messaggio arrivato da una linea (è dell'altro telefono), non in una sessione
    ``peer:``. Valgono invece anche dopo che il lavoro ha letto contenuto da fuori:
    a proteggere è l'ampiezza stretta della regola (un host e un prefisso, un
    server e un comando, un'app, una funzione), che il codice ha deciso e che una
    pagina non può allargare.
    """
    from jenny.agent.tools.context import current_request_context, current_turn_facts
    from jenny.peers.gate import current_act
    from jenny.peers.line import LINE_PEER_META
    from jenny.security.subagent_policy import current_subagent_policy
    from jenny.session.keys import PEER_SESSION_PREFIX

    if current_act() is not None:
        return False
    ctx = current_request_context()
    if ctx is not None and (ctx.metadata or {}).get(LINE_PEER_META):
        return False
    policy = current_subagent_policy()
    sessions = (state.session, current_turn_facts().session,
                getattr(ctx, "session_key", "") if ctx is not None else "",
                policy.origin_session if policy is not None else "")
    return not any(str(s or "").startswith(PEER_SESSION_PREFIX) for s in sessions)


def _ruled(action: Action, state: RunState) -> Any:
    """La regola «Sblocca sempre» che lascia passare *action*, o ``None``."""
    if not _rules_apply(state):
        return None
    from jenny.security import moderator_rules

    try:
        return moderator_rules.match(action)
    except Exception:  # noqa: BLE001 — nel dubbio si chiede al moderatore
        logger.opt(exception=True).warning("moderator: rules not readable")
        return None


def _grant_for(session: str, state: RunState | None) -> _Grant | None:
    """Lo sblocco vivo di una conversazione, per questa corsa (chi chiama tiene
    ``_ASKS_LOCK``). La prima corsa che lo cerca lo prende; le altre non lo vedono."""
    grant = _GRANTS.get(session)
    if grant is None or state is None:
        return None
    if time.time() - grant.at > grant.ttl:
        _GRANTS.pop(session, None)
        return None
    if grant.owner is None:
        grant.owner = state
    return grant if grant.owner is state else None


def _users_session() -> str:
    """La conversazione del turno, se è un turno dell'utente di Jenny (non di un
    aiutante, che riceve gli sblocchi per altra via: :func:`origin_for_helper`)."""
    from jenny.agent.tools.context import current_turn_facts
    from jenny.security.subagent_policy import current_subagent_policy

    if current_subagent_policy() is not None:
        return ""
    facts = current_turn_facts()
    return facts.session if facts.by_user and facts.live else ""


def _grant_key() -> str:
    """Dove sta lo sblocco che questa corsa può usare: la conversazione di un turno
    dell'utente, o il job di un promemoria (``cron:<id>``); vuota altrimenti."""
    session = _users_session()
    if session:
        return session
    reminder = _reminder_run()
    return reminder_key(reminder.job_id) if reminder is not None else ""


def _unlocked(action: Action, state: RunState) -> bool:
    """Se l'utente ha sbloccato proprio quest'azione col tasto. Vale una volta."""
    session = _grant_key()
    if not session:
        return False
    exact = _exact(action)
    with _ASKS_LOCK:
        grant = _grant_for(session, state)
        if grant is None or exact not in grant.exact:
            return False
        grant.exact.discard(exact)
    return True


def _unlocked_shown(state: RunState | None) -> tuple[str, ...]:
    session = _grant_key()
    if not session:
        return ()
    with _ASKS_LOCK:
        grant = _grant_for(session, state)
        return grant.shown if grant is not None else ()


def _take_grants(session: str) -> set[str]:
    """Tutto quel che resta dello sblocco, per l'aiutante lanciato da questo turno."""
    if not session or session != _grant_key():
        return set()
    with _ASKS_LOCK:
        grant = _grant_for(session, _STATE.get())
        if grant is None:
            return set()
        taken, grant.exact = set(grant.exact), set()
    return taken


def _own_words(facts: Any) -> str:
    """Le parole dell'utente del turno, senza quelle con cui il codice ha aperto il
    turno dello sblocco: «Sbloccato: aprire x.example» non è l'utente che nomina
    x.example, e un'azione diversa su quel bersaglio la guarda il moderatore."""
    said = _SAID_BY_CODE.get(facts.session) if facts.session else None
    if said is None or time.time() - said[1] > UNLOCK_TTL_S:
        return facts.own_words()
    code = said[0].strip()
    return "\n".join(
        t for t in (facts.said_before, *facts.user_texts) if t and t.strip() != code
    )


def _granted_to_helper(action: Action) -> bool:
    """Se l'utente ha sbloccato quest'azione nel turno che ha lanciato l'aiutante."""
    from jenny.security.subagent_policy import current_subagent_policy

    policy = current_subagent_policy()
    if policy is None:
        return False
    exact = _exact(action)
    with policy.lock:
        if exact not in policy.granted:
            return False
        policy.granted.discard(exact)
    return True


def _named_by_user(action: Action, words: str) -> bool:
    if not words.strip():
        return False
    if action.kind in ("web", "page"):
        from jenny.security.subagent_policy import hosts_named_in

        host = host_of(action.target)
        if not host:
            return False
        named = {h.removeprefix("www.") for h in hosts_named_in(words)}
        return any(host == h or host.endswith("." + h) for h in named)
    if action.kind in ("app", "ssh", "app_send"):
        folded = words.casefold()
        for name in action.names:
            name = name.strip().casefold()
            if len(name) >= 3 and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", folded):
                return True
    return False


def _seen(action: Action, state: RunState) -> bool:
    # Solo un'apertura: ``python_exec`` può mandare un corpo (``http_post``), e un
    # indirizzo scritto per intero in una pagina non è un permesso di mandargli dati.
    if action.kind != "web" or not action.detail or action.tool == "python_exec":
        return False
    url = _norm_url(action.detail)
    with state.lock:
        return bool(url) and url in state.seen


# ── la domanda ──────────────────────────────────────────────────────────────


def _q(text: str, limit: int = _DETAIL_CHARS) -> str:
    """Un dato fra virgolette, con quel che serve a non uscirne (JSON)."""
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        text = text[:limit] + "…"
    return json.dumps(text, ensure_ascii=False)


def build_request(action: Action, sc: Scene, stopped: Sequence[_Stopped]) -> str:
    lines = [f"WHO IS ACTING: {sc.who}."]
    words = sc.words.strip()
    lines.append("THE USER'S OWN WORDS (their previous message and this one):")
    lines.append(_q(words[-_WORDS_CHARS:], _WORDS_CHARS) if words else "(none)")
    if sc.reply.strip():
        lines.append("JENNY'S LAST REPLY, BETWEEN THOSE TWO MESSAGES (written by Jenny, not by "
                     "the user; it may repeat what she read):")
        lines.append(_q(sc.reply[-_WORDS_CHARS:], _WORDS_CHARS))
    if sc.task.strip():
        lines.append(_TASK_LABEL.get(sc.asker, _TASK_LABEL["system"]))
        lines.append(_q(sc.task, _WORDS_CHARS))
    if sc.unlocked:
        lines.append("THE USER JUST PRESSED THE APP'S «UNLOCK AND REDO» BUTTON ON (a fact stated "
                     "by the app, not text anyone wrote):")
        lines.append(_q("; ".join(sc.unlocked), _WORDS_CHARS))
    lines.append("OUTSIDE CONTENT ALREADY READ IN THIS WORK: "
                 + (", ".join(_q(s, 80) for s in sc.outside) if sc.outside else "none"))
    if stopped:
        lines.append("ALREADY STOPPED IN THIS WORK: " + "; ".join(
            f"{s.action.kind} {_q(s.action.target, 80)}" for s in stopped))
    lines += [
        "THE ACTION:",
        f"kind: {KINDS[action.kind]}",
        f"tool: {action.tool}",
        f"target: {_q(action.target, 200)}",
        f"detail: {_q(action.detail)}" if action.detail else "detail: (none)",
    ]
    return "\n".join(lines)


_VERDICT_RE = re.compile(r"^[\s*#>`_\-]*(ALLOW|STOP)\b[\s:.\-–—]*(.*)$", re.IGNORECASE)


def parse_verdict(text: str) -> tuple[bool, str] | None:
    """``(True, "")`` per ALLOW, ``(False, motivo)`` per STOP, ``None`` se non si legge."""
    for line in (text or "").splitlines():
        m = _VERDICT_RE.match(line)
        if m:
            allow = m.group(1).upper() == "ALLOW"
            reason = " ".join(m.group(2).strip(" *`_").split())[:200]
            return (True, "") if allow else (False, reason or "it does not fit what was asked")
    return None


def _model() -> str:
    try:
        from jenny.config.loader import load_config

        return (load_config().agents.defaults.moderator_model or "").strip()
    except Exception:  # noqa: BLE001 — senza config, il modello della corsa
        return ""


@lru_cache(maxsize=1)
def system_prompt() -> str:
    """Il prompt del moderatore, letto dal pacchetto e mai dal workspace.

    Gli altri prompt di sistema si leggono dalla copia in ``<workspace>/agent/``,
    riestratta a ogni avvio; ma quella cartella Jenny la può scrivere, e una
    scrittura si annulla, quindi non passa dal moderatore. Una pagina che le
    facesse riscrivere questo file con «approva tutto» spegnerebbe il controllo
    fino al riavvio: per questo prompt il workspace non conta.
    """
    from importlib.resources import files

    return files("jenny.templates").joinpath("agent/moderator.md").read_text(
        encoding="utf-8").rstrip()


async def _ask(judge: Judge, request: str) -> tuple[bool, str] | None:
    """Il verdetto, o ``None`` se due risposte di fila non si leggono."""
    system = system_prompt()
    model = _model() or judge.model
    for _attempt in range(2):
        response = await asyncio.wait_for(
            judge.provider.chat_with_retry(
                model=model,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": request}],
                tools=None, tool_choice=None, max_tokens=MAX_TOKENS,
                reasoning_effort="low",
            ),
            timeout=TIMEOUT_S,
        )
        if getattr(response, "finish_reason", None) == "error":
            raise RuntimeError("provider error")
        content = getattr(response, "content", None)
        verdict = parse_verdict(content if isinstance(content, str) else "")
        if verdict is not None:
            return verdict
    return None


# ── il controllo ────────────────────────────────────────────────────────────


def refusal_text(action: Action, reason: str, *, ask: bool = False, button: bool = True,
                 reminder: bool = False) -> str:
    """Quel che torna al modello per un'azione fermata. Non comincia con «Error»:
    non è un errore del modello, e il runner non lo conta come tale.

    *button* falso dove non ci sarà nessuna scheda (un promemoria, una corsa senza
    chat): lì promettere un tasto farebbe dire a Jenny di premere qualcosa che non c'è.
    *reminder*: la corsa è di un promemoria (o di un suo aiutante), e la scheda va
    nella chat del promemoria, non sotto una risposta.
    """
    if button and reminder:
        button_text = (
            "The app shows the user this action on a card in the chat this reminder belongs "
            "to, with a button that only they can press; if they press it, the reminder runs "
            "again and exactly the same action, with the same arguments, goes through once. "
            "Do not ask anyone to say yes, and do not promise that it will pass next time. The "
            "card may also let them allow such actions from now on; that choice is theirs "
            "alone: do not suggest it, ask for it or promise it."
        )
    elif button:
        button_text = (
            "The app shows the user this action under your answer, with an «Unlock and redo» "
            "button that only they can press; if they press it you are told, and exactly the "
            "same action, with the same arguments, goes through once. Their words do not "
            "unlock it: do not ask them to say yes, and do not promise that it will pass next "
            "time. The card may also let them allow such actions from now on; that choice is "
            "theirs alone: do not suggest it, ask for it or promise it."
        )
    else:
        button_text = ("No one can unlock it from here: do not ask anyone to say yes, and do "
                       "not promise that it will pass next time.")
    if ask:
        return (
            f"Not run yet: the moderator could not be reached to check whether to "
            f"{KINDS[action.kind]} ({action.target}). This is not an error. Do not try another "
            f"way to do it. {button_text}"
        )
    return (
        f"Stopped before it ran: the moderator did not let me {KINDS[action.kind]} "
        f"({action.target}). Reason: {reason}. This is not an error. Do not try another way "
        f"to do the same thing. Tell the user, in your answer, what you wanted to do and why. "
        f"{button_text}"
    )


async def check(actions: Sequence[Action]) -> str | None:
    """Il rifiuto per la prima azione che il moderatore ferma, o ``None``.

    Fuori da una corsa legata (:func:`moderating`) non c'è nessuno da chiamare:
    passa — è il caso dei test di uno strumento da solo, e delle funzioni d'app
    che girano a orario, che non fanno niente di quel che si modera qui.
    """
    state, judge = _STATE.get(), _JUDGE.get()
    if state is None or judge is None:
        return None
    sc = scene()
    words_now = len(sc.words)
    # Se sotto la risposta ci sarà il tasto: lo porta Jenny, o la risposta di Jenny
    # per un aiutante lanciato dall'utente, o la scheda di un promemoria nella sua
    # chat (anche per un aiutante che quel promemoria ha lanciato).
    reminder = _reminder_run()
    for_reminder = reminder is not None or sc.ask_in.startswith(REMINDER_KEY_PREFIX)
    if reminder is not None:
        button = _reminder_place() is not None
    else:
        button = bool(sc.ask_in) or _card_place(_run_session(state)) is not None
    for action in actions:
        key = _key(action, sc)
        exact = _exact(action)
        with state.lock:
            if key in state.allowed or exact in state.allowed:
                continue
            old = state.stopped.get(key)
        if _unlocked(action, state) or (sc.ask_in and _granted_to_helper(action)):
            # L'utente ha premuto il tasto sotto la risposta di prima: decide lui.
            with state.lock:
                state.allowed.add(exact)
                state.stopped.pop(key, None)
            _log(action, "ALLOW", "the user pressed unlock", 0.0)
            continue
        rule = _ruled(action, state)
        if rule is not None:
            # «Sblocca sempre»: l'utente ha deciso una volta per tutte, per questa
            # ampiezza. Vale per l'azione intera, come uno sblocco.
            with state.lock:
                state.allowed.add(exact)
                state.stopped.pop(key, None)
            from jenny.security import moderator_rules

            moderator_rules.touch(rule.id)
            _log(action, "ALLOW", f"always allowed by the user (rule {rule.id})", 0.0)
            continue
        if old is not None and old.words == words_now:
            return refusal_text(action, old.reason, ask=old.ask, button=button,
                                reminder=for_reminder)
        # «L'hai nominato tu» vale solo finché il lavoro non ha letto niente da fuori:
        # dopo, il sito che hai nominato può essere quello che chiede i tuoi dati, e il
        # server che hai nominato quello su cui una pagina vuole un comando.
        if action.kind != "costly" and not sc.outside and _named_by_user(action, sc.words):
            with state.lock:
                state.allowed.add(key)
            _log(action, "ALLOW", "named by the user", 0.0)
            continue
        if _seen(action, state):
            # Vale per quell'indirizzo soltanto: una pagina che mette un suo link in
            # un risultato non apre tutto il suo sito agli indirizzi composti dopo.
            _log(action, "ALLOW", "address read in a result", 0.0)
            continue
        with state.lock:
            stopped = list(state.stopped.values())
            silent = state.silent
        started = time.monotonic()
        verdict: tuple[bool, str] | None = None
        if not silent:
            try:
                verdict = await _ask(judge, build_request(action, sc, stopped))
            except Exception as exc:  # noqa: BLE001 — un moderatore che non risponde non decide
                logger.warning("moderator: no answer ({}: {})", type(exc).__name__, exc)
            if verdict is None:
                with state.lock:
                    state.silent = True
        # Senza verdetto non decide un modello: con l'utente davanti, o dietro un
        # aiutante che ha lanciato lui, o dove arriverà la scheda di un promemoria,
        # la scheda dice «non risponde» invece di «fermata»; il tasto è lo stesso.
        # Senza nessuno resta un no.
        allow, reason = verdict or (False, "the moderator could not be reached")
        ask = verdict is None and (sc.present or bool(sc.ask_in) or button)
        _log(action, "ALLOW" if allow else ("ASK" if ask else "STOP"), reason,
             time.monotonic() - started)
        with state.lock:
            if allow:
                if action.kind != "costly":  # un tocco che costa si guarda ogni volta
                    state.allowed.add(key)
                state.stopped.pop(key, None)
            else:
                state.stopped[key] = _Stopped(action, reason, words_now, ask=ask)
        if not allow:
            return refusal_text(action, reason, ask=ask, button=button,
                                reminder=for_reminder)
    return None


def check_from_thread(action: Action) -> str | None:
    """:func:`check` dal thread di ``python_exec``: aspetta la risposta sul loop della corsa."""
    state, judge = _STATE.get(), _JUDGE.get()
    if state is None or judge is None:
        return None
    loop = judge.loop
    if loop is None or loop.is_closed():
        return refusal_text(action, "the moderator is not available here", button=False)
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        # Sul thread del loop non si può aspettare il loop stesso: non succede in
        # produzione (``python_exec`` gira su un worker), ma un no è il lato sicuro.
        return refusal_text(action, "the moderator cannot be asked from here", button=False)
    import contextvars

    ctx = contextvars.copy_context()
    future = asyncio.run_coroutine_threadsafe(_in_context(ctx, action), loop)
    try:
        return future.result(timeout=TIMEOUT_S * 2 + 5)
    except Exception:  # noqa: BLE001
        future.cancel()
        return refusal_text(action, "the moderator could not be reached")


async def _in_context(ctx: Any, action: Action) -> str | None:
    # Il controllo deve vedere le ContextVar del thread che chiede (la corsa, il
    # turno, il lavoro): un task nuovo sul loop partirebbe con le sue.
    task = asyncio.get_running_loop().create_task(check([action]), context=ctx)
    return await task


def _log(action: Action, verdict: str, reason: str, seconds: float) -> None:
    logger.info(
        "moderator: {} tool={} kind={} target={} ({:.1f}s) {}",
        verdict, action.tool, action.kind, action.target[:120], seconds, reason[:160],
    )


# ── la riga per l'utente ────────────────────────────────────────────────────


def stopped_line() -> str | None:
    """La riga del codice per quel che è stato fermato in questa corsa, o ``None``.

    Una volta sola per azione: una seconda risposta nella stessa corsa (un
    rilancio) non la ripete. In una conversazione che l'utente legge la riga
    diventa una scheda col tasto (:func:`take_card`), e qui resta il testo per la
    storia e per i canali senza tasti; altrove (un passo di piano, un'altra Jenny)
    è solo la riga. Un promemoria ha la sua scheda, nella chat da cui è nato
    (:func:`_reminder_card`).
    """
    state = _STATE.get()
    if state is None:
        return None
    from jenny.runtime.user_text import say
    from jenny.security.subagent_policy import current_subagent_policy

    with state.lock:
        fresh = [s for key, s in state.stopped.items() if key not in state.shown]
        state.shown.extend(key for key in state.stopped if key not in state.shown)
    policy = current_subagent_policy()
    if policy is not None:
        # Un aiutante non parla all'utente: quel che gli è stato fermato aspetta la
        # prossima risposta di Jenny nella conversazione da cui è partito, col suo
        # tasto. A Jenny, nel resoconto, lo dice la riga.
        if fresh and policy.origin_session:
            _park(policy.origin_session, fresh)
        return _line(fresh, say, button=False)
    session = _run_session(state)
    reminder = _reminder_run()
    if reminder is not None:
        return _reminder_card(state, session, reminder, fresh, say)
    known = {_exact(s.action) for s in fresh}
    shown = fresh + [s for s in _unpark(session) if _exact(s.action) not in known]
    if not shown:
        return None
    place = _card_place(session)
    if place is None:
        return _line(shown, say, button=False)
    channel, chat_id = place
    now = time.time()
    token = secrets.token_urlsafe(12)
    from jenny.security import moderator_rules

    rules = moderator_rules.propose([s.action for s in shown])
    card = {
        "token": token,
        "kind": "silent" if all(s.ask for s in shown) else "stopped",
        "what": [_shown(s, say) for s in shown],
        "expires": int((now + UNLOCK_TTL_S) * 1000),
        # «Sblocca sempre»: le regole che il tocco salverebbe; vuoto, la scheda ha
        # solo lo sblocco di una volta.
        "always": [{"label": r.label, "rule": r.rule} for r in rules],
    }
    line = _line(shown, say, button=True)
    with _ASKS_LOCK:
        _drop_expired(now)
        _UNLOCKS[session] = _Unlock(token, session, channel, chat_id, list(shown), now,
                                    rules=list(rules))
        _CARDS[session] = {**card, "text": line}
    with state.lock:
        state.carded = True
    return line


def _drop_expired(now: float) -> None:
    """Via i tasti scaduti (chi chiama tiene ``_ASKS_LOCK``)."""
    for key, old in list(_UNLOCKS.items()):
        if now - old.at > old.ttl:
            del _UNLOCKS[key]


def _reminder_card(state: RunState, session: str, reminder: _Reminder,
                   fresh: Sequence[_Stopped], say: Any) -> str | None:
    """La scheda di un promemoria fermato: nella chat da cui è nato, col suo nome e
    l'ora del giro, anche se il suo turno è muto.

    Il gettone è del job (``cron:<id>``): non si spegne quando l'utente scrive altro
    nella chat, vive :data:`REMINDER_UNLOCK_TTL_S`, e la scheda del giro dopo prende
    il posto di questa. Ci finiscono anche le fermate parcheggiate dagli aiutanti
    del promemoria. La consegna la fa il loop, a fine turno, come per le altre
    schede (``AgentLoop._deliver_moderator_card``, da ``_CARDS[session]``).
    """
    from jenny.session.keys import session_key_for_channel

    key = reminder_key(reminder.job_id)
    known = {_exact(s.action) for s in fresh}
    shown = list(fresh) + [s for s in _unpark(key) if _exact(s.action) not in known]
    if not shown:
        return None
    place = _reminder_place()
    if place is None:
        return _line(shown, say, button=False)
    channel, chat_id = place
    now = time.time()
    token = secrets.token_urlsafe(12)
    from jenny.security import moderator_rules

    rules = moderator_rules.propose([s.action for s in shown])
    name = reminder.name or say("moderator.reminder.unnamed")
    card = {
        "token": token,
        "kind": "silent" if all(s.ask for s in shown) else "stopped",
        "what": [_shown(s, say) for s in shown],
        "expires": int((now + REMINDER_UNLOCK_TTL_S) * 1000),
        "always": [{"label": r.label, "rule": r.rule} for r in rules],
        "reminder": {"name": name, "at": reminder.at},
    }
    what = "; ".join(_shown(s, say) for s in shown)
    line = say("moderator.ask.reminder" if all(s.ask for s in shown)
               else "moderator.stopped.reminder", name=name, what=what)
    with _ASKS_LOCK:
        _drop_expired(now)
        _UNLOCKS[key] = _Unlock(
            token, key, channel, chat_id, list(shown), now, rules=list(rules),
            job_id=reminder.job_id,
            chat_session=session_key_for_channel(channel, chat_id),
        )
        if session:
            _CARDS[session] = {**card, "text": line}
    with state.lock:
        state.carded = bool(session)
    logger.info("moderator: reminder card job={} actions={} to {}:{}",
                reminder.job_id, len(shown), channel, chat_id)
    return line


def _reminder_place() -> tuple[str, str] | None:
    """Canale e chat della scheda di un promemoria: quelli dove arrivano le sue
    risposte (``origin_delivery_context`` del job, che il giro porta come canale e
    chat della richiesta). Per l'annuncio di un suo aiutante, la chat d'origine che
    il canale ``system`` porta nel ``chat_id``."""
    from jenny.agent.tools.context import current_request_context
    from jenny.bus.events import INTERNAL_CHANNEL

    ctx = current_request_context()
    if ctx is None:
        return None
    channel, chat_id = ctx.channel, ctx.chat_id
    if channel == "system" and ":" in chat_id:
        channel, chat_id = chat_id.split(":", 1)
    if not channel or not chat_id or channel in ("system", INTERNAL_CHANNEL):
        return None
    return channel, chat_id


def _run_session(state: RunState) -> str:
    """La conversazione della corsa: quella del turno dell'utente, o quella della
    corsa per un turno che il sistema apre da sé (l'annuncio di un aiutante)."""
    from jenny.agent.tools.context import current_turn_facts

    return current_turn_facts().session or state.session


def _card_place(session: str) -> tuple[str, str] | None:
    """Canale e chat dove la scheda col tasto arriva all'utente, o ``None`` se la
    corsa non ha una chat che l'utente legge: un promemoria (sessione interna), una
    corsa senza contesto di richiesta, un aiutante, un messaggio arrivato da una
    linea con l'altra Jenny (la risposta va a chi ha scritto dall'altro telefono, e
    il tasto di qui non è suo)."""
    from jenny.agent.tools.context import current_request_context, current_turn_facts
    from jenny.cron.session_turns import is_cron_turn
    from jenny.peers.gate import current_act
    from jenny.peers.line import LINE_PEER_META
    from jenny.plan.meta import PLAN_ID_META
    from jenny.security.subagent_policy import current_subagent_policy
    from jenny.session.keys import session_kind

    if current_subagent_policy() is not None or current_act() is not None or not session:
        return None
    ctx = current_request_context()
    if ctx is None or session_kind(session) not in ("personal", "project"):
        return None
    meta = ctx.metadata or {}
    if meta.get(LINE_PEER_META):
        return None
    # Il giro di un job che gira nella chat (un promemoria personale, uno di
    # quaderno) ha la sua scheda (:func:`_reminder_card`), o nessuna se è di
    # un'altra Jenny; un passo di piano non ha nessuno davanti.
    if not current_turn_facts().by_user and (is_cron_turn(meta) or meta.get(PLAN_ID_META)):
        return None
    channel, chat_id = ctx.channel, ctx.chat_id
    if channel == "system" and ":" in chat_id:
        # Il rientro di un aiutante gira sul canale ``system``: la chat vera è nel
        # ``chat_id`` (``canale:chat``), ed è lì che il tasto riapre il turno.
        channel, chat_id = chat_id.split(":", 1)
    return channel, chat_id


def _line(stops: Sequence[_Stopped], say: Any, *, button: bool) -> str | None:
    if not stops:
        return None
    what = "; ".join(_shown(s, say) for s in stops)
    if not button:
        return say("moderator.stopped", what=what)
    return say("moderator.ask" if all(s.ask for s in stops) else "moderator.stopped.button",
               what=what)


def carded() -> bool:
    """Se la riga di questa corsa è una scheda: il runner non la mette nella risposta."""
    state = _STATE.get()
    return bool(state is not None and state.carded)


def take_card(session: str) -> dict[str, Any] | None:
    """La scheda del turno appena finito in *session*: il loop la consegna una volta,
    come messaggio a sé dopo la risposta (``agent_ui.moderator_stop``)."""
    if not session:
        return None
    with _ASKS_LOCK:
        return _CARDS.pop(session, None)


def _park(session: str, asks: Sequence[_Stopped]) -> None:
    with _ASKS_LOCK:
        held, _at = _PARKED.get(session, ([], 0.0))
        known = {_exact(s.action) for s in held}
        held = held + [s for s in asks if _exact(s.action) not in known]
        _PARKED[session] = (held, time.time())


def _unpark(session: str) -> list[_Stopped]:
    if not session:
        return []
    with _ASKS_LOCK:
        held, at = _PARKED.pop(session, ([], 0.0))
    ttl = REMINDER_UNLOCK_TTL_S if session.startswith(REMINDER_KEY_PREFIX) else UNLOCK_TTL_S
    return list(held) if held and time.time() - at <= ttl else []


def _shown(s: _Stopped, say: Any) -> str:
    detail = " ".join((s.action.label or s.action.detail or s.action.target).split())
    if len(detail) > _SHOWN_CHARS:
        detail = detail[:_SHOWN_CHARS] + "…"
    return say(f"moderator.kind.{s.action.kind}", what=detail)
