"""``memory_page``: gli appunti di ``MEMORY.md`` diventano pagine della chat principale.

Alla lettera, una sezione per pagina; il file resta dov'è; rifarla non duplica.
I dati sono inventati (il repo è pubblico).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny import db as jdb
from jenny.db_migration import run_pending
from jenny.db_migration.memory_page import sections
from jenny.db_migration.registry import DONE, NOTHING, migrations

MEMORY = """# Long-term Memory

## Infrastructure

- The home server is called `calidus`, on port 8443
- Backups run every night at 02:00

## Projects

- The garden project uses the Tuesday market list
  (the list is kept by Marta)

## Empty for now

"""


@pytest.fixture
def workspace(tmp_path: Path):
    ws = tmp_path / "workspace"
    (ws / "memory").mkdir(parents=True)
    yield ws
    jdb.close_all()


def _only(name: str = "memory_page"):
    return tuple(m for m in migrations() if m.name == name)


def _pages(ws: Path) -> dict[str, str]:
    folder = ws / "memory" / "wiki"
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.md"))}


def test_each_section_becomes_a_page_word_for_word(workspace: Path) -> None:
    (workspace / "memory" / "MEMORY.md").write_text(MEMORY, encoding="utf-8")

    assert run_pending(workspace, registry=_only()) == {"memory_page": DONE}

    assert _pages(workspace) == {
        "infrastructure.md": "# Infrastructure\n\n"
                             "- The home server is called `calidus`, on port 8443\n"
                             "- Backups run every night at 02:00\n",
        "projects.md": "# Projects\n\n"
                       "- The garden project uses the Tuesday market list\n"
                       "  (the list is kept by Marta)\n",
    }
    # Il file resta: un APK di prima lo ritrova intero.
    assert (workspace / "memory" / "MEMORY.md").read_text(encoding="utf-8") == MEMORY


def test_running_it_again_copies_nothing_twice(workspace: Path) -> None:
    (workspace / "memory" / "MEMORY.md").write_text(MEMORY, encoding="utf-8")
    run_pending(workspace, registry=_only())
    before = _pages(workspace)

    # ``skipped``: già fatta, e nessuna sezione nuova la riapre.
    assert run_pending(workspace, registry=_only()) == {"memory_page": "skipped"}
    assert _pages(workspace) == before


def test_a_file_that_comes_back_different_adds_only_what_is_new(workspace: Path) -> None:
    """Il ripristino di uno snapshot di prima riporta un ``MEMORY.md`` diverso:
    le sezioni già copiate restano com'erano, anche se la pagina è cambiata nel
    frattempo, e quella nuova arriva accanto."""
    source = workspace / "memory" / "MEMORY.md"
    source.write_text(MEMORY, encoding="utf-8")
    run_pending(workspace, registry=_only())
    page = workspace / "memory" / "wiki" / "projects.md"
    page.write_text("# Projects\n\nRewritten by hand.\n", encoding="utf-8")

    source.write_text(MEMORY + "## People\n\n- Marta keeps the market list\n", encoding="utf-8")
    assert run_pending(workspace, registry=_only()) == {"memory_page": DONE}

    pages = _pages(workspace)
    assert pages["projects.md"] == "# Projects\n\nRewritten by hand.\n"
    assert pages["people.md"] == "# People\n\n- Marta keeps the market list\n"
    assert len(pages) == 3


def test_a_page_of_the_users_with_that_name_is_not_overwritten(workspace: Path) -> None:
    (workspace / "memory" / "MEMORY.md").write_text(MEMORY, encoding="utf-8")
    mine = workspace / "memory" / "wiki" / "projects.md"
    mine.parent.mkdir()
    mine.write_text("# Projects\n\nMine.\n", encoding="utf-8")

    run_pending(workspace, registry=_only())

    pages = _pages(workspace)
    assert pages["projects.md"] == "# Projects\n\nMine.\n"
    assert pages["projects-2.md"].startswith("# Projects\n\n- The garden project")


def test_the_untouched_template_makes_no_page(workspace: Path) -> None:
    from jenny.utils.helpers import load_bundled_template

    template = load_bundled_template("memory/MEMORY.md")
    assert template is not None
    (workspace / "memory" / "MEMORY.md").write_text(template, encoding="utf-8")

    assert run_pending(workspace, registry=_only()) == {"memory_page": NOTHING}
    assert not (workspace / "memory" / "wiki").exists()


def test_no_file_is_nothing(workspace: Path) -> None:
    assert run_pending(workspace, registry=_only()) == {"memory_page": NOTHING}


def test_text_before_the_first_section_takes_the_files_title() -> None:
    text = "# What I know\n\n- A loose fact, with no section\n\n## Places\n\n- Cremona\n"

    assert sections(text) == [
        ("What I know", "- A loose fact, with no section"),
        ("Places", "- Cremona"),
    ]
