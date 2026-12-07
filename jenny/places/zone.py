"""Quanto è larga la zona di un posto trovato: il cerchio, il nucleo, la via, la forma.

Un «quando arrivi lì» diventa una zona dello scheduler (``cron/zones.py``), e una zona
vuole un cerchio. Quanto largo lo dice cosa ha trovato la mappa: un indirizzo è un
isolato, una città è tutta la città. Qui sta solo la misura; chi la usa sono le app che
aspettano l'utente in un posto (``jenny/apps/wants.py``) e, finché c'è, il motore dei
flussi.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# Il raggio di un «quando arrivi lì», in metri, secondo cosa ha trovato la
# mappa (``kind`` di :class:`jenny.runtime.location.PlaceMatch`). «Sono arrivato in via
# Roma 3» è a un isolato; «sono arrivato a Lisbona» è la città intera, aeroporto compreso
# (a Lisbona è a 6 km dal punto che la mappa dà per la città: con 200 m per tutti,
# atterrando non si arrivava mai — visto sul telefono il 13/11/2026). Una zona senza via
# (un quartiere) vale come un posto col nome: è larga qualche centinaio di metri, e una
# zona nata con l'utente già dentro non scatta più. Con un chilometro, da un albergo in
# centro si era già «dentro» il quartiere accanto e l'arrivo lì non si vedeva (Alfama a
# 666 m, lo stesso giorno). Senza ``kind`` (un luogo trovato da una versione di prima)
# vale il raggio stretto.
#
# Una via senza numero (un viale, una piazza) e una zona senza via (un parco, un
# quartiere) sono un punto solo per un posto che può essere lungo un chilometro: a metà
# di un viale pedonale, a 670 m dal suo punto, e in un parco, a 600 m un giorno e a 990 m
# il giorno dopo (la mappa non dà sempre lo stesso punto), l'arrivo non si vedeva (visto
# sul telefono il 14/11/2026). Per loro il raggio è una stima larga, e il raggio di prima
# resta come **nucleo** (:data:`ZONE_CORE_M`): chi all'accensione è già nella parte
# incerta — l'albergo a 666 m — ha la zona stretta al nucleo, e l'arrivo lo vede come
# prima (``CronSchedule.core_m``). Resta una stima: un parco lungo tre chilometri, preso
# dall'altro capo, non si vede.
ZONE_RADIUS_M = {"": 200.0, "address": 200.0, "street": 800.0, "place": 400.0,
                 "area": 1000.0, "city": 8000.0}
ZONE_CORE_M = {"street": 200.0, "area": 400.0}
# Quando di un posto grande si sa di più di un punto, la stima non serve (v.
# :func:`zone_extent`). Una via di cui si sa il nome ma non la linea: il cerchio è solo
# la parte dove la sentinella chiede alla mappa «che via è qui», largo quanto può essere
# lunga una via di città dal punto che la mappa le dà.
STREET_GATE_M = 3000.0


def zone_radius(found: Mapping[str, Any]) -> float:
    """Il raggio della zona attorno a un luogo trovato, secondo cos'è (:data:`ZONE_RADIUS_M`)."""
    return ZONE_RADIUS_M.get(str(found.get("kind") or ""), ZONE_RADIUS_M[""])


def zone_core(found: Mapping[str, Any]) -> float | None:
    """Il nucleo della zona, per un luogo di cui la mappa non dice la misura; o ``None``."""
    return ZONE_CORE_M.get(str(found.get("kind") or ""))


def zone_extent(found: Mapping[str, Any]) -> tuple[float, float | None, str | None,
                                                   dict[str, Any] | None]:
    """``(raggio, nucleo, via, forma)`` della zona di un luogo trovato.

    * Una via senza numero di cui la mappa del telefono dice il nome: «lì» è dovunque
      quella mappa dica lo stesso nome. Con la sua linea il cerchio è quello che la
      contiene; senza, è :data:`STREET_GATE_M`. Il nucleo resta, con un altro senso:
      accanto al punto che la mappa le dà si è lì comunque, qualunque nome dica la mappa
      in quel punto (in mezzo a una piazza dice la via che la costeggia).
    * Una zona senza via, o un posto col nome, col suo contorno: «lì» è dentro, e il
      cerchio lo contiene. Il contorno di un posto col nome c'è solo se è un recinto
      grande (un aeroporto: ``place_shape.GROUNDS``).
    * Tutto il resto: il cerchio secondo cos'è (:func:`zone_radius`, :func:`zone_core`).
    """
    from jenny.cron import zones
    from jenny.utils import geo_shape

    here = point(found)
    kind = str(found.get("kind") or "")
    shape = geo_shape.clean(found.get("shape")) if here is not None else None
    street = " ".join(str(found.get("street") or "").split())[:200]

    def around(extra: float) -> float:
        assert here is not None and shape is not None
        reach = geo_shape.reach_m(shape, here[0], here[1]) + extra
        return float(min(zones.MAX_RADIUS_M, max(zones.MIN_RADIUS_M, round(reach))))

    if kind == "street" and street and here is not None:
        core = zone_core(found)
        if shape is not None and shape["kind"] == geo_shape.LINE:
            return around(zones.NEAR_LINE_M), core, street, shape
        return STREET_GATE_M, core, street, None
    if kind in ("area", "place") and shape is not None and shape["kind"] == geo_shape.AREA:
        return around(zones.EDGE_M), None, None, shape
    return zone_radius(found), zone_core(found), None, None


def point(spot: Any) -> tuple[float, float] | None:
    if not isinstance(spot, Mapping) or spot.get("lat") is None or spot.get("lng") is None:
        return None
    try:
        return float(spot["lat"]), float(spot["lng"])
    except (TypeError, ValueError):
        return None


def fitted(radius: float, core: float | None, key: str,
           points: Mapping[str, tuple[float, float]]) -> tuple[float, float | None]:
    """Raggio e nucleo di una zona che non si mangia i posti vicini della stessa fase.

    La zona di un posto finisce a metà strada dal più vicino degli altri posti dove la
    fase aspetta l'utente: alla cattedrale non si è «arrivati» anche alla chiesa a 150 m
    (tre arrivi in un minuto per tre posti a cento metri, due dove l'utente non era
    ancora: visto sul telefono il 14/11/2026). Mai sotto il raggio minimo di una zona:
    due posti a meno del doppio di quello restano uno dentro l'altro, e il loro arrivo
    lo dice un messaggio solo.
    """
    from jenny.cron.zones import MIN_RADIUS_M
    from jenny.runtime.location import distance_m

    here = points.get(key)
    if here is not None:
        gaps = [d for k, p in points.items() if k != key
                and (d := distance_m(here[0], here[1], p[0], p[1])) > 1.0]
        if gaps:
            radius = min(radius, max(float(MIN_RADIUS_M), float(round(min(gaps) / 2))))
    return radius, core if core is not None and core < radius else None
