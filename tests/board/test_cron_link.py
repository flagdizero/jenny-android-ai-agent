"""Il legame fra un cron e la bacheca: una scheda o tutto il quaderno.

L'ambito del quaderno, sul disco dei cron, è un segnaposto e mai la stringa vuota:
è quello che tiene un monitor di quaderno dentro il recinto del quaderno, anche
davanti a una versione che non conosce il quaderno come casa.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.board import cron_link, model
from jenny.board.store import board_path, mutate_board
from jenny.cron.service import CronService, _load_board_link
from jenny.cron.types import CronSchedule


@pytest.fixture
def notebook(tmp_path: Path, monkeypatch):
    root = tmp_path / "workspace" / "wikis" / "casa"
    (root / "wiki").mkdir(parents=True)
    mutate_board(root, lambda b: b["cards"].append(
        {"id": "annunci", "title": "Annunci", "pages": [], "pos": {"x": 1, "y": 1}}))
    monkeypatch.setattr("jenny.board.cron_link.notebook_root",
                        lambda name: root if name == "casa" and (root / "wiki").is_dir() else None)
    return root


def test_the_link_codec_round_trips_both_scopes() -> None:
    card = cron_link.make_link("casa", "annunci")
    whole = cron_link.make_link("casa", model.NOTEBOOK)
    assert card == {"notebook": "casa", "card": "annunci", "section": cron_link.NO_SECTION}
    assert whole["card"] == cron_link.NOTEBOOK_CARD and whole["card"]
    assert cron_link.scope_of(card) == "annunci"
    assert cron_link.scope_of(whole) == model.NOTEBOOK


def test_the_scope_of_a_card_off_the_board_is_hidden_never_the_notebook() -> None:
    board = model.normalize_board({"cards": [{"id": "annunci", "title": "Annunci"}]})
    assert model.scope_state(board, model.NOTEBOOK) == model.SCOPE_NOTEBOOK
    assert model.scope_state(board, "annunci") == model.SCOPE_CARD
    assert model.scope_state(board, "sparita") == model.SCOPE_HIDDEN


def test_a_link_is_alive_while_its_home_is(notebook) -> None:
    assert cron_link.link_alive(cron_link.make_link("casa", model.NOTEBOOK))
    assert cron_link.link_alive(cron_link.make_link("casa", "annunci"))
    assert not cron_link.link_alive(cron_link.make_link("casa", "sparita"))
    assert not cron_link.link_alive(cron_link.make_link("altrove", model.NOTEBOOK))


def test_a_card_in_the_trash_is_not_a_home(notebook) -> None:
    def trash(b):
        card = b["cards"].pop()
        b["removedCards"].append({"card": card, "at": model.now_iso()})

    mutate_board(notebook, trash)
    assert not cron_link.link_alive(cron_link.make_link("casa", "annunci"))
    # Il quaderno resta una casa anche senza schede.
    assert cron_link.link_alive(cron_link.make_link("casa", model.NOTEBOOK))


def test_a_notebook_without_a_board_file_is_still_a_home(tmp_path: Path, monkeypatch) -> None:
    """Un quaderno nuovo non ha ``board.json`` finché nessuno ci mette una scheda:
    il suo promemoria di tutto il quaderno suonava «notebook gone» a ogni giro."""
    root = tmp_path / "workspace" / "wikis" / "orto"
    (root / "wiki").mkdir(parents=True)
    monkeypatch.setattr("jenny.board.cron_link.notebook_root",
                        lambda name: root if name == "orto" else None)
    assert not board_path(root).exists()

    assert cron_link.link_alive(cron_link.make_link("orto", model.NOTEBOOK))
    assert not cron_link.link_alive(cron_link.make_link("orto", "annunci"))


def test_the_notebook_placeholder_survives_the_store_loader() -> None:
    """Una versione vecchia caricherebbe il legame com'è: un cron del quaderno, non personale."""
    link = cron_link.make_link("casa", model.NOTEBOOK)
    assert _load_board_link(link) == link


def test_a_crooked_link_is_refused_at_add_not_turned_personal(tmp_path) -> None:
    service = CronService(tmp_path / "workspace")
    with pytest.raises(ValueError, match="invalid board link"):
        service.add_job("x", CronSchedule(kind="every", every_ms=60_000), "m",
                        session_key="project:casa", board={"notebook": "casa", "card": ""})
    assert service.list_jobs() == []


def test_a_paused_reminder_is_a_marked_row_and_nobody_s_next() -> None:
    """Un job in pausa resta sul post-it (l'utente l'ha fermato, non tolto), ma
    segnato: non è «il prossimo» e non si accende «a breve» — non suonerà
    finché non lo si riprende, e il diario già lo lasciava fuori."""
    from datetime import date, timedelta

    soon = date.today() + timedelta(days=3)
    at_ms = int(__import__("datetime").datetime.combine(
        soon, __import__("datetime").time(9, 0)).astimezone().timestamp() * 1000)
    snaps = {
        "p1": {"name": "Travaso", "enabled": False, "paused": True, "scope": "acero",
               "schedule": {"kind": "at", "at_ms": at_ms, "precision": "day"}},
        "r2": {"name": "Concime", "enabled": True, "paused": False, "scope": "acero",
               "schedule": {"kind": "at", "at_ms": at_ms + 86_400_000 * 20, "precision": "day"}},
    }
    notes = cron_link.notes_from_jobs(snaps)
    by_id = {n["id"]: n for n in notes}
    assert by_id["p1"]["paused"] is True
    assert "paused" not in by_id["r2"]
    assert model.note_is_soon(by_id["p1"]) is False
    assert model.next_note(notes, "acero")["id"] == "r2"
    # Senza la riga in pausa non c'è un prossimo.
    assert model.next_note([by_id["p1"]], "acero") is None


@pytest.mark.parametrize("name", ["../fuori", "casa/../../fuori", "", ".", "casa/wiki"])
def test_a_notebook_name_never_leaves_the_notebooks_folder(tmp_path: Path, monkeypatch,
                                                           name: str) -> None:
    """Il nome arriva dal modello (``cron`` dalla chat personale): un ``..`` non
    deve attaccare un job, e le scritture della sua bacheca, fuori da ``wikis/``."""
    from jenny.runtime.context import get_runtime_context

    workspace = tmp_path / "workspace"
    (workspace / "wikis" / "casa" / "wiki").mkdir(parents=True)
    (workspace / "fuori" / "wiki").mkdir(parents=True)
    (workspace / "wikis" / "casa" / "wiki" / "wiki").mkdir()
    monkeypatch.setattr(get_runtime_context(), "workspace_dir", workspace)
    assert cron_link.notebook_root(name) is None
    assert cron_link.notebook_root("casa") == (workspace / "wikis" / "casa").resolve()


def test_a_link_without_a_notebook_is_not_the_notebook_called_none(
    tmp_path: Path, monkeypatch
) -> None:
    """``str(None)`` è ``"None"``: un legame senza quaderno ritrovava un quaderno
    con quel nome, e ci scriveva l'esito e ne leggeva la pagina del perché."""
    from jenny.cron.bound_runner import _why_page
    from jenny.cron.types import CronJob, CronPayload
    from jenny.runtime.context import get_runtime_context

    workspace = tmp_path / "workspace"
    root = workspace / "wikis" / "None"
    (root / "wiki").mkdir(parents=True)
    (root / "wiki" / "perche.md").write_text("Il perché.", encoding="utf-8")
    mutate_board(root, lambda b: None)
    monkeypatch.setattr(get_runtime_context(), "workspace_dir", workspace)
    link = {"card": cron_link.NOTEBOOK_CARD, "section": cron_link.NO_SECTION}

    assert not cron_link.link_alive(link)
    job = CronJob(id="j1", name="x", payload=CronPayload(board=link, why="perche.md"))
    assert _why_page(job) == ""


def test_a_one_time_zone_is_a_post_it_and_every_arrival_a_label() -> None:
    from jenny.board.cron_link import is_note, note_of, note_words

    assert is_note("zone", None, once=True)
    assert not is_note("zone", None, once=False)
    note = note_of(job_id="z1", scope="@notebook", text="binario", kind="zone",
                   zone={"name": "Stazione", "radiusM": 200}, until_ms=5, once=True,
                   watch="blind")
    assert note is not None
    assert note["when"] == {"kind": "zone", "name": "Stazione", "radiusM": 200,
                            "untilMs": 5, "watch": "blind"}
    assert note_words(note) == "on arrival at Stazione"
    assert note_of(job_id="z2", scope="@notebook", text="x", kind="zone",
                   zone={"name": "Stazione"}, once=False) is None


def test_a_job_of_the_old_flow_engine_is_not_read():
    """Nessuno saprebbe più eseguirlo, e come promemoria direbbe un'istruzione all'utente."""
    link = {"notebook": "viaggio", "card": "nb", "section": "s1",
            "flow": {"key": "k", "phase": "p1", "task": "t1"}}
    with pytest.raises(ValueError, match="flow engine"):
        _load_board_link(link)

