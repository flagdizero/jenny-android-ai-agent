"""In chat le formule in riga ``$…$`` restano spente.

«Costa $5, forse $10» non è matematica. ``renderRich`` le accende solo con
``{ inlineDollar: true }``, che il lettore delle pagine wiki passa e la chat no.
La chat di casa disegna le risposte con ``renderReplyExtras`` (``shared/reply.js``):
lo garantisce questo banco, guardando che la' dentro ogni chiamata abbia un solo
argomento.
"""

from __future__ import annotations

import re

from support.js_harness import ASSETS

REPLY = ASSETS / "shared" / "reply.js"


def _calls(source: str) -> list[str]:
    """Gli argomenti di ogni ``renderRich(...)``, con le parentesi bilanciate."""
    out = []
    for m in re.finditer(r"\b(?:renderRich|renderReplyExtras)\(", source):
        depth, i = 1, m.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(source[i], 0)
            i += 1
        out.append(source[m.end():i - 1])
    return out


def test_the_shared_reply_pass_passes_only_the_container() -> None:
    """Le chiamate della chat passano da `renderReplyExtras`: dentro, non
    accende il dollaro."""
    reply = REPLY.read_text(encoding="utf-8")
    assert _calls(reply) == ["node", "node"], _calls(reply)
