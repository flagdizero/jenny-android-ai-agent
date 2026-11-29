"""Le righe datate in fondo a una pagina (``utils/page_notes.py``)."""

from __future__ import annotations

from datetime import datetime

from jenny.utils.page_notes import (
    NOTES_MARKER,
    add_note,
    format_note,
    page_body,
    pending_notes,
    settle_notes,
    split_notes,
)

PAGE = "---\ntitle: Ficus\n---\n# Ficus\n\n## Cure\n\nAnnaffiare ogni dieci giorni.\n"
STAMP = datetime(2026, 11, 26, 14, 5)


def test_a_note_is_one_dated_line() -> None:
    assert format_note(STAMP, "[said] rinvasato\n  in terriccio nuovo") == (
        "- 2026-11-26 14:05 — [said] rinvasato in terriccio nuovo"
    )


def test_the_first_note_opens_the_block_at_the_bottom() -> None:
    out = add_note(PAGE, format_note(STAMP, "[said] rinvasato"))

    assert out.startswith(PAGE.rstrip("\n"))
    assert out.endswith(f"\n\n{NOTES_MARKER}\n- 2026-11-26 14:05 — [said] rinvasato\n")


def test_later_notes_queue_up_in_order_and_the_body_does_not_move() -> None:
    one = add_note(PAGE, "- a")
    two = add_note(one, "- b")

    assert pending_notes(two) == ["- a", "- b"]
    assert page_body(two) == PAGE
    assert two.count(NOTES_MARKER) == 1


def test_a_page_without_the_marker_is_all_body() -> None:
    assert split_notes(PAGE) == (PAGE, [])


def test_settling_removes_the_lines_named_and_keeps_the_rest() -> None:
    text = add_note(add_note(add_note(PAGE, "- a"), "- b"), "- c")

    out, gone = settle_notes(text, [1, 3])

    assert gone == ["- a", "- c"]
    assert pending_notes(out) == ["- b"]
    assert page_body(out) == PAGE


def test_settling_the_last_note_removes_the_marker_too() -> None:
    text = add_note(PAGE, "- a")

    out, gone = settle_notes(text, [1])

    assert gone == ["- a"]
    assert out == PAGE
    assert NOTES_MARKER not in out


def test_a_number_that_is_not_there_is_ignored() -> None:
    text = add_note(PAGE, "- a")

    assert settle_notes(text, [7]) == (text, [])
    out, gone = settle_notes(text, [1, 7])
    assert gone == ["- a"]


def test_a_note_on_an_empty_page_is_just_the_block() -> None:
    assert add_note("", "- a") == f"{NOTES_MARKER}\n- a\n"


def test_adding_then_settling_gives_back_the_same_bytes() -> None:
    """«Torna a prima» a mano: la pagina non porta segni del passaggio."""
    text = add_note(PAGE, "- a")

    assert settle_notes(text, [1])[0] == PAGE
