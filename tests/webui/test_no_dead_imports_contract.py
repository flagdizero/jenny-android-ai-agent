"""Niente import mai usati.

Un nome importato deve comparire anche fuori dalla riga che lo importa: vale
per ogni file della casa e di ``shared/``. (Nato per l'officina, dove
``batteryExemptionNeeded`` era importato e mai chiamato; tolta l'officina il
04/12/2026, il controllo e' rimasto ed e' stato allargato a tutti i file.)
"""

from __future__ import annotations

import re

import pytest
from support.js_harness import ASSETS

_FILES = sorted(
    [p for p in ASSETS.glob("*.js")] + [p for p in (ASSETS / "shared").glob("*.js")]
)
_IMPORT = re.compile(r"^import\s+\{([^}]*)\}\s+from\s+['\"][^'\"]+['\"];?", re.M)


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    return re.sub(r"(?m)(^|[^:'\"\\])//.*$", r"\1", src)


@pytest.mark.parametrize("path", _FILES, ids=lambda p: p.relative_to(ASSETS).as_posix())
def test_every_imported_name_is_used(path) -> None:
    src = path.read_text(encoding="utf-8", errors="replace")
    body = _strip_comments(_IMPORT.sub(" ", src))
    unused = []
    for block in _IMPORT.findall(src):
        for spec in block.split(","):
            spec = spec.strip()
            if not spec:
                continue
            local = spec.split(" as ")[-1].strip()
            # Non dopo un punto (`obj.name` e' un altro nome), ma si' dopo uno
            # spread (`...NAME`).
            if not re.search(rf"(?:(?<![\w$.])|(?<=\.\.\.)){re.escape(local)}(?![\w$])", body):
                unused.append(local)
    assert not unused, f"import mai usati: {unused}"
