"""Le schedine e il percorso di un quaderno: quel che l'app dice alla casa (``show``,
``path``) e quel che l'utente sceglie dal quaderno (``go_to``).

Il caso è inventato e piccolo: un trasloco in tre tappe, «Scatole», «Furgone»,
«Casa nuova». L'app «trasloco» lo conduce: dice quali schedine stanno sulla bacheca a
ogni tappa e dov'è il percorso; l'utente cambia tappa dal foglio del quaderno, e decide
l'app.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.apps import path_state
from jenny.apps.executor import BY_JENNY, BY_NOTEBOOK, AppFunctionError, call_function
from jenny.apps.manifest import _parse_manifest, find_app
from jenny.board.place import place_app

NB = "trasloco"
APP = "trasloco"
GO = {"description": "The user picks a stage from the notebook.",
      "params": {"phase": {"type": "string"}, "copy": {"type": "string"}},
      "required": ["phase"]}

MANIFEST = {
    "format": 3, "name": "Trasloco", "description": "Moving house, stage by stage.",
    "lives": "notebook", "conducts": True,
    "says": {"pack": "Help the user pack."},
    "data": {"scatole": {"fields": {"cosa": {"type": "string"}}, "ops": ["add", "query"]}},
    "functions": {
        "inizia": {"description": "Starts the move.", "on": ["start"], "writes": ["scatole"]},
        "avanti": {"description": "Moves on to the next stage."},
        "go_to": GO,
        "mostra": {"description": "Shows something that is not a component.",
                   "params": {"cosa": {"type": "string"}}},
    },
    "components": [
        {"id": "scatole", "name": {"it": "Scatole", "en": "Boxes"}, "opens": "scatole",
         "collection": "scatole", "meta": {"count": True, "label": "scatole"},
         "blocks": [{"kind": "table", "columns": {"cosa": {"label": "Cosa"}}, "max": 3}]},
        {"id": "furgone", "name": "Furgone", "opens": "furgone", "collection": "scatole",
         "blocks": [{"kind": "table", "columns": {"cosa": {"label": "Cosa"}}, "max": 2}]},
    ],
}
RUN = '''
PHASES = [
    {"id": "scatole", "name": {"it": "Scatole", "en": "Boxes"}, "components": ["scatole"]},
    {"id": "furgone", "name": "Furgone", "components": ["furgone"]},
    {"id": "casa", "name": "Casa nuova", "components": [], "reachable": False},
]


def _path(here, status="active"):
    return {"status": status, "phases": PHASES, "now": {"id": here},
            "step": "giorno 1 di 3"}


def inizia(ctx):
    ctx.data("scatole").add({"cosa": "libri"})
    return {"path": _path("scatole"), "show": ["scatole"], "guide": ["pack"]}


def avanti(ctx):
    return {"path": _path("furgone"), "show": ["furgone"]}


def go_to(ctx, phase, copy=None):
    if phase == "casa":
        raise ctx.Refuse("Prima il furgone deve arrivare.")
    show = [p["components"] for p in PHASES if p["id"] == phase][0]
    return {"path": _path(phase), "show": show}


def mostra(ctx, cosa=""):
    return {"show": [cosa]}
'''


def _write(ws: Path, manifest: dict = MANIFEST, run: str = RUN) -> None:
    d = ws / "apps" / APP
    d.mkdir(parents=True, exist_ok=True)
    (d / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
    (d / "run.py").write_text(run, encoding="utf-8")


@pytest.fixture
async def setup(tmp_path: Path, monkeypatch):
    from jenny.config.paths import get_workspace_path, set_workspace_dir

    before = get_workspace_path()
    ws = tmp_path / "workspace"
    root = ws / "wikis" / NB
    (root / "wiki").mkdir(parents=True)
    _write(ws)
    set_workspace_dir(str(ws))
    seen: list[str] = []

    async def board_changed(notebook: str) -> None:
        seen.append(notebook)

    monkeypatch.setattr("jenny.board.notify.board_changed", board_changed)
    place_app(root, APP, workspace=ws)
    try:
        yield ws, root, seen
    finally:
        set_workspace_dir(str(before))


def _home(ws: Path) -> Path:
    return ws / "wikis" / NB / "apps" / APP


def _ctx(ws: Path):
    from jenny.webui.commands import CommandContext

    return CommandContext(get_workspace_root=lambda: ws, invalidate_session=lambda _k: None,
                          busy_session_keys=lambda: ())


async def _rpc(ws: Path, method: str, **params) -> dict:
    from jenny.webui.commands import dispatch_command

    return await dispatch_command(_ctx(ws), method, params)


# ── il manifest ──────────────────────────────────────────────────────────────


def test_an_app_that_conducts_declares_go_to() -> None:
    without = json.loads(json.dumps(MANIFEST))
    del without["functions"]["go_to"]
    with pytest.raises(ValueError, match="declares 'go_to'"):
        _parse_manifest(without)
    no_phase = json.loads(json.dumps(MANIFEST))
    no_phase["functions"]["go_to"] = {"description": "x"}
    with pytest.raises(ValueError, match="declares 'go_to'"):
        _parse_manifest(no_phase)
    plain = json.loads(json.dumps(MANIFEST))
    plain.update(conducts=False, says={})
    del plain["functions"]["go_to"]
    assert _parse_manifest(plain).components[1].id == "furgone"


def test_a_path_is_checked() -> None:
    declared = ["scatole", "furgone"]
    good = {"phases": [{"id": "a", "name": "A", "components": ["scatole"]},
                       {"id": "b", "name": {"it": "B", "en": "B"},
                        "copies": [{"id": "1", "name": "Uno"}]}],
            "now": {"id": "b", "copy": "1"}, "step": "  a   step "}
    out = path_state.validate_path(good, declared)
    assert out["status"] == "active" and out["now"] == {"id": "b", "copy": "1"}
    assert out["step"] == "a step" and out["phases"][0]["reachable"] is True
    for bad, fragment in [
        ({**good, "status": "paused"}, "path.status"),
        ({**good, "phases": []}, "1 to 20 stages"),
        ({**good, "now": {"id": "z"}}, "is not one of path.phases"),
        ({**good, "now": {"id": "b", "copy": "9"}}, "is not one of the copies"),
        ({**good, "phases": [{"id": "a", "name": "A", "components": ["nope"]}],
          "now": {"id": "a"}}, "'nope' is not a component"),
        ({**good, "phases": [{"id": "a", "name": ""}], "now": {"id": "a"}}, "name must be text"),
    ]:
        with pytest.raises(ValueError, match=fragment):
            path_state.validate_path(bad, declared)
    with pytest.raises(ValueError, match="'x' is not a component"):
        path_state.validate_show(["x"], declared)
    assert path_state.validate_show(["furgone", "furgone"], declared) == ["furgone"]


# ── show e path ──────────────────────────────────────────────────────────────


async def test_until_a_function_says_show_every_component_is_on_the_board(setup) -> None:
    ws, _root, _seen = setup
    app = find_app(ws, APP)
    assert path_state.shown(app.manifest, _home(ws)) == ["scatole", "furgone"]


async def test_the_app_says_which_components_and_where_the_path_is(setup) -> None:
    ws, _root, seen = setup
    await call_function(ws, APP, "inizia", {}, notebook=NB, by=BY_JENNY)
    app = find_app(ws, APP)
    assert path_state.shown(app.manifest, _home(ws)) == ["scatole"]
    path = path_state.read_path(_home(ws))
    assert path["now"] == {"id": "scatole"} and path["step"] == "giorno 1 di 3"
    assert seen == [NB]
    (first,) = path_state.read_passages(_home(ws))
    assert first["from"] is None and first["to"] == {"id": "scatole"} and first["by"] == "jenny"
    # Lo stesso percorso un'altra volta non è un passaggio, e non ridisegna la bacheca.
    await call_function(ws, APP, "inizia", {}, notebook=NB, by=BY_JENNY)
    assert len(path_state.read_passages(_home(ws))) == 1 and seen == [NB]


async def test_a_component_the_app_does_not_declare_is_an_error(setup) -> None:
    ws, _root, _seen = setup
    with pytest.raises(AppFunctionError, match="'altro' is not a component"):
        await call_function(ws, APP, "mostra", {"cosa": "altro"}, notebook=NB)


async def test_only_the_app_that_conducts_returns_a_path(setup) -> None:
    ws, _root, _seen = setup
    plain = json.loads(json.dumps(MANIFEST))
    plain.update(conducts=False, says={})
    _write(ws, plain, RUN.replace(', "guide": ["pack"]', ""))
    with pytest.raises(AppFunctionError, match="`path` is for the app that runs the notebook"):
        await call_function(ws, APP, "inizia", {}, notebook=NB)


# ── go_to: il quaderno chiede, l'app decide ──────────────────────────────────


async def test_jenny_cannot_change_stage_by_hand(setup) -> None:
    ws, _root, _seen = setup
    with pytest.raises(AppFunctionError, match="go_to is for the user") as err:
        await call_function(ws, APP, "go_to", {"phase": "furgone"}, notebook=NB, by=BY_JENNY)
    assert err.value.status == 403


async def test_the_user_picks_a_stage_from_the_notebook(setup) -> None:
    ws, _root, _seen = setup
    await call_function(ws, APP, "inizia", {}, notebook=NB)
    view = await _rpc(ws, "path.go_to", notebook=NB, phase="furgone")
    assert view["path"]["now"] == {"id": "furgone"}
    assert [c["id"] for c in view["components"]] == ["furgone"]
    last = path_state.read_passages(_home(ws))[-1]
    assert last["from"] == {"id": "scatole"} and last["to"] == {"id": "furgone"}
    assert last["by"] == BY_NOTEBOOK


async def test_a_refusal_comes_back_in_the_apps_words(setup) -> None:
    from jenny.webui.commands import CommandError

    ws, _root, _seen = setup
    await call_function(ws, APP, "inizia", {}, notebook=NB)
    with pytest.raises(CommandError) as err:
        await _rpc(ws, "path.go_to", notebook=NB, phase="casa")
    assert err.value.code == "refused" and str(err.value) == "Prima il furgone deve arrivare."
    assert path_state.read_path(_home(ws))["now"] == {"id": "scatole"}


# ── la vista del foglio ─────────────────────────────────────────────────────


async def test_the_sheet_has_the_stages_the_components_with_data_and_the_passages(setup) -> None:
    ws, _root, _seen = setup
    await call_function(ws, APP, "inizia", {}, notebook=NB)
    await call_function(ws, APP, "avanti", {}, notebook=NB)
    view = await _rpc(ws, "path.get", notebook=NB)
    assert view["app"]["slug"] == APP and view["app"]["broken"] is False
    assert [(p["id"], p["state"]) for p in view["path"]["phases"]] == [
        ("scatole", "done"), ("furgone", "now"), ("casa", "next")]
    # Le scritte per lingua sono già scelte.
    # Senza una lingua scelta per l'app, i nomi parlano come la casa (qui l'inglese).
    assert view["path"]["phases"][0]["name"] == "Boxes"
    assert view["path"]["phases"][2]["reachable"] is False
    (now,) = view["components"]
    assert now["id"] == "furgone" and now["opens"] == "furgone"
    assert now["blocks"][0]["items"] == [{"cosa": "libri"}]
    # «Prima»: i componenti delle tappe passate.
    assert [c["id"] for c in view["earlier"]] == ["scatole"]
    # Un segno per ogni passaggio fra due tappe: l'avvio non ha un «da».
    assert [(p["from"], p["to"]) for p in view["passages"]] == [
        ({"id": "scatole"}, {"id": "furgone"})]
    assert view["step"] == "giorno 1 di 3"


async def test_a_notebook_nobody_runs_has_no_path(setup) -> None:
    ws, root, _seen = setup
    (ws / "wikis" / "altro" / "wiki").mkdir(parents=True)
    assert (await _rpc(ws, "path.get", notebook="altro"))["path"] is None


async def test_a_broken_app_keeps_its_path_and_says_so(setup) -> None:
    ws, _root, _seen = setup
    await call_function(ws, APP, "inizia", {}, notebook=NB)
    (ws / "apps" / APP / "app.json").write_text("{", encoding="utf-8")
    view = await _rpc(ws, "path.get", notebook=NB)
    assert view["app"]["broken"] is True and view["path"]["now"] == {"id": "scatole"}


# ── l'annulla ───────────────────────────────────────────────────────────────


def test_the_files_of_the_path_go_back_with_a_turn() -> None:
    from jenny.agent.write_journal import _merge_kind

    base = f"wikis/{NB}/apps/{APP}/data/"
    assert _merge_kind(base + path_state.PASSAGES_FILE) == "records"
    assert _merge_kind(base + path_state.PATH_FILE) is None
    assert _merge_kind(base + path_state.SHOW_FILE) is None


def test_ctx_language_is_jennys_when_the_app_has_no_language_set(tmp_path, monkeypatch) -> None:
    """``ctx.language``: senza un set di lingue dell'app, la lingua di Jenny."""
    from jenny.apps import functions

    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")

    class _App:
        dir = tmp_path

    assert functions._language(tmp_path, _App(), None) == "it"
    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "")
    assert functions._language(tmp_path, _App(), None) == "en"


def test_the_sheet_translates_names_copies_and_step_even_with_indonesian() -> None:
    # ``id`` è il codice dell'indonesiano e anche la chiave di ``now``: le scritte si
    # traducono dove stanno, non indovinando dalla forma.
    from jenny.apps.path_view import _localize
    from jenny.apps.slip_spec import LangText, localized

    names = {"it": "Lezione", "id": "Pelajaran", "en": "Lesson"}
    raw = {"status": "active",
           "phases": [{"id": "lesson", "name": names,
                       "copies": [{"id": "1", "name": {"it": "Uno", "id": "Satu", "en": "One"}}]}],
           "now": {"id": "lesson", "copy": "1"},
           "step": {"it": "lezione 1 di 3", "id": "pelajaran 1 dari 3", "en": "lesson 1 of 3"}}
    out = _localize(raw, "en", LangText, localized)
    assert out["phases"][0]["name"] == "Lesson"
    assert out["phases"][0]["copies"][0] == {"id": "1", "name": "One"}
    assert out["step"] == "lesson 1 of 3"
    assert out["now"] == {"id": "lesson", "copy": "1"}
    assert _localize(raw, "id", LangText, localized)["phases"][0]["name"] == "Pelajaran"
