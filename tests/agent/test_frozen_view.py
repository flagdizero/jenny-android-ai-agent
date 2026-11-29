"""Un pezzo di prompt che resta fermo per una conversazione (``agent/frozen_view.py``)."""

from __future__ import annotations

from datetime import datetime, timedelta

from jenny.agent.frozen_view import FROZEN_VIEWS_KEY, REFREEZE_AFTER_IDLE, frozen, thaw

T0 = datetime(2026, 11, 27, 10, 0)


def test_the_first_turn_freezes_what_it_reads() -> None:
    holder: dict = {}

    assert frozen(holder, "user", "- Vive a Torino", now=T0) == "- Vive a Torino"
    assert holder[FROZEN_VIEWS_KEY]["user"]["text"] == "- Vive a Torino"


def test_a_change_during_the_conversation_does_not_move_the_prompt() -> None:
    """Una nota su di te presa in questo turno cambierebbe il prefisso in cache
    della conversazione che l'ha presa."""
    holder: dict = {}
    frozen(holder, "user", "- Vive a Torino", now=T0)

    later = frozen(holder, "user", "- Vive a Torino\n- Allergico al polline",
                   now=T0 + timedelta(minutes=5))

    assert later == "- Vive a Torino"


def test_after_a_long_pause_it_is_read_again() -> None:
    holder: dict = {}
    frozen(holder, "user", "vecchio", now=T0)

    again = frozen(holder, "user", "nuovo", now=T0 + REFREEZE_AFTER_IDLE + timedelta(minutes=1))

    assert again == "nuovo"


def test_the_pause_is_measured_from_the_last_turn_not_from_the_freeze() -> None:
    holder: dict = {}
    frozen(holder, "user", "vecchio", now=T0)
    frozen(holder, "user", "x", now=T0 + timedelta(minutes=50))

    still = frozen(holder, "user", "nuovo", now=T0 + timedelta(minutes=100))

    assert still == "vecchio"


def test_views_are_frozen_one_by_one() -> None:
    holder: dict = {}
    frozen(holder, "user", "u1", now=T0)
    frozen(holder, "local", "l1", now=T0)

    assert frozen(holder, "local", "l2", now=T0) == "l1"
    assert frozen(holder, "user", "u2", now=T0) == "u1"


def test_without_a_conversation_nothing_is_kept() -> None:
    assert frozen(None, "user", "adesso", now=T0) == "adesso"


def test_thawing_makes_the_next_turn_read_from_disk() -> None:
    holder: dict = {}
    frozen(holder, "user", "u1", now=T0)
    frozen(holder, "local", "l1", now=T0)

    thaw(holder, "local")

    assert frozen(holder, "local", "l2", now=T0) == "l2"
    assert frozen(holder, "user", "u2", now=T0) == "u1"
    thaw(holder)
    assert FROZEN_VIEWS_KEY not in holder


def test_a_broken_state_is_read_again_instead_of_failing() -> None:
    holder: dict = {FROZEN_VIEWS_KEY: {"user": "non un dizionario"}}

    assert frozen(holder, "user", "adesso", now=T0) == "adesso"
