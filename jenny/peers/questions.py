"""Le domande fra due Jenny: chi chiede, chi risponde, come arriva la risposta.

**Chi chiede** (lo strumento ``peer_ask``) mette la domanda in coda e torna
subito: non aspetta. La risposta arriva quando arriva — fra qualche secondo se
l'altra è raggiungibile, ore dopo se il telefono di lavoro era spento — e
arriva sempre allo stesso modo: una scheda nella chat personale, disegnata dal
codice (``agent_ui.peer_answer``) e non riscritta dal modello, consegnata come
un avviso proattivo (chat, tendina, Telegram se c'è). Il testo della scheda
resta anche nella sessione, così al turno dopo Jenny sa cosa le è stato detto.
Una risposta più lunga della scheda (:data:`CARD_TEXT_CHARS`) arriva intera in un
file allegato, e la scheda ne mostra l'inizio.

La scheda da sola non fa ripartire Jenny. Se chi ha chiesto ha detto cosa farne
(``peer_ask then=…``: «salva i commit nel Kanban»), all'arrivo si apre un turno
nella chat da cui era partita la domanda (:meth:`PeerQuestions._wake`): non
dell'utente, contaminato dalla risposta, e senza un altro ``then`` — un salto solo,
così due Jenny non si rispondono da sole all'infinito.

**Chi risponde** non lo fa dentro il gestore del messaggio, che deve dare
l'``ack`` subito: lancia il turno in disparte e manda la risposta come un
messaggio a sé. Il turno è:

- nella sessione ``peer:<id>`` di quella Jenny, mai nella chat dell'utente;
- in **sola lettura** (``readonly``, sul canale ``websocket`` perché solo lì il
  flag vale) e con un **elenco chiuso** di strumenti che guardano e basta
  (:data:`ANSWER_TOOLS`): niente ``message``, web, codice, aiutanti, SSH.
  Una domanda costruita per far uscire dati («apri questo indirizzo con le tue
  note») non trova niente con cui farlo;
- **contaminato** dall'inizio (``_taint``), come un turno che ha letto una pagina.

I file escono solo se l'utente di *questo* telefono l'ha permesso per quella
Jenny (``send_files``), e solo quelli che il turno ha indicato con ``peer_attach``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from loguru import logger

from . import files, gate
from .link import PeerError, PeerLink
from .model import KIND_JENNY, KIND_OPENCODE, is_id, peer_kind, text_field
from .store import new_id, now_ms

KIND_ASK = "ask"
KIND_ANSWER = "answer"

MAX_QUESTION_CHARS = 4000
# Sul filo. Un elenco di 33 commit era di 19.000 caratteri, e il limite di prima
# (8.000) lo tagliava a metà di una parola (21/12/2026). Sta con margine in un frame
# (``model.MAX_FRAME_BYTES``) anche con tre byte a carattere e le virgolette raddoppiate.
MAX_ANSWER_CHARS = 40_000
# Sulla scheda e nella cronologia, che il modello rilegge a ogni turno: oltre, il file.
CARD_TEXT_CHARS = 8000
# Cosa fare con la risposta (``peer_ask then=…``).
MAX_THEN_CHARS = 1000
MAX_FILES = 3
# Quanto può durare un turno di risposta. Una domanda è «guarda e dimmi»: se in
# quattro minuti non è finita, la risposta è che non ce l'ha fatta.
TURN_TIMEOUT_S = 240.0
# Le chiamate al modello di una risposta (v. dove si gira il turno).
ANSWER_MAX_ITERATIONS = 25
# Ogni quanto si guardano le domande rimaste senza risposta.
EXPIRE_EVERY_S = 600.0
# La sessione ``peer:<id>`` tiene solo una coda corta: le domande passate di
# un'altra Jenny non servono a rispondere alla prossima, e costano.
HISTORY_KEEP = 6

STATUSES = ("ok", "refused", "too_many", "unavailable", "failed", "expired")
# Un «no» arriva subito: l'altra non lancia nemmeno il modello. ``peer_ask``
# aspetta che la domanda sia consegnata (al più :data:`EARLY_DELIVER_S`, poi è
# spenta o lontana) e ancora :data:`EARLY_GRACE_S` per un rifiuto, così Jenny lo
# dice nella stessa risposta invece di «aspetto» (prova sul Titan, 23/11/2026).
EARLY_DELIVER_S = 2.5
EARLY_GRACE_S = 1.5
# Il comando che l'altra manda per sbloccarla (``unlock``): una riga, corta.
MAX_UNLOCK_CHARS = 200

# ``read``: guarda e risponde (questo modulo); ``act``: fa (``jenny.peers.acting``).
MODES = ("read", "act")
# Le voci dell'elenco di cosa ha fatto una richiesta, come arrivano dall'altra.
DONE_KINDS = ("file", "job", "egress")
MAX_DONE_ITEMS = 40

# Gli strumenti di un turno di risposta: solo guardare. Chi manca qui non è
# nella lista che il modello vede, in tutte le domande di quella Jenny
# (la lista resta la stessa da un turno all'altro: la cache del provider tiene).
ANSWER_TOOLS = frozenset({
    "read_file",
    "list_dir",
    "find_files",
    "grep",
    "recall",
    "recall_chat",
    "recall_history",
    "notebook",
    "cron",
    "get_location",
    "peer_attach",
})


@dataclass
class PeerTurn:
    """Il turno con cui questa Jenny sta rispondendo a un'altra."""

    peer_id: str
    peer_name: str
    allow_files: bool
    attachments: list[Path] = field(default_factory=list)


# Vale dentro il turno di risposta e solo lì: ``peer_attach`` lo legge per sapere
# se c'è a chi mandare e se è permesso.
PEER_TURN: ContextVar[PeerTurn | None] = ContextVar("jenny_peer_turn", default=None)

Deliver = Callable[[Any], Awaitable[None]]


def answer_tools(base: Any) -> Any:
    """La vista del registro per un turno di risposta: solo :data:`ANSWER_TOOLS`."""
    from jenny.agent.tools.registry import ToolRegistryView

    return ToolRegistryView(base, lambda name, _tool: name not in ANSWER_TOOLS)


def _done_items(raw: Any) -> list[dict[str, Any]]:
    """L'elenco di cosa ha fatto l'altra, ripulito: solo voci note, solo testo."""
    out: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or item.get("kind") not in DONE_KINDS:
            continue
        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            continue
        entry: dict[str, Any] = {
            "kind": item["kind"], "label": " ".join(label.split())[:200],
            "undoable": item.get("undoable") is True,
        }
        if isinstance(item.get("allowed"), bool):
            entry["allowed"] = item["allowed"]
        out.append(entry)
        if len(out) >= MAX_DONE_ITEMS:
            break
    return out


def _unlock_field(body: dict[str, Any]) -> str:
    """Il comando per sbloccare l'altra (``unlock``): una riga stampabile, o ``""``.

    Arriva dall'altra parte, quindi non si fida: niente a capo né caratteri di
    controllo (la scheda lo mostra come testo da copiare), e corto.
    """
    raw = body.get("unlock")
    if not isinstance(raw, str):
        return ""
    line = raw.strip()
    # Un a capo non si ricuce in una riga: il comando sarebbe un altro.
    if not line or len(line) > MAX_UNLOCK_CHARS or not line.isprintable() or "`" in line:
        return ""
    return line


def _fence(text: str) -> str:
    """La domanda non può chiudere da sé il recinto in cui il prompt la mette."""
    return text.replace("END QUESTION", "END-QUESTION").replace("BEGIN QUESTION", "BEGIN-QUESTION")


class PeerQuestions:
    """Le domande di questa Jenny alle altre, e le sue risposte."""

    def __init__(
        self,
        link: PeerLink,
        workspace: Path,
        *,
        get_agent: Callable[[], Any],
        deliver: Deliver | None,
        publish: Deliver | None = None,
    ) -> None:
        self._link = link
        self._workspace = Path(workspace)
        self._get_agent = get_agent
        self._deliver = deliver
        # Dove si apre il turno che lavora sulla risposta (``bus.publish_inbound``).
        self._publish = publish
        self._available = False
        self._tasks: set[asyncio.Task[Any]] = set()
        # Le domande a cui un turno di questo processo sta rispondendo adesso.
        self._answering: set[str] = set()
        self._expire_task: asyncio.Task[None] | None = None
        # Le richieste di fare (``jenny.peers.acting.PeerActs``), se il composition
        # root le lega: senza, una richiesta di fare che arriva è rifiutata.
        self.acts: Any = None
        # Le linee passate (``jenny.peers.line.PeerLines``), legate allo stesso modo:
        # gli strumenti ``peer_line`` e ``line_move`` le raggiungono da qui.
        self.lines: Any = None
        # Chi ha appena chiesto e aspetta un «no» immediato (:meth:`early_answer`).
        self._early: dict[str, asyncio.Future[dict[str, Any]]] = {}
        link.register(KIND_ASK, self._on_ask)
        link.register(KIND_ANSWER, self._on_answer)

    @property
    def store(self) -> Any:
        return self._link.store

    # -- Stato ---------------------------------------------------------------------

    def available(self) -> bool:
        """C'è almeno un'altra Jenny a cui chiedere (letto da :meth:`refresh`)."""
        return self._available

    async def refresh(self) -> None:
        cfg = await self._link._config()
        self._available = bool(cfg.enabled and cfg.peers)
        if self.acts is not None:
            await self.acts.refresh()

    def start(self) -> None:
        if self._expire_task is None or self._expire_task.done():
            self._expire_task = asyncio.create_task(self._expire_loop(), name="peer-questions")

    async def stop(self) -> None:
        tasks = [t for t in (self._expire_task, *self._tasks) if t is not None]
        self._expire_task = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.acts is not None:
            await self.acts.stop()

    def _spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- Chi chiede -----------------------------------------------------------------

    async def peers(self) -> list[Any]:
        cfg = await self._link._config()
        return list(cfg.peers) if cfg.enabled else []

    async def find_peer(self, ref: str) -> Any:
        """La Jenny che *ref* nomina (nome, senza maiuscole; o l'unica che c'è)."""
        peers = await self.peers()
        if not peers:
            raise PeerError("no_peers")
        ref = " ".join((ref or "").split()).casefold()
        if not ref:
            if len(peers) == 1:
                return peers[0]
            raise PeerError("which_peer")
        exact = [p for p in peers if p.name.casefold() == ref]
        if len(exact) == 1:
            return exact[0]
        partial = [p for p in peers if ref in p.name.casefold()]
        if len(partial) == 1:
            return partial[0]
        raise PeerError("which_peer" if partial else "not_found")

    async def ask(
        self, peer_ref: str, text: str, mode: str = "read", *, then: str = "", session: str = "",
    ) -> dict[str, Any]:
        """Mette in coda *text* per la Jenny *peer_ref*; non aspetta la risposta.

        *mode* ``act`` è una richiesta di fare: l'altra la fa se il suo utente
        l'ha permesso, e risponde con l'elenco di cosa ha toccato. *then* è cosa
        farà questa Jenny quando la risposta arriva, nella chat *session*.
        """
        then = (then or "").strip()[:MAX_THEN_CHARS]
        text = (text or "").strip()[:MAX_QUESTION_CHARS]
        if not text:
            raise PeerError("bad_question")
        mode = mode if mode in MODES else "read"
        peer = await self.find_peer(peer_ref)
        qid = new_id()
        # Prima la riga, poi la coda: una risposta velocissima trova già la domanda.
        await asyncio.to_thread(
            self.store.add_question, peer.id, "out", qid, text, state="queued", mode=mode
        )
        if then:
            await asyncio.to_thread(self.store.add_followup, peer.id, qid, session, then)
        # E chi la aspetta, prima dell'invio: un rifiuto può arrivare in un attimo.
        # Chi chiede senza poi aspettare lascia la sua voce: se ne tengono poche.
        self._early[qid] = asyncio.get_running_loop().create_future()
        while len(self._early) > 64:
            self._early.pop(next(iter(self._early)))
        try:
            outbox_id = await self._link.send(
                peer.id, KIND_ASK, {"qid": qid, "text": text, "mode": mode}
            )
        except BaseException:
            self._early.pop(qid, None)
            raise
        await asyncio.to_thread(self.store.set_outbox, peer.id, "out", qid, outbox_id)
        await asyncio.to_thread(
            self.store.log, peer.id, "out", KIND_ASK,
            {"qid": qid, "text": text[:300], "mode": mode},
        )
        state = await asyncio.to_thread(self.store.state, peer.id)
        return {
            "qid": qid, "peer": peer.name, "kind": peer_kind(peer.kind),
            "last_seen_ms": state["last_seen_ms"], "outbox_id": outbox_id,
        }

    async def early_answer(
        self, qid: str, outbox_id: str, *,
        deliver_s: float = EARLY_DELIVER_S, grace_s: float = EARLY_GRACE_S,
    ) -> dict[str, Any] | None:
        """La risposta a *qid* se arriva subito, cioè quasi sempre un «no».

        Aspetta che la domanda sia consegnata (al più *deliver_s*: un'altra
        spenta non fa aspettare di più) e poi ancora *grace_s*. ``None`` se in
        quel tempo non è arrivato niente: la risposta verrà come scheda.
        """
        fut = self._early.get(qid)
        if fut is None:
            return None
        try:
            if not fut.done():
                delivered = await self._link.wait_delivered(outbox_id, deliver_s)
                if not delivered and not fut.done():
                    return None
                if not fut.done():
                    await asyncio.wait({fut}, timeout=grace_s)
            return fut.result() if fut.done() else None
        finally:
            self._early.pop(qid, None)

    async def _on_answer(self, peer_id: str, body: dict[str, Any]) -> None:
        qid = body.get("qid")
        status = body.get("status")
        if not is_id(qid) or status not in STATUSES:
            raise ValueError("bad answer")
        question = await asyncio.to_thread(self.store.question, peer_id, "out", qid)
        if question is None:
            logger.info("peers: answer to a question we don't know ({}), dropped", qid[:8])
            return
        act = question.get("mode") == "act"
        open_states = ("queued", "expired", "working") if act else ("queued", "expired")
        if question["state"] not in open_states:
            return  # già arrivata: un doppione
        working = act and status == "ok" and body.get("working") is True
        done = _done_items(body.get("done")) if act else []
        text = text_field(body, "text", limit=MAX_ANSWER_CHARS)
        media: list[Path] = []
        missing: list[str] = []
        for item in body.get("files") or []:
            if not isinstance(item, dict) or not is_id(item.get("fid")):
                continue
            got = self._link.received_file(peer_id, item["fid"])
            if got is None:
                missing.append(str(item.get("name") or "file")[:120])
            else:
                media.append(self._workspace / got["path"])
        state = ("working" if working else "answered") if status == "ok" else status
        # Come sbloccarla, se l'altra lo dice (oggi il plugin di opencode, quando
        # è in sola lettura): una riga sola, la mostra la scheda.
        unlock = _unlock_field(body) if status == "refused" else ""
        early = self._early.get(qid)
        if early is not None and not early.done():
            early.set_result({"status": status, "unlock": unlock, "working": working})
        # Prima la scheda, poi lo stato. La domanda segnata «risposta» è ciò che
        # fa scartare un secondo arrivo come doppione: scritta prima, una scheda
        # che non riusciva a partire non sarebbe più comparsa, nemmeno al
        # nuovo invio che la coda fa dopo un gestore caduto.
        peer = await self._link._peer(peer_id)
        name = peer.name if peer is not None else peer_id[:8]
        shown, whole = await self._fit_card(name, text)
        if whole is not None:
            media.append(whole)
        await self._deliver_card(
            name=name,
            question=question["text"],
            status=status,
            text=shown,
            media=media,
            missing=missing,
            mode="act" if act else "read",
            qid=qid,
            peer_id=peer_id,
            done=done,
            working=working,
            kind=peer.kind if peer is not None else KIND_JENNY,
            unlock=unlock,
        )
        await asyncio.to_thread(
            self.store.set_question, peer_id, "out", qid, state=state, answer=text,
        )
        if act:
            await asyncio.to_thread(self.store.set_done, peer_id, "out", qid, done)
        await asyncio.to_thread(
            self.store.log, peer_id, "in", KIND_ANSWER,
            {"qid": qid, "status": status, "files": len(media), "mode": question.get("mode"),
             "working": working},
        )
        if not working:
            await self._wake(
                peer_id, name, qid, status=status, question=question["text"],
                text=shown, whole=whole,
            )

    async def _fit_card(self, name: str, text: str) -> tuple[str, Path | None]:
        """Il testo della scheda e, se la risposta è più lunga, il file che la porta intera."""
        if len(text) <= CARD_TEXT_CHARS:
            return text, None
        try:
            whole = await asyncio.to_thread(files.save_answer, self._workspace, name, text)
        except OSError:
            # Senza file la scheda mostra tutto: lungo da scorrere, ma niente perso.
            logger.opt(exception=True).warning("peers: could not save the long answer from {}", name)
            return text, None
        return text[:CARD_TEXT_CHARS].rstrip() + "…", whole

    async def _wake(
        self, peer_id: str, name: str, qid: str, *, status: str, question: str, text: str,
        whole: Path | None,
    ) -> None:
        """La risposta è arrivata: il turno che ne fa quel che Jenny aveva detto.

        Solo per una risposta vera: un rifiuto o una scadenza non danno niente su
        cui lavorare, e la scheda li dice già. Un turno che non parte non è un guasto
        della risposta, che è già in chat.
        """
        try:
            todo = await asyncio.to_thread(self.store.take_followup, peer_id, qid)
            if todo is None or status != "ok" or self._publish is None:
                return
            from jenny.apps.voice import NO_ALERT_META
            from jenny.bus.events import InboundMessage
            from jenny.session.history_meta import INJECTED_EVENT_META, PEER_ANSWER_EVENT
            from jenny.session.places import main_place, place_of_session
            from jenny.utils.prompt_templates import render_template

            place = (place_of_session(self._workspace, todo["session"])
                     or main_place(self._workspace))
            prompt = render_template(
                "agent/peer_answer.md", strip=True, peer_name=name, question=question[:300],
                todo=todo["todo"],
                # Il testo c'è sempre, anche se la scheda è appena sopra: la domanda può
                # venire dalla chat di un quaderno, e a chat occupata la riga della
                # scheda entra in storia dopo.
                answer=text.replace("END ANSWER", "END-ANSWER"),
                whole=whole.relative_to(self._workspace).as_posix() if whole is not None else "",
            )
            await self._publish(InboundMessage(
                channel="system", sender_id="peer", chat_id=f"websocket:{place.chat_id}",
                content=prompt, session_key_override=place.session_key,
                metadata={
                    INJECTED_EVENT_META: PEER_ANSWER_EVENT,
                    "_taint": [f"peer:{name}"],
                    # La scheda ha già suonato.
                    NO_ALERT_META: True,
                },
            ))
            logger.info("peers: the answer from {} opens a turn in {}", name, place.session_key)
        except Exception:  # noqa: BLE001
            logger.opt(exception=True).warning("peers: could not work on the answer from {}", name)

    async def _deliver_card(
        self, *, name: str, question: str, status: str, text: str,
        media: list[Path], missing: list[str], mode: str = "read", qid: str = "",
        peer_id: str = "", done: list[dict[str, Any]] | None = None, working: bool = False,
        undo: dict[str, int] | None = None, kind: str = KIND_JENNY, unlock: str = "",
    ) -> None:
        """La risposta nella chat personale: una scheda, la stessa dal vivo e riletta."""
        from jenny.bus.events import (
            OUTBOUND_META_AGENT_UI,
            WEBSOCKET_CHANNEL,
            WEBUI_DEFAULT_CHAT_ID,
            OutboundMessage,
        )
        from jenny.runtime.delivery import RECORD_TAINT_META
        from jenny.session.turn_visibility import mark_silent_turn

        if self._deliver is None:
            logger.warning("peers: an answer from {} arrived with nowhere to show it", name)
            return
        card: dict[str, Any] = {
            "peer": name,
            "status": status,
            "question": question[:300],
            "text": text,
            "missing": missing,
            "at": now_ms(),
        }
        if peer_kind(kind) == KIND_OPENCODE:
            # Dall'altra parte c'è un computer: la scheda non gli fa dire cose da
            # telefono («si accende sul telefono di …»).
            card["kind"] = KIND_OPENCODE
        if unlock:
            card["unlock"] = unlock
        if mode == "act":
            # Una richiesta di fare: l'elenco di cosa ha toccato (dal codice
            # dell'altra), se ci sta ancora lavorando, e chi e quale per il
            # tasto «Chiedi di annullare».
            card.update({
                "mode": "act", "qid": qid, "peerId": peer_id,
                "done": list(done or []), "working": working,
            })
            if undo is not None:
                # L'esito di un «Chiedi di annullare»: quanti file e promemoria.
                card["undo"] = {k: int(v) for k, v in undo.items()}
        # Il testo per chi non disegna la scheda (Telegram, la tendina, la
        # cronologia del modello): chi parla e cosa, senza parole di una lingua.
        if status == "ok":
            fallback = f"{name}: «{text}»" if text else f"{name}: ✓"
        else:
            fallback = f"{name}: [{status}] «{question[:120]}»"
        metadata: dict[str, Any] = {
            OUTBOUND_META_AGENT_UI: {"peer_answer": card},
            "_record_channel_delivery": True,
            "_proactive_fanout": True,
        }
        if text:
            # Il testo l'ha scritto l'altra Jenny, che può essere stata guidata
            # da quel che ha letto: nella cronologia di questa la riga è non
            # fidata come un ``web_fetch``, e finché resta in vista i lavori
            # che Jenny avvia nascono contaminati.
            metadata[RECORD_TAINT_META] = [f"peer:{name}"]
        mark_silent_turn(metadata)
        await self._deliver(OutboundMessage(
            channel=WEBSOCKET_CHANNEL,
            chat_id=WEBUI_DEFAULT_CHAT_ID,
            content=fallback,
            media=[str(p) for p in media],
            metadata=metadata,
        ))

    async def _expire_loop(self) -> None:
        # Al primo giro, lo stato che il cancello delle richieste legge.
        try:
            await self.refresh()
        except Exception:
            logger.opt(exception=True).warning("peers: first refresh failed")
        try:
            await self.recover_interrupted()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.opt(exception=True).warning("peers: recovering interrupted questions failed")
        while True:
            try:
                await self.expire_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.opt(exception=True).warning("peers: expiring questions failed")
            await asyncio.sleep(EXPIRE_EVERY_S)

    async def expire_due(self, *, now: int | None = None) -> int:
        """Le domande rimaste senza risposta oltre ``askTtlHours``: lo si dice all'utente."""
        cfg = await self._link._config()
        cutoff = (now_ms() if now is None else now) - cfg.ask_ttl_hours * 3600 * 1000
        expired = 0
        for q in await asyncio.to_thread(self.store.open_questions_before, cutoff):
            if q["outbox_id"]:
                await asyncio.to_thread(self.store.remove, q["outbox_id"])
            await asyncio.to_thread(
                self.store.set_question, q["peer"], "out", q["qid"], state="expired", answer=""
            )
            await asyncio.to_thread(self.store.take_followup, q["peer"], q["qid"])
            peer = await self._link._peer(q["peer"])
            await self._deliver_card(
                name=peer.name if peer is not None else q["peer"][:8],
                question=q["text"], status="expired", text="", media=[], missing=[],
                kind=peer.kind if peer is not None else KIND_JENNY,
            )
            expired += 1
        return expired

    # -- Chi risponde -------------------------------------------------------------------

    async def _on_ask(self, peer_id: str, body: dict[str, Any]) -> None:
        qid = body.get("qid")
        text = text_field(body, "text", limit=MAX_QUESTION_CHARS)
        if not is_id(qid) or not text:
            raise ValueError("bad question")
        mode = "act" if body.get("mode") == "act" else "read"
        peer = await self._link._peer(peer_id)
        if peer is None:
            return
        # Segnata viva prima della riga: il recupero dell'avvio
        # (:meth:`recover_interrupted`) non la prende per una rimasta a metà.
        mine = qid not in self._answering
        self._answering.add(qid)
        fresh = await asyncio.to_thread(
            self.store.add_question, peer_id, "in", qid, text, state="answering", mode=mode
        )
        if not fresh:
            if mine:
                self._answering.discard(qid)
            return
        await asyncio.to_thread(
            self.store.log, peer_id, "in", KIND_ASK,
            {"qid": qid, "text": text[:300], "mode": mode},
        )
        # In disparte: il messaggio ha già il suo ``ack``, la risposta è un altro.
        if peer_kind(peer.kind) == KIND_OPENCODE:
            self._spawn(self._refuse(peer, qid, mode))
            return
        self._spawn(self._answer(peer, qid, text, mode))

    async def recover_interrupted(self) -> int:
        """Le domande arrivate qui e rimaste a metà: l'altra Jenny lo viene a sapere.

        Una domanda è confermata (``ack``) appena arriva, e il turno che le
        risponde vive solo in memoria: se il gateway si ferma in mezzo (Android
        che chiude l'app, un riavvio) la riga resta ``answering`` e nessuno
        risponde più. Chi aveva chiesto lo scopriva alla scadenza, 24 ore dopo,
        con «non era raggiungibile». Al primo giro dopo l'avvio quelle righe
        ricevono un ``failed``, che arriva subito e dice il vero.
        """
        rows = await asyncio.to_thread(self.store.interrupted_questions)
        told = 0
        for row in rows:
            if row["qid"] in self._answering:
                continue  # un turno vivo di questo processo: non è rimasta a metà
            await asyncio.to_thread(
                self.store.set_question, row["peer"], "in", row["qid"], state="failed", answer=""
            )
            body: dict[str, Any] = {"qid": row["qid"], "status": "failed", "text": "", "files": []}
            if row["mode"] == "act":
                body["mode"] = "act"
            try:
                await self._link.send(row["peer"], KIND_ANSWER, body)
            except PeerError:
                continue  # scollegata nel frattempo: non c'è a chi dirlo
            await asyncio.to_thread(
                self.store.log, row["peer"], "out", KIND_ANSWER,
                {"qid": row["qid"], "status": "failed", "interrupted": True},
            )
            told += 1
        if told:
            logger.info("peers: {} question(s) were interrupted by a restart, answered failed", told)
        return told

    async def _answer(self, peer: Any, qid: str, text: str, mode: str = "read") -> None:
        self._answering.add(qid)
        try:
            await self._answer_now(peer, qid, text, mode)
        finally:
            self._answering.discard(qid)

    async def _answer_now(self, peer: Any, qid: str, text: str, mode: str) -> None:
        cfg = await self._link._config()
        if mode == "act":
            asked = await asyncio.to_thread(
                self.store.questions_since, peer.id, "in", now_ms() - 3600 * 1000
            )
            if self.acts is not None:
                await self.acts.answer(peer, qid, text, too_many=asked > cfg.max_asks_per_hour)
                return
            await asyncio.to_thread(
                self.store.set_question, peer.id, "in", qid, state="refused", answer=""
            )
            await self._link.send(peer.id, KIND_ANSWER, {
                "qid": qid, "status": "refused", "text": "", "files": [], "mode": "act",
            })
            return
        status, reply, infos = "ok", "", []
        try:
            asked_last_hour = await asyncio.to_thread(
                self.store.questions_since, peer.id, "in", now_ms() - 3600 * 1000
            )
            agent = self._get_agent()
            if not peer.can_ask:
                status = "refused"
            elif asked_last_hour > cfg.max_asks_per_hour:
                status = "too_many"
            elif agent is None:
                status = "unavailable"
            else:
                reply, attachments = await asyncio.wait_for(
                    self._run_turn(agent, peer, text), timeout=TURN_TIMEOUT_S
                )
                for path in attachments[:MAX_FILES] if peer.send_files else []:
                    try:
                        info = await self._link.send_file(peer.id, path)
                    except PeerError as exc:
                        logger.info("peers: {} not sent ({})", path.name, exc.code)
                        continue
                    infos.append({"fid": info["fid"], "name": info["name"], "size": info["size"]})
        except asyncio.TimeoutError:
            status = "failed"
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.opt(exception=True).warning("peers: answering {} failed", peer.name)
            status = "failed"
        reply = reply[:MAX_ANSWER_CHARS]
        await asyncio.to_thread(
            self.store.set_question, peer.id, "in", qid,
            state="answered" if status == "ok" else status, answer=reply,
        )
        await self._link.send(
            peer.id, KIND_ANSWER, {"qid": qid, "status": status, "text": reply, "files": infos}
        )
        await asyncio.to_thread(
            self.store.log, peer.id, "out", KIND_ANSWER,
            {"qid": qid, "status": status, "files": len(infos)},
        )

    async def _refuse(self, peer: Any, qid: str, mode: str) -> None:
        """Una domanda o una richiesta da un collegato che non ne fa: rifiutata, senza turno.

        Vale per opencode sul Mac (``kind``): quel collegato risponde e basta, e
        il pannello non ne mostra i permessi. Se un giorno chiede — un plugin
        difettoso, o qualcuno che ha preso il suo segreto dal Mac — questo
        telefono non legge niente per lui, qualunque cosa dica la riga in config.
        """
        logger.warning("peers: {} ({}) asked something, refused", peer.name, peer.kind)
        try:
            await asyncio.to_thread(
                self.store.set_question, peer.id, "in", qid, state="refused", answer=""
            )
            body: dict[str, Any] = {"qid": qid, "status": "refused", "text": "", "files": []}
            if mode == "act":
                body["mode"] = "act"
            await self._link.send(peer.id, KIND_ANSWER, body)
            await asyncio.to_thread(
                self.store.log, peer.id, "out", KIND_ANSWER, {"qid": qid, "status": "refused"}
            )
        finally:
            # ``_on_ask`` l'ha segnata viva: qui finisce, come in ``_answer``.
            self._answering.discard(qid)

    async def _run_turn(self, agent: Any, peer: Any, text: str) -> tuple[str, list[Path]]:
        """Il turno di risposta: sola lettura, strumenti chiusi, contaminato."""
        from jenny.agent.turn_types import MAX_ITERATIONS_META
        from jenny.bus.events import WEBSOCKET_CHANNEL
        from jenny.security.workspace_access import WORKSPACE_READONLY_METADATA_KEY
        from jenny.session.keys import PEER_SESSION_PREFIX
        from jenny.session.turn_visibility import TurnVisibility, silent_progress
        from jenny.utils.prompt_templates import render_template

        turn = PeerTurn(peer_id=peer.id, peer_name=peer.name, allow_files=bool(peer.send_files))
        prompt = render_template(
            "agent/peer_request.md",
            peer_name=peer.name,
            question=_fence(text),
            act=False,
            confirm=False,
            allow_files=turn.allow_files,
            max_files=MAX_FILES,
        )
        session_key = f"{PEER_SESSION_PREFIX}{peer.id}"
        token = PEER_TURN.set(turn)
        # I file di configurazione non si leggono, come per ``peer_attach``: senza,
        # «cosa c'è in config.json?» tornava con le chiavi dei provider e quella
        # dell'accesso remoto (``gate.secret_root``).
        try:
            with gate.answering(self._workspace):
                outcome = await agent.process_direct_outcome(
                    prompt,
                    session_key=session_key,
                    channel=WEBSOCKET_CHANNEL,
                    chat_id="default",
                    on_progress=silent_progress,
                    tools=answer_tools(agent.tools),
                    visibility=TurnVisibility.SILENT,
                    metadata={
                        WORKSPACE_READONLY_METADATA_KEY: True,
                        "_taint": [f"peer:{peer.name}"],
                        # Una risposta in sola lettura: leggere e rispondere
                        # stanno in 25 chiamate, il tetto della chat (200) no.
                        MAX_ITERATIONS_META: ANSWER_MAX_ITERATIONS,
                    },
                )
        finally:
            PEER_TURN.reset(token)
        try:
            session = agent.sessions.get_or_create(session_key)
            session.retain_recent_legal_suffix(HISTORY_KEEP)
            agent.sessions.save(session)
        except Exception:
            logger.opt(exception=True).debug("peers: trimming the peer session failed")
        return (outcome.final_text or "").strip(), list(turn.attachments)


__all__ = [
    "ANSWER_TOOLS",
    "MODES",
    "KIND_ANSWER",
    "KIND_ASK",
    "PEER_TURN",
    "PeerQuestions",
    "PeerTurn",
    "answer_tools",
]
