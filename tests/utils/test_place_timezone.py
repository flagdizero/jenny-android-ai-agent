"""Il fuso di un posto dalle coordinate e dal paese (``jenny.utils.place_timezone``).

Non c'è una mappa dei confini: c'è la tabella del database dei fusi, con la città di ogni
fuso e i paesi che lo usano. Il posto prende il fuso della città più vicina tra quelle
del suo paese.
"""

from __future__ import annotations

from jenny.utils.place_timezone import parse_table, timezone_at

TABLE = """# commento
PT\t+3843-00908\tEurope/Lisbon\tPortugal (mainland)
PT\t+3744-02540\tAtlantic/Azores\tAzores
ES\t+4024-00341\tEurope/Madrid\tSpain (mainland)
ES,XX\t+2806-01524\tAtlantic/Canary\tCanary Islands
US\t+404251-0740023\tAmerica/New_York\tEastern (most areas)
riga rotta
ZZ\tboh\tNowhere/Else
"""


def test_the_table_is_read_with_minutes_and_with_seconds() -> None:
    rows = parse_table(TABLE)
    assert [r[3] for r in rows] == ["Europe/Lisbon", "Atlantic/Azores", "Europe/Madrid",
                                    "Atlantic/Canary", "America/New_York"]
    lisbon, ny = rows[0], rows[4]
    assert lisbon[0] == {"PT"} and round(lisbon[1], 2) == 38.72 and round(lisbon[2], 2) == -9.13
    assert round(ny[1], 3) == 40.714 and round(ny[2], 3) == -74.006
    assert rows[3][0] == {"ES", "XX"}


def test_the_country_decides_between_two_clocks_near_a_border() -> None:
    rows = parse_table(TABLE)
    vigo = (42.24, -8.72)       # Spagna, ma più vicina a Lisbona che a Madrid
    assert timezone_at(*vigo, "ES", rows=rows) == "Europe/Madrid"
    assert timezone_at(*vigo, "es", rows=rows) == "Europe/Madrid"
    assert timezone_at(*vigo, rows=rows) == "Europe/Lisbon"


def test_a_country_with_more_clocks_takes_the_nearest_of_its_own() -> None:
    rows = parse_table(TABLE)
    assert timezone_at(28.29, -16.63, "ES", rows=rows) == "Atlantic/Canary"     # Tenerife
    assert timezone_at(37.74, -25.67, "PT", rows=rows) == "Atlantic/Azores"


def test_an_unknown_country_falls_back_to_the_nearest_of_all_and_no_table_to_nothing() -> None:
    rows = parse_table(TABLE)
    assert timezone_at(38.7, -9.1, "QQ", rows=rows) == "Europe/Lisbon"
    assert timezone_at(38.7, -9.1, "PT", rows=[]) is None


def test_the_real_table_knows_the_usual_places() -> None:
    assert timezone_at(38.72, -9.14, "PT") == "Europe/Lisbon"
    assert timezone_at(41.9, 12.5, "IT") == "Europe/Rome"
    assert timezone_at(33.45, -112.07, "US") == "America/Phoenix"
    assert timezone_at(35.0, 135.77, "JP") == "Asia/Tokyo"
