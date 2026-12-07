"""I posti di un'app in un quaderno: trovati o no sulla mappa, o messi a mano dall'utente.

Un'app che aspetta l'utente in un posto lo dice per nome (``wants``: ``place`` e, se
serve, ``near``). Il punto lo cerca il codice, una volta per nome, e resta qui
(``data/places.json`` dell'app nel quaderno): cos'è, il suo fuso, la via e la forma di
un posto grande. Un posto non trovato si ricerca dopo :data:`RETRY`; uno che l'utente ha
corretto dal foglio dei luoghi (``by: user``) non si ricerca più.

Il geocoder è lento (una chiamata al telefono, a volte alla rete): chi cerca lo fa fuori
da ogni lock e poi scrive solo quel che nel frattempo nessuno ha scritto
(:func:`merge`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypeGuard

from loguru import logger

from jenny.places import find, zone
from jenny.places.names import key_of
from jenny.utils.path import read_json_dict, write_json

BOOK_FILE = "places.json"
# Un posto non trovato, o una forma che il servizio non ha dato, si ricerca dopo così.
RETRY = timedelta(hours=6)
# Quanti posti si cercano in un giro, e quanti candidati vede l'utente che corregge.
MAX_LOOKUPS = 40
CANDIDATES = 5

Spot = tuple[str, str | None]
Locate = Callable[[str, str | None], Awaitable[dict[str, Any] | None]]

# Il geocoder e le forme, sostituibili (i test, un telefono senza mappa). Con un
# geocoder finto e senza gli altri due, vie e forme non si cercano.
_locate: Locate | None = None
_shape: Callable[..., Awaitable[Any]] | None = None
_street_of: Callable[..., Awaitable[str | None]] | None = None


def bind(*, locate: Locate | None = None, shape: Callable[..., Awaitable[Any]] | None = None,
         street_of: Callable[..., Awaitable[str | None]] | None = None) -> None:
    global _locate, _shape, _street_of
    _locate, _shape, _street_of = locate, shape, street_of


def _iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


def _instant(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)


def read(home: Path) -> dict[str, dict[str, Any]]:
    """``{chiave: luogo}``: un luogo trovato ha ``lat`` e ``lng``; uno cercato e non
    trovato è ``{"missing": true, "at"}``."""
    data = read_json_dict(Path(home) / BOOK_FILE)
    return {k: dict(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)}


def write(home: Path, book: Mapping[str, Mapping[str, Any]]) -> None:
    path = Path(home) / BOOK_FILE
    if not book:
        try:
            path.unlink()
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {k: dict(v) for k, v in book.items()})


def found(hit: Any) -> TypeGuard[Mapping[str, Any]]:
    return isinstance(hit, Mapping) and not hit.get("missing") and hit.get("lat") is not None


def _due(hit: Any, now: datetime) -> bool:
    """Il posto va cercato adesso: mai cercato, o non trovato da più di :data:`RETRY`."""
    if not isinstance(hit, Mapping):
        return True
    if not hit.get("missing"):
        return False
    tried = _instant(hit.get("at"))
    return tried is None or now - tried >= RETRY


def _shape_due(hit: Mapping[str, Any], now: datetime) -> bool:
    if hit.get("kind") not in ("street", "area", "place") or "shape" in hit:
        return False
    if hit["kind"] == "street" and not hit.get("street"):
        return False
    tried = _instant(hit.get("shape_at"))
    return tried is None or now - tried >= RETRY


def pending(book: Mapping[str, Any], spots: list[Spot], now: datetime) -> bool:
    """C'è qualcosa da chiedere alla mappa per *spots*: un posto, una via, una forma."""
    shapes = _shape is not None or _locate is None
    streets = _street_of is not None or _locate is None
    for name, near in spots:
        hit = book.get(key_of(name, near))
        if _due(hit, now):
            return True
        if not found(hit):
            continue
        if streets and hit.get("kind") == "street" and "street" not in hit:
            return True
        if shapes and _shape_due(hit, now):
            return True
    return False


async def look(book: Mapping[str, Any], spots: list[Spot],
               now: datetime) -> dict[str, dict[str, Any]]:
    """Quel che la mappa dice dei posti di *spots* che *book* non sa ancora:
    ``{chiave: luogo intero}`` per i posti cercati adesso, ``{chiave: {"_for": punto,
    ...}}`` per la via o la forma di uno già trovato. Non scrive: v. :func:`merge`."""
    locate = _locate or find.locate
    shape_fn = _shape or (find.shape if _locate is None else None)
    street_fn = _street_of or (find.street_of if _locate is None else None)
    out: dict[str, dict[str, Any]] = {}
    looked = 0
    for name, near in spots:
        key = key_of(name, near)
        if key in out:
            continue
        hit = book.get(key)
        if _due(hit, now):
            if looked >= MAX_LOOKUPS:
                continue
            looked += 1
            try:
                got = await locate(name, near)
            except Exception as exc:  # noqa: BLE001 — un posto non trovato non ferma niente
                logger.debug("places: {!r} near {!r} not located: {}", name, near, exc)
                got = None
            hit = dict(got) if got else {"missing": True, "at": _iso(now)}
            out[key] = hit
        if not found(hit):
            continue
        place: dict[str, Any] = dict(hit)
        patch: dict[str, Any] = {}
        if place.get("kind") == "street" and "street" not in place and street_fn is not None:
            said = await street_fn(place)
            if said is not None:
                place["street"] = patch["street"] = find.street_for(name, said, near)
                if not patch["street"]:
                    # Un posto col nome che sta su quella via: non è la via.
                    place["kind"] = patch["kind"] = "place"
        if shape_fn is not None and _shape_due(place, now):
            try:
                patch["shape"] = await shape_fn(place, [name])
            except Exception as exc:  # noqa: BLE001 — una forma mancata non ferma niente
                logger.debug("places: shape of {!r} not fetched: {}", name, exc)
                patch["shape_at"] = _iso(now)
        if patch:
            if key in out:
                out[key].update(patch)
            else:
                out[key] = {"_for": [place.get("lat"), place.get("lng")], **patch}
    return out


def merge(book: dict[str, dict[str, Any]], news: Mapping[str, Mapping[str, Any]]) -> bool:
    """Scrive in *book* quel che :func:`look` ha trovato, se nel frattempo nessuno ci ha
    messo altro: un posto solo dove mancava, una forma solo sul punto per cui è stata
    cercata. ``True`` se è cambiato qualcosa che una zona legge."""
    redo = False
    for key, hit in news.items():
        old = book.get(key)
        if "_for" in hit:
            point = list(hit["_for"])
            if old is not None and found(old) and [old.get("lat"), old.get("lng")] == point:
                fresh = {k: v for k, v in old.items() if k != "shape_at"}
                fresh.update({k: v for k, v in hit.items() if k != "_for"})
                book[key] = fresh
                redo = redo or bool(hit.get("shape") or hit.get("street") or hit.get("kind"))
            continue
        if not found(old):
            book[key] = dict(hit)
            redo = True
    return redo


async def search(name: str, near: str | None, query: Any) -> list[dict[str, Any]]:
    """«Non è lì»: i posti che la mappa dà per *query*, cercati attorno al «vicino a»."""
    from jenny.runtime import location

    text = " ".join(str(query or "").split())[:200] or name
    if not location.geocoder_available():
        raise LookupError("this phone cannot look places up")
    fix = None
    if near:
        around = await location.find_places(near)
        if around:
            fix = location.LocationFix(around[0].latitude, around[0].longitude, None, 0)
    matches = await location.find_places(text, near=fix)
    return [{"name": m.name, "address": m.address, "lat": m.latitude, "lng": m.longitude,
             "kind": getattr(m, "kind", "") or "", "country": getattr(m, "country", "") or "",
             "street": getattr(m, "street", "") or ""}
            for m in matches[:CANDIDATES]]


def pinned(name: str, near: str | None, choice: Mapping[str, Any]) -> dict[str, Any]:
    """Il luogo che l'utente ha scelto fra i candidati di :func:`search`, come sta nel
    registro. ``ValueError`` se il punto non è un punto."""
    try:
        lat, lng = float(choice["lat"]), float(choice["lng"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("lat and lng required") from exc
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError("lat and lng out of range")
    kind = str(choice.get("kind") or "")
    country = str(choice.get("country") or "")[:2]
    out: dict[str, Any] = {
        "lat": lat, "lng": lng, "name": str(choice.get("name") or "")[:120],
        "address": str(choice.get("address") or "")[:200],
        "kind": kind if kind in zone.ZONE_RADIUS_M else "",
        "country": country, "tz": find.clock_of(lat, lng, country), "by": "user"}
    street = find.street_for(name, choice.get("street"), near)
    if street:
        out["street"] = street
    elif out["kind"] == "street" and choice.get("street"):
        out["kind"] = "place"
    return out


def row(name: str, near: str | None, hit: Any) -> dict[str, Any]:
    """Un posto come lo mostra il foglio dei luoghi: trovato o no, dove, quanto se ne
    riconosce (``outline``: tutta l'area o la via; ``street``: la via dal nome; ``""``:
    un cerchio attorno al punto)."""
    from jenny.agent.tools.location import map_url

    ok = found(hit)
    extent = ""
    if ok:
        _radius, _core, street, shape = zone.zone_extent(hit)
        extent = "outline" if shape is not None else "street" if street else ""
    return {
        "key": key_of(name, near), "name": name, "near": near or "",
        "state": "found" if ok else "missing" if isinstance(hit, Mapping) else "pending",
        "address": (hit.get("address") or hit.get("name") or "") if ok else "",
        "kind": (hit.get("kind") or "") if ok else "",
        "pinned": bool(ok and hit.get("by") == "user"),
        "extent": extent,
        "map": map_url(float(hit["lat"]), float(hit["lng"])) if ok else "",
    }
