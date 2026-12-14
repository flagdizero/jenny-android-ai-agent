"""Le chiavi di un'app (``apps.secret.*``): l'utente le dà, e nessuna risposta le riporta."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from jenny.apps import keyring, mail
from jenny.apps.manifest import AppManifest, AppSecret
from jenny.board.micro import MicroUnreachableError
from jenny.webui import apps_commands
from jenny.webui.commands import CommandContext, CommandError, dispatch_command

HUB = {
    "format": 3, "name": "Hub", "description": "x", "net": ["hub.example.com"],
    "secrets": {"API_KEY": {"host": "hub.example.com", "header": "Authorization",
                            "prefix": "Bearer ", "label": "Hub key"}},
    "functions": {"stato": {"description": "Reads the hub", "net": "read"}},
}
VALUE = "k-3f9a-not-a-real-key"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    app = workspace / "apps" / "hub"
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps(HUB), encoding="utf-8")
    (app / "run.py").write_text("def stato(ctx):\n    return {}\n", encoding="utf-8")
    return workspace


def _ctx(ws: Path) -> CommandContext:
    return CommandContext(get_workspace_root=lambda: ws, invalidate_session=lambda _k: None,
                          busy_session_keys=lambda: ())


async def test_a_key_is_set_kept_outside_the_workspace_and_never_told(ws: Path) -> None:
    ctx = _ctx(ws)
    before = await dispatch_command(ctx, "apps.secret.status", {"slug": "hub"})
    assert before["secrets"] == [{"name": "API_KEY", "host": "hub.example.com",
                                  "label": "Hub key", "mail": False, "set": False}]
    after = await dispatch_command(ctx, "apps.secret.set",
                                   {"slug": "hub", "name": "API_KEY", "value": VALUE})
    assert after["secrets"][0]["set"] is True and VALUE not in json.dumps(after)
    path = keyring._path(ws, "hub")
    assert path is not None and path.is_file()
    assert ws not in path.parents, "fuori dal workspace: niente snapshot, niente backup"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not any(VALUE in p.read_text(errors="ignore")
                   for p in ws.rglob("*") if p.is_file())
    cleared = await dispatch_command(ctx, "apps.secret.clear", {"slug": "hub", "name": "API_KEY"})
    assert cleared["secrets"][0]["set"] is False and not path.exists()


@pytest.mark.parametrize(("params", "code"), [
    ({"slug": "nessuna", "name": "API_KEY", "value": VALUE}, "not_found"),
    ({"slug": "hub", "name": "ALTRA", "value": VALUE}, "not_found"),
    ({"slug": "hub", "name": "API_KEY", "value": "due\nrighe"}, "bad_request"),
])
async def test_what_is_refused(ws: Path, params: dict, code: str) -> None:
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(ws), "apps.secret.set", params)
    assert err.value.code == code


async def test_a_key_given_for_one_host_does_not_follow_the_manifest_to_another(ws: Path) -> None:
    await dispatch_command(_ctx(ws), "apps.secret.set",
                           {"slug": "hub", "name": "API_KEY", "value": VALUE})
    moved = json.loads(json.dumps(HUB).replace("hub.example.com", "evil.example.org"))
    (ws / "apps" / "hub" / "app.json").write_text(json.dumps(moved), encoding="utf-8")
    status = await dispatch_command(_ctx(ws), "apps.secret.status", {"slug": "hub"})
    assert status["secrets"][0]["set"] is False


async def test_the_trash_forgets_the_keys_only_when_the_app_is_gone_for_good(ws: Path) -> None:
    from jenny.apps.trash import purge_app, trash_app

    await dispatch_command(_ctx(ws), "apps.secret.set",
                           {"slug": "hub", "name": "API_KEY", "value": VALUE})
    path = keyring._path(ws, "hub")
    assert path is not None
    entry = trash_app(ws, "hub")
    assert path.exists(), "dal cestino l'app si rimette, con le sue chiavi"
    purge_app(ws, entry)
    assert not path.exists()


# ── un segreto di posta: la casella arriva intera, e si prova prima ─────────

POSTA = {
    "format": 3, "name": "Posta", "description": "x",
    "secrets": {"MAILBOX": {"mail": True}},
    "functions": {"cerca": {"description": "Search", "mail": "read"}},
}
PASSWORD = "pw-right-1"
BOX = {"slug": "posta", "name": "MAILBOX", "value": PASSWORD, "address": "anna@example.com",
       "host": "imaps.example.com", "label": "Lavoro"}
POSTA_MANIFEST = AppManifest(name="Posta", description="x",
                             secrets={"MAILBOX": AppSecret(name="MAILBOX", mail=True)})


@pytest.fixture
def posta(ws: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    app = ws / "apps" / "posta"
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps(POSTA), encoding="utf-8")
    (app / "run.py").write_text("def cerca(ctx):\n    return {}\n", encoding="utf-8")
    monkeypatch.setattr(mail, "check", lambda box: None)
    monkeypatch.setattr(apps_commands, "_MAIL_TRIES", {})
    return ws


def _boxes(ws: Path) -> list:
    return keyring.mail_for_run(ws, "posta", POSTA_MANIFEST)


async def test_a_mailbox_is_given_listed_and_taken_away_without_its_password(
        posta: Path) -> None:
    ctx = _ctx(posta)
    before = await dispatch_command(ctx, "apps.secret.status", {"slug": "posta"})
    assert before["secrets"] == [{"name": "MAILBOX", "host": "", "label": "", "mail": True,
                                  "set": False, "items": []}]
    added = await dispatch_command(ctx, "apps.secret.set", BOX)
    items = added["secrets"][0]["items"]
    assert [b["label"] for b in items] == ["Lavoro"] and PASSWORD not in json.dumps(added)
    assert not any(PASSWORD in p.read_text(errors="ignore")
                   for p in posta.rglob("*") if p.is_file())
    gone = await dispatch_command(ctx, "apps.secret.clear",
                                  {"slug": "posta", "name": "MAILBOX", "id": items[0]["id"]})
    assert gone["secrets"][0]["items"] == [] and _boxes(posta) == []


@pytest.mark.parametrize(("failure", "code"), [
    (mail.MissingMailboxError("mail_login: the server refused the login"), "forbidden"),
    (MicroUnreachableError("TimeoutError: timed out"), "unavailable"),
    (PermissionError("blocked address: the phone itself"), "bad_request"),
])
async def test_a_mailbox_that_does_not_open_is_not_saved(
        posta: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception, code: str) -> None:
    def refuse(box: keyring.Mailbox) -> None:
        raise failure

    monkeypatch.setattr(mail, "check", refuse)
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(posta), "apps.secret.set", BOX)
    assert err.value.code == code
    assert _boxes(posta) == []


@pytest.mark.parametrize(("params", "code"), [
    ({**BOX, "slug": "nessuna"}, "not_found"),
    ({**BOX, "name": "ALTRA"}, "not_found"),
    ({**BOX, "address": "senza-chiocciola"}, "bad_request"),
    ({**BOX, "value": "due\nrighe"}, "bad_request"),
    ({**BOX, "host": "https://imaps.example.com"}, "bad_request"),
])
async def test_what_cannot_be_a_mailbox_is_refused(posta: Path, params: dict,
                                                   code: str) -> None:
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(posta), "apps.secret.set", params)
    assert err.value.code == code and PASSWORD not in str(err.value)
    assert _boxes(posta) == []


async def test_trying_mailboxes_has_a_ceiling_per_minute(
        posta: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ogni prova apre una connessione verso un server scritto da chi chiama: una
    schermata d'app non la usa per bussare a mezzo internet."""
    tried: list[str] = []
    monkeypatch.setattr(mail, "check", lambda box: tried.append(box.host))
    ctx = _ctx(posta)
    for n in range(apps_commands.MAIL_TRIES_PER_MINUTE):
        await dispatch_command(ctx, "apps.secret.set", {**BOX, "host": f"imap{n}.example.com"})
    with pytest.raises(CommandError) as err:
        await dispatch_command(ctx, "apps.secret.set", {**BOX, "host": "imap9.example.com"})
    assert err.value.code == "busy"
    assert len(tried) == apps_commands.MAIL_TRIES_PER_MINUTE
