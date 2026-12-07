"""Le Jenny App per un aiutante: ``use_app`` c'è, e cosa può fare lo dice il lavoro.

Fino al 02/12/2026 ``use_app`` l'aveva solo il turno di Jenny. Nella prova di
«Come sto» (Stefano, jenny_s22) il controllo della sera ha mandato un aiutante a
guardare il diario: senza ``use_app`` l'aiutante ne ha letto a mano i file,
ha preso una lettura per un check-in, e il controllo ha taciuto a torto.

Ora ogni aiutante ha ``use_app`` (``subagent_toolbox._add_app_tools``) e la sezione
delle app nel prompt; ``subagent_policy.app_refusal`` decide dal manifest:
letture sempre, scritture e funzioni che mandano qualcosa non da un lavoro che ha
letto il web, nessuna rete all'incrocio. In una richiesta di un'altra Jenny
una funzione che manda qualcosa aspetta «Consenti» (``peers/gate.py``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from jenny.peers import gate
from jenny.security.subagent_policy import (
    APP_HTTP_GET,
    APP_HTTP_SEND,
    APP_READ,
    APP_WRITE,
    SubagentRunPolicy,
    app_action_kind,
    enter_subagent_policy,
    policy_after_tool,
    policy_before_tool,
)

DIARY = {
    "format": 3, "name": "Diario", "description": "x",
    "data": {"checkins": {"fields": {"mood": {"type": "integer"}}, "ops": ["query", "add"]}},
}
# Due funzioni in rete: una che dichiara di leggere soltanto, una che comanda.
GARDEN = {
    "format": 3, "name": "Orto", "description": "x",
    "net": ["hub.example.com"],
    "functions": {
        "stato": {"description": "Read", "net": "read"},
        "annaffia": {"description": "Water", "net": "send"},
    },
}
GARDEN_RUN = "def stato(ctx):\n    return {}\n\n\ndef annaffia(ctx):\n    return {}\n"


def _app(ws: Path, slug: str, manifest: dict, run: str | None = None) -> None:
    d = ws / "apps" / slug
    d.mkdir(parents=True)
    (d / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
    if run:
        (d / "run.py").write_text(run, encoding="utf-8")


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    _app(tmp_path, "diario", DIARY)
    _app(tmp_path, "orto", GARDEN, GARDEN_RUN)
    return tmp_path


def _call(app: str, fn: str) -> dict[str, Any]:
    return {"app": app, "fn": fn, "args": {}}


# -- che cosa fa una funzione ---------------------------------------------------------


@pytest.mark.parametrize(("app", "action", "kind"), [
    ("diario", "checkins.query", APP_READ),
    ("diario", "checkins.add", APP_WRITE),
    ("orto", "stato", APP_HTTP_GET),
    ("orto", "annaffia", APP_HTTP_SEND),
    ("diario", "nessuna", None),
    ("nessuna", "checkins.query", None),
])
def test_a_function_is_judged_by_its_manifest(ws: Path, app: str, action: str,
                                              kind: str | None) -> None:
    assert app_action_kind(ws, _call(app, action)) == kind


def test_only_the_app_describes_and_touches_nothing(ws: Path) -> None:
    assert app_action_kind(ws, {"app": "diario"}) is None


# -- le regole ------------------------------------------------------------------------


def _policy(ws: Path, *, untrusted: bool = False, private: bool = False) -> SubagentRunPolicy:
    policy = SubagentRunPolicy.for_run("t", ws, task="")
    if untrusted:
        policy.mark_untrusted("web_fetch:example.org")
    if private:
        policy.mark_private("file:USER.md")
    return policy


@pytest.mark.parametrize(("untrusted", "private", "action", "refused"), [
    # Un aiutante pulito fa tutto quello che fa Jenny.
    (False, False, ("diario", "checkins.query"), False),
    (False, False, ("diario", "checkins.add"), False),
    (False, False, ("orto", "stato"), False),
    (False, False, ("orto", "annaffia"), False),
    # Dopo il web: legge, non scrive e non comanda.
    (True, False, ("diario", "checkins.query"), False),
    (True, False, ("diario", "checkins.add"), True),
    (True, False, ("orto", "stato"), False),
    (True, False, ("orto", "annaffia"), True),
    # All'incrocio (web e dati privati): nessuna rete, nemmeno in lettura.
    (True, True, ("diario", "checkins.query"), False),
    (True, True, ("orto", "stato"), True),
    (True, True, ("orto", "annaffia"), True),
    # Dati privati senza web: niente da fermare.
    (False, True, ("orto", "annaffia"), False),
])
def test_what_a_helper_may_do_with_an_app(ws: Path, untrusted: bool, private: bool,
                                          action: tuple[str, str], refused: bool) -> None:
    with enter_subagent_policy(_policy(ws, untrusted=untrusted, private=private)):
        refusal = policy_before_tool("use_app", _call(*action))
    assert (refusal is not None) == refused
    if refusal:
        assert not refusal.startswith("Error")  # un rifiuto, non un errore che chiude il lavoro


def test_jenny_herself_is_not_touched(ws: Path) -> None:
    assert policy_before_tool("use_app", _call("diario", "checkins.add")) is None
    assert policy_before_tool("use_app", _call("orto", "annaffia")) is None


def test_a_reply_from_a_device_taints_the_job(ws: Path) -> None:
    policy = _policy(ws)
    with enter_subagent_policy(policy):
        policy_after_tool("use_app", _call("diario", "checkins.query"))
        assert not policy.untrusted  # i dati di un'app sono dell'utente
        policy_after_tool("use_app", _call("orto", "stato"))
        assert policy.untrusted
        assert "app:orto" in policy.taint_sources()
        # E da lì in poi le scritture passano a Jenny.
        assert policy_before_tool("use_app", _call("diario", "checkins.add")) is not None


# -- la cassetta e il prompt ----------------------------------------------------------


def _manager(ws: Path):
    from jenny.agent.subagent import SubagentManager
    from jenny.bus.queue import MessageBus

    provider = MagicMock()
    provider.get_default_model.return_value = "test-model"
    return SubagentManager(provider=provider, workspace=ws, bus=MessageBus(),
                           max_tool_result_chars=16_000)


@pytest.mark.parametrize("agent_type", [None, "operator", "researcher", "app-builder"])
def test_every_helper_gets_use_app(ws: Path, agent_type: str | None) -> None:
    from jenny.agent.agent_types import AGENT_TYPES

    mgr = _manager(ws)
    atype = AGENT_TYPES[agent_type] if agent_type else None
    assert "use_app" in mgr._build_tools(agent_type=atype).tool_names


def test_a_notebook_helper_finds_the_apps_of_the_installation(ws: Path) -> None:
    """La cartella di lavoro di un aiutante di quaderno è il quaderno; le app stanno
    nell'installazione."""
    notebook = ws / "wikis" / "orto-di-casa"
    notebook.mkdir(parents=True)
    tools = _manager(ws)._build_tools(workspace=notebook)
    assert "use_app" in tools.tool_names


def test_without_apps_there_is_no_use_app(tmp_path: Path) -> None:
    assert "use_app" not in _manager(tmp_path)._build_tools().tool_names


def test_the_helper_prompt_lists_the_apps(ws: Path) -> None:
    mgr = _manager(ws)
    names = mgr._build_tools().tool_names
    prompt = mgr._build_subagent_prompt(tool_names=names)
    assert "# Jenny Apps" in prompt and "`diario`" in prompt
    assert "use_app" in prompt


# -- una richiesta di un'altra Jenny --------------------------------------------------


class _Authority:
    def __init__(self, level: str, answer: bool = True) -> None:
        self._level = level
        self.answer = answer
        self.asked: list[tuple[str, str]] = []

    def level(self, peer_id: str) -> str:
        return self._level

    def name(self, peer_id: str) -> str:
        return "Lavoro"

    async def confirm(self, peer_id: str, qid: str, action: str, target: str) -> bool:
        self.asked.append((action, target))
        return self.answer

    def note(self, peer_id: str, qid: str, item: dict[str, Any]) -> None:
        pass


ACT = {"peer": "a" * 32, "qid": "b" * 32}


@pytest.fixture
def installed(ws: Path, monkeypatch):
    monkeypatch.setattr("jenny.config.paths.get_workspace_path", lambda: ws)
    yield
    gate.install(None)


async def test_an_app_function_that_sends_waits_for_allow(installed) -> None:
    auth = _Authority("confirm", answer=False)
    gate.install(auth)
    with gate.entered(ACT):
        assert await gate.before_tool("use_app", _call("diario", "checkins.query")) is None
        assert await gate.before_tool("use_app", _call("orto", "stato")) is None
        refusal = await gate.before_tool("use_app", _call("orto", "annaffia"))
    assert refusal is not None
    assert auth.asked == [("app", "app:orto.annaffia")]


async def test_free_lets_it_through(installed) -> None:
    auth = _Authority("free")
    gate.install(auth)
    with gate.entered(ACT):
        assert await gate.before_tool("use_app", _call("orto", "annaffia")) is None
    assert auth.asked == []
