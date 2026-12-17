"""Ogni id di ``index.html`` compare una volta sola.

Con due elementi con lo stesso id ``getElementById`` restituisce il primo, e il
codice di una pagina scrive nell'elemento dell'altra senza che niente si rompa
in modo visibile. Il 17/12/2026 la riga nuova «Sempre permesso» in Impostazioni
riusava ``home-rules-label``, l'etichetta della scheda «Le regole che le hai
dato tu»: la riga mostrava il titolo dell'altra scheda (provato su jenny_s22).
"""

from __future__ import annotations

import collections
import re
from pathlib import Path

INDEX = Path(__file__).resolve().parents[2] / "jenny" / "templates" / "ui" / "index.html"


def test_index_html_ids_are_unique() -> None:
    html = re.sub(r"<!--.*?-->", "", INDEX.read_text(encoding="utf-8"), flags=re.S)
    counts = collections.Counter(re.findall(r'\bid="([^"]+)"', html))
    assert [name for name, n in counts.items() if n > 1] == []
