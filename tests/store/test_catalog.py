"""I pezzi dei test: si costruiscono, si leggono, si tengono fra loro; e il tool.

Nell'APK non c'è più un catalogo: senza la bottega in rete la vetrina è vuota.
"""

from __future__ import annotations

import json

from jenny.agent.tools.store import SCHEME, StoreTool
from jenny.store import catalog as catalog_mod
from tests.skills.test_prompt_markdown_is_english import _looks_italian
from tests.store.sample_pieces import SKILL_ID, samples
from tests.store.shop_catalog import REPO, SOURCES, built, pieces, put_on_shelf


def test_without_the_shop_the_window_is_empty(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(catalog_mod, "current_workspace", lambda: tmp_path)
    assert catalog_mod.catalog() == ()
    assert not (REPO / "jenny" / "store" / "catalog").exists()
    assert not (REPO / "jenny" / "flow").exists()


def test_every_source_builds_and_reads() -> None:
    folders = sorted(p.name for p in SOURCES.iterdir() if p.is_dir())
    assert list(built()) == folders
    for package in pieces():
        assert package.cover is not None, package.id
        assert package.text("title", "it") and package.text("title", "en"), package.id


def test_the_links_between_pieces_hold() -> None:
    """Ogni ``includes`` esiste, ogni ``part_of`` è incluso dal suo pezzo, niente giri."""
    by_id = {p.id: p for p in pieces()}
    for package in by_id.values():
        for part_id in package.meta.get("includes") or []:
            assert part_id in by_id, f"{package.id} includes {part_id}, not in the catalog"
            assert package.id not in (by_id[part_id].meta.get("includes") or []), package.id
        parent = package.meta.get("part_of")
        if parent is not None:
            assert package.id in (by_id[parent].meta.get("includes") or []), package.id


def test_the_course_runs_its_notebook_and_names_it() -> None:
    by_id = {p.id: p for p in pieces()}
    course = by_id["jenny.corso-tedesco"]
    assert course.kind == "app" and course.conducts and course.ready_notebook
    assert course.meta["includes"] == ["jenny.conversazione"]
    assert course.meta["notebook"]["it"] == "Tedesco"


def test_the_trip_runs_its_notebook_like_the_course() -> None:
    """Il Viaggio è un'app che conduce, e nessun «di serie»."""
    package = next(p for p in pieces() if p.id == "jenny.viaggio")
    assert "builtin" not in package.meta and "price" not in package.meta
    assert package.kind == "app" and package.conducts and package.ready_notebook
    assert package.lives == "notebook" and package.meta["notebook"]["en"] == "Trip"


def test_the_text_for_jenny_is_english() -> None:
    """Il modello imita la lingua di quel che legge (come le skill di serie)."""
    for package in pieces():
        for rel in ("SKILL.md", "AGENT.md"):
            if rel in package.payload:
                lines = package.payload[rel].decode("utf-8").splitlines()
                assert not [line for line in lines if _looks_italian(line)], (package.id, rel)


async def test_the_tool_suggests_with_a_card_link_and_never_installs(tmp_path,
                                                                     monkeypatch) -> None:
    put_on_shelf(monkeypatch, *samples())
    tool = StoreTool(workspace=tmp_path)
    found = json.loads(await tool.execute(action="search", query="interview"))
    assert [p["id"] for p in found["pieces"]] == [SKILL_ID]
    out = json.loads(await tool.execute(action="suggest", id=SKILL_ID))
    assert out["chatLink"] == f"[Practice interview]({SCHEME}{SKILL_ID})"
    assert out["state"] == "not installed"
    assert not (tmp_path / "skills").exists()
