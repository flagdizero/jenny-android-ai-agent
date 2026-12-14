"""Un server IMAP finto, su un socket vero, che ricorda i comandi che riceve.

Serve a provare ``jenny/apps/mail.py`` con ``imaplib`` vero dall'altra parte: quel
che un test guarda sono le **righe arrivate sul filo** (``EXAMINE`` e non
``SELECT``, ``BODY.PEEK`` e non ``BODY``), non le chiamate a un oggetto finto.
Parla in chiaro e solo quanto basta: ``CAPABILITY``, ``LOGIN``, ``LIST``,
``EXAMINE``/``SELECT``, ``UID SEARCH``, ``UID FETCH``, ``LOGOUT``.
"""

from __future__ import annotations

import imaplib
import re
import socket
import threading
from typing import Any

LIST_ROWS = (
    r'(\HasNoChildren) "." "INBOX"',
    r'(\HasNoChildren \Sent) "." "INBOX.Sent"',
    r'(\HasNoChildren) "." "INBOX.Bozze"',
    r'(\Noselect \HasChildren) "." "INBOX.Clienti"',
    r'(\HasNoChildren) "." "INBOX.Caff&AOg-"',
)


class FakeImap:
    """Un server per una casella con i messaggi *messages* (``uid → bytes``)."""

    def __init__(self, messages: dict[int, bytes], *, password: str = "pw-right-1",
                 capabilities: str = "IMAP4rev1") -> None:
        self.messages = dict(messages)
        self.password = password
        self.capabilities = capabilities
        self.commands: list[str] = []
        self._server = socket.create_server(("127.0.0.1", 0))
        self.port = self._server.getsockname()[1]
        self._closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        self._closed = True
        self._server.close()

    def verbs(self) -> list[str]:
        """Il verbo di ogni comando ricevuto (``UID FETCH`` → ``UID FETCH``)."""
        out = []
        for line in self.commands:
            words = line.split()
            if not words:  # byte che non sono un comando (un saluto TLS, per dire)
                continue
            out.append(" ".join(words[:2]) if words[0] == "UID" else words[0])
        return out

    def client(self, user: str, password: str) -> Any:
        """Un ``imaplib.IMAP4`` già dentro: il ``connect`` di prova per ``MicroMail``."""
        conn = imaplib.IMAP4("127.0.0.1", self.port, timeout=5)
        conn.login(user, password)
        return conn

    # ── il server ──

    def _accept(self) -> None:
        while not self._closed:
            try:
                conn, _addr = self._server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        stream = conn.makefile("rwb")

        def send(line: str | bytes) -> None:
            stream.write((line.encode() if isinstance(line, str) else line) + b"\r\n")
            stream.flush()

        try:
            send("* OK ready")
            while raw := stream.readline():
                text = raw.decode("utf-8", "replace").rstrip("\r\n")
                literal = re.search(r"\{(\d+)\}\Z", text)
                if literal:
                    send("+ go on")
                    body = stream.read(int(literal.group(1)))
                    stream.readline()
                    text += " <" + body.decode("utf-8", "replace") + ">"
                tag, _, rest = text.partition(" ")
                self.commands.append(rest)
                if not self._answer(tag, rest, send):
                    return
        except (OSError, ValueError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _answer(self, tag: str, rest: str, send: Any) -> bool:
        upper = rest.upper()
        if upper.startswith("CAPABILITY"):
            send(f"* CAPABILITY {self.capabilities}")
        elif upper.startswith("LOGIN"):
            if f'"{self.password}"' not in rest:
                # Come certi server veri, rimanda indietro quel che ha ricevuto.
                send(f"{tag} NO [AUTHENTICATIONFAILED] bad credentials: {rest[6:]}")
                return True
        elif upper.startswith("LIST"):
            for row in LIST_ROWS:
                send(f"* LIST {row}")
        elif upper.startswith("EXAMINE"):
            send(f"* {len(self.messages)} EXISTS")
            send(f"{tag} OK [READ-ONLY] done")
            return True
        elif upper.startswith("SELECT"):
            send(f"* {len(self.messages)} EXISTS")
            send(f"{tag} OK [READ-WRITE] done")
            return True
        elif upper.startswith("UID SEARCH"):
            send("* SEARCH " + " ".join(str(uid) for uid in sorted(self.messages)))
        elif upper.startswith("UID FETCH"):
            self._fetch(rest, send)
        elif upper.startswith("LOGOUT"):
            send("* BYE")
            send(f"{tag} OK bye")
            return False
        else:
            send(f"{tag} BAD unknown command")
            return True
        send(f"{tag} OK done")
        return True

    def _fetch(self, rest: str, send: Any) -> None:
        wanted = [int(uid) for uid in rest.split()[2].split(",")]
        partial = re.search(r"BODY\.PEEK\[\]<0\.(\d+)>", rest)
        for seq, uid in enumerate(sorted(self.messages), start=1):
            if uid not in wanted:
                continue
            raw = self.messages[uid]
            if partial:
                payload, item = raw[: int(partial.group(1))], "BODY[]<0>"
            else:
                payload = raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                item = "BODY[HEADER.FIELDS (FROM TO SUBJECT DATE)]"
            # Le bandierine dopo il corpo, come fa più di un server vero.
            send(f"* {seq} FETCH (UID {uid} RFC822.SIZE {len(raw)} {item} "
                 f"{{{len(payload)}}}".encode() + b"\r\n" + payload + rb" FLAGS (\Seen))")
