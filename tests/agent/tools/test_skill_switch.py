"""Lo strumento ``skill``: spegnere una skill la toglie davvero dall'elenco.

Prima non c'era: a «spegni questa skill» il modello scriveva una regola e
rispondeva «spenta», e la skill restava nell'elenco di tutte le conversazioni.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jenny.agent.skills import SkillsLoader
from jenny.agent.tools import skill_switch
from jenny.agent.tools.skill_switch import SkillSwitchTool
from jenny.agent.write_journal import WriteJournal, bind_journal, journal_key
from jenny.config import store
from jenny.config.loader import load_config, save_config
from jenny.config.schema import Config
from jenny.runtime.context import get_runtime_context


def _skill(root: Path, name: str) -> Path:
    path = root / "skills" / name / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        f"---\nname: {name}\ndescription: made-up garden tools\n---\n\nSay one tool.\n",
        encoding="utf-8",
    )
    return path


def _names(loader: SkillsLoader) -> set[str]:
    return {entry["name"] for entry in loader.list_skills(filter_unavailable=False)}


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config.json"
    save_config(Config(), path)
    monkeypatch.setattr(get_runtime_context(), "config_path", path)
    store.reset_config_store_state()
    return path


async def test_a_skill_of_the_user_goes_off_in_its_own_file(tmp_path: Path) -> None:
    path = _skill(tmp_path, "attrezzi")
    live = SkillsLoader(tmp_path)
    tool = SkillSwitchTool(tmp_path, live=live)

    out = await tool.execute(name="attrezzi", on=False)

    assert "is off" in out
    assert "attrezzi" not in _names(live), "la skill spenta è ancora nell'elenco"
    assert "disabled: true" in path.read_text(encoding="utf-8")
    assert "Say one tool." in path.read_text(encoding="utf-8"), "il corpo non si tocca"
    assert tool.outside_undo({"name": "attrezzi", "on": False}) is None

    out = await tool.execute(name="attrezzi", on=True)

    assert "on again" in out
    assert "attrezzi" in _names(live)
    assert "disabled" not in path.read_text(encoding="utf-8")


async def test_a_skill_of_the_app_goes_off_in_the_config_and_at_once(
    tmp_path: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Il suo file è ri-estratto a ogni avvio: un segno lì dentro sparirebbe."""
    path = _skill(tmp_path, "cron")
    before = path.read_text(encoding="utf-8")
    monkeypatch.setattr(skill_switch, "bundled_skill_names", lambda: frozenset({"cron"}))
    live = SkillsLoader(tmp_path)
    helpers = SimpleNamespace(disabled_skills=set())
    tool = SkillSwitchTool(tmp_path, live=live, subagent_manager=helpers)

    await tool.execute(name="cron", on=False)

    assert path.read_text(encoding="utf-8") == before
    assert load_config(config_file).agents.defaults.disabled_skills == ["cron"]
    assert "cron" not in _names(live), "vale da subito, non dal prossimo avvio"
    assert helpers.disabled_skills == {"cron"}
    assert tool.outside_undo({"name": "cron", "on": False}) == {
        "what": "settings", "label": "skill cron",
    }

    await tool.execute(name="cron", on=True)

    assert load_config(config_file).agents.defaults.disabled_skills == []
    assert "cron" in _names(live)
    assert helpers.disabled_skills == set()


async def test_the_undo_of_the_turn_turns_it_back_on(tmp_path: Path) -> None:
    path = _skill(tmp_path, "attrezzi")
    before = path.read_text(encoding="utf-8")
    journal = WriteJournal(tmp_path, journal_key("turn", "t1"))
    with bind_journal(journal):
        await SkillSwitchTool(tmp_path).execute(name="attrezzi", on=False)
        journal.settle("skill")

    assert before != path.read_text(encoding="utf-8")
    assert [row["path"] for row in journal._read_entries()] == ["skills/attrezzi/SKILL.md"]
    journal.undo()
    assert path.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("name", ["nessuna", "../skills/attrezzi", "", "attrezzi/SKILL.md"])
async def test_a_name_that_is_not_a_skill_is_refused_with_the_real_names(
    tmp_path: Path, name: str
) -> None:
    _skill(tmp_path, "attrezzi")

    out = await SkillSwitchTool(tmp_path).execute(name=name, on=False)

    assert out.startswith("Error:")
    assert "disabled" not in (tmp_path / "skills" / "attrezzi" / "SKILL.md").read_text("utf-8")
    if name:
        assert "attrezzi" in out, "il rifiuto dice quali skill ci sono"


async def test_on_must_be_said(tmp_path: Path) -> None:
    _skill(tmp_path, "attrezzi")

    out = await SkillSwitchTool(tmp_path).execute(name="attrezzi")

    assert out.startswith("Error:")


async def test_a_skill_whose_frontmatter_cannot_be_read_keeps_its_file(tmp_path: Path) -> None:
    """Due punti non fra virgolette in una descrizione bastano a rendere il
    frontmatter illeggibile. Riscriverlo partendo da niente lasciava nel file il
    solo ``disabled: true``: nome e descrizione persi per aver spento una skill.
    """
    path = tmp_path / "skills" / "orto" / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        "---\nname: orto\ndescription: Use when: the user asks about a made-up garden\n---\n\nBody.\n",
        encoding="utf-8",
    )
    before = path.read_text(encoding="utf-8")
    tool = SkillSwitchTool(tmp_path, live=SkillsLoader(tmp_path))

    out = await tool.execute(name="orto", on=False)

    assert out.startswith("Error:") and "frontmatter" in out
    assert "is off" not in out, "dice spenta una skill che non ha spento"
    assert path.read_text(encoding="utf-8") == before


async def test_the_name_is_the_folder_as_written_on_disk(tmp_path: Path) -> None:
    """Dove il disco non distingue le maiuscole ``ATTREZZI`` apre lo stesso file
    di ``attrezzi``, ma non è un nome dell'elenco: una skill dell'app scritta
    così passerebbe per una dell'utente, e il segno finirebbe nel file che il
    prossimo avvio ri-estrae."""
    path = _skill(tmp_path, "attrezzi")
    tool = SkillSwitchTool(tmp_path, live=SkillsLoader(tmp_path))

    out = await tool.execute(name="ATTREZZI", on=False)

    assert out.startswith("Error: there is no skill named 'ATTREZZI'")
    assert "disabled" not in path.read_text(encoding="utf-8")
