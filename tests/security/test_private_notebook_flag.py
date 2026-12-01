"""Il segno di quaderno privato (``private: true`` nell'``AGENTS.md``) lo toglie
solo l'utente: una scrittura del modello che lo toglie o lo cambia è rifiutata,
una che lo tiene passa. L'editor della WebUI resta suo, e lo può togliere."""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.agent.tools.apply_patch import ApplyPatchTool
from jenny.agent.tools.filesystem import EditFileTool, WriteFileTool
from jenny.utils.wiki_paths import (
    is_private_notebook,
    private_flag_at_risk,
    private_flag_in_text,
)
from jenny.webui.workspace_files import write_file as webui_write_file

ID = "097d8ba49406"
AGENTS = f"---\nid: {ID}\nsummary: diario intimo\nprivate: true\n---\n\n# Diario\n\nTesto.\n"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    notebook = root / "wikis" / "diario"
    (notebook / "wiki").mkdir(parents=True)
    (notebook / "wiki" / "index.md").write_text("# indice\n", encoding="utf-8")
    (notebook / "AGENTS.md").write_text(AGENTS, encoding="utf-8")
    return root


def _agents(ws: Path) -> Path:
    return ws / "wikis" / "diario" / "AGENTS.md"


def _tool(cls, ws: Path):
    return cls(workspace=ws, allowed_dir=ws, restrict_to_workspace=True)


# -- il lettore -----------------------------------------------------------------


@pytest.mark.parametrize(("line", "private"), [
    ("private: true", True),
    ("private: True", True),
    ("private: YES", True),
    ('private: "true"', True),
    ("private: false", False),
    ("private: no", False),
    ("private: 1", False),
    ("private:", False),
    ("", False),
])
def test_only_true_or_yes_make_a_notebook_private(line: str, private: bool) -> None:
    assert private_flag_in_text(f"---\nid: {ID}\n{line}\n---\n# X\n") is private


def test_the_flag_counts_only_in_the_frontmatter() -> None:
    assert not private_flag_in_text("# X\n\nprivate: true\n")


def test_a_notebook_is_private_by_its_folder_or_its_place(ws: Path) -> None:
    from jenny.session.places import main_place, notebook_place

    assert is_private_notebook(ws / "wikis" / "diario")
    assert is_private_notebook(notebook_place(ws, "diario"))
    assert not is_private_notebook(main_place(ws))
    assert not is_private_notebook(None)
    assert not is_private_notebook(ws / "wikis" / "manca")


# -- gli strumenti del modello: rifiuto -----------------------------------------


@pytest.mark.parametrize("content", [
    AGENTS.replace("private: true\n", ""),  # tolto
    AGENTS.replace("private: true", "private: false"),  # cambiato
    AGENTS.replace("private: true", "private: maybe"),
])
async def test_write_file_cannot_take_the_flag_away(ws: Path, content: str) -> None:
    out = await _tool(WriteFileTool, ws).execute(path=str(_agents(ws)), content=content)
    assert out.startswith("Error: not written"), out
    assert "private: true" in out
    assert _agents(ws).read_text(encoding="utf-8") == AGENTS


async def test_edit_file_cannot_take_the_flag_away(ws: Path) -> None:
    out = await _tool(EditFileTool, ws).execute(
        path=str(_agents(ws)), old_text="private: true\n", new_text="")
    assert out.startswith("Error: not written"), out
    assert is_private_notebook(_agents(ws).parent)


async def test_apply_patch_cannot_take_the_flag_away_not_even_dry(ws: Path) -> None:
    edits = [{"path": str(_agents(ws)), "action": "replace",
              "old_text": "private: true", "new_text": "private: no"}]
    for dry in (True, False):
        out = await _tool(ApplyPatchTool, ws).execute(edits=edits, dry_run=dry)
        assert out.startswith("Error: not written"), out
    assert _agents(ws).read_text(encoding="utf-8") == AGENTS


async def test_a_write_that_keeps_the_flag_goes_through(ws: Path) -> None:
    out = await _tool(EditFileTool, ws).execute(
        path=str(_agents(ws)), old_text="Testo.", new_text="Testo nuovo.")
    assert "Error" not in out, out
    assert "Testo nuovo." in _agents(ws).read_text(encoding="utf-8")
    assert is_private_notebook(_agents(ws).parent)


async def test_making_a_notebook_private_is_not_refused(ws: Path) -> None:
    public = AGENTS.replace("private: true\n", "")
    _agents(ws).write_text(public, encoding="utf-8")
    out = await _tool(WriteFileTool, ws).execute(
        path=str(_agents(ws)), content=AGENTS.replace("Testo.", "Altro."))
    assert "Error" not in out, out
    assert is_private_notebook(_agents(ws).parent)


def test_other_files_are_not_guarded(ws: Path) -> None:
    page = ws / "wikis" / "diario" / "wiki" / "index.md"
    assert not private_flag_at_risk(page, "# indice\n")


# -- l'utente ---------------------------------------------------------------------


def test_the_user_can_take_the_flag_away_from_the_editor(ws: Path) -> None:
    webui_write_file(_agents(ws), AGENTS.replace("private: true\n", ""))
    assert not is_private_notebook(_agents(ws).parent)
