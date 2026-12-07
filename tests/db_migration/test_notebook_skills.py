"""``notebook_skills``: la skill di conversazione installata fra le generali passa nei quaderni.

Entra in ogni quaderno dove gira il corso che la include, così com'è (anche se
cambiata); poi esce dalle skill generali e dal registro. Rifarla non fa niente.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny import db as jdb
from jenny.db_migration import run_pending
from jenny.db_migration.registry import DONE, migrations
from jenny.store import catalog, installer, ledger
from tests.store.shop_catalog import put_on_shelf

SKILL = "jenny.conversazione"
COURSE = "jenny.corso-tedesco"


def _only():
    return tuple(m for m in migrations() if m.name == "notebook_skills")


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch):
    put_on_shelf(monkeypatch)
    ws = tmp_path / "workspace"
    (ws / "skills").mkdir(parents=True)
    course = catalog.find(COURSE)
    assert course is not None
    installer.install_with_parts(ws, course, origin="bottega", reviewed=True, find=catalog.find)
    # Com'era prima: la skill fra le generali, con la sua voce nel registro.
    skill = catalog.find(SKILL)
    assert skill is not None
    folder = ws / "skills" / "conversazione"
    folder.mkdir()
    (folder / "SKILL.md").write_bytes(skill.payload["SKILL.md"] + b"\nChanged by the user.\n")
    ledger.put(ws, ledger.new_item(item_id=SKILL, kind="skill", folder="conversazione",
                                   version="1.0", origin="bottega", content_hash="x",
                                   reviewed=True, meta={}))
    # Il corso gira in «Tedesco» (la sua app è sulla bacheca); «Orto» ha altro.
    from jenny.board.place import place_app

    for name in ("Tedesco", "Orto"):
        root = ws / "wikis" / name
        (root / "wiki").mkdir(parents=True)
        (root / "raw" / "journal").mkdir(parents=True)
    place_app(ws / "wikis" / "Tedesco", "corso-tedesco", workspace=ws)
    (ws / "wikis" / "Vuoto" / "wiki").mkdir(parents=True)
    yield ws
    jdb.close_all()


def test_the_skill_moves_into_the_notebooks_running_the_course(workspace: Path) -> None:
    assert run_pending(workspace, registry=_only()) == {"notebook_skills": DONE}
    copy = workspace / "wikis" / "Tedesco" / "skills" / "conversazione"
    assert "Changed by the user." in (copy / "SKILL.md").read_text(encoding="utf-8")
    piece = json.loads((copy / installer.PIECE_FILE).read_text(encoding="utf-8"))
    assert piece["id"] == SKILL and piece["version"] == "1.0"
    assert not (workspace / "wikis" / "Orto" / "skills").exists()
    assert not (workspace / "wikis" / "Vuoto" / "skills").exists()
    assert not (workspace / "skills" / "conversazione").exists()
    assert ledger.get(workspace, SKILL) is None
    assert run_pending(workspace, registry=_only()) == {"notebook_skills": "skipped"}

