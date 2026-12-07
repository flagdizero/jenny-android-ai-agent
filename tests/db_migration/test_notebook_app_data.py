"""``notebook_app_data``: i dati di un'app di quaderno passano dalla sua cartella ai quaderni.

Le righe vanno nel quaderno che nominano; quelle di un quaderno che non c'è più restano a
parte; quel che arriva con l'app resta dov'è; rifarla non duplica. Dati inventati.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny import db as jdb
from jenny.db_migration import run_pending
from jenny.db_migration.registry import DONE, migrations

# Un'app di quaderno riscritta nel formato di oggi, coi dati ancora nella sua cartella.
OLD = {
    "format": 3, "name": "Corso", "description": "Un corso", "lives": "notebook",
    "data": {"progress": {"fields": {"box": {"type": "integer"}}, "ops": ["set"]},
             "units": {"ops": ["query"]}},
}


def _jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@pytest.fixture
def workspace(tmp_path: Path):
    ws = tmp_path / "workspace"
    app = ws / "apps" / "corso"
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps(OLD), encoding="utf-8")
    _jsonl(app / "data" / "units.jsonl", [{"id": "u1"}])
    _jsonl(app / "data" / "progress.jsonl", [
        {"id": "w1", "box": 2, "notebook": "German"},
        {"id": "w2", "box": 1, "notebook": "German"},
        {"id": "w1", "box": 4, "notebook": "Vecchio"},
    ])
    _jsonl(app / "data" / "readings.jsonl", [{"id": "r1", "words": 2, "notebook": "German"}])
    (ws / "wikis" / "German" / "wiki").mkdir(parents=True)
    yield ws
    jdb.close_all()


def _only():
    return tuple(m for m in migrations() if m.name == "notebook_app_data")


def test_rows_go_to_their_notebook_and_the_rest_waits_aside(workspace: Path) -> None:
    assert run_pending(workspace, registry=_only()) == {"notebook_app_data": DONE}

    home = workspace / "wikis" / "German" / "apps" / "corso" / "data"
    assert _read(home / "progress.jsonl") == [{"id": "w1", "box": 2}, {"id": "w2", "box": 1}]
    assert _read(home / "readings.jsonl") == [{"id": "r1", "words": 2}]
    app = workspace / "apps" / "corso" / "data"
    assert _read(app / "orphans" / "progress.jsonl") == [
        {"id": "w1", "box": 4, "notebook": "Vecchio"}]
    assert not (app / "progress.jsonl").exists()
    assert (app / "progress.jsonl.migrated").is_file()
    assert _read(app / "units.jsonl") == [{"id": "u1"}], "quel che arriva con l'app resta"


def test_again_it_does_nothing_and_a_restored_file_adds_no_doubles(workspace: Path) -> None:
    run_pending(workspace, registry=_only())
    assert run_pending(workspace, registry=_only()) == {"notebook_app_data": "skipped"}
    # Il ripristino di uno snapshot di prima riporta il file vecchio.
    _jsonl(workspace / "apps" / "corso" / "data" / "progress.jsonl",
           [{"id": "w1", "box": 2, "notebook": "German"}, {"id": "w3", "box": 1,
                                                          "notebook": "German"}])
    assert run_pending(workspace, registry=_only()) == {"notebook_app_data": DONE}
    home = workspace / "wikis" / "German" / "apps" / "corso" / "data"
    assert [r["id"] for r in _read(home / "progress.jsonl")] == ["w1", "w2", "w3"]
