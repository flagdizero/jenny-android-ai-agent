"""``ctx.mail`` (``jenny/apps/mail.py``): la posta per una funzione d'app.

Dall'altra parte c'è un server IMAP finto su un socket vero
(``tests/support/fake_imap.py``), con ``imaplib`` vero in mezzo: quel che si
guarda sono i comandi arrivati sul filo. Le promesse provate qui: una funzione che
legge non cambia niente (``EXAMINE``, ``BODY.PEEK``), la password non esce in
nessun errore né sta sull'oggetto dato all'app, niente login senza TLS.
"""

from __future__ import annotations

import json
import stat
from collections.abc import Iterator
from email.message import EmailMessage
from pathlib import Path

import pytest

from jenny.apps import keyring, mail
from jenny.apps.executor import AppFunctionError, call_function
from jenny.apps.keyring import Mailbox
from jenny.apps.manifest import AppSecret
from jenny.board.micro import MicroUnreachableError
from tests.support.fake_imap import FakeImap

PASSWORD = "pw-right-1"
BOX = Mailbox(id="0a1b2c3d", label="Lavoro", address="anna@example.com",
              host="imaps.example.com", port=993, user="anna@example.com", password=PASSWORD)
#: I comandi che cambierebbero la casella: una funzione che legge non ne manda nessuno.
WRITING = ("SELECT", "STORE", "UID STORE", "EXPUNGE", "UID EXPUNGE", "APPEND", "COPY",
           "UID COPY", "MOVE", "UID MOVE", "DELETE", "CREATE", "RENAME")


def _message(subject: str, sender: str, *, text: str | None = None, html: str | None = None,
             attachment: tuple[str, bytes] | None = None) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "anna@example.com"
    msg["Subject"] = subject
    msg["Date"] = "Mon, 07 Dec 2026 09:30:00 +0100"
    if text is not None:
        msg.set_content(text)
    if html is not None:
        if text is None:
            msg.set_content(html, subtype="html")
        else:
            msg.add_alternative(html, subtype="html")
    if attachment is not None:
        msg.add_attachment(attachment[1], maintype="application", subtype="pdf",
                           filename=attachment[0])
    return msg.as_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


MESSAGES = {
    3: _message("Fattura di dicembre: perché è così", "Bianchi <bianchi@example.com>",
                text="Buongiorno,\nin allegato la fattura.\n"),
    7: _message("Preventivo", "rossi@example.com",
                html="<html><body><script>alert(1)</script><p>Ecco il "
                     "<a href='https://example.com/p'>preventivo</a>.</p></body></html>",
                attachment=("preventivo.pdf", b"%PDF-1.4 finto")),
    12: _message("Lungo", "verdi@example.com", text="riga lunga\n" * 40_000),
}


@pytest.fixture
def server() -> Iterator[FakeImap]:
    fake = FakeImap(MESSAGES, password=PASSWORD)
    yield fake
    fake.close()


@pytest.fixture
def box_mail(server: FakeImap) -> Iterator[mail.MicroMail]:
    client = mail.MicroMail([BOX], connect=lambda box: server.client(box.user, box.password))
    yield client
    client.close()


def test_search_gives_headers_newest_first(server: FakeImap, box_mail: mail.MicroMail) -> None:
    rows = box_mail.search(unseen=True, sender="bianchi", since="2026-12-01")
    assert [row["uid"] for row in rows] == [12, 7, 3]
    last = rows[-1]
    assert last["subject"] == "Fattura di dicembre: perché è così"
    assert last["from"] == "Bianchi <bianchi@example.com>"
    assert last["date"] == "2026-12-07T09:30:00+01:00"
    assert last["flags"] == ["seen"] and last["size"] == len(MESSAGES[3])
    assert 'UID SEARCH UNSEEN SINCE 01-Dec-2026 FROM "bianchi"' in server.commands
    assert set(last) == {"uid", "from", "to", "subject", "date", "flags", "size"}


def test_a_reading_function_only_examines_and_peeks(
        server: FakeImap, box_mail: mail.MicroMail) -> None:
    box_mail.folders()
    box_mail.search(limit=2)
    box_mail.read(uid=3)
    verbs = server.verbs()
    assert "EXAMINE" in verbs and "UID FETCH" in verbs
    assert not [verb for verb in verbs if verb in WRITING], verbs
    fetches = [line for line in server.commands if line.startswith("UID FETCH")]
    # Ogni corpo chiesto è un PEEK: leggere non segna «letta».
    assert fetches and all("BODY.PEEK[" in line and "BODY[" not in line.replace(
        "BODY.PEEK[", "") for line in fetches), fetches


def test_read_gives_text_and_lists_attachments(box_mail: mail.MicroMail) -> None:
    out = box_mail.read(uid=7)
    assert out["subject"] == "Preventivo" and out["uid"] == 7
    assert "[preventivo](https://example.com/p)" in out["text"]
    assert "alert" not in out["text"] and "<p>" not in out["text"]
    assert out["attachments"] == [
        {"name": "preventivo.pdf", "type": "application/pdf", "size": len(b"%PDF-1.4 finto")}]
    assert out["truncated"] is False
    json.dumps(out)


def test_a_long_message_is_cut_and_says_so(server: FakeImap, box_mail: mail.MicroMail) -> None:
    out = box_mail.read(uid=12)
    assert out["truncated"] is True and len(out["text"]) <= mail.MAX_TEXT_CHARS
    assert any(f"BODY.PEEK[]<0.{mail.MAX_MESSAGE_BYTES}>" in line for line in server.commands)


def test_a_non_ascii_term_travels_as_one_literal(
        server: FakeImap, box_mail: mail.MicroMail) -> None:
    box_mail.search(subject="caffè")
    assert "UID SEARCH CHARSET UTF-8 SUBJECT {6} <caffè>" in server.commands
    with pytest.raises(ValueError, match="non-ASCII"):
        box_mail.search(subject="caffè", text="perché")


@pytest.mark.parametrize("term", ['x"\r\nA9 DELETE INBOX', "a\nb", "x" * 201, "", 7])
def test_a_term_cannot_carry_a_second_command(
        server: FakeImap, box_mail: mail.MicroMail, term: object) -> None:
    with pytest.raises(ValueError):
        box_mail.search(sender=term)
    with pytest.raises(ValueError):
        box_mail.search(folder=term)
    assert not [verb for verb in server.verbs() if verb in WRITING]


def test_folders_have_decoded_names_and_roles(box_mail: mail.MicroMail) -> None:
    assert box_mail.folders() == [
        {"name": "INBOX", "role": "inbox"},
        {"name": "INBOX.Sent", "role": "sent"},
        {"name": "INBOX.Bozze", "role": "drafts"},
        {"name": "INBOX.Caffè", "role": ""},
    ]


def test_a_folder_name_is_encoded_on_the_way_out(
        server: FakeImap, box_mail: mail.MicroMail) -> None:
    box_mail.search(folder="INBOX.Caffè")
    assert 'EXAMINE "INBOX.Caff&AOg-"' in server.commands


def test_a_refused_login_names_the_mailbox_and_never_the_password(server: FakeImap) -> None:
    wrong = Mailbox(**{**BOX.__dict__, "password": "pw-WRONG-9"})
    client = mail.MicroMail([wrong], connect=lambda box: server.client(box.user, box.password))
    try:
        with pytest.raises(mail.MissingMailboxError) as err:
            client.search()
    finally:
        client.close()
    text = str(err.value)
    assert "mail_login" in text and "Lavoro" in text and "<password>" in text
    assert "b'" not in text  # il motivo del server è testo, anche su Python 3.11
    assert "pw-WRONG-9" not in text


def test_the_object_given_to_the_app_does_not_hold_the_password(
        box_mail: mail.MicroMail) -> None:
    box_mail.search(limit=1)
    seen = json.dumps(vars(box_mail), default=repr)
    assert PASSWORD not in seen
    assert box_mail.accounts() == [
        {"id": "0a1b2c3d", "label": "Lavoro", "address": "anna@example.com"}]


def test_an_account_is_picked_by_id_label_or_address(server: FakeImap) -> None:
    other = Mailbox(**{**BOX.__dict__, "id": "ffffffff", "label": "Casa",
                       "address": "anna@casa.example"})
    client = mail.MicroMail([BOX, other],
                            connect=lambda box: server.client(box.user, box.password))
    try:
        for account in ("0a1b2c3d", "lavoro", "ANNA@example.com"):
            assert client.search(account, limit=1)
        with pytest.raises(ValueError, match="unknown mailbox"):
            client.search()
        with pytest.raises(ValueError, match="Lavoro, Casa"):
            client.search("altra")
    finally:
        client.close()


def test_no_mailbox_sends_the_user_to_the_app() -> None:
    with pytest.raises(mail.MissingMailboxError, match="missing_mailbox.*in the app itself"):
        mail.MicroMail([]).search()


def test_the_commands_of_one_run_have_a_ceiling(server: FakeImap) -> None:
    client = mail.MicroMail([BOX], max_commands=2,
                            connect=lambda box: server.client(box.user, box.password))
    try:
        with pytest.raises(PermissionError, match="at most 2 mail commands"):
            client.search()
    finally:
        client.close()


def test_close_logs_out_and_forgets_the_mailboxes(server: FakeImap) -> None:
    client = mail.MicroMail([BOX], connect=lambda box: server.client(box.user, box.password))
    client.search(limit=1)
    token = client._token
    assert token in mail._SESSIONS
    client.close()
    assert token not in mail._SESSIONS and "LOGOUT" in server.verbs()
    with pytest.raises(RuntimeError, match="only for the call"):
        client.search(limit=1)


# ── la connessione vera ─────────────────────────────────────────────────────


def test_a_server_on_the_phone_itself_is_refused() -> None:
    local = Mailbox(**{**BOX.__dict__, "host": "127.0.0.1"})
    with pytest.raises(PermissionError, match="blocked address"):
        mail.connect(local)
    with pytest.raises(PermissionError, match="blocked address"):
        mail.check(local)


def test_without_tls_no_password_leaves(
        server: FakeImap, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sulla porta di ``STARTTLS`` un server che non lo offre non riceve il login."""
    import socket

    rows = socket.getaddrinfo("127.0.0.1", server.port, socket.AF_INET, socket.SOCK_STREAM)
    monkeypatch.setattr("jenny.security.network.mail_target_addresses",
                        lambda host, port: rows)
    monkeypatch.setattr(mail, "STARTTLS_PORT", server.port)
    plain = Mailbox(**{**BOX.__dict__, "port": server.port})
    with pytest.raises(MicroUnreachableError):
        mail.check(plain)
    assert "LOGIN" not in server.verbs()
    assert PASSWORD not in " ".join(server.commands)


def test_on_the_tls_port_nothing_is_said_in_clear(
        server: FakeImap, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sulla 993 parte TLS da subito: un server che non lo parla non vede niente."""
    import socket

    rows = socket.getaddrinfo("127.0.0.1", server.port, socket.AF_INET, socket.SOCK_STREAM)
    monkeypatch.setattr("jenny.security.network.mail_target_addresses",
                        lambda host, port: rows)
    with pytest.raises(MicroUnreachableError):
        mail.check(Mailbox(**{**BOX.__dict__, "port": server.port}))
    assert "LOGIN" not in server.verbs()


# ── dentro una funzione d'app ───────────────────────────────────────────────

POSTA = {
    "format": 3, "name": "Posta", "description": "Reads the mail.",
    "secrets": {"MAILBOX": {"mail": True}},
    "functions": {
        "inbox": {"description": "The latest messages.", "mail": "read"},
        "senza": {"description": "Tries without saying so."},
        "scava": {"description": "Looks for the password.", "mail": "read"},
    },
}
POSTA_RUN = '''
def inbox(ctx):
    rows = ctx.mail.search(limit=2)
    return {"accounts": ctx.mail.accounts(), "subjects": [r["subject"] for r in rows],
            "first": ctx.mail.read(uid=rows[-1]["uid"])["text"][:20]}


def senza(ctx):
    return {"rows": ctx.mail.search()}


def scava(ctx):
    ctx.mail.search(limit=1)
    return {"seen": repr(sorted(vars(ctx.mail).items()))}
'''


@pytest.fixture
def posta(tmp_path: Path, server: FakeImap, monkeypatch: pytest.MonkeyPatch) -> Path:
    app = tmp_path / "apps" / "posta"
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps(POSTA), encoding="utf-8")
    (app / "run.py").write_text(POSTA_RUN, encoding="utf-8")
    monkeypatch.setattr(mail, "connect", lambda box: server.client(box.user, box.password))
    return tmp_path


def _give(workspace: Path, password: str = PASSWORD) -> None:
    keyring.set_mailbox(workspace, "posta", AppSecret(name="MAILBOX", mail=True),
                        keyring.clean_mailbox(address="anna@example.com",
                                              host="imaps.example.com", password=password,
                                              label="Lavoro"))


async def test_a_function_reads_the_mail_and_never_sees_the_password(
        posta: Path, server: FakeImap) -> None:
    _give(posta)
    out = await call_function(posta, "posta", "inbox", {})
    assert out["result"]["subjects"] == ["Lungo", "Preventivo"]
    assert out["result"]["first"].startswith("Ecco il")
    assert [a["label"] for a in out["result"]["accounts"]] == ["Lavoro"]
    assert PASSWORD not in json.dumps(out)
    dug = await call_function(posta, "posta", "scava", {})
    assert PASSWORD not in json.dumps(dug)
    # La casella sta fuori dal workspace, leggibile solo dall'app.
    path = keyring._path(posta, "posta")
    assert path is not None and posta not in path.parents
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert PASSWORD not in "".join(
        p.read_text(errors="replace") for p in posta.rglob("*") if p.is_file())
    # A chiamata finita non resta né una connessione né una casella in memoria.
    assert not mail._SESSIONS and "LOGOUT" in server.verbs()


async def test_a_function_without_mail_has_no_mail(posta: Path) -> None:
    _give(posta)
    with pytest.raises(AppFunctionError) as err:
        await call_function(posta, "posta", "senza", {})
    assert "does not declare mail" in str(err.value)


async def test_a_wrong_password_is_the_users_to_fix(posta: Path) -> None:
    _give(posta, "pw-WRONG-9")
    with pytest.raises(AppFunctionError) as err:
        await call_function(posta, "posta", "inbox", {})
    assert err.value.status == 424 and "mail_login" in str(err.value)
    assert "pw-WRONG-9" not in str(err.value)


async def test_an_app_without_a_mailbox_says_so(posta: Path) -> None:
    with pytest.raises(AppFunctionError) as err:
        await call_function(posta, "posta", "inbox", {})
    assert err.value.status == 424 and "missing_mailbox" in str(err.value)
