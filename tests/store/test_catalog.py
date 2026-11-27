"""Il catalogo di serie: allineato ai sorgenti, leggibile, e proposto dal tool."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from jenny.agent.tools.store import SCHEME, StoreTool
from jenny.store import catalog as catalog_mod
from jenny.store.package import read_zip
from tests.skills.test_prompt_markdown_is_english import _looks_italian

REPO = Path(__file__).resolve().parents[2]
CATALOG = REPO / "jenny" / "store" / "catalog"


def _builder():
    spec = importlib.util.spec_from_file_location("build_store_catalog", REPO / "scripts" / "build_store_catalog.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_zips_are_what_the_sources_build() -> None:
    """Un sorgente cambiato senza rifare lo zip (``scripts/build_store_catalog.py``) fa rosso."""
    built = _builder().build()
    on_disk = {p.name: p.read_bytes() for p in CATALOG.iterdir() if p.suffix in (".jenny", ".json")}
    assert set(built) == set(on_disk)
    for name, data in built.items():
        assert on_disk[name] == data, f"{name} is stale: run scripts/build_store_catalog.py"


def test_every_listed_piece_reads() -> None:
    from jenny.store.package import known_kinds

    catalog_mod.catalog.cache_clear()
    ids = json.loads((CATALOG / "index.json").read_text())["packages"]
    readable = [i for i in ids if "flow" in known_kinds() or i != "jenny.viaggio"]
    assert [p.id for p in catalog_mod.catalog()] == readable
    for package in catalog_mod.catalog():
        assert package.cover is not None, package.id
        assert package.text("title", "it") and package.text("title", "en"), package.id


@pytest.mark.skipif(not (REPO / "jenny" / "templates" / "flows").is_dir(), reason="no flows here")
def test_a_builtin_flow_carries_the_ready_model_itself() -> None:
    package = read_zip((CATALOG / "jenny.viaggio.jenny").read_bytes())
    templates = REPO / "jenny" / "templates" / "flows"
    for lang in package.flow_languages():
        assert package.payload[f"flow.{lang}.json"] == (templates / f"travel.{lang}.json").read_bytes()


def test_the_text_for_jenny_is_english() -> None:
    """Il modello imita la lingua di quel che legge (come le skill di serie)."""
    for package in catalog_mod.catalog():
        for rel in ("SKILL.md", "AGENT.md"):
            if rel in package.payload:
                lines = package.payload[rel].decode("utf-8").splitlines()
                assert not [line for line in lines if _looks_italian(line)], (package.id, rel)


async def test_the_tool_suggests_with_a_card_link_and_never_installs(tmp_path) -> None:
    tool = StoreTool(workspace=tmp_path)
    found = json.loads(await tool.execute(action="search", query="interview"))
    assert [p["id"] for p in found["pieces"]] == ["jenny.colloquio"]
    out = json.loads(await tool.execute(action="suggest", id="jenny.colloquio"))
    assert out["chatLink"] == f"[Job interview]({SCHEME}jenny.colloquio)"
    assert out["state"] == "not installed"
    assert not (tmp_path / "skills").exists()
