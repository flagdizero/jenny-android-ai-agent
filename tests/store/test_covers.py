"""Le immagini della vetrina che vanno con il pezzo: l'icona nell'app, le copertine nel quaderno.

La vetrina le legge dalla copia dell'indice, che si svuota; un'app installata e un
quaderno nato da un flusso le portano con sé (``jenny/store/covers.py``).
"""

from __future__ import annotations

import base64
import dataclasses
import json
from pathlib import Path

import pytest

from jenny.store import catalog as catalog_mod
from jenny.store import installer, ledger
from jenny.store.covers import notebook_cover
from jenny.store.package import PackageError, read_zip
from jenny.webui.apps_api import list_apps_payload
from jenny.webui.store_commands import store_take
from jenny.webui.wiki_routes import _collect_projects
from tests.store import test_store_take as take
from tests.store.shop_catalog import pieces
from tests.store.support import ICON_SVG, SKILL_MD, app_zip, meta, zip_of

COURSE = take.COURSE
# Le fixture del prendere un pezzo: un workspace vero, il contesto dei comandi, il driver dei flussi.
ws, ctx, bus = take.ws, take.ctx, take.bus

V = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3 5"/>'
H = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2 1"/>'
SQ = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"/>'


def _decoded(url: str) -> bytes:
    return base64.b64decode(url.split(",", 1)[1])


def test_a_package_reads_its_tiles_and_ink() -> None:
    files = {"package.json": json.dumps(meta("skill", tileInk="#1c1c22")),
             "payload/SKILL.md": SKILL_MD, "listing/tile-v.svg": V, "listing/tile-h.svg": H}
    package = read_zip(zip_of(files))
    assert {k: v[1] for k, v in package.tiles.items()} == {"v": V, "h": H}
    assert package.tile_ink == "#1c1c22"


def test_a_bad_ink_is_refused() -> None:
    files = {"package.json": json.dumps(meta("skill", tileInk="black")),
             "payload/SKILL.md": SKILL_MD}
    with pytest.raises(PackageError) as err:
        read_zip(zip_of(files))
    assert err.value.code == "bad_manifest"


def test_an_installed_app_keeps_its_icon_and_is_not_changed_by_you(ws: Path) -> None:
    item = installer.install(ws, read_zip(app_zip()), origin="bottega", reviewed=True)
    folder = ws / "apps" / item.folder
    assert (folder / ".jenny" / "icon.svg").read_text() == ICON_SVG
    assert not installer.changed_by_you(ws, ledger.get(ws, item.id))
    entry = next(a for a in list_apps_payload(ws)["apps"] if a["slug"] == item.folder)
    assert _decoded(entry["icon_image"]).decode() == ICON_SVG


def test_an_update_brings_the_new_icon(ws: Path) -> None:
    item = installer.install(ws, read_zip(app_zip()), origin="bottega", reviewed=True)
    newer = dataclasses.replace(read_zip(app_zip(version="1.1")),
                                listing={"icon.svg": SQ})
    installer.update(ws, newer)
    assert (ws / "apps" / item.folder / ".jenny" / "icon.svg").read_bytes() == SQ


def test_an_app_without_icon_keeps_the_glyph(ws: Path) -> None:
    plain = dataclasses.replace(read_zip(app_zip(pkg_id="jenny.plain")), listing={})
    item = installer.install(ws, plain, origin="bottega", reviewed=True)
    entry = next(a for a in list_apps_payload(ws)["apps"] if a["slug"] == item.folder)
    assert entry["icon_image"] is None and entry["icon"]


async def test_a_ready_notebook_is_born_with_the_piece_covers(ctx, ws, bus, monkeypatch) -> None:
    def dressed(p):
        if p.id != COURSE:
            return p
        return dataclasses.replace(p, meta={**p.meta, "tileInk": "#1c1c22"},
                                   listing={**p.listing, "tile-v.svg": V, "tile-h.svg": H, "icon.svg": SQ})
    shelf = tuple(dressed(p) for p in pieces())
    monkeypatch.setattr(catalog_mod, "catalog", lambda: shelf)
    out = await store_take(ctx, {"id": COURSE, "new": True, "lang": "it"})
    root = ws / "wikis" / out["notebook"]
    cover = notebook_cover(root)
    assert cover is not None and cover["ink"] == "#1c1c22"
    assert (_decoded(cover["v"]), _decoded(cover["h"]), _decoded(cover["icon"])) == (V, H, SQ)
    listed = {p["name"]: p for p in _collect_projects(ws / "wikis")[0]}
    assert listed[out["notebook"]]["cover"] == cover
    # le copertine non sono pagine del quaderno
    assert listed[out["notebook"]]["pages"] == sum(1 for _ in (root / "wiki").rglob("*.md"))


async def test_a_notebook_made_by_hand_has_no_cover(ctx, ws, bus) -> None:
    root = ws / "wikis" / "piante"
    (root / "wiki").mkdir(parents=True)
    (root / "AGENTS.md").write_text("# piante\n")
    listed = {p["name"]: p for p in _collect_projects(ws / "wikis")[0]}
    assert "piante" in listed and "cover" not in listed["piante"]
