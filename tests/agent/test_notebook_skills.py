"""Le capacità di un quaderno: nel suo prompt e in quello dei suoi aiutanti, in nessun altro.

Stanno in ``wikis/<nome>/skills/<cartella>/SKILL.md``. Una capacità generale con
lo stesso nome vince: il nome resta suo. Capacità inventate.
"""

from __future__ import annotations

import pathlib
from unittest.mock import MagicMock

import pytest

from jenny.agent.context import ContextBuilder
from jenny.agent.skills import SkillsLoader
from jenny.agent.subagent import SubagentManager
from jenny.bus.queue import MessageBus
from jenny.providers.base import LLMProvider
from jenny.session.manager import SessionManager

pytestmark = pytest.mark.usefixtures("_configure_jenny_workspace")


def _skill(base: pathlib.Path, name: str, description: str) -> None:
    folder = base / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n", encoding="utf-8")


def _notebook(ws: pathlib.Path, name: str) -> pathlib.Path:
    root = ws / "wikis" / name
    (root / "wiki").mkdir(parents=True)
    return root


@pytest.fixture
def ws(tmp_path: pathlib.Path) -> pathlib.Path:
    ws = tmp_path / "workspace"
    _skill(ws / "skills", "ricette", "Cooks with what is in the fridge.")
    _skill(_notebook(ws, "orto") / "skills", "potatura", "Prunes the fruit trees.")
    _notebook(ws, "palestra")
    return ws


def test_the_loader_sees_the_notebooks_skills_only_from_there(ws) -> None:
    general = {s["name"] for s in SkillsLoader(ws).list_skills(filter_unavailable=False)}
    assert "potatura" not in general and "ricette" in general
    here = SkillsLoader(ws).at(ws / "wikis" / "orto")
    entries = {s["name"]: s for s in here.list_skills(filter_unavailable=False)}
    assert entries["potatura"]["source"] == "notebook" and "ricette" in entries
    assert "Prunes the fruit trees" in here.build_skills_summary()
    assert here.load_skill("potatura") is not None


def test_a_general_skill_keeps_its_name(ws) -> None:
    _skill(ws / "wikis" / "orto" / "skills", "ricette", "A notebook's own recipes.")
    loader = SkillsLoader(ws, place_root=ws / "wikis" / "orto")
    assert [s["name"] for s in loader.list_skills(filter_unavailable=False)].count("ricette") == 1
    assert "Cooks with what is in the fridge" in loader.build_skills_summary()
    assert "A notebook's own recipes" not in loader.build_skills_summary()


def test_the_prompt_of_the_notebook_has_it_and_no_other_prompt_does(ws) -> None:
    builder = ContextBuilder(ws)
    assert "Prunes the fruit trees" in builder.build_system_prompt(
        workspace=ws / "wikis" / "orto", session_key="project:orto")
    assert "Prunes the fruit trees" not in builder.build_system_prompt(
        workspace=ws / "wikis" / "palestra", session_key="project:palestra")
    personal = builder.build_system_prompt(session_key="unified:default")
    assert "Prunes the fruit trees" not in personal
    assert "Cooks with what is in the fridge" in personal


def test_a_skill_made_here_is_born_in_the_folder_of_the_place(ws) -> None:
    builder = ContextBuilder(ws)
    orto = builder.build_system_prompt(workspace=ws / "wikis" / "orto", session_key="project:orto")
    assert f"created in `{(ws / 'wikis' / 'orto' / 'skills').resolve()}`" in orto
    assert "only its chats load it" in orto
    personal = builder.build_system_prompt(session_key="unified:default")
    assert f"created in `{(ws / 'skills').resolve()}`" in personal
    assert "only its chats load it" not in personal


def _manager(root: pathlib.Path) -> SubagentManager:
    provider = MagicMock(spec=LLMProvider)
    provider.get_default_model.return_value = "test-model"
    return SubagentManager(
        provider=provider, workspace=root, bus=MessageBus(), model="test-model",
        max_tool_result_chars=16_000, stall_threshold_s=0.0,
        session_manager=SessionManager(root),
    )


def test_a_helper_launched_from_the_notebook_has_it_too(ws) -> None:
    manager = _manager(ws)
    assert "Prunes the fruit trees" in manager._build_subagent_prompt(
        workspace=ws / "wikis" / "orto")
    assert "Prunes the fruit trees" not in manager._build_subagent_prompt(
        workspace=ws / "wikis" / "palestra")
    assert "Prunes the fruit trees" not in manager._build_subagent_prompt()
