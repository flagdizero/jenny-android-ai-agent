"""La RPC ``moderator.unlock``: il tasto «Sblocca e rifai» della scheda del moderatore.

Il comando sblocca e fa aprire il turno a chi ha in mano i canali (il gancio
``unlock_moderator`` del ``CommandContext``); un gettone che non vale più è
``gone``. Come ``plan.*``, nessuno strumento del modello ci arriva.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from support.js_harness import ROOT

from jenny.webui.commands import CommandContext, CommandError, dispatch_command


def _ctx(tmp_path: Path, unlock=None) -> CommandContext:
    return CommandContext(
        get_workspace_root=lambda: tmp_path, invalidate_session=lambda _k: None,
        busy_session_keys=lambda: (), unlock_moderator=unlock,
    )


class _Unlock:
    def __init__(self, result: bool) -> None:
        self.result = result
        self.tokens: list[str] = []
        self.always: list[bool] = []

    async def __call__(self, token: str, always: bool = False) -> bool:
        self.tokens.append(token)
        self.always.append(always)
        return self.result


async def test_a_live_token_unlocks_and_answers_ok(tmp_path) -> None:
    unlock = _Unlock(True)
    result = await dispatch_command(_ctx(tmp_path, unlock), "moderator.unlock",
                                    {"token": "abcdefghijklmnop"})
    assert result == {"ok": True}
    assert unlock.tokens == ["abcdefghijklmnop"]


async def test_a_dead_token_is_gone(tmp_path) -> None:
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(tmp_path, _Unlock(False)), "moderator.unlock",
                               {"token": "abcdefghijklmnop"})
    assert err.value.code == "gone"


@pytest.mark.parametrize("params", [{}, {"token": ""}, {"token": 7}, {"token": "x" * 65}])
async def test_without_a_token_it_is_a_bad_request(tmp_path, params) -> None:
    unlock = _Unlock(True)
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(tmp_path, unlock), "moderator.unlock", params)
    assert err.value.code == "bad_request" and unlock.tokens == []


async def test_without_the_hook_it_is_unavailable(tmp_path) -> None:
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(tmp_path), "moderator.unlock", {"token": "abc"})
    assert err.value.code == "unavailable"


def test_the_gateway_hands_the_hook_to_the_commands(tmp_path) -> None:
    from jenny.channels.websocket import WebSocketConfig
    from jenny.webui.gateway_services import build_gateway_services

    unlock = _Unlock(True)
    services = build_gateway_services(
        config=WebSocketConfig.model_validate({}), bus=MagicMock(), session_manager=None,
        workspace_path=tmp_path, default_restrict_to_workspace=False,
        runtime_model_name=None, unlock_moderator=unlock,
    )
    assert services.commands.unlock_moderator is unlock


# Chi può chiamare lo sblocco: la RPC, il dispatcher che la serve (e il tasto di
# Telegram che lega), il gateway che passa il gancio, e il moderatore stesso.
_UNLOCK_CALLERS = {
    "jenny/security/moderator.py",
    "jenny/channels/dispatcher.py",
    "jenny/webui/commands.py",
    "jenny/webui/gateway_services.py",
    "jenny/webui/moderator_commands.py",
}


def test_no_tool_reaches_the_unlock() -> None:
    pattern = re.compile(r"moderator\.unlock\(|\bunlock_moderator\b|moderator_commands")
    found = {
        str(path.relative_to(ROOT))
        for path in (ROOT / "jenny").rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    }
    assert found <= _UNLOCK_CALLERS, sorted(found - _UNLOCK_CALLERS)
    tools = ROOT / "jenny" / "agent" / "tools"
    for path in tools.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "dispatch_command" not in text and "webui.commands" not in text, path.name


# ── «Sblocca sempre» e le regole ───────────────────────────────────────────


async def test_always_reaches_the_hook(tmp_path) -> None:
    unlock = _Unlock(True)
    await dispatch_command(_ctx(tmp_path, unlock), "moderator.unlock",
                           {"token": "abcdefghijklmnop", "always": True})
    await dispatch_command(_ctx(tmp_path, unlock), "moderator.unlock",
                           {"token": "abcdefghijklmnop"})
    assert unlock.always == [True, False]


async def test_always_must_be_a_boolean(tmp_path) -> None:
    unlock = _Unlock(True)
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(tmp_path, unlock), "moderator.unlock",
                               {"token": "abcdefghijklmnop", "always": "yes"})
    assert err.value.code == "bad_request" and unlock.tokens == []


@pytest.fixture
def bound_rules(tmp_path, monkeypatch):
    from jenny import db
    from jenny.security import moderator_rules
    from jenny.utils.locations import runtime_root_for

    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")
    ws = tmp_path / "workspace"
    ws.mkdir()
    moderator_rules.bind(ws)
    yield moderator_rules
    moderator_rules.unbind()
    db.forget(runtime_root_for(ws), db.STATE)


async def test_rules_list_and_remove(tmp_path, bound_rules) -> None:
    from jenny.security.actions import Action, web_actions

    proposed = bound_rules.propose([
        *web_actions("web_fetch", "https://h.example/api/chats/1", verb="GET"),
        Action(tool="use_app", kind="app_send", target="mail.send", label="Mail: send"),
    ])
    first, second = bound_rules.add(proposed[:1], "unified:default") + bound_rules.add(
        proposed[1:], "project:Piante")
    bound_rules.touch(first.id)
    listed = await dispatch_command(_ctx(tmp_path), "moderator.rules.list", {})
    assert listed["rules"] == [
        {"id": first.id, "kind": "web", "label": "Leggere da un sito",
         "rule": "GET h.example/api/chats/…", "origin": "Dalla chat",
         "made_at": first.made_at, "used_at": bound_rules.list_rules()[0].used_at, "uses": 1},
        {"id": second.id, "kind": "app_send", "label": "Funzione di un'app",
         "rule": "Mail: send (mail.send)", "origin": "Dal quaderno Piante",
         "made_at": second.made_at, "used_at": None, "uses": 0},
    ]
    assert await dispatch_command(_ctx(tmp_path), "moderator.rules.remove",
                                  {"id": first.id}) == {"ok": True}
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(tmp_path), "moderator.rules.remove", {"id": first.id})
    assert err.value.code == "gone"
    listed = await dispatch_command(_ctx(tmp_path), "moderator.rules.list", {})
    assert [r["id"] for r in listed["rules"]] == [second.id]


@pytest.mark.parametrize("params", [{}, {"id": "1"}, {"id": True}, {"id": 0}])
async def test_remove_needs_an_id(tmp_path, bound_rules, params) -> None:
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(tmp_path), "moderator.rules.remove", params)
    assert err.value.code == "bad_request"


# Chi scrive le regole: il moderatore (il tocco) e i comandi (le Impostazioni); il
# composition root lega l'archivio. Nessuno strumento.
_RULE_WRITERS = {
    "jenny/security/moderator.py",
    "jenny/security/moderator_rules.py",
    "jenny/webui/moderator_commands.py",
    "jenny/runtime/container.py",
}


def test_no_tool_reaches_the_rules() -> None:
    pattern = re.compile(r"moderator_rules\.(add|remove|bind|touch)\(|RulesStore\(")
    found = {
        str(path.relative_to(ROOT))
        for path in (ROOT / "jenny").rglob("*.py")
        if pattern.search(path.read_text(encoding="utf-8"))
    }
    assert found <= _RULE_WRITERS, sorted(found - _RULE_WRITERS)
