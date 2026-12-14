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
nominato (l'host, l'app, il server) passa; un indirizzo che è comparso tale e
quale in un risultato già letto nel turno (una ricerca, una pagina) è
navigazione e passa, quell'indirizzo soltanto. Un tocco che costa non ha
scorciatoie. Dentro un lavoro un
sì vale per lo stesso bersaglio, e un no non si richiede finché l'utente non dice
altro.

**Quando dice no** lo strumento non parte: al modello torna un rifiuto che non è
un errore, e in fondo alla risposta il codice aggiunge una riga per l'utente
(:func:`stopped_line`). Al turno dopo quella riga è nello scambio che il
moderatore rilegge, insieme al «sì, fallo» dell'utente. Un moderatore che non
risponde, o risponde male due volte, vale un no.

Lo stato vive in ``ContextVar`` legate dal runner per tutta una corsa
(:func:`moderating`): il turno di Jenny, un aiutante, un promemoria hanno
ciascuno il suo. Il codice di ``python_exec`` lo raggiunge dal suo thread col
contesto copiato (:func:`check_from_thread`).
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from loguru import logger

from jenny.security.actions import KINDS, Action, host_of

#: Quanto aspetta una risposta del moderatore.
TIMEOUT_S = 60.0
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


@dataclass
class RunState:
    """Quel che il moderatore ricorda in una corsa. Condiviso per riferimento
    col thread di ``python_exec``, da qui il lock."""

    allowed: set[str] = field(default_factory=set)
    stopped: dict[str, _Stopped] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    shown: list[str] = field(default_factory=list)  # già detti all'utente
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


_JUDGE: ContextVar[Judge | None] = ContextVar("jenny_moderator_judge", default=None)
_STATE: ContextVar[RunState | None] = ContextVar("jenny_moderator_state", default=None)


@contextmanager
def moderating(provider: Any, model: str) -> Iterator[RunState]:
    """Lega il moderatore a una corsa del runner. Annidata (un aiutante), apre la sua."""
    try:
        loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    state = RunState()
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
    words: str = ""
    task: str = ""
    outside: tuple[str, ...] = ()
    present: bool = True  # c'è qualcuno davanti che può dire «sì, fallo»
    asker: str = ""  # chiave di ``_WHO``: dice come presentare *task*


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
                     outside=policy.taint_sources(), present=False, asker="helper")
    facts = current_turn_facts()
    outside = current_turn_taint()
    if facts.by_user:
        return Scene(who=_WHO["user"], words=facts.exchange(), outside=outside)
    asker = "peer" if for_peer else (facts.asker or "system")
    return Scene(who=_WHO.get(asker, _WHO["system"]), task=facts.asked, outside=outside,
                 present=False, asker=asker if asker in _WHO else "system")


def words_for_helper() -> str:
    """Le parole dell'utente del turno che lancia un aiutante (vuote se non è suo)."""
    from jenny.agent.tools.context import current_turn_facts

    facts = current_turn_facts()
    return facts.exchange()[-_WORDS_CHARS:] if facts.by_user else ""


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
    lines.append("THE USER'S OWN WORDS (this message and the exchange just before it):")
    lines.append(_q(words[-_WORDS_CHARS:], _WORDS_CHARS) if words else "(none)")
    if sc.task.strip():
        lines.append(_TASK_LABEL.get(sc.asker, _TASK_LABEL["system"]))
        lines.append(_q(sc.task, _WORDS_CHARS))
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


async def _ask(judge: Judge, request: str) -> tuple[bool, str]:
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
    return False, "the moderator's answer could not be read"


# ── il controllo ────────────────────────────────────────────────────────────


def refusal_text(action: Action, reason: str) -> str:
    """Quel che torna al modello per un'azione fermata. Non comincia con «Error»:
    non è un errore del modello, e il runner non lo conta come tale."""
    return (
        f"Stopped before it ran: the moderator did not let me {KINDS[action.kind]} "
        f"({action.target}). Reason: {reason}. This is not an error. Do not try another way "
        "to do the same thing. Tell the user, in your answer, what you wanted to do and why; "
        "if they tell you to go ahead, try again."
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
    for action in actions:
        key = _key(action, sc)
        with state.lock:
            if key in state.allowed:
                continue
            old = state.stopped.get(key)
        if old is not None and old.words == words_now:
            return refusal_text(action, old.reason)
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
        started = time.monotonic()
        try:
            allow, reason = await _ask(judge, build_request(action, sc, stopped))
        except Exception as exc:  # noqa: BLE001 — un moderatore che non risponde è un no
            allow, reason = False, "the moderator could not be reached"
            logger.warning("moderator: no answer ({}: {})", type(exc).__name__, exc)
        _log(action, "ALLOW" if allow else "STOP", reason, time.monotonic() - started)
        with state.lock:
            if allow:
                if action.kind != "costly":  # un tocco che costa si guarda ogni volta
                    state.allowed.add(key)
                state.stopped.pop(key, None)
            else:
                state.stopped[key] = _Stopped(action, reason, words_now)
        if not allow:
            return refusal_text(action, reason)
    return None


def check_from_thread(action: Action) -> str | None:
    """:func:`check` dal thread di ``python_exec``: aspetta la risposta sul loop della corsa."""
    state, judge = _STATE.get(), _JUDGE.get()
    if state is None or judge is None:
        return None
    loop = judge.loop
    if loop is None or loop.is_closed():
        return refusal_text(action, "the moderator is not available here")
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        # Sul thread del loop non si può aspettare il loop stesso: non succede in
        # produzione (``python_exec`` gira su un worker), ma un no è il lato sicuro.
        return refusal_text(action, "the moderator cannot be asked from here")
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
    """La riga che il codice aggiunge in fondo alla risposta, o ``None``.

    Una volta sola per azione: una seconda risposta nella stessa corsa (un
    rilancio) non la ripete.
    """
    state = _STATE.get()
    if state is None:
        return None
    from jenny.runtime.user_text import say

    with state.lock:
        fresh = [(key, s) for key, s in state.stopped.items() if key not in state.shown]
        state.shown.extend(key for key, _s in fresh)
    if not fresh:
        return None
    parts = []
    for _key_shown, s in fresh:
        detail = " ".join((s.action.label or s.action.detail or s.action.target).split())
        if len(detail) > _SHOWN_CHARS:
            detail = detail[:_SHOWN_CHARS] + "…"
        parts.append(say(f"moderator.kind.{s.action.kind}", what=detail))
    return say("moderator.stopped", what="; ".join(parts))
