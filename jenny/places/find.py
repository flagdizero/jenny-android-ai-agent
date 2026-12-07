"""Le coordinate di un luogo scritto in un campo del flusso.

Un compito o un'uscita «quando arrivi lì» diventa una zona dello scheduler, e una
zona vuole un punto sulla mappa. Il punto lo cerca il codice col ``Geocoder`` del
telefono, una volta per nome (e per «vicino a», quando il campo dice dove
cercarlo); il risultato sta nei dati del flusso (``data["places"]``), con cosa è —
una via, un posto, una zona, una città — che decide quanto è larga la zona
(``reconcile.ZONE_RADIUS_M``, ``reconcile.ZONE_CORE_M``), e col suo fuso orario,
per i campi che dicono «è l'ora di quel posto» (``Content.zone_of``). Senza
geocoder (un telefono senza i servizi che lo danno, i test) il luogo resta senza
coordinate e la zona non si arma: la vista del flusso lo dice, e il passaggio a
mano resta sempre.

Di un posto grande il punto non basta. Una via senza numero porta il suo nome
(``street``) com'è scritto dalla mappa del telefono, e un'area o una via possono portare
la loro forma (``shape``, :func:`shape`): con quelli la zona non è più un cerchio a stima
(``reconcile.zone_extent``).
"""

from __future__ import annotations

from typing import Any

from loguru import logger

# Oltre questa distanza dal suo «vicino a», un luogo trovato è un omonimo: «Rua Augusta
# 100» cercata da sola è a San Paolo del Brasile, non a Lisbona (visto sul telefono il
# 13/11/2026). Meglio «non trovato», che la vista del flusso dice, di una zona armata in
# un altro continente che nessuno vede.
NEAR_MAX_M = 300_000.0
# Cercato «nome, vicino a», un risultato a meno di così dal punto del «vicino a» è il
# «vicino a» stesso: la mappa non ha trovato il posto e ha risposto col paese. «Monte
# Vitosha, Sofia» cercato nella giornata di Bankya tornava «Bankya», e la zona del monte
# si armava alle terme (visto sul telefono il 14/11/2026).
SAME_SPOT_M = 50.0
# Una città trovata cercandola vicino a un'altra è un suo quartiere solo se sta dentro il
# cerchio di quella (``zone.ZONE_RADIUS_M["city"]``): Belém a 6 km da Lisbona sì, Sintra a
# 20 km no. Sintra presa per un quartiere aveva la zona di un chilometro attorno al punto
# che la mappa dà al comune, a 6,5 km dal centro coi palazzi: l'arrivo non scattava mai
# (visto sull'emulatore il 07/12/2026). Da città, il suo cerchio contiene il paese.
QUARTER_M = 8000.0


def street_for(asked: str, street: Any, near: str | None = None) -> str:
    """La via di un luogo cercato come *asked*, se il luogo è quella via; o ``""``.

    La mappa del telefono dà una via senza numero sia per «Vitosha Boulevard» (il posto
    è la via) sia per «Palazzo della Cultura» (il posto sta su bulevard «Bulgaria», che è
    lungo cinque chilometri: visto sul telefono il 14/11/2026). Il posto è la via solo se
    il nome cercato e quello della via hanno una parola propria in comune.
    """
    from jenny.runtime import place_shape

    name = " ".join(str(street or "").split())[:200]
    return name if name and place_shape.names_meet(asked, name, town=near) else ""


def _record(match: Any, *, inside: bool = False, asked: str = "",
            near: str | None = None, away: float | None = None) -> dict[str, Any]:
    """Il luogo come sta nei dati. *inside*: lo si è cercato «vicino a» un altro posto,
    che sta a *away* metri (``None``: non si sa). *asked*: il nome con cui lo si è cercato.

    Un posto cercato dentro una città non è «la città dove arrivo»: se la mappa lo dà
    per una città intera (un quartiere col nome di un paese: Belém a Lisbona) vale come
    una zona, non con gli otto chilometri di una città — che da un albergo in centro
    lo darebbero per già raggiunto. Una città fuori dal cerchio di quella
    (:data:`QUARTER_M`) è un altro paese, e resta una città.
    """
    kind = getattr(match, "kind", "") or ""
    country = getattr(match, "country", "") or ""
    street = getattr(match, "street", "") or ""
    if kind == "street" and street:
        # Una via senza numero: è il posto (e allora la si riconosce in tutta la sua
        # lunghezza, ``reconcile.zone_extent``), o è solo dove sta un posto col nome.
        street = street_for(asked, street, near)
        kind = "street" if street else "place"
    out = {"lat": match.latitude, "lng": match.longitude, "name": match.name,
           "address": match.address,
           "kind": "area" if inside and kind == "city" and not _far(away) else kind,
           "country": country, "tz": clock_of(match.latitude, match.longitude, country)}
    if street:
        out["street"] = street
    return out


def _far(away: float | None) -> bool:
    return away is not None and away > QUARTER_M


def clock_of(lat: Any, lng: Any, country: Any = None) -> str:
    """Il fuso del posto (nome IANA), o ``""``: lo usa un campo «è l'ora di» quel posto."""
    from jenny.utils.place_timezone import timezone_at

    try:
        return timezone_at(float(lat), float(lng), str(country or "")) or ""
    except (TypeError, ValueError):
        return ""


def _says_where(name: str, near: str) -> bool:
    """Il nome dice già dove cercarlo: finisce col «vicino a», dopo una virgola.

    Non basta che lo contenga: «Chiesa di Santa Sofia», cercata a Sofia, contiene «Sofia»
    e da sola è Santa Sofia a Istanbul (visto sul telefono il 14/11/2026).
    """
    low, where = name.casefold(), near.casefold()
    if low == where:
        return True
    return any(low.endswith(f"{sep}{where}") for sep in (", ", ","))


async def locate(name: str, near: str | None = None) -> dict[str, Any] | None:
    """``{lat, lng, name, address, kind}`` del posto trovato per *name*, o ``None``.

    Con *near* (il «vicino a» del campo: la città di un indirizzo) si cerca prima
    «nome, vicino a», poi il nome da solo attorno a quel posto; e un risultato vale
    solo se sta entro :data:`NEAR_MAX_M` da lì. Alla prima ricerca non vale il «vicino
    a» stesso (:data:`SAME_SPOT_M`): è la mappa che non ha trovato il posto. Alla
    seconda sì: se il nome da solo è quel paese, il posto è quello.
    """
    from jenny.runtime import location

    name, near = name.strip(), (near or "").strip()
    if not name or not location.geocoder_available():
        return None
    try:
        if not near or _says_where(name, near):
            found = await location.find_places(name)
            if not found:
                return None
            inside = bool(near) and name.casefold() != near.casefold()
            away = None
            if inside and getattr(found[0], "kind", "") == "city":
                # «Battenberg Square, Sofia» cercato a Sofia tornava «Sofia»: la mappa non
                # ha trovato la piazza e ha risposto con la città, che con i suoi otto
                # chilometri dava la piazza per raggiunta dall'aeroporto (visto sul
                # telefono il 23/11/2026). Vale la stessa regola del ramo qui sotto.
                around = await location.find_places(near)
                if around:
                    away = location.distance_m(around[0].latitude, around[0].longitude,
                                               found[0].latitude, found[0].longitude)
                    if away <= SAME_SPOT_M:
                        return None
            return _record(found[0], inside=inside, asked=name, near=near, away=away)
        around = await location.find_places(near)
        anchor = around[0] if around else None
        fix = (location.LocationFix(anchor.latitude, anchor.longitude, None, 0)
               if anchor is not None else None)
        for query in (f"{name}, {near}", name):
            for match in await location.find_places(query, near=fix):
                away = (location.distance_m(anchor.latitude, anchor.longitude,
                                            match.latitude, match.longitude)
                        if anchor is not None else None)
                if away is not None and away > NEAR_MAX_M:
                    continue
                if away is not None and away <= SAME_SPOT_M and query != name:
                    continue  # la mappa ha risposto col «vicino a»: non è il posto
                return _record(match, inside=True, asked=name, near=near, away=away)
    except Exception as exc:  # noqa: BLE001 — un luogo non trovato non ferma il flusso
        logger.debug("places: {!r} near {!r} not located: {}", name, near, exc)
    return None


async def street_of(place: dict[str, Any]) -> str | None:
    """Il nome della via di un luogo trovato che non lo porta (trovato da una versione di
    prima, o scelto dall'utente): quel che la mappa del telefono dice nel suo punto.
    ``None`` se la mappa non risponde."""
    from jenny.runtime import location

    try:
        return await location.street_at(float(place["lat"]), float(place["lng"]))
    except (KeyError, TypeError, ValueError):
        return None


async def shape(place: dict[str, Any], names: list[str]) -> dict[str, Any] | None:
    """La forma di un luogo trovato (``runtime.place_shape``): il contorno di un'area, la
    linea di una via. ``None`` se non ne ha una che serva; ``place_shape.UnavailableError`` se
    il servizio non risponde."""
    from jenny.runtime import location, place_shape

    return await place_shape.shape_of(place, names, street_at=location.street_at)
