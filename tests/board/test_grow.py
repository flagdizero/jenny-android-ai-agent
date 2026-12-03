"""La bacheca che cresce da sola: quali pagine aspettano un posto, e le scritture.

Niente modello qui: la domanda «dove va questa pagina» sta in
``tests/agent/test_board_close.py``. Dati inventati: il quaderno «piante» di
``conftest.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.board import edit, grow, model
from jenny.board.store import mutate_board, read_board


def _one_card(notebook: Path) -> None:
    edit.add_card(notebook, "Acero", pages=["travaso-acero.md", "irrigazione-acero.md"])


def test_a_notebook_with_few_pages_waits_for_nothing(workspace_root: Path) -> None:
    root = workspace_root / "wikis" / "nuovo"
    (root / "wiki").mkdir(parents=True)
    (root / "wiki" / "una.md").write_text("# Una\n\nQualcosa.\n", encoding="utf-8")
    (root / "wiki" / "due.md").write_text("# Due\n\nAltro.\n", encoding="utf-8")

    assert not grow.pending(root)


def test_a_notebook_with_pages_and_no_board_waits_for_its_first(notebook: Path) -> None:
    todo = grow.pending(notebook)

    assert todo.kind == grow.FIRST and todo.asks_a_model
    assert "ginkgo.md" in todo.pages and "index.md" not in todo.pages


def test_a_board_the_user_emptied_is_not_made_again(notebook: Path) -> None:
    """Chi ha tolto ogni scheda la bacheca la vuole vuota: non rinasce da sola."""
    import asyncio

    _one_card(notebook)
    asyncio.run(edit.remove_card(notebook, "acero"))

    assert not read_board(notebook)["cards"]
    assert not grow.pending(notebook)


def test_the_first_time_on_a_board_the_pages_already_off_it_stay_off(notebook: Path) -> None:
    """Una bacheca curata prima di questa versione non viene riempita di colpo."""
    _one_card(notebook)

    assert grow.pending(notebook).kind == grow.START
    assert not grow.pending(notebook).asks_a_model
    left = grow.start(notebook)

    assert left == 6
    assert not grow.pending(notebook)
    board = read_board(notebook)
    assert board[model.GROWS_SINCE] and "ginkgo.md" in board["orphansSeen"]
    # Una seconda volta non rifà niente.
    assert grow.start(notebook) == 0


def test_a_page_written_after_that_waits_for_a_place(notebook: Path) -> None:
    _one_card(notebook)
    grow.start(notebook)
    (notebook / "wiki" / "potatura-acero.md").write_text(
        "# potatura dell'acero\n\nA fine inverno.\n", encoding="utf-8")

    todo = grow.pending(notebook)

    assert todo.kind == grow.PLACE and todo.pages == ("potatura-acero.md",)


def test_a_page_the_user_took_off_every_card_does_not_come_back(notebook: Path) -> None:
    _one_card(notebook)
    grow.start(notebook)
    edit.remove_pages(notebook, ["irrigazione-acero.md"])

    assert not grow.pending(notebook)


def test_attach_puts_the_page_in_the_drawer_and_says_so(notebook: Path) -> None:
    _one_card(notebook)
    grow.start(notebook)

    card = grow.attach(notebook, "vasi-settembre.md", "acero")

    board = read_board(notebook)
    assert card["id"] == "acero"
    assert "vasi-settembre.md" in model.card_by_id(board, "acero")["pages"]
    row = board["since"][-1]
    assert row["kind"] == "page_attached" and row["title"] == "Acero"
    # Solo una pagina senza scheda: questa strada non ne sposta una già messa.
    with pytest.raises(edit.BoardEditError):
        grow.attach(notebook, "travaso-acero.md", "acero")


def test_a_new_card_is_jennys_until_the_user_renames_it(notebook: Path) -> None:
    _one_card(notebook)

    card = grow.new_card(notebook, "Ginkgo", ["ginkgo.md"], glyph="tree")

    assert card["titleBy"] == model.JENNY and card["pos"]["by"] == model.JENNY
    assert card["glyph"] == "tree" and card["pages"] == ["ginkgo.md"]
    assert read_board(notebook)["since"][-1] == {
        "at": read_board(notebook)["since"][-1]["at"], "kind": "card_added",
        "card": "ginkgo", "title": "Ginkgo"}
    edit.rename_card(notebook, "ginkgo", "Il mio ginkgo")
    assert model.card_by_id(read_board(notebook), "ginkgo")["titleBy"] == model.USER
    # Un glifo che la casa non ha non si scrive: la scheda mostra l'iniziale.
    assert grow.new_card(notebook, "Monstera", ["rinvaso-monstera.md"],
                         glyph="unicorn")["glyph"] == ""


def test_the_first_board_is_born_with_its_skeleton_and_grows_from_then(notebook: Path) -> None:
    made = grow.first_board(
        notebook, ["Stato", "Deciso"],
        [{"title": "Acero", "pages": ["travaso-acero.md", "irrigazione-acero.md"],
          "glyph": "leaf"},
         {"title": "Ginkgo", "pages": ["ginkgo.md", "ginkgo-talea.md"]}],
        off=["dormienza.md"])

    board = read_board(notebook)
    assert [c["title"] for c in made] == ["Acero", "Ginkgo"]
    assert board["skeleton"] == ["Stato", "Deciso"]
    assert board["since"][-1]["kind"] == "board_created" and board["since"][-1]["cards"] == 2
    assert board[model.GROWS_SINCE] and board["orphansSeen"] == ["dormienza.md"]
    # Le pagine che il raggruppamento ha dimenticato aspettano la chiusura dopo.
    assert set(grow.pending(notebook).pages) == {
        "vasi-settembre.md", "rinvaso-monstera.md", "ginkgo-vaso.md"}
    # Una bacheca che ha già schede non «nasce» un'altra volta.
    with pytest.raises(edit.BoardEditError):
        grow.first_board(notebook, [], [{"title": "Altro", "pages": ["dormienza.md"]}])


def test_the_first_board_keeps_a_skeleton_the_user_already_set(notebook: Path) -> None:
    mutate_board(notebook, lambda board: board.update(skeleton=["Vaso", "Acqua"]))

    grow.first_board(notebook, ["Stato", "Deciso"],
                     [{"title": "Acero", "pages": ["travaso-acero.md"]}])

    assert read_board(notebook)["skeleton"] == ["Vaso", "Acqua"]


def test_leave_off_stops_the_asking(notebook: Path) -> None:
    _one_card(notebook)
    grow.start(notebook)
    (notebook / "wiki" / "fonti.md").write_text("# Fonti\n\n- un libro\n", encoding="utf-8")
    assert grow.pending(notebook).pages == ("fonti.md",)

    grow.leave_off(notebook, ["fonti.md"])

    assert not grow.pending(notebook)
