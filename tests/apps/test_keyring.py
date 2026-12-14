"""Il portachiavi di un'app (``jenny/apps/keyring.py``): un solo posto per i segreti,
due usi — una chiave per una richiesta HTTPS, la password di una casella di posta.

I segreti stanno fuori dal workspace, ``600``; quel che si racconta (``status``) non
porta mai un valore; una chiave va solo all'host per cui è stata data, una password
solo al server scritto con lei.
"""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from jenny.apps import keyring
from jenny.apps.manifest import MAX_MAILBOXES, AppManifest, AppSecret

PASSWORD = "pw-right-1"
TOKEN = "tok-secret-9"
KEY = AppSecret(name="CF_TOKEN", host="tv.example.com", header="X-Token")
BOXES = AppSecret(name="MAILBOX", mail=True, label="Mailbox")


def _manifest(*secrets: AppSecret) -> AppManifest:
    return AppManifest(name="Prova", description="x",
                       secrets={s.name: s for s in secrets})


def _box(address: str = "anna@example.com", **over: object) -> keyring.Mailbox:
    fields = {"address": address, "host": "imaps.example.com", "password": PASSWORD}
    return keyring.clean_mailbox(**{**fields, **over})


def test_one_file_holds_both_uses_outside_the_workspace(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    manifest = _manifest(KEY, BOXES)
    keyring.set_secret(ws, "posta", KEY, TOKEN)
    saved = keyring.set_mailbox(ws, "posta", BOXES, _box(label="Lavoro"))
    assert saved == {"id": saved["id"], "label": "Lavoro", "address": "anna@example.com",
                     "host": "imaps.example.com", "port": 993, "user": "anna@example.com"}

    told = keyring.status(ws, "posta", manifest)
    assert told == [
        {"name": "CF_TOKEN", "host": "tv.example.com", "label": "", "mail": False,
         "set": True},
        {"name": "MAILBOX", "host": "", "label": "Mailbox", "mail": True, "set": True,
         "items": [saved]},
    ]
    assert PASSWORD not in json.dumps(told) and TOKEN not in json.dumps(told)

    path = keyring._path(ws, "posta")
    assert path is not None and ws not in path.parents
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # Ognuno prende il suo, e solo il suo.
    assert keyring.values_for(ws, "posta", manifest) == [(KEY, TOKEN)]
    assert [b.password for b in keyring.mail_for_run(ws, "posta", manifest)] == [PASSWORD]
    assert keyring.mail_for_run(ws, "posta", _manifest(KEY)) == []


def test_the_file_of_today_still_reads(tmp_path: Path) -> None:
    """Le chiavi date prima delle caselle stanno nello stesso file, nello stesso modo."""
    path = keyring._path(tmp_path, "tv")
    assert path is not None
    keyring.write_private_json(path, {"CF_TOKEN": {"host": "tv.example.com", "value": TOKEN}})
    assert keyring.values_for(tmp_path, "tv", _manifest(KEY)) == [(KEY, TOKEN)]
    moved = AppSecret(name="CF_TOKEN", host="altro.example.com", header="X-Token")
    # Un host cambiato nel manifest non si porta dietro la chiave data per un altro.
    assert keyring.values_for(tmp_path, "tv", _manifest(moved)) == [(moved, "")]


def test_the_same_address_replaces_the_mailbox_whole(tmp_path: Path) -> None:
    first = keyring.set_mailbox(tmp_path, "posta", BOXES, _box())
    again = keyring.set_mailbox(tmp_path, "posta", BOXES,
                                _box(host="imap.altro.example", password="pw-new-2"))
    assert again["id"] == first["id"] and again["host"] == "imap.altro.example"
    boxes = keyring.mail_for_run(tmp_path, "posta", _manifest(BOXES))
    assert [b.password for b in boxes] == ["pw-new-2"]


def test_one_mailbox_or_the_whole_secret_can_go(tmp_path: Path) -> None:
    manifest = _manifest(KEY, BOXES)
    keyring.set_secret(tmp_path, "posta", KEY, TOKEN)
    one = keyring.set_mailbox(tmp_path, "posta", BOXES, _box())
    keyring.set_mailbox(tmp_path, "posta", BOXES, _box("anna@casa.example"))
    assert keyring.clear_secret(tmp_path, "posta", "MAILBOX", one["id"]) is True
    assert keyring.clear_secret(tmp_path, "posta", "MAILBOX", one["id"]) is False
    left = keyring.status(tmp_path, "posta", manifest)[1]["items"]
    assert [b["address"] for b in left] == ["anna@casa.example"]
    # L'ultima casella tolta toglie il segreto; la chiave HTTP resta.
    assert keyring.clear_secret(tmp_path, "posta", "MAILBOX", left[0]["id"]) is True
    assert keyring.status(tmp_path, "posta", manifest)[1]["set"] is False
    assert keyring.values_for(tmp_path, "posta", manifest) == [(KEY, TOKEN)]
    keyring.forget_app(tmp_path, "posta")
    assert not keyring._path(tmp_path, "posta").exists()


def test_an_app_has_a_ceiling_of_mailboxes(tmp_path: Path) -> None:
    for n in range(MAX_MAILBOXES):
        keyring.set_mailbox(tmp_path, "posta", BOXES, _box(f"anna{n}@example.com"))
    with pytest.raises(ValueError, match="at most"):
        keyring.set_mailbox(tmp_path, "posta", BOXES, _box("una-di-troppo@example.com"))
    # Riscrivere una che c'è resta possibile.
    keyring.set_mailbox(tmp_path, "posta", BOXES, _box("anna0@example.com", password="pw-2"))


def test_a_mailbox_only_goes_to_a_mail_secret(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a mail secret"):
        keyring.set_mailbox(tmp_path, "posta", KEY, _box())


@pytest.mark.parametrize("over, fragment", [
    ({"address": "non-un-indirizzo"}, "address"),
    ({"host": "https://imaps.example.com"}, "server"),
    ({"host": "imaps.example.com/x"}, "server"),
    ({"port": 0}, "port"),
    ({"port": "abc"}, "port"),
    ({"password": ""}, "password"),
    ({"password": "due\nrighe"}, "password"),
    ({"password": None}, "password"),
])
def test_what_the_user_wrote_is_checked(over: dict, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        _box(**over)


def test_defaults_and_a_port_written_as_text() -> None:
    box = _box(host=" IMAPS.Example.com. ", port="143")
    assert (box.host, box.port, box.user, box.label) == (
        "imaps.example.com", 143, "anna@example.com", "anna@example.com")


def test_a_damaged_file_reads_as_no_mailboxes(tmp_path: Path) -> None:
    manifest = _manifest(BOXES)
    keyring.set_mailbox(tmp_path, "posta", BOXES, _box())
    path = keyring._path(tmp_path, "posta")
    path.write_text('{"MAILBOX": {"items": [{"id": "zz", "address": 3}, "x"]}}',
                    encoding="utf-8")
    assert keyring.mail_for_run(tmp_path, "posta", manifest) == []
    path.write_text("non json", encoding="utf-8")
    assert keyring.status(tmp_path, "posta", manifest)[0]["items"] == []


def test_a_bad_slug_never_reaches_the_disk(tmp_path: Path) -> None:
    assert keyring.mail_for_run(tmp_path, "../fuori", _manifest(BOXES)) == []
    with pytest.raises(ValueError):
        keyring.set_mailbox(tmp_path, "../fuori", BOXES, _box())
