"""Quel che un'app scrive su richiesta di Jenny torna indietro col suo turno.

Il caso è inventato: un orto. L'app «orto» vive nel quaderno «terrazzo»; Jenny semina
(``use_app``), l'app scrive le piante, dice quante sono e quando bagnarle (``wants``).
L'annulla del turno rimette i file dell'app come li aveva trovati — una collezione
record per record, così la pianta che l'utente ha aggiunto dopo dallo schermo resta —
e i job dello scheduler tornano quelli dell'elenco di prima.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from support.cron import running_cron

from jenny.agent import write_journal
from jenny.agent.tools.app_actions import UseAppTool
from jenny.agent.write_journal import bind_journal, journal_for, undo_set
from jenny.apps import undone, voice, wants
from jenny.apps.executor import BY_JENNY, BY_SCREEN, call_function
from jenny.apps.manifest import find_app
from jenny.board.place import place_app

NB = "terrazzo"
APP = "orto"
TZ = "Europe/Rome"

MANIFEST = {
    "format": 3, "name": "Orto", "description": "The plants on the terrace.",
    "lives": "notebook", "conducts": True,
    "says": {"water": "Tell the user to water the plants.",
             "sown": "Say what was sown: {names}."},
    "data": {"piante": {"fields": {"nome": {"type": "string"}},
                        "ops": ["add", "delete", "query"]}},
    "functions": {
        "semina": {"description": "Sows these plants.", "writes": ["piante"],
                   "params": {"nomi": {"type": "array", "items": {"type": "string"}}}},
        "bagna": {"description": "Time to water.", "on": ["wake"]},
        "conta": {"description": "Counts the plants again.", "on": ["write"]},
        "spedisci": {"description": "Orders seeds.", "net": "send",
                     "params": {"cosa": {"type": "string"}}},
        "ara": {"description": "Ploughs, slowly.", "writes": ["piante"], "background": True},
        "go_to": {"description": "The user picks a stage from the notebook.", "params": {"phase": {"type": "string"}, "copy": {"type": "string"}}, "required": ["phase"]},
    },
    "net": ["semi.example"],
    "state": {"fields": {"quante": {"label": "Plants", "type": "number"},
                         "chi": {"label": "By", "type": "text"}}},
    "components": [{"id": "main", "name": "Main", "primary": "quante"}],
}
RUN = '''
def semina(ctx, nomi=()):
    for nome in nomi:
        ctx.data("piante").add({"nome": nome})
    return {"wants": [{"id": "acqua-" + nome, "at": "2099-06-01T08:00"} for nome in nomi],
            "tell": "sown: " + ", ".join(nomi), "guide": ["water"]}


def bagna(ctx):
    return {}


def conta(ctx):
    return {"state": {"quante": len(ctx.data("piante").all()), "chi": ctx.event.get("by", "")}}


def spedisci(ctx, cosa=""):
    return {}


def ara(ctx):
    return {}

def go_to(ctx, phase, copy=None):
    raise ctx.Refuse('not here')
'''


@pytest.fixture
async def setup(tmp_path: Path, monkeypatch):
    from jenny.config.paths import get_workspace_path, set_workspace_dir
    from jenny.utils.helpers import sync_workspace_templates

    before = get_workspace_path()
    ws = tmp_path / "workspace"
    root = ws / "wikis" / NB
    (root / "wiki").mkdir(parents=True)
    (root / "raw" / "journal").mkdir(parents=True)
    app = ws / "apps" / APP
    app.mkdir(parents=True)
    manifest = {k: v for k, v in MANIFEST.items() if k != "net"}
    manifest["functions"] = {k: v for k, v in MANIFEST["functions"].items() if k != "spedisci"}
    (app / "app.json").write_text(json.dumps(manifest), encoding="utf-8")
    (app / "run.py").write_text(RUN, encoding="utf-8")
    sync_workspace_templates(ws, silent=True)
    set_workspace_dir(str(ws))
    monkeypatch.setattr("jenny.board.cron_link.notebook_root",
                        lambda name: root if name == NB else None)
    monkeypatch.setattr("jenny.board.cron_link.user_timezone", lambda: TZ)
    from jenny.apps import functions

    # Il ricalcolo dopo una scrittura aspetta un attimo (una raffica = un giro): qui no.
    monkeypatch.setitem(functions.schedule.__kwdefaults__, "delay", 0.0)
    place_app(root, APP, workspace=ws)
    async with running_cron(ws) as cron:
        wants.bind(lambda: cron)
        voice.bind(bus=None)
        undone.bind(ws, asyncio.get_running_loop())
        try:
            yield ws, cron
        finally:
            await undone.settle()
            await wants.settled()
            undone.bind(ws, None)
            wants.bind(None)
            voice.bind()
            set_workspace_dir(str(before))


def _data(ws: Path) -> Path:
    return ws / "wikis" / NB / "apps" / APP / "data"


def _plants(ws: Path) -> list[str]:
    path = _data(ws) / "piante.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line)["nome"] for line in path.read_text("utf-8").splitlines() if line]


def _jobs(cron) -> list[str]:
    return sorted(str((job.payload.board or {}).get("app", {}).get("want") or job.id)
                  for job in cron.list_jobs(include_disabled=True)
                  if (job.payload.board or {}).get("app"))


async def _turn(ws: Path, key: str, fn: str, params: dict) -> None:
    """Una chiamata di Jenny dentro un turno che ha il suo registro."""
    journal = journal_for(ws, key)
    with bind_journal(journal):
        await call_function(ws, APP, fn, params, notebook=NB, by=BY_JENNY)
        journal.settle("use_app")
    from jenny.apps import functions

    await functions.settle(ws, APP, NB)


async def _undo(ws: Path, key: str):
    report = await asyncio.to_thread(undo_set, [journal_for(ws, key)])
    await asyncio.sleep(0)
    await undone.settle()
    from jenny.apps import functions

    await functions.settle(ws, APP, NB)
    return report


async def test_what_jenny_had_the_app_write_goes_back_with_her_turn(setup) -> None:
    ws, cron = setup
    await _turn(ws, "turn-a", "semina", {"nomi": ["basilico", "menta"]})
    assert _plants(ws) == ["basilico", "menta"]
    assert len(_jobs(cron)) == 2
    assert (_data(ws) / "tell.json").is_file() and (_data(ws) / "guide.json").is_file()

    report = await _undo(ws, "turn-a")

    assert _plants(ws) == []
    assert not (_data(ws) / "tell.json").exists() and not (_data(ws) / "guide.json").exists()
    assert wants.read(ws / "wikis" / NB / "apps" / APP)["wants"] == []
    # I job non sono file: tornano quelli dell'elenco, cioè nessuno.
    assert _jobs(cron) == []
    assert f"wikis/{NB}/apps/{APP}/data/piante.jsonl" in report.restored


async def test_the_list_of_what_the_turn_did_has_one_line_for_the_app(setup) -> None:
    from jenny.agent.work_done import journal_file_items

    ws, cron = setup
    await _turn(ws, "turn-a", "semina", {"nomi": ["basilico"]})
    assert journal_file_items(ws, ["turn-a"]) == [
        {"kind": "file", "label": f"wikis/{NB}/apps/{APP}/data", "undoable": True}]


async def test_a_touch_from_the_screen_made_later_stays(setup) -> None:
    ws, cron = setup
    await _turn(ws, "turn-a", "semina", {"nomi": ["basilico"]})
    # L'utente, dallo schermo dell'app, aggiunge la sua.
    await call_function(ws, APP, "piante.add", {"nome": "rosmarino"}, notebook=NB, by=BY_SCREEN)

    report = await _undo(ws, "turn-a")

    assert _plants(ws) == ["rosmarino"]
    assert report.kept == [] or all("piante" not in k["path"] for k in report.kept)


async def test_two_turns_one_undone_leaves_the_other(setup) -> None:
    ws, cron = setup
    await _turn(ws, "turn-a", "semina", {"nomi": ["basilico"]})
    await _turn(ws, "turn-b", "piante.add", {"nome": "salvia"})

    await _undo(ws, "turn-a")

    assert _plants(ws) == ["salvia"]


async def test_the_app_recounts_after_an_undo(setup) -> None:
    ws, cron = setup
    await _turn(ws, "turn-a", "piante.add", {"nome": "timo"})
    await _turn(ws, "turn-b", "piante.add", {"nome": "salvia"})
    state = [json.loads(line) for line in
             (_data(ws) / "readings.jsonl").read_text("utf-8").splitlines() if line]
    assert state[-1]["quante"] == 2

    await _undo(ws, "turn-b")

    state = [json.loads(line) for line in
             (_data(ws) / "readings.jsonl").read_text("utf-8").splitlines() if line]
    # La funzione che ascolta ``write`` ha rifatto il conto, e sa perché.
    assert state[-1]["quante"] == 1 and state[-1]["chi"] == "undo"


async def test_what_the_app_writes_by_itself_is_not_in_the_turn(setup) -> None:
    ws, cron = setup
    journal = journal_for(ws, "turn-a")
    with bind_journal(journal):
        # Un tasto premuto mentre un registro è legato (non capita, ma il contesto si
        # copia nei task): non è una scrittura di Jenny.
        await call_function(ws, APP, "piante.add", {"nome": "aglio"}, notebook=NB,
                            by=BY_SCREEN)
        journal.settle("x")
    from jenny.apps import functions

    await functions.settle(ws, APP, NB)
    assert journal.entries() == []


def test_only_what_leaves_the_phone_or_ends_later_is_outside_the_undo(tmp_path: Path) -> None:
    app = tmp_path / "apps" / APP
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps({**MANIFEST, "says": {}, "conducts": False}),
                                  encoding="utf-8")
    (app / "run.py").write_text(RUN, encoding="utf-8")
    assert find_app(tmp_path, APP).manifest is not None  # type: ignore[union-attr]
    tool = object.__new__(UseAppTool)
    tool._app = lambda slug: find_app(tmp_path, slug)  # type: ignore[method-assign]

    def outside(fn: str):
        return UseAppTool.outside_undo(tool, {"app": APP, "fn": fn})

    assert outside("semina") is None and outside("piante.add") is None
    assert outside("spedisci") == {"what": "app", "label": "Orto: spedisci"}
    assert outside("ara") == {"what": "app", "label": "Orto: ara"}


def test_the_blank_wants_file_is_the_one_wants_reads(tmp_path: Path) -> None:
    assert write_journal._BLANK[write_journal._WANTS] == wants.read(tmp_path)


@pytest.mark.parametrize(("rel", "hit"), [
    ("apps/orto/data/piante.jsonl", (None, "orto", "piante.jsonl")),
    ("wikis/terrazzo/apps/orto/data/wants.json", ("terrazzo", "orto", "wants.json")),
    ("wikis/terrazzo/apps/orto/data/media/foto.jpg", None),
    ("apps/orto/app.json", None),
    ("wikis/terrazzo/wiki/apps/orto/data/x.jsonl", None),
])
def test_which_files_are_an_apps_data(rel: str, hit) -> None:
    assert write_journal.app_data_file(rel) == hit
    assert undone.touched([rel]) == ([hit[:2]] if hit else [])
