"""«Sblocca e rifai»: il tasto della scheda del moderatore apre un turno dell'utente.

Tre giunti:

- Telegram mette il tasto (``unlock:<gettone>``) sotto la scheda, e lo toglie
  quando è stato premuto o non vale più;
- il dispatcher, al tocco, sblocca (``moderator.unlock``) e apre il turno nella
  chat della risposta: Telegram, la casa, o per un canale senza tasti la chat della
  casa della stessa conversazione;
- la casa scrive la riga dell'utente e pubblica un turno che è suo per
  ``turn_origin.opened_by_user``, senza la provenienza di una linea.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from support.ws_channel import make_ws_channel

from jenny.agent.turn_origin import opened_by_user
from jenny.bus.events import (
    OUTBOUND_META_AGENT_UI,
    WEBSOCKET_CHANNEL,
    WEBUI_TURN_METADATA_KEY,
    OutboundMessage,
)
from jenny.bus.queue import MessageBus
from jenny.channels.dispatcher import WebSocketDispatcher
from jenny.channels.telegram import TelegramChannel
from jenny.config.schema import Config
from jenny.runtime.user_text import say
from jenny.security.moderator import Unlocked
from jenny.session.history_meta import INJECTED_EVENT_META
from jenny.webui.transcript_store import read_transcript_lines

TOKEN = "abcdefghijklmnop"
BOT = "123456789:AAtestTOKENtestTOKENtestTOKEN"
TEXT = "Sbloccato: aprire example.org. Rifallo."


class _API:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.answered: list[tuple[str, str | None]] = []
        self.cleared: list[tuple[str, int]] = []

    async def send_message(self, chat_id: str, text: str, *, parse_mode: str | None = None,
                           buttons: list[tuple[str, str]] | None = None) -> dict[str, Any]:
        self.sent.append({"chat_id": chat_id, "text": text, "buttons": buttons})
        return {"message_id": 77}

    async def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        self.answered.append((callback_id, text))

    async def clear_buttons(self, chat_id: str, message_id: int) -> None:
        self.cleared.append((chat_id, message_id))

    async def send_chat_action(self, chat_id: str, action: str) -> None:
        return None

    async def close(self) -> None:
        return None


def _card(text: str = "Mi sono fermata prima di: aprire example.org.") -> OutboundMessage:
    card = {"token": TOKEN, "kind": "stopped", "what": ["aprire example.org"],
            "expires": 4_000_000_000_000}
    return OutboundMessage(channel="telegram", chat_id="42", content=text,
                           metadata={OUTBOUND_META_AGENT_UI: {"moderator_stop": card}})


def _press(data: str, *, sender: int = 42, chat: int = 42) -> dict[str, Any]:
    return {"update_id": 1, "callback_query": {
        "id": "cb1", "from": {"id": sender}, "data": data,
        "message": {"message_id": 77, "chat": {"id": chat}},
    }}


def _dispatcher() -> tuple[WebSocketDispatcher, TelegramChannel, _API]:
    config = Config.model_validate(
        {"telegram": {"enabled": True, "botToken": BOT, "pairedChatId": "42"}},
    )
    dispatcher = WebSocketDispatcher(config, MessageBus())
    telegram = dispatcher.channels["telegram"]
    api = _API()
    telegram.api = api  # type: ignore[assignment]
    telegram._typing._api = api  # type: ignore[attr-defined]
    return dispatcher, telegram, api


def _unlock_returns(monkeypatch, result: Unlocked | None,
                    always: list[bool] | None = None) -> list[str]:
    seen: list[str] = []

    def fake(token: str, always: bool = False, **_: Any) -> Unlocked | None:
        seen.append(token)
        if pressed is not None:
            pressed.append(always)
        return result

    pressed = always

    monkeypatch.setattr("jenny.security.moderator.unlock", fake)
    return seen


# ── Telegram: il tasto sotto la scheda ─────────────────────────────────────


async def test_the_card_goes_to_telegram_with_the_unlock_button() -> None:
    _dispatcher_, telegram, api = _dispatcher()
    await telegram.send(_card())
    assert api.sent == [{
        "chat_id": "42", "text": "Mi sono fermata prima di: aprire example.org.",
        "buttons": [(say("moderator.unlock.button"), f"unlock:{TOKEN}")],
    }]
    assert len(f"unlock:{TOKEN}".encode()) <= 64


async def test_a_plain_reply_has_no_button() -> None:
    _dispatcher_, telegram, api = _dispatcher()
    await telegram.send(OutboundMessage(channel="telegram", chat_id="42", content="ciao"))
    assert [m["buttons"] for m in api.sent] == [None]


# ── il tocco su Telegram ──────────────────────────────────────────────────


async def test_a_press_from_the_paired_chat_unlocks_opens_the_turn_and_clears(
    monkeypatch,
) -> None:
    dispatcher, telegram, api = _dispatcher()
    seen = _unlock_returns(monkeypatch, Unlocked("unified:default", "telegram", "42", TEXT))
    await telegram.send(_card())

    await telegram._handle_update(_press(f"unlock:{TOKEN}"))

    assert seen == [TOKEN]
    assert api.answered == [("cb1", say("moderator.unlock.done"))]
    assert api.cleared == [("42", 77)]
    inbound = dispatcher.bus.inbound.get_nowait()
    assert (inbound.channel, inbound.chat_id, inbound.content) == ("telegram", "42", TEXT)
    assert inbound.sender_id == "42" and inbound.metadata["moderator_unlock"] is True
    assert inbound.metadata.get(WEBUI_TURN_METADATA_KEY)
    assert not inbound.metadata.get(INJECTED_EVENT_META)
    assert opened_by_user(user_text=inbound.content, channel=inbound.channel,
                          session_key=inbound.session_key, metadata=inbound.metadata)
    await telegram._typing.stop()


async def test_a_dead_token_answers_gone_clears_and_opens_nothing(monkeypatch) -> None:
    dispatcher, telegram, api = _dispatcher()
    _unlock_returns(monkeypatch, None)
    await telegram.send(_card())

    await telegram._handle_update(_press(f"unlock:{TOKEN}"))

    assert api.answered == [("cb1", say("moderator.unlock.gone"))]
    assert api.cleared == [("42", 77)]
    assert dispatcher.bus.inbound.empty()


async def test_a_press_from_outside_the_paired_chat_does_nothing(monkeypatch) -> None:
    dispatcher, telegram, api = _dispatcher()
    seen = _unlock_returns(monkeypatch, Unlocked("unified:default", "telegram", "42", TEXT))

    await telegram._handle_update(_press(f"unlock:{TOKEN}", sender=7))
    await telegram._handle_update(_press(f"unlock:{TOKEN}", chat=-100))

    assert seen == [] and api.answered == [] and dispatcher.bus.inbound.empty()


async def test_another_button_is_not_an_unlock(monkeypatch) -> None:
    dispatcher, telegram, api = _dispatcher()
    seen = _unlock_returns(monkeypatch, None)
    await telegram._handle_update(_press("ph:abc:ok"))
    assert seen == [] and api.answered == [("cb1", None)]


async def test_the_handler_survives_a_telegram_reload(monkeypatch) -> None:
    dispatcher, _telegram, _api = _dispatcher()
    monkeypatch.setattr("jenny.config.loader.load_config", lambda: dispatcher.config)
    await dispatcher.reload_telegram()
    assert dispatcher.channels["telegram"].on_button == dispatcher._on_telegram_button
    for task in dispatcher._hot_tasks:
        task.cancel()


# ── il turno nella casa ───────────────────────────────────────────────────


class _WS:
    def __init__(self) -> None:
        self.opened: list[tuple[str, str]] = []

    async def inject_unlock(self, chat_id: str, content: str) -> None:
        self.opened.append((chat_id, content))


@pytest.mark.parametrize(("unlocked", "chat"), [
    (Unlocked("unified:default", WEBSOCKET_CHANNEL, "default", TEXT), "default"),
    (Unlocked("project:Piante", WEBSOCKET_CHANNEL, "project:Piante", TEXT), "project:Piante"),
    # Un turno della tendina, della mascotte o dell'orologio: la chat della casa
    # della stessa conversazione.
    (Unlocked("unified:default", "notification", "n1", TEXT), "default"),
    (Unlocked("project:Piante", "floating", "f1", TEXT), "project:Piante"),
])
async def test_the_turn_opens_in_the_home_chat_of_the_reply(monkeypatch, unlocked, chat) -> None:
    dispatcher = WebSocketDispatcher(Config.model_validate({}), MessageBus())
    ws = _WS()
    dispatcher.channels[WEBSOCKET_CHANNEL] = ws
    _unlock_returns(monkeypatch, unlocked)

    assert await dispatcher.unlock_moderator(TOKEN) is True
    assert ws.opened == [(chat, TEXT)]


async def test_a_telegram_reply_without_a_paired_chat_falls_back_to_the_home(monkeypatch) -> None:
    dispatcher, telegram, _api = _dispatcher()
    telegram._paired_chat_id = None
    ws = _WS()
    dispatcher.channels[WEBSOCKET_CHANNEL] = ws
    _unlock_returns(monkeypatch, Unlocked("unified:default", "telegram", "42", TEXT))

    assert await dispatcher.unlock_moderator(TOKEN) is True
    assert ws.opened == [("default", TEXT)] and dispatcher.bus.inbound.empty()


async def test_an_unlock_from_the_home_also_clears_the_telegram_button(monkeypatch) -> None:
    dispatcher, telegram, api = _dispatcher()
    dispatcher.channels[WEBSOCKET_CHANNEL] = _WS()
    await telegram.send(_card())
    _unlock_returns(monkeypatch, Unlocked("unified:default", WEBSOCKET_CHANNEL, "default", TEXT))

    assert await dispatcher.unlock_moderator(TOKEN) is True
    assert api.cleared == [("42", 77)]


async def test_the_home_writes_the_users_row_and_opens_a_user_turn(bus, tmp_path, monkeypatch):
    monkeypatch.setattr("jenny.config.paths.get_data_dir", lambda: tmp_path)
    ch = make_ws_channel(
        {"enabled": True, "allowFrom": ["*"], "websocketRequiresToken": False}, bus,
    )

    await ch.inject_unlock("default", TEXT)

    inbound = bus.publish_inbound.await_args.args[0]
    assert (inbound.channel, inbound.chat_id, inbound.content) == (
        WEBSOCKET_CHANNEL, "default", TEXT,
    )
    assert inbound.sender_id != "system"
    assert "origin_channel" not in inbound.metadata
    assert not inbound.metadata.get(INJECTED_EVENT_META)
    assert inbound.metadata.get(WEBUI_TURN_METADATA_KEY)
    assert inbound.metadata["moderator_unlock"] is True
    assert opened_by_user(user_text=inbound.content, channel=inbound.channel,
                          session_key=inbound.session_key, metadata=inbound.metadata)
    rows = [
        row if isinstance(row, dict) else json.loads(row)
        for row in read_transcript_lines("websocket:default")
    ]
    users = [r for r in rows if r.get("event") == "user"]
    assert [r.get("text") for r in users] == [TEXT]
    assert "origin" not in users[0]


async def test_the_card_of_a_telegram_turn_is_mirrored_to_the_home_with_its_card() -> None:
    dispatcher = WebSocketDispatcher(Config.model_validate({}), MessageBus())
    sent: list[OutboundMessage] = []

    class _Home:
        send_max_retries = 1

        async def send(self, msg: OutboundMessage, **_kw: Any) -> None:
            sent.append(msg)

    dispatcher.channels[WEBSOCKET_CHANNEL] = _Home()
    await dispatcher._mirror_final_to_webui_view(_card())
    assert len(sent) == 1
    assert sent[0].metadata[OUTBOUND_META_AGENT_UI]["moderator_stop"]["token"] == TOKEN
    assert sent[0].metadata["origin_channel"] == "telegram"


# ── «Sblocca sempre» ──────────────────────────────────────────────────────


def _card_always(text: str = "Mi sono fermata prima di: aprire example.org.") -> OutboundMessage:
    msg = _card(text)
    msg.metadata[OUTBOUND_META_AGENT_UI]["moderator_stop"]["always"] = [
        {"label": "Leggere da un sito", "rule": "GET example.org/…"}]
    return msg


async def test_a_card_with_rules_gets_the_always_button() -> None:
    _dispatcher_, telegram, api = _dispatcher()
    await telegram.send(_card_always())
    assert api.sent[0]["buttons"] == [
        (say("moderator.unlock.button"), f"unlock:{TOKEN}"),
        (say("moderator.unlock.always"), f"always:{TOKEN}"),
    ]


async def test_a_card_without_rules_has_only_the_one_time_button() -> None:
    _dispatcher_, telegram, api = _dispatcher()
    msg = _card()
    msg.metadata[OUTBOUND_META_AGENT_UI]["moderator_stop"]["always"] = []
    await telegram.send(msg)
    assert api.sent[0]["buttons"] == [(say("moderator.unlock.button"), f"unlock:{TOKEN}")]


async def test_the_always_button_unlocks_with_always(monkeypatch) -> None:
    dispatcher, telegram, api = _dispatcher()
    pressed: list[bool] = []
    seen = _unlock_returns(monkeypatch, Unlocked("unified:default", "telegram", "42", TEXT),
                           always=pressed)
    await telegram.send(_card_always())

    await telegram._handle_update(_press(f"always:{TOKEN}"))

    assert seen == [TOKEN] and pressed == [True]
    assert api.answered == [("cb1", say("moderator.unlock.always_done"))]
    assert api.cleared == [("42", 77)]
    inbound = dispatcher.bus.inbound.get_nowait()
    assert inbound.content == TEXT and inbound.metadata["moderator_unlock"] is True
    await telegram._typing.stop()


async def test_the_one_time_button_does_not_save_rules(monkeypatch) -> None:
    _dispatcher_, telegram, _api = _dispatcher()
    pressed: list[bool] = []
    _unlock_returns(monkeypatch, Unlocked("unified:default", "telegram", "42", TEXT),
                    always=pressed)
    await telegram._handle_update(_press(f"unlock:{TOKEN}"))
    assert pressed == [False]
    await telegram._typing.stop()


async def test_a_dead_always_token_answers_gone(monkeypatch) -> None:
    dispatcher, telegram, api = _dispatcher()
    _unlock_returns(monkeypatch, None)
    await telegram._handle_update(_press(f"always:{TOKEN}"))
    assert api.answered == [("cb1", say("moderator.unlock.gone"))]
    assert dispatcher.bus.inbound.empty()
