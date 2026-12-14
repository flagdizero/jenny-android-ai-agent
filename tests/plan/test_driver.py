"""Il driver dei piani a lista, con un ospite finto: il ciclo intero senza il loop.

L'ospite finto risponde alle domande che il driver fa all'agente (turno in volo,
aiutanti, cancellazione, cartella del quaderno, note); il bus finto
raccoglie quel che il driver pubblica. Lo store e le foto sono veri, su un
quaderno vero in una cartella temporanea: le foto sono il punto del piano, e
fingerle vorrebbe dire provare un'altra cosa.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jenny.plan.driver import (
    PLAN_ANSWER_META,
    PLAN_ID_META,
    PLAN_STEP_META,
    PlanCommandError,
    PlanDriver,
    plan_view,
)
from jenny.plan.store import PlanStore
from jenny.security.workspace_access import WORKSPACE_READONLY_METADATA_KEY
from jenny.session.history_meta import (
    INJECTED_EVENT_META,
    PLAN_REMINDER_EVENT,
    PLAN_STEP_EVENT,
)
from tests.support.plan import (
    KEY,
    STEPS,
    FakeBus,
    FakeHost,
    plan_write,
    propose,
    write_file,
)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    nb = ws / "wikis" / "piante"
    write_file(nb, "AGENTS.md", "id: piante")
    write_file(nb, "wiki/index.md", "# indice")
    write_file(nb, "wiki/acero.md", "acero v1")
    write_file(nb, "raw/journal/20261023.md", "diario")
    return ws


@pytest.fixture()
def host(workspace: Path) -> FakeHost:
    return FakeHost(workspace)


@pytest.fixture()
def bus() -> FakeBus:
    return FakeBus()


@pytest.fixture()
def driver(workspace: Path, host: FakeHost, bus: FakeBus) -> PlanDriver:
    return PlanDriver(PlanStore.for_workspace(workspace), bus, host)




async def _propose(driver: PlanDriver, steps: list[dict[str, Any]] | None = None) -> Any:
    text = await propose(driver, "Rifare la wiki", steps or STEPS)
    assert "card" in text, text
    plan = driver.store.open_plan_for("piante")
    assert plan is not None
    return plan


async def _approve(driver: PlanDriver) -> Any:
    plan = await _propose(driver)
    await driver.approve(plan.id, plan.version, [])
    return driver.store.load(plan.id)


_AGENT_TEMPLATES = Path(__file__).resolve().parents[2] / "jenny" / "templates" / "agent"


def _step_messages(bus: FakeBus, event: str = PLAN_STEP_EVENT) -> list[Any]:
    return [m for m in bus.inbound if m.metadata.get(INJECTED_EVENT_META) == event]


# ── proposta ────────────────────────────────────────────────────────────────


async def test_propose_writes_a_proposal_and_tells_the_model_to_wait(
    driver: PlanDriver, bus: FakeBus
) -> None:
    text = await propose(driver, "Rifare la wiki", STEPS)
    assert "do not start" in text
    plan = driver.store.open_plan_for("piante")
    assert plan is not None and plan.status == "proposed"
    assert driver.plan_open(KEY) and not driver.plan_running(KEY)
    assert any(m.metadata.get("_plan_changed") for m in bus.outbound)


async def test_a_second_proposal_supersedes_the_first(driver: PlanDriver) -> None:
    first = await _propose(driver)
    second = await _propose(
        driver, [*STEPS[:2], {"title": "Nuovo", "detail": "x", "done_when": "x", "kind": "check"}]
    )
    assert second.version == 2 and second.replaces == first.id
    assert driver.store.load(first.id).status == "superseded"
    assert [s.tag for s in second.steps] == [None, None, "new"]


async def test_propose_refuses_outside_a_notebook(driver: PlanDriver) -> None:
    assert (await driver.propose("unified:default", "x", STEPS)).startswith("Error")
    assert driver.store.open_plan_for("piante") is None


async def test_a_deletion_before_the_writing_is_created_with_a_note(driver: PlanDriver) -> None:
    steps = [
        {"title": "Tolgo le pagine vecchie", "detail": "x", "kind": "delete", "done_when": "x"},
        *STEPS,
    ]
    text = await propose(driver, "Rifare la wiki", steps)
    assert "card" in text
    assert "Step 1 deletes before step 2 researches" in text
    assert driver.store.open_plan_for("piante") is not None
    assert "Note on the order" not in await propose(driver, "Rifare la wiki", STEPS)


async def test_a_malformed_proposal_returns_the_reason_to_the_model(driver: PlanDriver) -> None:
    text = await propose(driver, "Rifare", [{"title": "solo uno", "detail": "x"}])
    assert text.startswith("Error:") and "between 2 and 12" in text


# ── approva ─────────────────────────────────────────────────────────────────


async def test_approve_opens_step_one(driver: PlanDriver, bus: FakeBus) -> None:
    plan = await _approve(driver)
    assert plan.status == "running" and plan.place == "nb:piante"
    assert plan.steps[0].status == "now" and plan.steps[0].started_at
    [msg] = _step_messages(bus)
    assert msg.channel == "system" and msg.session_key == KEY
    assert msg.chat_id == "websocket:project:piante"
    assert msg.metadata[PLAN_ID_META] == plan.id and msg.metadata[PLAN_STEP_META] == "s1"
    assert "Step 1: Cerco Acero e Ginkgo" in msg.content
    assert "Due ricerche" in msg.content
    assert driver.step_open(KEY) and driver.plan_running(KEY)


async def test_approve_refuses_a_stale_version_and_a_busy_notebook(
    driver: PlanDriver, host: FakeHost
) -> None:
    plan = await _propose(driver)
    with pytest.raises(PlanCommandError) as info:
        await driver.approve(plan.id, plan.version + 1, [])
    assert info.value.code == "conflict"
    host.busy.add(KEY)
    with pytest.raises(PlanCommandError) as info:
        await driver.approve(plan.id, plan.version, [])
    assert info.value.code == "busy"
    assert driver.store.load(plan.id).status == "proposed"


async def test_approving_a_superseded_version_is_a_conflict(driver: PlanDriver) -> None:
    first = await _propose(driver)
    await _propose(driver)
    with pytest.raises(PlanCommandError) as info:
        await driver.approve(first.id, first.version, [])
    assert info.value.code == "conflict"


async def test_cut_steps_are_skipped_and_not_counted(driver: PlanDriver, bus: FakeBus) -> None:
    plan = await _propose(driver)
    await driver.approve(plan.id, plan.version, ["s1"])
    plan = driver.store.load(plan.id)
    assert plan.steps[0].status == "cut" and plan.steps[1].status == "now"
    view = plan_view(plan)
    assert view["total"] == 2 and view["current_step_id"] == "s2"
    assert "step 1 of 2" in _step_messages(bus)[0].content


# ── il ciclo ────────────────────────────────────────────────────────────────


def _real_page(rel: str) -> str:
    """Una pagina che il controllo a macchina di fine piano non ha motivo di fermare."""
    return f"---\nstate: open\n---\n# {rel}\n\n" + f"Scritto da {rel}, con testo vero. " * 10


async def _close_step(driver: PlanDriver, workspace: Path, rel: str) -> None:
    plan_write(driver, rel, _real_page(rel))
    text = await driver.step_done(KEY, f"scritto {rel}")
    assert "closed" in text, text
    await driver.on_turn_end(KEY, {})


async def test_three_steps_run_to_done_with_their_files_per_step(
    driver: PlanDriver, workspace: Path, bus: FakeBus
) -> None:
    plan = await _approve(driver)
    await _close_step(driver, workspace, "raw/research/acero.md")
    await _close_step(driver, workspace, "wiki/ginkgo.md")
    # Il terzo è il ``check``: il controllo a macchina non trova niente da
    # riparare, e il passo si chiude da solo, senza un turno del modello.
    plan = driver.store.load(plan.id)
    assert plan.status == "done"
    assert [s.status for s in plan.steps] == ["done", "done", "done"]
    assert plan.steps[2].extra["machine_check"]["final"] is True
    assert len(_step_messages(bus)) == 2
    assert plan.steps[1].extra["files"] == {"added": 1, "changed": 0, "removed": 0}
    assert driver.step_files(plan.id, "s2") == {
        "added": ["wiki/ginkgo.md"], "changed": [], "removed": [],
        "groups": {"wiki/ginkgo.md": "pages"},
    }
    changes = driver.changes(plan.id)
    assert changes["added"] == ["raw/research/acero.md", "wiki/ginkgo.md"]
    assert changes["groups"]["raw/research/acero.md"] == "sources"
    assert not driver.plan_open(KEY)
    assert plan_view(plan)["can_rollback"] is True


async def test_closing_a_step_with_helpers_running_is_refused(
    driver: PlanDriver, host: FakeHost
) -> None:
    await _approve(driver)
    host.helpers[KEY] = {"t1"}
    text = await driver.step_done(KEY, "fatto")
    assert text.startswith("Not yet")
    assert driver.step_open(KEY)


async def test_an_open_step_with_helpers_running_waits(
    driver: PlanDriver, host: FakeHost, bus: FakeBus
) -> None:
    await _approve(driver)
    host.helpers[KEY] = {"t1"}
    await driver.on_turn_end(KEY, {})
    assert _step_messages(bus, PLAN_REMINDER_EVENT) == []
    assert driver.step_open(KEY)


async def test_a_stalled_step_gets_one_reminder_then_blocks(
    driver: PlanDriver, bus: FakeBus
) -> None:
    plan = await _approve(driver)
    await driver.on_turn_end(KEY, {INJECTED_EVENT_META: PLAN_STEP_EVENT})
    [reminder] = _step_messages(bus, PLAN_REMINDER_EVENT)
    assert "only reminder" in reminder.content
    await driver.on_turn_end(KEY, dict(reminder.metadata))
    assert len(_step_messages(bus, PLAN_REMINDER_EVENT)) == 1
    plan = driver.store.load(plan.id)
    assert plan.status == "blocked"
    assert plan.blocked["reason"] == "stalled" and plan.blocked["question"]
    assert plan.steps[0].status == "blocked"


async def test_a_refused_step_blocks_at_once_without_the_reminder(
    driver: PlanDriver, bus: FakeBus
) -> None:
    """Il provider ha rifiutato di rispondere: il promemoria prenderebbe lo stesso no."""
    from jenny.runtime.user_text import say

    plan = await _approve(driver)
    await driver.on_turn_end(
        KEY, {INJECTED_EVENT_META: PLAN_STEP_EVENT}, stop_reason="provider_refused"
    )
    assert _step_messages(bus, PLAN_REMINDER_EVENT) == []
    plan = driver.store.load(plan.id)
    assert plan.status == "blocked"
    assert plan.blocked["reason"] == "refused" and plan.blocked["kind"] == "question"
    assert plan.blocked["question"] == say("plan.refused")
    assert plan.steps[0].status == "blocked"
    # La risposta fa ripartire il passo, come per ogni domanda.
    await driver.answer(plan.id, "Riprova")
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.steps[0].status == "now"
    answer = bus.inbound[-1]
    assert answer.content == "Riprova" and answer.metadata[PLAN_ANSWER_META] == plan.id


async def test_a_refused_turn_with_helpers_running_waits_for_them(
    driver: PlanDriver, host: FakeHost, bus: FakeBus
) -> None:
    """Il rientro di un aiutante cambia il contesto: il suo turno giudicherà di nuovo."""
    plan = await _approve(driver)
    host.helpers[KEY] = {"t1"}
    await driver.on_turn_end(KEY, {}, stop_reason="provider_refused")
    assert driver.store.load(plan.id).status == "running"
    assert _step_messages(bus, PLAN_REMINDER_EVENT) == []


async def test_a_pending_message_defers_the_judgement(driver: PlanDriver, bus: FakeBus) -> None:
    await _approve(driver)
    await driver.on_turn_end(KEY, {}, pending=True)
    assert _step_messages(bus, PLAN_REMINDER_EVENT) == []


async def test_pause_waits_for_the_step_then_resume_opens_the_next(
    driver: PlanDriver, workspace: Path, bus: FakeBus
) -> None:
    plan = await _approve(driver)
    await driver.pause(plan.id)
    assert driver.store.load(plan.id).status == "pausing"
    await _close_step(driver, workspace, "wiki/acero.md")
    plan = driver.store.load(plan.id)
    assert plan.status == "paused" and plan.steps[1].status == "pending"
    assert len(_step_messages(bus)) == 1
    await driver.resume(plan.id)
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.steps[1].status == "now"
    assert len(_step_messages(bus)) == 2


async def test_resume_before_the_pause_lands_cancels_it(driver: PlanDriver) -> None:
    plan = await _approve(driver)
    await driver.pause(plan.id)
    await driver.resume(plan.id)
    assert driver.store.load(plan.id).status == "running"


async def test_stop_cancels_turn_and_helpers(
    driver: PlanDriver, host: FakeHost
) -> None:
    plan = await _approve(driver)
    host.helpers[KEY] = {"t1", "t2"}
    host.busy.add(KEY)
    assert await driver.stop(plan.id, "keep") is None
    plan = driver.store.load(plan.id)
    assert host.cancelled == [KEY]
    assert plan.status == "stopped"
    assert [s.status for s in plan.steps] == ["interrupted", "pending", "pending"]
    assert plan.history[-1]["cancelled"] == 3
    assert not driver.plan_open(KEY)


async def test_a_step_message_left_on_the_bus_after_stop_is_stale(
    driver: PlanDriver, bus: FakeBus
) -> None:
    plan = await _approve(driver)
    [msg] = _step_messages(bus)
    assert driver.step_message_current(msg.metadata)
    await driver.stop(plan.id, "keep")
    assert not driver.step_message_current(msg.metadata)


async def test_blocked_then_answer_restarts_the_step(driver: PlanDriver, bus: FakeBus) -> None:
    plan = await _approve(driver)
    text = await driver.blocked(KEY, "Quale acero?")
    assert "waits for the user" in text
    plan = driver.store.load(plan.id)
    assert plan.status == "blocked" and plan.blocked["question"] == "Quale acero?"
    assert not driver.step_open(KEY)
    await driver.answer(plan.id, "Quello giapponese")
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.blocked is None
    assert plan.steps[0].status == "now"
    answer = bus.inbound[-1]
    assert answer.channel == "websocket" and answer.chat_id == KEY
    assert answer.content == "Quello giapponese"
    assert answer.metadata[PLAN_ANSWER_META] == plan.id
    # Il turno della risposta lavora per il passo: gli aiutanti nati lì lo
    # ereditano (sul Titan, 26/10, nascevano senza, e il driver li scartava).
    assert answer.metadata[PLAN_ID_META] == plan.id
    assert answer.metadata[PLAN_STEP_META] == "s1"


async def test_a_long_question_is_stored_whole(driver: PlanDriver) -> None:
    """Fino al 26/10 la domanda si tagliava a 1000 caratteri in silenzio: sul Titan una
    seconda domanda e' sparita dalla scheda. Fino al tetto entra intera."""
    plan = await _approve(driver)
    question = "1. Cancello la camelia?\n" + "x" * 3900 + "\n2. E la frase dei 2,8 m?"
    assert len(question) <= 4000
    await driver.blocked(KEY, question)
    assert driver.store.load(plan.id).blocked["question"] == question


async def test_a_question_over_the_cap_is_refused_not_cut(driver: PlanDriver) -> None:
    """Oltre il tetto il piano non si ferma: Jenny riceve l'errore e accorcia."""
    plan = await _approve(driver)
    text = await driver.blocked(KEY, "y" * 4001)
    assert text.startswith("Error:") and "4001" in text and "reply" in text
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.blocked is None
    assert driver.step_open(KEY)


async def test_unknown_helpers_refuse_the_close_and_skip_the_judgement(
    driver: PlanDriver, host: FakeHost
) -> None:
    """«Non lo so» non è «nessuno»: con il registro muto il passo non si chiude
    e il giudizio di fine turno non manda promemoria né blocca."""
    plan = await _approve(driver)
    host.running_helpers = lambda key: None  # type: ignore[method-assign]
    text = await driver.step_done(KEY, "fatto")
    assert text.startswith("Not yet") and "registry did not answer" in text
    await driver.on_turn_end(KEY, {})
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.steps[0].status == "now"
    assert "nudge" not in plan.steps[0].extra


async def test_a_failed_end_of_turn_hook_blocks_the_step_with_its_own_question(
    driver: PlanDriver,
) -> None:
    """Il gancio di fine turno saltava e il piano restava «in corsa» con niente
    che lo muovesse e il composer spento: ora il passo si ferma con una domanda,
    e la risposta lo rifà."""
    plan = await _approve(driver)
    assert await driver.block_after_failure(KEY, "OSError: photo")
    plan = driver.store.load(plan.id)
    assert plan.status == "blocked" and plan.blocked["reason"] == "advance_failed"
    assert "went wrong on my side" in plan.blocked["question"]
    await driver.answer(plan.id, "riprova")
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.steps[0].status == "now"
    # Il passo era già chiuso dal modello (la foto «dopo» è saltata): si riapre.
    assert "closed" in await driver.step_done(KEY, "fatto")
    assert await driver.block_after_failure(KEY, "OSError: photo")
    plan = driver.store.load(plan.id)
    assert plan.status == "blocked" and plan.steps[0].status == "blocked"
    assert not await driver.block_after_failure(KEY, "again"), "già fermo: niente da fare"


async def test_a_message_typed_while_blocked_is_the_answer(driver: PlanDriver) -> None:
    plan = await _approve(driver)
    await driver.blocked(KEY, "Quale acero?")
    metadata: dict[str, Any] = {}
    await driver.before_user_turn(KEY, metadata)
    assert metadata[PLAN_ANSWER_META] == plan.id
    assert (metadata[PLAN_ID_META], metadata[PLAN_STEP_META]) == (plan.id, "s1")
    assert driver.store.load(plan.id).status == "running"


async def test_a_paused_plan_makes_user_turns_read_only(driver: PlanDriver) -> None:
    plan = await _approve(driver)
    await driver.pause(plan.id)
    await driver.blocked(KEY, "?")  # pausing → blocked è ammesso
    await driver.answer(plan.id, "ok")
    await driver.pause(plan.id)
    await driver.step_done(KEY, "x")
    await driver.on_turn_end(KEY, {})
    assert driver.store.load(plan.id).status == "paused"
    metadata: dict[str, Any] = {}
    await driver.before_user_turn(KEY, metadata)
    assert metadata[WORKSPACE_READONLY_METADATA_KEY] is True


# ── riavvio ─────────────────────────────────────────────────────────────────


async def test_restart_mid_step_pauses_with_a_note(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    store = PlanStore.for_workspace(workspace)
    first = PlanDriver(store, bus, host)
    plan = await _approve(first)
    # Il processo muore: un driver nuovo sullo stesso disco.
    fresh = PlanDriver(store, FakeBus(), host)
    assert fresh.recover() == [plan.id]
    plan = store.load(plan.id)
    assert plan.status == "paused"
    assert plan.steps[0].status == "pending" and plan.steps[0].started_at is None
    last = plan.history[-1]
    assert last["reason"] == "restart" and last["step"] == 1 and last["note"]
    assert fresh.held_status(KEY) == "paused"


async def test_restart_after_a_close_counts_the_step(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    store = PlanStore.for_workspace(workspace)
    first = PlanDriver(store, bus, host)
    plan = await _approve(first)
    plan_write(first, "wiki/nuova.md", "x")
    await first.step_done(KEY, "fatto")  # ...e il gateway muore prima della fine del turno
    PlanDriver(store, FakeBus(), host).recover()
    plan = store.load(plan.id)
    assert plan.status == "paused"
    assert plan.steps[0].status == "done"
    assert plan.steps[0].extra["files"] == {"added": 1, "changed": 0, "removed": 0}
    assert plan.steps[1].status == "pending"


async def test_a_blocked_plan_keeps_its_question_across_a_restart(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    """Fino al 26/10 un riavvio metteva in pausa anche un piano fermo su una domanda:
    la domanda spariva e Riprendi rifaceva il passo da capo. Aspettava gia' l'utente:
    resta fermo, e la risposta lo fa ripartire come prima del riavvio."""
    store = PlanStore.for_workspace(workspace)
    first = PlanDriver(store, bus, host)
    plan = await _approve(first)
    await first.blocked(KEY, "1. Cancello?\n2. E la frase dei 2,8 m?")
    before = store.load(plan.id)
    fresh_bus = FakeBus()
    fresh = PlanDriver(store, fresh_bus, host)
    assert fresh.recover() == []
    plan = store.load(plan.id)
    assert plan.status == "blocked"
    assert plan.blocked == before.blocked
    assert plan.steps[0].status == "blocked"
    assert plan.steps[0].started_at == before.steps[0].started_at
    assert plan.history == before.history, "nessuna riga di pausa nella storia"
    # Un messaggio scritto in chat e' ancora la risposta, e la risposta riparte.
    metadata: dict[str, Any] = {}
    await fresh.before_user_turn(KEY, metadata)
    assert metadata[PLAN_ANSWER_META] == plan.id
    plan = store.load(plan.id)
    assert plan.status == "running" and plan.steps[0].status == "now"


async def test_a_blocked_plan_answered_from_the_card_after_a_restart(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    store = PlanStore.for_workspace(workspace)
    first = PlanDriver(store, bus, host)
    plan = await _approve(first)
    await first.blocked(KEY, "Quale acero?")
    fresh_bus = FakeBus()
    fresh = PlanDriver(store, fresh_bus, host)
    fresh.recover()
    await fresh.answer(plan.id, "Quello giapponese")
    assert store.load(plan.id).status == "running"
    assert fresh_bus.inbound[-1].content == "Quello giapponese"


# ── ritorno indietro ────────────────────────────────────────────────────────


async def _finished(driver: PlanDriver, workspace: Path) -> Any:
    plan = await _approve(driver)
    plan_write(driver, "wiki/acero.md", "acero v2")
    await driver.step_done(KEY, "riscritta")
    await driver.on_turn_end(KEY, {})
    plan_write(driver, "raw/research/ginkgo.md", "ricerca")
    await driver.step_done(KEY, "ricerca")
    await driver.on_turn_end(KEY, {})
    await driver.step_skip(KEY, "niente da controllare")
    await driver.on_turn_end(KEY, {})
    plan = driver.store.load(plan.id)
    assert plan.status == "done"
    return plan


async def test_rollback_refuses_while_jenny_works_or_on_a_stale_summary(
    driver: PlanDriver, workspace: Path, host: FakeHost
) -> None:
    plan = await _finished(driver, workspace)
    token = (await driver.rollback_preview(plan.id))["expect_end"]
    host.busy.add(KEY)
    with pytest.raises(PlanCommandError) as info:
        await driver.rollback(plan.id, [], token)
    assert info.value.code == "conflict"
    host.busy.clear()
    with pytest.raises(PlanCommandError) as info:
        await driver.rollback(plan.id, [], "0" * 16)
    assert info.value.code == "conflict"
    assert (workspace / "wikis/piante/wiki/acero.md").read_text() == "acero v2"


async def test_rollback_then_undo(driver: PlanDriver, workspace: Path, host: FakeHost) -> None:
    plan = await _finished(driver, workspace)
    nb = workspace / "wikis" / "piante"
    preview = await driver.rollback_preview(plan.id)
    assert preview["expect_end"]
    report = preview["report"]
    assert report["dry_run"] is True
    assert report["groups"]["pages"] == {"restored": 1}
    assert report["groups"]["sources"] == {"removed": 1}
    assert (nb / "wiki/acero.md").read_text() == "acero v2"

    done = await driver.rollback(plan.id, ["sources"], preview["expect_end"])
    assert done["report"]["counts"]["restored"] == 1
    assert done["report"]["kept"] == ["raw/research/ginkgo.md"]
    assert (nb / "wiki/acero.md").read_text() == "acero v1"
    assert (nb / "raw/research/ginkgo.md").exists()
    plan = driver.store.load(plan.id)
    assert plan.status == "rolled_back" and plan_view(plan)["can_undo_rollback"]
    assert host.notes and "rolled the notebook back" in host.notes[-1][1]

    await driver.undo_rollback(plan.id)
    plan = driver.store.load(plan.id)
    assert plan.status == "done" and plan_view(plan)["can_rollback"]
    assert (nb / "wiki/acero.md").read_text() == "acero v2"


async def test_stop_then_rollback(driver: PlanDriver, workspace: Path) -> None:
    plan = await _approve(driver)
    nb = workspace / "wikis" / "piante"
    plan_write(driver, "wiki/acero.md", "rovinata a metà")
    result = await driver.stop(plan.id, "rollback")
    assert result is not None and result["report"]["counts"]["restored"] == 1
    assert (nb / "wiki/acero.md").read_text() == "acero v1"
    assert driver.store.load(plan.id).status == "rolled_back"


# ── contesto e convivenza ───────────────────────────────────────────────────


async def test_runtime_lines_in_the_notebook_and_in_the_personal_chat(
    driver: PlanDriver,
) -> None:
    await _approve(driver)
    lines = driver.runtime_lines(KEY)
    assert lines[0].startswith('Plan "Rifare la wiki" (v1, running, step 1 of 3)')
    assert lines[1] == "▶ 1. Cerco Acero e Ginkgo"
    assert "plan_step_done" in lines[-1]
    assert driver.runtime_lines("unified:default") == [
        'Notebook piante: plan "Rifare la wiki" 0/3, running.'
    ]
    assert driver.runtime_lines("project:altro") == []


async def test_a_running_plan_lifts_the_wall_timeout(driver: PlanDriver) -> None:
    """Un passo può durare a lungo: finché il piano gira, niente tetto sul modello.

    Solo un piano che gira: proposto non basta, e il quaderno accanto non c'entra.
    È ciò che un turno (``loop``) e i suoi aiutanti (``subagent``) leggono.
    """
    from jenny.session.plan_probe import plan_wall_llm_timeout_s, set_plan_probe

    set_plan_probe(driver)
    try:
        assert plan_wall_llm_timeout_s(KEY) is None
        await _propose(driver)
        assert plan_wall_llm_timeout_s(KEY) is None
        plan = driver.store.open_plan_for("piante")
        await driver.approve(plan.id, plan.version, [])
        assert plan_wall_llm_timeout_s(KEY) == 0.0
        assert plan_wall_llm_timeout_s("project:altro") is None
        assert plan_wall_llm_timeout_s(None) is None
    finally:
        set_plan_probe(None)
    assert plan_wall_llm_timeout_s(KEY) is None




async def test_notebook_rename_and_delete_follow_the_index(driver: PlanDriver) -> None:
    await _propose(driver)
    driver.notebook_renamed("piante", "giardino")
    assert driver.plan_open("project:giardino") and not driver.plan_open(KEY)
    driver.notebook_deleted("giardino")
    assert not driver.plan_open("project:giardino")
    assert driver.store.list_all() == []



# ── il promemoria assorbito da un altro turno ───────────────────────────────


async def test_a_reminder_absorbed_by_another_turn_still_ends_in_a_block(
    driver: PlanDriver, bus: FakeBus
) -> None:
    """Un messaggio passato davanti al promemoria apre il suo turno, e il
    promemoria gli arriva a metà: nessun turno finisce coi metadati del
    promemoria. Prima il piano restava in corsa per sempre."""
    plan = await _approve(driver)
    await driver.on_turn_end(KEY, {INJECTED_EVENT_META: PLAN_STEP_EVENT})
    assert len(_step_messages(bus, PLAN_REMINDER_EVENT)) == 1
    await driver.on_turn_end(KEY, {"_wants_stream": True})
    plan = driver.store.load(plan.id)
    assert plan.status == "blocked" and plan.blocked["reason"] == "stalled"
    assert len(_step_messages(bus, PLAN_REMINDER_EVENT)) == 1


async def test_a_pause_does_not_hang_in_pausing_on_an_absorbed_reminder(
    driver: PlanDriver,
) -> None:
    plan = await _approve(driver)
    await driver.on_turn_end(KEY, {INJECTED_EVENT_META: PLAN_STEP_EVENT})
    await driver.pause(plan.id)
    assert driver.store.load(plan.id).status == "pausing"
    await driver.on_turn_end(KEY, {})
    assert driver.store.load(plan.id).status == "blocked"


async def test_a_reminder_still_queued_keeps_waiting(driver: PlanDriver) -> None:
    plan = await _approve(driver)
    await driver.on_turn_end(KEY, {INJECTED_EVENT_META: PLAN_STEP_EVENT})
    await driver.on_turn_end(KEY, {}, pending=True)
    assert driver.store.load(plan.id).status == "running"


# ── ritorno: errori del disco, crolli, conferme ─────────────────────────────


async def test_a_disk_error_on_one_file_leaves_that_file_and_says_so(
    driver: PlanDriver, workspace: Path, host: FakeHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un file che non si riesce a riscrivere resta com'è, e il conto lo dice
    («lasciato»); gli altri tornano. Annullare il ritorno e riprovare resta
    possibile."""
    from jenny.agent import write_journal

    plan = await _finished(driver, workspace)
    nb = workspace / "wikis" / "piante"
    original = write_journal.atomic_write

    def _disk_full(path: Any, content: Any, **kw: Any) -> None:
        if str(path).endswith("acero.md"):
            raise OSError(28, "No space left on device")
        original(path, content, **kw)

    monkeypatch.setattr(write_journal, "atomic_write", _disk_full)
    preview = await driver.rollback_preview(plan.id)
    done = await driver.rollback(plan.id, [], preview["expect_end"])
    monkeypatch.undo()
    assert done["report"]["left"] == ["wiki/acero.md"]
    assert (nb / "wiki/acero.md").read_text() == "acero v2"
    assert not (nb / "raw/research/ginkgo.md").exists()
    plan = driver.store.load(plan.id)
    assert plan.status == "rolled_back" and "rollback_failed" not in plan_view(plan)
    assert "1 left as they were" in host.notes[-1][1]


async def test_the_reviewed_repro_a_folder_the_user_filled_does_not_break_the_rollback(
    driver: PlanDriver, workspace: Path
) -> None:
    """Il caso della revisione: il piano fa di un file una cartella, l'utente ci
    aggiunge un suo file. Il file di prima non si può rimettere (al suo posto
    c'è una cartella non vuota): resta com'è, e il file dell'utente pure."""
    nb = workspace / "wikis" / "piante"
    write_file(nb, "notes", "il file di prima")
    plan = await _approve(driver)
    plan_write(driver, "notes", None)
    plan_write(driver, "notes/a.md", "del piano")
    await driver.stop(plan.id, "keep")
    write_file(nb, "notes/b.md", "dell'utente")
    preview = await driver.rollback_preview(plan.id)
    done = await driver.rollback(plan.id, [], preview["expect_end"])
    assert "notes" in done["report"]["left"]
    assert not (nb / "notes/a.md").exists()
    assert (nb / "notes/b.md").read_text() == "dell'utente"


def _boot(workspace: Path, host: FakeHost) -> PlanDriver:
    """Il riavvio: il container finisce gli annulla a metà, poi il driver."""
    from jenny.agent import write_journal
    from jenny.agent.write_journal import finish_interrupted_undos

    write_journal._LIVE.clear()
    finish_interrupted_undos(workspace)
    fresh = PlanDriver(PlanStore.for_workspace(workspace), FakeBus(), host)
    fresh.recover()
    return fresh


async def test_death_between_the_files_and_the_plan_row_is_finished_at_boot(
    workspace: Path, host: FakeHost, bus: FakeBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jenny.plan import driver_rollback as driver_mod

    first = PlanDriver(PlanStore.for_workspace(workspace), bus, host)
    plan = await _finished(first, workspace)
    nb = workspace / "wikis" / "piante"

    original = driver_mod.apply_transition

    def _killed(p: Any, wanted: str, **kw: Any) -> Any:
        # Il gateway muore proprio mentre scrive la riga del piano: i file sono già rimessi.
        if wanted == "rolled_back":
            raise KeyboardInterrupt("gateway killed before the plan row")
        return original(p, wanted, **kw)

    monkeypatch.setattr(driver_mod, "apply_transition", _killed)
    preview = await first.rollback_preview(plan.id)
    with pytest.raises(KeyboardInterrupt):
        await first.rollback(plan.id, ["sources"], preview["expect_end"])
    monkeypatch.undo()
    assert (nb / "wiki/acero.md").read_text() == "acero v1"
    stuck = first.store.load(plan.id)
    assert stuck.status == "done" and stuck.extra.get("pending_undo")

    host.notes.clear()
    fresh = _boot(workspace, host)
    plan = fresh.store.load(plan.id)
    assert plan.status == "rolled_back" and plan.rollback_journal
    assert plan.history[-1]["recovered"] is True and plan.history[-1]["keep"] == ["sources"]
    assert "pending_undo" not in plan.extra
    assert len(host.notes) == 1 and "rolled the notebook back" in host.notes[0][1]
    assert (nb / "raw/research/ginkgo.md").exists()
    # E «Annulla il ritorno» funziona dal registro del recupero.
    await fresh.undo_rollback(plan.id)
    assert (nb / "wiki/acero.md").read_text() == "acero v2"


async def test_a_boot_after_a_finished_rollback_changes_nothing(
    driver: PlanDriver, workspace: Path, host: FakeHost
) -> None:
    plan = await _finished(driver, workspace)
    preview = await driver.rollback_preview(plan.id)
    await driver.rollback(plan.id, [], preview["expect_end"])
    notes = len(host.notes)
    history = len(driver.store.load(plan.id).history)
    _boot(workspace, host)
    plan = driver.store.load(plan.id)
    assert plan.status == "rolled_back" and len(plan.history) == history
    assert len(host.notes) == notes


async def test_death_mid_undo_is_finished_at_boot(
    driver: PlanDriver, workspace: Path, host: FakeHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jenny.plan import driver_rollback as driver_mod

    plan = await _finished(driver, workspace)
    nb = workspace / "wikis" / "piante"
    preview = await driver.rollback_preview(plan.id)
    await driver.rollback(plan.id, [], preview["expect_end"])

    original = driver_mod.apply_transition

    def _killed(p: Any, wanted: str, **kw: Any) -> Any:
        if kw.get("event") == "rollback_undone":
            raise KeyboardInterrupt("gateway killed before the plan row")
        return original(p, wanted, **kw)

    monkeypatch.setattr(driver_mod, "apply_transition", _killed)
    with pytest.raises(KeyboardInterrupt):
        await driver.undo_rollback(plan.id)
    monkeypatch.undo()
    assert driver.store.load(plan.id).status == "rolled_back"
    _boot(workspace, host)
    plan = driver.store.load(plan.id)
    assert plan.status == "done" and not plan.rollback_journal and plan.undo_journal
    assert "undid the rollback" in host.notes[-1][1]
    assert (nb / "wiki/acero.md").read_text() == "acero v2"


async def test_the_confirmation_sees_a_change_made_after_the_summary(
    driver: PlanDriver, workspace: Path
) -> None:
    """Il gettone dell'anteprima fotografa i file che il ritorno toccherebbe: se
    uno cambia fra il conto e la conferma, il conto mostrato non è più vero."""
    plan = await _finished(driver, workspace)
    nb = workspace / "wikis" / "piante"
    preview = await driver.rollback_preview(plan.id)
    write_file(nb, "wiki/acero.md", "riscritta dopo il conto")
    with pytest.raises(PlanCommandError) as info:
        await driver.rollback(plan.id, [], preview["expect_end"])
    assert info.value.code == "conflict"
    with pytest.raises(PlanCommandError) as info:
        await driver.rollback(plan.id, [], "0" * 16)
    assert info.value.code == "conflict"
    assert (nb / "wiki/acero.md").read_text() == "riscritta dopo il conto"
    again = await driver.rollback_preview(plan.id)
    assert again["expect_end"] != preview["expect_end"]
    done = await driver.rollback(plan.id, [], again["expect_end"])
    assert done["report"]["left"] == ["wiki/acero.md"]


async def test_an_older_plan_cannot_go_back_while_a_newer_one_holds_the_notebook(
    driver: PlanDriver, workspace: Path
) -> None:
    old = await _finished(driver, workspace)
    newer = await _approve(driver)
    assert newer.status == "running"
    for call in (driver.rollback_preview(old.id), driver.rollback(old.id, [], "x" * 64)):
        with pytest.raises(PlanCommandError) as info:
            await call
        assert info.value.code == "plan_running"
    await driver.stop(newer.id, "keep")
    preview = await driver.rollback_preview(old.id)
    await driver.rollback(old.id, [], preview["expect_end"])
    third = await _approve(driver)
    with pytest.raises(PlanCommandError) as info:
        await driver.undo_rollback(old.id)
    assert info.value.code == "plan_running"
    assert driver.store.load(old.id).status == "rolled_back"
    await driver.stop(third.id, "keep")


async def test_stop_and_rollback_refuse_under_an_abandoned_turn(workspace: Path) -> None:
    """Il turno non muore entro la grazia e il loop lo abbandona: può ancora
    scrivere. Ferma e ritorno ferma il piano, ma il ritorno si rifiuta."""
    host = FakeHost(workspace, abandon=True)
    driver = PlanDriver(PlanStore.for_workspace(workspace), FakeBus(), host)
    plan = await _approve(driver)
    nb = workspace / "wikis" / "piante"
    write_file(nb, "wiki/acero.md", "scritta dal passo")
    host.busy.add(KEY)
    result = await driver.stop(plan.id, "rollback")
    assert result is not None and result["rollback_error"]["code"] == "conflict"
    assert driver.store.load(plan.id).status == "stopped"
    assert (nb / "wiki/acero.md").read_text() == "scritta dal passo"
    host.busy.clear()
    host.helpers[KEY] = {"aiutante-zombie"}
    with pytest.raises(PlanCommandError) as info:
        preview = await driver.rollback_preview(plan.id)
        await driver.rollback(plan.id, [], preview["expect_end"])
    assert info.value.code == "conflict"
    assert (nb / "wiki/acero.md").read_text() == "scritta dal passo"


async def test_held_roots_are_computed_once_per_index_change(
    driver: PlanDriver, host: FakeHost, workspace: Path
) -> None:
    assert driver.held_notebook_roots() == {}
    plan = await _approve(driver)
    lookups = host.root_lookups
    roots = driver.held_notebook_roots()
    assert roots == {(workspace / "wikis" / "piante").resolve(): "piante"}
    for _ in range(50):
        driver.held_notebook_roots()
    assert host.root_lookups == lookups + 1
    await driver.stop(plan.id, "keep")
    assert driver.held_notebook_roots() == {}


async def test_rollback_and_undo_each_append_a_line_to_todays_journal(
    driver: PlanDriver, workspace: Path
) -> None:
    """Il diario non torna indietro (append-only): dopo un ritorno, e dopo il suo
    annullamento, il codice ci aggiunge una riga in coda che dice cos'è successo."""
    from jenny.plan.driver import _journal_now
    from jenny.utils.wiki_paths import journal_page_name

    plan = await _finished(driver, workspace)
    nb = workspace / "wikis" / "piante"
    # Il giorno dell'orologio del diario (il fuso configurato, UTC fuori da
    # Android), non quello del Mac: con l'ora locale il test cercava la pagina
    # di domani tra mezzanotte e l'una, e falliva ogni notte.
    page = nb / "raw" / "journal" / journal_page_name(_journal_now().date())
    before = page.read_text(encoding="utf-8") if page.exists() else ""
    preview = await driver.rollback_preview(plan.id)
    await driver.rollback(plan.id, [], preview["expect_end"])
    after_rollback = page.read_text(encoding="utf-8")
    assert after_rollback.startswith(before)
    [line] = after_rollback[len(before):].strip().splitlines()[-1:]
    assert "[system]" in line and "Rifare la wiki" in line
    await driver.undo_rollback(plan.id)
    after_undo = page.read_text(encoding="utf-8")
    assert after_undo.startswith(after_rollback)
    last = after_undo.strip().splitlines()[-1]
    assert "[system]" in last and "Rifare la wiki" in last and last != line
    # Il diario resta fuori dal ritorno: l'annullamento non ha tolto la riga di prima.
    assert line in after_undo


async def test_the_step_turn_carries_done_when_and_the_stop_on_a_false_premise_rule(
    driver: PlanDriver, bus: FakeBus
) -> None:
    await _approve(driver)
    [msg] = _step_messages(bus)
    assert f"Done when: {STEPS[0]['done_when']}" in msg.content
    assert "premise of the plan proves false" in msg.content
    assert "plan_blocked" in msg.content


_WEB_COVERAGE = [
    {"item": "Acero e Ginkgo", "have": "una pagina vecchia", "missing": "le cure",
     "strategy": "notebook", "why": ""},
    {"item": "Glicine", "have": "niente", "missing": "la potatura", "strategy": "web"},
]
_WEB_STEPS = [{**STEPS[0], "covers": ["c1", "c2"]}, *STEPS[1:]]


async def test_a_research_step_turn_lists_the_web_entries_it_covers(
    driver: PlanDriver, bus: FakeBus
) -> None:
    """Il passo di ricerca riceve la lista esatta delle voci ``web`` legate dai
    ``covers``, con cosa manca: il ``detail`` le può parafrasare o dimenticarne una.
    Una voce ``notebook`` nei ``covers`` (permessa) non diventa una ricerca."""
    text = await propose(driver, "Rifare la wiki", _WEB_STEPS, coverage=_WEB_COVERAGE)
    assert "card" in text, text
    plan = driver.store.open_plan_for("piante")
    await driver.approve(plan.id, plan.version, [])
    [msg] = _step_messages(bus)
    assert "This step searches these coverage entries" in msg.content
    assert "- c2: Glicine — missing: la potatura" in msg.content
    assert "Acero e Ginkgo — missing" not in msg.content
    await driver.step_done(KEY, "cercato")
    await driver.on_turn_end(KEY, {})
    second = _step_messages(bus)[-1]
    assert second.metadata[PLAN_STEP_META] == "s2" and plan.steps[1].kind == "write"
    assert "coverage entries" not in second.content


async def test_the_planning_turn_shows_the_proposed_coverage_and_covers(
    driver: PlanDriver,
) -> None:
    """Rivedendo una proposta il modello vede gli id della copertura e i ``covers``
    dei passi, e che gli id si riassegnano: senza, li ricopierebbe alla cieca."""
    await propose(driver, "Rifare la wiki", _WEB_STEPS, coverage=_WEB_COVERAGE)
    plan = driver.store.open_plan_for("piante")
    block = driver.planning_block(KEY, revise=plan.id, followup=False)
    assert "- c1: Acero e Ginkgo (notebook)" in block
    assert "- c2: Glicine (web)" in block
    assert "(covers: c1, c2)" in block
    assert "reassigned by position in the new version: recheck every `covers`" in block


async def test_the_step_turn_says_how_many_helpers_and_how_to_continue_one(
    driver: PlanDriver, bus: FakeBus
) -> None:
    await _approve(driver)
    [msg] = _step_messages(bus)
    assert "up to 5 helpers at once" in msg.content
    assert "continue the same helper with `subagent_send`" in msg.content
    assert "Never create `outputs/` in a notebook" in msg.content
    # Il resoconto di un aiutante sta nella sua risposta, non in un file. Fino al
    # 29/11/2026 il passo indicava ``audit/`` come unico posto per un file
    # chiesto: quelle voci non le rilegge piu' nessuno.
    assert "report goes in its final answer, not in a file" in msg.content
    assert "audit/" not in msg.content
    assert "notebook-editor helper's job (`notebook` action `remove_pages`)" in msg.content


def test_the_prompts_number_of_plan_helpers_matches_the_manager() -> None:
    """«up to 5 helpers at once» è testo fisso nei prompt del piano: deve restare
    il limite vero che il manager applica a una sessione con un piano in corso."""
    from jenny.agent.subagent import PLAN_HELPER_SLOTS

    for name in ("plan_step.md", "plan_mode.md"):
        text = (_AGENT_TEMPLATES / name).read_text(encoding="utf-8")
        assert f"up to {PLAN_HELPER_SLOTS} helpers at once" in text, name


def test_the_planning_prompt_sizes_steps_with_numbers_and_the_notebook_tool() -> None:
    text = (_AGENT_TEMPLATES / "plan_mode.md").read_text(encoding="utf-8")
    assert "helper's budget" not in text
    assert "about 10 pages" in text
    assert "(`check`, `map`" in text and "`remove_pages`" in text
    assert "the code runs it" in text and "`expect`" in text
    assert "`covers`" in text
    assert "not a file" in text, "il resoconto del piano e' la nota e il messaggio finale"
    assert "one coherent group per researcher, up to 5" in text
    assert "notebook-editor helper with `remove_pages`" in text
    assert "up to two researcher" not in text
    assert "`notebook map`" in text and "`notebook read_many`" in text


@pytest.mark.parametrize("name", ["coder.md", "analyst.md"])
def test_helper_reports_go_in_the_answer_not_in_free_files(name: str) -> None:
    """Il rapporto di un aiutante sta nella sua risposta: un file nel quaderno
    solo se il compito lo chiede, e mai una cartella ``outputs/``."""
    text = " ".join((_AGENT_TEMPLATES / "types" / name).read_text(encoding="utf-8").split())
    assert "report goes in your final answer, not in a file" in text
    assert "Write a file in a notebook only if the task asks for one" in text
    assert "Never create `outputs/` in a notebook" in text
    assert "audit" not in text


async def test_closing_replies_ask_for_a_short_end_of_turn(
    driver: PlanDriver, workspace: Path
) -> None:
    """Fra la chiamata e la fine del turno la scheda è «in corso» senza un passo:
    quel tempo è il modello che scrive, e il riepilogo lo fa già la scheda."""
    await _approve(driver)
    assert "at most one short sentence" in await driver.step_done(KEY, "uno")
    await driver.on_turn_end(KEY, {})
    # Una riga da cercare, perché il controllo di fine piano abbia una riparazione
    # da chiedere: senza, il passo si chiude da solo e il modello non lo chiude.
    notebook = workspace / "wikis" / "piante"
    write_file(notebook, "wiki/salvia.md", _real_page("salvia") + "\n- query da fare: «x»\n")
    await driver.step_done(KEY, "due")
    await driver.on_turn_end(KEY, {})
    write_file(notebook, "wiki/salvia.md", _real_page("salvia"))
    last = await driver.step_done(KEY, "tre")
    assert "one or two short sentences" in last and "summary" not in last


async def test_the_journal_line_uses_the_configured_timezone(
    driver: PlanDriver, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Il fuso di ``agents.defaults.timezone``, come ``journal_append``, non quello di
    sistema: la riga finisce nella pagina del giorno giusto, con l'ora giusta."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from jenny.config.loader import save_config
    from jenny.config.schema import Config
    from jenny.runtime.context import get_runtime_context
    from jenny.utils.wiki_paths import journal_page_name

    config = Config()
    config.agents.defaults.timezone = "Pacific/Kiritimati"
    path = tmp_path / "config.json"
    save_config(config, path)
    monkeypatch.setattr(get_runtime_context(), "config_path", path)
    plan = await _finished(driver, workspace)
    preview = await driver.rollback_preview(plan.id)
    now = datetime.now(ZoneInfo("Pacific/Kiritimati"))
    await driver.rollback(plan.id, [], preview["expect_end"])
    page = workspace / "wikis/piante/raw/journal" / journal_page_name(now.date())
    last = page.read_text(encoding="utf-8").strip().splitlines()[-1]
    assert last.startswith(f"- {now.strftime('%H:')}"), last


# ── il piano nella chat principale ─────────────────────────────────────────

_PERSONAL_STEPS = [
    {"title": "Sistemo acero e pane", "detail": "Un aiutante riscrive le due pagine.",
     "kind": "write", "done_when": "Le due pagine sono riscritte."},
    {"title": "Riordino le app", "detail": "Niente da fare se sono in ordine.",
     "kind": "other", "done_when": "Le app sono in ordine."},
]
PERSONAL_KEY = "unified:default"


async def test_a_personal_plan_runs_across_notebooks_and_rolls_back_only_its_work(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    """Nella chat principale il piano non tiene niente: il ritorno toglie solo
    quel che hanno scritto i suoi aiutanti, e una pagina ritoccata dall'utente
    dopo resta com'è."""
    from jenny.agent.write_journal import bind_journal, journal_for, journal_key

    driver = PlanDriver(PlanStore.for_workspace(workspace), bus, host, personal_plans=True)
    write_file(workspace / "wikis" / "ricette", "wiki/pane.md", "pane v1")
    text = await propose(driver, "Riordino", _PERSONAL_STEPS, key=PERSONAL_KEY)
    assert "card" in text, text  # nessun passo `check` richiesto qui
    plan = driver.store.open_plan_for("personal")
    assert plan is not None and plan.place == "personal" and plan.notebook == ""
    await driver.approve(plan.id, plan.version, [])
    assert driver.held_notebooks() == set(), "la chat personale non tiene quaderni"

    helper = journal_for(workspace, journal_key("helper", "L1"))
    driver.on_helper_journal(plan.id, "s1", helper.key)
    acero = workspace / "wikis/piante/wiki/acero.md"
    pane = workspace / "wikis/ricette/wiki/pane.md"
    with bind_journal(helper, step="s1"):
        for path, text in ((acero, "acero dal piano"), (pane, "pane dal piano")):
            helper.touch(path)
            path.write_text(text, encoding="utf-8")
        helper.settle("write_file")
    assert "closed" in await driver.step_done(PERSONAL_KEY, "riscritte")
    await driver.on_turn_end(PERSONAL_KEY, {})
    await driver.step_skip(PERSONAL_KEY, "in ordine")
    await driver.on_turn_end(PERSONAL_KEY, {})
    plan = driver.store.load(plan.id)
    assert plan.status == "done" and plan.steps[0].helpers == [helper.key]
    files = driver.step_files(plan.id, "s1")
    assert files["changed"] == ["wikis/piante/wiki/acero.md", "wikis/ricette/wiki/pane.md"]
    assert files["groups"]["wikis/ricette/wiki/pane.md"] == "ricette"

    pane.write_text("pane dell'utente", encoding="utf-8")
    preview = await driver.rollback_preview(plan.id)
    assert preview["report"]["groups"]["piante"] == {"restored": 1}
    done = await driver.rollback(plan.id, [], preview["expect_end"])
    assert done["report"]["left"] == ["wikis/ricette/wiki/pane.md"]
    assert acero.read_text() == "acero v1"
    assert pane.read_text() == "pane dell'utente"
    assert driver.store.load(plan.id).status == "rolled_back"


async def test_personal_plans_need_the_orchestrator(driver: PlanDriver) -> None:
    text = await propose(driver, "Riordino", _PERSONAL_STEPS, key=PERSONAL_KEY)
    assert text.startswith("Error"), text
    assert driver.store.open_plan_for("personal") is None


# ── un piano che risponde ───────────────────────────────────────────────────

_PERSONAL_CHECKED = [
    {"title": "Scrivo il confronto", "detail": "Un writer scrive la tabella.",
     "kind": "write", "done_when": "La tabella c'è."},
    {"title": "Controllo i numeri", "detail": "Ogni numero con la sua fonte.",
     "kind": "check", "done_when": "Ogni numero ha la sua fonte."},
]


def _injected(bus: FakeBus, event: str) -> list[Any]:
    return [m for m in bus.inbound if m.metadata.get(INJECTED_EVENT_META) == event]


async def test_a_personal_check_is_a_real_turn_not_a_machine_close(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    """Il 04/11/2026 il controllo di un piano personale ha guardato la cartella dei
    quaderni, trovato 0 pagine e chiuso il passo con «tutto a posto»."""
    driver = PlanDriver(PlanStore.for_workspace(workspace), bus, host, personal_plans=True)
    assert "card" in await propose(driver, "Confronto", _PERSONAL_CHECKED, key=PERSONAL_KEY)
    plan = driver.store.open_plan_for("personal")
    await driver.approve(plan.id, plan.version, [])
    assert "closed" in await driver.step_done(PERSONAL_KEY, "scritta")
    await driver.on_turn_end(PERSONAL_KEY, {})

    plan = driver.store.load(plan.id)
    check = plan.steps[-1]
    assert plan.status == "running" and check.status == "now"
    assert "machine_check" not in check.extra
    message = _injected(bus, PLAN_STEP_EVENT)[-1].content
    assert "you are the check" in message and "`raw/`" in message


async def test_a_check_that_saw_no_pages_never_closes_by_itself(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    from jenny.plan import driver as driver_module
    from jenny.plan.audit import Audit

    driver = PlanDriver(PlanStore.for_workspace(workspace), bus, host)
    driver._run_audit = lambda plan, step: Audit(pages=0)  # type: ignore[method-assign]
    assert "card" in await propose(driver, "Rifare la wiki", STEPS)
    plan = driver.store.open_plan_for("piante")
    await driver.approve(plan.id, plan.version, [])
    for _ in range(len(STEPS) - 1):
        assert "closed" in await driver.step_done(KEY, "fatto")
        await driver.on_turn_end(KEY, {})
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.steps[-1].status == "now"
    assert driver_module.PLAN_DONE_EVENT not in {
        m.metadata.get(INJECTED_EVENT_META) for m in bus.inbound}


async def test_a_finished_plan_opens_a_turn_that_answers_the_user(
    workspace: Path, host: FakeHost, bus: FakeBus
) -> None:
    """Un piano finiva in silenzio: la risposta l'utente doveva chiederla."""
    from jenny.plan.driver import PLAN_ID_META
    from jenny.session.history_meta import PLAN_DONE_EVENT, is_synthetic_history_row

    driver = PlanDriver(PlanStore.for_workspace(workspace), bus, host, personal_plans=True)
    assert "card" in await propose(driver, "Riordino", _PERSONAL_STEPS, key=PERSONAL_KEY)
    plan = driver.store.open_plan_for("personal")
    await driver.approve(plan.id, plan.version, [])
    assert not _injected(bus, PLAN_DONE_EVENT)
    assert "closed" in await driver.step_done(PERSONAL_KEY, "riscritte")
    await driver.on_turn_end(PERSONAL_KEY, {})
    await driver.step_skip(PERSONAL_KEY, "in ordine")
    await driver.on_turn_end(PERSONAL_KEY, {})

    assert driver.store.load(plan.id).status == "done"
    [done] = _injected(bus, PLAN_DONE_EVENT)
    assert done.session_key_override == PERSONAL_KEY
    # La chat della casa è ``default``: su ``unified:default`` la risposta
    # finiva in una trascrizione che nessuno vede (prova del 04/11/2026).
    assert done.chat_id == "websocket:default"
    assert {m.chat_id for m in _step_messages(bus)} == {"websocket:default"}
    # Una risposta sola: i passi non la danno (prima arrivava due volte).
    assert "Do not answer the user's question in a step" in _step_messages(bus)[-1].content
    assert done.metadata[PLAN_ID_META] == plan.id
    assert "[Plan — done]" in done.content and "answer" in done.content
    assert "Sistemo acero e pane — riscritte" in done.content
    # In storia è un testo del codice, non una bolla dell'utente.
    assert is_synthetic_history_row({"role": "user", INJECTED_EVENT_META: PLAN_DONE_EVENT})


# ── un piano fermo sulle bozze di prima del 14/12/2026 ──────────────────────


def _hold_on_old_drafts(driver: PlanDriver, plan_id: str, **extra: Any) -> None:
    """Come la build di prima lasciava un passo fermo sulle sue bozze."""

    def _apply(p: Any) -> None:
        s = p.steps[0]
        s.status = "blocked"
        s.extra.update(extra)
        p.status = "blocked"
        p.blocked = {"step": s.id, "question": "Jenny wants to change AGENTS.md",
                     "reason": "drafts", "at": "2026-12-01T10:00:00", "kind": "drafts",
                     "drafts": [{"id": "d1", "target": "wikis/piante/AGENTS.md"}]}

    driver.store.update(plan_id, _apply)
    driver.refresh_index()


async def test_a_step_held_on_old_drafts_closes_as_discarded_and_goes_on(
    driver: PlanDriver, bus: FakeBus
) -> None:
    plan = await _approve(driver)
    _hold_on_old_drafts(driver, plan.id, pending_outcome="done", pending_note="Riscritto")
    await driver.release_drafts_block(plan.id)
    plan = driver.store.load(plan.id)
    assert plan.status == "running" and plan.blocked is None
    assert plan.steps[0].status == "done"
    assert plan.steps[0].note.startswith("Riscritto — ")
    assert plan.steps[1].status == "now"


async def test_a_question_behind_old_drafts_becomes_the_block(driver: PlanDriver) -> None:
    plan = await _approve(driver)
    _hold_on_old_drafts(driver, plan.id, pending_question="Quale acero?",
                        pending_reason="question")
    await driver.release_drafts_block(plan.id)
    plan = driver.store.load(plan.id)
    assert plan.status == "blocked"
    assert plan.blocked["kind"] == "question" and plan.blocked["question"] == "Quale acero?"


async def test_a_question_block_is_left_alone(driver: PlanDriver) -> None:
    plan = await _approve(driver)
    await driver.blocked(KEY, "Quale acero?")
    before = driver.store.load(plan.id)
    await driver.release_drafts_block(plan.id)
    assert driver.store.load(plan.id).blocked == before.blocked
