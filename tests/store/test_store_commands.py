"""Le RPC ``store.*``: i gesti dell'utente, e nessun tool che le raggiunga."""

from __future__ import annotations

import base64
import importlib
import pkgutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import jenny.agent.tools as tools_pkg
from jenny.store import catalog as catalog_mod
from jenny.store.package import read_zip
from jenny.webui import commands
from jenny.webui.commands import CommandError
from jenny.webui.store_commands import (
    STORE_COMMANDS,
    store_import,
    store_inspect,
    store_install,
    store_installed,
    store_list,
    store_remove,
    store_restore,
)
from tests.store.support import app_zip, skill_zip


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    (root / "skills").mkdir(parents=True)
    (root / "apps").mkdir()
    return root


@pytest.fixture
def ctx(ws: Path):
    context = MagicMock()
    context.get_workspace_root.return_value = ws
    return context


@pytest.fixture
def shelf(monkeypatch):
    pieces = (read_zip(skill_zip()), read_zip(app_zip()))
    monkeypatch.setattr(catalog_mod, "catalog", lambda: pieces)
    return pieces


def test_the_family_is_registered() -> None:
    module, table = commands._COMMAND_FAMILIES["store"]
    assert getattr(importlib.import_module(module), table) is STORE_COMMANDS


def test_no_tool_reaches_the_store_gestures() -> None:
    """Installare è un tocco dell'utente: nessun modulo dei tool chiama le RPC."""
    root = Path(tools_pkg.__file__).parent
    for info in pkgutil.iter_modules([str(root)]):
        text = (root / f"{info.name}.py").read_text(encoding="utf-8") if (root / f"{info.name}.py").exists() else ""
        assert "store_commands" not in text, info.name
        assert "installer.install" not in text, info.name


async def test_list_says_what_is_installed(ctx, shelf) -> None:
    out = await store_list(ctx, {"lang": "it"})
    assert {i["id"]: i["state"] for i in out["items"]} == {
        "jenny.interview": "available", "jenny.expenses": "available"}
    skill = next(i for i in out["items"] if i["kind"] == "skill")
    assert skill["title"] == "Colloquio" and skill["cover"].startswith("data:image/svg+xml;base64,")
    await store_install(ctx, {"id": "jenny.interview"})
    out = await store_list(ctx, {})
    assert {i["id"]: i["state"] for i in out["items"]}["jenny.interview"] == "installed"


async def test_installed_shows_pieces_and_what_jenny_made(ctx, ws, shelf) -> None:
    await store_install(ctx, {"id": "jenny.expenses"})
    mine = ws / "skills" / "quotes"
    mine.mkdir()
    (mine / "SKILL.md").write_text("---\nname: quotes\ndescription: Writes quotes.\n---\nbody\n")
    items = (await store_installed(ctx, {"lang": "en"}))["items"]
    by_folder = {i["folder"]: i for i in items}
    assert by_folder["expenses"]["origin"] == "bottega"
    assert by_folder["quotes"]["origin"] == "jenny" and by_folder["quotes"]["id"] is None


async def test_remove_and_restore_a_skill_jenny_made(ctx, ws) -> None:
    mine = ws / "skills" / "quotes"
    mine.mkdir()
    (mine / "SKILL.md").write_text("---\ndescription: Writes quotes.\n---\nbody\n")
    out = await store_remove(ctx, {"kind": "skill", "folder": "quotes"})
    assert not mine.exists()
    await store_restore(ctx, {"kind": "skill", "trash_id": out["trash_id"]})
    assert (mine / "SKILL.md").is_file()


async def test_a_file_is_inspected_before_it_enters(ctx, ws) -> None:
    data = base64.b64encode(skill_zip()).decode("ascii")
    seen = (await store_inspect(ctx, {"data": data}))["item"]
    assert seen["reviewed"] is False
    assert seen["texts"][0]["file"] == "SKILL.md" and "Ask one question" in seen["texts"][0]["text"]
    assert not (ws / "skills" / "interview").exists()
    item = (await store_import(ctx, {"data": data}))["item"]
    assert item["origin"] == "file" and item["reviewed"] is False


async def test_garbage_is_a_bad_request(ctx) -> None:
    with pytest.raises(CommandError):
        await store_inspect(ctx, {"data": base64.b64encode(b"not a zip").decode()})
    with pytest.raises(CommandError):
        await store_install(ctx, {"id": "nobody.nothing"})
