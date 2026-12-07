"""Le app nel formato di prima: l'utente lo viene a sapere, una volta per app.

Senza l'avviso, chi si aggiorna troverebbe le sue app ferme con l'errore solo nella
griglia delle app. Un pezzo della bottega si aggiorna dalla Bottega; un'app sua la
riscrive Jenny.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from jenny.config import paths as paths_mod
from jenny.cron.service import CronService
from jenny.runtime.old_apps_notice import announce_old_apps, old_apps
from jenny.runtime.user_text import say
from jenny.store import ledger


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
    def __init__(self) -> None:
        self.said: list[tuple[str, str]] = []

    async def say_in_chat(self, chat_id: str, content: str, *, turn_id: str | None = None) -> None:
        self.said.append((chat_id, content))


def _app(workspace: Path, slug: str, manifest: dict | str) -> None:
    folder = workspace / "apps" / slug
    folder.mkdir(parents=True)
    text = manifest if isinstance(manifest, str) else json.dumps(manifest)
    (folder / "app.json").write_text(text, encoding="utf-8")


def test_only_a_readable_manifest_without_format_3_is_old(workspace: Path) -> None:
    _app(workspace, "spese", {"name": "Spese", "actions": {}})
    _app(workspace, "piante", {"format": 3, "name": "Piante"})
    _app(workspace, "rotta", "{not json")
    assert old_apps(workspace) == ["spese"]


async def test_a_new_installation_hears_nothing(workspace: Path) -> None:
    _app(workspace, "piante", {"format": 3, "name": "Piante"})
    agent = _Agent()
    assert await announce_old_apps(agent, workspace, CronService(workspace)) == 0
    assert agent.said == []


async def test_own_apps_and_shop_pieces_are_told_apart_and_once(workspace: Path) -> None:
    _app(workspace, "spese", {"name": "Spese", "actions": {}})
    _app(workspace, "viaggio", {"name": "Viaggio", "reader": "run.py"})
    ledger.put(workspace, ledger.new_item(
        item_id="jenny.viaggio", kind="app", folder="viaggio", version="1.0",
        origin="bottega", content_hash="x", reviewed=True, meta={}))
    cron = CronService(workspace)
    agent = _Agent()

    assert await announce_old_apps(agent, workspace, cron) == 2
    [(chat, text)] = agent.said
    assert chat == "default"  # la chat principale, sul filo
    assert say("old_apps.own", apps="«spese»") in text
    assert say("old_apps.shop", apps="«viaggio»") in text

    assert await announce_old_apps(agent, workspace, cron) == 0
    assert len(agent.said) == 1


async def test_an_old_app_that_comes_back_later_is_told_on_its_own(workspace: Path) -> None:
    _app(workspace, "spese", {"name": "Spese"})
    cron = CronService(workspace)
    agent = _Agent()
    await announce_old_apps(agent, workspace, cron)
    _app(workspace, "ricette", {"name": "Ricette"})

    assert await announce_old_apps(agent, workspace, cron) == 1
    assert "«ricette»" in agent.said[-1][1] and "«spese»" not in agent.said[-1][1]
