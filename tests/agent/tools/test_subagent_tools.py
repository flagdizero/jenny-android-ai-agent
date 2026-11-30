"""Tests for subagent tool registration and wiring."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from jenny.config.schema import AgentDefaults

_MAX_TOOL_RESULT_CHARS = AgentDefaults().max_tool_result_chars


def _spec(task: str = "do task", label: str = "label", **kw):
    from jenny.agent.subagent import SubagentSpec

    defaults = dict(origin_channel="test", origin_chat_id="c1")
    defaults.update(kw)
    return SubagentSpec(task=task, label=label, **defaults)


@pytest.mark.asyncio
async def test_subagent_exec_tool_receives_allowed_env_keys(tmp_path):
    """allowed_modules from PythonExecConfig must be forwarded to the subagent's PythonExecTool."""
    from jenny.agent.subagent import SubagentManager, SubagentStatus
    from jenny.agent.tools.python_exec import PythonExecConfig
    from jenny.bus.queue import MessageBus
    from jenny.config.schema import ToolsConfig

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"
    mgr = SubagentManager(
        provider=provider,
        workspace=tmp_path,
        bus=bus,
        max_tool_result_chars=_MAX_TOOL_RESULT_CHARS,
        tools_config=ToolsConfig(python_exec=PythonExecConfig(allowed_modules=["os", "json", "math"])),
    )
    mgr._announce_result = AsyncMock()

    async def fake_run(spec):
        exec_tool = spec.tools.get("python_exec")
        assert exec_tool is not None
        assert exec_tool.namespace.allowed_modules == {"os", "json", "math"}
        return SimpleNamespace(
            stop_reason="done",
            final_content="done",
            error=None,
            tool_events=[],
        )

    mgr.runner.run = AsyncMock(side_effect=fake_run)

    status = SubagentStatus(
        task_id="sub-1", label="label", task_description="do task", started_at=time.monotonic()
    )
    await mgr._run_subagent("sub-1", _spec(), status)

    mgr.runner.run.assert_awaited_once()


@pytest.mark.asyncio
async def test_subagent_uses_configured_max_iterations(tmp_path):
    """Subagents should honor the configured tool-iteration limit."""
    from jenny.agent.subagent import SubagentManager, SubagentStatus
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"
    mgr = SubagentManager(
        provider=provider,
        workspace=tmp_path,
        bus=bus,
        max_tool_result_chars=_MAX_TOOL_RESULT_CHARS,
        max_iterations=37,
    )
    mgr._announce_result = AsyncMock()

    async def fake_run(spec):
        assert spec.max_iterations == 37
        return SimpleNamespace(
            stop_reason="done",
            final_content="done",
            error=None,
            tool_events=[],
        )

    mgr.runner.run = AsyncMock(side_effect=fake_run)

    status = SubagentStatus(
        task_id="sub-1", label="label", task_description="do task", started_at=time.monotonic()
    )
    await mgr._run_subagent("sub-1", _spec(), status)

    mgr.runner.run.assert_awaited_once()


@pytest.mark.asyncio
async def test_spawn_forwards_temperature_to_run_spec(tmp_path):
    """A temperature passed to spawn() should reach the AgentRunSpec."""
    from jenny.agent.subagent import SubagentManager
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"
    mgr = SubagentManager(
        provider=provider,
        workspace=tmp_path,
        bus=bus,
        max_tool_result_chars=_MAX_TOOL_RESULT_CHARS,
    )
    mgr._announce_result = AsyncMock()

    seen = {}

    async def fake_run(spec):
        seen["temperature"] = spec.temperature
        return SimpleNamespace(
            stop_reason="done", final_content="done", error=None, tool_events=[],
        )

    mgr.runner.run = AsyncMock(side_effect=fake_run)

    await mgr.spawn(task="do task", temperature=0.9)
    await asyncio.gather(*mgr._running_tasks.values(), return_exceptions=True)

    assert seen["temperature"] == 0.9


@pytest.mark.asyncio
async def test_spawn_tool_rejects_when_at_concurrency_limit(tmp_path):
    """SpawnTool should return an error string when the concurrency limit is reached."""
    from jenny.agent.subagent import SubagentManager
    from jenny.agent.tools.spawn import SpawnTool
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"
    mgr = SubagentManager(
        provider=provider,
        workspace=tmp_path,
        bus=bus,
        max_tool_result_chars=_MAX_TOOL_RESULT_CHARS,
        # Il limite di default è 5: qui serve un pool a slot singolo per
        # esercitare il rifiuto formattato dal tool layer.
        max_concurrent_subagents=1,
    )
    mgr._announce_result = AsyncMock()

    # Block the first subagent so it stays "running"
    release = asyncio.Event()

    async def fake_run(spec):
        await release.wait()
        return SimpleNamespace(
            stop_reason="done",
            final_content="done",
            error=None,
            tool_events=[],
        )

    mgr.runner.run = AsyncMock(side_effect=fake_run)

    from jenny.agent.tools.context import RequestContext

    tool = SpawnTool(mgr)
    tool.set_context(RequestContext(channel="test", chat_id="c1", session_key="test:c1"))

    # First spawn succeeds
    result = await tool.execute(task="first task")
    assert "started" in result

    # Second spawn should be rejected (limit is 1 for this manager)
    result = await tool.execute(task="second task")
    assert "Cannot spawn subagent" in result
    assert "concurrency limit reached" in result

    # Release the first subagent
    release.set()
    # Allow cleanup
    await asyncio.gather(*mgr._running_tasks.values(), return_exceptions=True)


def test_subagent_default_max_concurrent_matches_agent_defaults(tmp_path):
    """Direct SubagentManager construction should use the agent default concurrency limit."""
    from jenny.agent.subagent import SubagentManager
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"

    mgr = SubagentManager(
        provider=provider,
        workspace=tmp_path,
        bus=bus,
        max_tool_result_chars=_MAX_TOOL_RESULT_CHARS,
    )

    assert mgr.max_concurrent_subagents == AgentDefaults().max_concurrent_subagents


def test_subagent_default_max_iterations_matches_agent_defaults(tmp_path):
    """Direct SubagentManager construction should use the agent default limit."""
    from jenny.agent.subagent import SubagentManager
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"

    mgr = SubagentManager(
        provider=provider,
        workspace=tmp_path,
        bus=bus,
        max_tool_result_chars=_MAX_TOOL_RESULT_CHARS,
    )

    assert mgr.max_iterations == AgentDefaults().max_tool_iterations


def test_agent_loop_passes_max_iterations_to_subagents(tmp_path):
    """AgentLoop's configured limit should be shared with spawned subagents."""
    from jenny.agent.loop import AgentLoop
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"

    loop = AgentLoop(
        bus=bus,
        provider=provider,
        workspace=tmp_path,
        model="test-model",
        max_iterations=42,
    )

    assert loop.subagents.max_iterations == 42


@pytest.mark.asyncio
async def test_agent_loop_syncs_updated_max_iterations_before_run(tmp_path):
    """Runtime max_iterations changes should be reflected before tool execution."""
    from jenny.agent.loop import AgentLoop
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"

    loop = AgentLoop(
        bus=bus,
        provider=provider,
        workspace=tmp_path,
        model="test-model",
        max_iterations=42,
    )
    loop.tools.get_definitions = MagicMock(return_value=[])

    async def fake_run(spec):
        assert spec.max_iterations == 55
        assert loop.subagents.max_iterations == 55
        return SimpleNamespace(
            stop_reason="done",
            final_content="done",
            error=None,
            tool_events=[],
            messages=[],
            usage={},
            had_injections=False,
            tools_used=[],
            images_stripped=False,
        )

    loop.runner.run = AsyncMock(side_effect=fake_run)
    loop.max_iterations = 55

    await loop._run_agent_loop([])

    loop.runner.run.assert_awaited_once()


@pytest.mark.asyncio
async def test_drain_pending_never_blocks_while_subagents_running(tmp_path):
    """_drain_pending returns at once even while a sub-agent spawned in this turn runs.

    Fino al 02/10/2026 qui il turno restava fermo fino a 300 secondi: il risultato
    di un subagent che arriva a turno chiuso apre ora un turno suo.
    """
    from jenny.agent.loop import AgentLoop
    from jenny.bus.events import InboundMessage
    from jenny.bus.queue import MessageBus
    from jenny.session.manager import Session

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"

    loop = AgentLoop(bus=bus, provider=provider, workspace=tmp_path, model="test-model")

    pending_queue: asyncio.Queue[InboundMessage] = asyncio.Queue()
    session = Session(key="test:drain-block")
    injection_callback = None

    async def _hang_forever():
        await asyncio.Event().wait()

    hang_task = asyncio.create_task(_hang_forever())

    async def fake_runner_run(spec):
        nonlocal injection_callback
        injection_callback = spec.injection_callback
        # Il subagent nasce dentro il turno e resta vivo.
        loop.subagents._session_tasks.setdefault(session.key, set()).add("sub-drain-1")
        loop.subagents._running_tasks["sub-drain-1"] = hang_task
        return SimpleNamespace(
            stop_reason="done",
            final_content="done",
            error=None,
            tool_events=[],
            messages=[],
            usage={},
            had_injections=False,
            tools_used=[],
            images_stripped=False,
        )

    loop.runner.run = AsyncMock(side_effect=fake_runner_run)

    try:
        await loop._run_agent_loop(
            [{"role": "user", "content": "test"}],
            session=session,
            channel="test",
            chat_id="c1",
            pending_queue=pending_queue,
        )
        assert injection_callback is not None

        assert await asyncio.wait_for(injection_callback(), timeout=1.0) == []

        # Quello che e' gia' in coda entra ancora, come prima.
        await pending_queue.put(InboundMessage(
            sender_id="subagent",
            channel="test",
            chat_id="c1",
            content="Sub-agent result",
            media=None,
            metadata={},
        ))
        results = await asyncio.wait_for(injection_callback(), timeout=1.0)
        assert len(results) == 1
        assert results[0]["role"] == "user"
        assert "Sub-agent result" in str(results[0]["content"])
    finally:
        hang_task.cancel()
        await asyncio.gather(hang_task, return_exceptions=True)


@pytest.mark.asyncio
async def test_drain_pending_no_block_when_no_subagents(tmp_path):
    """_drain_pending should not block when no sub-agents are running."""
    from jenny.agent.loop import AgentLoop
    from jenny.bus.queue import MessageBus

    bus = MessageBus()
    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"

    loop = AgentLoop(bus=bus, provider=provider, workspace=tmp_path, model="test-model")

    pending_queue: asyncio.Queue = asyncio.Queue()
    injection_callback = None

    async def fake_runner_run(spec):
        nonlocal injection_callback
        injection_callback = spec.injection_callback
        return SimpleNamespace(
            stop_reason="done",
            final_content="done",
            error=None,
            tool_events=[],
            messages=[],
            usage={},
            had_injections=False,
            tools_used=[],
            images_stripped=False,
        )

    loop.runner.run = AsyncMock(side_effect=fake_runner_run)

    await loop._run_agent_loop(
        [{"role": "user", "content": "test"}],
        session=None,
        channel="test",
        chat_id="c1",
        pending_queue=pending_queue,
    )

    assert injection_callback is not None

    # With no sub-agents and empty queue, should return immediately
    results = await asyncio.wait_for(injection_callback(), timeout=1.0)
    assert results == []


async def test_an_app_builder_is_spawned_only_for_a_user_conversation() -> None:
    """Un costruttore lanciato da un cron non potrebbe scrivere: lo si dice
    subito, invece di spendere un giro intero."""
    from jenny.agent.tools.context import RequestContext
    from jenny.agent.tools.spawn import SpawnTool

    mgr = MagicMock()
    mgr.spawn = AsyncMock(return_value="started")
    tool = SpawnTool(mgr)
    tool.set_context(RequestContext(channel="internal", chat_id="j", session_key="cron:job"))
    out = await tool.execute(task="fai un'app", agent_type="app-builder")
    assert out.startswith("Cannot spawn an app-builder here") and not mgr.spawn.await_count
    tool.set_context(RequestContext(channel="websocket", chat_id="project:soldi",
                                    session_key="project:soldi"))
    assert await tool.execute(task="fai un'app", agent_type="app-builder") == "started"


async def test_any_helper_type_can_be_launched_from_any_place() -> None:
    """Fino al 26/11/2026 il tipo decideva il posto: l'editore solo nella chat di
    un quaderno, il ``writer`` solo fuori. Stesse capacità ovunque."""
    from jenny.agent.tools.context import RequestContext
    from jenny.agent.tools.spawn import SpawnTool

    mgr = MagicMock()
    mgr.spawn = AsyncMock(return_value="started")
    tool = SpawnTool(mgr)
    tool.set_context(RequestContext(channel="websocket", chat_id="project:piante",
                                    session_key="project:piante"))
    assert await tool.execute(task="scrivi la pagina", agent_type="writer") == "started"
    assert await tool.execute(task="dividi la scheda", agent_type="notebook-editor") == "started"
    tool.set_context(RequestContext(channel="websocket", chat_id="unified:default",
                                    session_key="unified:default"))
    assert await tool.execute(task="riordina gli appunti", agent_type="notebook-editor") == "started"
    assert await tool.execute(task="scrivi un documento", agent_type="writer") == "started"


@pytest.fixture
def two_notebooks(tmp_path):
    for name in ("piante", "viaggi"):
        (tmp_path / "wikis" / name / "wiki").mkdir(parents=True)
    return tmp_path


def _spawn_from_main(workspace, *, said: str | None):
    """``SpawnTool`` in un turno della chat principale; torna (tool, manager, uscita)."""
    from contextlib import contextmanager

    from jenny.agent.tools.context import (
        RequestContext,
        TurnFacts,
        bind_turn_facts,
        reset_turn_facts,
    )
    from jenny.agent.tools.spawn import SpawnTool
    from jenny.security.workspace_access import WorkspaceScopeResolver, enter_workspace_scope

    mgr = MagicMock()
    mgr.spawn = AsyncMock(return_value="started")
    tool = SpawnTool(mgr)
    tool.set_context(RequestContext(channel="websocket", chat_id="default",
                                    session_key="unified:default"))
    resolver = WorkspaceScopeResolver(
        default_workspace=workspace, default_restrict_to_workspace=True)

    @contextmanager
    def turn(readonly: bool = False):
        scope = resolver.main()
        facts = TurnFacts(origin="user", user_texts=[said]) if said else TurnFacts()
        token = bind_turn_facts(facts)
        try:
            with enter_workspace_scope(scope.without_write_access() if readonly else scope):
                yield
        finally:
            reset_turn_facts(token)

    return tool, mgr, turn


async def test_a_helper_is_launched_on_the_notebook_the_user_named(two_notebooks) -> None:
    """Dalla chat principale un quaderno si cambiava attraverso la radice del
    workspace, senza recinto: ora l'aiutante lavora **su** quel quaderno."""
    tool, mgr, turn = _spawn_from_main(
        two_notebooks, said="nel quaderno piante riordina le pagine del ficus")

    with turn():
        out = await tool.execute(task="riordina", agent_type="notebook-editor", notebook="piante")

    assert out == "started"
    scope = mgr.spawn.await_args.kwargs["workspace_scope"]
    assert scope.project_path == (two_notebooks / "wikis" / "piante").resolve()
    assert scope.place.id == "nb:piante" and scope.restrict_to_workspace and scope.writable
    # Il risultato torna nella chat da cui è partito.
    assert mgr.spawn.await_args.kwargs["session_key"] == "unified:default"


async def test_a_helper_is_not_sent_to_a_notebook_the_user_did_not_name(two_notebooks) -> None:
    tool, mgr, turn = _spawn_from_main(two_notebooks, said="riordina le pagine del ficus")

    with turn():
        out = await tool.execute(task="riordina", agent_type="notebook-editor", notebook="piante")
        missing = await tool.execute(task="x", agent_type="writer", notebook="ricette")

    assert out.startswith("Cannot spawn there") and "did not name the notebook 'piante'" in out
    assert "No notebook named 'ricette'" in missing
    assert not mgr.spawn.await_count


async def test_a_helper_from_a_read_only_turn_cannot_write_in_the_named_notebook(
    two_notebooks,
) -> None:
    tool, mgr, turn = _spawn_from_main(two_notebooks, said="guarda nel quaderno piante")

    with turn(readonly=True):
        await tool.execute(task="controlla", agent_type="notebook-editor", notebook="piante")

    assert mgr.spawn.await_args.kwargs["workspace_scope"].writable is False


async def test_no_helper_enters_from_outside_a_notebook_held_by_a_plan(
    two_notebooks, monkeypatch
) -> None:
    """Un quaderno tenuto da un piano si scrive solo dal piano: un aiutante
    lanciato da fuori avrebbe lo stesso recinto dei suoi, e passerebbe."""
    from jenny.session import plan_probe

    class _Probe:
        def plan_running(self, session_key: str) -> bool:
            return session_key == "project:piante"

        def plan_open(self, session_key: str) -> bool:
            return False

    monkeypatch.setattr(plan_probe, "_plan_probe", _Probe())
    tool, mgr, turn = _spawn_from_main(two_notebooks, said="nel quaderno piante sistema il ficus")

    with turn():
        out = await tool.execute(task="sistema", agent_type="notebook-editor", notebook="piante")

    assert "a plan is running there" in out
    assert not mgr.spawn.await_count


def test_spawn_no_longer_offers_a_temperature() -> None:
    """Dal 30/11/2026: i modelli che ragionano la ignorano, e il modello la
    sceglieva a caso. Un record di prima la porta ancora (``SubagentSpec``)."""
    from jenny.agent.tools.spawn import SpawnTool

    params = SpawnTool(MagicMock()).parameters
    assert "temperature" not in params["properties"]
