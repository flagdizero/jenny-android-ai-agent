"""Chi viene da prima di «una sola Jenny» lo viene a sapere, una volta.

Il giardiniere, il Dream a orario e la busta delle proposte sono spariti il
27/11/2026. Senza un avviso, un utente che si aggiorna vedrebbe solo che il
quaderno «non si sistema più di notte» e che le proposte a cui non aveva ancora
risposto non ci sono più — e ``board.json`` le tiene ancora.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from jenny.config import paths as paths_mod
from jenny.cron.service import CronService
from jenny.runtime import changed_notice
from jenny.runtime.changed_notice import announce_what_changed
from jenny.runtime.user_text import say


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    previous = paths_mod.get_workspace_path()
    root = tmp_path / "workspace"
    root.mkdir()
    paths_mod.set_workspace_dir(str(root))
    try:
        yield root
    finally:
        paths_mod.set_workspace_dir(str(previous) if previous else "")


class _Agent:
    def __init__(self, fail_at: int | None = None) -> None:
        self.said: list[tuple[str, str]] = []
        self._fail_at = fail_at

    async def say_in_chat(self, chat_id: str, content: str, *, turn_id: str | None = None) -> None:
        if self._fail_at is not None and len(self.said) == self._fail_at:
            self._fail_at = None
            raise RuntimeError("channel down")
        self.said.append((chat_id, content))


def _notebook(workspace: Path, name: str, subjects: list[str]) -> None:
    root = workspace / "wikis" / name
    (root / "wiki").mkdir(parents=True)
    (root / "AGENTS.md").write_text(f"# {name}\n", encoding="utf-8")
    (root / "wiki" / "index.md").write_text("# Index\n", encoding="utf-8")
    board = {
        "version": 1, "skeleton": [], "cards": [], "connections": [],
        "suggestions": [
            {"id": f"sg-{i}", "kind": "add_card", "subject": subject, "text": "…"}
            for i, subject in enumerate(subjects, 1)
        ],
    }
    (root / "board").mkdir()
    (root / "board" / "board.json").write_text(json.dumps(board), encoding="utf-8")


async def test_nobody_is_told_on_an_installation_that_never_had_the_old_workers(
    workspace: Path,
) -> None:
    _notebook(workspace, "piante", ["Ficus"])
    agent = _Agent()

    assert await announce_what_changed(agent, workspace, CronService(workspace)) == 0
    assert agent.said == []


async def test_the_change_and_each_leftover_envelope_are_told_once(workspace: Path) -> None:
    _notebook(workspace, "piante", ["Ficus", "Ginkgo"])
    _notebook(workspace, "viaggi", [])
    _notebook(workspace, "ricette", ["Pane"])
    cron = CronService(workspace)
    changed_notice.note_retired(cron, "dream")
    agent = _Agent()

    assert await announce_what_changed(agent, workspace, cron) == 3

    chats = [chat for chat, _ in agent.said]
    assert chats[0] == "default", "cosa è cambiato va nella chat principale"
    assert len(set(chats)) == 3, "un messaggio per posto"
    assert agent.said[0][1] == say("changed.notice")
    by_text = {text for _, text in agent.said[1:]}
    assert any("«Ficus», «Ginkgo»" in t for t in by_text)
    assert any("«Pane»" in t for t in by_text)
    assert not any("viaggi" in chat for chat in chats), "una busta vuota non ha niente da dire"

    assert await announce_what_changed(agent, workspace, cron) == 0, "detto due volte"
    assert len(agent.said) == 3


async def test_a_job_that_is_not_one_of_the_old_workers_asks_for_nothing(workspace: Path) -> None:
    cron = CronService(workspace)
    changed_notice.note_retired(cron, "atlas")
    agent = _Agent()

    assert await announce_what_changed(agent, workspace, cron) == 0
    assert agent.said == []


async def test_a_delivery_that_fails_halfway_resumes_without_repeating(workspace: Path) -> None:
    _notebook(workspace, "piante", ["Ficus"])
    cron = CronService(workspace)
    changed_notice.note_retired(cron, "gardener")
    agent = _Agent(fail_at=1)

    with pytest.raises(RuntimeError):
        await announce_what_changed(agent, workspace, cron)
    assert [chat for chat, _ in agent.said] == ["default"]

    assert await announce_what_changed(agent, workspace, cron) == 1
    assert len(agent.said) == 2
    assert agent.said[1][0] != "default"


async def test_a_restored_backup_from_before_brings_the_notice_back(workspace: Path) -> None:
    """Il backup riporta i due lavori e la busta: ritirarli di nuovo riarma l'avviso."""
    cron = CronService(workspace)
    changed_notice.note_retired(cron, "dream")
    agent = _Agent()
    assert await announce_what_changed(agent, workspace, cron) == 1

    changed_notice.note_retired(cron, "dream")

    assert await announce_what_changed(agent, workspace, cron) == 1


def test_a_long_envelope_names_a_few_and_counts_the_rest() -> None:
    text = changed_notice.envelope_text([f"Scheda {i}" for i in range(9)], "it")
    assert "ne erano rimaste 9" in text
    assert "«Scheda 5»" in text and "«Scheda 6»" not in text
    assert "e altre 3" in text


def test_proposals_without_a_title_are_counted_and_not_listed() -> None:
    text = changed_notice.envelope_text(["", ""], "en")
    assert "2 were left in it." in text
    assert "«" not in text


def _skill(workspace: Path, name: str, text: str, *, reference: str = "") -> None:
    folder = workspace / "skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\n---\n\n{text}\n", encoding="utf-8")
    if reference:
        (folder / "references").mkdir()
        (folder / "references" / "steps.md").write_text(reference, encoding="utf-8")


async def test_the_notice_names_the_users_skills_that_still_teach_what_is_gone(
    workspace: Path,
) -> None:
    """Una skill di mesi fa nomina ancora uno strumento sparito, e il modello la
    segue: l'avviso lo dice, coi nomi. Le skill del pacchetto e quelle pulite no."""
    _skill(workspace, "diario", "Scrivi una riga con `journal_append`.")
    _skill(workspace, "seduta", "Chiudi la seduta.", reference="Poi lancia /gardener.")
    _skill(workspace, "treni", "Controlla gli orari dei treni.")
    _skill(workspace, "memory", "Bundled name: `journal_append` here is ours to fix.")
    cron = CronService(workspace)
    changed_notice.note_retired(cron, "dream")
    agent = _Agent()

    await announce_what_changed(agent, workspace, cron)

    text = agent.said[0][1]
    assert "`diario`, `seduta`" in text
    assert "treni" not in text and "`memory`" not in text


async def test_a_workspace_with_clean_skills_gets_the_plain_notice(workspace: Path) -> None:
    _skill(workspace, "treni", "Controlla gli orari dei treni.")
    cron = CronService(workspace)
    changed_notice.note_retired(cron, "dream")
    agent = _Agent()

    await announce_what_changed(agent, workspace, cron)

    assert agent.said[0][1] == say("changed.notice")
