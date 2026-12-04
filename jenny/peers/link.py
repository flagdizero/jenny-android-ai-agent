"""Il collegamento fra due Jenny: abbinamento, consegna e ricezione.

:class:`PeerLink` fa tutto quello che passa sul filo e niente di quello che se
ne fa dopo: riceve un ``msg`` e lo passa al gestore del suo ``kind`` (oggi
``ping`` e ``unpair``; le domande e i resoconti li aggiungono i passi
successivi), manda quello che è in coda e lo toglie solo all'``ack``.

**Chi apre.** Una connessione si apre solo quando c'è qualcosa da mandare, e
quando è aperta serve tutti e due i versi: chi chiama manda la sua coda, chi
ascolta manda la sua, e ognuno dice ``done`` quando ha finito. Niente
connessioni lunghe: su un telefono una connessione aperta per ore muore al
primo cambio di rete, e la coda copre già il caso «l'altra non c'è».

**Dove.** Si chiama solo un indirizzo della tailnet (:func:`is_tailnet_ip`),
risolto qui e usato così com'è: un nome che punta fuori dalla tailnet non
riceve nemmeno l'``hello``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import secrets
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.channels.ws_remote import is_tailnet_ip, parse_ip
from jenny.snapshot.crypto import decrypt_container, encrypt_container
from jenny.snapshot.crypto_backends.base import CryptoAuthError

from . import auth, files, model
from .model import (
    ACT_LEVELS,
    KIND_OPENCODE,
    KIND_PING,
    KIND_UNPAIR,
    SELF_AGENT,
    FrameError,
    is_id,
    peer_kind,
    text_field,
)
from .store import (
    SECRET_BYTES,
    PeerStore,
    delete_secret,
    now_ms,
    read_secret,
    self_id,
    write_secret,
)

HANDSHAKE_TIMEOUT_S = 15.0
ACK_TIMEOUT_S = 30.0
DONE_TIMEOUT_S = 30.0
DIAL_TIMEOUT_S = 10.0
# La coda si ricontrolla almeno ogni cinque minuti anche senza sveglie: un
# ``kick`` perso non deve lasciare un messaggio fermo fino alla prossima.
IDLE_CHECK_S = 300.0
# Quanto si aspetta l'altra Jenny quando la si scollega: un saluto, non un
# motivo per far aspettare l'utente.
UNPAIR_NOTIFY_S = 8.0
NAME_MAX = 40
# Quanti ``ack`` recenti si ricordano per :meth:`PeerLink.wait_delivered`: chi
# aspetta chiede subito dopo l'invio, quindi bastano gli ultimi.
ACKED_KEEP = 256
# Il ``nack`` di un gestore caduto: «non adesso», da riprovare. Ogni altro
# motivo (``unsupported``, ``bad``) è definitivo e toglie il messaggio dalla coda.
NACK_RETRY = "failed"
# Quante volte si riprova un messaggio che l'altra non riesce a trattare.
HANDLER_RETRIES = 3
# Quando l'altra sta già ricevendo la coda su un'altra connessione, quanto
# aspettare prima di guardare se è rimasto qualcosa.
BUSY_RETRY_S = 2.0

Handler = Callable[[str, dict[str, Any]], Awaitable[None]]
Dial = Callable[[str], Awaitable[Any]]
Resolve = Callable[[str, int], Awaitable[list[str]]]
SelfAddress = Callable[[], Awaitable[tuple[str | None, str | None]]]


class PeerError(Exception):
    """Un'operazione sul collegamento non è riuscita; ``code`` è per la UI."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


@dataclass
class _Pairing:
    code: str
    salt: str
    expires_ms: int
    attempts: int = 0


async def _ws_dial(uri: str) -> Any:
    from websockets.asyncio.client import connect

    return await connect(
        uri,
        open_timeout=DIAL_TIMEOUT_S,
        max_size=model.MAX_FRAME_BYTES,
        ping_interval=20,
        ping_timeout=20,
    )


async def _resolve(host: str, port: int) -> list[str]:
    try:
        ipaddress.ip_address(host)
        return [host]
    except ValueError:
        pass
    infos = await asyncio.wait_for(
        asyncio.to_thread(socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM),
        timeout=DIAL_TIMEOUT_S,
    )
    seen: list[str] = []
    for info in infos:
        addr = str(info[4][0])
        if addr not in seen:
            seen.append(addr)
    return seen


async def _no_address() -> tuple[str | None, str | None]:
    return None, None


def _uri(addr: str, port: int) -> str:
    host = f"[{addr}]" if ":" in addr else addr
    return f"ws://{host}:{port}{model.PEER_PATH}"


def clean_name(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    return " ".join(raw.split())[:NAME_MAX]


class PeerLink:
    """Le altre Jenny di questo gateway: abbinarle, scriverle, ascoltarle."""

    def __init__(
        self,
        workspace: Path,
        *,
        port: int,
        dial: Dial | None = None,
        resolve: Resolve | None = None,
        allow_address: Callable[[str], bool] = is_tailnet_ip,
        self_address: SelfAddress | None = None,
        config_path: Path | None = None,
    ) -> None:
        self._workspace = Path(workspace)
        self.port = port
        self.store = PeerStore(self._workspace)
        self._dial = dial or _ws_dial
        self._resolve = resolve or _resolve
        self._allow = allow_address
        # Come questa Jenny si presenta a un'altra (nome MagicDNS, ``100.x``).
        # Pubblico: lo imposta chi possiede l'ascoltatore, che sa i suoi indirizzi.
        self.self_address: SelfAddress = self_address or _no_address
        self._config_path = config_path
        self._handlers: dict[str, Handler] = {
            KIND_PING: self._on_ping,
            KIND_UNPAIR: self._on_unpair,
            files.KIND_FILE_PART: self._on_file_part,
        }
        self._pairing: _Pairing | None = None
        self._kick = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._send_locks: dict[str, asyncio.Lock] = {}
        # I messaggi che l'altra non è riuscita a trattare, e quante volte.
        self._handler_failures: dict[str, int] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self._wakes = 0
        self._stopping = False
        # Dopo un abbinamento o uno scollegamento: chi possiede l'ascoltatore lo
        # riporta allo stato di config (``WebSocketChannel.apply_remote_access``).
        self.on_change: Callable[[], Awaitable[None]] | None = None
        # Le richieste di fare (``jenny.peers.acting.PeerActs``): le lega il
        # composition root, e i comandi ``peer.*`` le raggiungono da qui.
        self.acts: Any = None
        # Le linee (``jenny.peers.line.PeerLines``), legate allo stesso modo.
        self.lines: Any = None
        # Il consenso alle mani che attraversa il collegamento
        # (``jenny.peers.phone_consent.PeerPhoneConsent``): si lega da sé.
        self.phone_consent: Any = None
        # Un messaggio che l'altra ha rifiutato per sempre (``nack`` che non è
        # «riprova»): chi l'aveva mandato può volerlo sapere (tipo, motivo).
        self.on_nack: Callable[[str, str, str], Awaitable[None]] | None = None
        # I messaggi appena consegnati (``ack``) e chi aspetta di saperlo
        # (:meth:`wait_delivered`): ``peer_ask`` aspetta la consegna per capire se
        # un «no» immediato sta per arrivare. Pochi e recenti: si tengono gli ultimi.
        self._acked: dict[str, None] = {}
        self._ack_waiters: dict[str, asyncio.Future[None]] = {}

    def _note_acked(self, msg_id: str) -> None:
        self._acked[msg_id] = None
        while len(self._acked) > ACKED_KEEP:
            self._acked.pop(next(iter(self._acked)))
        waiter = self._ack_waiters.pop(msg_id, None)
        if waiter is not None and not waiter.done():
            waiter.set_result(None)

    async def wait_delivered(self, msg_id: str, timeout: float) -> bool:
        """Se il messaggio *msg_id* arriva all'altra (``ack``) entro *timeout* secondi."""
        if msg_id in self._acked:
            return True
        waiter = self._ack_waiters.get(msg_id)
        if waiter is None:
            waiter = asyncio.get_running_loop().create_future()
            self._ack_waiters[msg_id] = waiter
        try:
            await asyncio.wait_for(asyncio.shield(waiter), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False
        finally:
            if self._ack_waiters.get(msg_id) is waiter and not waiter.done():
                self._ack_waiters.pop(msg_id, None)

    # -- Config ---------------------------------------------------------------

    def _load(self) -> Any:
        from jenny.config.loader import load_config

        return load_config(self._config_path).peers

    async def _config(self) -> Any:
        return await asyncio.to_thread(self._load)

    async def _peer(self, peer_id: str) -> Any | None:
        cfg = await self._config()
        return next((p for p in cfg.peers if p.id == peer_id), None)

    async def _mutate(self, apply: Callable[[Any], bool | None]) -> None:
        from jenny.config import store

        await store.mutate(lambda config: apply(config.peers), config_path=self._config_path)

    async def _changed(self) -> None:
        if self.on_change is None:
            return
        try:
            await self.on_change()
        except Exception:
            logger.opt(exception=True).warning("peers: on_change failed")

    def self_id(self) -> str:
        return self_id(self._workspace)

    def register(self, kind: str, handler: Handler) -> None:
        """Il gestore dei messaggi di tipo *kind*; uno per tipo."""
        if kind in self._handlers:
            raise ValueError(f"handler for {kind!r} already registered")
        self._handlers[kind] = handler

    # -- Ciclo di vita ----------------------------------------------------------

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stopping = False
            self._task = asyncio.create_task(self._pump(), name="peers-pump")

    async def stop(self) -> None:
        """Ferma la coda. Non basta ``cancel``: su Python 3.11 ``wait_for`` perde
        una cancellazione che arriva insieme al suo risultato, e il giro tornava
        ad aspettare per minuti (visto nei test il 19/11/2026). Il flag lo fa
        uscire comunque al giro dopo, e la sveglia fa arrivare subito quel giro."""
        self._stopping = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            self._kick.set()
            await asyncio.gather(task, return_exceptions=True)

    def kick(self) -> None:
        """Il prossimo giro della coda parte subito."""
        self._kick.set()

    def wake(self, peer_id: str | None = None) -> None:
        """Quel che aspetta un nuovo tentativo parte adesso (Tailscale tornato, l'utente insiste)."""
        # Contata: una sveglia che arriva mentre un tentativo sta fallendo non
        # deve finire sotto il rinvio che quel tentativo scrive a fine giro.
        self._wakes += 1
        try:
            self.store.wake(peer_id)
        except Exception:
            logger.opt(exception=True).warning("peers: wake failed")
        self.kick()

    # -- Stato per la stanza «Altre Jenny» ---------------------------------------------------

    async def status(self) -> dict[str, Any]:
        cfg = await self._config()
        peers = []
        for p in cfg.peers:
            state = await asyncio.to_thread(self.store.state, p.id)
            queued = await asyncio.to_thread(self.store.queued_count, p.id)
            peers.append({
                "id": p.id,
                "name": p.name,
                "host": p.host,
                "ip": p.ip,
                "port": p.port,
                "can_ask": p.can_ask,
                "send_files": p.send_files,
                "phone_confirm": p.phone_confirm,
                "line": p.line,
                "line_trace": p.line_trace,
                "act": p.act,
                "kind": peer_kind(p.kind),
                "has_secret": read_secret(self._workspace, p.id) is not None,
                "queued": queued,
                **state,
            })
        pairing = self._live_pairing()
        # Le conferme che aspettano l'utente di qui (le richieste di fare).
        pending = self.acts.pending() if self.acts is not None else []
        return {
            "enabled": cfg.enabled,
            "self_id": self.self_id(),
            "peers": peers,
            "pending": pending,
            "pairing": (
                {"code": auth.format_pair_code(pairing.code), "expires_ms": pairing.expires_ms}
                if pairing is not None
                else None
            ),
        }

    async def history(self, peer_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self.store.recent_log, peer_id, limit)

    # -- Gesti dell'utente ------------------------------------------------------

    async def set_enabled(self, enabled: bool) -> None:
        def apply(peers: Any) -> bool:
            if peers.enabled == enabled:
                return False
            peers.enabled = enabled
            return True

        await self._mutate(apply)
        if not enabled:
            self._pairing = None
        await self._changed()
        self.kick()

    async def rename(self, peer_id: str, name: str) -> None:
        name = clean_name(name)
        if not name:
            raise PeerError("bad_name")

        def apply(peers: Any) -> bool:
            for p in peers.peers:
                if p.id == peer_id:
                    if p.name == name:
                        return False
                    p.name = name
                    return True
            raise PeerError("not_found")

        await self._mutate(apply)
        await self._refresh_acts()

    async def set_permissions(
        self, peer_id: str, *, can_ask: bool | None = None, send_files: bool | None = None,
        act: str | None = None, phone_confirm: bool | None = None,
        line: bool | None = None, line_trace: bool | None = None,
    ) -> None:
        """Cosa può fare *peer_id* su questa Jenny: lo decide chi riceve."""
        if act is not None and act not in ACT_LEVELS:
            raise PeerError("bad_level")

        def apply(peers: Any) -> bool:
            for p in peers.peers:
                if p.id == peer_id:
                    before = (p.can_ask, p.send_files, p.act, p.phone_confirm, p.line,
                              p.line_trace)
                    if line is not None:
                        p.line = line
                    if line_trace is not None:
                        p.line_trace = line_trace
                    if phone_confirm is not None:
                        p.phone_confirm = phone_confirm
                    if can_ask is not None:
                        p.can_ask = can_ask
                    if send_files is not None:
                        p.send_files = send_files
                    if act is not None:
                        p.act = act
                    return (p.can_ask, p.send_files, p.act, p.phone_confirm, p.line,
                            p.line_trace) != before
            raise PeerError("not_found")

        await self._mutate(apply)
        await self._refresh_acts()
        if line is False and self.lines is not None:
            # Il permesso tolto chiude la linea aperta da quella Jenny, adesso.
            await self.lines.permission_revoked(peer_id)

    async def _refresh_acts(self) -> None:
        """Il cancello delle richieste rilegge nomi e livelli **adesso**.

        ``PeerActs`` ne tiene una copia in memoria, perché il cancello la legge
        anche dai fili del codice. Senza questo un permesso abbassato restava
        scritto in config e basta: il lavoro in corso e i promemoria già creati
        continuavano col livello vecchio, e le conferme in attesa non
        diventavano un no (revisione del 22/11/2026).
        """
        if self.acts is None:
            return
        try:
            await self.acts.refresh()
        except Exception:
            logger.opt(exception=True).warning("peers: could not refresh the act levels")

    async def ping(self, peer_id: str) -> None:
        if await self._peer(peer_id) is None:
            raise PeerError("not_found")
        await asyncio.to_thread(self.store.enqueue, peer_id, KIND_PING, {})
        await asyncio.to_thread(self.store.log, peer_id, "out", KIND_PING, {})
        self.wake(peer_id)

    async def send_file(self, peer_id: str, source: Path) -> dict[str, Any]:
        """Mette in coda i pezzi di *source* per *peer_id*; ritorna la sua descrizione.

        I pezzi partono prima di qualunque messaggio messo in coda dopo: chi
        cita il file in un messaggio lo trova già arrivato.
        """
        if await self._peer(peer_id) is None:
            raise PeerError("not_found")
        try:
            info = await asyncio.to_thread(
                files.stage_outgoing, self._workspace, self.store, peer_id, Path(source)
            )
        except files.FileError as exc:
            raise PeerError(f"file_{exc.code}") from exc
        self.kick()
        return info

    def received_file(self, peer_id: str, fid: str) -> dict[str, Any] | None:
        """Il file *fid* arrivato intero da *peer_id*, o ``None``."""
        return files.received(self._workspace, peer_id, fid)

    async def send(self, peer_id: str, kind: str, body: dict[str, Any]) -> str:
        """Mette in coda un messaggio per *peer_id*; parte appena l'altra c'è."""
        if await self._peer(peer_id) is None:
            raise PeerError("not_found")
        msg_id = await asyncio.to_thread(self.store.enqueue, peer_id, kind, body)
        self.kick()
        return msg_id

    async def remove(self, peer_id: str, *, notify: bool = True) -> None:
        """Scollega *peer_id*: un saluto all'altra se risponde, poi via tutto da qui."""
        peer = await self._peer(peer_id)
        if peer is None:
            raise PeerError("not_found")
        if notify and read_secret(self._workspace, peer_id) is not None:
            await asyncio.to_thread(self.store.enqueue, peer_id, KIND_UNPAIR, {})
            try:
                await asyncio.wait_for(self._deliver(peer), timeout=UNPAIR_NOTIFY_S)
            except (asyncio.TimeoutError, Exception):
                logger.info("peers: {} not reachable to say goodbye", peer_id[:8])
        await self._forget(peer_id)
        await asyncio.to_thread(self.store.log, peer_id, "sys", "removed", {})

    async def _forget(self, peer_id: str) -> None:
        # Le linee con quella Jenny si chiudono prima che sparisca: la chat
        # passata torna a casa, e resta detto perché.
        if self.lines is not None:
            try:
                await self.lines.peer_gone(peer_id)
            except Exception:
                logger.opt(exception=True).warning("peers: closing the lines failed")

        def apply(peers: Any) -> bool:
            before = len(peers.peers)
            peers.peers = [p for p in peers.peers if p.id != peer_id]
            return len(peers.peers) != before

        await self._mutate(apply)
        delete_secret(self._workspace, peer_id)
        await asyncio.to_thread(self.store.drop_peer, peer_id)
        await self._changed()

    # -- Abbinamento: chi mostra il codice ----------------------------------------

    def _live_pairing(self) -> _Pairing | None:
        p = self._pairing
        if p is not None and now_ms() > p.expires_ms:
            self._pairing = p = None
        return p

    async def start_pairing(self) -> dict[str, Any]:
        """Un codice nuovo, valido :data:`auth.PAIR_TTL_MS`; il precedente non vale più."""
        cfg = await self._config()
        if not cfg.enabled:
            raise PeerError("disabled")
        self._pairing = _Pairing(
            code=auth.new_pair_code(),
            salt=auth.new_salt(),
            expires_ms=now_ms() + auth.PAIR_TTL_MS,
        )
        return {
            "code": auth.format_pair_code(self._pairing.code),
            "raw_code": self._pairing.code,
            "expires_ms": self._pairing.expires_ms,
        }

    def cancel_pairing(self) -> None:
        self._pairing = None

    async def _serve_pairing(self, ws: Any, first: dict[str, Any], remote_ip: str | None) -> None:
        pairing = self._live_pairing()
        peer_id = first.get("from")
        nonce_b = first.get("nonce")
        mine = self.self_id()
        if pairing is None or not is_id(peer_id) or peer_id == mine or not auth.is_hex(
            nonce_b, auth.NONCE_BYTES
        ):
            logger.info("peers: pairing refused (no code open or bad hello)")
            return
        nonce_a = auth.new_nonce()
        await ws.send(model.encode({
            "type": "pair_challenge", "from": mine, "nonce": nonce_a, "salt": pairing.salt,
            "agent": SELF_AGENT,
        }))
        proof = await self._recv(ws, "pair_proof")
        # Il tentativo si conta all'arrivo della prova, e il codice dev'essere
        # ancora quello vivo: contato solo dopo il confronto, tante connessioni
        # aperte insieme passavano tutte il controllo iniziale e venivano tutte
        # valutate, anche a codice già chiuso (7 su 5, e un abbinamento riuscito
        # dopo la chiusura, nella prova del 22/11/2026).
        if self._pairing is not pairing or pairing.attempts >= auth.PAIR_MAX_ATTEMPTS:
            logger.info("peers: pairing refused (the code is no longer open)")
            return
        pairing.attempts += 1
        key = await asyncio.to_thread(auth.code_key, pairing.code, pairing.salt)
        if self._pairing is not pairing:
            logger.info("peers: pairing refused (the code is no longer open)")
            return
        if not auth.mac_ok(key, proof.get("mac"), "pair-b", peer_id, mine, nonce_b, nonce_a):
            logger.warning("peers: wrong pairing code ({} of {})", pairing.attempts,
                           auth.PAIR_MAX_ATTEMPTS)
            if pairing.attempts >= auth.PAIR_MAX_ATTEMPTS:
                self._pairing = None
            return
        secret = secrets.token_bytes(SECRET_BYTES)
        sealed = await encrypt_container(key.hex(), secret, iterations=1)
        await ws.send(model.encode({
            "type": "pair_ok",
            "mac": auth.mac(key, "pair-a", mine, peer_id, nonce_a, nonce_b),
            "sealed": auth.b64(sealed),
            "agent": SELF_AGENT,
        }))
        done = await self._recv(ws, "pair_done")
        if not auth.mac_ok(secret, done.get("mac"), "pair-done", peer_id, mine, nonce_b, nonce_a):
            logger.warning("peers: pairing not confirmed by the other Jenny")
            return
        self._pairing = None
        port = first.get("port")
        await self._save_peer(
            peer_id,
            secret,
            name=clean_name(first.get("name")) or "Jenny",
            host=text_field(first, "host", limit=253),
            ip=remote_ip or text_field(first, "ip", limit=45),
            port=port if isinstance(port, int) and 0 < port < 65536 else self.port,
            # Il nome qui lo dà l'altra Jenny, non l'utente: se era già sua,
            # resta quello che l'utente le aveva dato.
            keep_name=True,
            kind=peer_kind(first.get("agent")),
        )

    # -- Abbinamento: chi ha il codice ---------------------------------------------

    async def join(
        self, *, host: str, ip: str, port: int | None, code: str, name: str
    ) -> dict[str, Any]:
        """Si abbina alla Jenny che mostra *code* a *host*/*ip*."""
        cfg = await self._config()
        if not cfg.enabled:
            raise PeerError("disabled")
        raw = auth.normalize_pair_code(code)
        if not raw:
            raise PeerError("bad_code")
        name = clean_name(name)
        if not name:
            raise PeerError("bad_name")
        host = (host or "").strip()
        ip = (ip or "").strip()
        port = port or self.port
        ws, used_ip = await self._connect([host, ip], port)
        try:
            mine = self.self_id()
            own_host, own_ip = await self.self_address()
            nonce_b = auth.new_nonce()
            await ws.send(model.encode({
                "type": "pair", "v": model.PROTOCOL_VERSION, "from": mine, "nonce": nonce_b,
                "name": own_host.split(".", 1)[0] if own_host else "",
                "host": own_host or "", "ip": own_ip or "", "port": self.port,
                "agent": SELF_AGENT,
            }))
            try:
                challenge = await self._recv(ws, "pair_challenge")
            except PeerError as exc:
                raise PeerError("no_code_open") from exc
            peer_id = challenge.get("from")
            nonce_a = challenge.get("nonce")
            salt = challenge.get("salt")
            if (not is_id(peer_id) or peer_id == mine
                    or not auth.is_hex(nonce_a, auth.NONCE_BYTES)
                    or not auth.is_hex(salt, auth.SALT_BYTES)):
                raise PeerError("protocol")
            key = await asyncio.to_thread(auth.code_key, raw, salt)
            await ws.send(model.encode({
                "type": "pair_proof",
                "mac": auth.mac(key, "pair-b", mine, peer_id, nonce_b, nonce_a),
            }))
            try:
                ok = await self._recv(ws, "pair_ok")
            except PeerError as exc:
                raise PeerError("bad_code") from exc
            if not auth.mac_ok(key, ok.get("mac"), "pair-a", peer_id, mine, nonce_a, nonce_b):
                raise PeerError("bad_code")
            # Chi c'è dall'altra parte: lo dice il ``pair_ok`` (o già la sfida).
            # Una parte che non lo dice, o dice qualcosa che non conosciamo, è
            # una Jenny come le altre.
            kind = peer_kind(ok.get("agent", challenge.get("agent")))
            sealed = auth.unb64(ok.get("sealed"))
            if sealed is None:
                raise PeerError("protocol")
            try:
                secret = await decrypt_container(key.hex(), sealed)
            except CryptoAuthError as exc:
                raise PeerError("protocol") from exc
            if len(secret) != SECRET_BYTES:
                raise PeerError("protocol")
            await ws.send(model.encode({
                "type": "pair_done",
                "mac": auth.mac(secret, "pair-done", mine, peer_id, nonce_b, nonce_a),
            }))
        finally:
            await _close(ws)
        await self._save_peer(
            peer_id, secret, name=name, host=host, ip=used_ip or ip, port=port, kind=kind
        )
        return {"id": peer_id, "name": name}

    async def _save_peer(
        self, peer_id: str, secret: bytes, *, name: str, host: str, ip: str, port: int,
        keep_name: bool = False, kind: str = SELF_AGENT,
    ) -> None:
        """Registra la Jenny appena abbinata, al posto di quella che era già lei.

        «Già lei» è la stessa riga (stesso id: un ricollegamento dopo un
        ripristino) o lo stesso telefono sulla tailnet (stesso indirizzo o nome:
        quella Jenny ha perso la sua identità e se n'è fatta una nuova). Sui due
        emulatori, il 20/11/2026, il secondo caso lasciava la riga vecchia, che
        non avrebbe più risposto, accanto alla nuova; e il primo riscriveva la
        riga da capo, coi permessi di partenza. Ora la nuova prende i permessi
        della vecchia, e — con *keep_name*, quando il nome non l'ha scelto
        l'utente — anche il nome.
        """
        from jenny.config.schema import PeerConfig

        write_secret(self._workspace, peer_id, secret)
        replaced: list[str] = []

        def same_phone(p: Any) -> bool:
            if p.id == peer_id:
                return True
            if ip and p.ip and parse_ip(p.ip) == parse_ip(ip):
                return True
            return bool(host and p.host and p.host.lower() == host.lower())

        def apply(peers: Any) -> bool:
            old = next((p for p in peers.peers if p.id == peer_id), None)
            old = old or next((p for p in peers.peers if same_phone(p)), None)
            entry = PeerConfig(id=peer_id, name=name, host=host, ip=ip, port=port, kind=kind)
            if old is not None:
                entry.can_ask, entry.send_files, entry.act = old.can_ask, old.send_files, old.act
                entry.phone_confirm = old.phone_confirm
                entry.line, entry.line_trace = old.line, old.line_trace
                if keep_name:
                    entry.name = old.name
            if kind == KIND_OPENCODE:
                # Un Mac con opencode risponde e basta. Che non chieda niente
                # non può restare una promessa del plugin: qui nasce senza
                # permessi, e il pannello non ne mostra (né li eredita da una
                # riga che aveva prima lo stesso indirizzo).
                entry.can_ask, entry.send_files, entry.act = False, False, "off"
                entry.phone_confirm = False
                entry.line = False
            replaced.extend(p.id for p in peers.peers if p.id != peer_id and same_phone(p))
            peers.peers = [p for p in peers.peers if not same_phone(p)] + [entry]
            peers.enabled = True
            return True

        await self._mutate(apply)
        for old_id in replaced:
            delete_secret(self._workspace, old_id)
            await asyncio.to_thread(self.store.drop_peer, old_id)
            logger.info("peers: {} replaced by {}", old_id[:8], peer_id[:8])
        await asyncio.to_thread(self.store.note_seen, peer_id, now_ms())
        await asyncio.to_thread(self.store.log, peer_id, "sys", "paired", {"name": name})
        logger.info("peers: paired with {} ({})", name, peer_id[:8])
        await self._changed()

    # -- Il filo ----------------------------------------------------------------------

    async def _connect(self, targets: list[str], port: int) -> tuple[Any, str]:
        """Una connessione al primo di *targets* che risponde sulla tailnet."""
        last = "no address"
        for target in targets:
            if not target:
                continue
            try:
                addrs = await self._resolve(target, port)
            except (OSError, asyncio.TimeoutError) as exc:
                last = f"cannot resolve {target}: {exc}"
                continue
            for addr in addrs:
                if not self._allow(addr):
                    last = f"{target} is not on the tailnet"
                    continue
                try:
                    return await self._dial(_uri(addr, port)), addr
                except (OSError, asyncio.TimeoutError, Exception) as exc:
                    last = f"{addr}: {type(exc).__name__}"
        raise PeerError("unreachable", last)

    async def _recv(self, ws: Any, *expected: str) -> dict[str, Any]:
        from websockets.exceptions import ConnectionClosed

        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=HANDSHAKE_TIMEOUT_S)
        except (asyncio.TimeoutError, ConnectionClosed) as exc:
            raise PeerError("closed") from exc
        try:
            return model.decode(raw, *expected)
        except FrameError as exc:
            raise PeerError("protocol", str(exc)) from exc

    async def serve(self, ws: Any, remote_ip: str | None = None) -> None:
        """Una connessione arrivata sul percorso ``/peer`` (lato di chi ascolta)."""
        try:
            first = await self._recv(ws, "pair", "hello")
            cfg = await self._config()
            if not cfg.enabled:
                return
            if first["type"] == "pair":
                await self._serve_pairing(ws, first, remote_ip)
            else:
                await self._serve_session(ws, first, remote_ip)
        except PeerError as exc:
            logger.info("peers: incoming connection ended ({})", exc.code)
        except Exception:
            logger.opt(exception=True).warning("peers: incoming connection failed")
        finally:
            await _close(ws)

    async def _serve_session(self, ws: Any, hello: dict[str, Any], remote_ip: str | None) -> None:
        peer_id = hello.get("from")
        nonce_d = hello.get("nonce")
        mine = self.self_id()
        if not is_id(peer_id) or hello.get("to") != mine or not auth.is_hex(
            nonce_d, auth.NONCE_BYTES
        ):
            return
        peer = await self._peer(peer_id)
        secret = read_secret(self._workspace, peer_id) if peer is not None else None
        if peer is None or secret is None:
            logger.info("peers: hello from an unknown Jenny, closing")
            return
        nonce_l = auth.new_nonce()
        await ws.send(model.encode({
            "type": "challenge",
            "nonce": nonce_l,
            "mac": auth.mac(secret, "l", mine, peer_id, nonce_d, nonce_l),
        }))
        proof = await self._recv(ws, "proof")
        if not auth.mac_ok(secret, proof.get("mac"), "d", peer_id, mine, nonce_d, nonce_l):
            logger.warning("peers: failed proof from {}", peer_id[:8])
            return
        await ws.send(model.encode({"type": "ready"}))
        await asyncio.to_thread(self.store.note_seen, peer_id, now_ms())
        if remote_ip and peer.ip != remote_ip and is_tailnet_ip(remote_ip):
            await self._remember_ip(peer_id, remote_ip)
        await self._exchange(ws, peer_id, initiator=False)

    async def _remember_ip(self, peer_id: str, ip: str) -> None:
        def apply(peers: Any) -> bool:
            for p in peers.peers:
                if p.id == peer_id and p.ip != ip:
                    p.ip = ip
                    return True
            return False

        try:
            await self._mutate(apply)
        except Exception:
            logger.opt(exception=True).debug("peers: could not update the address")

    async def _open_session(self, peer: Any) -> Any:
        secret = read_secret(self._workspace, peer.id)
        if secret is None:
            raise PeerError("no_secret")
        ws, _ = await self._connect([peer.host, peer.ip], peer.port)
        try:
            mine = self.self_id()
            nonce_d = auth.new_nonce()
            await ws.send(model.encode({
                "type": "hello", "v": model.PROTOCOL_VERSION,
                "from": mine, "to": peer.id, "nonce": nonce_d,
            }))
            challenge = await self._recv(ws, "challenge")
            nonce_l = challenge.get("nonce")
            if not auth.is_hex(nonce_l, auth.NONCE_BYTES) or not auth.mac_ok(
                secret, challenge.get("mac"), "l", peer.id, mine, nonce_d, nonce_l
            ):
                raise PeerError("refused")
            await ws.send(model.encode({
                "type": "proof", "mac": auth.mac(secret, "d", mine, peer.id, nonce_d, nonce_l),
            }))
            await self._recv(ws, "ready")
        except BaseException:
            await _close(ws)
            raise
        return ws

    async def _deliver(self, peer: Any) -> None:
        ws = await self._open_session(peer)
        try:
            await asyncio.to_thread(self.store.note_seen, peer.id, now_ms())
            await self._exchange(ws, peer.id, initiator=True)
        finally:
            await _close(ws)

    async def _exchange(self, ws: Any, peer_id: str, *, initiator: bool) -> None:
        """Le due code sulla stessa connessione, finché tutte e due hanno finito."""
        from websockets.exceptions import ConnectionClosed

        loop = asyncio.get_running_loop()
        waiting: dict[str, asyncio.Future[tuple[str, str]]] = {}
        remote_done = asyncio.Event()

        async def sender() -> None:
            lock = self._send_locks.setdefault(peer_id, asyncio.Lock())
            if not lock.locked():
                async with lock:
                    while True:
                        rows = await asyncio.to_thread(self.store.pending, peer_id)
                        if not rows:
                            break
                        for row in rows:
                            try:
                                body = await asyncio.to_thread(
                                    files.wire_body, self._workspace, row["kind"], row["body"]
                                )
                            except (OSError, files.FileError) as exc:
                                # Un pezzo che non si legge più (la copia in
                                # uscita non c'è: la coda torna con un
                                # ripristino, la copia no) non parte mai. Va
                                # tolto: la coda è in ordine, e lasciato lì
                                # fermava per sempre tutto quello che viene dopo.
                                logger.warning("peers: dropping {} that can't be read ({})",
                                               row["kind"], type(exc).__name__)
                                await asyncio.to_thread(
                                    self.store.log, peer_id, "sys", "refused",
                                    {"kind": row["kind"], "reason": "unreadable"},
                                )
                                await asyncio.to_thread(self.store.remove, row["id"])
                                continue
                            fut: asyncio.Future[tuple[str, str]] = loop.create_future()
                            waiting[row["id"]] = fut
                            await ws.send(model.encode({
                                "type": "msg", "id": row["id"], "kind": row["kind"],
                                "body": body,
                                "created_ms": row["created_ms"],
                            }))
                            verdict, reason = await asyncio.wait_for(fut, timeout=ACK_TIMEOUT_S)
                            waiting.pop(row["id"], None)
                            if verdict == "nack" and reason == NACK_RETRY and self._may_retry(row["id"]):
                                # L'altra non è riuscita a trattarlo *adesso*
                                # (il suo gestore è caduto): resta in coda e si
                                # riprova, col rinvio di ogni tentativo fallito.
                                # Il rinvio si scrive qui: vale anche quando
                                # questa è la connessione che l'altra ha aperto,
                                # dove nessun giro della coda lo scriverebbe.
                                await asyncio.to_thread(self.store.postpone, peer_id, now_ms())
                                raise PeerError("peer_failed")
                            self._handler_failures.pop(row["id"], None)
                            # Prima la riga in cronologia, poi via dalla coda:
                            # chi vede la coda vuota trova già detto perché.
                            if verdict == "nack":
                                await asyncio.to_thread(
                                    self.store.log, peer_id, "sys", "refused",
                                    {"kind": row["kind"], "reason": reason},
                                )
                            await asyncio.to_thread(self.store.remove, row["id"])
                            if verdict == "ack":
                                self._note_acked(row["id"])
                            if verdict == "nack" and self.on_nack is not None:
                                try:
                                    await self.on_nack(peer_id, row["kind"], reason)
                                except Exception:
                                    logger.opt(exception=True).warning("peers: on_nack failed")
                            if row["kind"] == files.KIND_FILE_PART:
                                files.part_sent(self._workspace, row["body"])
            await ws.send(model.encode({"type": "done"}))

        async def receiver() -> None:
            async for raw in ws:
                frame = model.decode(raw, "msg", "ack", "nack", "done")
                kind = frame["type"]
                if kind == "done":
                    remote_done.set()
                    if not initiator:
                        continue
                elif kind in ("ack", "nack"):
                    fut = waiting.get(frame.get("id"))  # type: ignore[arg-type]
                    if fut is not None and not fut.done():
                        fut.set_result((kind, text_field(frame, "reason", limit=60)))
                else:
                    await ws.send(model.encode(await self._receive(peer_id, frame)))

        send_task = asyncio.create_task(sender())
        recv_task = asyncio.create_task(receiver())
        try:
            if initiator:
                await send_task
                await asyncio.wait_for(remote_done.wait(), timeout=DONE_TIMEOUT_S)
            else:
                # Finisce quando finisce il ricevitore, cioè quando la connessione si
                # chiude. Con FIRST_EXCEPTION un ricevitore finito senza errori non
                # svegliava nessuno, e un mittente fermo sull'``ack`` di un messaggio
                # che non arriverà più teneva aperto il gestore (e la chiusura del
                # server) per ACK_TIMEOUT_S. Quel messaggio resta in coda: il
                # ``finally`` qui sotto ferma il mittente prima che lo tolga.
                done, _ = await asyncio.wait(
                    {send_task, recv_task}, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    if task.exception() is not None:
                        raise task.exception()  # type: ignore[misc]
                await recv_task
        except ConnectionClosed:
            if initiator:
                raise PeerError("closed") from None
        finally:
            for task in (send_task, recv_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(send_task, recv_task, return_exceptions=True)
            for fut in waiting.values():
                if not fut.done():
                    fut.cancel()

    async def _receive(self, peer_id: str, frame: dict[str, Any]) -> dict[str, Any]:
        msg_id = frame.get("id")
        kind = frame.get("kind")
        body = frame.get("body")
        if not is_id(msg_id) or not isinstance(kind, str) or not isinstance(body, dict):
            raise FrameError("bad msg")
        handler = self._handlers.get(kind)
        if handler is None:
            return {"type": "nack", "id": msg_id, "reason": "unsupported"}
        if await asyncio.to_thread(self.store.arrived, peer_id, msg_id):
            return {"type": "ack", "id": msg_id}
        # «Arrivato» si scrive **dopo** che il gestore è riuscito. Scritto prima,
        # un gestore caduto o interrotto a metà lasciava il messaggio segnato
        # come visto: il nuovo invio prendeva l'``ack`` del doppione e nessuno lo
        # trattava più. I gestori reggono un secondo passaggio (le domande e le
        # risposte si riconoscono dal loro ``qid``).
        try:
            await handler(peer_id, body)
        except ValueError:
            # Un messaggio malformato lo sarà anche al prossimo invio: non si riprova.
            logger.opt(exception=True).warning("peers: {} is not a valid message", kind)
            await asyncio.to_thread(self.store.first_arrival, peer_id, msg_id, now_ms())
            return {"type": "nack", "id": msg_id, "reason": "bad"}
        except Exception:
            logger.opt(exception=True).warning("peers: handler for {} failed", kind)
            return {"type": "nack", "id": msg_id, "reason": NACK_RETRY}
        await asyncio.to_thread(self.store.first_arrival, peer_id, msg_id, now_ms())
        return {"type": "ack", "id": msg_id}

    def _may_retry(self, msg_id: str) -> bool:
        """Vero finché un messaggio che l'altra non è riuscita a trattare va riprovato.

        Il conto è in memoria: un riavvio lo azzera, e va bene (il tetto serve a
        non tenere in testa alla coda, per sempre, un messaggio che l'altra non
        tratterà mai).
        """
        count = self._handler_failures.get(msg_id, 0) + 1
        if count > HANDLER_RETRIES:
            self._handler_failures.pop(msg_id, None)
            return False
        self._handler_failures[msg_id] = count
        return True

    # -- La coda ------------------------------------------------------------------------

    async def _pump(self) -> None:
        while not self._stopping:
            try:
                wait = await self._next_wait()
                try:
                    await asyncio.wait_for(self._kick.wait(), timeout=wait)
                except asyncio.TimeoutError:
                    pass
                self._kick.clear()
                if self._stopping:
                    return
                await self._run_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.opt(exception=True).warning("peers: queue round failed")
                await asyncio.sleep(5)

    async def _next_wait(self) -> float:
        due = await asyncio.to_thread(self.store.next_due_ms)
        if due is None:
            return IDLE_CHECK_S
        return max(0.0, min(IDLE_CHECK_S, (due - now_ms()) / 1000))

    async def _run_due(self) -> None:
        cfg = await self._config()
        if not cfg.enabled:
            return
        known = {p.id: p for p in cfg.peers}
        for peer_id in await asyncio.to_thread(self.store.due_peers, now_ms()):
            peer = known.get(peer_id)
            if peer is None:
                await asyncio.to_thread(self.store.drop_peer, peer_id)
                continue
            wakes = self._wakes
            try:
                await self._deliver(peer)
                # Un'altra connessione con quella Jenny sta già mandando la
                # coda (ha chiamato lei, o un file sta passando): questa non
                # ha mandato niente, e le righe restano «pronte». Senza una
                # pausa il giro la richiamava subito, a centinaia di
                # connessioni al secondo (677 in 3 s, misurate il 22/11/2026).
                lock = self._send_locks.get(peer_id)
                if lock is not None and lock.locked():
                    now = now_ms()
                    await asyncio.to_thread(
                        self.store.defer, peer_id, now, now + int(BUSY_RETRY_S * 1000)
                    )
            except Exception as exc:
                code = exc.code if isinstance(exc, PeerError) else type(exc).__name__
                now = now_ms()
                if code != "peer_failed":  # quel rinvio l'ha già scritto chi mandava
                    await asyncio.to_thread(self.store.postpone, peer_id, now)
                await asyncio.to_thread(self.store.note_failure, peer_id, now, code)
                logger.info("peers: {} not reached ({}), will retry", peer.name, code)
                # Una sveglia arrivata durante il tentativo vale ancora: il
                # rinvio appena scritto l'avrebbe coperta.
                if self._wakes != wakes:
                    self.wake(peer_id)

    # -- I gestori di questo passo ----------------------------------------------------------

    async def _on_ping(self, peer_id: str, body: dict[str, Any]) -> None:
        await asyncio.to_thread(self.store.log, peer_id, "in", KIND_PING, {})

    async def _on_file_part(self, peer_id: str, body: dict[str, Any]) -> None:
        peer = await self._peer(peer_id)
        name = peer.name if peer is not None else peer_id[:8]
        done = await asyncio.to_thread(files.receive_part, self._workspace, peer_id, name, body)
        if done is not None:
            await asyncio.to_thread(
                self.store.log, peer_id, "in", "file",
                {"name": done["name"], "size": done["size"], "path": done["path"]},
            )

    async def _on_unpair(self, peer_id: str, body: dict[str, Any]) -> None:
        logger.info("peers: {} unpaired us", peer_id[:8])
        # Dopo l'``ack``: chi ci scollega aspetta la risposta su questa
        # connessione, e il segreto serve ancora a chiuderla bene.
        task = asyncio.get_running_loop().create_task(self._forget_later(peer_id))
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _forget_later(self, peer_id: str) -> None:
        await asyncio.sleep(1.0)
        try:
            await self._forget(peer_id)
            await asyncio.to_thread(self.store.log, peer_id, "sys", "removed_by_other", {})
        except Exception:
            logger.opt(exception=True).warning("peers: could not forget {}", peer_id[:8])


async def _close(ws: Any) -> None:
    try:
        await ws.close()
    except Exception:
        pass


__all__ = ["PeerError", "PeerLink", "clean_name"]
