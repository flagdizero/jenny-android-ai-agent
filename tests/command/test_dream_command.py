"""``/dream``: il passaggio della chiusura, chiesto a mano, nel posto in cui si è.

Fino al 27/11/2026 era il comando della sola chat personale, e faceva partire
un ciclo sulla memoria. Ora mette in ordine il posto della conversazione —
anche un quaderno — e risponde subito, lavorando in sottofondo.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jenny.agent import dream
from jenny.bus.events import InboundMessage
from jenny.command.builtin import cmd_dream, cmd_gardener
from jenny.command.router import CommandContext
from jenny.runtime.user_text import say

pytestmark = pytest.mark.usefixtures("_configure_jenny_workspace")


class _Loop:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.workspace_scopes = SimpleNamespace(projects_subdir="wikis")
        self.background: list[Any] = []
        self.said: list[tuple[str, str, str | None]] = []
        self.bus = SimpleNamespace(publish_outbound=self._publish)
        self.published: list[Any] = []

    def _schedule_background(self, coro: Any) -> None:
        self.background.append(coro)

    async def say_in_chat(self, chat_id: str, text: str, *, turn_id: str | None = None) -> None:
        self.said.append((chat_id, text, turn_id))

    async def _publish(self, msg: Any) -> None:
        self.published.append(msg)


def _ctx(loop: _Loop, *, channel: str = "websocket", chat: str = "project:piante",
         key: str = "project:piante") -> CommandContext:
    msg = InboundMessage(channel=channel, sender_id="u", chat_id=chat, content="/dream")
    return CommandContext(msg=msg, session=None, key=key, raw="/dream", loop=loop)


@pytest.fixture
def loop(tmp_path: Path) -> _Loop:
    (tmp_path / "wikis" / "piante" / "wiki").mkdir(parents=True)
    return _Loop(tmp_path)


async def test_it_tidies_the_place_of_this_chat_and_answers_at_once(
    loop: _Loop, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, bool]] = []

    async def run_dream(_agent: Any, place: Any, *, manual: bool = False, **_kw: Any) -> Any:
        seen.append((place.id, manual))
        return dream.Outcome("done", pages=("Ficus",), turn="t-9")

    monkeypatch.setattr(dream, "run_dream", run_dream)

    reply = await cmd_dream(_ctx(loop))

    assert reply.content == say("cmd.dream.started") and not seen
    await loop.background.pop()
    # Chiesto a mano, sul quaderno di questa chat; e l'esito porta il turno che
    # si può disfare.
    assert seen == [("nb:piante", True)]
    assert loop.said == [("project:piante", dream.describe(dream.Outcome(
        "done", pages=("Ficus",), turn="t-9")), "t-9")]


async def test_from_another_channel_the_outcome_goes_back_there(
    loop: _Loop, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run_dream(*_a: Any, **_kw: Any) -> Any:
        return dream.Outcome("nothing")

    monkeypatch.setattr(dream, "run_dream", run_dream)

    await cmd_dream(_ctx(loop, channel="telegram", chat="42", key="unified:default"))
    await loop.background.pop()

    assert not loop.said
    assert [(m.channel, m.chat_id, m.content) for m in loop.published] == [
        ("telegram", "42", say("dream.nothing"))]


async def test_a_second_one_does_not_start_while_the_first_runs(
    loop: _Loop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dream, "_IN_FLIGHT", {"nb:piante"})

    reply = await cmd_dream(_ctx(loop))

    assert reply.content == say("cmd.dream.already_running") and not loop.background


async def test_gardener_says_it_is_gone_instead_of_reaching_the_model(loop: _Loop) -> None:
    reply = await cmd_gardener(_ctx(loop))

    assert reply.content == say("cmd.gardener.gone")
