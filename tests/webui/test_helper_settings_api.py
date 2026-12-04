"""La rotta delle scelte per gli aiutanti: cosa scrive, cosa rifiuta, cosa rimanda."""

from __future__ import annotations

import pytest

from jenny.agent.agent_types import AGENT_TYPES
from jenny.config.loader import load_config
from jenny.webui.helper_settings import update_helper_settings
from jenny.webui.settings_api import WebUISettingsError, settings_payload


def _helpers(config_path):
    return load_config(config_path).agents.defaults.helpers


def _row(payload: dict, name: str) -> dict:
    return next(t for t in payload["agent"]["helpers"]["types"] if t["name"] == name)


async def test_a_fresh_config_has_no_choices_and_lists_every_trade(config_path) -> None:
    helpers = settings_payload()["agent"]["helpers"]
    assert helpers["all"] == {
        "model": None, "reasoning_effort": None,
        "context_window_tokens": None, "max_iterations": None,
    }
    assert [t["name"] for t in helpers["types"]] == list(AGENT_TYPES)
    researcher = next(t for t in helpers["types"] if t["name"] == "researcher")
    assert researcher["cap"] == 60
    assert researcher["default_iterations"] == 25


async def test_a_choice_for_everyone_is_written_and_shows_on_every_trade(config_path) -> None:
    payload = await update_helper_settings({"context_window_tokens": ["65536"]})

    assert _helpers(config_path).context_window_tokens == 65536
    assert payload["agent"]["helpers"]["all"]["context_window_tokens"] == 65536
    coder = _row(payload, "coder")
    assert coder["chosen"]["context_window_tokens"] is None
    assert coder["effective"]["context_window_tokens"] == 65536


async def test_a_choice_for_one_trade_touches_only_that_trade(config_path) -> None:
    payload = await update_helper_settings({
        "type": ["researcher"], "model": ["tiny"], "reasoningEffort": ["low"],
        "maxIterations": ["40"],
    })

    chosen = _helpers(config_path).types["researcher"]
    assert (chosen.model, chosen.reasoning_effort, chosen.max_iterations) == ("tiny", "low", 40)
    assert _row(payload, "researcher")["effective"]["model"] == "tiny"
    assert _row(payload, "coder")["effective"]["model"] is None


async def test_emptying_a_choice_brings_the_trade_back_to_everyone(config_path) -> None:
    await update_helper_settings({"model": ["small"]})
    await update_helper_settings({"type": ["coder"], "model": ["big"]})
    assert _helpers(config_path).types["coder"].model == "big"

    payload = await update_helper_settings({"type": ["coder"], "model": [""]})
    # La scelta è tolta davvero dal file, non solo dalla risposta.
    assert _helpers(config_path).types["coder"].model is None
    assert _row(payload, "coder")["effective"]["model"] == "small"


async def test_a_field_that_is_not_sent_is_left_alone(config_path) -> None:
    await update_helper_settings({"model": ["small"], "max_iterations": ["50"]})
    await update_helper_settings({"max_iterations": [""]})

    helpers = _helpers(config_path)
    assert helpers.model == "small"
    assert helpers.max_iterations is None


@pytest.mark.parametrize(("query", "message"), [
    ({"type": ["astrologer"], "model": ["x"]}, "unknown helper type"),
    ({"context_window_tokens": ["70000"]}, "context_window_tokens must be"),
    ({"max_iterations": ["0"]}, "at least 1"),
    ({"max_iterations": ["many"]}, "must be an integer"),
    ({"type": ["researcher"], "max_iterations": ["61"]}, "at most 60"),
    ({"type": ["coder"], "reasoning_effort": ["huge"]}, "reasoning_effort must be one of"),
    # Il ragionamento di tutti ha già la sua rotta.
    ({"reasoning_effort": ["low"]}, "needs a helper type"),
])
async def test_what_the_route_refuses(config_path, query, message) -> None:
    with pytest.raises(WebUISettingsError, match=message):
        await update_helper_settings(query)
    assert _helpers(config_path).types == {}
