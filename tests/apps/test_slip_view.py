"""I dati di una schedina: ogni blocco porta quel che la casa disegna, da leggere."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jenny.apps.manifest import load_app
from jenny.apps.slip_view import slip_view

NOW = datetime(2026, 10, 8, 12, 0, tzinfo=timezone.utc)  # un giovedi'


def _app(tmp_path: Path, manifest: dict, data: dict[str, list[dict]], run: str | None = None):
    d = tmp_path / "apps" / "x"
    (d / "data").mkdir(parents=True)
    (d / "app.json").write_text(json.dumps({"format": 3, "name": "X", "description": "x", **manifest}))
    if run:
        (d / "run.py").write_text(run)
    for name, rows in data.items():
        (d / "data" / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    app = load_app(d)
    assert not app.broken, app.error
    return app


def _ts(days=0, hours=0):
    return (NOW - timedelta(days=days, hours=hours)).isoformat(timespec="seconds")


SPESA = {
    "data": {"items": {"fields": {"what": {"type": "string"}, "done": {"type": "boolean"}},
                       "ops": {"update": "Tick", "delete": "Clear the ticked"}}},
    "components": [{"id": "lista", "name": {"it": "Da comprare", "en": "To buy"},
                    "opens": "lista", "collection": "items",
                    "meta": {"count": True, "where": {"done": False}, "label": "da comprare"},
                    "blocks": [
                        {"kind": "table", "where": {"done": False}, "max": 3,
                         "columns": {"what": {"label": "Cosa"}}}]},
                   {"id": "fatto", "name": "Fatto", "collection": "items",
                    "blocks": [{"kind": "table", "where": {"done": True}, "max": 2,
                                "columns": {"what": {"label": "Cosa"}}}]}],
}


def test_a_component_reads_its_own_blocks_and_says_what_it_opens(tmp_path: Path,
                                                                  monkeypatch) -> None:
    items = [{"id": f"i{n}", "ts": _ts(hours=n), "what": w, "done": d}
             for n, (w, d) in enumerate([("Caffè", True), ("Latte", False), ("Uova", False),
                                         ("Pane", False), ("Sale", False)])]
    app = _app(tmp_path, SPESA, {"items": items})
    view = slip_view(tmp_path, app, {}, now=NOW)
    # Il primo componente, senza dire quale; il nome nella lingua dell'utente.
    assert (view["id"], view["title"], view["opens"]) == ("lista", "To buy", "lista")
    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")
    assert slip_view(tmp_path, app, {}, now=NOW)["title"] == "Da comprare"
    assert view["size"] == "M" and view["meta"] == {"value": 4, "label": "da comprare"}
    (table,) = view["blocks"]
    assert table["kind"] == "table"
    assert [r["what"] for r in table["items"]] == ["Latte", "Uova", "Pane"]
    assert table["more"] == 1
    done = slip_view(tmp_path, app, {}, now=NOW, component="fatto")
    assert (done["id"], done["title"], done["opens"]) == ("fatto", "Fatto", None)
    assert slip_view(tmp_path, app, {}, now=NOW, component="nessuno") == {}


def test_a_reader_strip_follows_its_series(tmp_path: Path) -> None:
    manifest = {
        "functions": {"leggi": {"description": "r", "every": 30}},
        "state": {"key": "sensor", "fields": {
            "sensor": {"label": "Sensore", "type": "text"},
            "umidita": {"label": "Umidità", "type": "number", "unit": "%"},
            "online": {"label": "Online", "type": "bool"}}},
        "components": [{"id": "main", "name": "Main", "params": {"sensor": {"type": "string"}}, "where": {"sensor": "$sensor"},
                    "alarm": {"field": "umidita", "op": "<", "value": 20},
                    "blocks": [{"kind": "value", "field": "umidita", "unit": "%"},
                               {"kind": "chart", "field": "umidita", "days": 7},
                               {"kind": "status", "online": "online"}]}],
    }
    # Le letture fresche (ogni 30 minuti: ferma dopo 90), e due giorni di storia.
    readings = [{"id": f"r{n}", "ts": _ts(days=d, hours=h), "sensor": s, "umidita": v,
                 "online": n == 0}
                for n, (s, v, d, h) in enumerate([("acero", 38, 0, 0), ("monstera", 17, 0, 1),
                                                   ("acero", 41, 1, 0), ("acero", 44, 2, 0)])]
    app = _app(tmp_path, manifest, {"readings": readings}, run="def leggi(ctx):\n    return {}\n")
    view = slip_view(tmp_path, app, {"sensor": "acero"}, now=NOW)
    value, chart, status = view["blocks"]
    assert value["value"] == 38 and value["unit"] == "%"
    assert chart["points"] == [44, 41, 38] and chart["band"] == {"op": "<", "value": 20}
    assert status["online"] is True and view["state"] == "ok"
    # Nessun dato in alto dichiarato: la casa ci mette lo stato.
    assert view["meta"] is None and view["at"]
    other = slip_view(tmp_path, app, {"sensor": "monstera"}, now=NOW)
    assert other["blocks"][0]["value"] == 17 and other["state"] == "alarm"


def test_an_alarm_tests_its_own_field_not_the_one_shown(tmp_path: Path) -> None:
    """Il caso del Titan (07/10/2026): la striscia mostra l'umidità e l'allarme
    guarda ``online``. Prima si confrontava l'umidità con ``false``, mai vero:
    il sensore muto restava verde."""
    manifest = {
        "functions": {"leggi": {"description": "r", "every": 30}},
        "state": {"fields": {
            "umidita": {"label": "Umidità", "type": "number", "unit": "%"},
            "online": {"label": "Online", "type": "bool"}}},
        "components": [{"id": "main", "name": "Main", "alarm": {"field": "online", "op": "==", "value": False},
                    "staleAfterMinutes": 120,
                    "blocks": [{"kind": "value", "field": "umidita", "unit": "%"},
                               {"kind": "status", "online": "online"}]}],
    }
    run = "def leggi(ctx):\n    return {}\n"
    muto = [{"id": "r0", "ts": _ts(), "umidita": 33, "online": False}]
    view = slip_view(tmp_path, _app(tmp_path, manifest, {"readings": muto}, run=run), {}, now=NOW)
    assert view["state"] == "alarm" and view["blocks"][1]["online"] is False
    vivo = [{"id": "r0", "ts": _ts(), "umidita": 33, "online": True}]
    view = slip_view(tmp_path / "b", _app(tmp_path / "b", manifest, {"readings": vivo}, run=run),
                     {}, now=NOW)
    assert view["state"] == "ok"


def test_portfolio_bars_and_numbers(tmp_path: Path) -> None:
    manifest = {"components": [{"id": "main", "name": "Main", "collection": "totali", "blocks": [
        {"kind": "value", "field": "totale", "unit": "€", "delta": "rendimento", "deltaUnit": "%"},
        {"kind": "bars", "collection": "posizioni", "label": "ticker", "value": "valore",
         "weight": "peso", "target": "target", "unit": "€", "max": 2}]}]}
    data = {"totali": [{"id": "t", "ts": _ts(), "totale": 12430, "rendimento": 14.9}],
            "posizioni": [{"id": t, "ts": _ts(), "ticker": t, "valore": v, "peso": p, "target": g}
                          for t, v, p, g in [("VWCE", 5827, 46.9, 50), ("SWDA", 4074, 32.8, 30),
                                             ("AGGH", 2529, 20.3, 20)]]}
    view = slip_view(tmp_path, _app(tmp_path, manifest, data), {}, now=NOW)
    value, bars = view["blocks"]
    assert (value["value"], value["delta"], value["deltaUnit"]) == (12430, 14.9, "%")
    assert bars["rows"] == 2
    assert [r["label"] for r in bars["items"]] == ["VWCE", "SWDA"] and bars["more"] == 1
    assert bars["items"][0]["weight"] == 46.9 and bars["items"][0]["target"] == 50
    assert view["size"] == "M"


def test_time_blocks_week_month_events(tmp_path: Path) -> None:
    manifest = {"components": [{"id": "main", "name": "Main", "collection": "fatti", "blocks": [
        {"kind": "week", "date": "ts"},
        {"kind": "events", "collection": "scadenze", "date": "quando", "text": "cosa", "max": 1},
        {"kind": "month", "collection": "scadenze", "date": "quando",
         "alarmWhere": {"urgente": True}}]}]}
    data = {"fatti": [{"id": "a", "ts": _ts(days=1)}, {"id": "b", "ts": _ts(days=3)}],
            "scadenze": [{"id": "s1", "ts": _ts(), "quando": "2026-10-16", "cosa": "F24",
                          "urgente": True},
                         {"id": "s2", "ts": _ts(), "quando": "2026-10-30", "cosa": "730"},
                         {"id": "s3", "ts": _ts(), "quando": "2026-10-31", "cosa": "IMU"},
                         {"id": "s0", "ts": _ts(), "quando": "2026-10-01", "cosa": "passata"}]}
    view = slip_view(tmp_path, _app(tmp_path, manifest, data), {}, now=NOW)
    week, events, month = view["blocks"]
    assert view["size"] == "XL"
    assert [d["done"] for d in week["days"]] == [True, False, True, False, False, False, False]
    assert week["today"] == 3
    assert [r["text"] for r in events["items"]] == ["F24"] and events["more"] == 2
    assert events["items"][0]["days"] == 8
    assert month["days"] == [1, 16, 30, 31] and month["alarm"] == [16] and month["today"] == 8


def test_a_note_reads_the_last_record(tmp_path: Path) -> None:
    manifest = {
        "data": {"vite": {"ops": ["add", "update"]}},
        "components": [{"id": "main", "name": "Main", "collection": "vite", "blocks": [
            {"kind": "note", "field": "nota", "lines": 1}]}],
    }
    data = {"vite": [{"id": "v", "ts": _ts(), "tu": 20, "nota": "partita 3"}]}
    view = slip_view(tmp_path, _app(tmp_path, manifest, data), {}, now=NOW)
    (note,) = view["blocks"]
    assert note["text"] == "partita 3"


def test_an_app_without_blocks_has_no_strip(tmp_path: Path) -> None:
    app = _app(tmp_path, {}, {})
    assert slip_view(tmp_path, app, {}, now=NOW) == {}


def test_a_notebook_app_strip_reads_the_rows_of_its_notebook(tmp_path: Path) -> None:
    # Com'era l'app nata nel quaderno «Garden» sull'emulatore: la striscia andava
    # in errore e la bacheca intera non si leggeva più.
    manifest = {
        "lives": "notebook",
        "data": {"acqua": {"fields": {"pianta": {"type": "string"}}, "ops": ["add"]}},
        "components": [{"id": "main", "name": "Main", "collection": "acqua", "blocks": [
            {"kind": "table", "collection": "acqua", "max": 3,
             "columns": {"pianta": {"label": "Pianta"}, "quando": {"label": "Quando"}}}]}],
    }
    app = _app(tmp_path, manifest, {})
    for name, pianta in (("Garden", "pomodori"), ("Balcone", "basilico")):
        home = tmp_path / "wikis" / name / "apps" / "x" / "data"
        home.mkdir(parents=True)
        (home / "acqua.jsonl").write_text(json.dumps(
            {"id": "a1", "ts": _ts(), "pianta": pianta, "quando": "oggi"}) + "\n")
    view = slip_view(tmp_path, app, {"notebook": "Garden"}, now=NOW)
    (table,) = view["blocks"]
    assert "pomodori" in json.dumps(table) and "basilico" not in json.dumps(table)
