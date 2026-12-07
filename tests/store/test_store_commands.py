"""Le RPC ``store.*``: i gesti dell'utente, e nessun tool che le raggiunga."""

from __future__ import annotations

import base64
import importlib
import pkgutil
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

import jenny.agent.tools as tools_pkg
from jenny.store import catalog as catalog_mod
from jenny.store.package import read_zip
from jenny.webui import commands, store_commands
from jenny.webui.commands import CommandError
from jenny.webui.store_commands import (
    STORE_COMMANDS,
    store_export,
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
    context.bus = None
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


async def test_the_switch_and_jenny_write_the_same_mark(ctx, ws) -> None:
    """La bottega e lo strumento ``skill`` di Jenny spengono una skill nello
    stesso posto: quel che spegne l'una, l'altra lo mostra spento."""
    from jenny.agent.tools.skill_switch import SkillSwitchTool
    from jenny.webui.store_commands import store_toggle

    made = ws / "skills" / "recap"
    made.mkdir()
    (made / "SKILL.md").write_text("---\nname: recap\ndescription: d\n---\n\n# Recap\n", encoding="utf-8")

    def shown_off() -> bool:
        return next(x for x in store_commands._installed_view(ws, "en") if x["folder"] == "recap")["disabled"]

    assert "is off" in await SkillSwitchTool(ws).execute(name="recap", on=False)
    assert shown_off() is True, "spenta da Jenny, la bottega la mostra accesa"
    assert (await store_toggle(ctx, {"folder": "recap", "on": True}))["on"] is True
    assert shown_off() is False
    assert "disabled" not in (made / "SKILL.md").read_text(encoding="utf-8")


async def test_the_switch_leaves_a_frontmatter_it_cannot_read(ctx, ws) -> None:
    from jenny.webui.store_commands import store_toggle

    made = ws / "skills" / "recap"
    made.mkdir()
    text = "---\nname: recap\ndescription: Use when: something made up\n---\n\n# Recap\n"
    (made / "SKILL.md").write_text(text, encoding="utf-8")

    with pytest.raises(CommandError) as refused:
        await store_toggle(ctx, {"folder": "recap", "on": False})

    assert refused.value.code == "skill_unreadable", "la casa non saprebbe dire perché"
    assert (made / "SKILL.md").read_text(encoding="utf-8") == text


@pytest.fixture
def file_door(monkeypatch):
    monkeypatch.setattr(store_commands, "FILE_DOOR_OPEN", True)


async def test_the_file_door_is_closed_in_this_version(ctx) -> None:
    """Esporta, guarda e importa un ``.jenny``: chiusi finché non c'è il catalogo in rete."""
    data = base64.b64encode(skill_zip()).decode("ascii")
    for call, params in ((store_export, {"kind": "skill", "folder": "x"}),
                         (store_inspect, {"data": data}), (store_import, {"data": data})):
        with pytest.raises(CommandError) as err:
            await call(ctx, params)
        assert err.value.code == "unavailable"


async def test_a_file_is_inspected_before_it_enters(ctx, ws, file_door) -> None:
    data = base64.b64encode(skill_zip()).decode("ascii")
    seen = (await store_inspect(ctx, {"data": data}))["item"]
    assert seen["reviewed"] is False
    assert seen["texts"][0]["file"] == "SKILL.md" and "Ask one question" in seen["texts"][0]["text"]
    assert not (ws / "skills" / "interview").exists()
    item = (await store_import(ctx, {"data": data}))["item"]
    assert item["origin"] == "file" and item["reviewed"] is False


async def test_garbage_is_a_bad_request(ctx, file_door) -> None:
    with pytest.raises(CommandError):
        await store_inspect(ctx, {"data": base64.b64encode(b"not a zip").decode()})
    with pytest.raises(CommandError):
        await store_install(ctx, {"id": "nobody.nothing"})


# ── l'elenco delle app agli schermi ─────────────────────────────────────


def _notices(bus: AsyncMock) -> list:
    return [c.args[0] for c in bus.publish_outbound.await_args_list
            if c.args[0].metadata.get("_apps_list_changed")]


async def test_an_install_tells_every_screen_to_reread_the_apps(ctx, shelf) -> None:
    """Un'installazione che non parte dalla casa (il 01/12/2026, dal Mac) arriva lo stesso."""
    ctx.bus = AsyncMock()
    await STORE_COMMANDS["store.install"](ctx, {"id": "jenny.expenses"})
    (notice,) = _notices(ctx.bus)
    assert notice.channel == "websocket" and notice.content == ""


async def test_removing_and_restoring_tell_the_screens_too(ctx, shelf) -> None:
    await store_install(ctx, {"id": "jenny.expenses"})
    ctx.bus = AsyncMock()
    await STORE_COMMANDS["store.remove"](ctx, {"id": "jenny.expenses"})
    await STORE_COMMANDS["store.restore"](ctx, {"id": "jenny.expenses"})
    assert len(_notices(ctx.bus)) == 2


async def test_a_refused_gesture_and_a_read_say_nothing(ctx, shelf) -> None:
    ctx.bus = AsyncMock()
    with pytest.raises(CommandError):
        await STORE_COMMANDS["store.install"](ctx, {"id": "jenny.nothing"})
    await STORE_COMMANDS["store.list"](ctx, {})
    assert _notices(ctx.bus) == []


async def test_a_notice_that_fails_does_not_undo_the_install(ctx, ws, shelf) -> None:
    ctx.bus = AsyncMock()
    ctx.bus.publish_outbound.side_effect = RuntimeError("bus closed")
    out = await STORE_COMMANDS["store.install"](ctx, {"id": "jenny.expenses"})
    assert out["ok"] is True
    states = {i["id"]: i["state"] for i in (await store_list(ctx, {}))["items"]}
    assert states["jenny.expenses"] == "installed"


def test_a_name_jenny_gave_by_folder_reads_as_words() -> None:
    """In «Già tue» comparivano ``wishlist-piante`` e ``consigliare_film``: il nome della
    cartella. Un nome con maiuscole o spazi è di qualcuno e resta com'è."""
    from jenny.webui.store_commands import readable_title

    assert readable_title("wishlist-piante") == "Wishlist piante"
    assert readable_title("consigliare_film") == "Consigliare film"
    assert readable_title("telecomando") == "Telecomando"
    assert readable_title("Lista della spesa") == "Lista della spesa"
    assert readable_title("myApp") == "myApp"


async def test_a_notebook_piece_says_where_it_already_runs(ctx, ws, monkeypatch) -> None:
    """La vetrina annunciava «2 nuove» il corso e il viaggio, già nei quaderni Tedesco e
    Trip: ``store.list`` dice dove sta un pezzo di quaderno, e la casa non lo conta."""
    import jenny.store.homes as homes

    piece = read_zip(skill_zip())
    piece.meta["lives"] = "notebook"
    monkeypatch.setattr(catalog_mod, "catalog", lambda: (piece,))
    monkeypatch.setattr(homes, "notebook_roots", lambda w: {"Trip": w / "wikis" / "Trip"})
    monkeypatch.setattr(homes, "notebooks_of", lambda w, p, roots=None: ["Trip"])
    item = (await store_list(ctx, {}))["items"][0]
    assert item["running_in"] == ["Trip"]
