"""Il pannello subagent è cablato alla policy, e non ha modi di aggirarla.

``test_subagent_panel_policy.py`` esegue le regole; qui si controlla che
``mobile-chat.js`` le *usi* — un pannello che ricalcolasse a mano quali card
mostrare passerebbe quei test e regredirebbe comunque. Sono asserzioni sul
sorgente, nello stile di ``test_mascot_size_contract.py``: la WebUI non ha un
runner JS con DOM, e queste poche righe coprono proprio i punti che sul device
sono già andati storti una volta.
"""

from __future__ import annotations

import re
from pathlib import Path

from support.js_harness import UI

DIALOG_JS = UI / "assets" / "shared" / "dialog.js"
CSS = UI / "assets" / "mobile-style.css"


def test_the_detail_modal_is_a_sheet_like_every_other_detail_surface() -> None:
    """Piena larghezza e ancorata in basso, come gli altri dettagli della UI.

    Era nata come variante del confirm — 92vw sospesi in mezzo allo schermo — ed
    era la sola superficie di dettaglio della UI a non essere un `.oc-sheet`. Il
    margine per lato lo pagavano le righe di attività, che sono monospazio.
    """
    html = DIALOG_JS.read_text(encoding="utf-8")
    dialog = re.search(r'<dialog[^>]*id="oc-detail-dialog"[^>]*>', html)
    assert dialog, "il <dialog> del dettaglio non è stato trovato"
    classes = dialog.group(0)
    assert "oc-sheet" in classes, "il dettaglio non usa il guscio sheet condiviso"
    assert "oc-dialog" not in classes, "il dettaglio è tornato una card centrata"
    assert "oc-sheet-inner" in html.split('id="oc-detail-dialog"')[1][:400]

    css = CSS.read_text(encoding="utf-8")
    rule = re.search(r"\n\.oc-detail \{(.*?)\}", css, re.S)
    assert rule, "la regola .oc-detail non è stata trovata"
    body = rule.group(1)
    # Nessuna larghezza propria: quella la dà `.oc-sheet` (100%).
    assert "width" not in body, "il dettaglio si ridà una larghezza tutta sua"
    # Il tetto in altezza invece deve restare qui: `.oc-sheet` non ne ha, e senza
    # tetto un flusso che cresce spinge la X fuori dallo schermo.
    assert re.search(r"max-height:\s*\d+vh", body), "manca il tetto in vh"


def test_relaunch_from_the_ui_stays_manual() -> None:
    """Un umano che premo Rilancia non lo rifiuta il tetto automatico."""
    routes = (
        Path(__file__).resolve().parents[2] / "jenny" / "webui" / "subagent_routes.py"
    ).read_text(encoding="utf-8")
    assert "manual=True" in routes
