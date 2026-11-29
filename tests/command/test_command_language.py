"""I comandi slash rispondono nella lingua dell'utente.

Fino all'11/10/2026 ogni risposta dei comandi era inglese fisso, anche su una
WebUI in italiano: le frasi stanno ora in ``runtime/user_text.py``. La suite
fissa l'inglese (``tests/conftest.py``), quindi qui si passa all'italiano a mano.
"""

from __future__ import annotations

import time

import pytest

from jenny.agent.dream import Outcome, describe
from jenny.command.builtin import build_help_text
from jenny.command.scope import refusal_for_line
from jenny.command.specs import BUILTIN_COMMAND_SPECS
from jenny.runtime import user_text
from jenny.runtime.user_text import say
from jenny.utils.helpers import build_status_content


@pytest.fixture()
def italian(monkeypatch):
    monkeypatch.setattr(user_text, "current_language", lambda: "it")


def test_the_english_help_line_is_the_spec_description_word_for_word() -> None:
    """La tendina mostra ``description`` come ripiego e ``/help`` la chiave."""
    for spec in BUILTIN_COMMAND_SPECS:
        assert say(spec.help_key, "en") == spec.description, spec.command
        if spec.scope_note:
            assert say(spec.scope_note_key, "en") == spec.scope_note, spec.command


def test_every_command_has_an_italian_help_line() -> None:
    for spec in BUILTIN_COMMAND_SPECS:
        assert say(spec.help_key, "it") != spec.description, spec.command


def test_help_speaks_italian(italian) -> None:
    text = build_help_text("unified:default")
    assert text.startswith("✿ comandi di jenny:")
    assert say("cmd.help.dream", "it") in text


def test_a_scope_refusal_speaks_italian(italian) -> None:
    text = refusal_for_line("/tidy", "unified:default")
    assert text is not None
    assert "quaderno" in text
    assert "notebook" not in text


def test_status_speaks_italian(italian) -> None:
    text = build_status_content(
        version="1.0.0", model="m", start_time=time.time(),
        last_usage={"prompt_tokens": 100, "completion_tokens": 10, "cached_tokens": 50},
        context_window_tokens=131072, session_msg_count=4, context_tokens_estimate=2000,
    )
    assert "Modello: m" in text
    assert "(50% dalla cache)" in text
    assert "Session:" not in text


_DREAM_OUTCOMES = [
    Outcome("nothing"),
    Outcome("done"),
    Outcome("done", pages=("Ginkgo",), notes=1),
    Outcome("done", pages=("Ginkgo", "Fico"), notes=3, lost={"Ginkgo": ("12 litri",)}),
    Outcome("held", "a plan holds this notebook"),
    Outcome("yielded", pages=("Ginkgo",)),
    Outcome("failed", "provider down"),
]


@pytest.mark.parametrize("outcome", _DREAM_OUTCOMES)
def test_every_dream_outcome_speaks_italian(italian, outcome) -> None:
    text = describe(outcome)
    assert any(word in text for word in ("ordine", "quieto", "pagin", "not")), text
    for english in ("pages", "page updated", "kept", "order", "Nothing", "Not now", "stopped",
                    "could not"):
        assert english not in text, (outcome, text)
