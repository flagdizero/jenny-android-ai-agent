"""Il posto di un turno: una sola risposta a «dove sono» (``session/places.py``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.plan import place as plan_place
from jenny.security.workspace_access import (
    WorkspaceScopeResolver,
    build_workspace_scope,
    current_place,
    enter_workspace_scope,
)
from jenny.session.keys import UNIFIED_SESSION_KEY
from jenny.session.places import (
    MAIN_ID,
    MAIN_REF,
    NOTEBOOK_ID_PREFIX,
    main_place,
    notebook_place,
    place_for_ref,
    place_from_id,
    place_of_path,
    place_of_session,
)
from jenny.utils.wiki_paths import is_wiki_root


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "wikis" / "piante" / "wiki").mkdir(parents=True)
    (tmp_path / "memory").mkdir()
    return tmp_path


def test_the_main_place_works_on_the_workspace_and_keeps_its_pages_apart(workspace: Path) -> None:
    place = main_place(workspace)

    assert place.is_main and not place.is_notebook
    assert place.work_root == workspace.resolve()
    assert place.pages_dir == workspace.resolve() / "memory" / "wiki"
    assert place.instructions == workspace.resolve() / "AGENTS.md"
    assert place.session_key == UNIFIED_SESSION_KEY
    assert place.chat_id == "default"
    assert place.id == MAIN_ID and place.ref == MAIN_REF


def test_the_main_pages_never_make_the_workspace_look_like_a_notebook(workspace: Path) -> None:
    """Se lo facessero, ogni ``is_wiki_root(workspace)`` rimasto — qui o in una
    versione precedente rimessa sugli stessi dati — tratterebbe la chat personale
    come un quaderno."""
    main_place(workspace).pages_dir.mkdir(parents=True)

    assert not is_wiki_root(workspace)


def test_a_notebook_is_one_folder_for_pages_and_work(workspace: Path) -> None:
    place = notebook_place(workspace, "piante")

    assert place is not None and place.is_notebook
    assert place.root == place.work_root == workspace.resolve() / "wikis" / "piante"
    assert place.session_key == "project:piante"
    assert place.chat_id == "project:piante"
    assert place.id == "nb:piante" and place.ref == "piante"
    assert place.exists


def test_a_missing_notebook_still_has_a_place_but_does_not_exist(workspace: Path) -> None:
    place = notebook_place(workspace, "sparito")

    assert place is not None
    assert not place.exists


@pytest.mark.parametrize("name", ["", "..", "../fuori", "a/b", "."])
def test_a_name_that_leaves_the_notebooks_folder_is_no_place(workspace: Path, name: str) -> None:
    assert notebook_place(workspace, name) is None


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        (UNIFIED_SESSION_KEY, "personal"),
        ("project:piante", "nb:piante"),
        ("cron:nb:piante/annaffia", "nb:piante"),
        ("dream:personal:20261126-101500", "personal"),
        ("dream:nb:piante:20261126-101500", "nb:piante"),
    ],
)
def test_sessions_with_a_place(workspace: Path, key: str, expected: str) -> None:
    place = place_of_session(workspace, key)

    assert place is not None and place.id == expected


@pytest.mark.parametrize(
    "key",
    [None, "", "cron:annaffia", "subagent:abc", "peer:x", "dream:20261126", "gardener:piante-1"],
)
def test_sessions_without_a_place(workspace: Path, key: str | None) -> None:
    assert place_of_session(workspace, key) is None


def test_a_path_belongs_to_the_notebook_it_is_in_or_to_the_main_place(workspace: Path) -> None:
    page = workspace / "wikis" / "piante" / "wiki" / "ficus.md"
    note = workspace / "output" / "lista.md"

    assert place_of_path(workspace, page).id == "nb:piante"
    assert place_of_path(workspace, note).id == "personal"
    assert place_of_path(workspace, workspace).id == "personal"
    assert place_of_path(workspace, workspace / "wikis") is None
    assert place_of_path(workspace, workspace.parent / "altrove") is None


def test_the_main_place_does_not_own_what_is_inside_a_notebook(workspace: Path) -> None:
    main = main_place(workspace)
    notebook = notebook_place(workspace, "piante")
    page = workspace / "wikis" / "piante" / "wiki" / "ficus.md"

    assert notebook.owns(page) and not main.owns(page)
    assert main.owns(workspace / "USER.md") and not notebook.owns(workspace / "USER.md")
    assert main.owns(workspace / "memory" / "wiki" / "appunti.md")
    assert not notebook.owns(workspace / "wikis" / "ricette" / "wiki" / "pane.md")
    assert not main.owns(workspace.parent / "altrove")


def test_a_client_names_the_main_place_with_a_ref_no_notebook_can_have(workspace: Path) -> None:
    from jenny.session.keys import is_valid_project_name

    assert not is_valid_project_name(MAIN_REF)
    assert place_for_ref(workspace, MAIN_REF).is_main
    assert place_for_ref(workspace, "piante").id == "nb:piante"
    assert place_for_ref(workspace, "") is None


def test_ids_round_trip(workspace: Path) -> None:
    for place in (main_place(workspace), notebook_place(workspace, "piante")):
        assert place_from_id(workspace, place.id) == place
    assert place_from_id(workspace, "boh") is None


def test_plan_places_and_places_share_their_ids() -> None:
    """Gli id stanno scritti nelle righe dei piani: non possono divergere."""
    assert plan_place.PERSONAL == MAIN_ID
    assert plan_place.NOTEBOOK_PREFIX == NOTEBOOK_ID_PREFIX
    assert plan_place.PERSONAL_PLACE.id == MAIN_ID
    assert plan_place.notebook_place("piante").id == "nb:piante"


# ── Il posto sullo scope del turno ───────────────────────────────────────────


def _resolver(workspace: Path) -> WorkspaceScopeResolver:
    return WorkspaceScopeResolver(default_workspace=workspace, default_restrict_to_workspace=True)


def test_the_personal_turn_is_in_the_main_place(workspace: Path) -> None:
    scope = _resolver(workspace).for_turn(
        channel="websocket", message_metadata=None, session_metadata=None,
        session_key=UNIFIED_SESSION_KEY,
    )

    assert scope.place is not None and scope.place.is_main


def test_a_notebook_turn_and_its_cron_turn_are_in_the_same_place(workspace: Path) -> None:
    """Il caso in cui i due predicati di prima non coincidevano."""
    resolver = _resolver(workspace)
    chat = resolver.for_turn(
        channel="websocket", message_metadata=None, session_metadata=None,
        session_key="project:piante",
    )
    cron = resolver.for_turn(
        channel="websocket", message_metadata=None, session_metadata=None,
        session_key="cron:nb:piante/annaffia",
    )

    assert chat.place == cron.place
    assert chat.place.id == "nb:piante"


def test_a_scope_keeps_its_place_when_it_loses_write_access(workspace: Path) -> None:
    scope = _resolver(workspace).for_project("project:piante")

    assert scope.without_write_access().place == scope.place


def test_two_scopes_on_one_folder_are_equal_with_or_without_a_place(workspace: Path) -> None:
    placed = _resolver(workspace).for_project("project:piante")
    bare = build_workspace_scope(workspace / "wikis" / "piante", "restricted")

    assert bare.place is None
    assert placed == bare


def test_current_place_reads_the_bound_scope(workspace: Path) -> None:
    assert current_place() is None
    with enter_workspace_scope(_resolver(workspace).for_project("project:piante")):
        assert current_place().id == "nb:piante"
    with enter_workspace_scope(_resolver(workspace).default()):
        assert current_place().is_main


def test_current_place_of_a_rebuilt_scope_comes_from_its_folder(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Il record di un aiutante riletto dal disco porta la cartella, non il posto."""
    from jenny.config import paths

    monkeypatch.setattr(paths, "get_workspace_path", lambda: workspace)
    bare = build_workspace_scope(workspace / "wikis" / "piante", "restricted")

    with enter_workspace_scope(bare):
        assert current_place().id == "nb:piante"
