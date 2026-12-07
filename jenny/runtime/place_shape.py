"""La forma di un posto grande, presa una volta da OpenStreetMap.

La mappa del telefono dà un punto e non dice quanto è grande il posto: un parco, un
aeroporto, un viale sono un punto solo. Qui, per un posto che il telefono ha già trovato,
si chiede a OpenStreetMap (Nominatim, **un host fisso**) la sua forma — il contorno di
un'area, la linea di una via — e la si rende come la vuole :mod:`jenny.utils.geo_shape`.

Due regole tengono insieme le due mappe, che scrivono i nomi in modi diversi:

* **il punto è quello del telefono.** OpenStreetMap si interroga solo lì attorno, e una
  forma vale solo se passa da quel punto (un'area lo contiene, o quasi; una via ci passa);
* **il nome lo giudica il telefono.** Di una via si prende la linea che OpenStreetMap ha
  in quel punto, e poi si chiede al telefono «che via è» in qualche punto della linea: se
  non risponde col nome del posto, la linea è di un'altra via e si butta.

Cosa esce dal telefono: il nome del posto com'è scritto e il riquadro attorno al suo
punto. Mai la posizione dell'utente: questa ricerca si fa quando il posto viene messo
sulla mappa, non quando ci si arriva. Le regole d'uso di Nominatim chiedono un User-Agent
che dica chi è e non più di una richiesta al secondo: qui sono in fila, una al secondo.

Senza rete, o senza una forma che regga, ``None``: il posto resta un punto col suo
cerchio, com'era.
"""

from __future__ import annotations

import asyncio
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import httpx
from loguru import logger

from jenny.security.fetch import JENNY_USER_AGENT
from jenny.utils import geo_shape

NOMINATIM_URL = "https://nominatim.openstreetmap.org"

_TIMEOUT_S = 12.0
# Le regole d'uso: al più una richiesta al secondo, per tutta l'app.
_MIN_GAP_S = 1.1
# Mezzo lato del riquadro attorno al punto del telefono, in gradi: una decina di chilometri.
_BOX_DEG = 0.09
# Quanti risultati per richiesta (il tetto del servizio) e quante pagine di una via.
_LIMIT = 40
_STREET_PAGES = 3

# Un'area vale se contiene il punto del telefono, o se il suo bordo gli passa a meno di
# così: il punto che la mappa dà per un parco è spesso il suo cancello.
AREA_NEAR_M = 150.0
# Sotto questa misura un'area non serve: per un posto piccolo il cerchio va già bene, e
# il bordo di un edificio è più stretto di quanto la posizione sappia dire.
AREA_MIN_REACH_M = 150.0
# Sopra questa non è un posto dove «arrivi»: è una regione.
AREA_MAX_REACH_M = 30_000.0
# Un posto col nome e un indirizzo (per il telefono un «posto», non una zona) a volte è
# un recinto intero: un aeroporto, uno stadio, un campus. Per lui il contorno vale solo se
# è di una di queste specie e arriva almeno a tanto: così un museo dentro un parco non
# diventa il parco, e un edificio resta il suo cerchio.
GROUNDS = frozenset({
    ("aeroway", "aerodrome"), ("tourism", "zoo"), ("tourism", "theme_park"),
    ("leisure", "stadium"), ("leisure", "sports_centre"), ("leisure", "golf_course"),
    ("leisure", "water_park"), ("leisure", "resort"), ("amenity", "university"),
    ("amenity", "college"), ("amenity", "hospital"), ("amenity", "monastery"),
    ("amenity", "exhibition_centre"), ("landuse", "cemetery"), ("landuse", "winter_sports"),
    ("shop", "mall"), ("historic", "archaeological_site"), ("historic", "castle"),
    ("historic", "monastery"), ("historic", "fort"),
})
GROUNDS_MIN_REACH_M = 300.0
# Un parco che il telefono dà con un indirizzo (un «posto», non una zona): il suo contorno
# vale solo se il nome è proprio il suo — tutte le parole che contano, non una in comune.
PARKS = frozenset({
    ("leisure", "park"), ("leisure", "garden"), ("leisure", "nature_reserve"),
    ("boundary", "national_park"), ("boundary", "protected_area"),
})
# Parole che dicono che specie di posto è, non quale: non contano per riconoscerlo, e
# cambiano da una lingua all'altra («parco», «park», «парк»).
KIND_WORDS = frozenset({
    "parco", "park", "parc", "parque", "giardino", "giardini", "garden", "gardens", "jardin",
    "garten", "piazza", "piazzale", "square", "plaza", "platz", "ploshtad", "viale", "corso",
    "strada", "street", "road", "avenue", "avenida", "boulevard", "bulevard", "ulitsa", "ulica",
    "largo", "calle", "paseo", "strasse", "allee", "monte", "mount", "mountain", "lago", "lake",
    "quartiere", "district", "centro", "center", "centre", "saint", "santa", "santo", "sveti",
    "sveta", "airport", "aeroporto", "aeropuerto", "flughafen", "international",
})
# La linea di una via deve passare a meno di così dal punto del telefono.
STREET_NEAR_M = 60.0
STREET_MAX_REACH_M = 15_000.0
# In quanti punti della linea si chiede al telefono «che via è», e quanti devono dire il
# nome del posto. A un incrocio la mappa può dire la traversa: per questo non tutti.
_PROBES = (0.1, 0.3, 0.5, 0.7, 0.9)
_PROBES_NEEDED = 3

_last_request = 0.0
_gate: asyncio.Lock | None = None
_gate_loop: Any = None

StreetAt = Callable[[float, float], Awaitable[str | None]]


class UnavailableError(Exception):
    """Il servizio (o la mappa del telefono) non ha risposto: si riprova più tardi.

    Diverso da «nessuna forma» (``None``): quello è una risposta, e non si richiede.
    """


def _lock() -> asyncio.Lock:
    """Il cancello delle richieste, del loop che gira (un nuovo gateway è un nuovo loop)."""
    global _gate, _gate_loop
    loop = asyncio.get_running_loop()
    if _gate is None or _gate_loop is not loop:
        _gate, _gate_loop = asyncio.Lock(), loop
    return _gate


async def _get(client: httpx.AsyncClient, path: str, params: Mapping[str, Any]) -> Any:
    """Una richiesta a Nominatim, in fila con le altre. :class:`UnavailableError` se non risponde."""
    global _last_request
    async with _lock():
        wait = _MIN_GAP_S - (time.monotonic() - _last_request)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            response = await client.get(f"{NOMINATIM_URL}/{path}", params=dict(params),
                                        headers={"User-Agent": JENNY_USER_AGENT})
        except httpx.HTTPError as exc:
            raise UnavailableError(f"{path}: {exc}") from exc
        finally:
            _last_request = time.monotonic()
    if response.status_code != 200:
        raise UnavailableError(f"{path}: HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise UnavailableError(f"{path}: not JSON") from exc


def _box(lat: float, lng: float) -> str:
    return f"{lng - _BOX_DEG},{lat + _BOX_DEG},{lng + _BOX_DEG},{lat - _BOX_DEG}"


def _words(text: Any) -> set[str]:
    """Le parole di un nome che contano per riconoscerlo: senza accenti, senza le corte."""
    base = unicodedata.normalize("NFKD", str(text or ""))
    base = "".join(c for c in base if not unicodedata.combining(c)).casefold()
    return {w for w in re.findall(r"\w+", base, flags=re.UNICODE) if len(w) > 3}


def _names(row: Mapping[str, Any]) -> set[str]:
    """Tutte le parole dei nomi di un risultato, in ogni lingua in cui la mappa lo chiama."""
    out = _words(row.get("name"))
    details = row.get("namedetails")
    for value in details.values() if isinstance(details, Mapping) else []:
        out |= _words(value)
    return out


def core_words(text: Any, *, town: Any = None) -> set[str]:
    """Le parole che dicono *quale* posto è: senza quelle di specie (:data:`KIND_WORDS`) e
    senza quelle della città in cui lo si cerca."""
    return _words(text) - KIND_WORDS - _words(town)


def alike(a: str, b: str) -> bool:
    """Due parole sono la stessa scritta in due modi: «Nevsky» e «Nevski», «Aleksandr» e
    «Aleksandar». Da una mappa all'altra un nome proprio cambia di una lettera o due."""
    from difflib import SequenceMatcher

    return a == b or SequenceMatcher(None, a, b).ratio() >= 0.8


def names_meet(asked: Any, found: Any, *, town: Any = None) -> bool:
    """Il nome cercato e quello trovato hanno una parola propria in comune."""
    want, got = core_words(asked, town=town), core_words(found, town=town)
    return any(alike(a, b) for a in want for b in got)


def queries(names: Sequence[str]) -> list[str]:
    """Come cercare un posto per nome: com'è scritto, e senza le parole corte.

    «Aeroporto di Sofia» non lo trova, «aeroporto Sofia» sì (visto il 14/11/2026): le
    parole di categoria il servizio le capisce in molte lingue, la preposizione in mezzo
    no.
    """
    out: list[str] = []
    for name in names:
        text = " ".join(str(name or "").replace(",", " ").split())
        short = " ".join(w for w in text.split() if len(w) > 3)
        for query in (text, short):
            if query and query.casefold() not in {q.casefold() for q in out}:
                out.append(query)
    return out[:4]


async def area(names: Sequence[str], lat: float, lng: float, *, grounds: bool = False,
               client: httpx.AsyncClient | None = None) -> dict[str, Any] | None:
    """Il contorno del posto chiamato *names* (uno dei nomi) che sta nel punto, o ``None``.

    Vale un'area che contiene il punto del telefono (o gli passa a meno di
    :data:`AREA_NEAR_M`), che ha una parola del nome in una delle sue lingue, che non è
    un confine amministrativo e che è grande abbastanza da servire. Con *grounds* (un
    posto con un indirizzo) solo un recinto di :data:`GROUNDS`, o un parco (:data:`PARKS`)
    che si chiama proprio così — tutte le parole del nome, non una — e più grande: un
    museo dentro un parco non diventa il parco.
    """
    smallest = GROUNDS_MIN_REACH_M if grounds else AREA_MIN_REACH_M
    own = client is None
    http = client or httpx.AsyncClient(timeout=_TIMEOUT_S)
    try:
        for query in queries(names):
            rows = await _get(http, "search", {
                "q": query, "format": "jsonv2", "polygon_geojson": 1, "namedetails": 1,
                "limit": _LIMIT, "dedupe": 0, "bounded": 1, "viewbox": _box(lat, lng)})
            want = _words(query)
            best: tuple[tuple[int, int, float], dict[str, Any]] | None = None
            for row in rows if isinstance(rows, list) else []:
                if not isinstance(row, Mapping):
                    continue
                if row.get("category") == "boundary" and row.get("type") == "administrative":
                    continue
                species = (row.get("category"), row.get("type"))
                core = core_words(query)
                named = bool(core) and all(any(alike(w, n) for n in _names(row)) for w in core)
                if grounds and species not in GROUNDS and not (species in PARKS and named):
                    continue
                shape = geo_shape.from_geojson(row.get("geojson"))
                if shape is None or shape["kind"] != geo_shape.AREA:
                    continue
                shared = len(want & _names(row))
                if not shared:
                    continue
                out, _depth = geo_shape.away_m(shape, lat, lng)
                reach = geo_shape.reach_m(shape, lat, lng)
                if out > AREA_NEAR_M or not smallest <= reach <= AREA_MAX_REACH_M:
                    continue
                rank = (0 if out == 0 else 1, -shared, reach)
                if best is None or rank < best[0]:
                    best = (rank, shape)
            if best is not None:
                return geo_shape.simplify(best[1], tolerance_m=12.0)
    finally:
        if own:
            await http.aclose()
    return None


async def _road_name(http: httpx.AsyncClient, lat: float, lng: float) -> str:
    """Come OpenStreetMap chiama la via in quel punto, o ``""``."""
    for zoom in (17, 18):
        row = await _get(http, "reverse", {"lat": lat, "lon": lng, "format": "jsonv2",
                                           "zoom": zoom})
        if not isinstance(row, Mapping):
            continue
        address = row.get("address")
        road = address.get("road") if isinstance(address, Mapping) else None
        if not road and row.get("category") == "highway":
            road = row.get("name")
        if isinstance(road, str) and road.strip():
            return road.strip()
    return ""


async def street(street_name: str, lat: float, lng: float, *, street_at: StreetAt,
                 client: httpx.AsyncClient | None = None) -> dict[str, Any] | None:
    """La linea della via che passa dal punto, se il telefono conferma che è *street_name*.

    Il nome con cui OpenStreetMap chiama la via lo si legge nel punto; con quello si
    prendono tutti i suoi tratti lì attorno, e si tengono quelli attaccati al tratto che
    passa dal punto (un'altra via con lo stesso nome, più in là, è un'altra via). Poi il
    telefono dice «che via è» in :data:`_PROBES` punti della linea: se meno di
    :data:`_PROBES_NEEDED` dicono *street_name*, la linea non è del posto.
    """
    from jenny.cron.zones import same_street

    own = client is None
    http = client or httpx.AsyncClient(timeout=_TIMEOUT_S)
    try:
        road = await _road_name(http, lat, lng)
        if not road:
            return None
        rings: list[Any] = []
        seen: list[str] = []
        for _ in range(_STREET_PAGES):
            params = {"q": road, "format": "jsonv2", "polygon_geojson": 1, "limit": _LIMIT,
                      "dedupe": 0, "bounded": 1, "viewbox": _box(lat, lng)}
            if seen:
                params["exclude_place_ids"] = ",".join(seen)
            rows = await _get(http, "search", params)
            rows = [r for r in rows if isinstance(r, Mapping)] if isinstance(rows, list) else []
            for row in rows:
                if row.get("place_id") is not None:
                    seen.append(str(row["place_id"]))
                if row.get("name") != road or row.get("category") != "highway":
                    continue
                part = geo_shape.from_geojson(row.get("geojson"))
                if part is not None and part["kind"] == geo_shape.LINE:
                    rings.extend(part["rings"])
            if len(rows) < _LIMIT:
                break
    finally:
        if own:
            await http.aclose()
    whole = geo_shape.clean({"kind": geo_shape.LINE, "rings": rings})
    line = geo_shape.connected(whole, lat, lng) if whole is not None else None
    if line is None or geo_shape.edge_m(line, lat, lng) > STREET_NEAR_M:
        return None
    if geo_shape.reach_m(line, lat, lng) > STREET_MAX_REACH_M:
        return None
    said = silent = 0
    for plat, plng in geo_shape.along(line, _PROBES):
        try:
            here = await street_at(plat, plng)
        except Exception:  # noqa: BLE001 — una mappa che non risponde non conferma
            here = None
        silent += here is None
        said += bool(here) and same_street(here, street_name)
    if said < _PROBES_NEEDED and said + silent >= _PROBES_NEEDED:
        raise UnavailableError("the phone's map did not answer along the line")
    if said < _PROBES_NEEDED:
        logger.debug("Place shape: the line of {!r} is not {!r} for the phone ({} of {})",
                     road, street_name, said, len(_PROBES))
        return None
    return geo_shape.simplify(line, tolerance_m=5.0)


async def shape_of(place: Mapping[str, Any], names: Sequence[str], *,
                   street_at: StreetAt | None = None) -> dict[str, Any] | None:
    """La forma del posto *place* (``{lat, lng, kind, street, name}`` dal telefono), o ``None``.

    Una via senza numero: la sua linea. Una zona senza via (un parco, un quartiere): il
    suo contorno, cercato coi *names* (com'è scritto nel flusso, e come lo chiama il
    telefono). Un posto col nome e un indirizzo: il suo contorno solo se è un recinto
    grande (un aeroporto, uno stadio — :data:`GROUNDS`). Per tutto il resto — un
    indirizzo, un edificio, una città — niente: il cerchio va bene.

    ``None`` è una risposta («non ha una forma che serva»); se il servizio non risponde è
    :class:`UnavailableError`, e chi chiama riprova più tardi.
    """
    try:
        lat, lng = float(place["lat"]), float(place["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    kind = place.get("kind")
    if kind == "street" and place.get("street") and street_at is not None:
        return await street(str(place["street"]), lat, lng, street_at=street_at)
    if kind in ("area", "place"):
        return await area([*names, str(place.get("name") or "")], lat, lng,
                          grounds=kind == "place")
    return None
