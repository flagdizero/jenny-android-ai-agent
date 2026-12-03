"""La bacheca alla chiusura: le pagine nuove trovano una scheda, senza chiederlo.

Come ``test_dream_close.py``: un ``AgentLoop`` vero, col suo registro di
annullamento, e al posto del modello un copione. Qui il copione ha due voci —
il turno di Dream (con gli strumenti) e le domande chiuse del passo sulla
bacheca (senza): quel che si prova è che il codice scrive solo quel che ha
validato, e solo dove gli spetta.

Dati inventati: un quaderno «orto».
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from jenny.agent import board_close, dream, turn_work
from jenny.agent.loop import AgentLoop
from jenny.agent.tools.board import BoardTool, show
from jenny.board import drawers, edit, grow, model
from jenny.board.store import read_board, read_card_summary
from jenny.bus.queue import MessageBus
from jenny.config import paths as paths_mod
from jenny.providers.base import LLMResponse
from jenny.runtime.context import get_runtime_context
from jenny.security.workspace_access import enter_workspace_scope, scope_for_notebook
from jenny.session.places import notebook_place
from jenny.utils.helpers import sync_workspace_templates
from jenny.utils.prompt_templates import render_template

PAGES = {
    "pomodori.md": "# Pomodori\n\n## Varietà\n\n- San Marzano: 12 piante dal vivaio Bertoli\n"
                   "- Cuore di bue: 6 piante\n\n## Trapianto\n\n- Trapiantati il 9 maggio\n",
    "irrigazione.md": "# Irrigazione\n\n## Impianto\n\n- Ala gocciolante da 16 mm, 4 linee\n"
                      "- Centralina Gardena sul rubinetto del pozzo\n",
    "spese.md": "# Spese\n\n## Totale\n\n- Spesi finora: 197,80 euro\n- Tetto: 250 euro\n",
}
SAID = "Ho comprato una compostiera in legno da un metro cubo, sta dietro il capanno."


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    previous = get_runtime_context().workspace_dir
    root = tmp_path / "workspace"
    root.mkdir()
    paths_mod.set_workspace_dir(str(root))
    sync_workspace_templates(root, silent=True)
    pages = root / "wikis" / "orto" / "wiki"
    pages.mkdir(parents=True)
    for name, text in PAGES.items():
        (pages / name).write_text(text, encoding="utf-8")
    try:
        yield root
    finally:
        dream._IN_FLIGHT.clear()
        dream._FAILURES.clear()
        dream._RECENT_PASSES.clear()
        paths_mod.set_workspace_dir(str(previous) if previous else "")


class _Model:
    """Le risposte alle domande chiuse, per domanda; il turno di Dream dice ``DONE``."""

    def __init__(self) -> None:
        self.place: list[str] = []
        self.first: list[str] = []
        self.drawer: list[str] = []
        self.turn: list[LLMResponse] = []
        self.asked: list[tuple[str, str]] = []
        self.turns = 0
        self.broken = False

    async def chat(self, **kwargs: Any) -> LLMResponse:
        messages = kwargs["messages"]
        if kwargs.get("tools"):
            self.turns += 1
            return self.turn.pop(0) if self.turn else LLMResponse(content="DONE", tool_calls=[])
        if self.broken:
            raise RuntimeError("the provider is down")
        system, user = messages[0]["content"], messages[-1]["content"]
        if system.startswith("A notebook has a board of cards"):
            kind, queue = "place", self.place
        elif system.startswith("A notebook has pages and no board yet"):
            kind, queue = "first", self.first
        else:
            kind, queue = "drawer", self.drawer
        self.asked.append((kind, user))
        return LLMResponse(content=queue.pop(0) if queue else "", tool_calls=[])

    def of(self, kind: str) -> list[str]:
        return [user for k, user in self.asked if k == kind]


def _loop(workspace: Path) -> tuple[AgentLoop, _Model]:
    script = _Model()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"
    provider.generation.max_tokens = 1024
    provider.chat_with_retry = script.chat
    provider.chat_stream_with_retry = script.chat
    loop = AgentLoop(bus=MessageBus(), provider=provider, workspace=workspace, model="test-model")
    return loop, script


def _drawer(brief: str, **sections: str) -> str:
    return json.dumps({"brief": brief, "sections": [
        {"title": title, "text": text} for title, text in sections.items()]})


def _board(root: Path) -> None:
    """Una bacheca con due schede e i loro cassetti, che cresce già da sola."""
    edit.set_skeleton(root, ["Stato", "Deciso"])
    edit.add_card(root, "Pomodori", pages=["pomodori.md"])
    edit.add_card(root, "Irrigazione", pages=["irrigazione.md"])
    drawers.write_drawer(
        root, "pomodori", pages=["pomodori.md"], skeleton=["Stato", "Deciso"],
        brief="12 San Marzano e 6 Cuore di bue, trapiantati il 9 maggio.",
        sections=[{"title": "Stato", "sources": ["pomodori.md"],
                   "text": "12 San Marzano dal vivaio Bertoli e 6 Cuore di bue, "
                           "trapiantati il 9 maggio."}])
    grow.start(root)


def _page(root: Path, name: str, text: str) -> None:
    (root / "wiki" / name).write_text(text, encoding="utf-8")


def _talk(loop: AgentLoop, key: str, text: str) -> None:
    session = loop.sessions.get_or_create(key)
    session.add_message("user", text)
    loop.sessions.save(session)


# ── leggere le risposte ─────────────────────────────────────────────────────


def test_a_placing_answer_is_one_of_three_things() -> None:
    ids = ["pomodori", "irrigazione"]

    assert board_close.parse_place("CARD pomodori", ids) == ("card", "pomodori", "")
    assert board_close.parse_place("card `irrigazione`\n", ids) == ("card", "irrigazione", "")
    assert board_close.parse_place("NEW Compost | leaf", ids) == ("new", "Compost", "leaf")
    assert board_close.parse_place("Here it is:\nNEW «Galline ovaiole»", ids) == (
        "new", "Galline ovaiole", "")
    assert board_close.parse_place("NONE", ids) == ("none", "", "")
    for bad in ("CARD spese", "NEW", "it goes with the tomatoes", ""):
        with pytest.raises(ValueError):
            board_close.parse_place(bad, ids)


def test_a_first_board_that_invents_or_repeats_a_page_is_refused() -> None:
    pages = list(PAGES)
    good = json.dumps({
        "sections": ["Stato", "Deciso", "Aperto"],
        "cards": [{"title": "Pomodori", "icon": "leaf", "pages": ["pomodori.md"]},
                  {"title": "Acqua", "pages": ["irrigazione.md"]}],
        "off": ["spese.md", "non-esiste.md"]})

    skeleton, groups, off = board_close.parse_first(f"```json\n{good}\n```", pages)

    assert skeleton == ["Stato", "Deciso", "Aperto"] and off == ["spese.md"]
    assert [g["title"] for g in groups] == ["Pomodori", "Acqua"]
    for cards in (
        [{"title": "Tutto", "pages": ["pomodori.md", "serra.md"]}],            # inventata
        [{"title": "A", "pages": ["pomodori.md"]}, {"title": "B", "pages": ["pomodori.md"]}],
        [{"title": "A", "pages": ["pomodori.md"]}, {"title": "a", "pages": ["spese.md"]}],
        [{"title": "", "pages": ["pomodori.md"]}],
        [],
    ):
        with pytest.raises(ValueError):
            board_close.parse_first(json.dumps({"cards": cards}), pages)


# ── la prima bacheca ────────────────────────────────────────────────────────


async def test_a_notebook_gets_its_first_board_when_the_conversation_closes(
    workspace: Path,
) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    script.first.append(json.dumps({
        "sections": ["Stato", "Deciso"],
        "cards": [{"title": "Pomodori", "icon": "leaf", "pages": ["pomodori.md"]},
                  {"title": "Acqua e conti", "pages": ["irrigazione.md", "spese.md"]}]}))
    script.drawer += [
        _drawer("12 San Marzano e 6 Cuore di bue.", Stato="Trapiantati il 9 maggio."),
        _drawer("Quattro linee e 197,80 euro spesi.", Stato="Ala gocciolante da 16 mm."),
    ]
    assert dream.due(loop, place) is True

    outcome = await dream.run_dream(loop, place)

    board = read_board(place.root)
    assert outcome.status == "done" and outcome.board.born == 2
    assert [c["title"] for c in board["cards"]] == ["Pomodori", "Acqua e conti"]
    assert all(c["titleBy"] == model.JENNY for c in board["cards"])
    assert board["skeleton"] == ["Stato", "Deciso"]
    # I due cassetti si scrivono insieme, e quale domanda arrivi prima al modello
    # non è fisso: il copione risponde in ordine, quindi si guardano tutti e due.
    assert {read_card_summary(place.root, c)["brief"] for c in ("pomodori", "acqua-e-conti")} == {
        "12 San Marzano e 6 Cuore di bue.", "Quattro linee e 197,80 euro spesi."}
    assert read_card_summary(place.root, "acqua-e-conti")["sections"][0]["sources"] == [
        "irrigazione.md", "spese.md"]
    assert board["since"][-1]["kind"] == "board_created"
    # Nessuno ha parlato e nessuna nota aspettava: il turno di Dream non parte.
    assert script.turns == 0
    # L'elenco delle pagine porta i nomi dei file e di cosa parlano.
    assert "- pomodori.md — «Pomodori» — sections: Varietà, Trapianto" in script.of("first")[0]
    # Fatto: non c'è più niente che aspetta, e chi ha chiesto lo legge.
    assert dream.due(loop, place) is False
    assert "2" in dream.describe(outcome) and dream.describe(outcome, asked=False) == ""


async def test_the_first_board_can_be_taken_back_with_the_pass(workspace: Path) -> None:
    from jenny.agent.write_journal import journal_for, undo_set

    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    script.first.append(json.dumps({"cards": [
        {"title": "Orto", "pages": ["pomodori.md", "irrigazione.md", "spese.md"]}]}))
    script.drawer.append(_drawer("Tutto l'orto.", Stato="Pomodori, acqua e conti."))

    outcome = await dream.run_dream(loop, place, manual=True)
    assert read_board(place.root)["cards"] and turn_work.read_row(workspace, outcome.turn)

    undo_set([journal_for(workspace, turn_work.turn_journal_key(outcome.turn))])

    assert not (read_board(place.root) or {}).get("cards")
    assert read_card_summary(place.root, "orto") is None


async def test_a_first_board_that_cannot_be_read_is_not_tried_for_ever(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")

    for _ in range(board_close.FIRST_BOARD_TRIES):
        script.first += ["I would group them by season.", "{not json"]
        assert dream.due(loop, place) is True
        outcome = await dream.run_dream(loop, place, manual=True)
        assert outcome.status == "done" and not outcome.board.changed

    assert not (read_board(place.root) or {}).get("cards")
    assert dream.due(loop, place) is False


# ── una pagina nuova ────────────────────────────────────────────────────────


async def test_a_new_page_goes_on_the_card_that_is_about_it(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "peronospora.md",
          "# Peronospora\n\n- Macchie brune sulle San Marzano dal 14 giugno\n- Rame ogni 10 giorni\n")
    script.place.append("CARD pomodori")
    script.drawer.append(_drawer(
        "12 San Marzano e 6 Cuore di bue, trapiantati il 9 maggio; peronospora dal 14 giugno.",
        Stato="12 San Marzano dal vivaio Bertoli e 6 Cuore di bue, trapiantati il 9 maggio.",
        Deciso="Rame ogni 10 giorni contro la peronospora."))

    outcome = await dream.run_dream(loop, place)

    board = read_board(place.root)
    assert outcome.board.placed == ("Peronospora",) and not outcome.board.cards
    assert model.card_by_id(board, "pomodori")["pages"] == ["pomodori.md", "peronospora.md"]
    assert board["since"][-1]["kind"] == "page_attached"
    # La domanda porta le schede con quel che dicono, e la pagina.
    asked = script.of("place")[0]
    assert "- `pomodori` «Pomodori» — pages: Pomodori — 12 San Marzano e 6 Cuore di bue" in asked
    assert "PAGE: `peronospora.md` «Peronospora»" in asked and "Rame ogni 10 giorni" in asked
    # Il cassetto si aggiorna col suo testo di adesso davanti, e le due pagine.
    drawer = script.of("drawer")[0]
    assert "DRAWER NOW:" in drawer and "[Stato] 12 San Marzano dal vivaio Bertoli" in drawer
    assert "--- pomodori.md" in drawer and "--- peronospora.md" in drawer
    summary = read_card_summary(place.root, "pomodori")
    assert [s["title"] for s in summary["sections"]] == ["Stato", "Deciso"]
    assert dream.due(loop, place) is False


async def test_a_page_about_something_else_gets_a_card_of_its_own(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "compost.md", "# Compost\n\n- Compostiera in legno da 1 m³\n")
    script.place.append("NEW Compost | leaf")
    script.drawer.append(_drawer("Una compostiera da 1 m³.", Stato="Compostiera in legno."))
    _talk(loop, "project:orto", SAID)

    outcome = await dream.run_dream(loop, place, manual=True)

    card = model.card_by_id(read_board(place.root), "compost")
    assert outcome.board.cards == ("Compost",)
    assert card["pages"] == ["compost.md"] and card["glyph"] == "leaf"
    assert card["titleBy"] == model.JENNY
    assert read_card_summary(place.root, "compost")["brief"] == "Una compostiera da 1 m³."
    # Il turno di Dream c'è stato (l'utente aveva parlato), e la bacheca dopo di lui.
    assert script.turns >= 1
    assert "«Compost»" in dream.describe(outcome)


async def test_a_page_that_is_no_subject_stays_off_and_is_not_asked_again(
    workspace: Path,
) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "fonti.md", "# Fonti\n\n- un libro\n- un video\n")
    script.place.append("NONE")

    outcome = await dream.run_dream(loop, place)

    assert not outcome.board.changed
    assert "fonti.md" in read_board(place.root)["orphansSeen"]
    assert dream.due(loop, place) is False


async def test_a_board_that_never_grew_keeps_its_backlog_off(workspace: Path) -> None:
    """Una bacheca di prima: le pagine già fuori non si chiedono, solo le nuove."""
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    edit.add_card(place.root, "Pomodori", pages=["pomodori.md"])
    assert dream.due(loop, place) is True

    outcome = await dream.run_dream(loop, place)

    assert outcome.status == "nothing" and script.asked == []
    assert set(read_board(place.root)["orphansSeen"]) == {"irrigazione.md", "spese.md"}
    assert dream.due(loop, place) is False


async def test_an_answer_that_names_no_card_writes_nothing(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "serra.md", "# Serra\n\n- Tunnel 3 x 4 m\n")
    before = read_board(place.root)["cards"]
    script.place += ["CARD giardino", "It belongs with the tomatoes, I think."]

    outcome = await dream.run_dream(loop, place)

    assert not outcome.board.changed and read_board(place.root)["cards"] == before
    assert len(script.of("place")) == 2
    # Due risposte illeggibili: non si richiede a ogni chiusura.
    assert dream.due(loop, place) is False


async def test_a_provider_that_is_down_leaves_the_page_for_the_next_close(
    workspace: Path,
) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "serra.md", "# Serra\n\n- Tunnel 3 x 4 m\n")
    script.broken = True

    outcome = await dream.run_dream(loop, place)

    assert outcome.status == "done" and not outcome.board.changed
    assert "serra.md" not in read_board(place.root)["orphansSeen"]
    assert dream.due(loop, place) is True


async def test_at_most_two_cards_are_born_at_a_close(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    for name in ("compost", "galline", "serra"):
        _page(place.root, f"{name}.md", f"# {name.title()}\n\n- qualcosa su {name}\n")
    script.place += ["NEW Compost", "NEW Galline", "NEW Serra"]
    script.drawer += [_drawer("b", Stato="t")] * 3

    outcome = await dream.run_dream(loop, place)

    assert outcome.board.cards == ("Compost", "Galline")
    assert grow.pending(place.root).pages == ("serra.md",)
    assert dream.due(loop, place) is True


async def test_a_new_card_with_the_name_of_one_that_is_there_joins_it(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "timer.md", "# Timer\n\n- Due programmi\n")
    script.place.append("NEW irrigazione")
    script.drawer.append(_drawer("Quattro linee e un timer.", Stato="Due programmi."))

    outcome = await dream.run_dream(loop, place)

    board = read_board(place.root)
    assert len(board["cards"]) == 2 and outcome.board.placed == ("Timer",)
    assert "timer.md" in model.card_by_id(board, "irrigazione")["pages"]


async def test_the_step_stops_when_the_user_comes_back(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "compost.md", "# Compost\n\n- Compostiera\n")
    _page(place.root, "galline.md", "# Galline\n\n- Tre ovaiole\n")
    script.place += ["NEW Compost", "NEW Galline"]
    back: list[str] = []

    def active() -> tuple[str, ...]:
        # L'utente torna a scrivere dopo la prima domanda.
        return ("project:orto",) if script.asked else ()

    loop.active_session_keys = active  # type: ignore[method-assign]

    outcome = await dream.run_dream(loop, place)

    assert back == [] and outcome.board.stopped
    assert [c["id"] for c in read_board(place.root)["cards"]] == ["pomodori", "irrigazione"]
    assert len(script.of("place")) == 1


async def test_the_main_chat_has_no_board_to_grow(workspace: Path) -> None:
    from jenny.session.places import main_place

    loop, script = _loop(workspace)

    assert dream.due(loop, main_place(workspace)) is False
    assert script.asked == []


# ── il cassetto in vista ────────────────────────────────────────────────────


def test_show_prints_the_drawer_of_a_card_that_fell_behind(workspace: Path) -> None:
    root = notebook_place(workspace, "orto").root
    _board(root)
    assert "its drawer now" not in show(root)

    _page(root, "pomodori.md", PAGES["pomodori.md"] + "- Datterino giallo: 8 piante in vaso\n")

    text = show(root)
    assert "`pomodori` «Pomodori» — pages: pomodori.md; drawer: out of date" in text
    assert "    its drawer now — brief: 12 San Marzano e 6 Cuore di bue" in text
    assert "    [Stato] 12 San Marzano dal vivaio Bertoli" in text


async def test_a_drawer_rewritten_poorer_is_told_what_it_dropped(workspace: Path) -> None:
    root = notebook_place(workspace, "orto").root
    _board(root)
    tool = BoardTool(workspace=workspace, actions=("show", "write_drawer"))

    with enter_workspace_scope(scope_for_notebook(notebook_place(workspace, "orto"))):
        reply = await tool.execute(
            action="write_drawer", card="pomodori", brief="Pomodori trapiantati.",
            sections=[{"title": "Stato", "text": "I pomodori sono stati trapiantati.",
                       "sources": ["pomodori.md"]}])

    assert "No longer in the drawer, though its pages still say them" in reply
    assert "Bertoli" in reply and "Marzano" in reply


def _commands(workspace: Path) -> Any:
    from jenny.webui.commands import CommandContext

    return CommandContext(get_workspace_root=lambda: workspace,
                          invalidate_session=lambda _key: None, busy_session_keys=lambda: ())


async def test_a_growth_the_user_undid_is_not_done_again(workspace: Path) -> None:
    from jenny.webui.turn_commands import turn_redo, turn_undo

    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "compost.md", "# Compost\n\n- Compostiera in legno da 1 m³\n")
    script.place.append("NEW Compost")
    script.drawer.append(_drawer("Una compostiera.", Stato="Compostiera in legno."))
    outcome = await dream.run_dream(loop, place, manual=True)
    assert model.card_by_id(read_board(place.root), "compost")

    await turn_undo(_commands(workspace), {"turn": outcome.turn})

    board = read_board(place.root)
    assert model.card_by_id(board, "compost") is None
    assert "compost.md" in board["orphansSeen"]
    assert dream.due(loop, place) is False and not script.place

    # «Rimetti»: la bacheca torna com'era dopo la chiusura, scheda compresa.
    await turn_redo(_commands(workspace), {"turn": outcome.turn})
    board = read_board(place.root)
    assert model.card_by_id(board, "compost")["pages"] == ["compost.md"]
    assert "compost.md" not in board["orphansSeen"]


async def test_a_growth_is_undone_from_the_board_after_the_user_looked(workspace: Path) -> None:
    """La casa, aprendo la bacheca, ci timbra «visto» e la riscrive: è da lì
    che l'utente annulla, col turno che la riga di novità porta."""
    from jenny.board.store import mutate_board
    from jenny.webui.turn_commands import turn_redo, turn_undo

    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "compost.md", "# Compost\n\n- Compostiera in legno da 1 m³\n")
    _page(place.root, "peronospora.md", "# Peronospora\n\n- Rame ogni 10 giorni\n")
    script.place += ["NEW Compost", "CARD pomodori"]
    script.drawer += [_drawer("Una compostiera.", Stato="Compostiera in legno."),
                      _drawer("Pomodori e peronospora.", Stato="Rame ogni 10 giorni.")]
    outcome = await dream.run_dream(loop, place, manual=True)

    rows = [r for r in read_board(place.root)["since"] if r.get("turn")]
    assert {r["kind"] for r in rows} == {"card_added", "page_attached"}
    assert {r["turn"] for r in rows} == {outcome.turn}

    mutate_board(place.root, lambda b: b.__setitem__("lastSeen", "2099-01-01T00:00:00+00:00"))
    await turn_undo(_commands(workspace), {"turn": rows[0]["turn"]})

    board = read_board(place.root)
    assert model.card_by_id(board, "compost") is None
    assert model.card_by_id(board, "pomodori")["pages"] == ["pomodori.md"]
    assert board["lastSeen"].startswith("2099")
    assert {"compost.md", "peronospora.md"} <= set(board["orphansSeen"])
    assert not [r for r in board["since"] if r.get("turn")]

    await turn_redo(_commands(workspace), {"turn": outcome.turn})
    assert model.card_by_id(read_board(place.root), "compost")


async def test_a_first_board_is_undone_whole_after_the_user_looked(workspace: Path) -> None:
    """Una bacheca nata da una chiusura e poi timbrata «vista» dalla casa non è
    più il file di quella chiusura: il registro la lascia. Restavano le schede
    senza cassetti; ora si tolgono dalle righe del turno."""
    from jenny.board.store import mutate_board
    from jenny.webui.turn_commands import turn_redo, turn_undo

    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    script.first.append(json.dumps({"cards": [
        {"title": "Pomodori", "pages": ["pomodori.md"]},
        {"title": "Acqua e conti", "pages": ["irrigazione.md", "spese.md"]}]}))
    script.drawer += [_drawer("a", Stato="t"), _drawer("b", Stato="t")]
    outcome = await dream.run_dream(loop, place, manual=True)
    row = read_board(place.root)["since"][-1]
    assert row["kind"] == "board_created" and row["turn"] == outcome.turn
    assert sorted(row["ids"]) == ["acqua-e-conti", "pomodori"]

    mutate_board(place.root, lambda b: b.__setitem__("lastSeen", "2099-01-01T00:00:00+00:00"))
    done = await turn_undo(_commands(workspace), {"turn": outcome.turn})

    board = read_board(place.root)
    assert board["cards"] == [] and not [r for r in board["since"] if r.get("turn")]
    assert read_card_summary(place.root, "pomodori") is None
    assert done["left"] == 0 and done["restored"] + done["removed"] >= 1
    # Annullata, il quaderno resta senza bacheca finché l'utente non la chiede.
    assert dream.due(loop, place) is False

    await turn_redo(_commands(workspace), {"turn": outcome.turn})
    assert [c["id"] for c in read_board(place.root)["cards"]] == ["pomodori", "acqua-e-conti"]
    assert read_card_summary(place.root, "pomodori") is not None


async def test_a_first_board_the_user_undid_is_not_made_again(workspace: Path) -> None:
    from jenny.webui.turn_commands import turn_undo

    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    script.first.append(json.dumps({"cards": [
        {"title": "Orto", "pages": ["pomodori.md", "irrigazione.md", "spese.md"]}]}))
    script.drawer.append(_drawer("Tutto l'orto.", Stato="Pomodori, acqua e conti."))
    outcome = await dream.run_dream(loop, place, manual=True)

    await turn_undo(_commands(workspace), {"turn": outcome.turn})

    assert not (read_board(place.root) or {}).get("cards")
    assert grow.pending(place.root).kind == "" and dream.due(loop, place) is False


async def test_a_section_that_would_be_cut_is_not_written(workspace: Path) -> None:
    place = notebook_place(workspace, "orto")
    _board(place.root)
    tool = BoardTool(workspace=workspace, actions=("show", "write_drawer"))
    before = read_card_summary(place.root, "pomodori")

    with enter_workspace_scope(scope_for_notebook(place)):
        reply = await tool.execute(
            action="write_drawer", card="pomodori", brief="Pomodori.",
            sections=[{"title": "Stato", "text": "Trapiantati il 9 maggio. " * 20,
                       "sources": ["pomodori.md"]}])

    assert "nothing written, it would be cut" in reply and "`Stato` is" in reply
    assert read_card_summary(place.root, "pomodori") == before


async def test_a_drawer_too_long_is_asked_again_shorter(workspace: Path) -> None:
    loop, script = _loop(workspace)
    place = notebook_place(workspace, "orto")
    _board(place.root)
    _page(place.root, "compost.md", "# Compost\n\n- Compostiera da un metro cubo\n")
    script.place.append("NEW Compost")
    script.drawer += [_drawer("Compost.", Stato="La compostiera sta dietro il capanno. " * 12),
                      _drawer("Compost.", Stato="Compostiera da un metro cubo.")]

    await dream.run_dream(loop, place, manual=True)

    asked = script.of("drawer")
    assert len(asked) == 2 and "YOUR LAST ANSWER WAS TOO LONG" in asked[1]
    assert read_card_summary(place.root, "compost")["sections"][0]["text"] == (
        "Compostiera da un metro cubo.")


def test_the_close_tells_dream_to_keep_what_the_drawer_still_says(workspace: Path) -> None:
    from jenny.agent.dream import Material, build_prompt

    place = notebook_place(workspace, "orto")
    _board(place.root)

    prompt = build_prompt(Material(place=place, said=(("user", SAID),)))

    assert "prints its drawer as it is now" in prompt
    assert "keep each sentence of the drawer word for word" in prompt


def test_the_three_questions_are_in_english_and_carry_their_limits() -> None:
    place = render_template("agent/board_place.md", strip=True, icons="leaf, tree")
    first = render_template("agent/board_first.md", strip=True, max_cards=12, icons="leaf")
    drawer = render_template("agent/board_drawer.md", strip=True, skeleton=["Stato"],
                             has_drawer=True, section_chars=320, brief_chars=240)
    free = render_template("agent/board_drawer.md", strip=True, skeleton=[],
                           has_drawer=False, section_chars=320, brief_chars=240)

    assert "Prefer a card that is already there" in place and "ICONS: leaf, tree" in place
    assert "at most 12" in first
    assert "SECTIONS ALLOWED" in drawer and "DRAWER NOW was true" in drawer
    assert "DRAWER NOW" not in free and "a short title of your own" in free
