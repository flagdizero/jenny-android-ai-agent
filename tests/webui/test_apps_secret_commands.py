"""Le chiavi di un'app (``apps.secret.*``): l'utente le dà, e nessuna risposta le riporta."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from jenny.apps import keyring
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
                                  "label": "Hub key", "set": False}]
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
