"""La chiusura di una conversazione: prima Dream, poi la compattazione.

L'ordine è la regola che questo file tiene: la compattazione taglia solo quel
che Dream ha già letto, per ogni posto allo stesso modo. Qui Dream è un gancio
finto (il suo lavoro è provato in ``test_dream_close.py``) e il compattatore
registra soltanto di essere stato chiamato.
"""

from __future__ import annotations

from collections.abc import Coroutine
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from jenny.agent.autocompact import AutoCompact
from jenny.session.manager import SessionManager

pytestmark = pytest.mark.usefixtures("_configure_jenny_workspace")


class _Consolidator:
    def __init__(self, result: str | None = "riassunto") -> None:
        self.compacted: list[str] = []
        self.result = result

    async def compact_idle_session(self, key: str, _suffix: int) -> str | None:
        self.compacted.append(key)
        return self.result


class _World:
    def __init__(self, root: Path, *, closes: bool = True) -> None:
        self.sessions = SessionManager(root)
        self.consolidator = _Consolidator()
        self.events: list[str] = []
        self.closes = closes
        self.auto = AutoCompact(
            self.sessions, self.consolidator,  # type: ignore[arg-type]
            session_ttl_minutes=15, close=self._close)
        self._pending: list[Coroutine[Any, Any, None]] = []

    async def _close(self, key: str) -> bool:
        self.events.append(f"dream {key}")
        return self.closes

    def quiet(self, key: str, *, minutes: int = 20) -> None:
        session = self.sessions.get_or_create(key)
        session.add_message("user", "ho rinvasato il ficus")
        session.updated_at = datetime.now() - timedelta(minutes=minutes)
        self.sessions.save(session)

    async def tick(self, active: tuple[str, ...] = ()) -> None:
        self.auto.check_expired(self._pending.append, active_session_keys=active)
        pending, self._pending = self._pending, []
        for coro in pending:
            await coro
        self.events.extend(f"compact {key}" for key in self.consolidator.compacted)
        self.consolidator.compacted.clear()


@pytest.fixture
def world(tmp_path: Path) -> _World:
    return _World(tmp_path)


async def test_a_quiet_conversation_is_tidied_and_then_compacted(world: _World) -> None:
    world.quiet("unified:default")

    await world.tick()

    assert world.events == ["dream unified:default", "compact unified:default"]


async def test_a_notebook_conversation_closes_like_the_main_one(world: _World) -> None:
    """Fino al 27/11/2026 la conversazione di un quaderno non si compattava mai
    per inattività: era l'unico posto in cui stava quel che vi si era detto."""
    world.quiet("project:piante")

    await world.tick()

    assert world.events == ["dream project:piante", "compact project:piante"]


async def test_what_dream_has_not_read_is_not_cut(tmp_path: Path) -> None:
    world = _World(tmp_path, closes=False)
    world.quiet("project:piante")

    await world.tick()
    await world.tick()

    # Una volta sola: dopo un rifiuto si aspetta, non si riprova a ogni giro.
    assert world.events == ["dream project:piante"]


async def test_a_live_conversation_is_left_alone(world: _World) -> None:
    world.quiet("unified:default", minutes=5)
    world.quiet("project:piante")

    await world.tick(active=("project:piante",))

    assert world.events == []


async def test_a_failed_compaction_waits_before_trying_again(world: _World) -> None:
    world.consolidator.result = None
    world.quiet("unified:default")

    await world.tick()
    await world.tick()

    assert world.events == ["dream unified:default", "compact unified:default"]


async def test_a_notebook_nobody_is_talking_in_gets_the_slow_round(
    world: _World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una nota di scheda, o un fatto arrivato dalla chat principale, aspettano
    in un quaderno che non ha una conversazione da chiudere: per quello c'è il
    giro lento. Lì Dream passa e non c'è niente da compattare."""
    monkeypatch.setattr(
        "jenny.agent.tools.journal.notebook_roots",
        lambda _workspace: {"orto": tmp_path / "wikis" / "orto"})

    await world.tick()
    assert world.events == []

    world.auto._last_notes_sweep -= world.auto._NOTES_SWEEP_INTERVAL_S + 1
    await world.tick()

    # La chat principale è un posto come gli altri: il suo registro può avere
    # righe nuove anche senza una conversazione che si chiude.
    assert world.events == ["dream unified:default", "dream project:orto"]


async def test_without_a_close_hook_it_only_compacts(tmp_path: Path) -> None:
    sessions = SessionManager(tmp_path)
    consolidator = _Consolidator()
    auto = AutoCompact(sessions, consolidator, session_ttl_minutes=15)  # type: ignore[arg-type]
    session = sessions.get_or_create("unified:default")
    session.add_message("user", "ciao")
    session.updated_at = datetime.now() - timedelta(minutes=20)
    sessions.save(session)
    pending: list[Any] = []

    auto.check_expired(pending.append)
    for coro in pending:
        await coro

    assert consolidator.compacted == ["unified:default"]
    assert auto.busy_session_keys() == ()


async def test_a_conversation_that_did_not_change_is_not_closed_again(world: _World) -> None:
    """Senza, ogni sessione ferma verrebbe ricaricata e ricompattata a vuoto a
    ogni scadenza, per sempre: una per quaderno, quattro volte l'ora."""
    world.quiet("project:piante")
    await world.tick()
    world.events.clear()

    await world.tick()
    assert world.events == []

    world.quiet("project:piante")
    await world.tick()
    assert world.events == ["dream project:piante", "compact project:piante"]


async def test_the_slow_round_looks_at_a_settled_conversation_too(world: _World) -> None:
    """Una nota di scheda arriva in un quaderno la cui conversazione è ferma e
    già chiusa: la trova il giro lento, e lì non si compatta niente."""
    world.quiet("project:piante")
    await world.tick()
    world.events.clear()

    world.auto._last_notes_sweep -= world.auto._NOTES_SWEEP_INTERVAL_S + 1
    await world.tick()

    assert world.events == ["dream unified:default", "dream project:piante"]


async def test_a_backlog_of_expired_chats_closes_one_at_a_time_and_a_few_an_hour(
    world: _World,
) -> None:
    """Il primo avvio dopo un aggiornamento trova tutte le chat ferme da tempo
    scadute insieme: sui dati di un telefono vero dodici quaderni si sono
    compattati nel primo minuto. Ora una per giro, e non più di poche l'ora."""
    for n in range(10):
        world.quiet(f"project:quaderno-{n:02d}")

    await world.tick()
    assert [e for e in world.events if e.startswith("compact")] == ["compact project:quaderno-00"]

    for _ in range(12):
        await world.tick()

    done = [e for e in world.events if e.startswith("compact")]
    assert len(done) == world.auto._CLOSES_PER_HOUR
    assert len(set(done)) == len(done), "nessuna due volte"
