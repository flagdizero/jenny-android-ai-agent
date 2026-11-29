"""Il tool ``board`` dell'editore dei quaderni.

Sta in uno scope suo (``notebook``) e solo lì: né la chat né ``operator`` lo
ereditano. Lavora per la chat di un quaderno, mai in sola lettura, e ogni
scrittura avvisa la bacheca aperta. Il giro che conta è quello del 09/10/2026:
una scheda che raccoglie più piante diventa una scheda per pianta, coi cassetti
scritti.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.agent.tools.board import BoardTool
from jenny.agent.tools.context import (
    RequestContext,
    ToolContext,
    bind_request_context,
    reset_request_context,
)
from jenny.agent.tools.file_state import FileStates
from jenny.agent.tools.loader import ToolLoader
from jenny.agent.tools.registry import ToolRegistry
from jenny.board import model
from jenny.board.store import mutate_board, read_board, read_card_summary
from jenny.config.schema import ToolsConfig
from jenny.runtime import ui_events
from jenny.security.workspace_access import (
    bind_workspace_scope,
    build_workspace_scope,
    reset_workspace_scope,
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "workspace" / "wikis" / "piante"
    (root / "wiki" / "entities").mkdir(parents=True)
    (root / "raw" / "journal").mkdir(parents=True)
    for name in ("Ginkgo", "Fico", "Prunus"):
        (root / "wiki" / "entities" / f"{name}.md").write_text(f"# {name}\n\nArrivato l'8.\n")

    def apply(board):
        board["skeleton"] = ["Identità", "Vaso"]
        board["cards"].append({
            "id": "nuove", "title": "Nuove piante del balcone",
            "pages": ["entities/Ginkgo.md", "entities/Fico.md", "entities/Prunus.md"],
            "pos": {"x": 5, "y": 6, "by": "jenny"},
        })

    mutate_board(root, apply)
    return root


@pytest.fixture
def notebook_chat(root: Path):
    scope = bind_workspace_scope(build_workspace_scope(root, "restricted"))
    req = bind_request_context(RequestContext(channel="websocket", chat_id="project:piante",
                                              session_key="project:piante"))
    try:
        yield root
    finally:
        reset_request_context(req)
        reset_workspace_scope(scope)


@pytest.fixture
async def cron(root: Path, monkeypatch):
    """Lo scheduler del workspace del quaderno: un promemoria è un suo job."""
    from jenny.runtime.context import get_runtime_context
    from tests.support.cron import running_cron

    workspace = root.parents[1]
    monkeypatch.setattr(get_runtime_context(), "workspace_dir", workspace)
    async with running_cron(workspace) as service:
        yield service


def _notes(cron) -> list[dict]:
    from jenny.board.cron_link import notebook_jobs, notes_from_jobs

    return notes_from_jobs(notebook_jobs(cron, "piante"), "Europe/Rome")


@pytest.fixture
def announced(monkeypatch):
    seen: list[str] = []

    async def collect(event: dict) -> None:
        if event.get("_board_changed"):
            seen.append(event["notebook"])

    ui_events.set_publisher(collect)
    yield seen
    ui_events.set_publisher(None)


@pytest.mark.parametrize("scope", ["subagent", "apps", "remote"])
def test_the_other_helpers_do_not_inherit_the_board_tool(scope: str, tmp_path: Path) -> None:
    ctx = ToolContext(config=ToolsConfig(), workspace=str(tmp_path), file_states=FileStates())
    assert "board" not in ToolLoader().load(ctx, ToolRegistry(), scope=scope)


@pytest.mark.parametrize("scope", ["core", "orchestrator", "notebook"])
def test_jenny_and_the_notebook_editor_have_the_board_tool(scope: str, tmp_path: Path) -> None:
    """Dal 26/11/2026 Jenny cambia la bacheca da sé: prima serviva un aiutante."""
    ctx = ToolContext(config=ToolsConfig(), workspace=str(tmp_path), file_states=FileStates())
    assert "board" in ToolLoader().load(ctx, ToolRegistry(), scope=scope)


def test_the_editor_loads_the_board_once(tmp_path: Path) -> None:
    """L'editore carica ``subagent`` e ``notebook`` nello stesso registro: una
    classe in tutti e due sarebbe un errore all'avvio."""
    ctx = ToolContext(config=ToolsConfig(), workspace=str(tmp_path), file_states=FileStates())
    registry = ToolRegistry()
    ToolLoader().load(ctx, registry, scope="subagent")
    ToolLoader().load(ctx, registry, scope="notebook")
    assert {"board", "page", "note", "notebook"} <= set(registry.tool_names)


async def test_one_card_per_plant_with_its_drawer(notebook_chat: Path, announced) -> None:
    root = notebook_chat
    tool = BoardTool()
    shown = await tool.execute(action="show")
    assert "`nuove` «Nuove piante del balcone»" in shown and "never written" in shown

    out = await tool.execute(action="add_card", title="Ginkgo", pages=["entities/Ginkgo.md"],
                             glyph="tree", near="nuove")
    assert "Drawers to rewrite" in out and "`ginkgo`" in out and "`nuove`" in out
    out = await tool.execute(action="remove_card", card="Nuove piante del balcone")
    assert "in the trash" in out
    out = await tool.execute(action="write_drawer", card="ginkgo", brief="Maschio, innestato.",
                             sections=[{"title": "Identità", "text": "Ginkgo maschio.",
                                        "sources": ["entities/Ginkgo.md"]}])
    assert "1 sections" in out, out

    board = read_board(root)
    ginkgo = model.card_by_id(board, "ginkgo")
    assert ginkgo["titleBy"] == "user" and ginkgo["pages"] == ["entities/Ginkgo.md"]
    assert [r["card"]["id"] for r in board["removedCards"]] == ["nuove"]
    assert read_card_summary(root, "ginkgo")["brief"] == "Maschio, innestato."
    assert "up to date" in await tool.execute(action="show")
    assert announced == ["piante"] * 3, "ogni scrittura ridisegna la bacheca aperta"


async def test_show_names_the_pages_that_are_gone_and_remove_pages_takes_them_off(
    notebook_chat: Path, announced,
) -> None:
    """Una pagina cancellata resta sulla scheda finché qualcuno la toglie: ``show``
    la deve dire, e l'editore la deve poter togliere (il tool non sapeva farlo)."""
    root = notebook_chat
    (root / "wiki" / "entities" / "Fico.md").unlink()
    shown = await BoardTool().execute(action="show")
    assert "pages: entities/Ginkgo.md, entities/Prunus.md" in shown, shown
    assert "MISSING (no such file): entities/Fico.md" in shown
    assert "1 page(s) on cards no longer exist" in shown and "remove_pages" in shown

    out = await BoardTool().execute(action="write_drawer", card="nuove", brief="Due piante.",
                                    sections=[{"title": "Identità", "text": "Ginkgo e Prunus.",
                                               "sources": ["entities/Ginkgo.md"]}])
    assert "1 sections" in out, out
    out = await BoardTool().execute(action="remove_pages", pages=["entities/Fico.md"])
    assert "`nuove`: entities/Fico.md" in out and "Drawers to rewrite" not in out, out
    assert model.card_by_id(read_board(root), "nuove")["pages"] == [
        "entities/Ginkgo.md", "entities/Prunus.md"]
    assert "MISSING" not in await BoardTool().execute(action="show")
    assert announced == ["piante"] * 2

    out = await BoardTool().execute(action="remove_pages", pages=["entities/Prunus.md"],
                                    card="nuove")
    assert "Drawers to rewrite" in out and "`nuove`" in out, "una pagina vera cambia il cassetto"
    assert (root / "wiki" / "entities" / "Prunus.md").exists()
    out = await BoardTool().execute(action="remove_pages", pages=["entities/Prunus.md"])
    assert out.startswith("None of those pages was on any card"), out
    out = await BoardTool().execute(action="remove_pages", pages=["entities/Ginkgo.md"],
                                    card="Nuove piante del balcone")
    assert "`nuove`: entities/Ginkgo.md" in out
    out = await BoardTool().execute(action="remove_pages", pages=["entities/Ginkgo.md"],
                                    card="nuove")
    assert out.startswith("None of those pages was on that card"), out


async def test_a_drawer_cites_only_its_own_pages(notebook_chat: Path) -> None:
    out = await BoardTool().execute(action="write_drawer", card="nuove", brief="x", sections=[
        {"title": "Identità", "text": "y", "sources": ["entities/Altro.md"]}])
    assert out.startswith("Drawer not written") and read_card_summary(notebook_chat, "nuove") is None


async def test_the_main_chat_has_no_board_of_its_own(root: Path) -> None:
    workspace = root.parents[1]
    scope = bind_workspace_scope(build_workspace_scope(workspace, "restricted"))
    try:
        out = await BoardTool(workspace=workspace).execute(action="remove_card", card="nuove")
    finally:
        reset_workspace_scope(scope)
    assert out.startswith("Not from here")
    assert model.card_by_id(read_board(root), "nuove") is not None


async def test_from_the_main_chat_a_board_is_read_by_naming_its_notebook(root: Path) -> None:
    workspace = root.parents[1]
    scope = bind_workspace_scope(build_workspace_scope(workspace, "restricted"))
    try:
        shown = await BoardTool(workspace=workspace).execute(action="show", notebook="piante")
    finally:
        reset_workspace_scope(scope)
    assert "Nuove piante del balcone" in shown


async def test_from_the_main_chat_a_board_changes_only_when_the_user_named_it(
    root: Path,
) -> None:
    from jenny.agent.tools.context import TurnFacts, bind_turn_facts, reset_turn_facts

    workspace = root.parents[1]
    scope = bind_workspace_scope(build_workspace_scope(workspace, "restricted"))
    tool = BoardTool(workspace=workspace)
    try:
        unnamed = await tool.execute(action="rename_card", card="nuove", title="Alberi",
                                     notebook="piante")
        facts = bind_turn_facts(TurnFacts(
            origin="user", user_texts=["nel quaderno piante chiama la scheda Alberi"]))
        try:
            named = await tool.execute(action="rename_card", card="nuove", title="Alberi",
                                       notebook="piante")
        finally:
            reset_turn_facts(facts)
    finally:
        reset_workspace_scope(scope)
    assert "did not name the notebook 'piante'" in unnamed
    assert named == "Renamed."
    assert model.card_by_id(read_board(root), "nuove")["title"] == "Alberi"


async def test_a_reminder_that_fires_reads_the_board_and_does_not_change_it(
    notebook_chat: Path,
) -> None:
    """Una scrittura qui vale come dell'utente, e in quel turno l'utente non c'è."""
    from jenny.cron.session_turns import CRON_TRIGGER_META

    req = bind_request_context(RequestContext(
        channel="websocket", chat_id="project:piante", session_key="cron:nb:piante/acqua",
        metadata={CRON_TRIGGER_META: {"job_id": "acqua"}}))
    try:
        shown = await BoardTool().execute(action="show")
        out = await BoardTool().execute(action="remove_card", card="nuove")
    finally:
        reset_request_context(req)
    assert "Nuove piante del balcone" in shown
    assert out.startswith("Not now")
    assert model.card_by_id(read_board(notebook_chat), "nuove") is not None


async def test_not_in_a_read_only_turn(notebook_chat: Path) -> None:
    scope = bind_workspace_scope(
        build_workspace_scope(notebook_chat, "restricted").without_write_access())
    try:
        out = await BoardTool().execute(action="remove_card", card="nuove")
        shown = await BoardTool().execute(action="show")
    finally:
        reset_workspace_scope(scope)
    assert "read-only" in out.lower() or "read only" in out.lower(), out
    assert "Nuove piante" in shown
    assert model.card_by_id(read_board(notebook_chat), "nuove") is not None


async def test_the_editor_works_for_the_chat_it_came_from(root: Path) -> None:
    """Dentro il giro dell'editore la sessione di richiesta e' la sua: conta quella d'origine."""
    scope = bind_workspace_scope(build_workspace_scope(root, "restricted"))
    req = bind_request_context(RequestContext(channel="internal", chat_id="x",
                                              session_key="subagent:abc"))
    try:
        out = await BoardTool(origin_session_key="project:piante").execute(
            action="rename_card", card="nuove", title="Alberi")
    finally:
        reset_request_context(req)
        reset_workspace_scope(scope)
    assert out == "Renamed."
    assert model.card_by_id(read_board(root), "nuove")["title"] == "Alberi"


async def test_a_card_restored_without_pages_says_so(notebook_chat: Path) -> None:
    """Sull'emulatore l'editore ha girato a vuoto quindici chiamate cercando di
    scrivere il cassetto di una scheda tornata vuota: lo strumento non lo diceva."""
    tool = BoardTool()
    await tool.execute(action="move_pages", card="nuove", pages=["entities/Ginkgo.md"])
    await tool.execute(action="add_card", title="Altre", pages=["entities/Fico.md",
                                                                 "entities/Prunus.md"])
    await tool.execute(action="move_pages", card="altre", pages=["entities/Ginkgo.md"])
    await tool.execute(action="remove_card", card="nuove")
    out = await tool.execute(action="restore_card", card="nuove")
    assert "with no pages" in out and "move_pages" in out
    assert "none (no pages to write it from)" in await tool.execute(action="show")


async def test_the_editor_is_told_what_a_removal_paused(notebook_chat: Path) -> None:
    """Sull'emulatore l'editore ha letto ``cron/jobs.json`` a mano per saperlo."""
    import asyncio

    class _Cron:
        def __init__(self) -> None:
            self.paused: dict[str, bool] = {}

        def set_paused(self, job_id: str, paused: bool) -> str:
            asyncio.get_running_loop()  # come il servizio vero: solo sul loop
            self.paused[job_id] = paused
            return "paused" if paused else "resumed"

        def get_job(self, job_id: str) -> object:
            return object()

        def list_jobs(self, include_disabled: bool = False) -> list:
            from types import SimpleNamespace

            link = {"notebook": notebook_chat.name, "card": "nuove", "section": "@auto"}
            return [SimpleNamespace(id="j1", payload=SimpleNamespace(board=link))]

        def jobs_of_notebook(self, notebook: str) -> list:
            return [j for j in self.list_jobs() if j.payload.board["notebook"] == notebook]

    cron = _Cron()
    tool = BoardTool(cron=cron)
    out = await tool.execute(action="remove_card", card="nuove")
    assert "1 cron job(s) — is paused until restore_card" in out, out
    out = await tool.execute(action="restore_card", card="nuove")
    assert "is running again" in out and cron.paused == {"j1": False}


def test_the_editor_built_by_the_manager_has_the_cron_and_the_time_zone(tmp_path: Path) -> None:
    """Il ctx dei subagent non portava il servizio cron: sull'emulatore l'editore
    toglieva Prunus e il suo promemoria restava armato (09/10/2026)."""
    from jenny.agent.agent_types import get_agent_type
    from tests.agent.test_subagent_send import _manager

    cron = object()
    sm = _manager(tmp_path, cron_service=cron, timezone="Europe/Rome")
    registry = sm._build_tools(agent_type=get_agent_type("notebook-editor"),
                               origin_session_key="project:piante", lineage_id="lin1")
    tool = registry.get("board")
    assert tool is not None and tool._cron is cron and tool._timezone == "Europe/Rome"
    assert registry.get("cron") is None, "il tool cron resta fuori dai subagent"


async def test_the_board_shows_a_photo_with_its_path_and_note(notebook_chat: Path) -> None:
    mutate_board(notebook_chat, lambda b: model.card_by_id(b, "nuove")["userSections"].extend([
        {"id": "s-photo", "kind": "photo", "created": "2026-10-14T17:48:43+02:00",
         "path": "raw/photos/nuove-1.jpg", "caption": "Il fico ha messo due foglie"},
        {"id": "s-photo-2", "kind": "photo", "created": "2026-10-14T18:00:00+02:00",
         "path": "raw/photos/nuove-2.jpg", "caption": ""},
    ]))
    shown = await BoardTool().execute(action="show")
    assert "`s-photo` photo raw/photos/nuove-1.jpg «Il fico ha messo due foglie»" in shown
    # Senza nota, il percorso e basta.
    assert "`s-photo-2` photo raw/photos/nuove-2.jpg" in shown
    assert "nuove-2.jpg «" not in shown


async def test_show_lists_the_automations_of_cards_and_of_the_notebook(notebook_chat: Path,
                                                                       tmp_path: Path,
                                                                       monkeypatch) -> None:
    """L'editore vede anche i cron: quelli di una scheda e quelli di tutto il quaderno."""
    from support.cron import seed_jobs

    seed_jobs(tmp_path, [
        {"id": "ab12cd34", "name": "Meteo", "enabled": True, "schedule": {"kind": "every", "everyMs": 3_600_000},
         "payload": {"board": {"notebook": notebook_chat.name, "card": "nuove",
                               "section": "@auto"}}},
        {"id": "ef56ab78", "name": "Gelo", "pausedAtMs": 1, "enabled": False,
         "schedule": {"kind": "every", "everyMs": 3_600_000},
         "payload": {"board": {"notebook": notebook_chat.name, "card": "@notebook",
                               "section": "@auto"}}},
    ])
    monkeypatch.setattr("jenny.config.paths.get_workspace_path", lambda: tmp_path)
    out = await BoardTool().execute(action="show")
    assert "- `ab12cd34` on `nuove`: Meteo" in out
    assert "- `ef56ab78` on the whole notebook: Gelo (paused)" in out


async def test_the_editor_can_add_a_reminder_for_the_whole_notebook(notebook_chat: Path,
                                                                     announced, cron) -> None:
    from jenny.board.cron_link import scope_of

    out = await BoardTool(cron=cron).execute(action="add_reminder", text="Porta dentro le piante",
                                             date="2099-12-01")
    assert "for the whole notebook" in out
    rid = out.split("`")[1]
    job = cron.get_job(rid)
    assert scope_of(job.payload.board) == model.NOTEBOOK and job.schedule.kind == "at"
    assert job.payload.session_key == "project:piante"
    assert f"`{rid}` on the whole notebook: Porta dentro le piante (2099-12-01)" in \
        await BoardTool(cron=cron).execute(action="show")
    assert announced == ["piante"]


async def test_a_reminder_without_the_scheduler_is_not_done(notebook_chat: Path) -> None:
    out = await BoardTool().execute(action="add_reminder", text="x", date="2099-12-01")
    assert out == "Not done: scheduler not running"


async def test_update_reminder_sets_text_date_and_why(notebook_chat: Path, announced,
                                                      cron) -> None:
    """Il contratto del 24/10/2026: un promemoria corretto dall'editore porta anche la
    pagina che lo spiega, e un ``why`` vuoto non lo stacca."""
    tool = BoardTool(cron=cron)
    added = await tool.execute(action="add_reminder", card="nuove", text="Rinvaso",
                               date="2099-03-01")
    rid = added.split("`")[1]
    out = await tool.execute(action="update_reminder", id=rid, why="entities/Fico.md",
                             date="2099-04-01")
    assert out == f"Reminder `{rid}` updated; why: entities/Fico.md."
    [note] = _notes(cron)
    assert cron.get_job(rid).payload.why == "entities/Fico.md"
    assert note["when"]["date"] == "2099-04-01"
    out = await tool.execute(action="update_reminder", id=rid, why="entities/Nessuno.md",
                             text="Non deve cambiare")
    assert out.startswith("Not done: no such page under wiki/"), out
    assert cron.get_job(rid).name == "Rinvaso"
    # Un ``why`` vuoto non stacca niente: per togliere la pagina c'è clear_why.
    out = await tool.execute(action="update_reminder", id=rid, why="", text="Rinvaso grande")
    assert out == f"Reminder `{rid}` updated."
    job = cron.get_job(rid)
    assert job.payload.why == "entities/Fico.md" and job.name == "Rinvaso grande"
    out = await tool.execute(action="update_reminder", id=rid, clear_why=True)
    assert "no longer points to a page" in out
    assert cron.get_job(rid).payload.why is None
    assert (await tool.execute(action="update_reminder", id=rid, why="")).startswith(
        "Not done: give")


async def test_close_and_drop_reminder(notebook_chat: Path, announced, cron) -> None:
    tool = BoardTool(cron=cron)
    first = (await tool.execute(action="add_reminder", card="nuove", text="Rinvaso",
                                date="2099-03-01")).split("`")[1]
    second = (await tool.execute(action="add_reminder", text="Gelo", date="2099-11",
                                 precision="month")).split("`")[1]
    assert cron.get_job(second).schedule.precision == "month"
    out = await tool.execute(action="close_reminder", id=first)
    assert out == "Done: «Rinvaso» (it is now a line in the journal)."
    assert cron.get_job(first) is None
    assert await tool.execute(action="drop_reminder", id=second) == \
        f"Reminder `{second}` removed."
    assert cron.get_job(second) is None and _notes(cron) == []


# ── Le schede orfane (25/10/2026) ────────────────────────────────────────────


async def test_a_card_with_no_pages_no_drawer_and_no_reminders_goes(notebook_chat: Path,
                                                                    announced) -> None:
    """L'orfano «dentro board.json»: la scheda c'è, il suo file in ``board/cards/``
    no, e non ha pagine né attese. Va nel cestino come le altre, e torna."""
    root = notebook_chat

    def apply(board):
        board["cards"].append({"id": "vuota", "title": "Vuota", "pages": [],
                               "pos": {"x": 300, "y": 6, "by": "jenny"}})

    mutate_board(root, apply)
    assert read_card_summary(root, "vuota") is None
    tool = BoardTool()
    out = await tool.execute(action="remove_card", card="vuota")
    assert out.startswith("«Vuota» is in the trash"), out
    board = read_board(root)
    assert model.card_by_id(board, "vuota") is None
    assert model.removed_card_ids(board) == {"vuota"}
    assert announced == ["piante"]
    assert "back on the board, with no pages" in await tool.execute(action="restore_card",
                                                                    card="vuota")


async def test_a_drawer_with_no_card_is_shown_and_removed(notebook_chat: Path,
                                                          announced) -> None:
    """L'orfano «su disco» della prova 1: ``board/cards/<id>.json`` senza la sua
    scheda. ``remove_card`` rispondeva «card not found» e i tool file non
    scrivono in ``board/``: non lo toglieva nessuno."""
    from jenny.board.store import write_card_summary

    root = notebook_chat
    write_card_summary(root, "acqua-e-ciclo", {"card": "acqua-e-ciclo", "brief": "Acqua."})
    tool = BoardTool()
    shown = await tool.execute(action="show")
    assert "Drawers with no card (remove_card deletes them): `acqua-e-ciclo`" in shown

    out = await tool.execute(action="remove_card", card="Acqua e ciclo")  # anche per titolo
    assert out == ("No card `acqua-e-ciclo` on the board: its leftover drawer "
                   "board/cards/acqua-e-ciclo.json is deleted. Nothing to restore.")
    assert not (root / "board" / "cards" / "acqua-e-ciclo.json").exists()
    assert announced == ["piante"]
    assert "Drawers with no card" not in await tool.execute(action="show")
    # La bacheca non cambia: nessuna voce di cestino per un file derivato.
    assert read_board(root)["removedCards"] == []
    out = await tool.execute(action="remove_card", card="acqua-e-ciclo")
    assert out.startswith("Not done: card not found: acqua-e-ciclo"), out


async def test_drawers_that_are_not_orphans_stay(notebook_chat: Path) -> None:
    """Non orfani: il cassetto di una scheda nel cestino (serve all'Annulla) e
    quelli di una prima bacheca ancora nella busta (la passata li scrive prima
    della risposta)."""
    from jenny.board.store import write_card_summary

    root = notebook_chat
    write_card_summary(root, "nuove", {"card": "nuove", "brief": "Tre piante."})
    write_card_summary(root, "proposta", {"card": "proposta", "brief": "Nella busta."})

    def propose(board):
        board["suggestions"].append({
            "id": "sg-board", "kind": "initial_board", "subject": "", "text": "Una bacheca.",
            "created": model.now_iso(), "skeleton": ["Identità"],
            "cards": [{"id": "proposta", "title": "Proposta", "glyph": "", "pages": []}],
        })

    mutate_board(root, propose)
    tool = BoardTool()
    await tool.execute(action="remove_card", card="nuove")
    assert "Drawers with no card" not in await tool.execute(action="show")
    for ref in ("nuove", "proposta"):
        out = await tool.execute(action="remove_card", card=ref)
        assert out.startswith("Not done: card not found"), out
    assert read_card_summary(root, "nuove") is not None
    assert read_card_summary(root, "proposta") is not None


# ── attach_reminder: un promemoria che c'è già, su una scheda ───────────────


def _orphan_reminder(cron, card: str = "sparita") -> str:
    """Un promemoria la cui scheda non c'è più: il caso del 25/10/2026 sul telefono."""
    from jenny.board.cron_link import add_notebook_job
    from jenny.cron.dates import date_schedule

    return add_notebook_job(cron, "piante", card, name="Rinvaso", message="Rinvaso",
                            schedule=date_schedule("2099-03-01", "Europe/Rome")).id


async def test_attach_reminder_puts_an_orphan_on_a_card_like_add_reminder(
    notebook_chat: Path, announced, cron,
) -> None:
    rid = _orphan_reminder(cron)
    tool = BoardTool(cron=cron)
    shown = await tool.execute(action="show")
    assert f"`{rid}` on `sparita`: Rinvaso (2099-03-01) — NOT ON THE BOARD" in shown, shown

    out = await tool.execute(action="attach_reminder", card="Nuove piante del balcone", id=rid)
    assert out.startswith("Reminder «Rinvaso» is now on `nuove`"), out
    [note] = _notes(cron)
    assert note["card"] == "nuove" and note["id"] != rid, "un job nuovo, nessun doppione"
    assert f"Its id is now `{note['id']}` (it was `{rid}`)." in out
    assert cron.get_job(rid) is None
    assert "NOT ON THE BOARD" not in await tool.execute(action="show")
    # Il tool avvisa la bacheca, e lo smontaggio del job vecchio anche.
    assert set(announced) == {"piante"}


async def test_attach_reminder_twice_changes_nothing(notebook_chat: Path, announced,
                                                     cron) -> None:
    rid = _orphan_reminder(cron, card="nuove")
    out = await BoardTool(cron=cron).execute(action="attach_reminder", card="nuove", id=rid)
    assert out == f"Reminder `{rid}` is already on `nuove`: nothing changed.", out
    assert cron.get_job(rid) is not None


async def test_attach_reminder_to_another_card_moves_it(notebook_chat: Path, cron) -> None:
    tool = BoardTool(cron=cron)
    await tool.execute(action="add_card", title="Ginkgo", pages=["entities/Ginkgo.md"])
    rid = _orphan_reminder(cron, card="nuove")
    out = await tool.execute(action="attach_reminder", card="ginkgo", id=rid)
    assert "is now on `ginkgo`" in out and "it was on `nuove`" in out, out
    [note] = _notes(cron)
    assert note["card"] == "ginkgo"
    out = await tool.execute(action="attach_reminder", id=note["id"])
    assert "is now on the whole notebook" in out and "free sticky note" in out, out
    assert [n["card"] for n in _notes(cron)] == [""]


@pytest.mark.parametrize(("card", "rid", "said"), [
    ("Fico", None, "Not done: card not found: Fico. On the board: «Nuove"),
    ("nuove", "nessuno", "Not done: no reminder `nessuno`"),
])
async def test_attach_reminder_refuses(notebook_chat: Path, cron, card: str, rid: str | None,
                                       said: str) -> None:
    orphan = _orphan_reminder(cron)
    out = await BoardTool(cron=cron).execute(action="attach_reminder", card=card,
                                             id=rid or orphan)
    assert out.startswith(said) and "\n" not in out, out
    assert [n["id"] for n in _notes(cron)] == [orphan]


def test_the_tool_and_the_editor_know_attach_reminder() -> None:
    tool = BoardTool()
    params = tool.parameters["properties"]
    assert "attach_reminder" in params["action"]["enum"]
    assert "attach_reminder (card?, id)" in params["action"]["description"]
    assert "attach_reminder" in params["id"]["description"]
    template = (Path(__file__).parents[3] / "jenny" / "templates" / "agent" / "types"
                / "notebook-editor.md").read_text()
    assert "`attach_reminder` (card, id)" in template
