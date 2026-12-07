"""La lingua di chi usa un'app: un set accanto ai dati di partenza, unito quando si legge.

Il materiale di un corso si scrive una volta, senza la lingua di chi studia
(``data/<collezione>.jsonl``); ogni lingua è un set in ``data/lang/<codice>/`` con le
stesse righe per ``id``. Chi legge (Jenny con ``use_app``, lo schermo, una funzione, la
bacheca) vede la riga intera; chi riscrive non vede mai il set.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.apps.data_home import read_rows
from jenny.apps.executor import call_function
from jenny.apps.languages import merge, pick, with_language
from jenny.apps.manifest import AppFunction, find_app
from jenny.apps.storage import execute_data_function, read_collection
from tests.apps.test_per_notebook import MANIFEST, _notebook


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


UNIT = {"id": "u1", "n": 1, "dialogue": [{"who": "A", "de": "Hallo!"}, {"who": "B", "de": "Tschüss!"}]}
UNIT_IT = {"id": "u1", "goal": "Salutare", "dialogue": [{"tr": "Ciao!"}, {"tr": "Ciao!"}]}


def test_a_set_merges_field_by_field_and_lists_by_position() -> None:
    assert merge(UNIT, UNIT_IT) == {"id": "u1", "n": 1, "goal": "Salutare", "dialogue": [
        {"who": "A", "de": "Hallo!", "tr": "Ciao!"}, {"who": "B", "de": "Tschüss!", "tr": "Ciao!"}]}
    # Una lista più corta nel set lascia le voci in più com'erano.
    assert merge([{"a": 1}, {"a": 2}], [{"b": 1}]) == [{"a": 1, "b": 1}, {"a": 2}]


def test_the_starting_language_comes_first_then_the_first_set(tmp_path: Path) -> None:
    assert pick(tmp_path) is None
    for code in ("en", "it"):
        (tmp_path / "data" / "lang" / code).mkdir(parents=True)
    assert pick(tmp_path) == "it" and pick(tmp_path, "en") == "en" and pick(tmp_path, "fr") == "it"
    (tmp_path / "data" / "lang" / "it").rmdir()
    assert pick(tmp_path) == "en"


def test_without_a_set_nothing_changes(tmp_path: Path) -> None:
    rows = [UNIT]
    assert with_language(tmp_path, "units", rows) is rows
    (tmp_path / "data" / "lang" / "it").mkdir(parents=True)
    assert with_language(tmp_path, "units", rows) == rows  # il set di quella collezione non c'è


def _action(op: str) -> AppFunction:
    return AppFunction(name=f"{op}_x", description="t", kind="data", op=op, collection="units")


async def test_a_query_reads_the_set_and_a_rewrite_never_writes_it(tmp_path: Path) -> None:
    _write(tmp_path / "data" / "units.jsonl", [UNIT, {"id": "u2", "n": 2}])
    _write(tmp_path / "data" / "lang" / "it" / "units.jsonl", [UNIT_IT])
    got = await execute_data_function(tmp_path, _action("query"), {"n": 1})
    assert got["records"][0]["goal"] == "Salutare"
    assert got["records"][0]["dialogue"][1] == {"who": "B", "de": "Tschüss!", "tr": "Ciao!"}
    assert read_collection(tmp_path, "units")[0]["dialogue"][0]["tr"] == "Ciao!"
    # Una riga senza il suo corrispondente nel set resta com'è.
    assert read_collection(tmp_path, "units")[1] == {"id": "u2", "n": 2}

    await execute_data_function(tmp_path, _action("update"), {"id": "u2", "n": 3})
    await execute_data_function(tmp_path, _action("set"), {"id": "u3", "n": 4})
    on_disk = (tmp_path / "data" / "units.jsonl").read_text(encoding="utf-8")
    assert "Salutare" not in on_disk and '"tr"' not in on_disk


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    app_dir = tmp_path / "apps" / "corso"
    app_dir.mkdir(parents=True)
    (app_dir / "app.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    _write(app_dir / "data" / "units.jsonl", [UNIT])
    _write(app_dir / "data" / "lang" / "it" / "units.jsonl", [UNIT_IT])
    _notebook(tmp_path, "tedesco")
    return tmp_path


async def test_a_notebook_app_reads_the_shared_programme_in_the_users_language(ws: Path) -> None:
    """Jenny e lo schermo passano dalle funzioni dei dati, il Python e la bacheca da ``read_rows``:
    vedono la stessa riga. I dati del quaderno, che non hanno un set, restano come sono."""
    got = await call_function(ws, "corso", "units.query", {}, notebook="tedesco")
    assert got["records"][0]["goal"] == "Salutare"
    app = find_app(ws, "corso")
    assert read_rows(ws, app, "units", "tedesco") == got["records"]
    await call_function(ws, "corso", "progress.set", {"id": "u1", "box": 2}, notebook="tedesco")
    progress = await call_function(ws, "corso", "progress.query", {}, notebook="tedesco")
    assert "goal" not in progress["records"][0]


UNIT_ID = {"id": "u1", "goal": "Menyapa", "dialogue": [{"tr": "Halo!"}, {"tr": "Dah!"}]}


async def test_each_notebook_reads_the_language_chosen_for_it(ws: Path) -> None:
    """La lingua è del quaderno: la riga ``language`` scritta quando si prende il corso.
    Senza riga vale quella di partenza; una lingua che l'app non ha non si sceglie."""
    from jenny.apps.data_home import choose_language, language_of

    _write(ws / "apps" / "corso" / "data" / "lang" / "id" / "units.jsonl", [UNIT_ID])
    _notebook(ws, "jerman")
    app = find_app(ws, "corso")
    assert language_of(ws, app, "jerman") is None
    assert choose_language(ws, app, "jerman", "id") is True
    assert choose_language(ws, app, "tedesco", "fr") is False
    assert language_of(ws, app, "jerman") == "id"

    got = await call_function(ws, "corso", "units.query", {}, notebook="jerman")
    assert got["records"][0]["goal"] == "Menyapa"
    assert read_rows(ws, app, "units", "jerman") == got["records"]
    assert (await call_function(ws, "corso", "units.query", {}, notebook="tedesco"))["records"][0]["goal"] == "Salutare"
    # La scelta sta nei dati del quaderno, non nel programma condiviso.
    assert (ws / "wikis" / "jerman" / "apps" / "corso" / "data" / "language.jsonl").is_file()
    assert not (ws / "apps" / "corso" / "data" / "language.jsonl").exists()


def test_a_slip_label_may_have_one_text_per_language(ws: Path) -> None:
    """Le etichette della striscia nella lingua del quaderno; senza scelta, quella di partenza."""
    from jenny.apps.data_home import choose_language
    from jenny.apps.slip_spec import LangText, localized
    from jenny.apps.slip_view import slip_view

    label = {"it": "parole", "id": "kata"}
    manifest = {**MANIFEST, "components": [{"id": "main", "name": "Main", "collection": "progress", "where": {"notebook": "$notebook"},
        "meta": {"count": True, "label": label},
        "blocks": [{"kind": "numbers", "items": [{"count": True, "label": label}]}]}]}
    (ws / "apps" / "corso" / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
    (ws / "apps" / "corso" / "data" / "lang" / "id").mkdir(parents=True)
    _notebook(ws, "jerman")
    app = find_app(ws, "corso")
    choose_language(ws, app, "jerman", "id")
    for notebook, want in (("jerman", "kata"), ("tedesco", "parole")):
        view = slip_view(ws, app, {"notebook": notebook})
        assert view["meta"]["label"] == want
        assert view["blocks"][0]["items"][0]["label"] == want
    assert localized(LangText(de="Wörter", en="words"), "id") == "Wörter"  # senza la scelta né `it`: la prima
    assert localized({"de": "Wörter"}, "id") == {"de": "Wörter"}  # un dizionario qualsiasi resta com è


def test_without_a_choice_the_labels_go_with_the_data_not_with_the_house(ws: Path, monkeypatch) -> None:
    """Sul s22 (05/12/2026) un quaderno nato prima della scelta diceva «Lesson · parole
    today»: i dati nel set di partenza, le scritte nella lingua della casa. Un'app con i
    set, senza scelta, parla la lingua dei suoi dati; una senza set, quella della casa."""
    from jenny.apps import data_home
    from jenny.runtime import user_text

    monkeypatch.setattr(user_text, "current_language", lambda: "en")
    app = find_app(ws, "corso")
    (ws / "apps" / "corso" / "data" / "lang" / "it").mkdir(parents=True, exist_ok=True)
    (ws / "apps" / "corso" / "data" / "lang" / "id").mkdir(parents=True, exist_ok=True)
    assert data_home.user_language(ws, app, "tedesco") == "it"
    data_home.choose_language(ws, app, "tedesco", "id")
    assert data_home.user_language(ws, app, "tedesco") == "id"
    assert data_home.user_language(ws, None, None) == "en"
