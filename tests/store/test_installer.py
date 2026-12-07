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
    (app / "app.json").write_text(json.dumps({"format": 3, "name": "Todo", "description": "My list."}))
    (app / "app" / "index.html").write_text("<p>todo</p>")
    (app / "data" / "items.jsonl").write_text('{"text": "call the doctor"}\n')
    package = installer.export(ws, "app", "todo")
    assert set(package.payload) == {"app.json", "app/index.html"}
    assert package.id == "local.todo" and package.text("title") == "Todo"


# ── i dati di partenza di un'app ────────────────────────────────────────────


def _seeded_app(version: str = "1.0", **collections: str) -> bytes:
    from tests.store.support import APP_JSON

    files: dict[str, bytes | str] = {
        "package.json": json.dumps(meta("app", pkg_id="jenny.words", version=version)),
        "payload/app.json": json.dumps(APP_JSON),
        "payload/app/index.html": "<h1>words</h1>",
    }
    files.update({f"payload/data/{name}.jsonl": body for name, body in collections.items()})
    return zip_of(files)


def test_an_app_brings_its_starting_data_and_studying_is_not_a_change(ws: Path) -> None:
    pkg = read_zip(_seeded_app(words='{"id": "w1", "de": "Haus"}\n'))
    item = installer.install(ws, pkg, origin="bottega", reviewed=True)
    data = ws / "apps" / item.folder / "data" / "words.jsonl"
    assert json.loads(data.read_text(encoding="utf-8")) == {"id": "w1", "de": "Haus"}
    data.write_text('{"id": "w1", "de": "Haus", "box": 3}\n', encoding="utf-8")
    assert not installer.changed_by_you(ws, ledger.get(ws, "jenny.words"))
    exported = installer.export(ws, "app", item.folder)
    assert not any(rel.startswith("data/") for rel in exported.payload)


def test_an_update_keeps_what_was_studied_and_adds_only_new_collections(ws: Path) -> None:
    installer.install(ws, read_zip(_seeded_app(words='{"id": "w1"}\n')),
                      origin="bottega", reviewed=True)
    folder = ws / "apps" / "words"
    (folder / "data" / "words.jsonl").write_text('{"id": "w1", "box": 5}\n', encoding="utf-8")
    new = read_zip(_seeded_app("1.1", words='{"id": "w1"}\n{"id": "w2"}\n',
                               texts='{"id": "t1"}\n'))
    installer.update(ws, new)
    assert (folder / "data" / "words.jsonl").read_text(encoding="utf-8") == '{"id": "w1", "box": 5}\n'
    assert (folder / "data" / "texts.jsonl").read_text(encoding="utf-8") == '{"id": "t1"}\n'
    assert not (folder / ".seed").exists()


def test_the_language_sets_belong_to_the_app_and_an_update_replaces_them(ws: Path) -> None:
    """Un set di traduzioni (``data/lang/<codice>/``) non è dell'utente: entra nel conto di
    «cambiata da te», e un aggiornamento lo porta nuovo anche se la cartella c'è già."""
    sets = {"lang/it/words": '{"id": "w1", "tr": "casa"}\n'}
    installer.install(ws, read_zip(_seeded_app(words='{"id": "w1"}\n', **sets)),
                      origin="bottega", reviewed=True)
    folder = ws / "apps" / "words"
    assert installer.export(ws, "app", "words").payload["data/lang/it/words.jsonl"]
    new = read_zip(_seeded_app("1.1", words='{"id": "w1"}\n',
                               **{"lang/it/words": '{"id": "w1", "tr": "la casa"}\n',
                                  "lang/en/words": '{"id": "w1", "tr": "house"}\n'}))
    installer.update(ws, new)
    assert "la casa" in (folder / "data" / "lang" / "it" / "words.jsonl").read_text(encoding="utf-8")
    assert (folder / "data" / "lang" / "en" / "words.jsonl").is_file()
    installer.remove(ws, "jenny.words")
    with pytest.raises(installer.StoreError) as err:
        installer.install(ws, read_zip(_seeded_app(**{"lang/it/x": "[1]\n"})), origin="bottega",
                          reviewed=True)
    assert err.value.code == "bad_app"


def test_readings_and_bad_records_are_not_starting_data(ws: Path) -> None:
    from jenny.store.package import PackageError

    with pytest.raises(PackageError):
        read_zip(_seeded_app(readings='{"step": 1}\n'))
    with pytest.raises(installer.StoreError):
        installer.install(ws, read_zip(_seeded_app(words="[1, 2]\n")), origin="bottega",
                          reviewed=True)
    assert not (ws / "apps" / "words").exists()


def test_an_app_that_changes_name_renames_only_the_cards_nobody_renamed(ws: Path) -> None:
    from jenny.board.place import place_app
    from jenny.board.store import mutate_board, read_board
    from tests.store.support import APP_JSON

    installer.install(ws, read_zip(app_zip()), origin="bottega", reviewed=True)
    kept, renamed = ws / "wikis" / "Trip", ws / "wikis" / "Mine"
    for root in (kept, renamed):
        (root / "wiki").mkdir(parents=True)
        place_app(root, "expenses", workspace=ws)

    def rename(board: dict) -> None:
        board["cards"][0]["title"] = "Our money"

    mutate_board(renamed, rename)
    assert read_board(kept)["cards"][0]["title"] == "Trip expenses"

    new = zip_of({
        "package.json": json.dumps(meta("app", pkg_id="jenny.expenses", version="1.1")),
        "payload/app.json": json.dumps({**APP_JSON, "name": "Spese"}),
        "payload/app/index.html": "<h1>v2</h1>",
    })
    installer.update(ws, read_zip(new))
    assert read_board(kept)["cards"][0]["title"] == "Spese"
    assert read_board(renamed)["cards"][0]["title"] == "Our money"
