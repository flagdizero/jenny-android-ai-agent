"""Un pezzo che vive in un quaderno non si installa: si copia nel quaderno che lo prende.

La copia ha accanto ``.piece.json`` (id, versione, hash), così una versione nuova
entra solo dove nessuno l'ha cambiata, e due quaderni hanno due copie.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.store import installer, ledger
from jenny.store.package import PackageError, read_zip
from tests.store.support import APP_JSON, meta, skill_zip, zip_of


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    (root / "skills").mkdir(parents=True)
    for name in ("orto", "palestra"):
        (root / "wikis" / name / "wiki").mkdir(parents=True)
    return root


def _piece(version: str = "1.0"):
    return read_zip(skill_zip(lives="notebook", version=version))


def test_lives_is_read_and_checked() -> None:
    assert read_zip(skill_zip()).lives == "general"
    assert _piece().lives == "notebook"
    with pytest.raises(PackageError, match="lives"):
        read_zip(skill_zip(lives="everywhere"))
    app = {"package.json": json.dumps(meta("app", pkg_id="jenny.expenses", lives="general")),
           "payload/app.json": json.dumps({**APP_JSON, "lives": "notebook"})}
    with pytest.raises(PackageError, match="lives"):
        read_zip(zip_of(app))


def test_it_is_copied_into_the_notebook_never_installed(ws: Path) -> None:
    with pytest.raises(installer.StoreError) as err:
        installer.install(ws, _piece(), origin="bottega", reviewed=True)
    assert err.value.code == "notebook_piece"
    folder = installer.put_in_notebook(ws, _piece(), ws / "wikis" / "orto")
    assert folder == ws / "wikis" / "orto" / "skills" / "interview"
    piece = json.loads((folder / installer.PIECE_FILE).read_text(encoding="utf-8"))
    assert piece["id"] == "jenny.interview" and piece["version"] == "1.0"
    assert not (ws / "skills" / "interview").exists()
    assert ledger.get(ws, "jenny.interview") is None
    assert installer.notebook_copy(ws / "wikis" / "palestra", "jenny.interview") is None


def test_a_new_version_enters_only_a_copy_nobody_changed(ws: Path) -> None:
    orto = installer.put_in_notebook(ws, _piece(), ws / "wikis" / "orto")
    palestra = installer.put_in_notebook(ws, _piece(), ws / "wikis" / "palestra")
    (palestra / "SKILL.md").write_text(
        "---\ndescription: changed by you\n---\nmine\n", encoding="utf-8")
    newer = read_zip(zip_of({
        "package.json": json.dumps(meta("skill", version="1.1", lives="notebook")),
        "payload/SKILL.md": "---\ndescription: version two\n---\ntwo\n"}))
    assert installer.put_in_notebook(ws, newer, ws / "wikis" / "orto") == orto
    assert "version two" in (orto / "SKILL.md").read_text(encoding="utf-8")
    installer.put_in_notebook(ws, newer, ws / "wikis" / "palestra")
    assert "changed by you" in (palestra / "SKILL.md").read_text(encoding="utf-8")


def test_the_name_of_a_general_skill_is_never_taken(ws: Path) -> None:
    mine = ws / "skills" / "interview"
    mine.mkdir()
    (mine / "SKILL.md").write_text("---\ndescription: mine\n---\nmine\n", encoding="utf-8")
    folder = installer.put_in_notebook(ws, _piece(), ws / "wikis" / "orto")
    assert folder.name == "interview-2"


def test_an_app_in_an_older_format_still_lives_in_its_notebook() -> None:
    # Un pezzo pubblicato col ``summary`` di prima: Jenny non lo carica, ma resta un'app
    # di quaderno. Si prende in un quaderno e lì si vede rotto, non diventa «generale».
    old = {**APP_JSON, "lives": "notebook", "summary": {"blocks": []}}
    app = {"package.json": json.dumps(meta("app", pkg_id="jenny.trip")),
           "payload/app.json": json.dumps(old)}
    assert read_zip(zip_of(app)).lives == "notebook"
