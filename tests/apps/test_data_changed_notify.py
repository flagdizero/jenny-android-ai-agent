"""Una scrittura dallo schermo e un lettore che ricalcola avvisano la WebUI.

Sul telefono (06/10/2026) la polaroid del portafoglio restava al valore di
prima finché non si riapriva Jenny: l'avviso partiva solo quando era il tool
di Jenny a scrivere.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.apps.executor import call_function
from jenny.apps.functions import refresh
from jenny.runtime import ui_events

LIST = {
    "format": 3, "name": "Spesa", "description": "x",
    "data": {"items": {"fields": {"what": {"type": "string"}}, "ops": ["add"]}},
    "components": [{"id": "main", "name": "Main", "collection": "items", "view": "list", "columns": {"what": {"label": "What"}}}],
}
TOTAL = {
    "format": 3, "name": "Portafoglio", "description": "x",
    "functions": {"conta": {"description": "Total", "every": 60}},
    "state": {"fields": {"totale": {"label": "Totale", "type": "number"}}},
    "components": [{"id": "main", "name": "Main", "primary": "totale"}],
}


@pytest.fixture
def heard(monkeypatch) -> list[str]:
    out: list[str] = []

    async def note(event: dict) -> None:
        if event.get("_app_data_changed"):
            out.append(event["app_slug"])

    ui_events.set_publisher(note)
    yield out
    ui_events.set_publisher(None)


def _app(ws: Path, slug: str, manifest: dict, run: str | None = None) -> None:
    d = ws / "apps" / slug
    d.mkdir(parents=True)
    (d / "app.json").write_text(json.dumps(manifest))
    if run:
        (d / "run.py").write_text(run)


async def test_a_write_from_the_screen_is_announced(tmp_path: Path, heard) -> None:
    _app(tmp_path, "spesa", LIST)
    await call_function(tmp_path, "spesa", "items.add", {"what": "latte"})
    assert heard == ["spesa"]


async def test_a_reader_that_recomputes_is_announced(tmp_path: Path, heard) -> None:
    _app(tmp_path, "portafoglio", TOTAL,
         run="def conta(ctx):\n    return {'state': {'totale': 12430}}\n")
    state = await refresh(tmp_path, "portafoglio", force=True)
    assert state and state["status"] == "ok"
    assert heard == ["portafoglio"]


SUM = {
    "format": 3, "name": "Conto", "description": "x",
    "data": {"ops": {"fields": {"amount": {"type": "integer"}}, "ops": ["add"]}},
    "functions": {"somma": {"description": "Total", "on": ["write"]}},
    "state": {"fields": {"total": {"label": "Total", "type": "number"}}},
    "components": [{"id": "main", "name": "Main", "primary": "total"}],
}


async def test_reading_right_after_a_write_waits_for_the_recompute(tmp_path: Path,
                                                                  heard) -> None:
    """Il diario di «Come sto» salvava un questionario e chiedeva il punteggio nello stesso
    turno: il ricalcolo non era ancora partito, e il modello se lo calcolava da sé."""
    _app(tmp_path, "conto", SUM,
         run="def somma(ctx):\n"
             "    return {'state': {'total': sum(r['amount'] for r in ctx.data('ops'))}}\n")
    await call_function(tmp_path, "conto", "ops.add", {"amount": 7})
    out = await call_function(tmp_path, "conto", "state.query", {})
    rows = out.get("records") or out.get("items") or []
    assert rows and rows[-1]["total"] == 7, out
