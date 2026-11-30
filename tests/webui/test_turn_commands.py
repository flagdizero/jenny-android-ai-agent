"""I comandi ``turn.*``: «Ho fatto» sotto una risposta, e tornare a prima.

Un turno scrive nel suo registro (``turn-<id>``), crea un promemoria e cerca sul
web; la casa chiede i conti (``turn.summaries``), l'elenco con l'anteprima
(``turn.work``), torna a prima (``turn.undo``) e ci ripensa (``turn.redo``).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from jenny import db as jdb
from jenny.agent import turn_work
from jenny.agent.tools.android_web import AndroidWebFetchTool, AndroidWebSearchTool
from jenny.agent.tools.browser import BrowserOpenTool
from jenny.agent.write_journal import bind_journal, journal_for
from jenny.bus.events import WEBUI_TURN_METADATA_KEY
from jenny.cron.service import CronService
from jenny.cron.types import CronSchedule
from jenny.security.subagent_policy import check_write, settle_writes
from jenny.webui.commands import CommandError, dispatch_command

TURN = "t-1700000000-abc"


@pytest.fixture(autouse=True)
def _close_databases():
    yield
    jdb.close_all()


@pytest.fixture
async def world(tmp_path: Path):
    root = tmp_path / "workspace"
    (root / "notes").mkdir(parents=True)
    (root / "notes" / "a.md").write_text("before", encoding="utf-8")
    cron = CronService(root, on_job=lambda _: asyncio.sleep(0))
    cron._running = True
    notes: list[tuple[str, str]] = []
    ledger: list[tuple[str, bool]] = []
    rows: list[tuple[str, str, bool]] = []
    helpers = SimpleNamespace(busy=False)

    def set_turn_notes(turn: str, *, retracted: bool) -> int:
        ledger.append((turn, retracted))
        return 2

    def set_turn_undone(session: str, turn: str, *, undone: bool) -> int:
        rows.append((session, turn, undone))
        return 2

    ctx = SimpleNamespace(
        get_workspace_root=lambda: root,
        get_cron_service=lambda: cron,
        get_subagent_manager=lambda: SimpleNamespace(working_for_turn=lambda t: helpers.busy),
        get_plan_driver=lambda: SimpleNamespace(
            host=SimpleNamespace(append_note=lambda s, text: notes.append((s, text)),
                                 set_turn_notes=set_turn_notes,
                                 set_turn_undone=set_turn_undone)),
    )
    yield SimpleNamespace(root=root, cron=cron, ctx=ctx, notes=notes, helpers=helpers,
                          ledger=ledger, rows=rows)
    cron.stop()


def _do_a_turn(w, *, write=True, job=True, search=True) -> str | None:
    ref = turn_work.ref_for(w.root, TURN, session="websocket:default", chat="websocket:default")
    job_id = None
    with turn_work.bound(ref), bind_journal(journal_for(w.root, turn_work.turn_journal_key(TURN))):
        if write:
            path = w.root / "notes" / "a.md"
            check_write(path)
            path.write_text("after", encoding="utf-8")
            settle_writes("write_file")
        if job:
            created = w.cron.add_job(
                name="acqua", schedule=CronSchedule(kind="every", every_ms=3_600_000), message="bevi",
                session_key="websocket:default", origin_channel="websocket", origin_chat_id="default")
            turn_work.note_job(created.id, "acqua")
            job_id = created.id
        if search:
            # Dalla dichiarazione dello strumento vero, come fa il runner: una nota
            # scritta a mano qui aveva un ``what`` che nessuno strumento dichiara,
            # e il test passava mentre ogni ricerca prendeva la riga.
            turn_work.note_tool(object.__new__(AndroidWebSearchTool), {"query": "meteo"})
    return job_id


async def test_a_turn_that_touched_things_gets_its_counts(world) -> None:
    _do_a_turn(world)
    out = await dispatch_command(world.ctx, "turn.summaries", {"turns": [TURN, "t-other"]})
    assert out["turns"] == {TURN: {"files": 1, "jobs": 1, "others": 1, "working": False,
                                   "state": "open", "kept": False}}


async def test_a_turn_that_only_searched_gets_no_row(world) -> None:
    _do_a_turn(world, write=False, job=False)
    out = await dispatch_command(world.ctx, "turn.summaries", {"turns": [TURN]})
    assert out["turns"] == {}


async def test_a_turn_that_only_opened_pages_gets_no_row(world) -> None:
    ref = turn_work.ref_for(world.root, TURN, session="websocket:default", chat="websocket:default")
    with turn_work.bound(ref):
        turn_work.note_tool(object.__new__(AndroidWebFetchTool), {"url": "https://x.example"})
        turn_work.note_tool(object.__new__(BrowserOpenTool), {"url": "https://y.example"})
    assert len(turn_work.read_row(world.root, TURN)["notes"]) == 2
    out = await dispatch_command(world.ctx, "turn.summaries", {"turns": [TURN]})
    assert out["turns"] == {}


async def test_back_to_before_the_turn_and_undo_of_it(world) -> None:
    job_id = _do_a_turn(world)
    work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
    kinds = sorted(i["kind"] for i in work["items"])
    assert kinds == ["egress", "file", "job"]
    assert work["expect_end"]

    out = await dispatch_command(world.ctx, "turn.undo", {"turn": TURN, "expect_end": work["expect_end"]})
    assert out["restored"] == 1 and out["jobs"] == 1
    assert (world.root / "notes" / "a.md").read_text(encoding="utf-8") == "before"
    assert world.cron.get_job(job_id) is None
    assert world.notes and "went back" in world.notes[-1][1]
    with pytest.raises(CommandError) as err:
        await dispatch_command(world.ctx, "turn.undo", {"turn": TURN})
    assert err.value.code == "bad_state"

    again = await dispatch_command(world.ctx, "turn.redo", {"turn": TURN})
    assert again["jobs"] == 1
    assert (world.root / "notes" / "a.md").read_text(encoding="utf-8") == "after"
    assert world.cron.get_job(job_id) is not None
    assert (await dispatch_command(world.ctx, "turn.work", {"turn": TURN}))["state"] == "open"


async def test_back_and_undo_of_it_work_more_than_once(world) -> None:
    """Tornare a prima, ripensarci, e di nuovo: il secondo «Annulla» rimette i file.

    Il registro del ritorno teneva le righe del giro prima, e il secondo redo
    non rimetteva niente pur riaprendo il turno.
    """
    _do_a_turn(world, job=False, search=False)
    page = world.root / "notes" / "a.md"
    for _ in range(3):
        work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
        back = await dispatch_command(
            world.ctx, "turn.undo", {"turn": TURN, "expect_end": work["expect_end"]})
        assert back["restored"] == 1
        assert page.read_text(encoding="utf-8") == "before"
        again = await dispatch_command(world.ctx, "turn.redo", {"turn": TURN})
        assert again["restored"] == 1
        assert page.read_text(encoding="utf-8") == "after"


async def test_a_file_changed_after_the_preview_is_a_conflict(world) -> None:
    _do_a_turn(world, job=False, search=False)
    work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
    (world.root / "notes" / "a.md").write_text("someone else", encoding="utf-8")
    with pytest.raises(CommandError) as err:
        await dispatch_command(world.ctx, "turn.undo", {"turn": TURN, "expect_end": work["expect_end"]})
    assert err.value.code == "conflict"
    assert (world.root / "notes" / "a.md").read_text(encoding="utf-8") == "someone else"


async def test_not_while_a_helper_of_the_turn_is_working(world) -> None:
    _do_a_turn(world)
    world.helpers.busy = True
    summaries = await dispatch_command(world.ctx, "turn.summaries", {"turns": [TURN]})
    assert summaries["turns"][TURN]["working"] is True
    assert (await dispatch_command(world.ctx, "turn.work", {"turn": TURN}))["expect_end"] is None
    with pytest.raises(CommandError) as err:
        await dispatch_command(world.ctx, "turn.undo", {"turn": TURN})
    assert err.value.code == "busy"
    assert (world.root / "notes" / "a.md").read_text(encoding="utf-8") == "after"


async def test_not_while_the_turn_itself_is_still_running(world) -> None:
    """Un turno in corso non si riporta a prima: Jenny ci scriverebbe sopra."""
    ref = turn_work.begin(
        world.root, {WEBUI_TURN_METADATA_KEY: TURN}, session="websocket:default",
        chat="websocket:default")
    journal = journal_for(world.root, turn_work.turn_journal_key(TURN))
    with turn_work.bound(ref), bind_journal(journal):
        path = world.root / "notes" / "a.md"
        check_write(path)
        path.write_text("after", encoding="utf-8")
        settle_writes("write_file")

    work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
    assert work["running"] is True and work["expect_end"] is None
    assert [i["label"] for i in work["items"]] == ["notes/a.md"]
    with pytest.raises(CommandError) as err:
        await dispatch_command(world.ctx, "turn.undo", {"turn": TURN})
    assert err.value.code == "running"
    assert path.read_text(encoding="utf-8") == "after"

    turn_work.end(ref, journal)
    work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
    assert work["running"] is False and work["expect_end"]
    out = await dispatch_command(world.ctx, "turn.undo", {"turn": TURN, "expect_end": work["expect_end"]})
    assert out["restored"] == 1
    assert path.read_text(encoding="utf-8") == "before"


async def test_a_turn_whose_task_died_is_not_running_for_ever() -> None:
    """Se la fine del turno salta, il segno «in corso» cade col task che lo portava."""
    turn = "t-1700000001-dead"

    async def a_turn_that_never_ends_properly() -> None:
        turn_work.begin(Path("."), {WEBUI_TURN_METADATA_KEY: turn})
        assert turn_work.in_flight(turn)

    await asyncio.create_task(a_turn_that_never_ends_properly())
    assert not turn_work.in_flight(turn)


async def test_bad_ids_are_refused(world) -> None:
    for params in ({"turn": "../x"}, {"turn": ""}, {}):
        with pytest.raises(CommandError) as err:
            await dispatch_command(world.ctx, "turn.work", params)
        assert err.value.code == "bad_request"
    with pytest.raises(CommandError):
        await dispatch_command(world.ctx, "turn.summaries", {"turns": "x"})
    with pytest.raises(CommandError):
        await dispatch_command(world.ctx, "turn.redo", {"turn": TURN})


async def test_going_back_retracts_the_turns_notes_and_undoing_it_puts_them_back(world) -> None:
    """Una nota presa in un turno è un file e una riga del registro: i file li
    rimette l'annulla, la riga va ritirata, o Dream la riscriverebbe sulle pagine."""
    _do_a_turn(world, job=False, search=False)

    back = await dispatch_command(world.ctx, "turn.undo", {"turn": TURN})
    again = await dispatch_command(world.ctx, "turn.redo", {"turn": TURN})

    assert world.ledger == [(TURN, True), (TURN, False)]
    assert back["notes"] == 2 and again["notes"] == 2


async def test_going_back_marks_the_turns_rows_and_undoing_it_unmarks_them(world) -> None:
    """Le righe del turno restano nella conversazione, segnate: Dream alla
    chiusura non le rilegge come fatti (``history_meta.UNDONE_META``). La
    sessione è quella che la riga del turno ha preso quando è nata."""
    _do_a_turn(world, search=False)

    await dispatch_command(world.ctx, "turn.undo", {"turn": TURN})
    await dispatch_command(world.ctx, "turn.redo", {"turn": TURN})

    assert world.rows == [("websocket:default", TURN, True), ("websocket:default", TURN, False)]


async def test_a_turn_that_only_made_a_reminder_can_go_back(world) -> None:
    # Un turno senza file non ha registro da rivedere, ma il suo promemoria si
    # toglie: senza gettone la casa non mostrava «Torna a prima» (29/11/2026).
    job_id = _do_a_turn(world, write=False, search=False)
    work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
    assert [i["kind"] for i in work["items"]] == ["job"]
    assert work["expect_end"]

    out = await dispatch_command(world.ctx, "turn.undo", {"turn": TURN, "expect_end": work["expect_end"]})
    assert out["jobs"] == 1 and out["restored"] == 0
    assert world.cron.get_job(job_id) is None

    again = await dispatch_command(world.ctx, "turn.redo", {"turn": TURN})
    assert again["jobs"] == 1
    assert world.cron.get_job(job_id) is not None


async def test_a_turn_with_nothing_to_take_back_has_no_token(world) -> None:
    _do_a_turn(world, write=False, job=False, search=False)
    ref = turn_work.ref_for(world.root, TURN, session="websocket:default", chat="websocket:default")
    with turn_work.bound(ref):
        turn_work.note_tool(object.__new__(BrowserOpenTool), {"url": "https://example.com"})
    work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
    assert work["items"] and not any(i.get("undoable") for i in work["items"])
    assert work["expect_end"] is None


async def test_a_file_written_after_a_reminder_only_preview_is_a_conflict(world) -> None:
    job_id = _do_a_turn(world, write=False, search=False)
    work = await dispatch_command(world.ctx, "turn.work", {"turn": TURN})
    with bind_journal(journal_for(world.root, turn_work.turn_journal_key(TURN))):
        path = world.root / "notes" / "a.md"
        check_write(path)
        path.write_text("after", encoding="utf-8")
        settle_writes("write_file")
    with pytest.raises(CommandError) as err:
        await dispatch_command(world.ctx, "turn.undo", {"turn": TURN, "expect_end": work["expect_end"]})
    assert err.value.code == "conflict"
    assert world.cron.get_job(job_id) is not None
    assert (world.root / "notes" / "a.md").read_text(encoding="utf-8") == "after"


async def test_that_is_fine_is_kept_on_the_turns_row(world) -> None:
    """«Va bene così» sulla scheda di un riordino: la chat riaperta domani la trova chiusa."""
    _do_a_turn(world)
    await dispatch_command(world.ctx, "turn.keep", {"turn": TURN, "kept": True})
    out = await dispatch_command(world.ctx, "turn.summaries", {"turns": [TURN]})
    assert out["turns"][TURN]["kept"] is True
    assert (await dispatch_command(world.ctx, "turn.work", {"turn": TURN}))["kept"] is True
    await dispatch_command(world.ctx, "turn.keep", {"turn": TURN, "kept": False})
    out = await dispatch_command(world.ctx, "turn.summaries", {"turns": [TURN]})
    assert out["turns"][TURN]["kept"] is False
    with pytest.raises(CommandError) as err:
        await dispatch_command(world.ctx, "turn.keep", {"turn": TURN, "kept": "yes"})
    assert err.value.code == "bad_request"


async def test_before_and_after_shows_only_the_pages_of_a_place(world) -> None:
    """«Prima e dopo»: la pagina com'era, dal registro del turno; un file fuori
    dalle pagine di un posto (qui ``notes/a.md``) non c'entra."""
    page = world.root / "wikis" / "piante" / "wiki" / "ficus.md"
    page.parent.mkdir(parents=True)
    page.write_text("# Ficus\n\n## Cure\n\nAnnaffiare poco.\n\n## Vaso\n\nDa 30 cm.\n",
                    encoding="utf-8")
    ref = turn_work.ref_for(world.root, TURN, session="websocket:default", chat="websocket:default")
    with turn_work.bound(ref), bind_journal(journal_for(world.root, turn_work.turn_journal_key(TURN))):
        for path, text in ((page, "# Ficus\n\n## Cure\n\nAnnaffiare poco.\n"),
                           (world.root / "notes" / "a.md", "after")):
            check_write(path)
            path.write_text(text, encoding="utf-8")
            settle_writes("write_file")
    out = await dispatch_command(world.ctx, "turn.compare", {"turn": TURN})
    assert [p["title"] for p in out["pages"]] == ["Ficus"]
    assert [(r["text"], r["h"]) for r in out["pages"][0]["rows"] if r.get("gone")] == [
        ("Vaso", True), ("Da 30 cm.", False)]
