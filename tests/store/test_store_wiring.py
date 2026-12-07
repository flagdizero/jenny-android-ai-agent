"""La bottega è cablata dappertutto: il pacchetto, le RPC, il tool, la casa.

Ogni controllo guarda un punto diverso, perché un taglio a metà (un merge sbagliato,
un file spostato) ne toglie solo alcuni senza far diventare rosso nient'altro.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
UI = REPO / "jenny" / "templates" / "ui"


def test_the_store_commands_are_registered():
    from jenny.webui.commands import _COMMAND_FAMILIES

    module, table = _COMMAND_FAMILIES["store"]
    commands = getattr(importlib.import_module(module), table)
    assert {"store.list", "store.install", "store.remove"} <= set(commands)


def test_jenny_has_the_store_tool():
    from jenny.agent.tools.loader import _HARDCODED_TOOL_MODULES

    assert "store" in _HARDCODED_TOOL_MODULES
    importlib.import_module("jenny.agent.tools.store")


def test_the_house_has_the_store():
    from jenny.utils.android_assets import _UI_MANIFEST

    assert "assets/home-store.js" in _UI_MANIFEST
    assert "assets/shared/store-card.js" in _UI_MANIFEST
    assert 'id="home-store-door"' in (UI / "index.html").read_text(encoding="utf-8")
    for lang in ("it", "en"):
        strings = json.loads((UI / "assets" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        assert strings["home"]["store"]["install"]


def test_the_store_door_icon_is_fixed():
    """L'icona della porta sono tre immagini scritte nella pagina (How I feel, Trip,
    Note): nessun codice la ridisegna, quindi non cambia col catalogo (prima prendeva
    le copertine delle novità, e con una sola novità la porta aveva la sua faccia)."""
    page = (UI / "index.html").read_text(encoding="utf-8")
    door = page[page.index('id="home-store-door"'):]
    door = door[:door.index("</button>")]
    assert door.count('class="home-store-door-art"') == 3
    # Dentro la pagina, non un file da andare a prendere: niente da perdere per strada.
    assert door.count('<img src="data:image/svg+xml;base64,') == 3
    for script in (UI / "assets").glob("home-*.js"):
        text = script.read_text(encoding="utf-8")
        assert "home-store-door-covers" not in text, script.name
        assert "home-store-door-art" not in text, script.name
