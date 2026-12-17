"""Un promemoria fermato dal moderatore (``jenny/security/moderator.py``).

Mentre gira non ha nessuno davanti, ma ha una chat: quella da cui è nato. La
scheda va lì, anche se il turno è muto, col nome e l'ora del promemoria; il suo
gettone è del job (``cron:<id>``), vive un giorno e non si spegne se l'utente
scrive altro; premerlo sblocca la prossima corsa di quel job — non un turno della
chat, non un altro job — e la fa partire subito. Gli aiutanti del promemoria
parcheggiano le fermate sotto il job, e finiscono sulla sua scheda.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jenny import db
from jenny.agent.loop import AgentLoop
from jenny.agent.tools.context import (
    RequestContext,
    TurnFacts,
    bind_request_context,
    bind_turn_facts,
)
from jenny.bus.events import (
    OUTBOUND_META_AGENT_UI,
    WEBUI_TURN_METADATA_KEY,
    InboundMessage,
    OutboundMessage,
)
from jenny.bus.queue import MessageBus
from jenny.channels.dispatcher import WebSocketDispatcher
from jenny.config.schema import Config
from jenny.cron.session_turns import CRON_MIRROR_META, CRON_TRIGGER_META
from jenny.peers import gate
from jenny.plan.meta import PLAN_ID_META
from jenny.security import moderator
from jenny.security import moderator_rules as rules
from jenny.security.actions import Action, web_actions
from jenny.security.subagent_policy import SubagentRunPolicy, enter_subagent_policy
from jenny.session.turn_visibility import TURN_VISIBILITY_META
from jenny.utils.locations import runtime_root_for

USER_CHAT = "unified:default"
JOB = "job1"
WAHA = "https://waha.casa.example/api/default/chats/123"
RUN_MS = 1_765_000_000_000


class FakeProvider:
    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.requests: list[Any] = []

    async def chat_with_retry(self, *, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        self.requests.append(messages)
        answer = self.answers.pop(0) if self.answers else "STOP no"
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(content=answer, finish_reason="stop")


def _forget_all() -> None:
    for held in (moderator._UNLOCKS, moderator._GRANTS, moderator._CARDS,
                 moderator._PARKED, moderator._SAID_BY_CODE, moderator._REMINDER_NAMES):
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


def _web(url: str = WAHA) -> list[Action]:
    return web_actions("python_exec", url, verb="GET")


def _trigger(job: str = JOB, name: str = "Smistamento WhatsApp") -> dict[str, Any]:
    return {"job_id": job, "job_name": name, "run_id": f"{job}:{RUN_MS}:abcd1234"}


def _reminder_turn(*, job: str = JOB, channel: str = "websocket", chat_id: str = "default",
                   session: str = USER_CHAT, **extra: Any) -> None:
    """Il giro di un promemoria come lo apre ``cron/bound_runner.py``."""
    bind_turn_facts(TurnFacts(origin="internal", asker="reminder", asked="smista le chat"))
    meta = {CRON_TRIGGER_META: _trigger(job), **extra}
    bind_request_context(RequestContext(channel=channel, chat_id=chat_id,
                                        session_key=session, metadata=meta))


def _user_turn(text: str = "ciao", session: str = USER_CHAT) -> None:
    bind_turn_facts(TurnFacts(origin="user", user_texts=[text], session=session))
    bind_request_context(RequestContext(channel="websocket", chat_id="default",
                                        session_key=session, metadata={}))


async def _stopped_reminder(*, session: str = USER_CHAT, job: str = JOB,
                            **kwargs: Any) -> dict[str, Any]:
    _reminder_turn(job=job, session=session, **kwargs)
    with moderator.moderating(FakeProvider(), "m", session=session):
        refusal = await moderator.check(_web())
        assert refusal is not None and "card in the chat this reminder belongs to" in refusal
        line = moderator.stopped_line()
        assert moderator.carded() is True
    assert line is not None and "Smistamento WhatsApp" in line
    card = moderator.take_card(session)
    assert card is not None
    return card


# ── la scheda ──────────────────────────────────────────────────────────────


async def test_a_stopped_reminder_gets_a_card_keyed_by_its_job() -> None:
    card = await _stopped_reminder()
    assert card["reminder"] == {"name": "Smistamento WhatsApp", "at": RUN_MS}
    assert card["what"] == [f"aprire {WAHA}"]
    assert card["always"] and card["text"].startswith("Il promemoria «Smistamento WhatsApp»")
    held = moderator._UNLOCKS[moderator.reminder_key(JOB)]
    assert held.token == card["token"] and held.job_id == JOB
    assert (held.channel, held.chat_id, held.chat_session) == ("websocket", "default", USER_CHAT)
    assert USER_CHAT not in moderator._UNLOCKS
    # Vive un giorno, non mezz'ora.
    hours = (card["expires"] / 1000 - held.at) / 3600
    assert 23.9 < hours <= 24.0


async def test_a_monitor_card_goes_to_the_chat_it_was_born_in() -> None:
    # Un controllo gira nella sua sessione (``cron:<id>``), muto: la scheda va nella
    # chat d'origine, quella di un quaderno.
    card = await _stopped_reminder(session=f"cron:{JOB}", chat_id="project:Piante",
                                   **{TURN_VISIBILITY_META: "silent"})
    held = moderator._UNLOCKS[moderator.reminder_key(JOB)]
    assert (held.channel, held.chat_id) == ("websocket", "project:Piante")
    assert held.chat_session == "project:Piante"
    assert card["reminder"]["name"] == "Smistamento WhatsApp"


async def test_a_second_stop_of_the_same_job_replaces_the_card() -> None:
    first = await _stopped_reminder()
    second = await _stopped_reminder()
    assert first["token"] != second["token"]
    assert [u.token for u in moderator._UNLOCKS.values()] == [second["token"]]
    assert moderator.unlock(first["token"]) is None


async def test_no_card_for_another_jennys_reminder_a_plan_step_or_a_system_job() -> None:
    # Un promemoria che ha creato un'altra Jenny: il tasto non è dell'utente.
    _reminder_turn()
    with gate.entered({"peer": "p1", "qid": "q1"}), \
            moderator.moderating(FakeProvider(), "m", session=USER_CHAT):
        refusal = await moderator.check(_web())
        assert refusal is not None and "No one can unlock it" in refusal
        assert moderator.stopped_line() == f"Mi sono fermata prima di: aprire {WAHA}."
        assert moderator.carded() is False
    # Un passo di piano nella chat di un quaderno.
    bind_turn_facts(TurnFacts(origin="internal", asker="plan", asked="passo 1"))
    bind_request_context(RequestContext(channel="websocket", chat_id="project:Piante",
                                        session_key="project:Piante",
                                        metadata={PLAN_ID_META: "p1"}))
    with moderator.moderating(FakeProvider(), "m", session="project:Piante"):
        await moderator.check(_web())
        moderator.stopped_line()
        assert moderator.carded() is False
    # Un job di sistema: niente ``_cron_trigger``, sessione interna.
    bind_turn_facts(TurnFacts(origin="internal", asker="system", asked="pulizia"))
    bind_request_context(RequestContext(channel="system", chat_id="cron",
                                        session_key="cron:system-job", metadata={}))
    with moderator.moderating(FakeProvider(), "m", session="cron:system-job"):
        await moderator.check(_web())
        moderator.stopped_line()
        assert moderator.carded() is False
    assert moderator._UNLOCKS == {} and moderator._CARDS == {}


async def test_a_silent_moderator_in_a_reminder_asks_on_the_card() -> None:
    _reminder_turn()
    with moderator.moderating(FakeProvider(RuntimeError("down")), "m", session=USER_CHAT):
        refusal = await moderator.check(_web())
        assert refusal is not None and refusal.startswith("Not run yet")
        moderator.stopped_line()
    card = moderator.take_card(USER_CHAT)
    assert card is not None and card["kind"] == "silent"
    assert card["text"].startswith("Il moderatore non risponde, quindi il promemoria")


# ── il gettone ─────────────────────────────────────────────────────────────


async def test_the_reminder_token_survives_a_user_message_in_that_chat() -> None:
    card = await _stopped_reminder()
    _user_turn("che tempo fa?")
    with moderator.moderating(FakeProvider("ALLOW"), "m", session=USER_CHAT):
        pass
    assert moderator.unlock(card["token"], job_alive=lambda _job: True) is not None


async def test_the_reminder_token_expires_after_a_day(monkeypatch) -> None:
    card = await _stopped_reminder()
    monkeypatch.setattr(moderator, "REMINDER_UNLOCK_TTL_S", -1.0)
    assert moderator.unlock(card["token"]) is None


# ── il tocco ───────────────────────────────────────────────────────────────


async def test_the_unlock_goes_to_the_next_run_of_that_job_only() -> None:
    card = await _stopped_reminder()
    unlocked = moderator.unlock(card["token"], job_alive=lambda job: job == JOB)
    assert unlocked is not None and unlocked.job_id == JOB
    assert USER_CHAT not in moderator._GRANTS and USER_CHAT not in moderator._SAID_BY_CODE
    # Un turno dell'utente nella chat non lo usa.
    _user_turn("apri waha")
    provider = FakeProvider("STOP no")
    with moderator.moderating(provider, "m", session=USER_CHAT):
        assert await moderator.check(_web()) is not None
    # Un altro promemoria nemmeno.
    _reminder_turn(job="job2")
    with moderator.moderating(FakeProvider("STOP no"), "m", session=USER_CHAT):
        assert await moderator.check(_web()) is not None
    # La corsa di quel job sì, una volta, e senza chiamare il moderatore.
    _reminder_turn()
    provider = FakeProvider("STOP no")
    with moderator.moderating(provider, "m", session=USER_CHAT):
        assert await moderator.check(_web()) is None
        assert await moderator.check(_web(WAHA + "?x=1")) is not None  # un'altra azione no
    assert len(provider.requests) == 1
    # Il giro dopo non lo trova più.
    _reminder_turn()
    with moderator.moderating(FakeProvider("STOP no"), "m", session=USER_CHAT):
        assert await moderator.check(_web()) is not None


async def test_the_reminder_run_tells_the_moderator_the_button_was_pressed() -> None:
    card = await _stopped_reminder()
    assert moderator.unlock(card["token"], job_alive=lambda _job: True) is not None
    _reminder_turn()
    provider = FakeProvider("STOP no")
    with moderator.moderating(provider, "m", session=USER_CHAT):
        assert await moderator.check(_web(WAHA + "?x=1")) is not None
    (request,) = [m[1]["content"] for m in provider.requests]
    assert "PRESSED THE APP'S «UNLOCK AND REDO» BUTTON" in request


async def test_a_gone_job_unlocks_in_its_chat_instead() -> None:
    card = await _stopped_reminder()
    unlocked = moderator.unlock(card["token"], job_alive=lambda _job: False)
    assert unlocked is not None and unlocked.job_id == ""
    assert (unlocked.session, unlocked.channel, unlocked.chat_id) == (
        USER_CHAT, "websocket", "default")
    assert USER_CHAT in moderator._GRANTS


async def test_always_saves_a_rule_born_in_the_reminder() -> None:
    card = await _stopped_reminder()
    assert moderator.unlock(card["token"], always=True, job_alive=lambda _job: True)
    (rule,) = rules.list_rules()
    assert rule.made_in == f"cron:{JOB}"
    assert rules.origin_text(rule.made_in, lambda job: "Smistamento WhatsApp") == (
        "Dal promemoria «Smistamento WhatsApp»")
    assert rules.origin_text(rule.made_in, lambda job: None) == "Da un promemoria"
    assert rules.origin_text(rule.made_in) == "Da un promemoria"
    # E la corsa dopo passa per la regola.
    moderator._GRANTS.clear()
    _reminder_turn()
    provider = FakeProvider("STOP no")
    with moderator.moderating(provider, "m", session=USER_CHAT):
        assert await moderator.check(_web(WAHA.replace("123", "456"))) is None
    assert provider.requests == []


# ── gli aiutanti ───────────────────────────────────────────────────────────


def _helper(session: str, granted: tuple[str, ...] = ()) -> SubagentRunPolicy:
    return SubagentRunPolicy.for_run("t1", Path("/tmp"), task="Smista le chat",
                                     origin_session=session, granted=granted)


async def test_a_reminders_helper_parks_under_the_job_and_reaches_its_card() -> None:
    _reminder_turn()
    with moderator.moderating(FakeProvider(), "m", session=USER_CHAT):
        session, granted = moderator.origin_for_helper()
    assert (session, granted) == (f"cron:{JOB}", ())
    with moderator.moderating(FakeProvider("STOP no"), "m"), \
            enter_subagent_policy(_helper(session)):
        refusal = await moderator.check(_web())
        assert refusal is not None and "card in the chat this reminder belongs to" in refusal
        moderator.stopped_line()
    assert list(moderator._PARKED) == [f"cron:{JOB}"]
    # L'annuncio del suo risultato porta il job: la scheda è del promemoria.
    held = moderator.reminder_announce_meta(session)
    assert held == {"job_id": JOB, "name": "Smistamento WhatsApp"}
    assert moderator.reminder_announce_meta(USER_CHAT) is None
    bind_turn_facts(TurnFacts(origin="internal", asker="system", asked="resoconto"))
    bind_request_context(RequestContext(channel="system", chat_id="websocket:default",
                                        session_key=USER_CHAT,
                                        metadata={moderator.REMINDER_META: held}))
    with moderator.moderating(FakeProvider(), "m", session=USER_CHAT):
        moderator.stopped_line()
    card = moderator.take_card(USER_CHAT)
    assert card is not None and card["reminder"]["name"] == "Smistamento WhatsApp"
    assert card["what"] == [f"aprire {WAHA}"]
    assert moderator._PARKED == {}
    assert moderator._UNLOCKS[f"cron:{JOB}"].chat_id == "default"


async def test_the_unlock_of_a_reminder_reaches_the_helper_it_starts_again() -> None:
    card = await _stopped_reminder()
    assert moderator.unlock(card["token"], job_alive=lambda _job: True)
    _reminder_turn()
    with moderator.moderating(FakeProvider(), "m", session=USER_CHAT):
        session, granted = moderator.origin_for_helper()
        assert moderator.origin_for_helper()[1] == ()  # vale una volta
    assert session == f"cron:{JOB}" and len(granted) == 1
    provider = FakeProvider("STOP no")
    with moderator.moderating(provider, "m"), enter_subagent_policy(_helper(session, granted)):
        assert await moderator.check(_web()) is None
    assert provider.requests == []


# ── la consegna, nel loop ──────────────────────────────────────────────────


class _Loop:
    """Quel che ``AgentLoop._deliver_moderator_card`` usa del loop."""

    _is_silent_turn = staticmethod(AgentLoop._is_silent_turn)

    def __init__(self) -> None:
        self.bus = MessageBus()
        self.mirrored: list[OutboundMessage] = []

        async def mirror(msg: OutboundMessage) -> None:
            self.mirrored.append(msg)

        self.mirror_delivery = mirror

    async def _deliver_reminder_card_alone(self, *args: Any) -> None:
        await AgentLoop._deliver_reminder_card_alone(self, *args)  # type: ignore[arg-type]

    async def deliver(self, msg: InboundMessage, session_key: str) -> list[OutboundMessage]:
        await AgentLoop._deliver_moderator_card(  # type: ignore[arg-type]
            self, msg, session_key, msg.channel, msg.chat_id)
        out = []
        while not self.bus.outbound.empty():
            out.append(self.bus.outbound.get_nowait())
        return out


async def test_a_silent_reminder_turn_still_delivers_its_card_as_a_turn_of_its_own() -> None:
    silent = {TURN_VISIBILITY_META: "silent"}
    _reminder_turn(session=f"cron:{JOB}", **silent)
    with moderator.moderating(FakeProvider(), "m", session=f"cron:{JOB}"):
        await moderator.check(_web())
        moderator.stopped_line()
    loop = _Loop()
    msg = InboundMessage(channel="websocket", sender_id="cron", chat_id="default", content="x",
                         metadata={CRON_TRIGGER_META: _trigger(), **silent,
                                   WEBUI_TURN_METADATA_KEY: "cron:job1:1"})
    card_msg, end = await loop.deliver(msg, f"cron:{JOB}")
    card = card_msg.metadata[OUTBOUND_META_AGENT_UI]["moderator_stop"]
    assert card["reminder"]["name"] == "Smistamento WhatsApp" and "text" not in card
    assert card_msg.content.startswith("Il promemoria «Smistamento WhatsApp»")
    assert (card_msg.channel, card_msg.chat_id) == ("websocket", "default")
    assert TURN_VISIBILITY_META not in card_msg.metadata
    turn = card_msg.metadata[WEBUI_TURN_METADATA_KEY]
    assert turn.startswith("proactive:")
    assert end.metadata == {WEBUI_TURN_METADATA_KEY: turn, "_turn_end": True}
    assert loop.mirrored == [card_msg]  # e su Telegram, come gli avvisi di un controllo


async def test_a_notebook_reminder_card_lands_in_its_chat_and_on_telegram() -> None:
    _reminder_turn(chat_id="project:Piante", session="project:Piante",
                   **{CRON_MIRROR_META: True})
    with moderator.moderating(FakeProvider(), "m", session="project:Piante"):
        await moderator.check(_web())
        moderator.stopped_line()
    loop = _Loop()
    msg = InboundMessage(channel="websocket", sender_id="cron", chat_id="project:Piante",
                         content="x", metadata={CRON_TRIGGER_META: _trigger(),
                                                CRON_MIRROR_META: True})
    (card_msg,) = await loop.deliver(msg, "project:Piante")
    assert card_msg.chat_id == "project:Piante"
    assert "moderator_stop" in card_msg.metadata[OUTBOUND_META_AGENT_UI]
    assert loop.mirrored == [card_msg]


# ── il tocco, nel dispatcher e su Telegram ─────────────────────────────────


class _Cron:
    def __init__(self, jobs: set[str]) -> None:
        self.jobs = jobs
        self.ran: list[tuple[str, bool]] = []

    def get_job(self, job_id: str) -> Any:
        return SimpleNamespace(id=job_id) if job_id in self.jobs else None

    async def run_job(self, job_id: str, force: bool = False) -> bool:
        self.ran.append((job_id, force))
        return True


def _dispatcher(cron: _Cron | None) -> WebSocketDispatcher:
    config = Config.model_validate({})
    return WebSocketDispatcher(config, MessageBus(), get_cron_service=lambda: cron)


async def test_pressing_a_reminder_card_runs_the_job_and_writes_nothing_in_chat() -> None:
    card = await _stopped_reminder()
    cron = _Cron({JOB})
    dispatcher = _dispatcher(cron)
    opened: list[Any] = []

    async def no_turn(unlocked: Any) -> None:
        opened.append(unlocked)

    dispatcher._open_unlocked_turn = no_turn  # type: ignore[method-assign]
    assert await dispatcher.unlock_moderator(card["token"]) is True
    for task in list(dispatcher._unlock_runs):
        await task
    assert cron.ran == [(JOB, True)] and opened == []
    assert moderator._GRANTS[f"cron:{JOB}"].reminder is True


async def test_pressing_the_card_of_a_gone_reminder_opens_the_chat_turn() -> None:
    card = await _stopped_reminder()
    cron = _Cron(set())
    dispatcher = _dispatcher(cron)
    opened: list[Any] = []

    async def turn(unlocked: Any) -> None:
        opened.append(unlocked)

    dispatcher._open_unlocked_turn = turn  # type: ignore[method-assign]
    assert await dispatcher.unlock_moderator(card["token"]) is True
    assert cron.ran == [] and [u.session for u in opened] == [USER_CHAT]


async def test_the_telegram_buttons_of_a_reminder_card_run_the_job() -> None:
    from jenny.channels.telegram import ALWAYS_BUTTON_PREFIX, _unlock_card
    from jenny.runtime.user_text import say

    card = await _stopped_reminder()
    card.pop("text")
    assert _unlock_card({OUTBOUND_META_AGENT_UI: {"moderator_stop": card}}) == (
        card["token"], True)
    cron = _Cron({JOB})
    dispatcher = _dispatcher(cron)
    answer = await dispatcher._on_telegram_button(ALWAYS_BUTTON_PREFIX + card["token"])
    for task in list(dispatcher._unlock_runs):
        await task
    assert answer == say("moderator.unlock.always_done")
    assert cron.ran == [(JOB, True)]
    assert [r.made_in for r in rules.list_rules()] == [f"cron:{JOB}"]
