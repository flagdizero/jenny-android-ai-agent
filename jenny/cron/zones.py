"""Le zone: «quando arrivi lì», deciso dal codice. Puro: niente I/O, niente orologio.

Un job ``schedule.kind == "zone"`` è un promemoria il cui «quando» è un cerchio
(centro e raggio) invece di un'ora. Chi guarda la posizione è la sentinella
(:mod:`jenny.cron.zone_watch`); qui ci sono solo le regole con cui decide, così
si provano senza telefono:

* :func:`judge` — dentro, fuori, appena entrato, o non si può dire;
* :func:`wants_street` — se per deciderlo serve chiedere alla mappa «che via è qui»;
* :func:`needs_precise` — la posizione da rete basta, o serve il GPS;
* :func:`next_check_s` — fra quanto guardare di nuovo.

Il modello non controlla niente: la sentinella confronta a zero token e sveglia
Jenny solo all'arrivo, rendendo dovuto il job (``CronService.fire_zone``).

Un posto grande non è un cerchio. Una zona può portare la **forma** del posto (``shape``:
il contorno di un parco, la linea di un viale — :mod:`jenny.utils.geo_shape`), e allora
«lì» è dentro il contorno o sulla linea; e può portare il **nome della via**
(``street``), e allora «lì» è dovunque la mappa del telefono dica quella via: la stessa
mappa che ha dato il nome al posto, così i due nomi si confrontano così come sono. Il
cerchio resta per i posti piccoli (un indirizzo, un edificio) e per quelli di cui non si
è trovato né l'uno né l'altro.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from jenny.runtime.location import distance_m
from jenny.utils import geo_shape

# ── costanti: un posto solo ─────────────────────────────────────────────────

# Il raggio di una zona. Sotto i 100 m la posizione da rete (e spesso il GPS in
# città) non distingue «dentro» da «dall'altra parte della strada».
MIN_RADIUS_M = 100
DEFAULT_RADIUS_M = 200
MAX_RADIUS_M = 50_000

# Sulla linea di una via si è «sulla via» entro tanto: la linea è la mezzeria, e un viale
# coi suoi marciapiedi è largo qualche decina di metri.
LINE_M = 40
# Dentro un contorno si è lì; appena fuori, entro tanto, anche: il bordo di un parco
# disegnato sulla mappa non è il suo cancello.
EDGE_M = 30
# Vicino alla linea di una via, entro tanto, vale chiedere alla mappa «che via è qui»: la
# linea della mappa può finire prima della via (un tratto con un altro nome).
NEAR_LINE_M = 150
# Una posizione più vaga di così non dice in che via si è: il nome che la mappa darebbe
# sarebbe quello di una via accanto.
NAME_ACC_M = 150
# Una zona «via» senza la sua linea: solo entro tanto dal suo punto si accende il GPS per
# chiedere il nome. Più in là si chiede con la posizione che c'è, se basta.
STREET_CLOSE_M = 800

# Per dire «uscito» non basta un passo oltre il bordo: un fix che balla sul
# confine farebbe entrare e uscire a ogni lettura, e una zona «ogni arrivo»
# scatterebbe a vuoto. Si esce solo oltre il raggio più questo margine.
EXIT_MARGIN_M = 100

# Un fix senza precisione dichiarata vale come uno impreciso.
UNKNOWN_ACCURACY_M = 500

# Un fix più vecchio di così non è una lettura di adesso.
MAX_FIX_AGE_S = 120

# Fra una lettura e l'altra: mai meno di 2 minuti, mai più di 30.
MIN_CHECK_S = 120
MAX_CHECK_S = 1800
# Già dentro (una zona «ogni arrivo», o armata stando lì): si aspetta l'uscita,
# che non ha fretta.
INSIDE_CHECK_S = 900
# La velocità massima con cui si suppone ci si avvicini (108 km/h): a 40 km non
# si arriva prima di 22 minuti, quindi si ricontrolla fra 22 minuti.
SPEED_MPS = 30

# Telefono fermo: due fix di fila a meno di così (o della loro precisione).
STILL_M = 50
# Senza il sensore di movimento il raddoppio a telefono fermo si ferma qui.
STILL_CAP_NO_SENSOR_S = 600

# Un arrivo che non è stato consegnato (niente rete, agente non pronto) si
# riprova per un'ora; dopo non è più «sei appena arrivato».
ZONE_RETRY_WINDOW_MS = 60 * 60 * 1000

# Cieca (servizio senza il tipo ``location``, o permesso tolto) da tanto così con
# delle zone armate: un avviso all'utente, uno per episodio.
BLIND_NOTICE_AFTER_S = 1800

# Quante zone accese al massimo: oltre, la lista diventa illeggibile e le
# letture a cadenza fitta si sommano.
MAX_ZONES = 20


class Fix(Protocol):
    """Quel che serve di una posizione (``runtime.location.LocationFix`` lo è)."""

    @property
    def latitude(self) -> float: ...
    @property
    def longitude(self) -> float: ...
    @property
    def accuracy_m(self) -> float | None: ...
    @property
    def time_ms(self) -> int: ...


@dataclass(frozen=True)
class Zone:
    """Una zona come la vede la sentinella: il job, il cerchio, lo stato."""

    job_id: str
    lat: float
    lng: float
    radius_m: float
    # ``None`` = non si sa ancora (appena armata o ripresa); poi dentro o fuori.
    inside: bool | None
    every_arrival: bool
    # Il nucleo di una zona dal raggio stimato (``CronSchedule.core_m``), o ``None``.
    core_m: float | None = None
    # La via del posto, col nome che le dà la mappa del telefono: «lì» è dovunque la
    # mappa dica quella via. Il cerchio allora è solo la parte dove vale chiederlo.
    street: str | None = None
    # La forma del posto (``geo_shape``): il contorno di un'area, o la linea di una via.
    shape: Mapping[str, Any] | None = None


Verdict = Literal["enter", "inside", "outside", "narrow", "unsure"]


def accuracy_of(fix: Fix) -> float:
    acc = fix.accuracy_m
    return float(acc) if acc is not None and acc >= 0 else float(UNKNOWN_ACCURACY_M)


def distance_to(zone: Zone, fix: Fix) -> float:
    return distance_m(fix.latitude, fix.longitude, zone.lat, zone.lng)


def street_key(name: Any) -> str:
    """Il nome di una via ridotto a quel che si confronta: senza maiuscole, virgolette,
    segni e spazi doppi. Due nomi dalla stessa mappa cambiano al più in questo."""
    text = unicodedata.normalize("NFKC", str(name or "")).casefold()
    return " ".join(re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE).split())


def same_street(a: Any, b: Any) -> bool:
    """I due nomi sono la stessa via. Un nome vuoto non è uguale a niente."""
    ka, kb = street_key(a), street_key(b)
    return bool(ka) and ka == kb


def reach(zone: Zone, fix: Fix) -> tuple[float, float]:
    """``(distanza dal posto, raggio entro cui si è lì)``, per un cerchio o per una forma.

    Per un cerchio: la distanza dal centro e il raggio. Per una linea: la distanza dalla
    linea e :data:`LINE_M`. Per un contorno: zero se si è dentro, e allora il «raggio» è
    quanto si è addentro (una posizione vaga di 200 m, a 300 m dal bordo, è dentro di
    sicuro); fuori, la distanza dal bordo e :data:`EDGE_M`.
    """
    if zone.shape is None:
        return distance_to(zone, fix), zone.radius_m
    out, depth = geo_shape.away_m(zone.shape, fix.latitude, fix.longitude)
    if zone.shape.get("kind") == geo_shape.LINE:
        return out, float(LINE_M)
    return out, max(float(EDGE_M), depth)


def _street_gap(zone: Zone, fix: Fix) -> float:
    """Quanto manca alla parte dove vale chiedere «che via è qui»; zero se ci si è.

    Con la linea della via: entro :data:`NEAR_LINE_M` dalla linea. Senza: dentro il
    cerchio della zona, che per una via è largo apposta (non si sa quant'è lunga).
    """
    acc = accuracy_of(fix)
    if zone.shape is not None:
        return max(0.0, reach(zone, fix)[0] - NEAR_LINE_M - acc)
    return max(0.0, distance_to(zone, fix) - zone.radius_m - acc)


def _on_line(zone: Zone, fix: Fix) -> bool:
    """Sulla via di sicuro, senza chiedere il nome: sulla sua linea, o accanto al punto
    che la mappa le dà.

    Il punto conta sempre (``core_m``, per una zona «via»): in mezzo a una piazza la
    mappa del telefono dice il nome di una via che la costeggia, non quello della piazza —
    a venti metri dal punto di piazza Nezavisimost l'arrivo non scattava (visto sul
    telefono il 14/11/2026).
    """
    acc = accuracy_of(fix)
    if zone.core_m is not None and _surely_inside(distance_to(zone, fix), acc, zone.core_m):
        return True
    if zone.shape is None:
        return False
    d, r = reach(zone, fix)
    return _surely_inside(d, acc, r)


def wants_street(zone: Zone, fix: Fix) -> bool:
    """Per questa zona serve sapere «che via è qui»: è una zona «via», si è nella parte
    dove vale chiederlo, la posizione è abbastanza precisa e la linea non lo dice già."""
    if not zone.street or _street_gap(zone, fix) > 0:
        return False
    return accuracy_of(fix) <= NAME_ACC_M and not _on_line(zone, fix)


def is_fresh(fix: Fix, now_ms: int) -> bool:
    """Il fix è di adesso: non più vecchio di ``MAX_FIX_AGE_S``."""
    return now_ms - fix.time_ms <= MAX_FIX_AGE_S * 1000


def _surely_inside(d: float, acc: float, radius: float) -> bool:
    return d <= radius and acc <= radius


def _surely_outside(d: float, acc: float, radius: float) -> bool:
    return d - acc > radius + EXIT_MARGIN_M


def _judge_street(zone: Zone, fix: Fix, street_here: str | None) -> Verdict:
    """Una zona «via»: lì è dove la mappa dice quella via (o sulla sua linea).

    Fuori dalla parte dove vale chiederlo si è fuori. Dentro: sulla linea, accanto al suo
    punto, o con la mappa che dice lo stesso nome, si è lì; con la mappa che dice un'altra via (o nessuna) si è
    fuori; senza una risposta (*street_here* ``None``: niente rete, o una posizione
    troppo vaga per chiederlo) non si sa, e lo stato non cambia.
    """
    gap = _street_gap(zone, fix)
    if gap > EXIT_MARGIN_M:
        return "outside"
    if gap > 0:
        return "unsure"
    named = street_here is not None and accuracy_of(fix) <= NAME_ACC_M
    if _on_line(zone, fix) or (named and same_street(street_here, zone.street)):
        return "enter" if zone.inside is False else "inside"
    return "outside" if named else "unsure"


def judge(zone: Zone, fix: Fix, street_here: str | None = None) -> Verdict:
    """Cosa dice *fix* di *zone*, dato lo stato che la zona aveva.

    *street_here*: il nome della via in quel punto secondo la mappa del telefono, per le
    zone che lo chiedono (:func:`wants_street`); ``None`` se non lo si sa.

    * ``enter`` — era fuori ed è dentro: si scatta. Solo da ``inside is False``:
      una zona armata (o ripresa) stando già lì non scatta finché non si esce e
      si rientra, altrimenti «quando arrivo al supermercato» detto *al*
      supermercato suonerebbe subito.
    * ``inside`` / ``outside`` — lo stato nuovo, senza scatto.
    * ``narrow`` — una zona dal raggio stimato (``core_m``), vista per la prima volta
      con l'utente nella parte incerta: non è «già lì», è vicino. La zona si stringe al
      nucleo e da lì si è fuori, così l'arrivo vero si vede ancora.
    * ``unsure`` — la precisione non basta per dirlo: lo stato non cambia.
    """
    if zone.street:
        return _judge_street(zone, fix, street_here)
    (d, radius), acc = reach(zone, fix), accuracy_of(fix)
    if _surely_inside(d, acc, radius):
        if zone.inside is None and zone.core_m is not None and zone.shape is None:
            if _surely_inside(d, acc, zone.core_m):
                return "inside"
            return "narrow" if d - acc > zone.core_m else "unsure"
        return "enter" if zone.inside is False else "inside"
    if _surely_outside(d, acc, radius):
        return "outside"
    return "unsure"


def needs_precise(zones: list[Zone], fix: Fix) -> bool:
    """La lettura da rete non basta: per una zona potrebbe essere dentro, e non si sa.

    Solo per le zone non già dentro (è l'arrivo che conta): il fix tocca il
    cerchio (``d - acc <= raggio``) ma non è abbastanza preciso per dirlo.
    """
    for zone in zones:
        if zone.inside is True:
            continue
        acc = accuracy_of(fix)
        if zone.street:
            # Una zona «via»: il GPS serve dove si sta per chiedere il nome e la
            # posizione è troppo vaga per chiederlo — vicino alla linea, o senza linea
            # vicino al punto. Più in là non si accende: sarebbe a ogni giro, in città.
            if _street_gap(zone, fix) > 0 or _on_line(zone, fix):
                continue
            if zone.core_m is not None and distance_to(zone, fix) - acc <= zone.core_m:
                return True     # tocca il punto della via: dentro o no?
            if zone.shape is not None and acc > LINE_M:
                return True
            if (zone.shape is None and acc > NAME_ACC_M
                    and distance_to(zone, fix) - acc <= STREET_CLOSE_M):
                return True
            continue
        d, radius = reach(zone, fix)
        if d - acc <= radius and not _surely_inside(d, acc, radius):
            return True
        # Una zona dal raggio stimato, alla prima vista: nel nucleo o solo vicino?
        if zone.inside is None and zone.core_m is not None and judge(zone, fix) == "unsure":
            return True
    return False


def next_check_s(zones: list[Zone], fix: Fix | None, *, failures: int = 0) -> float:
    """Fra quanti secondi guardare di nuovo.

    Il tempo minimo per arrivare alla zona più vicina (a ``SPEED_MPS``), fra
    ``MIN_CHECK_S`` e ``MAX_CHECK_S``; ``INSIDE_CHECK_S`` per le zone in cui si
    è già. Senza una lettura (*fix* ``None``) si riprova a ``MIN_CHECK_S``
    raddoppiato a ogni fallimento di fila: al chiuso ogni lettura costa il
    massimo e fallisce lo stesso.
    """
    if fix is None:
        n = max(1, failures)
        return float(min(MAX_CHECK_S, MIN_CHECK_S * 2 ** (n - 1)))
    if not zones:
        return float(MAX_CHECK_S)
    waits: list[float] = []
    for zone in zones:
        if zone.inside is True:
            waits.append(INSIDE_CHECK_S)
            continue
        if zone.street:
            gap = _street_gap(zone, fix)
        else:
            d, radius = reach(zone, fix)
            gap = max(0.0, d - radius - accuracy_of(fix))
        waits.append(gap / SPEED_MPS)
    return float(min(MAX_CHECK_S, max(MIN_CHECK_S, min(waits))))


def is_still(previous: Fix | None, current: Fix | None) -> bool:
    """Due fix di fila nello stesso punto: il telefono non si è mosso."""
    if previous is None or current is None:
        return False
    d = distance_m(previous.latitude, previous.longitude, current.latitude, current.longitude)
    return d <= max(STILL_M, accuracy_of(current))


def fix_record(fix: Fix) -> dict[str, float | int | None]:
    """Il fix come si salva nello stato del job (``zoneFix``) e si dà al turno."""
    return {
        "lat": round(fix.latitude, 6),
        "lng": round(fix.longitude, 6),
        "accuracy": round(fix.accuracy_m, 1) if fix.accuracy_m is not None else None,
        "timeMs": int(fix.time_ms),
    }
