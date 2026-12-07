"""Due nomi sono lo stesso posto? Il confronto fra quel che dice l'utente e un nome noto."""

from __future__ import annotations

import unicodedata
from difflib import SequenceMatcher
from typing import Any

# Quanto due nomi devono somigliarsi per essere lo stesso posto ritoccato (0-1).
SAME_NAME = 0.75


def plain(text: str) -> str:
    """Un nome senza accenti, maiuscole e spazi doppi, per confrontarlo con un altro."""
    base = unicodedata.normalize("NFKD", text)
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).lower().split())


def same_name(a: Any, b: Any, *, loose: bool = True) -> bool:
    """Due nomi sono lo stesso posto: uguali, o (*loose*) uno dentro l'altro, o quasi uguali."""
    one, two = plain(str(a or "")), plain(str(b or ""))
    if not one or not two:
        return False
    if one == two:
        return True
    if not loose or min(len(one), len(two)) < 4:  # due lettere stanno dentro qualunque nome
        return False
    return one in two or two in one or SequenceMatcher(None, one, two).ratio() >= SAME_NAME


def key_of(name: Any, near: Any = None) -> str:
    """La chiave di un posto nel registro: il nome, più il «vicino a» con cui lo si cerca.
    Lo stesso nome cercato in due città è due posti diversi."""
    def flat(value: Any) -> str:
        return " ".join(str(value or "").lower().split())

    return flat(name) + (" @ " + flat(near) if flat(near) else "")
