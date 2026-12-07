"""Il fuso orario di un posto sulla mappa, dalle sue coordinate e dal suo paese.

Serve a chi ha un'ora «del posto» e non dell'utente: l'arrivo di un volo è scritto
nell'ora di dove si atterra, e finché il telefono è sul fuso di casa quell'ora, letta
sull'orologio del telefono, è un altro istante.

Non c'è una mappa dei confini dei fusi, né sul telefono né qui. C'è la tabella che il
database dei fusi porta con sé (``zone1970.tab``, nel pacchetto ``tzdata``): per ogni
fuso i paesi che lo usano e le coordinate della sua città. Il fuso di un posto è quello
della città più vicina **tra i fusi del suo paese**: esatto dove il paese ne ha uno solo
(quasi tutti), buono dove ne ha diversi, sbagliabile solo vicino a un confine interno di
un paese grande. Senza paese vale la città più vicina in assoluto, che vicino a un
confine di stato può essere quella sbagliata: per questo il paese conta.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from loguru import logger

_TABLES = ("zone1970.tab", "zone.tab")
# ISO 6709 come lo scrive la tabella: ``±GGMM±GGGMM`` o ``±GGMMSS±GGGMMSS``.
_COORD_RE = re.compile(r"([+-])(\d{2})(\d{2})(\d{2})?([+-])(\d{3})(\d{2})(\d{2})?")

Row = tuple[frozenset[str], float, float, str]


def _degrees(sign: str, deg: str, minutes: str, seconds: str | None) -> float:
    value = int(deg) + int(minutes) / 60 + (int(seconds) / 3600 if seconds else 0.0)
    return -value if sign == "-" else value


def parse_table(text: str) -> list[Row]:
    """Le righe di ``zone1970.tab`` (o ``zone.tab``): ``(paesi, lat, lng, fuso)``."""
    out: list[Row] = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        found = _COORD_RE.fullmatch(parts[1].strip())
        if found is None:
            continue
        lat = _degrees(found[1], found[2], found[3], found[4])
        lng = _degrees(found[5], found[6], found[7], found[8])
        codes = frozenset(c.strip().upper() for c in parts[0].split(",") if c.strip())
        out.append((codes, lat, lng, parts[2].strip()))
    return out


def _read_table() -> str:
    try:
        from importlib import resources

        base = resources.files("tzdata").joinpath("zoneinfo")
        for name in _TABLES:
            entry = base.joinpath(name)
            if entry.is_file():
                return entry.read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001 — senza il pacchetto si prova il sistema
        pass
    for name in _TABLES:
        path = Path("/usr/share/zoneinfo") / name
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            continue
    return ""


@lru_cache(maxsize=1)
def _rows() -> tuple[Row, ...]:
    rows = tuple(parse_table(_read_table()))
    if not rows:
        logger.warning("No timezone table found: a place's own time is read on the user's clock")
    return rows


def _distance(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Distanza sulla sfera, in radianti: basta per dire chi è più vicino."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dlat, dlng = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlng / 2) ** 2
    return 2 * math.asin(min(1.0, math.sqrt(a)))


def timezone_at(lat: float, lng: float, country: str | None = None, *,
                rows: tuple[Row, ...] | list[Row] | None = None) -> str | None:
    """Il nome IANA del fuso del posto a (*lat*, *lng*), o ``None`` senza la tabella.

    *country* è il codice ISO a due lettere del paese, come lo dà il geocoder.
    """
    table = _rows() if rows is None else rows
    code = (country or "").strip().upper()
    mine = [r for r in table if code in r[0]] if code else []
    best = min(mine or table, key=lambda r: _distance(lat, lng, r[1], r[2]), default=None)
    return best[3] if best is not None else None
