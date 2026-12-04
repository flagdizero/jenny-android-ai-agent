"""Le scelte dell'utente per gli aiutanti: chi vince, e cosa arriva alla corsa.

Prima di queste scelte un aiutante girava sempre col modello di Jenny, senza una
finestra di contesto (la cronologia non veniva mai tagliata: cresceva fino al
rifiuto del provider) e con i passi stretti da ``max_tool_iterations``, che è il
tetto di Jenny. Qui si fissa che chi non sceglie niente resta esattamente lì.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from jenny.agent.agent_types import AGENT_TYPES, HelperChoices, helper_choices
from jenny.agent.runner import AgentRunResult
from jenny.agent.subagent import SubagentManager
from jenny.bus.queue import MessageBus
from jenny.config.schema import Config, HelperChoicesConfig, HelpersConfig
from jenny.providers.base import LLMProvider

RESEARCHER = AGENT_TYPES["researcher"]
CODER = AGENT_TYPES["coder"]
OPERATOR = AGENT_TYPES["operator"]


def _manager(tmp_path: Path, helpers: HelpersConfig | None = None, **kw) -> SubagentManager:
    provider = MagicMock(spec=LLMProvider)
    provider.get_default_model.return_value = "jenny-model"
    return SubagentManager(
        provider=provider, workspace=tmp_path, bus=MessageBus(), model="jenny-model",
        max_tool_result_chars=16_000,
        helper_settings_provider=(lambda: helpers) if helpers is not None else None,
        **kw,
    )


# -- chi vince -------------------------------------------------------------------


def test_no_choice_is_no_choice() -> None:
    assert helper_choices(RESEARCHER, None) == HelperChoices()
    assert helper_choices(RESEARCHER, HelpersConfig()) == HelperChoices()


def test_the_trade_beats_everyone_and_everyone_beats_nothing() -> None:
    helpers = HelpersConfig(
        model="small", context_window_tokens=65_536, max_iterations=50,
        types={"researcher": HelperChoicesConfig(model="tiny", reasoning_effort="low")},
    )
    researcher = helper_choices(RESEARCHER, helpers)
    assert researcher.model == "tiny"
    assert researcher.reasoning_effort == "low"
    # Quel che il mestiere non ha scelto viene da «per tutti».
    assert researcher.context_window_tokens == 65_536
    assert researcher.max_iterations == 50

    coder = helper_choices(CODER, helpers)
    assert coder.model == "small"
    # Il ragionamento non ha un «per tutti» qui: resta quello del provider.
    assert coder.reasoning_effort is None


def test_camel_case_from_the_file_is_read() -> None:
    config = Config.model_validate({"agents": {"defaults": {"helpers": {
        "contextWindowTokens": 131072,
        "types": {"coder": {"maxIterations": 80, "reasoningEffort": "high"}},
    }}}})
    choices = helper_choices(CODER, config.agents.defaults.helpers)
    assert choices.context_window_tokens == 131072
    assert choices.max_iterations == 80
    assert choices.reasoning_effort == "high"


def test_a_trade_this_build_does_not_know_loads_and_does_nothing() -> None:
    """Un nome scritto da una build più nuova non deve impedire di caricare il file."""
    config = Config.model_validate({"agents": {"defaults": {"helpers": {
        "types": {"astrologer": {"model": "stars"}},
    }}}})
    assert helper_choices(RESEARCHER, config.agents.defaults.helpers) == HelperChoices()


# -- i passi ---------------------------------------------------------------------


def test_without_a_choice_the_steps_are_the_ones_of_before(tmp_path: Path) -> None:
    mgr = _manager(tmp_path, HelpersConfig(), max_iterations=25)
    # Il tetto di Jenny stringe ancora gli aiutanti di chi non ha scelto.
    assert mgr._type_max_iterations(CODER) == 25
    assert mgr._run_max_iterations(RESEARCHER, None) == 25


def test_a_choice_replaces_jennys_cap_but_never_the_trades(tmp_path: Path) -> None:
    helpers = HelpersConfig(max_iterations=90)
    mgr = _manager(tmp_path, helpers, max_iterations=25)
    # Jenny a 25 non stringe più: gli aiutanti hanno il loro numero.
    assert mgr._run_max_iterations(CODER, None) == 90
    assert mgr._run_max_iterations(OPERATOR, None) == 90
    # Ma il tetto scritto nel tipo resta la cintura.
    assert mgr._run_max_iterations(RESEARCHER, None) == RESEARCHER.max_iterations == 60


def test_the_trades_choice_is_the_budget_when_nobody_asks(tmp_path: Path) -> None:
    helpers = HelpersConfig(types={"researcher": HelperChoicesConfig(max_iterations=40)})
    mgr = _manager(tmp_path, helpers)
    # Non 25, il default del tipo: l'utente ha detto 40.
    assert mgr._run_max_iterations(RESEARCHER, None) == 40
    # Chi lancia può chiederne meno, mai di più.
    assert mgr._run_max_iterations(RESEARCHER, 10) == 10
    assert mgr._run_max_iterations(RESEARCHER, 500) == 40


def test_unreadable_settings_fall_back_to_no_choice(tmp_path: Path) -> None:
    def broken() -> HelpersConfig:
        raise OSError("config.json unreadable")

    mgr = _manager(tmp_path)
    mgr._helper_settings_provider = broken
    assert mgr._helper_choices(RESEARCHER) == HelperChoices()


# -- cosa arriva alla corsa --------------------------------------------------------


async def _run_once(mgr: SubagentManager, agent_type: str):
    mgr._announce_result = AsyncMock()
    mgr.runner.run = AsyncMock(return_value=AgentRunResult(
        final_content="done", messages=[], stop_reason="completed",
    ))
    await mgr.spawn("do task", label="label", agent_type=agent_type)
    await asyncio.gather(*list(mgr._running_tasks.values()), return_exceptions=True)
    return mgr.runner.run.call_args.args[0]


async def test_a_run_without_choices_is_the_run_of_before(tmp_path: Path) -> None:
    spec = await _run_once(_manager(tmp_path, HelpersConfig()), "researcher")
    assert spec.model == "jenny-model"
    assert spec.reasoning_effort is None
    # Nessuna finestra: è il comportamento di sempre, e resta finché non si sceglie.
    assert spec.context_window_tokens is None
    assert spec.max_iterations == RESEARCHER.default_iterations


async def test_the_choices_reach_the_run(tmp_path: Path) -> None:
    helpers = HelpersConfig(
        context_window_tokens=65_536,
        types={"researcher": HelperChoicesConfig(
            model="tiny", reasoning_effort="low", max_iterations=40)},
    )
    spec = await _run_once(_manager(tmp_path, helpers), "researcher")
    assert spec.model == "tiny"
    assert spec.reasoning_effort == "low"
    assert spec.context_window_tokens == 65_536
    assert spec.max_iterations == 40


async def test_a_choice_made_later_reaches_the_next_helper(tmp_path: Path) -> None:
    """Le scelte si rileggono a ogni lavoro: niente riavvio."""
    helpers = HelpersConfig()
    mgr = _manager(tmp_path, helpers)
    first = await _run_once(mgr, "coder")
    assert first.model == "jenny-model"

    helpers.model = "small"
    second = await _run_once(mgr, "coder")
    assert second.model == "small"
