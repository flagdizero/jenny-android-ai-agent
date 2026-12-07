"""Un'app che vive in un quaderno (``"lives": "notebook"``): i suoi dati stanno nel quaderno.

Il codice è uno, in ``apps/<slug>/``; i dati di ogni quaderno stanno in
``wikis/<nome>/apps/<slug>/data/``. Così due quaderni con la stessa app sono due cose,
cancellare un quaderno porta via i suoi dati e rinominarlo se li porta dietro. Quel che
arriva con l'app (una collezione che nessuna funzione scrive) è condiviso e in sola lettura.
Fuori da un quaderno dove è posata, l'app non si usa — nemmeno per leggere.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from jenny.apps.data_home import collection_dir, notebooks_with, read_rows
from jenny.apps.executor import AppFunctionError, call_function
from jenny.apps.manifest import _parse_manifest, find_app, function_signature
from jenny.board.place import place_app

MANIFEST = {
    "format": 3,
    "name": "Corso",
    "description": "Un corso",
    "lives": "notebook",
    "data": {
        "progress": {"fields": {"box": {"type": "integer"}}, "ops": ["set", "query", "delete"]},
        "units": {"ops": ["query"]},
    },
}


def _notebook(ws: Path, name: str, *, place: bool = True) -> Path:
    root = ws / "wikis" / name
    (root / "wiki").mkdir(parents=True)
    (root / "raw" / "journal").mkdir(parents=True)
    if place:
        place_app(root, "corso", workspace=ws)
    return root


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    app_dir = tmp_path / "apps" / "corso"
    (app_dir / "data").mkdir(parents=True)
    (app_dir / "app.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    (app_dir / "data" / "units.jsonl").write_text('{"id": "u1", "n": 1}\n', encoding="utf-8")
    for name in ("tedesco-a", "tedesco-b"):
        _notebook(tmp_path, name)
    return tmp_path


def test_lives_is_checked() -> None:
    assert _parse_manifest(MANIFEST, strict=True).lives == "notebook"
    assert _parse_manifest({**MANIFEST, "lives": "general"}, strict=True).lives == "general"
    with pytest.raises(ValueError, match="lives"):
        _parse_manifest({**MANIFEST, "lives": "everywhere"}, strict=True)


def test_the_notebook_is_never_a_parameter() -> None:
    save = _parse_manifest(MANIFEST, strict=True).function("progress.set")
    assert function_signature(save) == "progress.set(id, box?)"


async def test_the_data_are_in_the_notebook_and_two_notebooks_do_not_meet(ws) -> None:
    await call_function(ws, "corso", "progress.set", {"id": "w1", "box": 1}, notebook="tedesco-a")
    await call_function(ws, "corso", "progress.set", {"id": "w1", "box": 5}, notebook="tedesco-b")
    await call_function(ws, "corso", "progress.set", {"id": "w1", "box": 2}, notebook="tedesco-a")
    assert (ws / "wikis" / "tedesco-a" / "apps" / "corso" / "data" / "progress.jsonl").is_file()
    assert not (ws / "apps" / "corso" / "data" / "progress.jsonl").exists()
    a = await call_function(ws, "corso", "progress.query", {}, notebook="tedesco-a")
    b = await call_function(ws, "corso", "progress.query", {}, notebook="tedesco-b")
    assert [(r["id"], r["box"]) for r in a["records"]] == [("w1", 2)]
    assert [(r["id"], r["box"]) for r in b["records"]] == [("w1", 5)]
    await call_function(ws, "corso", "progress.delete", {"id": "w1"}, notebook="tedesco-b")
    assert (await call_function(ws, "corso", "progress.query", {}, notebook="tedesco-a"))["count"] == 1


async def test_a_notebook_given_by_who_calls_is_refused(ws) -> None:
    """Il quaderno è quello del turno o della schermata: nessuno lo passa a mano."""
    with pytest.raises(AppFunctionError, match="unknown params: notebook"):
        await call_function(ws, "corso", "progress.set",
                            {"id": "w1", "box": 1, "notebook": "tedesco-b"}, notebook="tedesco-a")
    assert (await call_function(ws, "corso", "progress.query", {}, notebook="tedesco-b"))["count"] == 0


async def test_what_comes_with_the_app_is_shared_and_read_only(ws) -> None:
    assert (await call_function(ws, "corso", "units.query", {}, notebook="tedesco-a"))["count"] == 1
    app = find_app(ws, "corso")
    assert collection_dir(ws, app, "units", "tedesco-a") == app.dir
    assert collection_dir(ws, app, "progress", "tedesco-a") == (
        ws / "wikis" / "tedesco-a" / "apps" / "corso").resolve()


async def test_outside_a_notebook_where_it_is_placed_it_is_refused_even_to_read(ws) -> None:
    _notebook(ws, "orto", place=False)
    for where in (None, "orto"):
        for action in ("progress.query", "units.query"):
            with pytest.raises(AppFunctionError) as err:
                await call_function(ws, "corso", action, {}, notebook=where)
            assert err.value.status == 409 and "tedesco-a" in str(err.value)


async def test_deleting_takes_the_data_and_renaming_keeps_them(ws) -> None:
    await call_function(ws, "corso", "progress.set", {"id": "w1", "box": 3}, notebook="tedesco-a")
    shutil.rmtree(ws / "wikis" / "tedesco-a")
    _notebook(ws, "tedesco-a")
    assert (await call_function(ws, "corso", "progress.query", {}, notebook="tedesco-a"))["count"] == 0

    await call_function(ws, "corso", "progress.set", {"id": "w2", "box": 4}, notebook="tedesco-b")
    (ws / "wikis" / "tedesco-b").rename(ws / "wikis" / "deutsch")
    rows = (await call_function(ws, "corso", "progress.query", {}, notebook="deutsch"))["records"]
    assert [(r["id"], r["box"]) for r in rows] == [("w2", 4)]
    # Le righe portano il nome di adesso: un filtro ``$notebook`` le trova.
    assert read_rows(ws, find_app(ws, "corso"), "progress", "deutsch")[0]["notebook"] == "deutsch"


def test_a_summary_may_filter_on_the_boards_notebook_without_declaring_it() -> None:
    manifest = {**MANIFEST, "components": [{"id": "main", "name": "Main", "collection": "progress", "where": {"notebook": "$notebook"},
                                        "meta": {"count": True, "label": "parole"},
                                        "blocks": [{"kind": "numbers", "items": [
                                            {"count": True, "label": "parole"}]}]}]}
    assert _parse_manifest(manifest, strict=True).section is not None


async def test_the_board_strip_counts_only_its_notebook(ws) -> None:
    from jenny.apps.summary_view import summary_view

    manifest = {**MANIFEST, "components": [{"id": "main", "name": "Main", "collection": "progress", "aggregate": "count",
                                        "where": {"notebook": "$notebook"}}]}
    (ws / "apps" / "corso" / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
    await call_function(ws, "corso", "progress.set", {"id": "w1", "box": 1}, notebook="tedesco-a")
    await call_function(ws, "corso", "progress.set", {"id": "w2", "box": 1}, notebook="tedesco-a")
    await call_function(ws, "corso", "progress.set", {"id": "w1", "box": 1}, notebook="tedesco-b")
    app = find_app(ws, "corso")
    assert summary_view(ws, app, {"notebook": "tedesco-a"})["value"] == 2
    assert summary_view(ws, app, {"notebook": "tedesco-b"})["value"] == 1
    assert summary_view(ws, app, {})["value"] == 0


def test_the_notebooks_of_an_app(ws) -> None:
    _notebook(ws, "orto", place=False)
    assert notebooks_with(ws, "corso") == ["tedesco-a", "tedesco-b"]


async def test_the_screen_route_accepts_only_a_notebook_where_the_app_is_placed(ws):
    from jenny.webui.apps_api import placed_notebook

    _notebook(ws, "orto", place=False)
    assert placed_notebook(ws, "corso", "tedesco-a") == "tedesco-a"
    assert placed_notebook(ws, "corso", "orto") is None
    assert placed_notebook(ws, "corso", None) is None


async def test_a_timed_function_runs_once_per_notebook_on_its_data(ws) -> None:
    """Ogni giro vede solo i dati del suo quaderno, e le letture restano lì."""
    from jenny.apps import functions

    manifest = {**MANIFEST,
                "functions": {"conta": {"description": "Counts the words", "every": 60}},
                "state": {"fields": {"words": {"label": "Parole", "type": "number"}}},
                "components": [{"id": "main", "name": "Main", "primary": "words"}]}
    d = ws / "apps" / "corso"
    (d / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
    (d / "run.py").write_text(
        "def conta(ctx):\n"
        "    assert len(ctx.data('units')), 'what comes with the app is seen'\n"
        "    return {'state': {'words': len(ctx.data('progress'))}}\n", encoding="utf-8")
    for i in range(3):
        await call_function(ws, "corso", "progress.set", {"id": f"w{i}", "box": 1}, notebook="tedesco-a")
    await call_function(ws, "corso", "progress.set", {"id": "w0", "box": 1}, notebook="tedesco-b")
    state = await functions.refresh(ws, "corso", force=True)
    assert state["status"] == "ok"
    app = find_app(ws, "corso")
    assert read_rows(ws, app, "readings", "tedesco-a")[-1]["words"] == 3
    assert read_rows(ws, app, "readings", "tedesco-b")[-1]["words"] == 1
    assert not (d / "data" / "readings.jsonl").exists()
    # Solo il quaderno dove si è scritto.
    await call_function(ws, "corso", "progress.set", {"id": "w1", "box": 1}, notebook="tedesco-b")
    await functions.refresh(ws, "corso", force=True, notebook="tedesco-b")
    assert len(read_rows(ws, app, "readings", "tedesco-a")) == 1
    assert read_rows(ws, app, "readings", "tedesco-b")[-1]["words"] == 2


