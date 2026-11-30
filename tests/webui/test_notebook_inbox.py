"""«Piante ha scritto»: il registro dei quaderni con risposte non lette.

Il registro (``webui.notebook_inbox``), i comandi con cui la casa lo legge e lo
svuota (``inbox.list``/``inbox.seen``), e il canale WebSocket che lo riempie a
ogni risposta consegnata nella chat di un quaderno.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from support.ws_channel import make_ws_channel

from jenny.bus.events import WEBUI_MESSAGE_SOURCE_METADATA_KEY, OutboundMessage
from jenny.webui import notebook_inbox
from jenny.webui.commands import CommandContext, CommandError, dispatch_command

CRON = {WEBUI_MESSAGE_SOURCE_METADATA_KEY: {"kind": "cron", "label": "Controllo del lunedì"}}


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Registro e verbali in un workspace di questa prova soltanto."""
    monkeypatch.setattr("jenny.webui.transcript_store._workspace", lambda: tmp_path)
    return tmp_path


def _notebook(workspace: Path, name: str) -> None:
    (workspace / "wikis" / name / "wiki").mkdir(parents=True, exist_ok=True)


# -- il registro -------------------------------------------------------------


def test_a_personal_chat_is_not_noted(workspace: Path) -> None:
    assert notebook_inbox.note("default", "ciao") is None
    assert notebook_inbox.note("project:../fuori", "ciao") is None
    assert notebook_inbox.entries() == []


def test_a_notebook_answer_is_counted_with_its_preview_and_reminder(workspace: Path) -> None:
    assert notebook_inbox.note("project:piante", "Il **basilico** ha\n\nle foglie gialle.",
                               CRON, at=1_000) == "piante"
    notebook_inbox.note("project:piante", "Spostata l'annaffiatura a giovedì.", None, at=2_000)

    [entry] = notebook_inbox.entries()
    assert entry == {
        "name": "piante", "count": 2, "first_at": 1_000, "last_at": 2_000,
        "preview": "Spostata l'annaffiatura a giovedì.", "label": "",
    }


def test_the_preview_is_plain_and_short(workspace: Path) -> None:
    notebook_inbox.note("project:piante", "# Titolo\n\n" + "parola " * 100, CRON)

    [entry] = notebook_inbox.entries()
    assert not entry["preview"].startswith("#")
    assert len(entry["preview"]) <= notebook_inbox.PREVIEW_CHARS
    assert entry["label"] == "Controllo del lunedì"


def test_seen_empties_one_notebook(workspace: Path) -> None:
    notebook_inbox.note("project:piante", "uno", at=1)
    notebook_inbox.note("project:casa", "due", at=2)

    assert notebook_inbox.seen("piante") is True
    assert notebook_inbox.seen("piante") is False
    assert [e["name"] for e in notebook_inbox.entries()] == ["casa"]


def test_entries_come_newest_first_and_drop_notebooks_that_are_gone(workspace: Path) -> None:
    notebook_inbox.note("project:piante", "uno", at=1)
    notebook_inbox.note("project:tedesco", "due", at=3)
    notebook_inbox.note("project:casa", "tre", at=2)

    assert [e["name"] for e in notebook_inbox.entries()] == ["tedesco", "casa", "piante"]
    alive = notebook_inbox.entries(exists=lambda name: name != "casa")
    assert [e["name"] for e in alive] == ["tedesco", "piante"]
    # La riga del quaderno sparito non torna: è stata tolta, non nascosta.
    assert [e["name"] for e in notebook_inbox.entries()] == ["tedesco", "piante"]


# -- i comandi ---------------------------------------------------------------


def _ctx(workspace: Path) -> CommandContext:
    return CommandContext(get_workspace_root=lambda: workspace,
                          invalidate_session=lambda _key: None, busy_session_keys=lambda: ())


async def test_inbox_list_names_only_notebooks_that_exist(workspace: Path) -> None:
    _notebook(workspace, "piante")
    notebook_inbox.note("project:piante", "uno", at=1)
    notebook_inbox.note("project:sparito", "due", at=2)

    out = await dispatch_command(_ctx(workspace), "inbox.list", {})

    assert [e["name"] for e in out["inbox"]] == ["piante"]


async def test_inbox_seen_tells_the_other_windows(workspace: Path,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    emitted: list[dict[str, Any]] = []

    async def emit(event: dict[str, Any]) -> None:
        emitted.append(dict(event))

    monkeypatch.setattr("jenny.runtime.ui_events.emit", emit)
    notebook_inbox.note("project:piante", "uno")

    out = await dispatch_command(_ctx(workspace), "inbox.seen", {"name": "piante"})
    again = await dispatch_command(_ctx(workspace), "inbox.seen", {"name": "piante"})

    assert out["removed"] is True and again["removed"] is False
    assert emitted == [{"_notebook_inbox_changed": True}]   # una volta: la seconda non cambia niente


async def test_inbox_seen_refuses_what_is_not_a_notebook_name(workspace: Path) -> None:
    with pytest.raises(CommandError) as err:
        await dispatch_command(_ctx(workspace), "inbox.seen", {"name": "../fuori"})
    assert err.value.code == "bad_request"


# -- il canale che lo riempie --------------------------------------------------


def _channel() -> Any:
    return make_ws_channel({
        "enabled": True, "allowFrom": ["*"], "host": "127.0.0.1", "port": 0,  # mai avviato: la porta non conta
        "path": "/ws", "websocketRequiresToken": False,
    }, MagicMock())


def _listener(channel: Any) -> MagicMock:
    conn = MagicMock()
    conn.send = AsyncMock()
    channel._conn_chats[conn] = {"default"}
    return conn


def _frames(conn: MagicMock) -> list[dict[str, Any]]:
    return [json.loads(call.args[0]) for call in conn.send.await_args_list]


async def test_an_answer_in_a_notebook_chat_is_noted_and_announced(workspace: Path) -> None:
    channel = _channel()
    conn = _listener(channel)

    await channel.send(OutboundMessage(channel="websocket", chat_id="project:piante",
                                       content="Il basilico ha sete.", metadata=dict(CRON)))

    assert {"event": "notebook_inbox_changed", "notebook": "piante"} in _frames(conn)
    [entry] = notebook_inbox.entries()
    assert (entry["name"], entry["label"]) == ("piante", "Controllo del lunedì")


async def test_a_quiet_message_is_noted_too(workspace: Path) -> None:
    """Un messaggio di Dream che resta lì ad aspettare non suona, ma si segna."""
    channel = _channel()

    await channel.send(OutboundMessage(channel="websocket", chat_id="project:piante",
                                       content="Ho riordinato due pagine.",
                                       metadata={"_quiet_delivery": True}))

    assert [e["name"] for e in notebook_inbox.entries()] == ["piante"]


@pytest.mark.parametrize("chat_id, metadata", [
    ("default", {}),                                         # la personale
    ("project:piante", {"_progress": True}),                 # una riga di lavoro
    ("project:piante", {"origin_channel": "remote"}),        # letta dall'altro dispositivo
    ("project:piante", {"_session_boundary": True}),         # un /new
])
async def test_what_is_not_a_notebook_answer_is_not_noted(workspace: Path, chat_id: str,
                                                          metadata: dict[str, Any]) -> None:
    channel = _channel()
    conn = _listener(channel)

    await channel.send(OutboundMessage(channel="websocket", chat_id=chat_id,
                                       content="testo", metadata=metadata))

    assert notebook_inbox.entries() == []
    assert not any(f.get("event") == "notebook_inbox_changed" for f in _frames(conn))


async def test_the_changed_flag_reaches_every_window(workspace: Path) -> None:
    channel = _channel()
    conn = _listener(channel)

    await channel.send(OutboundMessage(channel="websocket", chat_id="webui", content="",
                                       metadata={"_notebook_inbox_changed": True}))

    assert _frames(conn) == [{"event": "notebook_inbox_changed"}]


async def test_a_streamed_answer_is_noted_when_its_final_passes(workspace: Path) -> None:
    """La risposta streammata non torna da ``send``: la vede il dispatcher, intera."""
    from jenny.channels.dispatcher import WebSocketDispatcher

    channel = _channel()
    msg = OutboundMessage(channel="websocket", chat_id="project:piante",
                          content="Il basilico ha sete.", metadata={"_streamed": True})

    await WebSocketDispatcher._send_once(channel, msg)

    assert [e["name"] for e in notebook_inbox.entries()] == ["piante"]
