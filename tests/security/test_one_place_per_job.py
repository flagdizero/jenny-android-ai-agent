"""Un lavoro, un posto: dalla chat principale non si scrive in un quaderno passando
dalla radice del workspace (``workspace_access.refuse_other_place_write``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.security.workspace_access import (
    WorkspaceScopeResolver,
    build_workspace_scope,
    enter_workspace_scope,
    refuse_other_place_write,
)
from jenny.security.workspace_policy import OtherPlaceWriteError
from jenny.session.keys import UNIFIED_SESSION_KEY


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "wikis" / "piante" / "wiki").mkdir(parents=True)
    (tmp_path / "output").mkdir()
    return tmp_path


def _resolver(workspace: Path) -> WorkspaceScopeResolver:
    return WorkspaceScopeResolver(default_workspace=workspace, default_restrict_to_workspace=True)


def _turn(workspace: Path, *, channel: str = "websocket", session_key: str):
    return _resolver(workspace).for_turn(
        channel=channel, message_metadata=None, session_metadata=None, session_key=session_key)


def test_the_main_chat_does_not_write_a_notebooks_files_through_the_root(workspace: Path) -> None:
    page = workspace / "wikis" / "piante" / "wiki" / "ficus.md"

    with enter_workspace_scope(_turn(workspace, session_key=UNIFIED_SESSION_KEY)):
        with pytest.raises(OtherPlaceWriteError) as caught:
            refuse_other_place_write(page)
        refuse_other_place_write(workspace / "output" / "lista.md")
        refuse_other_place_write(workspace / "USER.md")

    assert "notebook='piante'" in str(caught.value)


@pytest.mark.parametrize("channel", ["telegram", "notification", "floating", "wear"])
def test_the_same_holds_from_every_channel_of_the_one_conversation(
    workspace: Path, channel: str
) -> None:
    with enter_workspace_scope(_turn(workspace, channel=channel, session_key=UNIFIED_SESSION_KEY)):
        with pytest.raises(OtherPlaceWriteError):
            refuse_other_place_write(workspace / "wikis" / "piante" / "wiki" / "ficus.md")


def test_a_notebook_turn_writes_its_own_files(workspace: Path) -> None:
    with enter_workspace_scope(_turn(workspace, session_key="project:piante")):
        refuse_other_place_write(workspace / "wikis" / "piante" / "wiki" / "ficus.md")


@pytest.mark.parametrize("session_key", ["gardener:piante-1", "dream:20261126", "cron:meteo"])
def test_internal_work_on_the_root_is_not_the_main_chat(workspace: Path, session_key: str) -> None:
    """Uno scope senza posto: il giardiniere scrive le pagine di un quaderno dalla
    radice, e non è la chat principale che passa dalla porta sbagliata."""
    for channel in ("internal", "websocket"):
        scope = _turn(workspace, channel=channel, session_key=session_key)
        assert scope.place is None
        with enter_workspace_scope(scope):
            refuse_other_place_write(workspace / "wikis" / "piante" / "wiki" / "ficus.md")


def test_a_scope_bound_by_hand_has_no_fence(workspace: Path) -> None:
    with enter_workspace_scope(build_workspace_scope(workspace, "restricted")):
        refuse_other_place_write(workspace / "wikis" / "piante" / "wiki" / "ficus.md")


def test_a_folder_under_wikis_that_is_not_a_notebook_is_not_fenced(workspace: Path) -> None:
    (workspace / "wikis" / "bozze").mkdir()

    with enter_workspace_scope(_turn(workspace, session_key=UNIFIED_SESSION_KEY)):
        refuse_other_place_write(workspace / "wikis" / "bozze" / "x.md")
        refuse_other_place_write(workspace / "wikis" / "_index.md")


async def test_write_file_from_the_main_chat_is_refused_with_the_way_in(workspace: Path) -> None:
    from jenny.agent.tools.filesystem import WriteFileTool

    tool = WriteFileTool(workspace=workspace, allowed_dir=workspace)
    with enter_workspace_scope(_turn(workspace, session_key=UNIFIED_SESSION_KEY)):
        out = await tool.execute(path="wikis/piante/wiki/ficus.md", content="# Ficus\n")
        ok = await tool.execute(path="output/lista.md", content="x\n")

    assert "notebook='piante'" in str(out)
    assert not (workspace / "wikis" / "piante" / "wiki" / "ficus.md").exists()
    assert (workspace / "output" / "lista.md").is_file()
    assert "Error" not in str(ok)
