"""Le regole delle zone (``jenny/cron/zones.py``): dentro, fuori, fra quanto guardare."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from jenny.cron import zones
from jenny.cron.zones import Zone

# Un grado di latitudine è ~111,2 km: 0,001° ≈ 111 m.
_M_PER_DEG = 111_195.0
_LAT, _LNG = 45.0, 9.0


@dataclass(frozen=True)
class _Fix:
    latitude: float
    longitude: float
    accuracy_m: float | None
    time_ms: int = 0


def _at(metres_north: float, accuracy: float | None = 10.0, time_ms: int = 0) -> _Fix:
    return _Fix(_LAT + metres_north / _M_PER_DEG, _LNG, accuracy, time_ms)


def _zone(inside: bool | None = False, radius: float = 200, every: bool = False) -> Zone:
    return Zone("z1", _LAT, _LNG, radius, inside, every)


def test_far_away_is_outside() -> None:
    assert zones.judge(_zone(), _at(5_000)) == "outside"


def test_arriving_from_outside_fires() -> None:
    assert zones.judge(_zone(inside=False), _at(50)) == "enter"


def test_already_inside_when_armed_does_not_fire() -> None:
    # «Quando arrivo al supermercato», detto al supermercato: non suona subito.
    assert zones.judge(_zone(inside=None), _at(50)) == "inside"


def test_staying_inside_does_not_fire_again() -> None:
    assert zones.judge(_zone(inside=True), _at(50)) == "inside"


def test_a_fix_too_vague_for_the_radius_is_unsure() -> None:
    # Al centro, ma con 800 m di incertezza su un raggio di 200: non si sa.
    assert zones.judge(_zone(), _at(0, accuracy=800)) == "unsure"


def test_just_past_the_edge_is_not_yet_out() -> None:
    # Il bordo balla: per uscire serve il raggio più il margine.
    assert zones.judge(_zone(inside=True), _at(200 + 50, accuracy=10)) == "unsure"
    assert zones.judge(_zone(inside=True), _at(200 + zones.EXIT_MARGIN_M + 50)) == "outside"


def test_unknown_accuracy_counts_as_vague() -> None:
    assert zones.judge(_zone(), _at(0, accuracy=None)) == "unsure"


def test_network_fix_touching_the_zone_asks_for_gps() -> None:
    assert zones.needs_precise([_zone()], _at(400, accuracy=300))


def test_network_fix_far_away_is_enough() -> None:
    assert not zones.needs_precise([_zone()], _at(5_000, accuracy=300))


def test_precise_fix_inside_needs_nothing_more() -> None:
    assert not zones.needs_precise([_zone()], _at(10, accuracy=20))


def test_zones_already_inside_do_not_ask_for_gps() -> None:
    assert not zones.needs_precise([_zone(inside=True)], _at(0, accuracy=800))


@pytest.mark.parametrize(
    ("metres", "expected"),
    [
        (100_000, zones.MAX_CHECK_S),     # lontanissimo: il tetto
        (1_000, zones.MIN_CHECK_S),       # vicino: il pavimento
        (40_000, (40_000 - 200 - 10) / zones.SPEED_MPS),
    ],
)
def test_the_next_check_follows_the_distance(metres: float, expected: float) -> None:
    assert zones.next_check_s([_zone()], _at(metres)) == pytest.approx(expected)


def test_inside_waits_for_the_exit_calmly() -> None:
    assert zones.next_check_s([_zone(inside=True, every=True)], _at(0)) == zones.INSIDE_CHECK_S


def test_the_nearest_zone_wins() -> None:
    far = Zone("far", _LAT + 1, _LNG, 200, False, False)
    near = _zone()
    assert zones.next_check_s([far, near], _at(1_000)) == zones.MIN_CHECK_S


def test_failed_reads_back_off_up_to_the_cap() -> None:
    waits = [zones.next_check_s([_zone()], None, failures=n) for n in range(1, 8)]
    assert waits[:3] == [120, 240, 480]
    assert waits[-1] == zones.MAX_CHECK_S


def test_an_old_fix_is_not_a_reading() -> None:
    fix = _at(0, time_ms=1_000_000)
    assert zones.is_fresh(fix, 1_000_000 + zones.MAX_FIX_AGE_S * 1000)
    assert not zones.is_fresh(fix, 1_000_000 + zones.MAX_FIX_AGE_S * 1000 + 1)


def test_two_close_fixes_mean_the_phone_is_still() -> None:
    assert zones.is_still(_at(0), _at(20))
    assert not zones.is_still(_at(0), _at(500))
    assert not zones.is_still(None, _at(0))


def test_fix_record_is_plain_data() -> None:
    record = zones.fix_record(_at(0, accuracy=12.345, time_ms=7))
    assert record == {"lat": 45.0, "lng": 9.0, "accuracy": 12.3, "timeMs": 7}


# ── una zona dal raggio stimato: un nucleo sicuro, e attorno una parte incerta ──


def _guess(inside: bool | None = None) -> Zone:
    return Zone("z1", _LAT, _LNG, 800, inside, False, core_m=400)


def test_a_guessed_zone_born_with_you_in_its_uncertain_part_narrows() -> None:
    # L'albergo a 600 m da un quartiere: non si è «già lì», si è vicini.
    assert zones.judge(_guess(), _at(600)) == "narrow"


def test_a_guessed_zone_born_with_you_in_its_core_is_just_inside() -> None:
    assert zones.judge(_guess(), _at(100)) == "inside"


def test_a_guessed_zone_seen_from_outside_keeps_its_wide_radius() -> None:
    assert zones.judge(_guess(), _at(2_000)) == "outside"
    # Poi si arriva nella parte larga: è un arrivo, non c'è più niente da stringere.
    assert zones.judge(_guess(inside=False), _at(600)) == "enter"


def test_between_core_and_edge_a_vague_fix_decides_nothing() -> None:
    # A 450 m con 100 m di incertezza: nel nucleo o fuori? Si chiede il GPS.
    fix = _at(450, accuracy=100)
    assert zones.judge(_guess(), fix) == "unsure"
    assert zones.needs_precise([_guess()], fix) is True
    assert zones.needs_precise([_guess()], _at(600)) is False


def test_a_zone_without_a_core_is_as_before() -> None:
    assert zones.judge(_zone(inside=None, radius=800), _at(600)) == "inside"


# ── un posto grande: un contorno, una linea, il nome di una via ─────────────

_D = 0.001  # ~111 m di latitudine


def _fix(north_m: float, east_m: float = 0.0, accuracy: float | None = 10.0) -> _Fix:
    import math

    return _Fix(_LAT + north_m / _M_PER_DEG,
                _LNG + east_m / (_M_PER_DEG * math.cos(math.radians(_LAT))), accuracy)


def _park(inside: bool | None = False) -> Zone:
    """Un parco quadrato di ~1,1 km, col suo punto sulla mappa all'angolo sud-ovest."""
    ring = [[_LAT, _LNG], [_LAT + 10 * _D, _LNG], [_LAT + 10 * _D, _LNG + 10 * _D],
            [_LAT, _LNG + 10 * _D], [_LAT, _LNG]]
    return Zone("park", _LAT, _LNG, 1600, inside, False, shape={"kind": "area", "rings": [ring]})


def _boulevard(inside: bool | None = False, line: bool = True) -> Zone:
    """Un viale verso nord lungo ~2,2 km; il suo punto sulla mappa è al capo sud."""
    shape = {"kind": "line", "rings": [[[_LAT, _LNG], [_LAT + 20 * _D, _LNG]]]} if line else None
    return Zone("blvd", _LAT, _LNG, 2400 if line else 3000, inside, False,
                street='bulevard "Vitosha"', shape=shape)


def test_inside_the_outline_is_there_however_far_from_its_point() -> None:
    # In fondo al parco, a 1,3 km dal punto che la mappa gli dà: col cerchio non si vedeva.
    assert zones.judge(_park(), _fix(900, 700)) == "enter"
    assert zones.judge(_park(inside=None), _fix(900, 700)) == "inside"


def test_next_to_the_outline_is_not_inside_it() -> None:
    # A 300 m dal bordo, e a meno di 400 m dal punto del parco: fuori.
    assert zones.judge(_park(), _fix(-300, 100)) == "outside"


def test_deep_inside_a_vague_fix_is_still_inside() -> None:
    # 300 m di incertezza, a 400 m da ogni bordo: è dentro di sicuro.
    assert zones.judge(_park(), _fix(500, 400, accuracy=300)) == "enter"
    # La stessa incertezza a 50 m dal bordo: non si sa.
    assert zones.judge(_park(), _fix(50, 400, accuracy=300)) == "unsure"
    assert zones.needs_precise([_park()], _fix(50, 400, accuracy=300))


def test_just_outside_the_gate_of_a_park_counts() -> None:
    assert zones.judge(_park(), _fix(-20, 400, accuracy=15)) == "enter"


def test_on_the_line_of_a_street_is_on_the_street_without_asking() -> None:
    walker = _fix(1800, 10)           # a 1,8 km dal punto del viale, sul marciapiede
    assert not zones.wants_street(_boulevard(), walker)
    assert zones.judge(_boulevard(), walker) == "enter"


def test_near_the_line_the_name_decides() -> None:
    beside = _fix(1000, 70)           # 70 m di lato: un marciapiede largo, o la via accanto
    assert zones.wants_street(_boulevard(), beside)
    assert zones.judge(_boulevard(), beside, 'Bulevard „Vitosha“') == "enter"
    assert zones.judge(_boulevard(), beside, 'ulitsa "Neofit Rilski"') == "outside"
    assert zones.judge(_boulevard(), beside, None) == "unsure", "la mappa non ha risposto"
    assert zones.judge(_boulevard(), beside, "") == "outside", "lì la mappa non dà una via"


def test_far_from_the_line_nobody_asks() -> None:
    hotel = _fix(1000, 1500)
    assert not zones.wants_street(_boulevard(), hotel)
    assert zones.judge(_boulevard(), hotel, 'bulevard "Vitosha"') == "outside"


def test_a_street_without_its_line_is_known_by_its_name_alone() -> None:
    zone = _boulevard(line=False)
    along = _fix(2100, 5)             # a 2,1 km dal punto, sul viale
    assert zones.wants_street(zone, along)
    assert zones.judge(zone, along, 'bulevard "Vitosha"') == "enter"
    assert zones.judge(zone, along, 'ulitsa "Dimitar Manov"') == "outside"
    assert zones.judge(zone, along, None) == "unsure"
    # Fuori dal cerchio dove vale chiederlo non si chiede.
    assert not zones.wants_street(zone, _fix(6000))
    assert zones.judge(zone, _fix(6000), 'bulevard "Vitosha"') == "outside"


def test_a_street_zone_armed_while_on_it_does_not_fire() -> None:
    assert zones.judge(_boulevard(inside=None), _fix(500, 5)) == "inside"


def test_a_vague_fix_cannot_name_a_street() -> None:
    zone = _boulevard(line=False)
    vague = _fix(500, 5, accuracy=400)
    assert not zones.wants_street(zone, vague)
    assert zones.judge(zone, vague, 'bulevard "Vitosha"') == "unsure"
    assert zones.needs_precise([zone], vague), "vicino al punto: si accende il GPS"
    assert not zones.needs_precise([zone], _fix(2500, 5, accuracy=400)), "più in là no"


def test_near_the_line_a_coarse_fix_asks_the_gps() -> None:
    assert zones.needs_precise([_boulevard()], _fix(1000, 60, accuracy=80))
    assert not zones.needs_precise([_boulevard()], _fix(1000, 60, accuracy=20))
    assert not zones.needs_precise([_boulevard()], _fix(1000, 1500, accuracy=80))


def test_the_cadence_follows_the_shape_not_the_point() -> None:
    # A 3 km dal punto del parco ma a 10 km/h dal suo bordo più vicino? No: conta il bordo.
    north = _fix(1100 + 6000, 500)     # 6 km oltre il bordo nord
    assert zones.next_check_s([_park()], north) == pytest.approx((6000 - 30 - 10) / zones.SPEED_MPS,
                                                                 abs=2)
    # Lungo il viale, a 1 km di lato: conta la linea, non il capo sud.
    side = _fix(2000, 1500)
    assert zones.next_check_s([_boulevard()], side) == zones.MIN_CHECK_S


def test_street_names_from_the_same_map_compare_as_written() -> None:
    assert zones.same_street('bulevard "Vitosha"', "Bulevard  „Vitosha“")
    assert not zones.same_street('bulevard "Vitosha"', 'ulitsa "Vitosha"')
    assert not zones.same_street("", "")
    assert zones.same_street("улица „Буйновско ждрело“", "Улица Буйновско ждрело")


def _square(inside: bool | None = False) -> Zone:
    """Una piazza: per la mappa una via senza numero, riconosciuta dal nome, col suo punto."""
    return Zone("sq", _LAT, _LNG, 3000, inside, False, core_m=150,
                street='ploshtad "Nezavisimost"')


def test_next_to_the_point_of_a_square_is_there_whatever_street_the_map_names() -> None:
    """In mezzo alla piazza la mappa dice la via che la costeggia: a venti metri dal punto
    l'arrivo non scattava."""
    here = _fix(20, 5)
    assert not zones.wants_street(_square(), here), "accanto al punto non serve chiedere"
    assert zones.judge(_square(), here, 'bulevard "Knyaginya Maria Luiza"') == "enter"
    assert zones.judge(_square(), here, None) == "enter"
    # Più in là del nucleo torna a decidere il nome.
    away = _fix(400, 5)
    assert zones.judge(_square(), away, 'bulevard "Knyaginya Maria Luiza"') == "outside"
    assert zones.judge(_square(), away, 'ploshtad "Nezavisimost"') == "enter"
    # Una posizione vaga che tocca il nucleo accende il GPS.
    assert zones.needs_precise([_square()], _fix(100, 5, accuracy=160))
