"""La forma di un posto grande presa da OpenStreetMap (``jenny/runtime/place_shape.py``).

Il servizio qui è finto e risponde per richiesta; il telefono («che via è qui») pure. I
casi sono quelli di un viaggio vero: un parco, un aeroporto scritto in italiano, un viale
spezzato in decine di tratti, e una via con lo stesso nome in un altro quartiere.
"""

from __future__ import annotations

import httpx
import pytest

from jenny.runtime import place_shape
from jenny.utils import geo_shape

PARK_AT = (42.6796, 23.3442)
VITOSHA = 'bulevard "Vitosha"'
_D = 0.001


def _poly(lat: float, lng: float, side: float = 10 * _D) -> dict:
    ring = [[lng, lat], [lng, lat + side], [lng + side, lat + side], [lng + side, lat], [lng, lat]]
    return {"type": "Polygon", "coordinates": [ring]}


def _row(name: str, geojson: dict, *, category: str = "leisure", kind: str = "park",
         names: dict | None = None, place_id: int = 1) -> dict:
    return {"place_id": place_id, "name": name, "category": category, "type": kind,
            "geojson": geojson, "namedetails": names or {"name": name}}


class _Osm:
    """Nominatim finto: ``search`` risponde per testo cercato, ``reverse`` con una via."""

    def __init__(self) -> None:
        self.search: dict[str, list[dict]] = {}
        self.road = "бул. Витоша"
        self.asked: list[tuple[str, dict]] = []
        self.status = 200

    def client(self) -> httpx.AsyncClient:
        def handle(request: httpx.Request) -> httpx.Response:
            params = dict(request.url.params)
            path = request.url.path.rsplit("/", 1)[-1]
            self.asked.append((path, params))
            assert request.url.host == "nominatim.openstreetmap.org"
            assert request.headers["User-Agent"].startswith("Jenny/")
            if self.status != 200:
                return httpx.Response(self.status)
            if path == "reverse":
                return httpx.Response(200, json={"category": "highway", "name": self.road,
                                                 "address": {"road": self.road}})
            rows = self.search.get(params["q"], [])
            skip = set((params.get("exclude_place_ids") or "").split(","))
            return httpx.Response(200, json=[r for r in rows if str(r["place_id"]) not in skip][:40])

        return httpx.AsyncClient(transport=httpx.MockTransport(handle))


@pytest.fixture
def osm(monkeypatch) -> _Osm:
    monkeypatch.setattr(place_shape, "_MIN_GAP_S", 0.0)
    return _Osm()


async def test_a_park_is_the_area_that_holds_the_point_the_phone_gave(osm) -> None:
    osm.search["Borisova Gradina"] = [
        _row("Парк Борисова градина", _poly(42.675, 23.335, 20 * _D),
             names={"name": "Парк Борисова градина", "name:en": "Park Borisova Gradina"})]
    shape = await place_shape.area(["Borisova Gradina"], *PARK_AT, client=osm.client())
    assert shape is not None and shape["kind"] == "area"
    assert geo_shape.inside(shape, 42.690, 23.350), "in fondo al parco, a un chilometro dal punto"
    path, params = osm.asked[0]
    assert (path, params["bounded"]) == ("search", "1")
    # Si cerca solo attorno al punto del telefono.
    west, north, east, south = (float(x) for x in params["viewbox"].split(","))
    assert west < PARK_AT[1] < east and south < PARK_AT[0] < north


async def test_the_preposition_in_the_middle_is_dropped_on_the_second_try(osm) -> None:
    """«Aeroporto di Sofia» il servizio non lo trova; «Aeroporto Sofia» sì."""
    osm.search["Aeroporto Sofia"] = [
        _row("Летище „Васил Левски“ - София", _poly(42.68, 23.39, 30 * _D), category="aeroway",
             kind="aerodrome", names={"name:en": "Vasil Levski Sofia Airport"})]
    shape = await place_shape.area(["Aeroporto di Sofia"], 42.6933, 23.4079, client=osm.client())
    assert shape is not None
    assert [p["q"] for _path, p in osm.asked] == ["Aeroporto di Sofia", "Aeroporto Sofia"]


@pytest.mark.parametrize(("row", "why"), [
    (_row("Borisova Gradina", _poly(42.80, 23.50)), "non passa dal punto del telefono"),
    (_row("Borisova Gradina", _poly(42.6795, 23.3441, 0.3 * _D)), "troppo piccola per servire"),
    (_row("Sofia", _poly(42.60, 23.25, 200 * _D), category="boundary", kind="administrative",
          names={"name": "Borisova Gradina"}), "un confine amministrativo"),
    (_row("Парк Заимов", _poly(42.675, 23.335, 20 * _D)), "nessuna parola del nome"),
    (_row("Borisova Gradina", {"type": "Point", "coordinates": [23.3442, 42.6796]}), "un punto"),
])
async def test_an_area_that_is_not_the_place_is_not_taken(osm, row, why) -> None:
    osm.search["Borisova Gradina"] = [row]
    assert await place_shape.area(["Borisova Gradina"], *PARK_AT, client=osm.client()) is None, why


async def test_a_named_place_gets_an_outline_only_if_it_is_big_grounds(osm) -> None:
    """Un aeroporto è il suo recinto; un museo dentro un parco non diventa il parco."""
    airport = _row("Летище София", _poly(42.68, 23.39, 30 * _D), category="aeroway",
                   kind="aerodrome", names={"name:en": "Sofia Airport"})
    osm.search["Sofia Airport"] = [airport]
    place = {"lat": 42.6933, "lng": 23.4079, "kind": "place", "name": "Sofia Airport"}
    assert (await place_shape.area(["Sofia Airport"], 42.6933, 23.4079, grounds=True,
                                   client=osm.client()))["kind"] == "area"
    park = _row("Парк Борисова градина", _poly(42.675, 23.335, 20 * _D),
                names={"name:en": "Borisova Gradina"})
    osm.search["Museo Borisova Gradina"] = [park]
    assert await place_shape.area(["Museo Borisova Gradina"], *PARK_AT, grounds=True,
                                  client=osm.client()) is None
    # Un parco che il telefono dà con un indirizzo: vale se il nome è proprio il suo.
    osm.search["Parco Borisova Gradina"] = [park]
    assert await place_shape.area(["Parco Borisova Gradina"], *PARK_AT, grounds=True,
                                  client=osm.client()) is not None
    # Un recinto piccolo (uno stadio di quartiere a 200 m) resta il suo cerchio.
    osm.search["Stadio"] = [_row("Stadio", _poly(42.6790, 23.3436, 1.5 * _D), kind="stadium")]
    assert await place_shape.area(["Stadio"], *PARK_AT, grounds=True, client=osm.client()) is None
    assert place["kind"] == "place"


async def test_of_two_areas_the_one_holding_the_point_wins(osm) -> None:
    near = _row("Borisova Gradina", _poly(42.6805, 23.340, 5 * _D), place_id=1)     # a 100 m
    holds = _row("Borisova Gradina", _poly(42.675, 23.335, 20 * _D), place_id=2)
    osm.search["Borisova Gradina"] = [near, holds]
    shape = await place_shape.area(["Borisova Gradina"], *PARK_AT, client=osm.client())
    assert geo_shape.inside(shape, *PARK_AT)


def _segments(n: int, *, start: float = 42.68, lng: float = 23.318, first_id: int = 1) -> list[dict]:
    """Un viale verso nord in *n* tratti da ~110 m, uno attaccato all'altro."""
    return [{"place_id": first_id + i, "name": "бул. Витоша", "category": "highway",
             "type": "pedestrian",
             "geojson": {"type": "LineString", "coordinates": [[lng, start + i * _D],
                                                               [lng, start + (i + 1) * _D]]}}
            for i in range(n)]


def _phone(answer):
    asked: list[tuple[float, float]] = []

    async def street_at(lat: float, lng: float):
        asked.append((lat, lng))
        return answer(lat, lng) if callable(answer) else answer

    street_at.asked = asked  # type: ignore[attr-defined]
    return street_at


async def test_a_street_is_all_its_pieces_when_the_phone_agrees(osm) -> None:
    """Sessanta tratti, più di quanti il servizio ne dà in una risposta: tutti."""
    osm.search["бул. Витоша"] = _segments(60)
    phone = _phone(VITOSHA)
    line = await place_shape.street(VITOSHA, 42.6852, 23.318, street_at=phone, client=osm.client())
    assert line is not None and line["kind"] == "line"
    assert geo_shape.length_m(line) == pytest.approx(60 * 110.5, rel=0.02)
    assert geo_shape.edge_m(line, 42.739, 23.3181) < 15, "sei chilometri più su, sul viale"
    assert len(phone.asked) == 5
    searches = [p for path, p in osm.asked if path == "search"]
    assert len(searches) == 2 and "exclude_place_ids" in searches[1]


async def test_a_line_the_phone_calls_something_else_is_not_the_street(osm) -> None:
    """Il punto era a un incrocio e OpenStreetMap ha dato la traversa: il telefono lo dice."""
    osm.search["бул. Витоша"] = _segments(20)
    phone = _phone('ulitsa "Solunska"')
    assert await place_shape.street(VITOSHA, 42.6852, 23.318, street_at=phone,
                                    client=osm.client()) is None


async def test_a_crossing_or_two_along_the_line_do_not_spoil_it(osm) -> None:
    osm.search["бул. Витоша"] = _segments(20)
    answers = iter([VITOSHA, 'ulitsa "Solunska"', VITOSHA, "", 'Bulevard „Vitosha“'])
    phone = _phone(lambda _lat, _lng: next(answers))
    assert await place_shape.street(VITOSHA, 42.6852, 23.318, street_at=phone,
                                    client=osm.client()) is not None


async def test_a_namesake_elsewhere_in_town_is_left_out(osm) -> None:
    osm.search["бул. Витоша"] = _segments(20) + _segments(10, start=42.75, lng=23.40, first_id=100)
    line = await place_shape.street(VITOSHA, 42.6852, 23.318, street_at=_phone(VITOSHA),
                                    client=osm.client())
    assert geo_shape.length_m(line) == pytest.approx(20 * 110.5, rel=0.02)
    assert geo_shape.edge_m(line, 42.755, 23.40) > 5_000


async def test_a_line_that_does_not_pass_by_the_point_is_not_taken(osm) -> None:
    osm.search["бул. Витоша"] = _segments(20, lng=23.33)        # a un chilometro dal punto
    assert await place_shape.street(VITOSHA, 42.6852, 23.318, street_at=_phone(VITOSHA),
                                    client=osm.client()) is None


async def test_a_service_that_does_not_answer_is_not_no_shape(osm) -> None:
    osm.status = 503
    with pytest.raises(place_shape.UnavailableError):
        await place_shape.area(["Borisova Gradina"], *PARK_AT, client=osm.client())
    with pytest.raises(place_shape.UnavailableError):
        await place_shape.street(VITOSHA, 42.6852, 23.318, street_at=_phone(VITOSHA),
                                 client=osm.client())


async def test_a_phone_map_that_does_not_answer_is_tried_again_later(osm) -> None:
    osm.search["бул. Витоша"] = _segments(20)
    with pytest.raises(place_shape.UnavailableError):
        await place_shape.street(VITOSHA, 42.6852, 23.318, street_at=_phone(None),
                                 client=osm.client())


async def test_only_big_places_get_a_shape(osm, monkeypatch) -> None:
    async def boom(*_a, **_k):
        raise AssertionError("un indirizzo non chiede una forma")

    monkeypatch.setattr(place_shape, "area", boom)
    monkeypatch.setattr(place_shape, "street", boom)
    for kind in ("address", "city", ""):
        assert await place_shape.shape_of({"lat": 1.0, "lng": 2.0, "kind": kind}, ["x"]) is None
    # Una via di cui il telefono non dice il nome non ha modo di essere confermata.
    assert await place_shape.shape_of({"lat": 1.0, "lng": 2.0, "kind": "street"}, ["x"],
                                      street_at=_phone(VITOSHA)) is None


def test_the_queries_for_a_name() -> None:
    assert place_shape.queries(["Aeroporto di Sofia", "Sofia International Airport"]) == [
        "Aeroporto di Sofia", "Aeroporto Sofia", "Sofia International Airport"]
    assert place_shape.queries(["Parco", "parco", ""]) == ["Parco"]


def test_names_meet_on_a_proper_word_however_it_is_spelled() -> None:
    assert place_shape.names_meet("Alexander Nevsky Cathedral", 'ploshtad "Sveti Aleksandar Nevski"')
    assert place_shape.names_meet("Via Vitosha", 'bulevard "Vitosha"')
    assert not place_shape.names_meet("National Palace of Culture", 'bulevard "Bulgaria"')
    assert not place_shape.names_meet("Parco Centrale", "Park Avenue"), "solo parole di specie"
    assert not place_shape.names_meet("Chiesa di Sofia", 'ulitsa "Sofia"', town="Sofia")
