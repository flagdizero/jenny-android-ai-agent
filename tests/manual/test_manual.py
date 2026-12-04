"""Il manuale di Jenny: generato da ``docs/``, letto da ``debug action=manual``."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

from jenny.agent.tools.diagnostics import DebugTool
from jenny.diagnostics import manual

ROOT = Path(__file__).resolve().parents[2]


def _builder():
    spec = importlib.util.spec_from_file_location("build_manual", ROOT / "scripts/build_manual.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _fresh_cache():
    manual.reset_cache()
    yield
    manual.reset_cache()


def test_the_committed_manual_matches_docs():
    """Se fallisce: ``python3 scripts/build_manual.py`` e committa ``jenny/manual``."""
    files = _builder().build()
    out = ROOT / "jenny" / "manual"
    stale = [rel for rel, text in files.items()
             if not (out / rel).is_file() or (out / rel).read_text(encoding="utf-8") != text]
    extra = sorted(
        str(p.relative_to(out)) for p in (out / "guide").rglob("*.md")
        if str(p.relative_to(out)) not in files
    )
    assert not stale and not extra, f"jenny/manual is stale: {stale + extra}"


def test_every_page_of_the_index_opens_and_every_link_resolves():
    names = {name for name, _title in manual.pages()}
    assert any(n.startswith("maps/") for n in names)
    assert {"using/scheduling", "reference/tools", "internals/architecture"} <= names
    assert not any(n.startswith("contribute/") for n in names)
    broken = []
    for name in names:
        text = manual.page(name)
        assert text, name
        for target in re.findall(r"\(page ([a-z]+/[\w.-]+)", text):
            if target not in names:
                broken.append(f"{name} → {target}")
    assert not broken, broken


def test_conversion_of_links_and_images():
    build = _builder()
    text = (
        "# Title\n\nSee [the tools](../reference/tools.md#debug), [here](#top), "
        "[code](../../jenny/agent/loop.py), [site](https://x.test) and ![a phone](../img/p.png).\n"
        "```\n[not](./a.md)\n```\n"
        "Lives in `jenny_extensions/x/y.py`.\n"
    )
    out = build.convert(text, "using", Path("docs/using/page.md"))
    assert out.startswith("---\ntitle: Title\nsource: docs/using/page.md\n---\n")
    assert "the tools (page reference/tools#debug)" in out
    assert "here (page using/page#top)" in out
    assert "code (`jenny/agent/loop.py`)" in out
    assert "[site](https://x.test)" in out
    assert "[image: a phone]" in out
    assert "[not](./a.md)" in out
    assert "jenny_extensions" not in out


async def test_manual_action_index_page_and_search(tmp_path):
    tool = DebugTool(tmp_path)
    index = await tool.execute(action="manual")
    assert index.startswith("# Jenny's manual")
    page = await tool.execute(action="manual", pattern="maps/reminders")
    assert page.startswith("Manual page maps/reminders, lines 1-")
    assert "Failure map: reminders" in page
    same = await tool.execute(action="manual", pattern="(page guide/using/scheduling.md#x)")
    assert same.startswith("Manual page using/scheduling,")
    found = await tool.execute(action="manual", pattern="reminder late doze")
    assert found.startswith("Manual pages for")
    assert "- maps/reminders — " in found
    nothing = await tool.execute(action="manual", pattern="zzqqxx")
    assert nothing.startswith("Nothing in the manual")


async def test_a_long_page_is_paged(tmp_path):
    tool = DebugTool(tmp_path)
    first = await tool.execute(action="manual", pattern="reference/tools", limit=50)
    assert "lines 1-50 of" in first and "from_line=51 reads on" in first
    second = await tool.execute(action="manual", pattern="reference/tools", from_line=51, limit=50)
    assert "lines 51-100 of" in second


def test_the_skill_ships_and_points_to_the_tool():
    from jenny.utils.android_assets import bundled_skill_names

    assert "manual" in bundled_skill_names()
    text = (ROOT / "jenny/skills/manual/SKILL.md").read_text()
    assert "debug action=report" in text and "maps/" in text and 'agent_type="debugger"' in text
