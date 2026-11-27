"""Installare, togliere, rimettere, aggiornare: senza mai toccare niente di tuo."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.store import installer, ledger
from jenny.store.package import read_zip
from tests.store.support import SKILL_MD, app_zip, meta, skill_zip, zip_of


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    (root / "skills").mkdir(parents=True)
    (root / "apps").mkdir()
    return root


def test_a_skill_installs_under_its_name_and_is_recorded(ws: Path) -> None:
    item = installer.install(ws, read_zip(skill_zip()), origin="bottega", reviewed=True)
    assert item.folder == "interview"
    assert (ws / "skills" / "interview" / "SKILL.md").read_text(encoding="utf-8") == SKILL_MD
    assert not (ws / "skills" / "interview" / "patient.md").exists()  # il banco resta fuori
    stored = ledger.get(ws, "jenny.interview")
    assert stored is not None and stored.origin == "bottega" and stored.version == "1.0"
    assert not installer.changed_by_you(ws, stored)
    assert not any(p.name.startswith(".incoming") for p in (ws / "skills").iterdir())


def test_a_name_you_already_have_is_never_overwritten(ws: Path) -> None:
    mine = ws / "skills" / "interview"
    mine.mkdir()
    (mine / "SKILL.md").write_text("---\ndescription: mine\n---\nmine\n", encoding="utf-8")
    item = installer.install(ws, read_zip(skill_zip()), origin="bottega", reviewed=True)
    assert item.folder == "interview-2"
    assert "mine" in (mine / "SKILL.md").read_text(encoding="utf-8")


def test_a_bundled_skill_name_is_never_taken(ws: Path, monkeypatch) -> None:
    monkeypatch.setattr("jenny.utils.android_assets.bundled_skill_names",
                        lambda: frozenset({"interview"}))
    item = installer.install(ws, read_zip(skill_zip()), origin="bottega", reviewed=True)
    assert item.folder == "interview-2"


def test_installing_twice_is_refused(ws: Path) -> None:
    installer.install(ws, read_zip(skill_zip()), origin="bottega", reviewed=True)
    with pytest.raises(installer.StoreError) as err:
        installer.install(ws, read_zip(skill_zip()), origin="bottega", reviewed=True)
    assert err.value.code == "installed"


def test_remove_goes_to_the_trash_and_restore_brings_it_back(ws: Path) -> None:
    installer.install(ws, read_zip(skill_zip()), origin="bottega", reviewed=True)
    item = installer.remove(ws, "jenny.interview")
    assert item.trash_id and not (ws / "skills" / "interview").exists()
    assert (ws / "skills" / ".trash" / item.trash_id / "SKILL.md").is_file()
    restored = installer.restore(ws, "jenny.interview")
    assert restored.trash_id is None and (ws / "skills" / "interview" / "SKILL.md").is_file()


def test_turning_a_skill_off_is_not_a_change_of_yours(ws: Path) -> None:
    installer.install(ws, read_zip(skill_zip()), origin="bottega", reviewed=True)
    path = ws / "skills" / "interview" / "SKILL.md"
    path.write_text(SKILL_MD.replace("---\n\n", "disabled: true\n---\n\n", 1), encoding="utf-8")
    assert not installer.changed_by_you(ws, ledger.get(ws, "jenny.interview"))
    path.write_text(SKILL_MD + "\nAlso ask about salary.\n", encoding="utf-8")
    assert installer.changed_by_you(ws, ledger.get(ws, "jenny.interview"))


def test_a_broken_app_leaves_nothing_behind(ws: Path) -> None:
    bad = zip_of({"package.json": json.dumps(meta("app", pkg_id="jenny.broken")),
                  "payload/app.json": json.dumps({"name": "x"})})
    with pytest.raises(installer.StoreError):
        installer.install(ws, read_zip(bad), origin="file", reviewed=False)
    assert list((ws / "apps").iterdir()) == []
    assert ledger.get(ws, "jenny.broken") is None


def test_an_update_keeps_the_app_data_and_trashes_the_old_version(ws: Path) -> None:
    installer.install(ws, read_zip(app_zip()), origin="bottega", reviewed=True)
    data = ws / "apps" / "expenses" / "data"
    data.mkdir()
    (data / "expenses.jsonl").write_text('{"amount": 42}\n', encoding="utf-8")
    item = installer.update(ws, read_zip(app_zip(version="1.1", index="<h1>v2</h1>")))
    assert item.version == "1.1"
    assert (ws / "apps" / "expenses" / "app" / "index.html").read_text() == "<h1>v2</h1>"
    assert (data / "expenses.jsonl").read_text(encoding="utf-8") == '{"amount": 42}\n'
    old = ws / "apps" / ".trash" / item.meta["previous_trash_id"]
    assert (old / "app" / "index.html").read_text() == "<h1>v1</h1>"


def test_export_carries_the_machine_never_the_data(ws: Path) -> None:
    app = ws / "apps" / "todo"
    (app / "app").mkdir(parents=True)
    (app / "data").mkdir()
    (app / "app.json").write_text(json.dumps({"name": "Todo", "description": "My list."}))
    (app / "app" / "index.html").write_text("<p>todo</p>")
    (app / "data" / "items.jsonl").write_text('{"text": "call the doctor"}\n')
    package = installer.export(ws, "app", "todo")
    assert set(package.payload) == {"app.json", "app/index.html"}
    assert package.id == "local.todo" and package.text("title") == "Todo"


def test_installed_flow_models_are_listed_by_folder(ws: Path) -> None:
    folder = ws / "flows" / "moving"
    folder.mkdir(parents=True)
    (folder / "flow.it.json").write_text("{}")
    (folder / "flow.en.json").write_text("{}")
    (ws / "flows" / ".trash").mkdir()
    ids = [tid for tid, _ in installer.flow_templates(ws)]
    assert ids == ["installed/moving.en", "installed/moving.it"]
