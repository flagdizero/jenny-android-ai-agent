"""La tendina dello scope sta nello schermo, scorre, e mette in cima l'ultima.

Tre guasti visti sul telefono, tutti e tre invisibili finche' i progetti erano
due:

1. il chip usciva a spigolo vivo sul tema `kyoto`, perche' prendeva
   ``--radius-seg`` — che e' il raggio dei controlli segmentati, e quel tema lo
   porta a 2px. La pillola distingue il chip (che si apre) dalle etichette
   squadrate intorno: non puo' dipendere dal tema;
2. il pannello cresceva con l'elenco e a sette wiki usciva dallo schermo
   dall'alto. Quel che spariva era la testa, cioe' la voce "personale" con cui
   si torna indietro — e non c'era modo di raggiungerla, perche' non scorreva;
3. l'ordine era quello alfabetico della discovery, mentre ogni riga stampa da
   quanto la wiki non si muove. Il progetto su cui si stava lavorando finiva
   dove capitava la sua iniziale.

Asserzioni sul sorgente, come ``test_thinking_scroll_contract.py``: la WebUI non
ha un runner JS con DOM.
"""

from __future__ import annotations

import re

from support.js_harness import UI

CSS = UI / "assets" / "mobile-style.css"


def _css() -> str:
    return CSS.read_text(encoding="utf-8")


# ── 1. Il chip e' una pillola ovunque ─────────────────────────────────────


def test_no_theme_squares_the_pill() -> None:
    """La regola sopra tiene solo finche' `--radius-pill` resta uno solo.

    Se un tema lo ridefinisce siamo daccapo, con la differenza che stavolta la
    causa e' scritta a un capo del file e l'effetto all'altro.
    """
    definitions = re.findall(r"--radius-pill:\s*([^;]+);", _css())
    assert definitions == ["999px"], (
        f"--radius-pill non e' piu' un valore unico: {definitions} — un tema puo' squadrare il chip"
    )
