"""``page``: una pagina cambiata un pezzo alla volta, indicata per nome."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path

import pytest

from jenny.agent.tools.context import TurnFacts, bind_turn_facts, reset_turn_facts
from jenny.agent.tools.page import PageTool
from jenny.board.store import mutate_board, read_board
from jenny.security.workspace_access import WorkspaceScopeResolver, enter_workspace_scope
from jenny.utils.page_notes import NOTES_MARKER, add_note, pending_notes

FICUS = """---
title: Ficus benjamina
---
# Ficus benjamina

Sta in salotto dal 2019.

## Cure

Annaffiare ogni dieci giorni. Concime azotato a marzo.

## Storia

Regalo di Brio.
"""


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    for name in ("piante", "viaggi"):
        (tmp_path / "wikis" / name / "wiki").mkdir(parents=True)
    (tmp_path / "wikis" / "piante" / "wiki" / "ficus.md").write_text(FICUS, encoding="utf-8")
    (tmp_path / "wikis" / "viaggi" / "wiki" / "sofia.md").write_text(
        "# Sofia\n\n## Da vedere\n\nL'orto botanico.\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def tool(workspace: Path) -> PageTool:
    return PageTool(workspace=workspace)


@pytest.fixture
def turn(workspace: Path):
    resolver = WorkspaceScopeResolver(
        default_workspace=workspace, default_restrict_to_workspace=True)

    @contextmanager
    def bound(place: str = "", *, said: str | None = "", readonly: bool = False):
        scope = resolver.for_project(f"project:{place}") if place else resolver.main()
        facts = (TurnFacts(origin="user", user_texts=[said] if said else [])
                 if said is not None else TurnFacts())
        with ExitStack() as stack:
            stack.enter_context(
                enter_workspace_scope(scope.without_write_access() if readonly else scope))
            token = bind_turn_facts(facts)
            stack.callback(reset_turn_facts, token)
            yield

    return bound


def _ficus(workspace: Path) -> Path:
    return workspace / "wikis" / "piante" / "wiki" / "ficus.md"


# ── replace_section ──────────────────────────────────────────────────────────


async def test_one_section_is_rewritten_and_the_rest_does_not_move(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="Ficus benjamina", heading="Cure",
            text="Annaffiare ogni dieci giorni. Concime azotato a marzo e a giugno.")

    assert out == "Section «Cure» of [[Ficus benjamina]] rewritten."
    assert _ficus(workspace).read_text("utf-8") == FICUS.replace(
        "Concime azotato a marzo.", "Concime azotato a marzo e a giugno.")


async def test_what_the_new_text_dropped_comes_back_as_a_warning_not_a_refusal(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="ficus", heading="Storia",
            text="Arrivato nel 2019.")

    assert "rewritten" in out
    assert "No longer in this section: Brio" in out
    assert "Arrivato nel 2019." in _ficus(workspace).read_text("utf-8")


async def test_text_without_headings_keeps_the_subsections_and_says_so(
    tool: PageTool, turn, workspace: Path
) -> None:
    page = FICUS.replace("Concime azotato a marzo.",
                         "Concime azotato a marzo.\n\n### Rinvaso\n\nNel vaso da 30 cm.")
    _ficus(workspace).write_text(page, encoding="utf-8")
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="Ficus benjamina", heading="Cure",
            text="Annaffiare ogni settimana. Concime azotato a marzo.")

    assert "its subsections stay as they were («Rinvaso»)" in out
    assert "No longer in this section" not in out
    assert _ficus(workspace).read_text("utf-8") == page.replace(
        "ogni dieci giorni", "ogni settimana")


async def test_text_with_headings_that_drops_a_subsection_writes_nothing(
    tool: PageTool, turn, workspace: Path
) -> None:
    page = FICUS.replace("Concime azotato a marzo.",
                         "Concime azotato a marzo.\n\n### Rinvaso\n\nNel vaso da 30 cm.")
    _ficus(workspace).write_text(page, encoding="utf-8")
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="Ficus benjamina", heading="Cure",
            text="Annaffiare.\n\n### Potatura\n\nA febbraio.")

    assert out.startswith("Nothing was written")
    assert "«Rinvaso»" in out and "send text with no headings" in out
    assert _ficus(workspace).read_text("utf-8") == page


async def test_settled_notes_leave_the_bottom_of_the_page(
    tool: PageTool, turn, workspace: Path
) -> None:
    page = _ficus(workspace)
    text = add_note(FICUS, "- 2026-11-26 14:05 — [said] Rinvasato nel vaso da 30 cm")
    page.write_text(add_note(text, "- 2026-11-26 14:06 — [inferred] Soffre le correnti"),
                    encoding="utf-8")

    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="Ficus benjamina", heading="Cure",
            text="Annaffiare ogni dieci giorni. Concime azotato a marzo. "
                 "Rinvasato a novembre 2026 nel vaso da 30 cm.",
            settles=[1])

    after = page.read_text("utf-8")
    assert "Notes settled: 1." in out
    assert pending_notes(after) == ["- 2026-11-26 14:06 — [inferred] Soffre le correnti"]
    assert after.count(NOTES_MARKER) == 1


async def test_a_note_whose_numbers_are_not_in_the_new_text_stays(
    tool: PageTool, turn, workspace: Path
) -> None:
    """Chi scrive dichiara di aver integrato la nota: il codice controlla."""
    page = _ficus(workspace)
    page.write_text(
        add_note(FICUS, "- 2026-11-26 14:05 — [said] Rinvasato nel vaso da 300 mm"),
        encoding="utf-8")

    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="Ficus benjamina", heading="Cure",
            text="Annaffiare ogni dieci giorni. Concime azotato a marzo. Rinvasato.",
            settles=[1])

    assert "Still at the bottom" in out and "300" in out
    assert len(pending_notes(page.read_text("utf-8"))) == 1


async def test_notes_left_waiting_are_mentioned(tool: PageTool, turn, workspace: Path) -> None:
    _ficus(workspace).write_text(add_note(FICUS, "- 2026-11-26 14:05 — [said] Rinvasato"),
                                 encoding="utf-8")

    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="ficus", heading="Storia",
            text="Regalo di Brio, nel 2019.")

    assert "1 note(s) still wait at the bottom" in out


async def test_a_heading_that_resembles_none_becomes_a_new_section(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="ficus", heading="Malattie",
            text="Cocciniglia nel 2024.")

    assert out == "Section «Malattie» of [[Ficus benjamina]] added."
    assert _ficus(workspace).read_text("utf-8") == FICUS + "\n## Malattie\n\nCocciniglia nel 2024.\n"


async def test_a_heading_missed_by_little_is_refused_with_the_real_ones(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="ficus", heading="Cure invernali", text="Meno acqua.")

    assert "No section «Cure invernali»" in out and "«Cure»" in out
    assert _ficus(workspace).read_text("utf-8") == FICUS


async def test_a_link_to_no_page_is_reported(tool: PageTool, turn) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="ficus", heading="Storia",
            text="Regalo di Brio. Vedi [[Orchidea]].")

    assert "Links that point to no page: [[Orchidea]]." in out


async def test_an_unknown_page_writes_nothing(tool: PageTool, turn, workspace: Path) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="replace_section", page="Ficus elastica", heading="Cure", text="x")

    assert "No page named 'Ficus elastica'" in out and "[[Ficus benjamina]]" in out


# ── create ───────────────────────────────────────────────────────────────────


async def test_a_new_page_gets_its_title_and_a_file_named_after_it(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante"):
        out = await tool.execute(action="create", page="Orchidea bianca", text="Fiorisce a marzo.")

    assert out == "Page [[Orchidea bianca]] created."
    assert (workspace / "wikis/piante/wiki/orchidea-bianca.md").read_text("utf-8") == (
        "# Orchidea bianca\n\nFiorisce a marzo.\n")


async def test_a_new_page_goes_on_the_card_named(tool: PageTool, turn, workspace: Path) -> None:
    root = workspace / "wikis" / "piante"

    def seed(board: dict) -> None:
        board["cards"].append({"id": "c1", "title": "Piante di casa", "pages": ["ficus.md"]})

    mutate_board(root, seed)

    with turn("piante"):
        out = await tool.execute(
            action="create", page="Orchidea", text="Fiorisce a marzo.", card="Piante di casa")
        off = await tool.execute(action="create", page="Cactus", text="Poca acqua.")

    assert out == "Page [[Orchidea]] created. It is on the card «Piante di casa»."
    assert "orchidea.md" in read_board(root)["cards"][0]["pages"]
    assert "It is on no card yet" in off


async def test_a_page_that_exists_is_not_created_again(tool: PageTool, turn) -> None:
    with turn("piante"):
        out = await tool.execute(action="create", page="Ficus benjamina", text="x")

    assert "already exists" in out


async def test_the_main_place_keeps_its_pages_under_memory(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn():
        out = await tool.execute(action="create", page="Abitudini", text="Risposte brevi.")

    assert out == "Page [[Abitudini]] created."
    assert (workspace / "memory" / "wiki" / "abitudini.md").is_file()
    assert not (workspace / "wiki").exists()


# ── split ────────────────────────────────────────────────────────────────────


async def test_sections_move_word_for_word_into_a_new_page(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="split", page="Ficus benjamina", headings=["Cure"], title="Cure del ficus")

    new = (workspace / "wikis/piante/wiki/cure-del-ficus.md").read_text("utf-8")
    old = _ficus(workspace).read_text("utf-8")
    assert new == ("# Cure del ficus\n\n## Cure\n\n"
                   "Annaffiare ogni dieci giorni. Concime azotato a marzo.\n")
    assert "Annaffiare" not in old and old.endswith("Regalo di Brio.\n\n[[Cure del ficus]]\n")
    assert "word for word" in out


async def test_splitting_keeps_the_waiting_notes_on_the_source_page(
    tool: PageTool, turn, workspace: Path
) -> None:
    _ficus(workspace).write_text(add_note(FICUS, "- 2026-11-26 14:05 — [said] Rinvasato"),
                                 encoding="utf-8")

    with turn("piante"):
        out = await tool.execute(
            action="split", page="ficus", headings=["Storia"], title="Storia del ficus")

    assert "The 1 note(s) at the bottom stay on [[Ficus benjamina]]." in out
    assert pending_notes(_ficus(workspace).read_text("utf-8")) == [
        "- 2026-11-26 14:05 — [said] Rinvasato"]


async def test_a_split_of_sections_that_are_not_there_moves_nothing(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante"):
        out = await tool.execute(
            action="split", page="ficus", headings=["Potatura"], title="Potatura")

    assert "nothing was moved" in out
    assert _ficus(workspace).read_text("utf-8") == FICUS
    assert not (workspace / "wikis/piante/wiki/potatura.md").exists()


# ── Dove si può scrivere ─────────────────────────────────────────────────────


async def test_another_notebooks_pages_change_only_when_the_user_named_it(
    tool: PageTool, turn, workspace: Path
) -> None:
    sofia = workspace / "wikis" / "viaggi" / "wiki" / "sofia.md"
    before = sofia.read_text("utf-8")

    with turn(said="aggiungi il museo"):
        out = await tool.execute(
            action="replace_section", page="Sofia", notebook="viaggi", heading="Da vedere",
            text="L'orto botanico e il museo.")
    assert "did not name the notebook 'viaggi'" in out
    assert sofia.read_text("utf-8") == before

    with turn(said="nel quaderno viaggi aggiungi il museo a Sofia"):
        out = await tool.execute(
            action="replace_section", page="Sofia", notebook="viaggi", heading="Da vedere",
            text="L'orto botanico e il museo.")
    assert "rewritten" in out
    assert "il museo" in sofia.read_text("utf-8")


async def test_a_turn_the_system_opened_never_reaches_another_notebook(
    tool: PageTool, turn, workspace: Path
) -> None:
    with turn("piante", said=None):
        out = await tool.execute(
            action="replace_section", page="Sofia", notebook="viaggi", heading="Da vedere",
            text="Altro.")

    assert "did not name the notebook" in out


async def test_nothing_changes_in_a_read_only_turn(tool: PageTool, turn, workspace: Path) -> None:
    with turn("piante", readonly=True):
        out = await tool.execute(
            action="replace_section", page="ficus", heading="Cure", text="Niente.")

    assert "read-only" in out
    assert _ficus(workspace).read_text("utf-8") == FICUS


async def test_bad_calls_say_what_is_missing(tool: PageTool, turn) -> None:
    with turn("piante"):
        assert "Unknown action" in await tool.execute(action="rewrite", page="ficus")
        assert "Name the page" in await tool.execute(action="create", page=" ")
        assert "Name the section" in await tool.execute(
            action="replace_section", page="ficus", text="x")
        assert "`text` was empty" in await tool.execute(
            action="replace_section", page="ficus", heading="Cure", text=" ")
        assert "split needs" in await tool.execute(action="split", page="ficus")
