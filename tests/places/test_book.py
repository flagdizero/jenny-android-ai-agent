"""Il registro dei posti e la misura delle zone (``jenny/places/book.py``, ``zone.py``).

Via, parco, mercato: tre posti grandi come li dà la mappa del telefono. Un punto solo non
basta a dire «sei lì» su un viale di due chilometri: qui si prova quando si chiedono la
via e la forma, quante volte, e cosa ne viene per la zona.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from jenny.places import book, zone

NOW = datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc)
VITOSHA = 'bulevard "Vitosha"'
LINE = {"kind": "line", "rings": [[[42.6859, 23.3179], [42.7039, 23.3179]]]}      # ~2 km
OUTLINE = {"kind": "area", "rings": [[[42.675, 23.335], [42.695, 23.335], [42.695, 23.355],
                                      [42.675, 23.355], [42.675, 23.335]]]}
BIG = {"Viale Vitosha": {"lat": 42.6859, "lng": 23.3179, "name": "", "address": VITOSHA,
                         "kind": "street", "street": VITOSHA, "tz": "Europe/Sofia"},
       "Parco": {"lat": 42.6796, "lng": 23.3442, "name": "Borisova Gradina",
                 "address": "Sofia", "kind": "area", "tz": "Europe/Sofia"},
       "Mercato": {"lat": 42.7000, "lng": 23.3218, "name": "Hali", "address": "bul. 25",
                   "kind": "place", "street": 'bulevard "Maria Luiza"', "tz": "Europe/Sofia"}}
SPOTS = [(name, "Sofia") for name in BIG]


async def _locate(name: str, near: str | None) -> dict | None:
    return dict(BIG[name]) if name in BIG else None


@pytest.fixture(autouse=True)
def _unbound():
    yield
    book.bind()


def _key(name: str) -> str:
    return f"{name.lower()} @ sofia"


def test_a_big_place_is_the_street_by_its_name_or_the_area_by_its_outline() -> None:
    street = dict(BIG["Viale Vitosha"])
    # Il nucleo di una via: accanto al suo punto si è lì, qualunque nome dica la mappa.
    assert zone.zone_extent(street) == (zone.STREET_GATE_M, 200.0, VITOSHA, None)
    radius, core, name, shape = zone.zone_extent({**street, "shape": LINE})
    assert (core, name, shape) == (200.0, VITOSHA, LINE)
    assert 2100 < radius < 2200, "il cerchio che contiene la linea, più dove vale chiedere il nome"
    radius, core, name, shape = zone.zone_extent({**BIG["Parco"], "shape": OUTLINE})
    assert (core, name, shape) == (None, None, OUTLINE) and 1800 < radius < 2000
    # Senza forma, e per tutto il resto, il cerchio a stima.
    assert zone.zone_extent(BIG["Parco"]) == (1000.0, 400.0, None, None)
    assert zone.zone_extent(BIG["Mercato"]) == (400.0, None, None, None)
    # Un posto col nome che è un recinto grande (un aeroporto) porta il suo contorno.
    assert zone.zone_extent({**BIG["Mercato"], "shape": OUTLINE})[2:] == (None, OUTLINE)
    assert zone.zone_extent({**BIG["Mercato"], "kind": "address", "shape": OUTLINE})[3] is None
    # Una via di cui la mappa non ha detto il nome resta una stima.
    assert zone.zone_extent({"lat": 1.0, "lng": 2.0, "kind": "street"}) \
        == (800.0, 200.0, None, None)
    assert zone.zone_extent({**street, "shape": None})[2:] == (VITOSHA, None)


async def test_the_shapes_are_asked_once() -> None:
    asked: list[tuple[str, list[str]]] = []

    async def shape(place, names):
        asked.append((place["kind"], names))
        return {"street": LINE, "area": OUTLINE}.get(place["kind"])     # il mercato: niente

    book.bind(locate=_locate, shape=shape)
    places: dict = {}
    assert book.pending(places, SPOTS, NOW)
    assert book.merge(places, await book.look(places, SPOTS, NOW))
    assert places[_key("Viale Vitosha")]["shape"] == LINE
    assert places[_key("Parco")]["shape"] == OUTLINE
    assert places[_key("Mercato")]["shape"] is None, "chiesta, e non c'è: resta un cerchio"
    assert sorted(asked) == [("area", ["Parco"]), ("place", ["Mercato"]),
                             ("street", ["Viale Vitosha"])]
    extents = {name: book.row(name, "Sofia", places[_key(name)])["extent"] for name in BIG}
    assert extents == {"Viale Vitosha": "outline", "Parco": "outline", "Mercato": ""}
    # Una volta sola: al giro dopo non c'è niente da chiedere.
    assert not book.pending(places, SPOTS, NOW)
    assert await book.look(places, SPOTS, NOW) == {} and len(asked) == 3


async def test_a_silent_service_is_asked_again_later_and_a_plain_no_is_not() -> None:
    calls: list[str] = []

    async def shape(place, names):
        calls.append(names[0])
        if names[0] == "Parco":
            raise RuntimeError("il servizio non risponde")
        return None

    book.bind(locate=_locate, shape=shape)
    places: dict = {}
    book.merge(places, await book.look(places, SPOTS, NOW))
    assert places[_key("Viale Vitosha")]["shape"] is None
    assert "shape" not in places[_key("Parco")] and places[_key("Parco")]["shape_at"]
    # Il viale resta riconosciuto dal nome, il parco dal suo cerchio a stima.
    assert zone.zone_extent(places[_key("Viale Vitosha")])[2:] == (VITOSHA, None)
    assert zone.zone_extent(places[_key("Parco")])[1] == 400.0
    assert not book.pending(places, SPOTS, NOW + timedelta(hours=1))
    later = NOW + book.RETRY + timedelta(minutes=1)
    assert book.pending(places, SPOTS, later)
    news = await book.look(places, SPOTS, later)
    assert list(news) == [_key("Parco")] and calls.count("Parco") == 2
    assert calls.count("Viale Vitosha") == 1 and calls.count("Mercato") == 1


async def test_a_street_found_without_its_name_gets_it_from_the_phone() -> None:
    async def old(name: str, near: str | None):
        place = dict(BIG[name])
        place.pop("street", None)
        return place

    async def street_of(place):
        return VITOSHA if place["kind"] == "street" else None

    book.bind(locate=old, street_of=street_of)
    places: dict = {}
    book.merge(places, await book.look(places, SPOTS[:1], NOW))
    assert places[_key("Viale Vitosha")]["street"] == VITOSHA
    # Trovata prima che la mappa ne dicesse il nome: il nome arriva al giro dopo, e
    # vale solo per il punto per cui è stato chiesto.
    places = {_key("Viale Vitosha"): {k: v for k, v in BIG["Viale Vitosha"].items()
                                      if k != "street"}}
    assert book.pending(places, SPOTS[:1], NOW)
    news = await book.look(places, SPOTS[:1], NOW)
    assert news == {_key("Viale Vitosha"): {"_for": [42.6859, 23.3179], "street": VITOSHA}}
    assert book.merge(places, news) and places[_key("Viale Vitosha")]["street"] == VITOSHA


async def test_a_place_on_a_street_is_not_that_street() -> None:
    """«Palazzo della Cultura» sta su un viale lungo cinque chilometri: non è il viale."""
    async def locate(name: str, near: str | None):
        return {"lat": 42.685, "lng": 23.319, "kind": "street", "tz": "Europe/Sofia"}

    async def street_of(place):
        return 'bulevard "Bulgaria"'

    book.bind(locate=locate, street_of=street_of)
    places: dict = {}
    book.merge(places, await book.look(places, [("Palazzo della Cultura", "Sofia")], NOW))
    hit = places["palazzo della cultura @ sofia"]
    assert (hit["kind"], hit["street"]) == ("place", "")
    assert zone.zone_extent(hit) == (400.0, None, None, None)
