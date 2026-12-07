"""La forma di un posto (``jenny/utils/geo_shape.py``): dentro un contorno, vicino a una linea."""

from __future__ import annotations

import pytest

from jenny.utils import geo_shape

# Un grado di latitudine è ~110,5 km: 0,001° ≈ 110 m.
_LAT, _LNG = 45.0, 9.0
_D = 0.001


def _square(side: float = 10 * _D, at: tuple[float, float] = (_LAT, _LNG)) -> list[list[float]]:
    lat, lng = at
    return [[lat, lng], [lat + side, lng], [lat + side, lng + side], [lat, lng + side], [lat, lng]]


def _park() -> dict:
    """Un parco quadrato di ~1,1 km di lato, con un lago in mezzo."""
    lake = _square(2 * _D, (_LAT + 4 * _D, _LNG + 4 * _D))
    return geo_shape.clean({"kind": "area", "rings": [_square(), lake]})


def _road() -> dict:
    """Un viale in due pezzi, verso nord, lungo ~2,2 km."""
    return geo_shape.clean({"kind": "line", "rings": [
        [[_LAT, _LNG], [_LAT + 10 * _D, _LNG]], [[_LAT + 10 * _D, _LNG], [_LAT + 20 * _D, _LNG]]]})


def test_inside_an_area_is_inside_and_its_hole_is_not() -> None:
    park = _park()
    assert geo_shape.inside(park, _LAT + _D, _LNG + _D)
    assert not geo_shape.inside(park, _LAT + 5 * _D, _LNG + 5 * _D), "nel lago non si è nel parco"
    assert not geo_shape.inside(park, _LAT - _D, _LNG + _D)


def test_away_says_how_far_outside_or_how_deep_inside() -> None:
    park = _park()
    out, depth = geo_shape.away_m(park, _LAT + 2 * _D, _LNG + 2 * _D)
    assert out == 0 and depth == pytest.approx(157, abs=3)      # 0,002° di longitudine a 45°
    out, depth = geo_shape.away_m(park, _LAT - 3 * _D, _LNG + 5 * _D)
    assert depth == 0 and out == pytest.approx(332, abs=3)


def test_a_line_has_no_inside_only_a_distance() -> None:
    road = _road()
    assert not geo_shape.inside(road, _LAT + 5 * _D, _LNG)
    out, depth = geo_shape.away_m(road, _LAT + 15 * _D, _LNG + _D)
    assert depth == 0 and out == pytest.approx(79, abs=2)
    assert geo_shape.length_m(road) == pytest.approx(2211, abs=5)


def test_geojson_is_read_with_its_axes_swapped() -> None:
    geo = {"type": "Polygon", "coordinates": [[[lng, lat] for lat, lng in _square()]]}
    assert geo_shape.from_geojson(geo) == geo_shape.clean({"kind": "area", "rings": [_square()]})
    line = geo_shape.from_geojson({"type": "LineString", "coordinates": [[9.0, 45.0], [9.0, 45.01]]})
    assert line == {"kind": "line", "rings": [[[45.0, 9.0], [45.01, 9.0]]]}
    assert geo_shape.from_geojson({"type": "Point", "coordinates": [9.0, 45.0]}) is None


@pytest.mark.parametrize("raw", [
    None, "area", {"kind": "circle", "rings": []}, {"kind": "area", "rings": []},
    {"kind": "area", "rings": [[[45.0, 9.0], [45.1, 9.0]]]},          # due punti non chiudono
    {"kind": "line", "rings": [[[450.0, 9.0], [45.1, 9.0]]]},         # fuori dalla Terra
    {"kind": "line", "rings": ["abc"]},
])
def test_what_is_not_a_shape_is_none(raw) -> None:
    assert geo_shape.clean(raw) is None


def test_an_open_ring_is_closed_when_read() -> None:
    open_ring = _square()[:-1]
    assert geo_shape.clean({"kind": "area", "rings": [open_ring]})["rings"][0][-1] == open_ring[0]


def test_simplify_keeps_the_shape_within_the_tolerance() -> None:
    # Un bordo dritto con cento punti in mezzo: ne restano i capi.
    side = [[_LAT + i * _D / 10, _LNG] for i in range(101)]
    ring = side + [[_LAT + 10 * _D, _LNG + 10 * _D], [_LAT, _LNG + 10 * _D], [_LAT, _LNG]]
    thin = geo_shape.simplify({"kind": "area", "rings": [ring]}, tolerance_m=5)
    assert geo_shape.points(thin) <= 6
    for lat, lng in ((_LAT + 5 * _D, _LNG + 5 * _D), (_LAT + 5 * _D, _LNG - _D)):
        assert geo_shape.inside(thin, lat, lng) == geo_shape.inside({"kind": "area", "rings": [ring]},
                                                                    lat, lng)


def test_simplify_loosens_until_it_fits_the_cap() -> None:
    import math

    wavy = [[_LAT + i * _D / 50, _LNG + 0.0002 * math.sin(i)] for i in range(2000)]
    thin = geo_shape.simplify({"kind": "line", "rings": [wavy]}, tolerance_m=1, max_points=100)
    assert thin is not None and geo_shape.points(thin) <= 100


def test_only_the_pieces_attached_to_the_one_at_the_point_are_the_street() -> None:
    """Due vie con lo stesso nome: quella che passa dal punto, non quella del paese accanto."""
    here = _road()["rings"]
    elsewhere = [[_LAT + 50 * _D, _LNG + 50 * _D], [_LAT + 60 * _D, _LNG + 50 * _D]]
    whole = geo_shape.clean({"kind": "line", "rings": [*here, elsewhere]})
    kept = geo_shape.connected(whole, _LAT + 2 * _D, _LNG)
    assert kept["rings"] == here
    far = geo_shape.connected(whole, _LAT + 55 * _D, _LNG + 50 * _D)
    assert far["rings"] == [elsewhere]


def test_a_piece_that_meets_another_in_the_middle_is_attached() -> None:
    main = [[_LAT, _LNG], [_LAT + 10 * _D, _LNG]]
    branch = [[_LAT + 5 * _D, _LNG], [_LAT + 5 * _D, _LNG + 5 * _D]]
    whole = geo_shape.clean({"kind": "line", "rings": [main, branch]})
    assert len(geo_shape.connected(whole, _LAT + _D, _LNG)["rings"]) == 2


def test_points_along_a_line_fall_on_it() -> None:
    road = _road()
    quarter, middle, end = geo_shape.along(road, (0.25, 0.5, 1.0))
    assert quarter == pytest.approx((_LAT + 5 * _D, _LNG))
    assert middle == pytest.approx((_LAT + 10 * _D, _LNG))
    assert end == pytest.approx((_LAT + 20 * _D, _LNG))


def test_reach_is_the_farthest_corner() -> None:
    assert geo_shape.reach_m(_road(), _LAT, _LNG) == pytest.approx(2211, abs=5)
