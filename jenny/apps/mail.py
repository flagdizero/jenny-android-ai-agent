"""``ctx.mail``: la posta dell'utente per una funzione d'app, e basta.

Un'app con un segreto ``mail`` riceve nelle sue funzioni con ``"mail": "read"`` un
:class:`MicroMail`: cerca e legge nelle caselle che l'utente ha dato a quel segreto
(``jenny/apps/keyring.py``). È il fratello di ``ctx.http``
(``jenny/board/micro.py::MicroHttp``), con le stesse promesse:

- **la password non arriva al codice dell'app.** Il login lo fa questo modulo; il
  codice sceglie una casella per id, nome o indirizzo, e la password si toglie da
  ogni errore che torna;
- **la destinazione non la sceglie il codice.** Il server è quello che l'utente
  ha scritto con la password; l'indirizzo si controlla a ogni connessione
  (``security.network.mail_target_addresses``) e il socket va a quello controllato;
- **solo TLS**, col certificato verificato: sulla 143 con ``STARTTLS`` prima del
  login, altrove da subito;
- **una funzione che legge non cambia niente**: la cartella si apre con
  ``EXAMINE`` e i messaggi si scaricano con ``BODY.PEEK``, quindi leggere non
  segna nemmeno «letta». Non è un interruttore che il codice dell'app possa
  girare: qui i comandi che scrivono non ci sono;
- **tetti** a comandi, risultati e byte, come per ``ctx.http``.

**Dove gira.** Il codice dell'app sta su un thread guardato di ``python_exec``
(niente socket, file solo nel workspace). La rete di questo modulo gira su un
thread **suo** (:func:`_io`): fra i due passano solo testi e numeri, già
ricopiati, e dall'altra parte non gira mai codice dell'app.
"""

from __future__ import annotations

import email
import email.policy
import email.utils
import imaplib
import json
import re
import socket
import ssl
import threading
import weakref
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import date
from typing import Any

from jenny.apps.keyring import STARTTLS_PORT, Mailbox
from jenny.board.micro import MicroUnreachableError, MissingSecretError

#: Quanto aspetta un comando al server prima di valere «non raggiungibile».
IO_TIMEOUT_S = 15.0
#: Quanti comandi al server per chiamata, con il ``timeout`` di default; una
#: funzione più lunga ne ha in proporzione (``functions._mail_budget``).
MAX_COMMANDS = 24
#: Quante intestazioni torna una ricerca, al più.
MAX_RESULTS = 50
DEFAULT_RESULTS = 20
#: Quanto di un messaggio si scarica, e quanto testo se ne dà.
MAX_MESSAGE_BYTES = 256 * 1024
MAX_TEXT_CHARS = 20_000
MAX_ATTACHMENTS = 20
_MAX_TERM_CHARS = 200
_MAX_FOLDER_CHARS = 200
_HEADER_CHARS = 300

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# Il ruolo di una cartella: prima da quel che dichiara il server (``SPECIAL-USE``),
# poi dal nome, per chi non lo dichiara.
_ROLE_FLAGS = {"\\sent": "sent", "\\drafts": "drafts", "\\trash": "trash",
               "\\junk": "junk", "\\archive": "archive", "\\all": "all"}
_ROLE_NAMES = {
    "sent": "sent", "sent items": "sent", "sent messages": "sent", "inviata": "sent",
    "inviati": "sent", "posta inviata": "sent",
    "drafts": "drafts", "draft": "drafts", "bozze": "drafts",
    "trash": "trash", "deleted items": "trash", "deleted messages": "trash",
    "cestino": "trash", "posta eliminata": "trash",
    "junk": "junk", "spam": "junk", "posta indesiderata": "junk",
    "archive": "archive", "archivio": "archive",
}
_LIST_RE = re.compile(rb'\((?P<flags>[^)]*)\) (?P<delim>"(?:[^"\\]|\\.)*"|NIL) (?P<name>.*)\Z',
                      re.DOTALL)
_UID_RE = re.compile(rb"\bUID (\d+)")
_SIZE_RE = re.compile(rb"\bRFC822\.SIZE (\d+)")
_FLAGS_RE = re.compile(rb"\bFLAGS \(([^)]*)\)")

Connect = Callable[[Mailbox], Any]


class MissingMailboxError(MissingSecretError):
    """Una casella che manca, o che il server non fa più entrare: tocca all'utente."""


class _NoMail:
    def __getattr__(self, _name: str) -> Any:
        raise PermissionError("this function does not declare mail: add \"mail\": \"read\" "
                              "to it in app.json, and \"mail\": true at the top")


# ── la rete, su un thread che non è quello dell'app ─────────────────────────

_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()


def _io(call: Callable[[], Any], timeout_s: float) -> Any:
    """Esegue *call* fuori dal thread dell'app e ne aspetta il risultato."""
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="appmail")
    future = _pool.submit(call)
    try:
        return future.result(timeout=timeout_s)
    except FutureTimeout:
        future.cancel()
        raise MicroUnreachableError("the mail server did not answer in time") from None


def _ssl_context() -> ssl.SSLContext:
    # Lo store dei certificati di Android il runtime Python non lo vede: le CA
    # sono quelle di ``certifi``, le stesse che usa httpx per ``ctx.http``.
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:  # pragma: no cover — certifi arriva con httpx
        return ssl.create_default_context()


def _open_socket(rows: list[tuple], timeout: float) -> socket.socket:
    """Un socket verso il primo degli indirizzi **già controllati** che risponde."""
    last: OSError | None = None
    for family, kind, proto, _name, sockaddr in rows:
        sock = socket.socket(family, kind, proto)
        sock.settimeout(timeout)
        try:
            sock.connect(sockaddr)
        except OSError as exc:
            last = exc
            sock.close()
            continue
        return sock
    raise last or OSError("no address to connect to")


class _PinnedImapSsl(imaplib.IMAP4_SSL):
    """``IMAP4_SSL`` che si collega agli indirizzi controllati, non al nome."""

    def __init__(self, host: str, port: int, rows: list[tuple], context: ssl.SSLContext,
                 timeout: float) -> None:
        self._rows = rows
        super().__init__(host, port, ssl_context=context, timeout=timeout)

    def _create_socket(self, timeout: float | None) -> Any:  # type: ignore[override]
        sock = _open_socket(self._rows, timeout or IO_TIMEOUT_S)
        return self.ssl_context.wrap_socket(sock, server_hostname=self.host)


class _PinnedImap(imaplib.IMAP4):
    """``IMAP4`` in chiaro, solo per passare subito a TLS con ``STARTTLS``."""

    def __init__(self, host: str, port: int, rows: list[tuple], timeout: float) -> None:
        self._rows = rows
        super().__init__(host, port, timeout=timeout)

    def _create_socket(self, timeout: float | None) -> Any:  # type: ignore[override]
        return _open_socket(self._rows, timeout or IO_TIMEOUT_S)


def _said(exc: BaseException) -> str:
    """Quel che ha detto il server, come testo: su Python 3.11 ``imaplib`` lo dà in byte."""
    first = exc.args[0] if exc.args else ""
    if isinstance(first, (bytes, bytearray)):
        return bytes(first).decode("utf-8", "replace")
    return str(exc)


def connect(box: Mailbox) -> Any:
    """La connessione vera a *box*, già dentro (``LOGIN`` fatto), in TLS."""
    from jenny.security.network import mail_target_addresses

    try:
        rows = mail_target_addresses(box.host, box.port)
    except ValueError as exc:
        raise PermissionError(f"blocked address: {exc}") from None
    context = _ssl_context()
    if box.port == STARTTLS_PORT:
        conn: Any = _PinnedImap(box.host, box.port, rows, IO_TIMEOUT_S)
        # Senza TLS non parte nessuna password: ``starttls`` solleva se il server
        # non lo offre, e il login sta dopo.
        conn.starttls(ssl_context=context)
    else:
        conn = _PinnedImapSsl(box.host, box.port, rows, context, IO_TIMEOUT_S)
    conn.login(box.user, box.password)
    return conn


def check(box: Mailbox, *, opener: Connect | None = None) -> None:
    """Prova *box* prima di salvarla: entra ed esce. Solleva col motivo, senza password.

    :class:`MissingMailboxError` se il server rifiuta il login,
    ``MicroUnreachableError`` se non si raggiunge, ``PermissionError`` se
    l'indirizzo è di quelli a cui un'app non arriva.
    """
    def clean(text: str) -> str:
        return text.replace(box.password, "<password>") if box.password else text

    def work() -> None:
        conn = (opener or connect)(box)
        try:
            conn.logout()
        except Exception:  # noqa: BLE001 — è entrata: l'uscita non conta
            pass

    try:
        _io(work, IO_TIMEOUT_S * 2)
    except (MicroUnreachableError, PermissionError):
        raise
    except imaplib.IMAP4.abort as exc:
        raise MicroUnreachableError(clean(f"mail server: {exc}")) from None
    except imaplib.IMAP4.error as exc:
        raise MissingMailboxError(
            clean(f"mail_login: the server refused the login ({_said(exc)})")) from None
    except (OSError, ssl.SSLError, EOFError) as exc:
        raise MicroUnreachableError(clean(f"{type(exc).__name__}: {exc}")) from None


# ── le parole del protocollo ────────────────────────────────────────────────


def _encode_folder(name: str) -> str:
    """Il nome di una cartella in UTF-7 modificato (RFC 3501 §5.1.3)."""
    import base64

    out: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if run:
            raw = "".join(run).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode("ascii").rstrip("=")
                       .replace("/", ",") + "-")
            run.clear()

    for ch in name:
        if 0x20 <= ord(ch) <= 0x7E:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            run.append(ch)
    flush()
    return "".join(out)


def _decode_folder(raw: str) -> str:
    import base64

    def one(match: re.Match[str]) -> str:
        body = match.group(1)
        if not body:
            return "&"
        padded = body.replace(",", "/") + "=" * (-len(body) % 4)
        try:
            return base64.b64decode(padded).decode("utf-16-be")
        except (ValueError, UnicodeDecodeError):
            return match.group(0)

    return re.sub(r"&([^-]*)-", one, raw)


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _plain_text(value: Any, what: str, limit: int) -> str:
    """*value* come testo di una riga: niente ritorni a capo, che in IMAP chiudono
    il comando e ne aprirebbero un altro."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{what} must be a non-empty text")
    text = value.strip()
    if len(text) > limit or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        raise ValueError(f"{what} must be one line of at most {limit} characters")
    return text


def _imap_date(value: Any, what: str) -> str:
    try:
        day = date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ValueError(f"{what} is a date like 2026-12-31") from None
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year:04d}"


def _header(msg: Any, name: str) -> str:
    try:
        value = msg.get(name)
    except Exception:  # noqa: BLE001 — un'intestazione scritta male non ferma la lettura
        value = None
    return " ".join(str(value).split())[:_HEADER_CHARS] if value is not None else ""


def _sent_at(msg: Any) -> str:
    raw = _header(msg, "Date")
    try:
        return email.utils.parsedate_to_datetime(raw).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        return raw


def _flags(meta: bytes) -> list[str]:
    match = _FLAGS_RE.search(meta)
    if match is None:
        return []
    return sorted(flag.decode("ascii", "replace").lstrip("\\").lower()
                  for flag in match.group(1).split())


def _fetched(data: list[Any]) -> list[tuple[bytes, bytes]]:
    """Le risposte di una ``FETCH`` come coppie (attributi, corpo).

    ``imaplib`` dà una tupla (riga con gli attributi, corpo) per messaggio, seguita
    da un pezzo di chiusura dove il server può aver messo altri attributi.
    """
    out: list[tuple[bytes, bytes]] = []
    for index, item in enumerate(data):
        if not isinstance(item, tuple) or len(item) < 2:
            continue
        meta = bytes(item[0])
        after = data[index + 1] if index + 1 < len(data) else b""
        if isinstance(after, (bytes, bytearray)):
            meta += b" " + bytes(after)
        out.append((meta, bytes(item[1])))
    return out


def _summary(meta: bytes, head: bytes) -> dict[str, Any]:
    msg = email.message_from_bytes(head, policy=email.policy.default)
    uid = _UID_RE.search(meta)
    size = _SIZE_RE.search(meta)
    return {
        "uid": int(uid.group(1)) if uid else 0,
        "from": _header(msg, "From"), "to": _header(msg, "To"),
        "subject": _header(msg, "Subject"), "date": _sent_at(msg),
        "flags": _flags(meta), "size": int(size.group(1)) if size else 0,
    }


def _body_text(msg: Any) -> str:
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
    except Exception:  # noqa: BLE001 — una struttura rotta: nessun testo, non un errore
        part = None
    if part is None:
        return ""
    try:
        text = part.get_content()
    except Exception:  # noqa: BLE001 — un charset sconosciuto, un pezzo tagliato a metà
        raw = part.get_payload(decode=True) or b""
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    if not isinstance(text, str):
        return ""
    if part.get_content_type() == "text/html":
        from jenny.agent.tools.android_web import _to_markdown

        text = _to_markdown(text)
    return text.strip()


def _attachments(msg: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    try:
        parts = list(msg.iter_attachments())
    except Exception:  # noqa: BLE001
        return out
    for part in parts[:MAX_ATTACHMENTS]:
        payload = part.get_payload(decode=True)
        out.append({
            "name": " ".join(str(part.get_filename() or "").split())[:_HEADER_CHARS],
            "type": part.get_content_type(),
            "size": len(payload) if isinstance(payload, bytes) else 0,
        })
    return out


def _folder_row(line: Any) -> dict[str, str] | None:
    """Una riga di ``LIST``: nome e ruolo, o ``None`` per una cartella che non si apre."""
    if isinstance(line, tuple):  # il nome è arrivato come letterale
        line = bytes(line[0]).rsplit(b"{", 1)[0] + _quoted(
            bytes(line[1]).decode("utf-8", "replace")).encode("utf-8")
    if not isinstance(line, (bytes, bytearray)):
        return None
    match = _LIST_RE.match(bytes(line).strip())
    if match is None:
        return None
    flags = [f.decode("ascii", "replace").lower() for f in match.group("flags").split()]
    if "\\noselect" in flags or "\\nonexistent" in flags:
        return None
    raw = match.group("name").strip().decode("utf-8", "replace")
    if raw.startswith('"') and raw.endswith('"') and len(raw) >= 2:
        raw = raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    name = _decode_folder(raw)
    delim = match.group("delim").strip(b'"').decode("ascii", "replace")
    role = next((_ROLE_FLAGS[f] for f in flags if f in _ROLE_FLAGS), "")
    if not role:
        leaf = name.rsplit(delim, 1)[-1] if delim and delim != "NIL" else name
        role = "inbox" if name.upper() == "INBOX" else _ROLE_NAMES.get(leaf.lower(), "")
    return {"name": name, "role": role}


# ── quel che vede l'app ─────────────────────────────────────────────────────


class _Session:
    """Il lato di una chiamata che il codice dell'app non ha in mano: le caselle
    con la password, le connessioni aperte. Vive in :data:`_SESSIONS`, e lo tocca
    solo il thread della rete."""

    def __init__(self, boxes: list[Mailbox], opener: Connect) -> None:
        self.boxes = {box.id: box for box in boxes}
        self.opener = opener
        self.open: dict[str, Any] = {}
        self.selected: dict[str, str] = {}

    def clean(self, text: str) -> str:
        for box in self.boxes.values():
            if box.password:
                text = text.replace(box.password, "<password>")
        return text

    def drop(self, box_id: str) -> None:
        conn = self.open.pop(box_id, None)
        self.selected.pop(box_id, None)
        if conn is not None:
            try:
                conn.shutdown()
            except Exception:  # noqa: BLE001 — una connessione già caduta
                pass

    def close(self) -> None:
        for box_id, conn in list(self.open.items()):
            try:
                conn.logout()
            except Exception:  # noqa: BLE001
                self.open[box_id] = conn
                self.drop(box_id)
        self.open.clear()
        self.selected.clear()


_SESSIONS: dict[str, _Session] = {}


def _work(token: str, box_id: str, call: Callable[[_Session, Any], Any]) -> Any:
    """*call* sulla connessione di *box_id*: gira sul thread della rete, e ogni
    errore ne esce già senza password."""
    session = _SESSIONS.get(token)
    if session is None:
        raise RuntimeError("ctx.mail is only for the call it was given to")
    box = session.boxes[box_id]
    logged_in = box_id in session.open
    try:
        conn = session.open.get(box_id)
        if conn is None:
            conn = session.opener(box)
            session.open[box_id] = conn
            logged_in = True
        return call(session, conn)
    except (MissingSecretError, MicroUnreachableError, PermissionError, ValueError) as exc:
        raise type(exc)(session.clean(str(exc))) from None
    except imaplib.IMAP4.abort as exc:
        session.drop(box_id)
        raise MicroUnreachableError(session.clean(f"mail server: {exc}")) from None
    except imaplib.IMAP4.error as exc:
        text = session.clean(_said(exc))
        if not logged_in:
            # Il rifiuto è arrivato al login: la password è sbagliata o cambiata.
            raise MissingMailboxError(
                f"mail_login: the server refused the login for {box.label} ({text}) — "
                "the user enters the password again in the app"
            ) from None
        raise RuntimeError(f"mail server refused: {text}") from None
    except (OSError, ssl.SSLError, EOFError) as exc:
        session.drop(box_id)
        raise MicroUnreachableError(
            session.clean(f"{type(exc).__name__}: {exc}")) from None


def _forget(token: str) -> None:
    """La chiamata è finita (o il suo ``ctx.mail`` non lo tiene più nessuno): via le
    caselle dalla memoria, e chiuse le connessioni rimaste."""
    session = _SESSIONS.pop(token, None)
    if session is not None and session.open and _pool is not None:
        try:
            _pool.submit(session.close)
        except RuntimeError:  # il processo si sta chiudendo
            pass


def _abandon(token: str, box_id: str) -> None:
    session = _SESSIONS.get(token)
    if session is not None:
        session.drop(box_id)


def _ok(typ: Any, data: Any, what: str) -> None:
    if typ != "OK":
        detail = b" ".join(d for d in (data or []) if isinstance(d, (bytes, bytearray)))
        raise RuntimeError(
            f"mail server refused {what}: {detail.decode('utf-8', 'replace')[:200]}")


class MicroMail:
    """``ctx.mail``: le caselle che l'utente ha dato a quest'app.

    *boxes* sono le caselle con la password (``keyring.mail_for_run``); *connect*
    apre la connessione (di prova nei test). In questa versione si legge e basta.

    **Questo oggetto non tiene la password**: va in mano al codice dell'app, e ha
    solo quel che l'app può sapere (id, nome, indirizzo) più un gettone. Le caselle
    intere stanno in :data:`_SESSIONS`, dove le prende il thread della rete.
    """

    def __init__(self, boxes: list[Mailbox], *, max_commands: int = MAX_COMMANDS,
                 connect: Connect | None = None) -> None:
        import secrets

        self._accounts = [{"id": box.id, "label": box.label, "address": box.address}
                          for box in boxes]
        self._max = max_commands
        self._count = 0
        self._selected: dict[str, str] = {}
        self._token = secrets.token_hex(16)
        _SESSIONS[self._token] = _Session(list(boxes), connect or globals()["connect"])
        # Chi fa girare la funzione chiama ``close``; se non ci arriva (un thread
        # rimasto incastrato, un errore prima di partire) le caselle se ne vanno
        # comunque con l'oggetto.
        weakref.finalize(self, _forget, self._token)

    # ── casella, comandi ──

    def _account(self, account: Any) -> dict[str, str]:
        if not self._accounts:
            raise MissingMailboxError(
                "missing_mailbox: this app has no mailbox yet — the user adds one in the "
                "app itself")
        if account is None and len(self._accounts) == 1:
            return self._accounts[0]
        wanted = account.strip().lower() if isinstance(account, str) else ""
        for row in self._accounts:
            if wanted and wanted in (row["id"], row["label"].lower(), row["address"].lower()):
                return row
        known = ", ".join(row["label"] for row in self._accounts)
        raise ValueError(f"unknown mailbox {account!r}: this app has {known}")

    def _run(self, box_id: str, call: Callable[[_Session, Any], Any]) -> Any:
        """*call* sulla connessione della casella, fuori dal thread dell'app."""
        self._count += 1
        if self._count > self._max:
            raise PermissionError(f"at most {self._max} mail commands per run")
        token = self._token
        try:
            return _io(lambda: _work(token, box_id, call), IO_TIMEOUT_S * 2)
        except MicroUnreachableError:
            # Caduta, o nessuna risposta in tempo: quella connessione non si riusa
            # (un comando potrebbe essere ancora a metà), e la cartella va riaperta.
            _abandon(token, box_id)
            self._selected.pop(box_id, None)
            raise

    def close(self) -> None:
        """Chiude tutte le connessioni: lo chiama chi ha fatto girare la funzione."""
        session = _SESSIONS.pop(self._token, None)
        self._selected.clear()
        if session is None:
            return
        try:
            _io(session.close, 5.0)
        except Exception:  # noqa: BLE001 — chiudere non fallisce mai per chi chiama
            pass

    def _examine(self, box_id: str, folder: str) -> None:
        """Apre *folder* in sola lettura (``EXAMINE``), se non è già quella aperta."""
        if self._selected.get(box_id) == folder:
            return
        mailbox = _quoted(_encode_folder(folder))

        def call(_session: _Session, conn: Any) -> None:
            typ, data = conn.select(mailbox, readonly=True)
            _ok(typ, data, f"the folder {folder!r}")

        self._run(box_id, call)
        self._selected[box_id] = folder

    # ── le operazioni ──

    def accounts(self) -> list[dict[str, str]]:
        """Le caselle di quest'app: ``[{id, label, address}]``. Mai la password."""
        return [dict(row) for row in self._accounts]

    def folders(self, account: Any = None) -> list[dict[str, str]]:
        """Le cartelle della casella: ``[{name, role}]``, con ``role`` fra ``inbox``,
        ``sent``, ``drafts``, ``trash``, ``junk``, ``archive``, ``all`` o vuoto."""
        box_id = self._account(account)["id"]

        def call(_session: _Session, conn: Any) -> list[Any]:
            typ, data = conn.list()
            _ok(typ, data, "the folder list")
            return list(data or [])

        rows = [_folder_row(line) for line in self._run(box_id, call)]
        return [row for row in rows if row is not None]

    def search(self, account: Any = None, folder: Any = "INBOX", *, unseen: Any = None,
               sender: Any = None, subject: Any = None, text: Any = None,
               since: Any = None, before: Any = None,
               limit: Any = DEFAULT_RESULTS) -> list[dict[str, Any]]:
        """Le intestazioni dei messaggi che corrispondono, dal più recente.

        ``[{uid, from, to, subject, date, flags, size}]``. *unseen* vero per le non
        lette, falso per le lette; *since*/*before* sono date (``2026-12-31``).
        """
        box_id = self._account(account)["id"]
        name = _plain_text(folder, "folder", _MAX_FOLDER_CHARS)
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit is a number, 1 or more")
        limit = min(limit, MAX_RESULTS)
        criteria: list[str] = []
        if unseen is not None:
            criteria.append("UNSEEN" if unseen else "SEEN")
        if since is not None:
            criteria += ["SINCE", _imap_date(since, "since")]
        if before is not None:
            criteria += ["BEFORE", _imap_date(before, "before")]
        literal: tuple[str, bytes] | None = None
        for key, value in (("FROM", sender), ("SUBJECT", subject), ("TEXT", text)):
            if value is None:
                continue
            term = _plain_text(value, key.lower(), _MAX_TERM_CHARS)
            if term.isascii():
                criteria += [key, _quoted(term)]
            elif literal is None:
                literal = (key, term.encode("utf-8"))
            else:
                raise ValueError("only one of sender, subject and text can have "
                                 "non-ASCII characters in one search")
        if literal is not None:
            # Un testo non ASCII viaggia come letterale, e ``imaplib`` ne sa mandare
            # uno solo, in fondo al comando.
            criteria = ["CHARSET", "UTF-8", *criteria, literal[0]]
        elif not criteria:
            criteria = ["ALL"]
        self._examine(box_id, name)

        def find(_session: _Session, conn: Any) -> list[int]:
            if literal is not None:
                conn.literal = literal[1]
            typ, data = conn.uid("SEARCH", *criteria)
            _ok(typ, data, "the search")
            found = data[0].split() if data and isinstance(data[0], (bytes, bytearray)) else []
            return sorted((int(uid) for uid in found if uid.isdigit()), reverse=True)

        uids = self._run(box_id, find)[:limit]
        if not uids:
            return []
        wanted = ",".join(str(uid) for uid in uids)

        def fetch(_session: _Session, conn: Any) -> list[Any]:
            typ, data = conn.uid(
                "FETCH", wanted,
                "(UID FLAGS RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])")
            _ok(typ, data, "the message list")
            return list(data or [])

        rows = [_summary(meta, head) for meta, head in _fetched(self._run(box_id, fetch))]
        return sorted((row for row in rows if row["uid"]), key=lambda r: r["uid"],
                      reverse=True)

    def read(self, account: Any = None, folder: Any = "INBOX", uid: Any = None) -> dict[str, Any]:
        """Un messaggio: intestazioni, testo e l'elenco degli allegati (non scaricati).

        Leggerlo non lo segna come letto. ``truncated`` dice che il messaggio era più
        lungo di quel che si scarica, o il testo di quel che si dà.
        """
        box_id = self._account(account)["id"]
        name = _plain_text(folder, "folder", _MAX_FOLDER_CHARS)
        if isinstance(uid, bool) or not isinstance(uid, int) or uid < 1:
            raise ValueError("uid is the number search() gave for the message")
        self._examine(box_id, name)
        number = str(int(uid))

        def fetch(_session: _Session, conn: Any) -> list[Any]:
            typ, data = conn.uid(
                "FETCH", number,
                f"(UID FLAGS RFC822.SIZE BODY.PEEK[]<0.{MAX_MESSAGE_BYTES}>)")
            _ok(typ, data, "the message")
            return list(data or [])

        parts = _fetched(self._run(box_id, fetch))
        if not parts:
            raise ValueError(f"no message {uid} in {name!r}")
        meta, raw = parts[0]
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        out = _summary(meta, raw)
        out["uid"] = out["uid"] or int(uid)
        out["cc"] = _header(msg, "Cc")
        body = _body_text(msg)
        out["truncated"] = out["size"] > MAX_MESSAGE_BYTES or len(body) > MAX_TEXT_CHARS
        out["text"] = body[:MAX_TEXT_CHARS]
        out["attachments"] = _attachments(msg)
        # Il risultato torna al codice dell'app e poi a chi l'ha chiamata: solo JSON.
        return json.loads(json.dumps(out, ensure_ascii=False))


__all__ = [
    "DEFAULT_RESULTS",
    "IO_TIMEOUT_S",
    "MAX_COMMANDS",
    "MAX_MESSAGE_BYTES",
    "MAX_RESULTS",
    "MAX_TEXT_CHARS",
    "MicroMail",
    "MissingMailboxError",
    "check",
    "connect",
]
