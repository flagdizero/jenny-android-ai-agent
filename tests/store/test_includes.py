"""Un pezzo che ne include altri: si installano insieme, si tolgono insieme."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.store import installer, ledger
from jenny.store.package import PackageError, read_zip
from tests.store.support import APP_JSON, SKILL_MD, meta, zip_of


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    (root / "skills").mkdir(parents=True)
    (root / "apps").mkdir()
    return root


def _course(**extra):
    extra.setdefault("includes", ["jenny.lingo", "jenny.talk"])
    return read_zip(zip_of({
        "package.json": json.dumps(meta("skill", pkg_id="jenny.course", **extra)),
        "payload/SKILL.md": SKILL_MD.replace("interview", "course"),
    }))


def _app(**extra):
    extra.setdefault("part_of", "jenny.course")
    return read_zip(zip_of({
        "package.json": json.dumps(meta("app", pkg_id="jenny.lingo", **extra)),
        "payload/app.json": json.dumps(APP_JSON),
        "payload/app/index.html": "<h1>lingo</h1>",
    }))


def _skill():
    return read_zip(zip_of({
        "package.json": json.dumps(meta("skill", pkg_id="jenny.talk")),
        "payload/SKILL.md": SKILL_MD.replace("interview", "talk"),
    }))


def _shelf(*packages):
    found = {p.id: p for p in packages}
    return found.get


@pytest.mark.parametrize("bad", [
    {"includes": "jenny.lingo"}, {"includes": ["Lingo"]}, {"includes": ["jenny.course"]},
    {"includes": ["jenny.a", "jenny.a"]}, {"part_of": "jenny.course"}, {"part_of": "lingo"},
    {"notebook": {"it": "Due parole"}}, {"notebook": {"ita": "Tedesco"}}, {"notebook": {}},
])
def test_the_keys_are_checked(bad) -> None:
    with pytest.raises(PackageError):
        _course(**bad)


def test_the_keys_are_kept() -> None:
    course = _course(notebook={"it": "Tedesco", "en": "German"})
    assert course.meta["includes"] == ["jenny.lingo", "jenny.talk"]
    assert course.meta["notebook"] == {"it": "Tedesco", "en": "German"}
    assert _app().meta["part_of"] == "jenny.course"


def test_the_course_brings_its_pieces(ws: Path) -> None:
    items = installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                         find=_shelf(_app(), _skill()))
    assert [i.id for i in items] == ["jenny.lingo", "jenny.talk", "jenny.course"]
    assert (ws / "apps" / "lingo" / "app.json").is_file()
    assert (ws / "skills" / "talk" / "SKILL.md").is_file()
    stored = ledger.get(ws, "jenny.lingo")
    assert stored is not None and stored.meta["part_of"] == "jenny.course"
    assert ledger.get(ws, "jenny.course").meta["includes"] == ["jenny.lingo", "jenny.talk"]


def test_a_piece_you_already_have_is_kept_as_it_is(ws: Path) -> None:
    # Installata prima che il catalogo la dicesse parte del corso: niente lingo-2.
    alone = read_zip(zip_of({
        "package.json": json.dumps(meta("app", pkg_id="jenny.lingo")),
        "payload/app.json": json.dumps(APP_JSON),
        "payload/app/index.html": "<h1>mine</h1>",
    }))
    installer.install(ws, alone, origin="bottega", reviewed=True)
    (ws / "apps" / "lingo" / "data").mkdir()
    (ws / "apps" / "lingo" / "data" / "progress.jsonl").write_text('{"unit": 4}\n')
    items = installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                         find=_shelf(_app(), _skill()))
    assert [i.id for i in items] == ["jenny.talk", "jenny.course"]
    assert not (ws / "apps" / "lingo-2").exists()
    assert "unit" in (ws / "apps" / "lingo" / "data" / "progress.jsonl").read_text()
    assert ledger.get(ws, "jenny.lingo").meta["part_of"] == "jenny.course"


def test_an_app_folder_taken_by_something_else_stops_everything(ws: Path) -> None:
    (ws / "apps" / "lingo").mkdir()
    (ws / "apps" / "lingo" / "app.json").write_text(json.dumps(APP_JSON))
    with pytest.raises(installer.StoreError) as err:
        installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                     find=_shelf(_app(), _skill()))
    assert err.value.code == "folder_taken" and "apps/lingo" in str(err.value)
    assert ledger.all_items(ws) == []
    assert not (ws / "skills" / "talk").exists()


def test_a_failure_halfway_takes_back_what_went_in(ws: Path) -> None:
    with pytest.raises(installer.StoreError) as err:
        installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                     find=_shelf(_app()))  # la skill non c'è nel catalogo
    assert err.value.code == "not_found"
    assert ledger.all_items(ws) == []
    assert not (ws / "apps" / "lingo").exists()


def test_exist_ok_completes_a_course_whose_app_was_removed(ws: Path) -> None:
    shelf = _shelf(_app(), _skill())
    installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True, find=shelf)
    installer.remove(ws, "jenny.lingo")
    with pytest.raises(installer.StoreError):
        installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True, find=shelf)
    items = installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                         find=shelf, exist_ok=True)
    assert [i.id for i in items] == ["jenny.lingo"]
    assert ledger.get(ws, "jenny.lingo").trash_id is None


def test_removing_the_course_takes_its_app_and_undo_brings_both(ws: Path) -> None:
    installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                 find=_shelf(_app(), _skill()))
    course = installer.remove(ws, "jenny.course")
    assert course.meta["removed_with"] == ["jenny.lingo"]
    assert not (ws / "apps" / "lingo").exists()
    assert (ws / "skills" / "talk").is_dir()  # la skill vive da sola
    installer.restore(ws, "jenny.course")
    assert (ws / "apps" / "lingo" / "app.json").is_file()
    assert ledger.get(ws, "jenny.lingo").trash_id is None
    assert "removed_with" not in ledger.get(ws, "jenny.course").meta


def test_a_piece_another_course_includes_stays(ws: Path) -> None:
    shelf = _shelf(_app(), _skill())
    installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True, find=shelf)
    other = read_zip(zip_of({
        "package.json": json.dumps(meta("skill", pkg_id="jenny.other", includes=["jenny.lingo"])),
        "payload/SKILL.md": SKILL_MD.replace("interview", "other"),
    }))
    installer.install_with_parts(ws, other, origin="bottega", reviewed=True, find=shelf)
    installer.remove(ws, "jenny.course")
    assert (ws / "apps" / "lingo").is_dir()


# ── una parte vecchia si aggiorna dal corso ─────────────────────────────


def _talk_in_notebooks(version: str = "1.0"):
    return read_zip(zip_of({
        "package.json": json.dumps(meta("skill", pkg_id="jenny.talk", version=version,
                                        lives="notebook", part_of="jenny.course")),
        "payload/SKILL.md": SKILL_MD.replace("interview", "talk"),
    }))


def test_an_old_app_part_is_updated_by_the_course_and_keeps_its_data(ws: Path) -> None:
    installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                 find=_shelf(_app(), _skill()))
    data = ws / "apps" / "lingo" / "data"
    data.mkdir(exist_ok=True)
    (data / "progress.jsonl").write_text('{"done": 1}\n', encoding="utf-8")
    shelf = _shelf(_app(version="1.1"), _skill())
    assert [p.id for p in installer.stale_parts(ws, _course(), find=shelf)] == ["jenny.lingo"]

    assert installer.update_with_parts(ws, _course(), find=shelf) == ["jenny.lingo"]
    assert ledger.get(ws, "jenny.lingo").version == "1.1"
    assert ledger.get(ws, "jenny.course").version == "1.0"  # il corso non era vecchio
    assert (data / "progress.jsonl").read_text(encoding="utf-8") == '{"done": 1}\n'
    assert installer.stale_parts(ws, _course(), find=shelf) == []


def test_a_part_in_the_trash_is_not_an_update(ws: Path) -> None:
    installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                 find=_shelf(_app(), _skill()))
    installer.remove_alone(ws, "jenny.lingo")
    assert installer.stale_parts(ws, _course(), find=_shelf(_app(version="1.1"), _skill())) == []


def test_a_part_copied_into_notebooks_is_updated_where_nobody_changed_it(ws: Path) -> None:
    for name in ("orto", "palestra"):
        (ws / "wikis" / name / "wiki").mkdir(parents=True)
    orto, palestra = ws / "wikis" / "orto", ws / "wikis" / "palestra"
    installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                 find=_shelf(_app(), _talk_in_notebooks()))
    for root in (orto, palestra):
        installer.put_in_notebook(ws, _talk_in_notebooks(), root)
    mine = installer.notebook_copy(palestra, "jenny.talk")
    (mine / "SKILL.md").write_text("---\ndescription: mine\n---\nmine\n", encoding="utf-8")

    shelf = _shelf(_app(), _talk_in_notebooks("1.1"))
    assert [p.id for p in installer.stale_parts(ws, _course(), find=shelf)] == ["jenny.talk"]
    assert installer.update_with_parts(ws, _course(), find=shelf) == ["jenny.talk"]
    piece = json.loads((installer.notebook_copy(orto, "jenny.talk") / installer.PIECE_FILE)
                       .read_text(encoding="utf-8"))
    assert piece["version"] == "1.1"
    assert (mine / "SKILL.md").read_text(encoding="utf-8").endswith("mine\n")
    assert installer.stale_parts(ws, _course(), find=shelf) == []


async def test_the_store_says_update_on_the_course_and_updates_its_parts(
        ws: Path, monkeypatch) -> None:
    from unittest.mock import MagicMock

    from jenny.store import catalog as catalog_mod
    from jenny.webui.store_commands import store_get, store_update

    installer.install_with_parts(ws, _course(), origin="bottega", reviewed=True,
                                 find=_shelf(_app(), _skill()))
    pieces = (_course(), _app(version="1.1"), _skill())
    monkeypatch.setattr(catalog_mod, "catalog", lambda: pieces)
    ctx = MagicMock()
    ctx.get_workspace_root.return_value = ws
    ctx.bus = None

    course = (await store_get(ctx, {"id": "jenny.course", "lang": "it"}))["item"]
    assert course["state"] == "update"
    out = await store_update(ctx, {"id": "jenny.course"})
    assert out["updated"] == ["jenny.lingo"]
    course = (await store_get(ctx, {"id": "jenny.course", "lang": "it"}))["item"]
    assert course["state"] == "installed"


def test_a_piece_of_a_kind_jenny_no_longer_knows_is_not_installed(ws: Path) -> None:
    """Un flusso preso prima che il motore sparisse: l'elenco non cade, e l'id si riprende."""
    ledger.put(ws, ledger.new_item(item_id="jenny.lingo", kind="flow", folder="lingo",
                                   version="1.0", origin="bottega", content_hash="x",
                                   reviewed=True, meta={}))
    assert ledger.all_items(ws) == []
    assert ledger.get(ws, "jenny.lingo") is None
    installer.install(ws, _app(part_of=None), origin="bottega", reviewed=True)
    assert ledger.get(ws, "jenny.lingo").kind == "app"
