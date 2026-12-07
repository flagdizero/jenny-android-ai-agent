"""La forma di un posto sulla mappa: un contorno o una linea. Puro: niente I/O.

Un posto grande non è un punto: un parco è un'area, un viale è una linea lunga chilometri.
Qui c'è la forma com'è salvata — ``{"kind": "area" | "line", "rings": [[[lat, lng], …], …]}``
— e le tre cose che se ne fanno: leggerla da una geometria GeoJSON, alleggerirla, e dire
quanto un punto ne è lontano.

Un'area è un insieme di anelli chiusi, e «dentro» vale a regola pari-dispari: un punto nel
buco di un parco (il lago) è fuori, e un posto fatto di più pezzi è dentro in ognuno. Una
linea è un insieme di tratti: una via in una mappa è spezzata in decine di pezzi.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

Point = tuple[float, float]          # (lat, lng)
Ring = list[Point]

AREA, LINE = "area", "line"
KINDS = (AREA, LINE)
# Oltre tanti punti una forma si alleggerisce ancora: sta nei dati del flusso e nel job
# di ogni zona, e la sentinella la ripassa a ogni lettura.
MAX_POINTS = 600
# Un anello o un tratto letto dallo stato: mai più di così, qualunque cosa ci sia scritto.
_HARD_MAX_POINTS = 4000

_M_PER_DEG_LAT = 110_540.0
_M_PER_DEG_LNG = 111_320.0


def _xy(p: Point, ref: Point) -> tuple[float, float]:
    """Metri est e nord da *ref*: basta su qualche decina di chilometri."""
    return ((p[1] - ref[1]) * _M_PER_DEG_LNG * math.cos(math.radians(ref[0])),
            (p[0] - ref[0]) * _M_PER_DEG_LAT)


def _to_segment(p: Point, a: Point, b: Point) -> float:
    ax, ay = _xy(a, p)
    bx, by = _xy(b, p)
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(ax, ay)
    t = max(0.0, min(1.0, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
    return math.hypot(ax + t * dx, ay + t * dy)


def _point(raw: Any) -> Point | None:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or len(raw) < 2:
        return None
    try:
        lat, lng = float(raw[0]), float(raw[1])
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or math.isnan(lat) or math.isnan(lng):
        return None
    return lat, lng


def clean(raw: Any) -> dict[str, Any] | None:
    """La forma letta da uno stato salvato, o ``None`` se non ne è una. Mai un'eccezione."""
    if not isinstance(raw, Mapping) or raw.get("kind") not in KINDS:
        return None
    kind = raw["kind"]
    rings: list[list[list[float]]] = []
    total = 0
    listed = raw.get("rings")
    for item in listed if isinstance(listed, Sequence) and not isinstance(listed, (str, bytes)) else []:
        if not isinstance(item, Sequence) or isinstance(item, (str, bytes)):
            continue
        ring = [p for p in (_point(x) for x in item) if p is not None]
        if kind == AREA and len(ring) >= 3 and ring[0] != ring[-1]:
            ring.append(ring[0])
        if len(ring) < (4 if kind == AREA else 2):
            continue
        total += len(ring)
        if total > _HARD_MAX_POINTS:
            return None
        rings.append([[round(lat, 5), round(lng, 5)] for lat, lng in ring])
    return {"kind": kind, "rings": rings} if rings else None


def from_geojson(geo: Any) -> dict[str, Any] | None:
    """La forma di una geometria GeoJSON (che scrive ``[lng, lat]``), o ``None`` per un punto."""
    if not isinstance(geo, Mapping):
        return None
    kind, coords = geo.get("type"), geo.get("coordinates")
    if not isinstance(coords, Sequence):
        return None

    def flip(ring: Any) -> list[list[float]]:
        out = []
        for p in ring if isinstance(ring, Sequence) else []:
            if isinstance(p, Sequence) and len(p) >= 2:
                out.append([p[1], p[0]])
        return out

    if kind == "LineString":
        return clean({"kind": LINE, "rings": [flip(coords)]})
    if kind == "MultiLineString":
        return clean({"kind": LINE, "rings": [flip(r) for r in coords]})
    if kind == "Polygon":
        return clean({"kind": AREA, "rings": [flip(r) for r in coords]})
    if kind == "MultiPolygon":
        return clean({"kind": AREA, "rings": [flip(r) for poly in coords
                                              if isinstance(poly, Sequence) for r in poly]})
    return None


def _rings(shape: Mapping[str, Any]) -> list[Ring]:
    return [[(float(p[0]), float(p[1])) for p in ring] for ring in shape.get("rings") or []]


def points(shape: Mapping[str, Any]) -> int:
    return sum(len(r) for r in shape.get("rings") or [])


def inside(shape: Mapping[str, Any], lat: float, lng: float) -> bool:
    """Il punto è dentro l'area (pari-dispari su tutti gli anelli). Una linea non ha un dentro."""
    if shape.get("kind") != AREA:
        return False
    odd = False
    for ring in _rings(shape):
        for (y1, x1), (y2, x2) in zip(ring, ring[1:]):
            if (y1 > lat) != (y2 > lat) and lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                odd = not odd
    return odd


def edge_m(shape: Mapping[str, Any], lat: float, lng: float) -> float:
    """Quanti metri dal punto al tratto più vicino della forma (il bordo, o la linea)."""
    p = (lat, lng)
    best = math.inf
    for ring in _rings(shape):
        if len(ring) == 1:
            best = min(best, math.hypot(*_xy(ring[0], p)))
        for a, b in zip(ring, ring[1:]):
            best = min(best, _to_segment(p, a, b))
    return best


def away_m(shape: Mapping[str, Any], lat: float, lng: float) -> tuple[float, float]:
    """``(fuori, dentro)``: quanti metri manca alla forma, e quanto si è addentro.

    Dentro un'area: ``(0, distanza dal bordo)``. Fuori, o per una linea: ``(distanza, 0)``.
    """
    edge = edge_m(shape, lat, lng)
    if inside(shape, lat, lng):
        return 0.0, edge
    return edge, 0.0


def reach_m(shape: Mapping[str, Any], lat: float, lng: float) -> float:
    """Quanto lontano arriva la forma dal punto: la distanza del suo vertice più lontano."""
    p = (lat, lng)
    return max((math.hypot(*_xy(v, p)) for ring in _rings(shape) for v in ring), default=0.0)


def length_m(shape: Mapping[str, Any]) -> float:
    """La lunghezza dei tratti (di una linea), o del bordo (di un'area)."""
    return sum(math.hypot(*_xy(b, a)) for ring in _rings(shape) for a, b in zip(ring, ring[1:]))


def along(shape: Mapping[str, Any], fractions: Sequence[float]) -> list[Point]:
    """I punti a quelle frazioni della lunghezza della forma, un tratto dopo l'altro."""
    spans = [(a, b, math.hypot(*_xy(b, a))) for ring in _rings(shape) for a, b in zip(ring, ring[1:])]
    total = sum(s[2] for s in spans)
    out: list[Point] = []
    if total <= 0:
        return out
    for f in fractions:
        left = max(0.0, min(1.0, f)) * total
        for a, b, n in spans:
            if left <= n and n > 0:
                t = left / n
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                break
            left -= n
        else:
            out.append(spans[-1][1])
    return out


def _thin(ring: Ring, tolerance_m: float) -> Ring:
    """Douglas-Peucker: toglie i punti che spostano la linea meno di *tolerance_m*."""
    if len(ring) <= 2:
        return ring
    keep = [False] * len(ring)
    keep[0] = keep[-1] = True
    stack = [(0, len(ring) - 1)]
    while stack:
        lo, hi = stack.pop()
        worst, at = 0.0, -1
        for i in range(lo + 1, hi):
            d = _to_segment(ring[i], ring[lo], ring[hi])
            if d > worst:
                worst, at = d, i
        if at >= 0 and worst > tolerance_m:
            keep[at] = True
            stack.append((lo, at))
            stack.append((at, hi))
    return [p for p, k in zip(ring, keep) if k]


def simplify(shape: Mapping[str, Any], tolerance_m: float = 8.0,
             max_points: int = MAX_POINTS) -> dict[str, Any] | None:
    """La stessa forma con meno punti: mai spostata più di *tolerance_m*, finché sta in
    *max_points* (la tolleranza cresce finché ci sta). ``None`` se non ne resta niente."""
    kind = shape.get("kind")
    rings = _rings(shape)
    out: dict[str, Any] | None = None
    for _ in range(12):
        thin: list[list[list[float]]] = []
        for ring in rings:
            # Un anello chiuso si assottiglia a metà per volta: fra il primo punto e
            # l'ultimo, che sono lo stesso, non c'è una corda da cui misurare.
            if kind == AREA and len(ring) > 4:
                mid = len(ring) // 2
                done = _thin(ring[: mid + 1], tolerance_m)[:-1] + _thin(ring[mid:], tolerance_m)
            else:
                done = _thin(ring, tolerance_m)
            if len(done) >= (4 if kind == AREA else 2):
                thin.append([[lat, lng] for lat, lng in done])
        out = clean({"kind": kind, "rings": thin})
        if out is None or points(out) <= max_points:
            return out
        tolerance_m *= 1.6
    return out if out is not None and points(out) <= max_points else None


def connected(shape: Mapping[str, Any], lat: float, lng: float,
              gap_m: float = 80.0) -> dict[str, Any] | None:
    """Di una linea a pezzi, solo quelli attaccati al pezzo più vicino al punto.

    Due vie con lo stesso nome nella stessa città (o nel paese accanto) sono due vie: si
    tiene quella che passa dal punto, seguita di capo in capo finché i pezzi si toccano
    (a meno di *gap_m*: un incrocio, una piazza che la interrompe).
    """
    rings = _rings(shape)
    if shape.get("kind") != LINE or not rings:
        return None
    p = (lat, lng)
    start = min(range(len(rings)),
                key=lambda i: min(_to_segment(p, a, b) for a, b in zip(rings[i], rings[i][1:])))
    kept, todo = {start}, [start]
    while todo:
        cur = rings[todo.pop()]
        ends = (cur[0], cur[-1])
        for i, other in enumerate(rings):
            if i in kept:
                continue
            near = min(min(math.hypot(*_xy(e, o)) for o in (other[0], other[-1])) for e in ends)
            if near > gap_m:
                # Un capo che arriva a metà dell'altro pezzo (una T) conta lo stesso.
                near = min(min(_to_segment(e, a, b) for a, b in zip(other, other[1:])) for e in ends)
                near = min(near, min(_to_segment(o, a, b) for o in (other[0], other[-1])
                                     for a, b in zip(cur, cur[1:])))
            if near <= gap_m:
                kept.add(i)
                todo.append(i)
    return clean({"kind": LINE, "rings": [[[lat, lng] for lat, lng in rings[i]]
                                          for i in sorted(kept)]})
