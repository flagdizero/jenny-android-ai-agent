"""Dove sta un luogo scritto in un campo del flusso (``jenny.places.find``).

Il geocoder qui è finto: risponde per testo cercato, come quello del telefono. I casi
sono quelli visti in un viaggio vero: un indirizzo detto senza città sta in un altro
continente, e una zona armata lì non scatta mai.
"""

from __future__ import annotations

import pytest

from jenny.places import find as places
from jenny.runtime import location

LISBON = (38.7223, -9.1393)
WORLD = {
    "Lisbona": [("Lisbon", "Lisbon", *LISBON, "city")],
    "Rua Augusta 100": [("", "Rua Augusta 100, 01304-000 São Paulo", -23.5502, -46.6472, "address")],
    "Rua Augusta 100, Lisbona": [("", "Rua Augusta 100, 1100-548 Lisboa", 38.7101, -9.1374,
                                  "address")],
    "Belém": [("Belém", "Belém", -1.4563, -48.5013, "city")],
    "Sintra": [("Sintra", "Sintra", 38.8029, -9.3817, "city")],
    # La mappa non trova il monte «a Lisbona» e risponde con Lisbona; da solo lo trova.
    "Monte da Lua, Sintra, Lisbona": [("Lisbon", "Lisbon", *LISBON, "city")],
    "Monte da Lua, Sintra": [("Monte da Lua", "Sintra", 38.7876, -9.3906, "area")],
    "Bar da Gina, Lisbona": [("Lisbon", "Lisbon", *LISBON, "city")],
    # Un nome che contiene quello della città senza dirla: da solo è un omonimo lontano.
    "Igreja de Lisbona Antiga": [("", "Rua 1, Luanda", -8.8147, 13.2302, "address")],
    "Igreja de Lisbona Antiga, Lisbona": [("", "Largo 2, 1100 Lisboa", 38.7120, -9.1300, "address")],
    "Lisbona, Lisbona": [("Lisbon", "Lisbon", *LISBON, "city")],
    "Sintra, Lisbona": [("Sintra", "Sintra", 38.8029, -9.3817, "city")],
}


@pytest.fixture
def geocoder(monkeypatch):
    asked: list[tuple[str, bool]] = []

    async def find_places(query, near=None):
        asked.append((query, near is not None))
        return [location.PlaceMatch(name, address, lat, lng, kind)
                for name, address, lat, lng, kind in WORLD.get(query, [])]

    monkeypatch.setattr(location, "find_places", find_places)
    monkeypatch.setattr(location, "geocoder_available", lambda: True)
    return asked


async def test_an_address_without_its_city_is_looked_up_in_the_city_next_to_it(geocoder) -> None:
    found = await places.locate("Rua Augusta 100", "Lisbona")
    assert found == {"lat": 38.7101, "lng": -9.1374, "name": "",
                     "address": "Rua Augusta 100, 1100-548 Lisboa", "kind": "address",
                     "country": "", "tz": "Europe/Lisbon"}
    # Da solo, lo stesso indirizzo è in Brasile: è quel che succedeva prima.
    alone = await places.locate("Rua Augusta 100")
    assert alone is not None and alone["address"].endswith("São Paulo")


async def test_a_namesake_far_from_there_is_not_the_place(geocoder) -> None:
    """«Belém, Lisbona» non dà niente e «Belém» da solo è in Brasile: meglio «non trovato»."""
    assert await places.locate("Belém", "Lisbona") is None
    assert ("Belém", True) in geocoder      # il nome da solo si cerca attorno a quel posto


async def test_a_place_found_alone_but_close_is_kept(geocoder) -> None:
    found = await places.locate("Sintra", "Lisbona")
    # Un altro paese, a 23 km: resta una città, col cerchio che contiene i palazzi.
    assert found is not None and (found["name"], found["kind"]) == ("Sintra", "city")
    alone = await places.locate("Sintra")
    assert alone is not None and alone["kind"] == "city"


async def test_a_town_inside_the_city_it_was_looked_up_in_is_a_quarter(geocoder,
                                                                        monkeypatch) -> None:
    """Belém, che la mappa dà per una città, a 6 km da Lisbona: un quartiere, non otto km
    che da un albergo in centro lo darebbero per già raggiunto."""
    world = {**WORLD, "Belém, Lisbona": [("Belém", "Belém, Lisboa", 38.6975, -9.2066,
                                              "city")]}

    async def find_places(query, near=None):
        return [location.PlaceMatch(name, address, lat, lng, kind)
                for name, address, lat, lng, kind in world.get(query, [])]

    monkeypatch.setattr(location, "find_places", find_places)
    found = await places.locate("Belém", "Lisbona")
    assert found is not None and found["kind"] == "area"


async def test_a_name_that_already_says_where_is_looked_up_once(geocoder) -> None:
    await places.locate("Rua Augusta 100, Lisbona", "Lisbona")
    assert geocoder == [("Rua Augusta 100, Lisbona", False)]


async def test_a_name_that_says_where_and_comes_back_as_the_city_is_not_found(geocoder) -> None:
    """«Bar da Gina, Lisbona» scritto così nella giornata di Lisbona: la mappa risponde
    con Lisbona, e la città intera non è il bar."""
    assert await places.locate("Bar da Gina, Lisbona", "Lisbona") is None
    # Un altro paese detto con la città vicina resta trovato, e resta un paese.
    found = await places.locate("Sintra, Lisbona", "Lisbona")
    assert found is not None and found["kind"] == "city"


async def test_a_name_that_only_contains_the_city_is_still_looked_up_there(geocoder) -> None:
    """«Chiesa di Santa Sofia» a Sofia contiene «Sofia», ma da sola è a Istanbul."""
    found = await places.locate("Igreja de Lisbona Antiga", "Lisbona")
    assert found is not None and found["address"] == "Largo 2, 1100 Lisboa"
    assert ("Igreja de Lisbona Antiga, Lisbona", True) in geocoder


async def test_without_a_geocoder_nothing_is_found(monkeypatch) -> None:
    monkeypatch.setattr(location, "geocoder_available", lambda: False)
    assert await places.locate("Lisbona") is None


async def test_a_place_found_carries_the_clock_of_its_country(monkeypatch) -> None:
    """Il fuso è quello della città più vicina tra quelle del paese: Vigo sta più vicina
    a Lisbona che a Madrid, e senza il paese prenderebbe l'ora del Portogallo."""
    async def find_places(query, near=None):
        return [location.PlaceMatch("Vigo", "Vigo", 42.2406, -8.7207, "city", country="ES")]

    monkeypatch.setattr(location, "find_places", find_places)
    monkeypatch.setattr(location, "geocoder_available", lambda: True)
    found = await places.locate("Vigo")
    assert found is not None and (found["country"], found["tz"]) == ("ES", "Europe/Madrid")
    assert places.clock_of(42.2406, -8.7207) == "Europe/Lisbon"
    assert places.clock_of("x", None) == ""


async def test_the_place_next_to_it_given_back_is_not_the_place(geocoder) -> None:
    """Un posto di un'altra città nella giornata di questa: «Monte Vitosha, Sofia» cercato
    a Bankya tornava «Bankya», e la zona del monte si armava alle terme."""
    found = await places.locate("Monte da Lua, Sintra", "Lisbona")
    assert found is not None and (found["name"], found["lat"]) == ("Monte da Lua", 38.7876)
    assert geocoder == [("Lisbona", False), ("Monte da Lua, Sintra, Lisbona", True),
                        ("Monte da Lua, Sintra", True)]
    # Un posto che la mappa non conosce resta non trovato, invece che al centro della città.
    assert await places.locate("Bar da Gina", "Lisbona") is None


async def test_the_place_next_to_it_can_be_the_place_itself(geocoder) -> None:
    """Se il nome da solo è quel paese, il posto è quello: non è una risposta di ripiego."""
    found = await places.locate("Lisbona", "Lisbona, Portogallo")
    assert found is not None and found["name"] == "Lisbon"


class _Match:
    def __init__(self, name, address, kind, street=""):
        self.name, self.address, self.kind, self.street = name, address, kind, street
        self.latitude, self.longitude, self.country = 42.69, 23.32, "BG"


def test_a_place_is_its_street_only_when_the_names_agree() -> None:
    """La mappa dà una via senza numero per il viale e per un palazzo che ci sta sopra."""
    boulevard = places._record(_Match("", 'bulevard "Vitosha", Sofia', "street",
                                      'bulevard "Vitosha"'),
                               asked="Vitosha Boulevard, Sofia", near="Sofia")
    assert (boulevard["kind"], boulevard["street"]) == ("street", 'bulevard "Vitosha"')
    palace = places._record(_Match("", 'bulevard "Bulgaria", 1463 Sofia', "street",
                                   'bulevard "Bulgaria"'),
                            asked="National Palace of Culture, Sofia", near="Sofia")
    assert palace["kind"] == "place" and "street" not in palace
    # Un nome proprio scritto in due modi è lo stesso; la città in comune non conta.
    assert places.street_for("Alexander Nevsky Cathedral, Sofia",
                             'ploshtad "Sveti Aleksandar Nevski"', "Sofia")
    assert places.street_for("Piazza Santa Sofia", 'ulitsa "Sofia"', "Sofia") == ""
    assert places.street_for("Mercato", "", "Sofia") == ""
    # Un indirizzo col numero resta un indirizzo, con la sua via.
    home = places._record(_Match("", "ulitsa Aldomirovska 108", "address", "ulitsa Aldomirovska"),
                          asked="easyHotel", near="Sofia")
    assert (home["kind"], home["street"]) == ("address", "ulitsa Aldomirovska")
