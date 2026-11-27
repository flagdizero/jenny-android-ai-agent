"""Il diario di un quaderno si allunga e basta, anche per gli strumenti dei file.

Le righe le mette ``note``; chi le legge tiene un cursore sul numero di righe
(``agent/journal_cursor.py``). Sull'emulatore, il 27/11/2026, un aiutante
mandato a «scrivere la riga nel diario» ha lasciato il file del giorno con la
sola intestazione: la riga detta dall'utente un minuto prima non c'era più.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.agent.tools.filesystem import EditFileTool, WriteFileTool

DAY = "# 2026-11-27\n\n- 10:02 — [said] Ficus rinvasato\n"


@pytest.fixture
def journal(tmp_path: Path) -> Path:
    day = tmp_path / "wikis" / "piante" / "raw" / "journal" / "20261127.md"
    day.parent.mkdir(parents=True)
    day.write_text(DAY, encoding="utf-8")
    return day


async def test_rewriting_the_day_is_refused(tmp_path: Path, journal: Path) -> None:
    tool = WriteFileTool(workspace=tmp_path, allowed_dir=tmp_path)

    out = await tool.execute(path=str(journal), content="# 2026-11-27\n")

    assert out.startswith("Not written:") and "`note`" in out
    assert journal.read_text(encoding="utf-8") == DAY


async def test_changing_a_line_is_refused(tmp_path: Path, journal: Path) -> None:
    tool = EditFileTool(workspace=tmp_path, allowed_dir=tmp_path)

    out = await tool.execute(path=str(journal), old_text="rinvasato", new_text="potato")

    assert out.startswith("Not written:")
    assert journal.read_text(encoding="utf-8") == DAY


async def test_adding_at_the_end_is_allowed(tmp_path: Path, journal: Path) -> None:
    """Un quaderno scritto a mano il diario lo allunga così."""
    tool = WriteFileTool(workspace=tmp_path, allowed_dir=tmp_path)
    longer = DAY + "- 10:05 — [said] Concime a marzo\n"

    out = await tool.execute(path=str(journal), content=longer)

    assert out.startswith("Successfully wrote")
    assert journal.read_text(encoding="utf-8") == longer


async def test_a_new_day_and_other_files_are_not_touched_by_the_rule(tmp_path: Path) -> None:
    tool = WriteFileTool(workspace=tmp_path, allowed_dir=tmp_path)
    day = tmp_path / "wikis" / "piante" / "raw" / "journal" / "20261128.md"
    page = tmp_path / "wikis" / "piante" / "wiki" / "ficus.md"
    page.parent.mkdir(parents=True)
    page.write_text("# Ficus\n\nVecchio.\n", encoding="utf-8")

    assert (await tool.execute(path=str(day), content="# 2026-11-28\n")).startswith("Successfully")
    assert (await tool.execute(path=str(page), content="# Ficus\n\nNuovo.\n")).startswith(
        "Successfully")
