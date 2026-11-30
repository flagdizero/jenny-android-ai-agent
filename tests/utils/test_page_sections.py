"""Le sezioni di una pagina (``utils/page_sections.py``)."""

from __future__ import annotations

import pytest

from jenny.utils.page_sections import (
    SectionNotFoundError,
    SubsectionsDroppedError,
    append_section,
    find_section,
    headings,
    replace_section,
    subsections,
    take_sections,
)

PAGE = """---
title: Ficus
---
# Ficus

Sta in salotto dal 2019.

## Cure

Annaffiare ogni dieci giorni.

### Concime

Azotato, a marzo.

## Storia

Regalo di Brio.
"""


def test_the_headings_of_a_page_skip_the_frontmatter_and_code_blocks() -> None:
    text = PAGE + "\n```\n# non un titolo\n```\n"

    assert headings(text) == ["Ficus", "Cure", "Concime", "Storia"]


def test_a_section_runs_to_the_next_heading_of_its_level_or_higher() -> None:
    cure = find_section(PAGE, "cure")

    body = "\n".join(PAGE.split("\n")[cure.body_start:cure.end])
    assert "Annaffiare" in body and "Azotato" in body and "Brio" not in body


def test_the_page_title_owns_only_the_introduction() -> None:
    """Altrimenti «sostituisci la sezione Ficus» sarebbe una riscrittura intera."""
    out, old = replace_section(PAGE, "Ficus", "Sta in camera.")

    assert old == "Sta in salotto dal 2019."
    assert "Sta in camera." in out
    assert "Annaffiare ogni dieci giorni." in out and "Regalo di Brio." in out


def test_replacing_a_section_leaves_every_other_byte_alone() -> None:
    out, old = replace_section(PAGE, "## Storia", "Regalo di Brio, nel 2019.")

    assert old == "Regalo di Brio."
    assert out == PAGE.replace("Regalo di Brio.", "Regalo di Brio, nel 2019.")


def test_replacing_a_middle_section_keeps_what_follows() -> None:
    out, _ = replace_section(PAGE, "Concime", "Azotato, a marzo e a giugno.")

    assert out == PAGE.replace("Azotato, a marzo.", "Azotato, a marzo e a giugno.")


def test_text_without_headings_replaces_only_the_opening() -> None:
    """Il caso del Titan (30/11/2026): «Il protocollo» riscritto con i soli
    paragrafi d'apertura, e i cinque blocchi `###` sotto spariti."""
    out, old = replace_section(PAGE, "Cure", "Annaffiare ogni settimana.")

    assert old == "Annaffiare ogni dieci giorni."
    assert out == PAGE.replace("Annaffiare ogni dieci giorni.", "Annaffiare ogni settimana.")


def test_text_with_every_subsection_replaces_the_whole_section() -> None:
    out, old = replace_section(
        PAGE, "Cure", "Annaffiare ogni settimana.\n\n### Concime\n\nAzotato, a giugno.")

    assert "### Concime" in old
    assert out == PAGE.replace("Annaffiare ogni dieci giorni.", "Annaffiare ogni settimana.") \
        .replace("Azotato, a marzo.", "Azotato, a giugno.")


def test_text_with_headings_cannot_drop_a_subsection() -> None:
    with pytest.raises(SubsectionsDroppedError) as caught:
        replace_section(PAGE, "Cure", "Annaffiare.\n\n### Rinvaso\n\nOgni due anni.")

    assert caught.value.heading == "Cure"
    assert caught.value.missing == ["Concime"]


def test_the_subsections_of_a_section_are_only_its_direct_ones() -> None:
    page = PAGE.replace("Azotato, a marzo.", "Azotato, a marzo.\n\n#### Dosi\n\nPoco.")

    assert subsections(page, "Cure") == ["Concime"]
    assert subsections(page, "Storia") == []


def test_a_heading_repeated_in_the_new_body_is_not_doubled() -> None:
    out, _ = replace_section(PAGE, "Storia", "## Storia\n\nComprato al vivaio.")

    assert out.count("## Storia") == 1
    assert "Comprato al vivaio." in out


def test_a_heading_is_matched_without_case_or_accents() -> None:
    page = "# Città\n\n## Perché andarci\n\nPer il mare.\n"

    assert find_section(page, "perche andarci").title == "Perché andarci"


def test_a_missing_heading_names_the_ones_that_share_a_word() -> None:
    with pytest.raises(SectionNotFoundError) as caught:
        find_section(PAGE, "Cure invernali")

    assert caught.value.near == ["Cure"]


def test_a_new_section_goes_at_the_bottom() -> None:
    out = append_section(PAGE, "Malattie", "Cocciniglia nel 2024.")

    assert out == PAGE + "\n## Malattie\n\nCocciniglia nel 2024.\n"


def test_sections_are_taken_out_verbatim() -> None:
    rest, moved, missing = take_sections(PAGE, ["Cure", "Potatura"])

    assert missing == ["Potatura"]
    assert moved == (
        "## Cure\n\nAnnaffiare ogni dieci giorni.\n\n### Concime\n\nAzotato, a marzo."
    )
    assert "Annaffiare" not in rest and "Azotato" not in rest
    assert rest.endswith("## Storia\n\nRegalo di Brio.\n")
    assert "\n\n\n" not in rest


def test_a_subsection_already_inside_a_taken_section_is_not_taken_twice() -> None:
    _, moved, missing = take_sections(PAGE, ["Cure", "Concime"])

    assert missing == []
    assert moved.count("### Concime") == 1


def test_the_page_title_is_never_moved() -> None:
    rest, moved, missing = take_sections(PAGE, ["Ficus"])

    assert missing == ["Ficus"] and moved == ""
    assert rest == PAGE
