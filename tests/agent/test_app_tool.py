"""Il tool ``app``: un'app esiste appena funziona.

Si guarda il giro che conta: un'app valida è subito nella pagina App, coi suoi
tool (niente prova da tenere, tolta il 06/10/2026); una versione nuova che non
funziona non tocca quella viva; una funzione a orario gira davvero e il riassunto
mostra il suo stato; da un quaderno si posa ma non si cancella.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jenny.agent.tools.app_actions import AppToolsSyncer
from jenny.agent.tools.app_tool import AppTool
from jenny.agent.tools.context import RequestContext, bind_request_context, reset_request_context
from jenny.agent.tools.registry import ToolRegistry
from jenny.apps.executor import call_function
from jenny.apps.manifest import find_app
from jenny.apps.summary_view import summary_view
from jenny.board.placements import placements
from jenny.board.store import mutate_board, read_board
from jenny.security.workspace_access import (
    bind_workspace_scope,
    build_workspace_scope,
    reset_workspace_scope,
)
from jenny.webui.commands import CommandContext

SPESA = {
    "format": 3, "name": "Spesa", "description": "Shopping list",
    "data": {"items": {"fields": {"what": {"type": "string"}, "done": {"type": "boolean"}},
                       "ops": ["add"]}},
    "components": [{"id": "main", "name": "Main", "collection": "items", "view": "list", "where": {"done": False},
                "label": "to buy", "columns": {"what": {"label": "What"}}}],
}
WATERBOT = {
    "format": 3, "name": "WaterBot", "description": "Moisture from the hub",
    "functions": {"leggi": {"description": "Reads the sensors", "every": 30}},
    "state": {"key": "sensor", "fields": {
        "sensor": {"label": "Sensor", "type": "text"},
        "moisture": {"label": "Moisture", "type": "number", "unit": "%"},
    }},
    "components": [{"id": "main", "name": "Main", "primary": "moisture", "params": {"sensor": {"type": "string"}},
                "where": {"sensor": "$sensor"}}],
}
READER = ("def leggi(ctx):\n"
          "    return {'state': [{'sensor': 'acerello', 'moisture': 38},\n"
          "                      {'sensor': 'monstera', 'moisture': 17}]}\n")


@pytest.fixture
def ws(tmp_path: Path, monkeypatch) -> Path:
    workspace = tmp_path / "workspace"
    (workspace / "skills").mkdir(parents=True)
    root = workspace / "wikis" / "piante"
    (root / "wiki").mkdir(parents=True)
    mutate_board(root, lambda b: b["cards"].append(
        {"id": "acero", "title": "Acerello", "pages": [], "pos": {"x": 1, "y": 1}}))
    monkeypatch.setattr("jenny.config.paths.get_workspace_path", lambda: workspace)
    return workspace


@pytest.fixture
def personal(ws: Path):
    req = bind_request_context(RequestContext(channel="websocket", chat_id="unified:default",
                                              session_key="unified:default"))
    try:
        yield ws
    finally:
        reset_request_context(req)


@pytest.fixture
def notebook_chat(ws: Path):
    root = ws / "wikis" / "piante"
    scope = bind_workspace_scope(build_workspace_scope(root, "restricted"))
    req = bind_request_context(RequestContext(channel="websocket", chat_id="project:piante",
                                              session_key="project:piante"))
    try:
        yield ws, root
    finally:
        reset_request_context(req)
        reset_workspace_scope(scope)


def _ctx(ws: Path) -> CommandContext:
    return CommandContext(get_workspace_root=lambda: ws, invalidate_session=lambda _k: None,
                          busy_session_keys=lambda: ())


async def test_a_new_app_is_live_at_once_with_its_tools(personal: Path) -> None:
    ws = personal
    out = await AppTool().execute(action="draft", slug="spesa", files={
        "app.json": json.dumps(SPESA), "app/index.html": "<p>spesa</p>"})
    assert "`spesa` is live" in out and "action=place" in out, out
    # La lista di prima e' una striscia: tabella e conteggio.
    assert "On a board, next to its icon: main L (table)." in out, out
    assert find_app(ws, "spesa") is not None
    assert not (ws / "apps" / ".drafts" / "spesa").exists()
    registry = ToolRegistry()
    names, _changed = AppToolsSyncer(ws).sync(registry)
    assert "spesa:items.add" in names and registry.get("use_app") is not None
    await call_function(ws, "spesa", "items.add", {"what": "latte", "done": False})
    view = summary_view(ws, find_app(ws, "spesa"), {})
    assert (view["value"], view["rows"]) == (1, [{"what": "latte"}])


async def test_a_broken_new_version_leaves_the_live_app_alone(personal: Path) -> None:
    ws = personal
    tool = AppTool()
    await tool.execute(action="draft", slug="spesa", files={"app.json": json.dumps(SPESA)})
    out = await tool.execute(action="draft", slug="spesa",
                             files={"app/index.html": "<p>la spesa</p>"})
    assert "`spesa` is updated" in out, out
    assert (ws / "apps" / "spesa" / "app" / "index.html").read_text() == "<p>la spesa</p>"
    await call_function(ws, "spesa", "items.add", {"what": "latte", "done": False})
    # Un manifest rotto: niente cambia, e la bozza resta da correggere.
    out = await tool.execute(action="draft", slug="spesa", files={"app.json": "{not json"})
    assert "is not valid" in out and "nothing changed" in out, out
    assert json.loads((ws / "apps" / "spesa" / "app.json").read_text())["name"] == "Spesa"
    assert (ws / "apps" / ".drafts" / "spesa").is_dir()
    # La correzione la promuove, e i dati scritti restano.
    out = await tool.execute(action="draft", slug="spesa", files={"app.json": json.dumps(
        dict(SPESA, description="La spesa"))})
    assert "`spesa` is updated" in out, out
    assert json.loads((ws / "apps" / "spesa" / "app.json").read_text())["description"] == \
        "La spesa"
    assert summary_view(ws, find_app(ws, "spesa"), {})["value"] == 1


async def test_an_update_never_copies_file_attributes(personal: Path, monkeypatch) -> None:
    # Sul telefono ``copystat`` copia anche ``security.selinux``, che un'app non
    # riscrive: EACCES. Il 06/10/2026 ogni edit di Albinella (che ha ``app/``)
    # tornava «Permission denied» dopo aver gia' copiato tutto. Sul Mac non si
    # vede: qui lo si fa fallire come sul telefono.
    import shutil

    def selinux(*_a, **_k):
        raise PermissionError(13, "Permission denied")

    ws = personal
    tool = AppTool()
    await tool.execute(action="draft", slug="spesa", files={
        "app.json": json.dumps(SPESA), "app/index.html": "<p>spesa</p>",
        "app/css/s.css": "p{}"})
    monkeypatch.setattr(shutil, "copystat", selinux)
    monkeypatch.setattr(shutil, "copy2", selinux)
    out = await tool.execute(action="edit", slug="spesa", path="app/index.html",
                             old="<p>spesa</p>", new="<p>la spesa</p>")
    assert "`spesa` is updated" in out, out
    live = ws / "apps" / "spesa" / "app"
    assert (live / "index.html").read_text() == "<p>la spesa</p>"
    assert (live / "css" / "s.css").read_text() == "p{}"
    assert not (ws / "apps" / ".drafts" / "spesa").exists()


async def test_a_failed_promotion_does_not_blame_the_users_files(personal: Path,
                                                                 monkeypatch) -> None:
    # Il 06/10/2026 l'errore grezzo («[Errno 13] Permission denied» su due
    # cartelle) ha fatto chiedere a Jenny un chmod, e poi di cancellare l'app.
    ws = personal
    tool = AppTool()
    await tool.execute(action="draft", slug="spesa", files={"app.json": json.dumps(SPESA)})

    def denied(*_a, **_k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("jenny.apps.drafts.promote_draft", denied)
    out = await tool.execute(action="draft", slug="spesa",
                             files={"app/index.html": "<p>la spesa</p>"})
    assert "fault in Jenny" in out and "do not ask them to change permissions" in out, out
    assert "publishing it again" in out, out
    assert (ws / "apps" / ".drafts" / "spesa").is_dir()


async def test_a_stateful_app_without_a_summary_is_not_ready(personal: Path) -> None:
    bare = {k: v for k, v in SPESA.items() if k != "components"}
    out = await AppTool().execute(action="draft", slug="spesa",
                                  files={"app.json": json.dumps(bare)})
    assert "must declare `components`" in out


async def test_a_timed_function_runs_once_and_keeps_its_state(personal: Path) -> None:
    ws = personal
    out = await AppTool().execute(action="draft", slug="waterbot", files={
        "app.json": json.dumps(WATERBOT), "run.py": READER})
    assert "`waterbot` is live — Moisture: 17%" in out, out
    app = find_app(ws, "waterbot")
    assert summary_view(ws, app, {"sensor": "monstera"})["value"] == 17
    assert summary_view(ws, app, {"sensor": "acerello"})["value"] == 38


async def test_a_credential_in_the_code_is_refused(personal: Path) -> None:
    out = await AppTool().execute(action="draft", slug="waterbot", files={
        "app.json": json.dumps(WATERBOT),
        "run.py": READER + "TOKEN = 'sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789'\n"})
    assert "credential" in out


async def test_from_a_notebook_jenny_places_and_can_delete(notebook_chat) -> None:
    ws, root = notebook_chat
    tool = AppTool()
    await tool.execute(action="draft", slug="waterbot", files={
        "app.json": json.dumps(WATERBOT), "run.py": READER})
    out = await tool.execute(action="place", slug="waterbot", card="acerello",
                             params={"sensor": "acerello"})
    assert "as the card «WaterBot», tied to «Acerello»" in out, out
    out = await tool.execute(action="place", slug="waterbot", card="acerello",
                             params={"sensor": "acerello"})
    assert "already on this board" in out, out
    places = placements(root)
    assert [(p["app"], p["section"]) for p in places] == [("waterbot", None)]
    board = read_board(root)
    card = next(c for c in board["cards"] if c.get("app"))
    assert card["pos"]["by"] == "user" and card["appBy"] == "jenny-on-request"
    acerello = next(c for c in board["cards"] if c["title"] == "Acerello")
    assert [{c["a"], c["b"]} for c in board["connections"]] == [{card["id"], acerello["id"]}]
    # Dal 26/11/2026 il cestino si raggiunge anche da un quaderno, come dalla
    # chat principale: stesse capacità ovunque. L'app si rimette dal cestino.
    out = await tool.execute(action="trash", slug="waterbot")
    assert "Not from a notebook" not in out


async def test_only_user_conversations_write_apps(ws: Path) -> None:
    req = bind_request_context(RequestContext(channel="cron", chat_id="x",
                                              session_key="cron:reminders"))
    try:
        out = await AppTool().execute(action="draft", slug="spesa",
                                      files={"app.json": json.dumps(SPESA)})
    finally:
        reset_request_context(req)
    assert out.startswith("Not from here")


async def test_a_strip_bigger_than_xl_is_refused_with_what_to_do(personal: Path) -> None:
    ws = personal
    tall = dict(SPESA, components=[{"id": "main", "name": "Main", "collection": "items", "blocks": [
        {"kind": "table", "columns": {"what": {}}, "max": 5},
        {"kind": "table", "columns": {"what": {}}, "max": 5}]}])
    out = await AppTool().execute(action="draft", slug="spesa",
                                  files={"app.json": json.dumps(tall)})
    assert "a strip holds at most 9 (XL)" in out and "nothing changed" in out, out
    assert find_app(ws, "spesa") is None


# ── la prova dice la verita' (07/10/2026, il Portafoglio sul Titan) ──────────

PORTAFOGLIO = {
    "format": 3, "name": "Portafoglio", "description": "Value of the shares",
    "data": {"quote": {"fields": {"ticker": {"type": "string"}, "quote": {"type": "number"}},
                       "ops": {"add": "How many shares"}}},
    "functions": {"calcola": {"description": "Sums the shares", "every": 720}},
    "state": {"fields": {"totale": {"label": "Totale", "type": "number", "unit": "€"}}},
    "components": [{"id": "main", "name": "Main", "primary": "totale"}],
}
SUM = ("def calcola(ctx):\n"
       "    return {'state': {'totale': sum(q['quote'] * 10 for q in ctx.data('quote'))}}\n")


async def test_a_new_version_is_tried_on_the_real_data(personal: Path) -> None:
    """La prova di una versione nuova legge le quote vere: prima girava su una
    cartella vuota e rispondeva «0 €» o un valore preso da un campo vecchio."""
    ws = personal
    tool = AppTool()
    await tool.execute(action="draft", slug="portafoglio",
                       files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    await call_function(ws, "portafoglio", "quote.add", {"ticker": "CSSPX", "quote": 28})
    live_quote = (ws / "apps" / "portafoglio" / "data" / "quote.jsonl").read_text()
    out = await tool.execute(action="edit", slug="portafoglio", path="run.py",
                             old="* 10", new="* 11")
    assert "Totale: 308€" in out, out
    assert "Check the values" in out and "Tell them" not in out
    assert (ws / "apps" / "portafoglio" / "data" / "quote.jsonl").read_text() == live_quote


async def test_a_first_real_run_that_fails_is_said(personal: Path, monkeypatch) -> None:
    tool = AppTool()
    await tool.execute(action="draft", slug="portafoglio",
                       files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    import jenny.apps.functions as reader

    real = reader.refresh

    async def live_fails(workspace, slug, **kw):
        state = await real(workspace, slug, **kw)
        if kw.get("app_dir") is None and state is not None:
            return {**state, "status": "error", "lastError": "RuntimeError: HTTP 429"}
        return state

    monkeypatch.setattr(reader, "refresh", live_fails)
    out = await tool.execute(action="edit", slug="portafoglio", path="run.py",
                             old="* 10", new="* 12")
    assert "is published, but its first run on the real data failed" in out, out
    assert "HTTP 429" in out and "is updated" not in out


async def test_run_shows_the_last_series(personal: Path) -> None:
    """`app run` di uno stato a serie: prima filtrava su parametri vuoti e
    rispondeva «no value yet» dopo un giro riuscito."""
    tool = AppTool()
    await tool.execute(action="draft", slug="waterbot",
                       files={"app.json": json.dumps(WATERBOT), "run.py": READER})
    out = await tool.execute(action="run", slug="waterbot")
    assert out.startswith("Ran now — Moisture: 17%"), out


async def test_a_draft_says_what_is_wrong_instead_of_dropping_it(personal: Path) -> None:
    """Un host con lo schema veniva buttato in silenzio, e la funzione falliva
    solo girando («host 'x' is not in the net list»)."""
    ws = personal
    manifest = {**PORTAFOGLIO, "net": ["https://api.boerse-frankfurt.de/"]}
    out = await AppTool().execute(action="draft", slug="portafoglio",
                                  files={"app.json": json.dumps(manifest), "run.py": SUM})
    assert "net takes host names only" in out and "is live" not in out, out
    assert find_app(ws, "portafoglio") is None


async def test_editing_a_stuck_function_lets_it_run_again(personal: Path) -> None:
    from jenny.board import micro as mc

    tool = AppTool()
    await tool.execute(action="draft", slug="portafoglio",
                       files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    mc._stuck.update({"apps/apps/portafoglio/calcola", "apps/.drafts/portafoglio/calcola"})
    try:
        out = await tool.execute(action="edit", slug="portafoglio", path="run.py",
                                 old="* 10", new="* 13")
        assert "is updated" in out, out
        assert not ({"apps/apps/portafoglio/calcola", "apps/.drafts/portafoglio/calcola"} & mc._stuck)
    finally:
        mc._stuck.discard("apps/apps/portafoglio/calcola")
        mc._stuck.discard("apps/.drafts/portafoglio/calcola")


# ── le app le scrive l'app-builder, le pubblica l'agente principale ──────────


def _builder(origin: str | None = "project:piante"):
    from jenny.agent.tools.app_tool import AppBuildTool

    return AppBuildTool(origin_session_key=origin)


async def test_a_builder_tests_a_version_but_does_not_publish_it(ws: Path) -> None:
    """Il costruttore lavora per la chat da cui e' partito (l'origine), non per la
    sua sessione di subagent; la sua versione resta in bozza."""
    out = await _builder().execute(action="draft", slug="portafoglio",
                                   files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    assert "passed its checks" in out and "not live yet" in out and "Totale: 0€" in out, out
    assert find_app(ws, "portafoglio") is None
    assert (ws / "apps" / ".drafts" / "portafoglio" / "app.json").is_file()


async def test_the_main_agent_publishes_what_the_builder_tested(personal: Path) -> None:
    from jenny.agent.tools.app_tool import AppPublishTool

    ws = personal
    publisher = AppPublishTool()
    assert "app-builder writes and tests it first" in await publisher.execute(
        action="publish", slug="portafoglio")
    await _builder("unified:default").execute(
        action="draft", slug="portafoglio",
        files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    out = await publisher.execute(action="publish", slug="portafoglio")
    assert "`portafoglio` is live" in out, out
    # Ogni campo dell'ultimo stato, non solo quello della scheda.
    assert "[last state: totale=0]" in out, out
    assert find_app(ws, "portafoglio") is not None
    assert not (ws / "apps" / ".drafts" / "portafoglio").exists()


async def test_a_version_that_failed_its_test_is_not_published(personal: Path) -> None:
    from jenny.agent.tools.app_tool import AppPublishTool

    broken = "def calcola(ctx):\n    raise RuntimeError('HTTP 429')\n"
    out = await _builder("unified:default").execute(
        action="draft", slug="portafoglio",
        files={"app.json": json.dumps(PORTAFOGLIO), "run.py": broken})
    assert "HTTP 429" in out and "not live" not in out, out
    out = await AppPublishTool().execute(action="publish", slug="portafoglio")
    assert "has not passed its test run" in out and "HTTP 429" in out, out


async def test_a_builder_from_a_scheduled_job_cannot_write(ws: Path) -> None:
    for origin in ("cron:job", None):
        out = await _builder(origin).execute(
            action="draft", slug="portafoglio", files={"app.json": json.dumps(PORTAFOGLIO)})
        assert out.startswith("Not from here"), out


async def test_set_changes_one_value_and_keeps_app_json_readable(ws: Path) -> None:
    b = _builder()
    await b.execute(action="draft", slug="portafoglio",
                    files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    out = await b.execute(action="set", slug="portafoglio", key="functions.calcola.every", value="1440")
    assert "passed its checks" in out, out
    text = (ws / "apps" / ".drafts" / "portafoglio" / "app.json").read_text()
    assert json.loads(text)["functions"]["calcola"]["every"] == 1440 and "\n  " in text
    out = await b.execute(action="set", slug="portafoglio", key="net",
                          value='["https://api.example.com/"]')
    assert "net takes host names only" in out, out


async def test_an_abandoned_draft_is_not_the_next_builders_start(ws: Path) -> None:
    """Una bozza ferma da ore e' abbandonata: il costruttore dopo riparte pulito."""
    import os
    import time as _time

    stale = ws / "apps" / ".drafts" / "portafoglio"
    stale.mkdir(parents=True)
    (stale / "AGENT.md").write_text("old notes")
    old = _time.time() - 7 * 3600
    for p in (stale / "AGENT.md", stale):
        os.utime(p, (old, old))
    out = await _builder().execute(action="draft", slug="portafoglio",
                                   files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    assert "passed its checks" in out, out
    assert not (stale / "AGENT.md").exists()


async def test_a_second_builder_continues_the_draft_in_progress(ws: Path) -> None:
    """Il 07/10/2026 sul Titan: il secondo costruttore (la schermata da rifare)
    mandava solo ``app/index.html`` e cancellava ``app.json`` e ``run.py`` del
    primo; poi un ``assert`` arrivava al modello come «AssertionError:»."""
    await _builder().execute(action="draft", slug="portafoglio",
                             files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    out = await _builder().execute(action="draft", slug="portafoglio",
                                   files={"app/index.html": "<p>totale</p>"})
    assert "passed its checks" in out, out
    d = ws / "apps" / ".drafts" / "portafoglio"
    assert (d / "app.json").is_file() and (d / "run.py").is_file()


async def test_a_new_app_starts_with_its_manifest(ws: Path) -> None:
    out = await _builder().execute(action="draft", slug="volo",
                                   files={"app/index.html": "<p>volo</p>"})
    assert "send app.json in this call" in out, out
    assert not (ws / "apps" / ".drafts" / "volo").exists()
    # Una bozza rimasta senza manifest lo dice, invece di un ``assert``.
    d = ws / "apps" / ".drafts" / "volo"
    (d / "app").mkdir(parents=True)
    (d / "app" / "index.html").write_text("<p>volo</p>")
    assert "has no app.json" in await _builder().execute(
        action="edit", slug="volo", path="app/index.html", old="volo", new="Volo")
    assert "not an app yet" in await _builder().execute(action="show", slug="volo")


async def test_show_shows_the_version_being_built(personal: Path) -> None:
    """Chi ha appena cambiato una bozza la rivede con ``show``, con l'esito della prova."""
    from jenny.agent.tools.app_tool import AppPublishTool

    await AppTool().execute(action="draft", slug="portafoglio",
                            files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    b = _builder("unified:default")
    await b.execute(action="set", slug="portafoglio", key="functions.calcola.every", value="1440")
    out = await b.execute(action="show", slug="portafoglio")
    assert out.startswith("`portafoglio` — a new version of a live app, tested"), out
    assert '"every": 1440' in out and "; the main agent publishes it" in out, out
    assert "The live version still shows: Totale: 0€" in out, out
    out = await AppPublishTool().execute(action="show", slug="portafoglio")
    assert "; action=publish makes it live" in out, out


async def test_only_failed_tries_count_and_the_refusal_says_when(ws: Path) -> None:
    b = _builder()
    await b.execute(action="draft", slug="portafoglio",
                    files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    for every in range(60, 60 + 8):
        out = await b.execute(action="set", slug="portafoglio", key="functions.calcola.every",
                              value=str(every))
        assert "passed its checks" in out, out
    broken = "def calcola(ctx):\n    raise RuntimeError('HTTP 429')\n"
    for _ in range(6):
        assert "HTTP 429" in await b.execute(action="draft", slug="portafoglio",
                                              files={"run.py": broken})
    out = await _builder().execute(action="draft", slug="portafoglio", files={"run.py": SUM})
    assert out.startswith("Six failed tries") and "accepted after" in out, out


async def test_a_published_app_brings_its_tools_into_the_same_turn(personal: Path) -> None:
    from jenny.agent.tools.app_tool import AppPublishTool

    ws = personal
    registry = ToolRegistry()
    syncer = AppToolsSyncer(ws)

    async def sync() -> None:
        syncer.sync(registry)

    publisher = AppPublishTool()
    publisher.on_apps_changed = sync
    await _builder("unified:default").execute(
        action="draft", slug="portafoglio",
        files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    assert "portafoglio" not in syncer.apps()
    await publisher.execute(action="publish", slug="portafoglio")
    assert "portafoglio" in syncer.apps() and registry.get("use_app") is not None


def test_each_registry_gets_its_face_of_the_tool(ws: Path) -> None:
    from types import SimpleNamespace

    from jenny.agent.tools.app_tool import AppBuildTool, AppPublishTool
    from jenny.agent.tools.loader import ToolLoader

    loader = ToolLoader()
    faces = {}
    for scope in ("core", "orchestrator", "apps"):
        registry = ToolRegistry()
        ctx = SimpleNamespace(workspace=str(ws), config=None, registry=registry)
        loader.load(ctx, registry, scope=scope, allow={"app"} if scope != "core" else None)
        faces[scope] = type(registry.get("app"))
    assert faces["core"] is AppTool
    assert faces["orchestrator"] is AppPublishTool
    assert faces["apps"] is AppBuildTool


# ── la schermata: chi la cambia la legge dalla bozza, e nessuno dice che va ──


async def test_show_reads_one_file_of_the_version_in_progress(personal: Path) -> None:
    """Il 08/10/2026 un costruttore leggeva ``app/index.html`` dall'app viva, gia'
    vecchia rispetto alla sua bozza, e i suoi ``edit`` non trovavano il testo."""
    await AppTool().execute(action="draft", slug="portafoglio", files={
        "app.json": json.dumps(PORTAFOGLIO), "run.py": SUM, "app/index.html": "<p>vecchia</p>"})
    b = _builder("unified:default")
    await b.execute(action="edit", slug="portafoglio", path="app/index.html",
                    old="vecchia", new="nuova")
    out = await b.execute(action="show", slug="portafoglio", path="app/index.html")
    assert "(the version in progress)" in out and "1| <p>nuova</p>" in out, out
    assert "of the version in progress; read one with action=show path=" in await b.execute(
        action="show", slug="portafoglio")
    for bad in ("../config.json", "/etc/passwd", "data/quote.jsonl"):
        assert "an app's files are" in await b.execute(action="show", slug="portafoglio",
                                                          path=bad)
    out = await b.execute(action="edit", slug="portafoglio", path="app/index.html",
                          old="vecchia", new="x")
    assert "occurs 0 times" in out and "action=show path=app/index.html" in out, out


async def test_publish_says_when_the_screen_changed(personal: Path) -> None:
    from jenny.agent.tools.app_tool import AppPublishTool

    await AppTool().execute(action="draft", slug="portafoglio", files={
        "app.json": json.dumps(PORTAFOGLIO), "run.py": SUM, "app/index.html": "<p>uno</p>"})
    b = _builder("unified:default")
    publisher = AppPublishTool()
    await b.execute(action="set", slug="portafoglio", key="functions.calcola.every", value="1440")
    out = await publisher.execute(action="publish", slug="portafoglio")
    assert "is updated" in out and "screen changed" not in out, out
    await b.execute(action="edit", slug="portafoglio", path="app/index.html",
                    old="uno", new="due")
    out = await publisher.execute(action="publish", slug="portafoglio")
    assert "Its screen changed, and nobody has run it" in out, out


async def test_undoing_the_builder_puts_the_published_app_back(personal: Path) -> None:
    """La bozza è dell'app-builder, la pubblica Jenny: annullare l'aiutante rimette
    anche l'app viva (``agent.write_journal``). Prima l'annulla diceva «rimesso»
    — la bozza non c'era più — e l'app restava cambiata."""
    from jenny.agent.tools.app_tool import AppBuildTool, AppPublishTool
    from jenny.agent.write_journal import HELPER, bind_journal, journal_for, journal_key
    from jenny.security.subagent_policy import (
        SubagentRunPolicy,
        enter_subagent_policy,
        settle_writes,
    )

    ws = personal
    await _builder("unified:default").execute(
        action="draft", slug="portafoglio",
        files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    await AppPublishTool().execute(action="publish", slug="portafoglio")
    live = ws / "apps" / "portafoglio"
    before = {p.relative_to(live).as_posix(): p.read_bytes()
              for p in live.rglob("*") if p.is_file()}

    policy = SubagentRunPolicy.for_run("t9", ws)
    journal = journal_for(ws, journal_key(HELPER, "lin-b"))
    journal.begin("t9", 1)
    builder = AppBuildTool(origin_session_key="unified:default", lineage_id="lin-b")
    with enter_subagent_policy(policy), bind_journal(journal):
        out = await builder.execute(action="set", slug="portafoglio", key="functions.calcola.every",
                                    value="1440")
        settle_writes("app")
    assert "passed its checks" in out, out
    out = await AppPublishTool().execute(action="publish", slug="portafoglio")
    assert "`portafoglio` is updated" in out, out
    assert json.loads((live / "app.json").read_text())["functions"]["calcola"]["every"] == 1440

    report = journal.undo(by="jenny")
    assert report.kept == [], report.kept
    after = {p.relative_to(live).as_posix(): p.read_bytes()
             for p in live.rglob("*") if p.is_file()}
    assert after == before
    assert not (ws / "apps" / ".drafts" / "portafoglio").exists()


# -- dove nasce un'app (R5: il posto lo decide il codice) ---------------------


def _manifest(ws: Path, slug: str) -> dict:
    return json.loads((ws / "apps" / slug / "app.json").read_text(encoding="utf-8"))


async def test_an_app_made_in_a_notebook_belongs_to_it(notebook_chat) -> None:
    ws, root = notebook_chat
    out = await AppTool().execute(action="draft", slug="spesa", files={
        "app.json": json.dumps(SPESA)})
    assert 'belongs to the notebook "piante"' in out and "not in the App page" in out, out
    assert _manifest(ws, "spesa")["lives"] == "notebook"
    assert [p["app"] for p in placements(root)] == ["spesa"]
    assert not (ws / "apps" / "spesa" / ".place").exists()
    # Un'altra versione non la posa di nuovo.
    await AppTool().execute(action="edit", slug="spesa", path="app.json",
                            old='"Shopping list"', new='"The shopping list"')
    assert [p["app"] for p in placements(root)] == ["spesa"]


async def test_its_first_placement_completes_the_card_it_was_born_with(notebook_chat) -> None:
    ws, root = notebook_chat
    tool = AppTool()
    await tool.execute(action="draft", slug="waterbot", files={
        "app.json": json.dumps(WATERBOT), "run.py": READER})
    out = await tool.execute(action="place", slug="waterbot", params={"sensor": "monstera"})
    assert "as the card «WaterBot»" in out, out
    assert [(p["app"], p["params"]) for p in placements(root)] == [
        ("waterbot", {"sensor": "monstera"})]
    # La seconda posa, con altri parametri, è una scheda in più.
    await tool.execute(action="place", slug="waterbot", params={"sensor": "acerello"})
    assert len(placements(root)) == 2


async def test_an_app_a_builder_made_for_a_notebook_goes_there_from_any_chat(personal) -> None:
    from jenny.agent.tools.app_tool import AppPublishTool

    ws = personal
    await _builder("project:piante").execute(
        action="draft", slug="portafoglio",
        files={"app.json": json.dumps(PORTAFOGLIO), "run.py": SUM})
    out = await AppPublishTool().execute(action="publish", slug="portafoglio")
    assert "`portafoglio` is live" in out and 'notebook "piante"' in out, out
    assert _manifest(ws, "portafoglio")["lives"] == "notebook"
    assert [p["app"] for p in placements(ws / "wikis" / "piante")] == ["portafoglio"]


async def test_an_app_made_in_the_main_chat_is_general_whatever_it_says(personal) -> None:
    ws = personal
    out = await AppTool().execute(action="draft", slug="spesa", files={
        "app.json": json.dumps(dict(SPESA, lives="notebook"))})
    assert "is in the user's App page" in out, out
    assert "lives" not in _manifest(ws, "spesa")
    assert placements(ws / "wikis" / "piante") == []


async def test_an_existing_app_does_not_change_place(ws: Path) -> None:
    req = bind_request_context(RequestContext(channel="websocket", chat_id="unified:default",
                                              session_key="unified:default"))
    try:
        await AppTool().execute(action="draft", slug="spesa",
                                files={"app.json": json.dumps(SPESA)})
    finally:
        reset_request_context(req)
    root = ws / "wikis" / "piante"
    scope = bind_workspace_scope(build_workspace_scope(root, "restricted"))
    req = bind_request_context(RequestContext(channel="websocket", chat_id="project:piante",
                                              session_key="project:piante"))
    try:
        out = await AppTool().execute(action="edit", slug="spesa", path="app.json",
                                      old='"Shopping list"', new='"The shopping list"')
    finally:
        reset_request_context(req)
        reset_workspace_scope(scope)
    assert "`spesa` is updated" in out, out
    assert "lives" not in _manifest(ws, "spesa")
    assert placements(root) == []


async def test_it_goes_away_with_its_notebook_unless_another_board_has_it(
        notebook_chat, monkeypatch) -> None:
    from jenny.apps.trash import trashed_slugs
    from jenny.board.place import place_app
    from jenny.webui import commands

    ws, _root = notebook_chat
    tool = AppTool()
    for slug in ("spesa", "conti"):
        await tool.execute(action="draft", slug=slug, files={"app.json": json.dumps(SPESA)})
    other = ws / "wikis" / "orto"
    (other / "wiki").mkdir(parents=True)
    place_app(other, "conti", workspace=ws)
    monkeypatch.setattr(commands, "_require_wiki_enabled", lambda: None)

    out = await commands.project_delete(_ctx(ws), {"name": "piante"})
    assert out["removed_apps"] == ["spesa"]
    assert find_app(ws, "spesa") is None and find_app(ws, "conti") is not None
    # Per sempre, come il quaderno: nel cestino sarebbe un'app senza casa.
    assert trashed_slugs(ws) == set()


async def test_the_card_of_a_general_app_is_never_rewritten(ws: Path) -> None:
    from jenny.board.place import place_app

    req = bind_request_context(RequestContext(channel="websocket", chat_id="unified:default",
                                              session_key="unified:default"))
    try:
        await AppTool().execute(action="draft", slug="waterbot", files={
            "app.json": json.dumps(WATERBOT), "run.py": READER})
    finally:
        reset_request_context(req)
    root = ws / "wikis" / "piante"
    place_app(root, "waterbot", workspace=ws)
    scope = bind_workspace_scope(build_workspace_scope(root, "restricted"))
    req = bind_request_context(RequestContext(channel="websocket", chat_id="project:piante",
                                              session_key="project:piante"))
    try:
        await AppTool().execute(action="place", slug="waterbot", params={"sensor": "acerello"})
    finally:
        reset_request_context(req)
        reset_workspace_scope(scope)
    assert sorted(str(p["params"]) for p in placements(root)) == [
        "{'sensor': 'acerello'}", "{}"]


# ── formato 3: più file Python, e le funzioni dichiarate ci sono davvero ─────


async def test_an_app_brings_its_own_modules(personal: Path) -> None:
    ws = personal
    out = await AppTool().execute(action="draft", slug="portafoglio", files={
        "app.json": json.dumps(PORTAFOGLIO),
        "lib/prezzi.py": "PREZZO = 10\n",
        "run.py": ("from lib.prezzi import PREZZO\n"
                   "def calcola(ctx):\n    return {'state': {'totale': PREZZO}}\n")})
    assert "`portafoglio` is live — Totale: 10€" in out, out
    assert (ws / "apps" / "portafoglio" / "lib" / "prezzi.py").is_file()
    # Solo Python, in ``lib/``.
    out = await AppTool().execute(action="draft", slug="portafoglio",
                                  files={"lib/dati.json": "{}"})
    assert "is updated" not in out, out


async def test_a_declared_function_that_is_not_written_is_said_at_once(personal: Path) -> None:
    ws = personal
    out = await AppTool().execute(action="draft", slug="portafoglio", files={
        "app.json": json.dumps(PORTAFOGLIO), "run.py": "def altro(ctx):\n    return {}\n"})
    assert "run.py does not define: `calcola(ctx, ...)`" in out and "is live" not in out, out
    assert find_app(ws, "portafoglio") is None


async def test_an_old_format_app_is_refused_with_what_to_do(personal: Path) -> None:
    old = {"name": "Spesa", "description": "x", "actions": [
        {"name": "add", "description": "Add", "kind": "storage", "op": "append",
         "collection": "items"}]}
    out = await AppTool().execute(action="draft", slug="spesa",
                                  files={"app.json": json.dumps(old)})
    assert '"format": 3' in out and "is live" not in out, out


# ── un'app che parla a Jenny non si pubblica con contenuto di fuori davanti ──

GUIDA = {
    "format": 3, "name": "Guida", "description": "Runs the notebook", "lives": "notebook",
    "conducts": True, "says": {"hello": "Ask the user what they want to grow."},
    "functions": {"start": {"description": "Starts."}, "go_to": {"description": "The user picks a stage from the notebook.", "params": {"phase": {"type": "string"}, "copy": {"type": "string"}}, "required": ["phase"]},},
    "state": {"fields": {"step": {"label": "Step", "type": "text"}}},
    "components": [{"id": "main", "name": "Main", "primary": "step"}],
}
GUIDA_RUN = ("def start(ctx):\n    return {'state': {'step': 'one'}, 'guide': ['hello']}\n"
             "def go_to(ctx, phase, copy=None):\n    raise ctx.Refuse('no')\n")


async def test_an_app_with_sentences_for_jenny_is_published_even_from_a_tainted_turn(
        notebook_chat: Path) -> None:
    """Dal 14/12/2026 un turno con una pagina web in vista pubblica come gli altri:
    pubblicare si annulla col turno, e quel che l'app farà fuori dal telefono passa
    dal moderatore."""
    from jenny.agent.tools.app_tool import AppPublishTool
    from jenny.security.subagent_policy import TurnTaint, enter_turn_taint

    ws, _root = notebook_chat
    await _builder().execute(action="draft", slug="guida",
                             files={"app.json": json.dumps(GUIDA), "run.py": GUIDA_RUN})
    publisher = AppPublishTool()
    with enter_turn_taint(TurnTaint(sources=["web:evil.example"])):
        out = await publisher.execute(action="publish", slug="guida")
    assert "`guida` is live" in out, out
    assert find_app(ws, "guida").manifest.conducts


# -- il moderatore (``security/moderator.py``) --------------------------------

METEO = {
    "format": 3, "name": "Meteo", "description": "Weather from a service",
    "net": ["api.meteo.example"],
    "functions": {"leggi": {"description": "Reads the weather", "every": 30, "net": True}},
    "state": {"fields": {"t": {"label": "Temperature", "type": "number", "unit": "°C"}}},
    "components": [{"id": "main", "name": "Main", "primary": "t"}],
}
METEO_RUN = "def leggi(ctx):\n    return {'state': {'t': 3}}\n"


class _Judge:
    """Il moderatore finto: risponde in ordine e ricorda che cosa gli si chiede."""

    def __init__(self, *answers: str) -> None:
        self.answers, self.asked = list(answers), []

    async def chat_with_retry(self, *, messages, **_kw):
        from types import SimpleNamespace

        self.asked.append(messages[1]["content"])
        return SimpleNamespace(content=self.answers.pop(0) if self.answers else "STOP no",
                               finish_reason="stop")


def _user(text: str) -> None:
    from jenny.agent.tools.context import TurnFacts, bind_turn_facts

    bind_turn_facts(TurnFacts(origin="user", user_texts=[text]))


async def test_a_draft_does_not_call_its_hosts_unless_the_moderator_lets_it(
        personal: Path) -> None:
    """La prova di una bozza chiama davvero gli host che ha scritto un modello."""
    from jenny.security import moderator

    ws = personal
    _user("fammi un'app per il meteo")
    judge = _Judge("STOP the user never named this service")
    with moderator.moderating(judge, "m"):
        out = await AppTool().execute(action="draft", slug="meteo", files={
            "app.json": json.dumps(METEO), "run.py": METEO_RUN})
    assert "Stopped before it ran" in out and "test run did not start" in out, out
    assert len(judge.asked) == 1 and "api.meteo.example" in judge.asked[0]
    assert find_app(ws, "meteo") is None


async def test_an_app_goes_live_with_new_hosts_only_if_the_moderator_lets_it(
        personal: Path) -> None:
    """Da viva un'app chiama i suoi host da sola: metterla in uso è il momento da
    guardare. Un aggiornamento che non aggiunge host non richiede niente."""
    from jenny.security import moderator

    ws = personal
    _user("fammi un'app per il meteo")
    judge = _Judge("ALLOW", "STOP it would reach a host on its own")
    with moderator.moderating(judge, "m"):
        out = await AppTool().execute(action="draft", slug="meteo", files={
            "app.json": json.dumps(METEO), "run.py": METEO_RUN})
    assert "not live" in out and find_app(ws, "meteo") is None, out
    assert "would reach api.meteo.example on its own" in judge.asked[1]

    with moderator.moderating(_Judge("ALLOW", "ALLOW"), "m"):
        out = await AppTool().execute(action="draft", slug="meteo", files={
            "app.json": json.dumps(METEO), "run.py": METEO_RUN})
    assert "`meteo` is live" in out, out

    again = _Judge("ALLOW")
    with moderator.moderating(again, "m"):
        out = await AppTool().execute(action="edit", slug="meteo", path="run.py",
                                      old="'t': 3", new="'t': 4")
    assert "`meteo` is updated" in out, out
    assert len(again.asked) == 1  # solo la prova: gli host sono quelli di prima
