"""Chi ha aperto il turno, e con quali parole (``agent/turn_origin.py``)."""

from __future__ import annotations

import pytest

from jenny.agent.tools.context import (
    TurnFacts,
    bind_turn_facts,
    current_turn_facts,
    reset_turn_facts,
)
from jenny.agent.turn_origin import exchange_before, opened_by_user, turn_facts_for
from jenny.cron.session_turns import CRON_TRIGGER_META
from jenny.plan.meta import PLAN_ID_META
from jenny.session.history_meta import INJECTED_EVENT_META, SUBAGENT_RESULT_EVENT


def _opened(**over) -> bool:
    args = {
        "user_text": "ho rinvasato il ficus",
        "channel": "websocket",
        "session_key": "unified:default",
        "metadata": {},
    }
    args.update(over)
    return opened_by_user(**args)


def test_a_message_in_the_personal_chat_or_in_a_notebook_is_the_users_turn() -> None:
    assert _opened()
    assert _opened(session_key="project:piante")
    assert _opened(channel="telegram")


@pytest.mark.parametrize(
    "over",
    [
        {"user_text": None},
        {"channel": "system"},
        {"ephemeral": True},
        {"session_key": "cron:annaffia"},
        {"session_key": "dream:personal:1"},
        {"session_key": "subagent:abc"},
        {"session_key": "peer:x"},
        {"session_key": ""},
        {"metadata": {CRON_TRIGGER_META: {"job_id": "x"}}},
        {"metadata": {INJECTED_EVENT_META: SUBAGENT_RESULT_EVENT}},
        {"metadata": {PLAN_ID_META: "p1"}},
        {"peer_act": {"qid": "q"}},
    ],
)
def test_what_the_system_opens_is_not_the_users_turn(over: dict) -> None:
    """Un promemoria nella chat di un quaderno, il passo di un piano, un rientro:
    stanno nella conversazione dell'utente, ma non li ha scritti lui."""
    assert not _opened(**over)


def test_the_facts_of_a_user_turn_carry_his_words() -> None:
    facts = turn_facts_for(
        user_text="scrivilo in piante", channel="websocket",
        session_key="unified:default", metadata={},
    )

    assert facts.by_user
    assert facts.said() == "scrivilo in piante"


def test_the_facts_of_a_system_turn_carry_no_words() -> None:
    facts = turn_facts_for(
        user_text="annaffia il ficus", channel="websocket",
        session_key="project:piante", metadata={CRON_TRIGGER_META: {"job_id": "x"}},
    )

    assert not facts.by_user
    assert facts.said() == ""


def test_words_typed_while_the_turn_runs_are_added_only_to_a_user_turn() -> None:
    mine = TurnFacts(origin="user", user_texts=["uno"])
    mine.add_user_text("due")
    theirs = TurnFacts()
    theirs.add_user_text("due")

    assert mine.said() == "uno\ndue"
    assert theirs.said() == ""


def test_the_exchange_before_is_the_last_question_and_its_answer() -> None:
    """«Sì, mettilo lì»: il quaderno l'ha nominato la proposta di Jenny."""
    history = [
        {"role": "user", "content": "vecchio"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "ho rinvasato il ficus"},
        {"role": "assistant", "content": "Lo metto nel quaderno piante?"},
        {"role": "user", "content": "sì, mettilo lì"},
    ]

    before = exchange_before(history, "sì, mettilo lì")

    assert before == ("ho rinvasato il ficus", "Lo metto nel quaderno piante?")


def test_the_exchange_before_skips_rows_the_user_did_not_write() -> None:
    history = [
        {"role": "user", "content": "cerca i concimi"},
        {"role": "user", "content": "[risultato dell'aiutante]",
         INJECTED_EVENT_META: SUBAGENT_RESULT_EVENT},
        {"role": "assistant", "content": [{"type": "text", "text": "Trovati tre."}]},
    ]

    assert exchange_before(history, "grazie") == ("cerca i concimi", "Trovati tre.")


def test_the_exchange_before_of_an_empty_history_is_empty() -> None:
    assert exchange_before([], "ciao") == ()
    assert exchange_before(None, "ciao") == ()


def test_the_exchange_feeds_the_name_gate_the_turn_alone_feeds_said() -> None:
    facts = turn_facts_for(
        user_text="sì, mettilo lì", channel="websocket", session_key="unified:default",
        metadata={},
        history=[
            {"role": "user", "content": "ho rinvasato il ficus"},
            {"role": "assistant", "content": "Lo metto nel quaderno piante?"},
        ],
    )

    assert "piante" in facts.exchange()
    assert "piante" not in facts.said()


def test_outside_a_turn_the_facts_are_the_cautious_ones() -> None:
    assert not current_turn_facts().by_user

    token = bind_turn_facts(TurnFacts(origin="user", user_texts=["ciao"]))
    try:
        assert current_turn_facts().by_user
    finally:
        reset_turn_facts(token)
    assert not current_turn_facts().by_user


def test_a_users_turn_keeps_the_two_voices_of_the_exchange_apart() -> None:
    history = [
        {"role": "user", "content": "cerca i concimi"},
        {"role": "assistant", "content": "Trovati tre, su shop.example."},
    ]
    facts = turn_facts_for(user_text="ok", channel="websocket", session_key="unified:default",
                           metadata={}, history=history)
    assert facts.session == "unified:default"
    assert (facts.said_before, facts.replied_before) == (
        "cerca i concimi", "Trovati tre, su shop.example.")
    assert facts.own_words() == "cerca i concimi\nok"  # senza la risposta di Jenny
