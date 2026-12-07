"""Quel che un'app aspetta — un momento, o l'utente in un posto — e il nocciolo che lo
tiene in piedi.

Un'app non «mette una sveglia». Ogni volta che una sua funzione gira può tornare
``wants``: **l'elenco intero** di quel che aspetta adesso
(``[{"id": "check_in", "at": "2026-12-30T07:15"}, {"id": "hotel", "place": "Hotel Rila",
"near": "Sofia"}]``). Il nocciolo lo confronta coi job che ci sono e li porta a
quell'elenco: crea, sposta, toglie. È lo stesso patto che il motore dei flussi aveva coi
suoi job, ed è il motivo per cui niente resta orfano: una data corretta, un turno
annullato, un riavvio, un aggiornamento dell'app rifanno il giro e i job tornano quelli
giusti. Un ``ctx.schedule(...)`` chiamato una volta no.

Quando il momento arriva, o l'utente entra nella zona, il job **chiama il codice**
dell'app (la funzione con ``"on": ["wake"]``, o ``["arrive"]``), senza modello:
``jenny/apps/hooks.py``. Il modello parte solo se la funzione lo chiede (``say``).

Una voce di ``wants`` ha un ``id`` (il nome che l'app le dà: torna in
``ctx.event["id"]``), una ``label`` (quel che l'utente legge sulla notifica e fra i
promemoria), e **o un momento o un posto**:

- ``at`` — ``YYYY-MM-DDTHH:MM``, sull'orologio dell'utente (segue il telefono quando
  cambia fuso, come ogni promemoria); con ``zone`` (``Europe/Sofia``) è l'ora di quel
  posto, e non si sposta col telefono; ``ring`` suona anche di notte (la sveglia del
  volo delle 5);
- ``place`` — il nome di un posto, com'è su una mappa, e ``near`` (la città dove
  cercarlo: «Rua Augusta 100» da sola è a San Paolo). Il punto lo trova il codice
  (``jenny/places/``: cos'è decide quanto è larga la zona), e l'utente lo corregge dal
  foglio dei luoghi. ``until`` (come ``at``): dopo, non si aspetta più. ``armed: false``:
  il posto si cerca e si mostra, ma la zona non c'è ancora (un posto di dopodomani).

L'elenco sta accanto allo stato dell'app nel quaderno (``data/wants.json``), con quel che
è già suonato (``fired``): una voce rimasta nell'elenco dopo aver suonato non risuona,
finché l'app non le dà un altro momento o un altro posto.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.apps.manifest import ON_ARRIVE, ON_WAKE, LoadedApp
from jenny.apps.summary_view import run_dir
from jenny.utils.path import read_json_dict, write_json

WANTS_FILE = "wants.json"
MAX_WANTS = 60
MAX_LABEL = 80
MAX_PLACE = 120
# Un momento passato da meno di così suona adesso (l'app è stata chiamata un attimo
# dopo l'ora); uno più vecchio non nasce.
PAST_GRACE = timedelta(hours=24)
NOW_SLACK = timedelta(seconds=2)
# Una chiamata fallita si riprova dopo così, al più tante volte; poi lo si dice.
RETRY_AFTER = timedelta(minutes=3)
MAX_RETRIES = 2

_ID_RE = re.compile(r"\A[a-z0-9][a-z0-9_.:-]{0,63}\Z")
_AT_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}\Z")

_get_cron: Callable[[], Any] | None = None


def bind(get_cron: Callable[[], Any] | None) -> None:
    """Lo scheduler, dal composition root. Senza, l'elenco si salva e basta."""
    global _get_cron
    _get_cron = get_cron


def _cron() -> Any:
    return _get_cron() if _get_cron is not None else None


class WantError(ValueError):
    """Un ``wants`` che non si può tenere."""


def validate(raw: Any) -> list[dict[str, Any]]:
    """L'elenco che una funzione ha tornato, controllato e in forma canonica."""
    if not isinstance(raw, list):
        raise WantError("`wants` must be the whole list of what the app waits for")
    if len(raw) > MAX_WANTS:
        raise WantError(f"`wants` has more than {MAX_WANTS} entries")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise WantError('an entry of `wants` is an object: {"id", "at"}')
        want_id = item.get("id")
        if not isinstance(want_id, str) or not _ID_RE.match(want_id):
            raise WantError(f"wants: bad id {want_id!r} (lowercase letters, digits, _ . : -)")
        if want_id in seen:
            raise WantError(f"wants: the id `{want_id}` is there twice")
        seen.add(want_id)
        has_at, has_place = item.get("at") is not None, item.get("place") is not None
        if has_at == has_place:
            raise WantError(f"wants.{want_id}: give either `at` (a moment) or `place`")
        want: dict[str, Any] = {"id": want_id}
        zone = item.get("zone")
        if zone is not None and (not isinstance(zone, str) or _zone(zone) is None):
            raise WantError(f"wants.{want_id}: unknown time zone {zone!r}")
        if has_at:
            want["at"] = _moment(want_id, "at", item.get("at"))
            if item.get("ring") is True:
                want["ring"] = True
        else:
            place = " ".join(str(item["place"]).split()) if isinstance(item["place"], str) else ""
            if not place or len(place) > MAX_PLACE:
                raise WantError(f"wants.{want_id}: `place` is the name of a place, "
                                f"at most {MAX_PLACE} characters")
            want["place"] = place
            near = item.get("near")
            if near is not None:
                near = " ".join(str(near).split()) if isinstance(near, str) else ""
                if not near or len(near) > MAX_PLACE:
                    raise WantError(f"wants.{want_id}: `near` is the town to look it up in")
                want["near"] = near
            if item.get("until") is not None:
                want["until"] = _moment(want_id, "until", item.get("until"))
            if item.get("armed") is False:
                want["armed"] = False
        if zone is not None and ("at" in want or "until" in want):
            want["zone"] = zone
        label = item.get("label")
        if isinstance(label, str) and label.strip():
            want["label"] = " ".join(label.split())[:MAX_LABEL]
        out.append(want)
    return out


def _moment(want_id: str, field: str, value: Any) -> str:
    if not isinstance(value, str) or not _AT_RE.match(value):
        raise WantError(f"wants.{want_id}: `{field}` must be YYYY-MM-DDTHH:MM")
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise WantError(f"wants.{want_id}: `{field}` is not a real date: {value}") from exc
    return value


def _zone(name: str) -> tzinfo | None:
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 — un nome che non è un fuso
        return None


def user_tz() -> tzinfo:
    from jenny.board.cron_link import user_timezone
    from jenny.utils.helpers import safe_zoneinfo

    name = user_timezone()
    if name:
        return safe_zoneinfo(name)
    local = datetime.now().astimezone().tzinfo
    assert local is not None
    return local


def instant(want: Mapping[str, Any], tz: tzinfo, field: str = "at") -> datetime:
    """Il momento di una voce come istante: nell'ora del suo posto, o dell'utente."""
    zone = _zone(want["zone"]) if want.get("zone") else None
    return datetime.fromisoformat(want[field]).replace(tzinfo=zone or tz)


def stamp(want: Mapping[str, Any]) -> str:
    """Quel che una voce aspetta, in una parola: il momento, o il posto. È quel che resta
    scritto quando ha suonato: una voce spostata (un altro momento, un altro posto)
    risuona."""
    if "place" in want:
        from jenny.places.names import key_of as place_key

        return "@" + place_key(want["place"], want.get("near"))
    return str(want["at"])


def spot(want: Mapping[str, Any]) -> tuple[str, str | None]:
    return str(want["place"]), want.get("near") or None


def listens(want: Mapping[str, Any]) -> str:
    """L'evento con cui il nocciolo chiama l'app per questa voce."""
    return ON_ARRIVE if "place" in want else ON_WAKE


# ── il file ─────────────────────────────────────────────────────────────────

def read(home: Path) -> dict[str, Any]:
    """``{"wants": [...], "fired": {id: at}, "retries": {id: {"n", "at"}}}``."""
    data = read_json_dict(run_dir(home) / WANTS_FILE)
    wants = [w for w in data.get("wants") or [] if isinstance(w, dict)
             and isinstance(w.get("id"), str)
             and (isinstance(w.get("at"), str) or isinstance(w.get("place"), str))]
    fired = {k: v for k, v in (data.get("fired") or {}).items()
             if isinstance(k, str) and isinstance(v, str)} \
        if isinstance(data.get("fired"), dict) else {}
    retries = {k: v for k, v in (data.get("retries") or {}).items()
               if isinstance(k, str) and isinstance(v, dict)} \
        if isinstance(data.get("retries"), dict) else {}
    return {"wants": wants, "fired": fired, "retries": retries}


def _write(home: Path, data: Mapping[str, Any], *, journal: bool = False) -> None:
    from jenny.apps.storage import note_write

    path = run_dir(home) / WANTS_FILE
    note_write(path, journal)
    if not data.get("wants") and not data.get("fired") and not data.get("retries"):
        try:
            path.unlink()
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, dict(data))


def store(home: Path, wants: list[dict[str, Any]], *, journal: bool = False) -> None:
    """L'elenco nuovo al posto di quello di prima. Di quel che era suonato resta solo
    ciò che è ancora nell'elenco con lo stesso momento: una voce spostata risuona.
    *journal*: la scrittura è di un turno di Jenny, e torna indietro con lui."""
    before = read(home)
    now = {w["id"]: stamp(w) for w in wants}
    fired = {k: v for k, v in before["fired"].items() if now.get(k) == v}
    retries = {k: v for k, v in before["retries"].items()
               if k in now and k not in fired and v.get("for") == now[k]}
    _write(home, {"wants": wants, "fired": fired, "retries": retries}, journal=journal)


def mark_fired(home: Path, want_id: str, *, journal: bool = False) -> None:
    """La voce *want_id* ha suonato: non risuona finché l'app non le dà un altro momento."""
    data = read(home)
    at = next((stamp(w) for w in data["wants"] if w["id"] == want_id), None)
    if at is None:
        return
    data["fired"][want_id] = at
    data["retries"].pop(want_id, None)
    _write(home, data, journal=journal)


def mark_failed(home: Path, want_id: str, now: datetime) -> bool:
    """La chiamata per *want_id* è fallita. ``True`` se si riprova (fra
    :data:`RETRY_AFTER`), ``False`` se i tentativi sono finiti: allora la voce risulta
    suonata, e chi chiama lo dice all'utente."""
    data = read(home)
    at = next((stamp(w) for w in data["wants"] if w["id"] == want_id), None)
    if at is None:
        return False
    done = int((data["retries"].get(want_id) or {}).get("n") or 0)
    if done >= MAX_RETRIES:
        data["fired"][want_id] = at
        data["retries"].pop(want_id, None)
        _write(home, data)
        return False
    data["retries"][want_id] = {
        "n": done + 1, "for": at,
        "at": (now.astimezone(timezone.utc) + RETRY_AFTER).isoformat(timespec="seconds")}
    _write(home, data)
    return True


# ── dall'elenco ai job ──────────────────────────────────────────────────────

@dataclass(frozen=True)
class JobSpec:
    """Un job che un'app vuole: chiave, nome, quando o dove, il suo legame."""

    key: str
    name: str
    link: dict[str, Any]
    kind: str = "at"  # "at" | "zone"
    at_ms: int | None = None
    # L'ora è di un posto: non segue il fuso del telefono.
    fixed: bool = False
    # zone
    lat: float | None = None
    lng: float | None = None
    radius_m: float | None = None
    core_m: float | None = None
    zone_name: str | None = None
    street: str | None = None
    shape: Any = None
    until_ms: int | None = None


def key_of(slug: str, want_id: str) -> str:
    return f"app:{slug}:{want_id}"


def app_link(link: Any) -> dict[str, Any] | None:
    """La parte ``app`` del legame di un job, o ``None`` per un job che non è di un'app."""
    part = link.get("app") if isinstance(link, dict) else None
    return part if isinstance(part, dict) and part.get("slug") and part.get("id") else None


def fired(data: Mapping[str, Any], want: Mapping[str, Any]) -> bool:
    return (data.get("fired") or {}).get(want["id"]) == stamp(want)


def specs(slug: str, app_name: str, data: Mapping[str, Any], *, now: datetime,
          tz: tzinfo, book: Mapping[str, Any] | None = None,
          kinds: frozenset[str] = frozenset({ON_WAKE, ON_ARRIVE})) -> dict[str, JobSpec]:
    """I job che l'elenco *data* vuole adesso. *book* è il registro dei posti trovati
    (``jenny/places/book.py``): un posto senza punto non ha zona. *kinds*: gli eventi
    che l'app ascolta; una voce che nessuno ascolterebbe non ha job."""
    from jenny.places import book as places_book
    from jenny.places import zone as zones
    from jenny.places.names import key_of as place_key

    book = book or {}
    # I punti di tutti i posti dell'elenco, anche di quelli già visti: la zona di un
    # posto non cambia perché il vicino è stato visitato (una zona che cambia si rifà,
    # e rifatta con l'utente dentro non scatta più).
    points = {}
    for want in data.get("wants") or []:
        if "place" in want:
            here = zones.point(book.get(place_key(*spot(want))))
            if here is not None:
                points[place_key(*spot(want))] = here
    out: dict[str, JobSpec] = {}
    for want in data.get("wants") or []:
        want_id = want["id"]
        if fired(data, want) or listens(want) not in kinds:
            continue
        key = key_of(slug, want_id)
        link = {"key": key, "slug": slug, "id": want_id}
        retry = (data.get("retries") or {}).get(want_id) or {}
        if "place" in want and not retry.get("at"):
            hit = book.get(place_key(*spot(want)))
            if want.get("armed") is False or not places_book.found(hit):
                continue
            until_ms = None
            if want.get("until"):
                try:
                    until = instant(want, tz, "until")
                except ValueError:
                    continue
                if until <= now:
                    continue
                until_ms = int(until.timestamp() * 1000)
            radius, core, street, shape = zones.zone_extent(hit)
            radius, core = zones.fitted(radius, core, place_key(*spot(want)), points)
            out[key] = JobSpec(
                key=key, name=str(want.get("label") or want["place"]), link=link,
                kind="zone", lat=float(hit["lat"]), lng=float(hit["lng"]), radius_m=radius,
                core_m=core, zone_name=str(want["place"]), street=street, shape=shape,
                until_ms=until_ms, fixed=bool(want.get("zone")))
            continue
        try:
            at = datetime.fromisoformat(str(retry["at"])) if retry.get("at") \
                else instant(want, tz)
        except ValueError:
            continue
        if at < now - PAST_GRACE:
            continue
        at = max(at, now + NOW_SLACK)
        out[key] = JobSpec(
            key=key, name=str(want.get("label") or want.get("place") or app_name),
            at_ms=int(at.timestamp() * 1000), link=link,
            fixed=bool(want.get("zone")) and not retry.get("at"))
    return out


def jobs_of(cron: Any, notebook: str, slug: str | None = None) -> list[Any]:
    """I job delle app del quaderno *notebook* (di *slug*, se dato)."""
    out = []
    for job in cron.list_jobs(include_disabled=True):
        link = job.payload.board
        part = app_link(link)
        if part is None or not link or link.get("notebook") != notebook:
            continue
        if slug is None or part.get("slug") == slug:
            out.append(job)
    return out


def _schedule(spec: JobSpec) -> Any:
    from jenny.cron.types import CronSchedule

    if spec.kind == "zone":
        return CronSchedule(kind="zone", lat=spec.lat, lng=spec.lng, radius_m=spec.radius_m,
                            zone_name=spec.zone_name, until_ms=spec.until_ms,
                            fixed=spec.fixed, core_m=spec.core_m, street=spec.street,
                            shape=spec.shape)
    return CronSchedule(kind="at", at_ms=spec.at_ms, precision="exact", fixed=spec.fixed)


def _same_schedule(job: Any, spec: JobSpec) -> bool:
    sched = job.schedule
    if sched.kind != spec.kind or bool(getattr(sched, "fixed", False)) != spec.fixed:
        return False
    if spec.kind == "zone":
        core = getattr(sched, "core_m", None)
        # La stessa zona anche se la sentinella l'ha stretta al nucleo
        # (``CronService.narrow_zone``): rifarla la riallargherebbe.
        same_circle = (sched.radius_m == spec.radius_m and core == spec.core_m) or (
            spec.core_m is not None and core is None and sched.radius_m == spec.core_m)
        return (sched.lat == spec.lat and sched.lng == spec.lng and same_circle
                and sched.until_ms == spec.until_ms
                and (getattr(sched, "street", None) or None) == (spec.street or None)
                and (getattr(sched, "shape", None) or None) == (spec.shape or None))
    return sched.at_ms == spec.at_ms


async def apply(cron: Any, notebook: str, slug: str, wanted: dict[str, JobSpec], *,
                keep_ids: frozenset[str] = frozenset()) -> dict[str, str]:
    """Porta i job di *slug* in *notebook* a *wanted*. Torna ``{chiave: id del job}``.

    *keep_ids* è il job che sta girando adesso: è un singolo, e il servizio lo toglie a
    fine giro qualunque cosa gli si scriva sopra. Non si tocca e non conta: se la sua
    chiave serve ancora (l'app ha dato alla voce un altro momento nello stesso giro)
    nasce un job nuovo.
    """
    from jenny.board import model as board_model
    from jenny.board.cron_link import add_notebook_job, detach_job

    result: dict[str, str] = {}
    for job in jobs_of(cron, notebook, slug):
        if job.id in keep_ids:
            continue
        part = app_link(job.payload.board) or {}
        key = str(part.get("key") or "")
        spec = wanted.get(key)
        if spec is None or key in result or job.schedule.kind != spec.kind:
            await detach_job(cron, job.id)
            continue
        same = _same_schedule(job, spec)
        if not same or job.name != spec.name:
            try:
                cron.update_job(job.id, name=spec.name,
                                schedule=None if same else _schedule(spec))
            except ValueError as exc:
                logger.warning("apps: job {} of {} not updated: {}", job.id, notebook, exc)
        result[key] = job.id
    for key, spec in wanted.items():
        if key in result:
            continue
        try:
            job = add_notebook_job(
                cron, notebook, board_model.NOTEBOOK, name=spec.name,
                message=f"[app {slug}: {spec.link['id']}]", schedule=_schedule(spec),
                app=spec.link, delete_after_run=True, origin_metadata={"source": "app"})
        except ValueError as exc:
            logger.warning("apps: job {} of {} not created: {}", key, notebook, exc)
            continue
        result[key] = job.id
    return result


def _home(workspace: Path, app: LoadedApp, notebook: str) -> Path | None:
    from jenny.apps.data_home import readings_dir

    return readings_dir(workspace, app, notebook)


def waiting(data: Mapping[str, Any], *, armed_only: bool = True) -> list[dict[str, Any]]:
    """Le voci dell'elenco che aspettano l'utente in un posto, e non l'hanno ancora visto."""
    return [w for w in data.get("wants") or [] if "place" in w and not fired(data, w)
            and not (armed_only and w.get("armed") is False)]


def match_place(waits: list[dict[str, Any]], place: Any) -> list[dict[str, Any]]:
    """Le voci di *waits* che aspettano nel posto che l'utente chiama *place*.

    Prima il nome uguale; poi uno che gli somiglia, ma solo se somiglia a un posto solo:
    «Sofia» detto con «Sofia» e «Chiesa di Santa Sofia» in elenco non sceglie da sé.
    Tornano tutte le voci di quel posto (un'app può aspettarci due cose).
    """
    from jenny.places.names import same_name

    hit = [w for w in waits if same_name(w["place"], place, loose=False)]
    if not hit:
        loose = [w for w in waits if same_name(w["place"], place)]
        if len({stamp(w) for w in loose}) == 1:
            hit = loose
    if not hit:
        return []
    there = stamp(hit[0])
    return [w for w in waits if stamp(w) == there]


def places_home(home: Path) -> Path:
    """Dove sta il registro dei posti dell'app nel quaderno: accanto all'elenco."""
    return run_dir(home)


def spots(data: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    """I posti dell'elenco, anche quelli non ancora armati: si cercano tutti, così
    l'utente li vede sul foglio — trovati, e dove — quando c'è tempo per correggerli."""
    return [spot(w) for w in data.get("wants") or [] if "place" in w]


def place_rows(workspace: Path, notebook: str, app: Any) -> list[dict[str, Any]]:
    """I posti dove *app* aspetta l'utente nel quaderno, come li mostra il foglio dei
    luoghi (``webui/places_commands.py``) e il foglio del percorso: uno per posto."""
    from jenny.apps.data_home import readings_dir
    from jenny.places import book as places_book
    from jenny.places.names import key_of

    home = readings_dir(workspace, app, notebook)
    if home is None:
        return []
    data = read(home)
    book = places_book.read(places_home(home))
    rows: dict[str, dict[str, Any]] = {}
    for want in data["wants"]:
        if "place" not in want:
            continue
        name, near = spot(want)
        key = key_of(name, near)
        row = rows.get(key)
        if row is None:
            row = rows[key] = {
                **places_book.row(name, near, book.get(key)),
                "app": app.slug, "appName": app.manifest.name,
                "label": str(want.get("label") or ""), "armed": False, "seen": True}
        # Un'app può aspettare due cose nello stesso posto: la riga è accesa se lo è
        # una, e vista solo quando lo sono tutte.
        row["armed"] = row["armed"] or want.get("armed") is not False
        row["seen"] = row["seen"] and fired(data, want)
    return list(rows.values())


async def reconcile(workspace: Path, app: LoadedApp, notebook: str, *,
                    now: datetime | None = None,
                    keep_ids: frozenset[str] = frozenset()) -> dict[str, str]:
    """I job di *app* in *notebook* come li vuole il suo elenco. Senza scheduler, niente.

    Un'app che non è più posata sulla bacheca del quaderno, che è rotta o che non ha
    più chi ascolta, non aspetta niente: i suoi job se ne vanno. I posti dell'elenco
    che la mappa non ha ancora detto si cercano un attimo dopo, in disparte
    (:func:`look_soon`): chi ha chiamato l'app non aspetta il geocoder.
    """
    cron = _cron()
    if cron is None:
        return {}
    from jenny.apps.executor import placed_in
    from jenny.places import book as places_book

    wanted: dict[str, JobSpec] = {}
    home = _home(workspace, app, notebook)
    kinds = frozenset(k for k in (ON_WAKE, ON_ARRIVE)
                      if app.manifest is not None and app.manifest.listening(k))
    alive = (not app.broken and app.manifest is not None and home is not None
             and bool(kinds) and placed_in(workspace, app.slug, notebook))
    if alive:
        assert app.manifest is not None and home is not None
        tz = user_tz()
        current = now or datetime.now(tz)
        data = read(home)
        waits = spots(data) if ON_ARRIVE in kinds else []
        book = places_book.read(places_home(home)) if waits else {}
        wanted = specs(app.slug, app.manifest.name, data, now=current, tz=tz, book=book,
                       kinds=kinds)
        if waits and places_book.pending(book, waits, current):
            look_soon(workspace, app.slug, notebook, now=now)
    return await apply(cron, notebook, app.slug, wanted, keep_ids=keep_ids)


# ── i posti: cercarli in disparte ───────────────────────────────────────────

_looking: dict[tuple[str, str], Any] = {}


def look_soon(workspace: Path, slug: str, notebook: str, *,
              now: datetime | None = None) -> None:
    """:func:`look` in sottofondo, una alla volta per app e quaderno."""
    import asyncio

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    key = (notebook, slug)
    task = _looking.get(key)
    if task is not None and not task.done():
        return

    async def run() -> None:
        try:
            await look(workspace, slug, notebook, now=now)
        except Exception:  # noqa: BLE001 — è contorno: l'app va avanti lo stesso
            logger.exception("apps: places of {} in {} not looked up", slug, notebook)

    _looking[key] = loop.create_task(run())


async def settled() -> None:
    """Aspetta le ricerche in corso (i test; chi vuole i job dei posti subito)."""
    import asyncio

    while True:
        tasks = [t for t in _looking.values() if not t.done()]
        if not tasks:
            return
        await asyncio.gather(*tasks, return_exceptions=True)


async def look(workspace: Path, slug: str, notebook: str, *,
               now: datetime | None = None) -> int:
    """Chiede alla mappa i posti che l'elenco di *slug* in *notebook* aspetta e che il
    registro non sa: fuori dal lock (ogni ricerca è una chiamata al telefono), poi
    scrive e rifà le zone. Torna quanti ne ha scritti."""
    from jenny.apps import functions
    from jenny.apps.manifest import find_app
    from jenny.apps.notify import data_changed
    from jenny.places import book as places_book

    app = find_app(workspace, slug)
    home = _home(workspace, app, notebook) if app is not None else None
    if app is None or app.broken or home is None:
        return 0
    current = now or datetime.now(user_tz())
    news = await places_book.look(places_book.read(places_home(home)), spots(read(home)),
                                  current)
    if not news:
        return 0
    async with functions.serial(workspace, slug, notebook):
        book = places_book.read(places_home(home))
        redo = places_book.merge(book, news)
        places_book.write(places_home(home), book)
        if redo:
            await reconcile(workspace, app, notebook, now=now)
    await data_changed(slug)
    return len(news)


async def reconcile_all(workspace: Path, *, now: datetime | None = None) -> int:
    """Tutte le app di quaderno, in ogni quaderno dove hanno a che fare: all'avvio, dopo
    un ripristino. Toglie anche i job di un'app che non c'è più. Torna quanti giri."""
    cron = _cron()
    if cron is None:
        return 0
    from jenny.apps.data_home import lives_in_notebook, notebooks_with
    from jenny.apps.manifest import scan_apps

    done = 0
    seen: set[tuple[str, str]] = set()
    for app in scan_apps(workspace):
        if not lives_in_notebook(app):
            continue
        for notebook in notebooks_with(workspace, app.slug):
            seen.add((notebook, app.slug))
            try:
                await reconcile(workspace, app, notebook, now=now)
                done += 1
            except Exception:  # noqa: BLE001 — un'app non ferma le altre
                logger.exception("apps: wants of {} in {} not reconciled", app.slug, notebook)
    # I job rimasti di un'app cancellata, o di un quaderno dove non ha più niente.
    from jenny.board.cron_link import detach_job

    for job in cron.list_jobs(include_disabled=True):
        link = job.payload.board
        part = app_link(link)
        if part is None or not link:
            continue
        if (str(link.get("notebook")), str(part["slug"])) not in seen:
            await detach_job(cron, job.id)
    return done
