"""Le app che sentono i turni del quaderno e dicono una riga a Jenny (``on``/``tell``).

Nato dalla seduta di «Come sto» sul Titan (02/12/2026): «finisce dopo circa venti scambi»
era lasciato al modello, che non conta, e la seduta non finiva mai. Il conto lo fa il
codice di un'app (una sua funzione gira a ogni turno e vede ``ctx.events``); Jenny legge
la riga che quella torna in ``tell`` (``jenny/apps/tell.py``). Qui: il manifest, il
registro, chi viene avvisato, cosa vede la funzione, la riga che arriva al turno, e un
job che non conta.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.apps import events, tell, turns
from jenny.apps.data_home import read_rows
from jenny.apps.manifest import _parse_manifest, find_app
from jenny.board.place import place_app

COUNTER = {
    "format": 3,
    "name": "Contatore",
    "description": "Conta i turni",
    "lives": "notebook",
    "data": {"starts": {"fields": {"note": {"type": "string"}}, "ops": ["add"]}},
    "functions": {"conta": {"description": "Counts the turns of the session",
                            "every": 1440, "on": ["turn", "write"]}},
    "state": {"fields": {"n": {"label": "Turni", "type": "number"}}},
    "components": [{"id": "main", "name": "Main", "primary": "n"}],
}
RUN = (
    "def conta(ctx):\n"
    "    starts = ctx.data('starts').all()\n"
    "    since = starts[-1]['ts'] if starts else None\n"
    "    n = len(ctx.events('turn', since))\n"
    "    return {'state': {'n': n}, 'tell': f'turn {n} of the session' if starts else ''}\n"
)


def _notebook(ws: Path, name: str, *, place: bool = True) -> Path:
    root = ws / "wikis" / name
    (root / "wiki").mkdir(parents=True)
    (root / "raw" / "journal").mkdir(parents=True)
    if place:
        place_app(root, "contatore", workspace=ws)
    return root


@pytest.fixture
def ws(tmp_path: Path, monkeypatch) -> Path:
    app_dir = tmp_path / "apps" / "contatore"
    (app_dir / "data").mkdir(parents=True)
    (app_dir / "app.json").write_text(json.dumps(COUNTER), encoding="utf-8")
    (app_dir / "run.py").write_text(RUN, encoding="utf-8")
    _notebook(tmp_path, "come-sto")
    _notebook(tmp_path, "altro", place=False)
    monkeypatch.setattr("jenny.config.paths.get_workspace_path", lambda: tmp_path)
    return tmp_path


# ── il manifest ──────────────────────────────────────────────────────────────


def _fn(**change):
    manifest = json.loads(json.dumps(COUNTER))
    manifest["functions"]["conta"].update(change)
    return manifest


def test_on_is_read() -> None:
    m = _parse_manifest(COUNTER, strict=True)
    assert m.function("conta").on == ("turn", "write")
    assert [f.name for f in m.listening("turn")] == ["conta"]


@pytest.mark.parametrize(("change", "message"), [
    ({"on": ["phase-of-the-moon"]}, "unknown event"),
    ({"on": "turn"}, "list of event names"),
])
def test_what_is_refused(change: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _parse_manifest(_fn(**change), strict=True)


def test_a_function_without_on_listens_to_nothing() -> None:
    plain = _fn()
    del plain["functions"]["conta"]["on"]
    m = _parse_manifest(plain, strict=True)
    assert m.function("conta").on == () and m.listening("turn") == []


# ── il registro ──────────────────────────────────────────────────────────────


def test_the_log_keeps_the_last_rows_and_filters(ws: Path, monkeypatch) -> None:
    monkeypatch.setattr(events, "MAX_EVENTS", 5)
    for _ in range(8):
        assert events.record(ws, "come-sto", "turn")
    rows = (ws / "wikis/come-sto/.jenny" / events.EVENTS_FILE).read_text().splitlines()
    assert len(rows) == 5
    assert all(set(json.loads(r)) == {"kind", "at"} for r in rows), "un tipo e un'ora, nient'altro"
    assert len(events.events(ws, "come-sto", "turn")) == 5
    assert events.events(ws, "come-sto", "turn", since="2999-01-01T00:00:00+00:00") == []
    assert events.events(ws, None, "turn") == []
    assert not events.record(ws, "non-c-e", "turn")
    with pytest.raises(ValueError):
        events.record(ws, "come-sto", "nope")


def test_only_placed_apps_that_listen_are_told(ws: Path) -> None:
    assert events.listeners(ws, "come-sto", "turn") == ["contatore"]
    assert events.listeners(ws, "altro", "turn") == []


# ── la funzione vede i turni, Jenny legge la sua frase ────────────────────────


async def test_three_turns_are_counted_and_told(ws: Path) -> None:
    from jenny.apps import functions
    from jenny.apps.executor import call_function

    await call_function(ws, "contatore", "starts.add", {"note": "via"}, notebook="come-sto")
    await functions.settle_notebook(ws, "come-sto")
    for _ in range(3):
        turns.turn_ended(ws, "project:come-sto", {})
        await turns.settle(ws, "project:come-sto")
    app = find_app(ws, "contatore")
    assert read_rows(ws, app, "readings", "come-sto")[-1]["n"] == 3
    lines = turns.runtime_lines(ws, "project:come-sto")
    assert lines == ["[App «Contatore», not the user] turn 3 of the session"]
    # Un job del quaderno vede la stessa riga, ma non conta come scambio.
    turns.turn_ended(ws, "project:come-sto", {"_cron_trigger": {"kind": "cron"}})
    await turns.settle(ws, "project:come-sto")
    assert read_rows(ws, app, "readings", "come-sto")[-1]["n"] == 3
    assert turns.runtime_lines(ws, "cron:nb:come-sto/sera") == lines
    # Fuori dal quaderno dove è posata, niente.
    assert turns.runtime_lines(ws, "project:altro") == []
    assert turns.runtime_lines(ws, "unified:default") == []


async def test_an_empty_line_says_nothing_and_a_long_one_is_cut(ws: Path, monkeypatch) -> None:
    from jenny.apps import functions

    await functions.refresh(ws, "contatore", force=True, notebook="come-sto")
    assert tell.tell_lines(ws, "come-sto") == [], "nessuna seduta: Jenny non legge niente"
    (ws / "apps/contatore/run.py").write_text(
        "def conta(ctx):\n    return {'state': {'n': 0}, 'tell': 'x' * 1000}\n", encoding="utf-8")
    await functions.refresh(ws, "contatore", force=True, notebook="come-sto")
    (line,) = tell.tell_lines(ws, "come-sto")
    # La riga non va oltre MAX_TELL.
    assert line.count("x") == tell.MAX_TELL
    assert len(line) <= tell.MAX_TELL + len("[App «Contatore», not the user] ")


def test_a_broken_app_does_not_break_the_turn(ws: Path) -> None:
    (ws / "apps/contatore/app.json").write_text("{not json", encoding="utf-8")
    turns.turn_ended(ws, "project:come-sto", {})
    assert turns.runtime_lines(ws, "project:come-sto") == []
