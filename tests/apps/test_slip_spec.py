"""I componenti di un'app nel manifest: blocchi, taglia, errori che si leggono."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.apps.manifest import load_app
from jenny.apps.slip_spec import size_for

SPESA_DATA = {"items": {
    "fields": {"what": {"type": "string"}, "done": {"type": "boolean"}}, "required": ["what"],
    "ops": ["add", "update", "delete"]}}
PORTFOLIO_DATA = {"posizioni": {"ops": ["query"]}}


def _app(tmp_path: Path, manifest: dict, run: str | None = None):
    d = tmp_path / "apps" / "x"
    d.mkdir(parents=True)
    (d / "app.json").write_text(json.dumps({"format": 3, "name": "X", "description": "x", **manifest}))
    if run:
        (d / "run.py").write_text(run)
    return load_app(d)


def test_sizes_follow_the_rows() -> None:
    assert [size_for(n) for n in (1, 2, 3, 4, 6, 7, 9, 10)] == \
        ["S", "S", "M", "M", "L", "XL", "XL", None]


def test_a_shopping_list_component(tmp_path: Path) -> None:
    app = _app(tmp_path, {"data": SPESA_DATA, "components": [{"id": "lista", "name": "To buy",
        "opens": "lista", "collection": "items",
        "meta": {"count": True, "where": {"done": False}, "label": "to buy"},
        "blocks": [
            {"kind": "table", "where": {"done": False}, "columns": {"what": {"label": "What"}},
             "max": 4},
        ]}]})
    assert not app.broken, app.error
    comp = app.manifest.components[0]
    assert (comp.id, comp.name, comp.opens) == ("lista", "To buy", "lista")
    s = app.manifest.section
    assert s is comp.section
    assert s.size == "M" and [b["kind"] for b in s.blocks] == ["table"]
    assert s.blocks[0]["rows"] == 4
    assert s.meta == {"count": True, "where": {"done": False}, "collection": "items",
                      "label": "to buy"}
    # Senza un campo da mostrare, il riassunto conta i record.
    assert s.aggregate == "count"


@pytest.mark.parametrize("kind", ["checklist", "buttons", "switches", "counter"])
def test_a_control_is_not_a_block(tmp_path: Path, kind: str) -> None:
    """Fuori dall'app si legge e basta: un controllo vive nello schermo dell'app."""
    app = _app(tmp_path, {"data": SPESA_DATA, "components": [{"id": "main", "name": "Main",
        "collection": "items", "blocks": [{"kind": kind}]}]})
    assert app.broken and "is a control" in app.error and "screen" in app.error


def test_components_have_unique_ids_and_a_page(tmp_path: Path) -> None:
    one = {"id": "a", "name": "A", "collection": "items", "blocks": [
        {"kind": "table", "columns": {"what": {}}}]}
    app = _app(tmp_path / "d", {"data": SPESA_DATA, "components": [one, dict(one)]})
    assert app.broken and "two components are called 'a'" in app.error
    app = _app(tmp_path / "p", {"data": SPESA_DATA, "components": [dict(one, opens="Due Pagine")]})
    assert app.broken and "opens must be the name of a page" in app.error
    app = _app(tmp_path / "n", {"data": SPESA_DATA, "components": [{**one, "name": {"it": "Lista",
                                                                                   "en": "List"}}]})
    assert not app.broken, app.error
    assert app.manifest.components[0].name == {"it": "Lista", "en": "List"}


def test_a_reader_strip_checks_the_reader_fields(tmp_path: Path) -> None:
    state = {"fields": {"totale": {"label": "Totale", "type": "number", "unit": "€"},
                                      "rendimento": {"label": "Dall'inizio", "type": "number",
                                                     "unit": "%"},
                                      "online": {"label": "Online", "type": "bool"}}}
    good = {"functions": {"leggi": {"description": "r", "every": 30}}, "state": state,
            "components": [{"id": "main", "name": "Main", "blocks": [
        {"kind": "value", "field": "totale", "unit": "€", "delta": "rendimento", "deltaUnit": "%"},
        {"kind": "chart", "field": "totale", "days": 14},
        {"kind": "status", "online": "online"}]}]}
    app = _app(tmp_path, good, run="def leggi(ctx):\n    return {}\n")
    assert not app.broken, app.error
    s = app.manifest.section
    assert (s.size, s.field, s.collection) == ("L", "totale", "readings")  # 2 + 2 + 1 righe
    bad = json.loads(json.dumps(good))
    bad["components"][0]["blocks"][1]["field"] = "online"
    app = _app(tmp_path / "b", bad, run="def leggi(ctx):\n    return {}\n")
    assert app.broken and "'online' is a bool field, needs number" in app.error


@pytest.mark.parametrize(("blocks", "fragment"), [
    ([{"kind": "graph", "field": "x"}], "blocks[0].kind must be one of"),
    ([{"kind": "table", "columns": {"a": {}, "b": {}, "c": {}, "d": {}}}], "1 to 3 field names"),
    ([{"kind": "table", "columns": {"what": {}}, "max": 9}], "max must be between 1 and 5"),
    ([{"kind": "table", "columns": {"what": {}}, "max": 5},
      {"kind": "table", "columns": {"what": {}}, "max": 5}], "a strip holds at most 9"),
    ([{"kind": "value", "field": "x"}] * 5, "1 to 4 blocks"),
])
def test_a_bad_block_breaks_the_app_with_a_readable_error(tmp_path: Path, blocks, fragment) -> None:
    app = _app(tmp_path, {"data": SPESA_DATA,
                          "components": [{"id": "main", "name": "Main", "collection": "items", "blocks": blocks}]})
    assert app.broken and fragment in app.error, app.error


def test_a_month_is_always_xl(tmp_path: Path) -> None:
    app = _app(tmp_path, {"data": SPESA_DATA, "components": [{"id": "main", "name": "Main", "collection": "items", "blocks": [{"kind": "month", "date": "ts"}]}]})
    assert not app.broken, app.error
    assert app.manifest.section.size == "XL"


def test_the_short_shapes_become_blocks(tmp_path: Path) -> None:
    lista = _app(tmp_path / "l", {"data": SPESA_DATA, "components": [{"id": "main", "name": "Main", "collection": "items", "view": "list", "where": {"done": False}, "label": "to buy",
        "columns": {"what": {"label": "What"}}}]})
    s = lista.manifest.section
    assert [b["kind"] for b in s.blocks] == ["table"] and s.size == "L"
    assert s.meta["count"] is True and s.meta["label"] == "to buy"
    valore = _app(tmp_path / "v", {"data": PORTFOLIO_DATA, "components": [{"id": "main", "name": "Main", "collection": "posizioni", "field": "totale", "unit": "€", "trendDays": 7}]})
    s = valore.manifest.section
    assert [b["kind"] for b in s.blocks] == ["value"] and s.size == "S"
    assert s.blocks[0]["trend"] is True
