"""Le bozze rimaste all'aggiornamento (``jenny/runtime/drafts_gone.py``): si dice
quali erano, una volta, nella chat principale, e poi si tolgono."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jenny import db as jdb
from jenny.runtime import drafts_gone


@pytest.fixture
def workspace(tmp_path: Path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    yield ws
    jdb.close_all()


class _Agent:
    def __init__(self, fail: bool = False) -> None:
        self.said: list[tuple[str, str]] = []
        self.fail = fail

    async def say_in_chat(self, chat_id: str, text: str, **_: Any) -> None:
        if self.fail:
            raise RuntimeError("delivery down")
        self.said.append((chat_id, text))


def _old_draft(ws: Path, draft_id: str, target: str, *, as_row: bool) -> None:
    folder = ws / ".jenny" / "staged" / draft_id
    folder.mkdir(parents=True)
    (folder / "content").write_bytes(b"nuovo")
    if not as_row:
        (folder / "meta.json").write_text(json.dumps({"target": target}))
        return
    database = jdb.database_for_workspace(ws, jdb.STATE)
    with database.write() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS staged_drafts (id TEXT PRIMARY KEY, "
                     "target TEXT NOT NULL, task_id TEXT, created_ms INTEGER NOT NULL, "
                     "data TEXT NOT NULL)")
        conn.execute("INSERT INTO staged_drafts VALUES (?, ?, NULL, 1, '{}')",
                     (draft_id, target))


async def test_the_left_drafts_are_named_once_then_removed(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jenny.runtime.user_text.current_language", lambda: "it")
    _old_draft(workspace, "a1", "skills/meteo/SKILL.md", as_row=True)
    _old_draft(workspace, "b2", "USER.md", as_row=False)
    agent = _Agent()

    assert await drafts_gone.announce_drafts_gone(agent, workspace) is True
    [(chat, text)] = agent.said
    assert "`skills/meteo/SKILL.md`" in text and "`USER.md`" in text
    assert "scartate" in text
    assert not (workspace / ".jenny" / "staged").exists()
    assert drafts_gone.left_drafts(workspace) == []

    assert await drafts_gone.announce_drafts_gone(agent, workspace) is False
    assert len(agent.said) == 1


async def test_a_failed_delivery_keeps_them_for_the_next_start(workspace: Path) -> None:
    _old_draft(workspace, "a1", "USER.md", as_row=False)
    with pytest.raises(RuntimeError):
        await drafts_gone.announce_drafts_gone(_Agent(fail=True), workspace)
    assert drafts_gone.left_drafts(workspace) == ["USER.md"]


async def test_nothing_left_says_nothing(workspace: Path) -> None:
    agent = _Agent()
    assert await drafts_gone.announce_drafts_gone(agent, workspace) is False
    assert agent.said == []


def test_a_long_list_is_cut() -> None:
    targets = [f"skills/s{i}/SKILL.md" for i in range(11)]
    text = drafts_gone.text(targets, "en")
    assert "`skills/s7/SKILL.md`" in text and "`skills/s8/SKILL.md`" not in text
    assert "and 3 more" in text
