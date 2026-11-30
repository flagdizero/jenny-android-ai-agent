"""Il tetto di chiamate al modello di un turno: ``MAX_ITERATIONS_META`` lo abbassa, mai lo alza."""

from __future__ import annotations

import pytest

from jenny.agent.dream import MAX_ITERATIONS as DREAM_MAX
from jenny.agent.turn_types import MAX_ITERATIONS_META, turn_max_iterations
from jenny.peers.questions import ANSWER_MAX_ITERATIONS


def test_a_lower_cap_wins() -> None:
    assert turn_max_iterations({MAX_ITERATIONS_META: 25}, 200) == 25


@pytest.mark.parametrize("cap", [None, 0, -3, 500, 200, True, "25", 2.5])
def test_anything_else_keeps_the_default(cap) -> None:
    assert turn_max_iterations({MAX_ITERATIONS_META: cap}, 200) == 200


def test_no_metadata_keeps_the_default() -> None:
    assert turn_max_iterations(None, 200) == 200
    assert turn_max_iterations({}, 200) == 200


def test_dream_and_peer_answers_ask_for_less_than_the_chat() -> None:
    from jenny.config.schema import AgentDefaults

    chat = AgentDefaults().max_tool_iterations
    assert turn_max_iterations({MAX_ITERATIONS_META: DREAM_MAX}, chat) == DREAM_MAX < chat
    assert (turn_max_iterations({MAX_ITERATIONS_META: ANSWER_MAX_ITERATIONS}, chat)
            == ANSWER_MAX_ITERATIONS < chat)
