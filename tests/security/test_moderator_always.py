"""«Sblocca sempre» nel moderatore (``jenny/security/moderator.py``): la scheda propone
le regole decise dal codice, il tocco salva quelle e basta, e una regola lascia
passare senza chiamata ovunque Jenny lavori per l'utente — non per un'altra Jenny."""

from __future__ import annotations

import asyncio
import contextvars
from types import SimpleNamespace
from typing import Any

import pytest
from loguru import logger

from jenny import db
from jenny.agent.tools.context import (
    RequestContext,
    TurnFacts,
    bind_request_context,
    bind_turn_facts,
)
from jenny.peers import gate
from jenny.security import moderator
from jenny.security import moderator_rules as rules
from jenny.security.actions import Action, web_actions
from jenny.security.subagent_policy import (
    SubagentRunPolicy,
    TurnTaint,
    enter_subagent_policy,
    enter_turn_taint,
)
from jenny.utils.locations import runtime_root_for

USER_CHAT = "unified:default"
STOPPED = "https://waha.casa.example/api/default/chats/123"
UNDER = "https://waha.casa.example/api/default/chats/456/messages"


class FakeProvider:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.requests: list[Any] = []

    async def chat_with_retry(self, *, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        self.requests.append(messages)
        answer = self.answers.pop(0) if self.answers else "STOP no"
        return SimpleNamespace(content=answer, finish_reason="stop")


def _forget_all() -> None:
    for held in (moderator._UNLOCKS, moderator._GRANTS, moderator._CARDS,
                 moderator._PARKED, moderator._SAID_BY_CODE):
        held.clear()


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")
    _forget_all()
    ws = tmp_path / "workspace"
    ws.mkdir()
    rules.bind(ws)
    yield
    _forget_all()
    rules.unbind()
    db.forget(runtime_root_for(ws), db.STATE)


def _user(text: str = "guarda le chat di oggi", session: str = USER_CHAT) -> None:
    bind_turn_facts(TurnFacts(origin="user", user_texts=[text], session=session))


def _in_chat(**metadata: Any) -> None:
    bind_request_context(RequestContext(channel="websocket", chat_id="default",
                                        session_key=USER_CHAT, metadata=dict(metadata)))


def _web(url: str, verb: str = "GET") -> list[Action]:
    return web_actions("web_fetch", url, verb=verb)


async def _card(actions: list[Action]) -> dict[str, Any]:
    _user()
    _in_chat()
    with moderator.moderating(FakeProvider(), "m", session=USER_CHAT):
        for action in actions:
            assert await moderator.check([action]) is not None
        moderator.stopped_line()
    card = moderator.take_card(USER_CHAT)
    assert card is not None
    return card


async def _saved_rule() -> rules.Rule:
    card = await _card(_web(STOPPED))
    assert moderator.unlock(card["token"], always=True) is not None
    (rule,) = rules.list_rules()
    return rule


# ── la scheda e il tocco ───────────────────────────────────────────────────


async def test_the_card_offers_the_rules_the_code_decided() -> None:
    card = await _card(_web(STOPPED))
    assert card["always"] == [{"label": "Leggere da un sito",
                               "rule": "GET waha.casa.example/api/default/chats/…"}]
    assert moderator._UNLOCKS[USER_CHAT].rules[0].scope == "/api/default/chats"


async def test_a_card_with_nothing_eligible_offers_no_rule() -> None:
    costly = Action(tool="phone_do", kind="costly", target="Banca:Paga", detail="«Paga»",
                    label="Paga")
    card = await _card([costly])
    assert card["always"] == []
    assert moderator.unlock(card["token"], always=True) is not None
    assert rules.list_rules() == []
    assert moderator._GRANTS[USER_CHAT].exact  # lo sblocco di una volta c'è lo stesso


async def test_always_saves_only_what_the_token_proposed() -> None:
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="INFO")
    try:
        card = await _card(_web(STOPPED))
        unlocked = moderator.unlock(card["token"], always=True)
    finally:
        logger.remove(sink)
    assert unlocked is not None and unlocked.session == USER_CHAT
    (rule,) = rules.list_rules()
    assert (rule.kind, rule.target, rule.scope, rule.verb, rule.made_in) == (
        "web", "waha.casa.example", "/api/default/chats", "GET", USER_CHAT)
    assert any("moderator: RULE added" in m and "waha.casa.example" in m for m in messages)
    # E fa anche quel che faceva: lo sblocco di una volta per l'azione esatta.
    assert USER_CHAT in moderator._GRANTS


async def test_without_always_no_rule_is_saved() -> None:
    card = await _card(_web(STOPPED))
    assert moderator.unlock(card["token"]) is not None
    assert rules.list_rules() == []


async def test_a_dead_token_saves_nothing(monkeypatch) -> None:
    card = await _card(_web(STOPPED))
    monkeypatch.setattr(moderator, "UNLOCK_TTL_S", -1.0)
    assert moderator.unlock(card["token"], always=True) is None
    assert rules.list_rules() == []


# ── dove vale ──────────────────────────────────────────────────────────────


async def test_in_the_users_chat_a_rule_skips_the_call_and_counts_the_use() -> None:
    rule = await _saved_rule()
    _forget_all()
    _user("e adesso le altre")
    _in_chat()
    provider = FakeProvider()
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="INFO")
    try:
        with moderator.moderating(provider, "m", session=USER_CHAT):
            assert await moderator.check(_web(UNDER)) is None
            # Una scrittura sotto una regola di lettura no.
            assert await moderator.check(_web(UNDER, verb="POST")) is not None
    finally:
        logger.remove(sink)
    assert len(provider.requests) == 1
    assert any(f"always allowed by the user (rule {rule.id})" in m for m in messages)
    (used,) = rules.list_rules()
    assert used.uses == 1 and used.used_at is not None


async def test_a_rule_holds_after_outside_content_was_read() -> None:
    await _saved_rule()
    _forget_all()
    _user("leggi la pagina e poi guarda le chat")
    _in_chat()
    provider = FakeProvider()
    with moderator.moderating(provider, "m", session=USER_CHAT), \
            enter_turn_taint(TurnTaint(["web_fetch:news.example"])):
        assert await moderator.check(_web(UNDER)) is None
    assert provider.requests == []


async def test_a_rule_holds_in_a_reminder_run() -> None:
    await _saved_rule()
    bind_turn_facts(TurnFacts(origin="internal", asker="reminder", asked="leggi le chat"))
    bind_request_context(None)  # type: ignore[arg-type]
    provider = FakeProvider()
    with moderator.moderating(provider, "m", session="cron:job1"):
        assert await moderator.check(_web(UNDER)) is None
    assert provider.requests == []


async def test_a_rule_holds_for_a_helper_and_from_the_code_thread() -> None:
    await _saved_rule()
    policy = SubagentRunPolicy.for_run(
        "t1", __import__("pathlib").Path("/tmp"), task="Read the chats",
        origin_words="leggi le chat", origin_session=USER_CHAT)
    provider = FakeProvider()
    loop = asyncio.get_running_loop()
    with moderator.moderating(provider, "m"), enter_subagent_policy(policy):
        assert await moderator.check(_web(UNDER)) is None
        code = Action(tool="python_exec", kind="web", target="waha.casa.example",
                      detail=UNDER + "?page=2", verb="GET")
        ctx = contextvars.copy_context()
        assert await loop.run_in_executor(
            None, ctx.run, moderator.check_from_thread, code) is None
    assert provider.requests == []
    assert rules.list_rules()[0].uses == 2


async def test_no_rule_for_another_jennys_request() -> None:
    await _saved_rule()
    _forget_all()
    bind_turn_facts(TurnFacts(origin="internal", asker="peer", asked="leggi le chat"))
    provider = FakeProvider()
    with gate.entered({"peer": "p1", "qid": "q1"}), \
            moderator.moderating(provider, "m", session="peer:p1:act"):
        assert await moderator.check(_web(UNDER)) is not None
    assert len(provider.requests) == 1


async def test_no_rule_for_a_message_from_a_line_or_a_peer_session() -> None:
    await _saved_rule()
    _forget_all()
    _user("guarda le chat")
    _in_chat(_line_peer="peer-1")
    provider = FakeProvider()
    with moderator.moderating(provider, "m", session=USER_CHAT):
        assert await moderator.check(_web(UNDER)) is not None
    bind_request_context(None)  # type: ignore[arg-type]
    bind_turn_facts(TurnFacts(origin="internal", asker="system", asked="answer"))
    with moderator.moderating(provider, "m", session="peer:p1"):
        assert await moderator.check(_web(UNDER)) is not None
    assert len(provider.requests) == 2
    assert rules.list_rules()[0].uses == 0


def test_the_refusal_keeps_jenny_from_asking_for_a_rule() -> None:
    text = moderator.refusal_text(Action(tool="web_fetch", kind="web", target="x.example"),
                                  "no")
    assert "do not suggest it, ask for it or promise it" in text
