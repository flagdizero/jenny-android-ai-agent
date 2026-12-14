"""Le funzioni Python di un'app: ``def nome(ctx, **params)`` in ``run.py``.

Una funzione è quel che un'app sa fare oltre a tenere dati: contattare un server,
fare un conto, riscrivere tre collezioni insieme. La chiamano tutti dalla stessa
porta (``jenny/apps/executor.py``): Jenny con ``use_app``, un tasto dello schermo,
l'orologio (``every``), un evento (``on``), un flusso.

**Cosa riceve** (``ctx``, :class:`AppContext`):

- ``ctx.data("voli")`` — una collezione dell'app: ``all()``, ``get(id)``,
  ``find(campo=valore)`` per leggere; ``add``, ``set``, ``update``, ``delete``,
  ``replace`` per scrivere, se la funzione dichiara quella collezione in ``writes``;
- ``ctx.http`` — richieste verso gli host di ``net``, se la funzione dichiara
  ``net``; le chiavi del portachiavi le aggiunge Jenny (``jenny/apps/keyring.py``);
- ``ctx.mail`` — le caselle del segreto ``mail`` dell'app, se la funzione dichiara
  ``"mail": "read"``; il login lo fa Jenny (``jenny/apps/mail.py``);
- ``ctx.state`` — l'ultimo stato salvato; ``ctx.now``, ``ctx.notebook``,
  ``ctx.wanted`` (i parametri delle pose), ``ctx.events(kind, since)``;
- ``ctx.event`` — perché la funzione gira, quando non l'ha chiamata nessuno:
  ``{"kind": "wake", "id", "at"}`` per un momento che aspettava, ``{"kind": "turn"}``,
  ``{"kind": "write"}``… ``None`` quando la chiama Jenny o un tasto.

**Cosa torna**: un dizionario JSON, che arriva a chi ha chiamato. Le chiavi
riservate: ``state`` (i campi dichiarati nel blocco ``state`` del manifest: si
salva, ed è quel che leggono bacheca, attese e flussi), ``tell`` (una riga per
Jenny, al turno dopo: ``jenny/apps/tell.py``), ``wants`` (l'elenco intero di quel
che l'app aspetta: ``jenny/apps/wants.py``), ``guide`` (le frasi con cui l'app che
conduce il quaderno dice a Jenny cosa fare adesso), ``answer`` (frasi solo per chi ha
chiamato, in questa risposta) e ``say`` (sveglia Jenny adesso, da una funzione che lei
non ha chiamato); le ultime tre scelgono fra le frasi di ``says``
(``jenny/apps/says.py``). Un rifiuto è ``raise ctx.Refuse("perché")``: non
si salva niente e il testo arriva a chi ha chiamato come errore.

**Una alla volta.** Due funzioni della stessa app nello stesso quaderno non girano
insieme (:func:`serial`): l'orologio, un turno, una scrittura e Jenny possono
chiamarla nello stesso momento, e ognuna legge lo stato, decide e salva — la seconda
salverebbe sopra la prima. Per questo una funzione che un evento fa girare da sola
resta corta: chi aspetta dietro è il turno dell'utente.

**Le scritture sono di una volta sola.** Mentre la funzione gira le sue scritture
stanno in mano a lei (e lei le rilegge); si applicano tutte alla fine, sotto il
lock delle collezioni (``storage.apply_ops``). Una funzione lunga non tiene chiuso
niente, e una che fallisce o rifiuta non lascia metà dei dati.

**La linea di fiducia non è la sandbox** — ``python_exec`` dice da sé di non
esserlo. Il codice gira nello stesso ``PythonNamespace``, con lo scope del
workspace **in sola lettura**: i file non li scrive, i dati passano da ``ctx``.
"""

from __future__ import annotations

import asyncio
import copy
import json
import threading
import uuid
from collections.abc import AsyncIterator, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from loguru import logger

from jenny.apps.data_home import (
    collection_dir,
    lives_in_notebook,
    notebooks_with,
    read_rows,
    readings_dir,
)
from jenny.apps.manifest import (
    CALL_EVENTS,
    ON_WRITE,
    STATE_COLLECTION,
    AppFunction,
    LoadedApp,
    find_app,
    load_app,
    scan_apps,
)
from jenny.apps.summary_view import (
    LATEST_FILE,
    READINGS,
    STATE_FILE,
    read_run_state,
    run_dir,
)
from jenny.utils.path import read_json_dict, write_json

# Le serie di uno stato a chiave: al piu' tante per giro.
MAX_SERIES = 20
# Quante funzioni al piu' in un giro dell'orologio.
MAX_PER_TICK = 12
# Il ricalcolo dopo una scrittura aspetta un attimo: dieci acquisti di fila sono
# un ricalcolo, non dieci.
_DEBOUNCE_S = 1.5
# Quanto può pesare quel che una funzione torna a chi l'ha chiamata.
MAX_RESULT_BYTES = 200 * 1024
# Le chiavi riservate di quel che una funzione torna (``show`` e ``path`` in
# ``path_state``).
STATE_KEY = "state"
TELL_KEY = "tell"
TELL_FILE = "tell.json"
WANTS_KEY = "wants"
GUIDE_KEY = "guide"
SAY_KEY = "say"
ANSWER_KEY = "answer"
GUIDE_FILE = "guide.json"

# Una funzione alla volta per app e quaderno (:func:`serial`). Un lock è del loop che
# l'ha creato: la chiave lo porta, così i test, che ne aprono uno per prova, non ne
# ereditano uno di un loop chiuso.
_serial: dict[tuple[int, str], asyncio.Lock] = {}


@asynccontextmanager
async def serial(workspace: Path, slug: str, notebook: str | None) -> AsyncIterator[None]:
    """Tiene per sé l'app *slug* nel quaderno *notebook* finché una funzione gira e salva."""
    key = (id(asyncio.get_running_loop()), f"{workspace}/{slug}/{notebook or ''}")
    lock = _serial.get(key)
    if lock is None:
        lock = _serial[key] = asyncio.Lock()
    async with lock:
        yield


class Refuse(Exception):  # noqa: N818 — è ``ctx.Refuse``, il nome che scrive chi fa un'app
    """``raise ctx.Refuse("perché")``: la funzione dice no. Niente viene salvato."""


class FunctionError(Exception):
    """Una funzione che non ha dato un risultato: il testo è per chi ha chiamato."""

    def __init__(self, message: str, *, status: str = "error") -> None:
        super().__init__(message)
        self.status = status  # refused | unreachable | error | quarantined | missing_secret


# ── i dati in mano a una funzione ───────────────────────────────────────────


def clock() -> datetime:
    """L'ora di adesso per una funzione che gira. Un nome solo, così chi prova un'app
    che vive di date (un viaggio, un corso) può spostare l'orologio."""
    return datetime.now(timezone.utc)


class Collection:
    """``ctx.data("nome")``: una collezione, letta una volta e scritta alla fine."""

    def __init__(self, name: str, load: Callable[[], list[dict[str, Any]]],
                 locked: str | None) -> None:
        self.name = name
        self._load = load
        self._locked = locked  # perché non si scrive, o None
        self._rows: list[dict[str, Any]] | None = None
        self.ops: list[tuple] = []

    def _all(self) -> list[dict[str, Any]]:
        if self._rows is None:
            self._rows = [dict(r) for r in self._load()]
        return self._rows

    def _write(self, op: tuple) -> None:
        from jenny.apps.storage import replay

        if self._locked:
            raise PermissionError(self._locked)
        self._rows = replay(self._all(), [op])
        self.ops.append(op)

    # leggere
    def all(self) -> list[dict[str, Any]]:  # noqa: A003
        return copy.deepcopy(self._all())

    def get(self, record_id: str) -> dict[str, Any] | None:
        for row in self._all():
            if row.get("id") == record_id:
                return copy.deepcopy(row)
        return None

    def find(self, **where: Any) -> list[dict[str, Any]]:
        return [copy.deepcopy(r) for r in self._all()
                if all(r.get(k) == v for k, v in where.items())]

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.all())

    def __len__(self) -> int:
        return len(self._all())

    # scrivere
    def add(self, record: Mapping[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
        from jenny.apps.storage import new_record

        row = new_record(_plain({**(record or {}), **fields}))
        self._write(("add", row))
        return copy.deepcopy(row)

    def set(self, record_id: str, record: Mapping[str, Any] | None = None,  # noqa: A003
            **fields: Any) -> dict[str, Any]:
        current = self.get(_id(record_id))
        row = {**_plain({**(record or {}), **fields}), "id": record_id}
        row.setdefault("ts", (current or {}).get("ts")
                       or datetime.now(timezone.utc).isoformat(timespec="seconds"))
        self._write(("set", record_id, row))
        return copy.deepcopy(row)

    def update(self, record_id: str, record: Mapping[str, Any] | None = None,
               **fields: Any) -> dict[str, Any]:
        current = self.get(_id(record_id))
        if current is None:
            raise KeyError(f"no record {record_id!r} in {self.name}")
        changes = {k: v for k, v in _plain({**(record or {}), **fields}).items() if k != "id"}
        self._write(("update", record_id, changes))
        return {**current, **copy.deepcopy(changes)}

    def delete(self, record_id: str) -> bool:
        if self.get(_id(record_id)) is None:
            return False
        self._write(("delete", record_id))
        return True

    def replace(self, records: list[Mapping[str, Any]]) -> int:
        """Tutta la collezione in una volta; a chi non ha ``id``/``ts`` si danno."""
        from jenny.apps.storage import new_record

        rows = []
        for item in records:
            row = _plain(dict(item))
            rows.append(row if isinstance(row.get("id"), str) and row["id"]
                        else {**new_record(row), **{k: v for k, v in row.items() if k == "ts"}})
        self._write(("replace", rows))
        return len(rows)


def _id(record_id: Any) -> str:
    if not isinstance(record_id, str) or not record_id:
        raise ValueError("a record id is a non-empty text")
    return record_id


def _plain(value: Any) -> Any:
    """*value* com'è in JSON (una tupla è una lista); ``TypeError`` se non ci sta."""
    return json.loads(json.dumps(value, ensure_ascii=False))


class _NoHttp:
    def __getattr__(self, _name: str) -> Any:
        raise PermissionError("this function does not declare net: add \"net\": true to it "
                              "in app.json, and the hosts in the app's net list")


@dataclass
class AppContext:
    """``ctx``: quel che una funzione riceve."""

    now: str
    notebook: str | None
    state: dict[str, Any] | None
    http: Any
    # La posta dell'utente (``jenny/apps/mail.py``), per una funzione con ``mail``.
    mail: Any = None
    wanted: list[dict[str, Any]] = field(default_factory=list)
    data: Callable[[str], Collection] = field(default=lambda _c: Collection(_c, list, "no data"))
    # Gli eventi del quaderno del giro (``jenny/apps/events.py``): ``events("turn", since)``
    # → ``[{"at": iso}, …]``, dal più vecchio. Vuota per un'app generale.
    events: Callable[..., list[dict[str, str]]] = field(default=lambda _k, _s=None: [])
    # Perché la funzione gira, quando non l'ha chiamata nessuno (un momento che
    # aspettava, un turno, una scrittura); ``None`` se la chiama Jenny o un tasto.
    event: dict[str, Any] | None = None
    # L'orologio dell'utente: ``local`` è adesso com'è sul suo telefono (ISO, senza
    # fuso), ``zone`` il nome del suo fuso, o ``None`` se è quello del sistema. I
    # momenti di ``wants`` sono su quell'orologio: chi li calcola parte da qui.
    local: str = ""
    zone: str | None = None
    # Cosa sa la mappa di un posto che l'app aspetta (``wants``): ``place(nome, vicino
    # a)`` → ``None`` se non è ancora stato cercato, ``{"found": False}`` se la mappa
    # non lo conosce, ``{"found": True, "name", "address", "tz", "kind"}`` se sì.
    place: Callable[..., dict[str, Any] | None] = field(default=lambda name, near=None: None)
    # Un'ora scritta nel fuso di un posto (``place(...)["tz"]``), portata sull'orologio
    # dell'utente: ``to_local("2027-03-12T10:30", "Europe/Lisbon")`` → ``"2027-03-12T11:30"``.
    # Il codice di un'app non ha i fusi: li ha il nocciolo.
    to_local: Callable[..., str] = field(default=lambda at, zone=None: str(at))
    # La lingua dell'utente per quest'app, come codice (``it``, ``en``): quella scelta
    # per l'app nel quaderno (un corso), altrimenti quella di Jenny. Serve alle frasi
    # che l'utente legge senza passare da Jenny — un ``ctx.Refuse`` di ``go_to``, che il
    # foglio del percorso mostra sotto la tappa così com'è.
    language: str = "en"
    Refuse: type = Refuse  # noqa: N815


def _language(workspace: Path, app: LoadedApp, notebook: str | None) -> str:
    """``ctx.language``: la lingua scelta per l'app nel quaderno, o quella di Jenny."""
    from jenny.apps.data_home import user_language

    return user_language(workspace, app, notebook)


# ── i file dello stato ──────────────────────────────────────────────────────

# Lo stato dei giri lo legge anche ``summary_view``, che non può importare
# questo modulo (lo importa lui): la funzione vive là, qui c'è il nome di sempre.
read_state = read_run_state


def write_state(app_dir: Path, state: dict[str, Any]) -> None:
    write_json(run_dir(app_dir) / STATE_FILE, state)


def read_readings(app_dir: Path) -> list[dict[str, Any]]:
    from jenny.apps.storage import read_collection

    try:
        return read_collection(app_dir, READINGS)
    except Exception:  # noqa: BLE001 — una collezione illeggibile e' «nessuno stato»
        return []


def read_tell(folder: Path) -> str:
    """La riga che l'app ha lasciato per Jenny nella cartella *folder* (a forma di app)."""
    value = read_json_dict(run_dir(folder) / TELL_FILE).get("text")
    return value if isinstance(value, str) else ""


def read_guide(folder: Path) -> list[str]:
    """Le frasi con cui l'app che conduce dice a Jenny cosa fare adesso, già rese."""
    lines = read_json_dict(run_dir(folder) / GUIDE_FILE).get("lines")
    return [line for line in lines if isinstance(line, str) and line] \
        if isinstance(lines, list) else []


def _write_guide(folder: Path, lines: list[str], now: datetime, *,
                 journal: bool = False) -> None:
    from jenny.apps.storage import note_write

    path = run_dir(folder) / GUIDE_FILE
    note_write(path, journal)
    if not lines:
        try:
            path.unlink()
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"lines": lines, "at": now.isoformat(timespec="seconds")})


def _write_tell(folder: Path, text: str, now: datetime, *, journal: bool = False) -> None:
    from jenny.apps.storage import note_write
    from jenny.apps.tell import MAX_TELL

    path = run_dir(folder) / TELL_FILE
    note_write(path, journal)
    text = " ".join(text.split())[:MAX_TELL]
    if not text:
        try:
            path.unlink()
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"text": text, "at": now.astimezone(timezone.utc).isoformat(
        timespec="seconds")})


def _series_of(record: Mapping[str, Any], key: str | None) -> str:
    return str(record.get(key, "")) if key else ""


def _same_data(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    skip = {"id", "ts", "_source"}
    return {k: v for k, v in a.items() if k not in skip} == {
        k: v for k, v in b.items() if k not in skip}


async def append_readings(app_dir: Path, values: list[dict[str, Any]], *,
                          key: str | None, now: datetime,
                          journal: bool = False) -> list[dict[str, Any]]:
    """Aggiunge lo stato di un giro alla collezione ``readings`` e compatta.

    Lo stato vive in ``data/readings.jsonl``, una collezione come le altre: lo
    schermo e ``ctx.data("readings")`` lo leggono. Un campo ``rows`` nello storico
    resta solo come **quante righe erano** (l'andamento, le attese e gli eventi
    vivono di quel numero); le righe intere stanno in ``latest.json``, per serie
    quando lo stato ne ha piu' d'una.

    **Uno stato uguale all'ultimo della sua serie non aggiunge una riga**: sposta
    in avanti l'ora di quella. Il dato resta fresco (non diventa «fermo») e la
    collezione non si riempie di copie — un sensore offline letto ogni 15 minuti
    faceva 96 righe identiche al giorno, che il cestino poi contava come dati.

    La collezione si scrive da ``apps/storage`` (:func:`edit_collection`), sotto
    lo stesso lock delle funzioni dell'app.
    """
    from jenny.apps.storage import edit_collection, note_write
    from jenny.board import model
    from jenny.board.micro import _COMPACT_AFTER, _compact

    # In UTC, chiunque chiami: due fusi nello stesso file si ordinano male per chi
    # li legge come testo (lo schermo dell'app, una ``query``).
    stamp = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    d = run_dir(app_dir)
    d.mkdir(parents=True, exist_ok=True)
    records = []
    latest = read_json_dict(d / LATEST_FILE)
    for item in values:
        rows = {k: v for k, v in item.items() if isinstance(v, list)}
        scalars = {k: (len(v) if isinstance(v, list) else v) for k, v in item.items()}
        records.append({"id": uuid.uuid4().hex[:12], "ts": stamp, **scalars})
        if rows:
            if key:
                latest.setdefault("series", {})[_series_of(item, key)] = {"ts": stamp, "rows": rows}
            else:
                latest = {"ts": stamp, "rows": rows}
    if latest:
        note_write(d / LATEST_FILE, journal)
        write_json(d / LATEST_FILE, latest)

    def change(readings: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        last: dict[str, dict[str, Any]] = {}
        for record in readings:
            last[_series_of(record, key)] = record
        fresh: list[dict[str, Any]] = []
        touched = False
        for i, record in enumerate(records):
            prev = last.get(_series_of(record, key))
            if prev is not None and _same_data(prev, record):
                prev["ts"] = stamp
                if "_source" in record:
                    prev["_source"] = record["_source"]
                records[i] = prev
                touched = True
            else:
                fresh.append(record)
        readings = [*readings, *fresh]
        groups: dict[str, list[dict[str, Any]]] = {}
        for record in readings:
            groups.setdefault(_series_of(record, key), []).append(record)
        if len(readings) > _COMPACT_AFTER * max(1, len(groups)):
            kept: list[dict[str, Any]] = []
            for group in groups.values():
                kept.extend(_compact(group, now))
            kept.sort(key=lambda r: model.instant_order(r.get("ts")))
            return kept, False
        return readings, not touched

    await edit_collection(app_dir, READINGS, change, journal=journal)
    return records


def validate_state(spec: dict[str, Any], key: str | None, out: Any) -> list[dict[str, Any]]:
    """Il ``state`` che una funzione torna: un dict, o (con una ``key``) una lista di dict."""
    from jenny.board.micro import MicroError, validate_output

    if key is None:
        if isinstance(out, list):
            raise MicroError("`state` must be one object: this app's state has no `key` "
                             "for series")
        return [validate_output(spec, out)]
    items = out if isinstance(out, list) else [out]
    if len(items) > MAX_SERIES:
        raise MicroError(f"`state` has {len(items)} series: at most {MAX_SERIES}")
    values = [validate_output(spec, item) for item in items]
    seen: set[str] = set()
    for v in values:
        if v[key] in seen:
            raise MicroError(f"`state` has the series {v[key]!r} twice")
        seen.add(v[key])
    return values


def wanted_params(workspace: Path, slug: str,
                  notebook: str | None = None) -> list[dict[str, Any]]:
    """I parametri delle pose di *slug* sulle bacheche (quali sensori servono).

    Con *notebook*, solo le pose di quella bacheca: il giro di un'app di quaderno.
    """
    try:
        from jenny.board.placements import all_placements
    except ImportError:  # pragma: no cover
        return []
    app = find_app(workspace, slug)
    # Uno stato a serie per quaderno (``key: "notebook"``): ogni posa vuole la serie del
    # suo quaderno, anche senza altri parametri.
    by_notebook = bool(app and app.manifest and app.manifest.state_key == "notebook")
    seen: list[dict[str, Any]] = []
    for place in all_placements(workspace):
        if place["app"] != slug or (notebook is not None and place["notebook"] != notebook):
            continue
        params = dict(place["params"] or {})
        if by_notebook:
            params["notebook"] = place["notebook"]
        if params and params not in seen:
            seen.append(params)
    return seen


# ── una chiamata ────────────────────────────────────────────────────────────


@dataclass
class Outcome:
    """Com'è finita una chiamata."""

    status: str  # ok | refused | unreachable | error | quarantined | missing_secret
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    at: str = ""
    # Quel che la funzione ha lasciato da salvare (già controllato).
    states: list[dict[str, Any]] | None = None
    tell: str | None = None
    writes: list[tuple[Path, str, list[tuple]]] = field(default_factory=list)
    # L'elenco di quel che l'app aspetta, la guida per Jenny (frasi rese), e la frase
    # con cui svegliarla adesso (resa; ``ring``: anche di notte).
    wants: list[dict[str, Any]] | None = None
    guide: list[str] | None = None
    say: str | None = None
    ring: bool = False
    # I componenti sulla bacheca e il percorso (``path_state``), già controllati.
    show: list[str] | None = None
    path: dict[str, Any] | None = None
    by: str = ""

    @property
    def wrote(self) -> bool:
        return bool(self.writes) or self.states is not None


_call_pool: ThreadPoolExecutor | None = None
_call_pool_lock = threading.Lock()


def _call_executor() -> ThreadPoolExecutor:
    """Il gruppo delle chiamate di Jenny e dei tasti: una funzione lunga (fino a dieci
    minuti) non toglie un thread ai giri dell'orologio, che hanno il loro
    (``board.micro._executor``), né alla chat."""
    global _call_pool
    if _call_pool is None:
        with _call_pool_lock:
            if _call_pool is None:
                _call_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="appfn")
    return _call_pool


@dataclass
class _Live:
    """Una chiamata che sta girando: per ``/stop``."""

    session: str | None
    ident: list[int | None]
    done: list[bool]
    stopped: bool = False


_live: dict[str, _Live] = {}


def stop_session(session_key: str | None) -> int:
    """Interrompe le funzioni che il turno di *session_key* sta facendo girare."""
    from jenny.agent.tools.python_exec import _interrupt_thread

    count = 0
    for live in list(_live.values()):
        if session_key is not None and live.session == session_key and not live.done[0]:
            live.stopped = True
            _interrupt_thread(live.ident[0])
            count += 1
    return count


_FN_SNIPPET = (
    "try:\n"
    "    _fn_out = _fn_target(ctx, **_fn_params)\n"
    "    _fn_err = None\n"
    "except Exception as _fn_exc:\n"
    "    _fn_out = None\n"
    "    _fn_err = _fn_exc\n"
)


def _http_budget(fn: AppFunction) -> int:
    from jenny.board import micro as mc

    return max(mc.MAX_HTTP_REQUESTS, int(fn.timeout_s / mc.RUN_TIMEOUT_S * mc.MAX_HTTP_REQUESTS))


def _mail_budget(fn: AppFunction) -> int:
    """Quanti comandi al server di posta per chiamata: in proporzione al ``timeout``."""
    from jenny.apps import mail as mail_mod
    from jenny.board import micro as mc

    return max(mail_mod.MAX_COMMANDS,
               int(fn.timeout_s / mc.RUN_TIMEOUT_S * mail_mod.MAX_COMMANDS))


def _place_known(workspace: Path, app: LoadedApp, notebook: str | None, name: Any,
                 near: Any) -> dict[str, Any] | None:
    """``ctx.place``: quel che il registro dei posti dell'app nel quaderno sa di *name*.
    Solo quel che serve a un'app: se c'è, come si chiama lì, e il suo fuso. Mai il punto:
    la zona la fa il nocciolo."""
    from jenny.apps import wants as wants_mod
    from jenny.places import book as places_book
    from jenny.places.names import key_of

    home = readings_dir(workspace, app, notebook) if notebook else None
    if home is None or not isinstance(name, str) or not name.strip():
        return None
    hit = places_book.read(wants_mod.places_home(home)).get(
        key_of(name, near if isinstance(near, str) else None))
    if not isinstance(hit, Mapping):
        return None
    if not places_book.found(hit):
        return {"found": False}
    return {"found": True, "name": str(hit.get("name") or ""),
            "address": str(hit.get("address") or ""), "tz": str(hit.get("tz") or ""),
            "kind": str(hit.get("kind") or "")}


async def call(workspace: Path, app: LoadedApp, fn: AppFunction, params: dict[str, Any], *,
               notebook: str | None = None, now: datetime | None = None,
               data_dir: Path | None = None, unattended: bool = False,
               event: dict[str, Any] | None = None, speaks: bool = False) -> Outcome:
    """Gira la funzione *fn* una volta. **Non scrive niente**: quel che c'è da salvare
    torna nell'esito, e lo salva :func:`save` (chi prova una bozza non lo chiama).

    *data_dir* e' la cartella dell'app da cui ``ctx`` legge, se non e' quella del
    codice: la prova di una bozza legge i dati dell'app vera. *notebook* e' il
    quaderno di un'app di quaderno: i suoi dati, le sue pose. *unattended* sceglie
    il gruppo di thread dell'orologio; *event* è perché gira (``ctx.event``). Con
    *speaks* (o *unattended*) la funzione può svegliare Jenny con ``say``: non l'ha
    chiamata lei.
    """
    from jenny.agent.tools.context import current_request_session_key
    from jenny.agent.tools.python_exec import (
        PythonExecInterrupted,
        _carry_turn_across_thread,
        _interrupt_thread,
        _path_guard_bypass,
    )
    from jenny.apps import keyring, pylib
    from jenny.apps import mail as mail_mod
    from jenny.apps import wants as wants_mod
    from jenny.board import micro as mc
    from jenny.security.workspace_access import build_workspace_scope, enter_workspace_scope

    assert app.manifest is not None and fn.kind == "py"
    manifest = app.manifest
    current = now or clock()
    stamp = current.isoformat(timespec="seconds")
    run_key = f"apps/{app.dir.parent.name}/{app.slug}/{fn.name}"
    if run_key in mc._stuck:
        return Outcome("quarantined", error=f"the last run of {fn.name} never stopped; "
                       "edit the app to retry", at=stamp)
    try:
        code = (app.dir / "run.py").read_text(encoding="utf-8")
    except OSError as exc:
        return Outcome("error", error=f"run.py unreadable: {exc}", at=stamp)
    # I dati dalla cartella dell'app vera (*data_dir*), con le regole del manifest
    # che gira: quali collezioni sono condivise e quali del quaderno.
    source = LoadedApp(app.slug, data_dir or app.dir, manifest)
    in_notebook = lives_in_notebook(app)
    readings = read_rows(workspace, source, STATE_COLLECTION, notebook)
    buffers: dict[str, Collection] = {}

    def data(collection: str) -> Collection:
        name = str(collection)
        if name not in buffers:
            locked = None
            if name not in fn.writes:
                locked = (f"{fn.name} does not declare `{name}` in its writes"
                          if name in manifest.data or name == STATE_COLLECTION
                          else f"`{name}` is not a collection in this app's data")
            buffers[name] = Collection(
                name, lambda: read_rows(workspace, source, name, notebook), locked)
        return buffers[name]

    def events(kind: str, since: str | None = None) -> list[dict[str, str]]:
        from jenny.apps.events import events as read_events

        if not in_notebook:
            return []
        return read_events(workspace, notebook, str(kind), since)

    http: Any = _NoHttp()
    if fn.net:
        http = mc.MicroHttp(manifest.net, secrets=keyring.values_for(workspace, app.slug, manifest),
                            max_requests=_http_budget(fn))
    mail: Any = mail_mod._NoMail()
    if fn.mail:
        mail = mail_mod.MicroMail(keyring.mail_for_run(workspace, app.slug, manifest),
                                  max_commands=_mail_budget(fn))
    user_tz = wants_mod.user_tz()

    def place(name: Any, near: Any = None) -> dict[str, Any] | None:
        return _place_known(workspace, source, notebook if in_notebook else None, name, near)

    def to_local(at: Any, zone: Any = None) -> str:
        there = None
        if isinstance(zone, str) and zone:
            # Gira nel thread della funzione, dentro il confine del workspace: i file dei
            # fusi (``/usr/share/zoneinfo``, ``tzdata``) stanno fuori, e un fuso non ancora
            # in cache non si caricherebbe. Si apre il confine solo per ``ZoneInfo``, con
            # una copia ``str`` esatta del nome (niente metodi dell'app nella finestra);
            # il nome lo valida ``ZoneInfo`` stesso, che rifiuta percorsi.
            key = str.__str__(zone)
            with _path_guard_bypass():
                there = wants_mod._zone(key)
        if there is None:
            return str(at)
        moment = datetime.fromisoformat(str(at)).replace(tzinfo=there)
        return moment.astimezone(user_tz).replace(tzinfo=None).isoformat(timespec="minutes")

    ctx = AppContext(
        to_local=to_local,
        local=current.astimezone(user_tz).replace(tzinfo=None).isoformat(timespec="seconds"),
        zone=getattr(user_tz, "key", None), place=place,
        now=stamp, notebook=notebook if in_notebook else None,
        state=dict(readings[-1]) if readings else None, http=http, mail=mail,
        wanted=wanted_params(workspace, app.slug, notebook if in_notebook else None),
        data=data, events=events, event=dict(event) if event else None,
        language=_language(workspace, app, notebook if in_notebook else None),
    )
    ns = mc._namespace(workspace)
    session = f"appfn:{app.slug}:{uuid.uuid4().hex[:6]}"
    base = str(app.dir)
    ident: list[int | None] = [None]
    done = [False]
    live = _Live(current_request_session_key(), ident, done)
    _live[session] = live

    def _run() -> tuple[str, Any, BaseException | None]:
        ident[0] = threading.get_ident()
        try:
            g = ns._globals_for(session)
            if pylib.has_lib(app.dir):
                g["__builtins__"] = pylib.LibImporter(
                    app.dir, g["__builtins__"], g["__builtins__"]["__import__"]).builtins
            _out, err, _ = ns.execute(code, base, session)
            if "Traceback (most recent call last)" in err:
                return err, None, None
            target = g.get(fn.name)
            if not callable(target):
                return f"run.py does not define `{fn.name}(ctx, ...)`", None, None
            g.update(ctx=ctx, _fn_target=target, _fn_params=dict(params))
            _out2, err2, _ = ns.execute(_FN_SNIPPET, base, session)
            return err2, g.get("_fn_out"), g.get("_fn_err")
        except PythonExecInterrupted:
            return "interrupted", None, None
        finally:
            done[0] = True
            ns.forget_session(session)
            if fn.mail:
                # Le connessioni di posta non sopravvivono alla chiamata.
                mail.close()

    scope = build_workspace_scope(Path(workspace), "restricted").without_write_access()
    with enter_workspace_scope(scope):
        carried = _carry_turn_across_thread(_run)
    loop = asyncio.get_running_loop()
    pool = mc._executor() if unattended else _call_executor()
    try:
        stderr, out, exc = await asyncio.wait_for(
            loop.run_in_executor(pool, carried), timeout=fn.timeout_s)
    except asyncio.TimeoutError:
        if not done[0]:
            _interrupt_thread(ident[0])
            await asyncio.sleep(1.0)
            if not done[0]:
                mc._stuck.add(run_key)
                return Outcome("quarantined", error=f"{fn.name}() did not stop", at=stamp)
        return Outcome("error", error=f"{fn.name}() took longer than {fn.timeout_s:g} s",
                       at=stamp)
    except asyncio.CancelledError:
        # Il turno che l'aveva chiamata è stato fermato (``/stop``): il thread non
        # deve continuare a girare per nessuno. Niente verrà salvato: le scritture
        # erano in mano alla funzione.
        if not done[0]:
            _interrupt_thread(ident[0])
        raise
    finally:
        _live.pop(session, None)
    if live.stopped:
        return Outcome("error", error=f"{fn.name}() was stopped", at=stamp)
    if exc is not None:
        if isinstance(exc, Refuse):
            return Outcome("refused", error=str(exc) or "refused", at=stamp)
        if isinstance(exc, mc.MissingSecretError):
            return Outcome("missing_secret", error=str(exc), at=stamp)
        status = "unreachable" if mc._is_unreachable(exc) else "error"
        return Outcome(status, error=mc._format_error(exc), at=stamp)
    if stderr.strip() and out is None:
        return Outcome("error", error=stderr.strip()[-2000:], at=stamp)
    outcome = _outcome(workspace, app, fn, out, buffers, notebook=notebook, stamp=stamp,
                       unattended=unattended or speaks)
    # Chi ha mosso l'app: Jenny, un tasto (dello schermo, del quaderno), l'app da sé.
    by = (event or {}).get("by")
    outcome.by = by if isinstance(by, str) and by else (
        "app" if unattended or speaks else "jenny")
    return outcome


def _outcome(workspace: Path, app: LoadedApp, fn: AppFunction, out: Any,
             buffers: dict[str, Collection], *, notebook: str | None, stamp: str,
             unattended: bool = False) -> Outcome:
    """Quel che la funzione ha tornato, controllato: il risultato, lo stato, le scritture."""
    from jenny.board.micro import MicroError

    assert app.manifest is not None
    manifest = app.manifest
    if out is None:
        out = {}
    if not isinstance(out, dict):
        return Outcome("error", at=stamp, error=f"{fn.name}() must return a dict (or nothing), "
                       f"got {type(out).__name__}")
    try:
        text = json.dumps(out, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        return Outcome("error", at=stamp, error=f"{fn.name}() returned something that is not "
                       f"JSON: {exc}")
    if len(text.encode("utf-8")) > MAX_RESULT_BYTES:
        return Outcome("error", at=stamp, error=f"{fn.name}() returned over "
                       f"{MAX_RESULT_BYTES // 1024} KB: return less, keep the rest in data")
    result = json.loads(text)
    states = None
    if result.get(STATE_KEY) is not None:
        if manifest.state is None:
            return Outcome("error", at=stamp, error=f"{fn.name}() returned `state`, but app.json "
                           "declares no `state` block (its fields)")
        try:
            states = validate_state(manifest.state, manifest.state_key, result[STATE_KEY])
        except MicroError as err:
            return Outcome("error", at=stamp, error=str(err).replace("run()", "`state`"))
    tell = None
    if TELL_KEY in result:
        raw = result.pop(TELL_KEY)
        if raw is not None and not isinstance(raw, str):
            return Outcome("error", at=stamp, error="`tell` must be a line of text")
        if manifest.goes_out:
            return Outcome("error", at=stamp, error="`tell` is not for an app that goes on the "
                           "network or reads mail: return the text in the result instead")
        tell = raw or ""
    try:
        wants, guide, say, ring = _asks(manifest, fn, result, notebook=notebook,
                                        unattended=unattended)
    except ValueError as err:
        return Outcome("error", at=stamp, error=str(err))
    try:
        show, path_value = _shows(manifest, result, notebook=notebook)
    except ValueError as err:
        return Outcome("error", at=stamp, error=str(err))
    writes: list[tuple[Path, str, list[tuple]]] = []
    for name, buffer in buffers.items():
        if not buffer.ops:
            continue
        folder = collection_dir(workspace, app, name, notebook)
        if folder is None:
            return Outcome("error", at=stamp, error=f"`{name}` is kept per notebook: "
                           f"{fn.name}() can write it only from a notebook")
        writes.append((folder, name, buffer.ops))
    return Outcome("ok", result=result, at=stamp, states=states, tell=tell, writes=writes,
                   wants=wants, guide=guide, say=say, ring=ring, show=show, path=path_value)


def _shows(manifest: Any, result: dict[str, Any], *,
           notebook: str | None) -> tuple[list[str] | None, dict[str, Any] | None]:
    """``show`` e ``path`` di quel che la funzione ha tornato, controllati. Escono da
    *result*: sono per la casa, non per chi ha chiamato."""
    from jenny.apps import path_state

    declared = [c.id for c in manifest.components]
    show = path_value = None
    if path_state.SHOW_KEY in result:
        raw = result.pop(path_state.SHOW_KEY)
        if raw is not None:
            show = path_state.validate_show(raw, declared)
    if path_state.PATH_KEY in result:
        raw = result.pop(path_state.PATH_KEY)
        if raw is not None:
            if not manifest.conducts:
                raise ValueError('`path` is for the app that runs the notebook '
                                 '("conducts": true in app.json)')
            if not notebook:
                raise ValueError("`path` is kept per notebook: return it from a notebook")
            path_value = path_state.validate_path(raw, declared)
    return show, path_value


def _asks(manifest: Any, fn: AppFunction, result: dict[str, Any], *, notebook: str | None,
          unattended: bool) -> tuple[list[dict[str, Any]] | None, list[str] | None,
                                     str | None, bool]:
    """``wants``, ``guide`` e ``say`` di quel che la funzione ha tornato, controllati.

    Escono da *result*: sono per il nocciolo, non per chi ha chiamato — tranne la guida,
    che torna resa, così Jenny legge il passo dopo nella stessa risposta.
    """
    from jenny.apps import says as says_mod
    from jenny.apps import wants as wants_mod
    from jenny.apps.manifest import ON_WAKE

    wants = guide = say = None
    ring = False
    if WANTS_KEY in result:
        raw = result.pop(WANTS_KEY)
        if raw is not None:
            if manifest.lives != "notebook" or not notebook:
                raise ValueError("`wants` is for an app that lives in a notebook")
            wants = wants_mod.validate(raw)
            for want in wants:
                kind = wants_mod.listens(want)
                if not manifest.listening(kind):
                    raise ValueError(
                        f'wants.{want["id"]} needs a function with "on": ["{kind}"]: the '
                        + ("one called when the user gets there" if kind != ON_WAKE
                           else "one called when the moment comes"))
    if GUIDE_KEY in result:
        raw = result.pop(GUIDE_KEY)
        if raw is not None:
            if not manifest.conducts:
                raise ValueError('`guide` is for the app that runs the notebook '
                                 '("conducts": true in app.json)')
            guide = says_mod.render_guide(manifest, raw)
            result[GUIDE_KEY] = list(guide)
    if ANSWER_KEY in result:
        # Frasi di ``says`` per chi ha chiamato, e basta: «salvato, e adesso chiedi
        # questo». Non restano per i turni dopo (quello è la guida), e quando ci sono
        # la guida non torna due volte nella stessa risposta.
        raw = result.pop(ANSWER_KEY)
        if raw is not None:
            result[ANSWER_KEY] = says_mod.render_guide(manifest, raw)
            result.pop(GUIDE_KEY, None)
    if SAY_KEY in result:
        raw = result.pop(SAY_KEY)
        if raw is not None:
            # Resa comunque: una frase che non c'è è un errore del pezzo, chiunque
            # chiami. Ma se ha chiamato Jenny non nasce un turno: è già sveglia, e la
            # frase la legge nella stessa risposta (un arrivo detto a voce passa dalla
            # stessa funzione di uno visto dalla posizione, che parla con ``say``).
            rendered = says_mod.render(manifest, raw)
            if unattended:
                say = rendered
                ring = isinstance(raw, Mapping) and raw.get("ring") is True
            elif ANSWER_KEY not in result:
                result[ANSWER_KEY] = [rendered]
    return wants, guide, say, ring


async def save(workspace: Path, app: LoadedApp, outcome: Outcome, *,
               notebook: str | None = None, now: datetime | None = None,
               max_bytes: int | None = None,
               keep_ids: frozenset[str] = frozenset(), journal: bool = False) -> None:
    """Salva quel che una chiamata riuscita ha lasciato: scritture, stato, riga e guida
    per Jenny, e l'elenco di quel che l'app aspetta (coi job che ne vengono; *keep_ids*
    è il job che sta girando adesso, ``wants.apply``).

    Con *journal* ogni file si annota prima nel registro dell'annulla del turno
    (``storage.note_write``): è una chiamata di Jenny, e torna indietro col suo turno.
    I job no, non sono file: li rimette in pari ``jenny/apps/undone.py`` dopo l'annulla.
    """
    from jenny.apps.storage import DEFAULT_MAX_COLLECTION_BYTES, apply_ops

    assert app.manifest is not None
    if outcome.status != "ok":
        return
    current = now or clock()
    if outcome.writes:
        await apply_ops(outcome.writes, max_bytes=max_bytes or DEFAULT_MAX_COLLECTION_BYTES,
                        journal=journal)
    home = readings_dir(workspace, app, notebook)
    if home is None:
        return
    if outcome.states is not None:
        await append_readings(home, list(outcome.states), key=app.manifest.state_key,
                              now=current, journal=journal)
    if outcome.tell is not None:
        _write_tell(home, outcome.tell, current, journal=journal)
    if outcome.guide is not None:
        _write_guide(home, outcome.guide, current, journal=journal)
    if outcome.wants is not None and notebook:
        from jenny.apps import wants

        wants.store(home, outcome.wants, journal=journal)
        await wants.reconcile(workspace, app, notebook, keep_ids=keep_ids)
    moved = False
    if outcome.show is not None or outcome.path is not None:
        from jenny.apps import path_state

        if outcome.show is not None:
            moved = path_state.store_show(home, outcome.show, journal=journal) or moved
        if outcome.path is not None:
            moved = path_state.store_path(home, outcome.path, by=outcome.by or "app",
                                          now=current, journal=journal) or moved
    if moved and notebook:
        from jenny.board.notify import board_changed

        await board_changed(notebook)


async def check(workspace: Path, app: LoadedApp) -> str | None:
    """Carica ``run.py`` una volta e guarda che ogni funzione dichiarata ci sia.

    Per la prova di una versione nuova (il tool ``app``): un errore di sintassi, un
    import che manca in ``lib/`` o una funzione dichiarata e non scritta si dicono
    subito, non alla prima chiamata. Torna il problema, o ``None``.
    """
    from jenny.agent.tools.python_exec import PythonExecInterrupted, _carry_turn_across_thread
    from jenny.apps import pylib
    from jenny.board import micro as mc
    from jenny.security.workspace_access import build_workspace_scope, enter_workspace_scope

    assert app.manifest is not None
    names = [f.name for f in app.manifest.functions if f.kind == "py"]
    try:
        code = (app.dir / "run.py").read_text(encoding="utf-8")
    except OSError as exc:
        return f"run.py unreadable: {exc}"
    ns = mc._namespace(workspace)
    session = f"appfn:{app.slug}:check:{uuid.uuid4().hex[:6]}"

    def _run() -> str | None:
        try:
            g = ns._globals_for(session)
            if pylib.has_lib(app.dir):
                g["__builtins__"] = pylib.LibImporter(
                    app.dir, g["__builtins__"], g["__builtins__"]["__import__"]).builtins
            _out, err, _ = ns.execute(code, str(app.dir), session)
            if "Traceback (most recent call last)" in err:
                return err.strip()[-2000:]
            missing = [n for n in names if not callable(g.get(n))]
            if missing:
                return ("run.py does not define: " + ", ".join(f"`{n}(ctx, ...)`" for n in missing))
            return None
        except PythonExecInterrupted:
            return "run.py did not finish loading"
        finally:
            ns.forget_session(session)

    scope = build_workspace_scope(Path(workspace), "restricted").without_write_access()
    with enter_workspace_scope(scope):
        carried = _carry_turn_across_thread(_run)
    try:
        return await asyncio.wait_for(
            asyncio.get_running_loop().run_in_executor(mc._executor(), carried),
            timeout=mc.RUN_TIMEOUT_S)
    except asyncio.TimeoutError:
        return f"run.py took longer than {mc.RUN_TIMEOUT_S:.0f} s to load"


# ── le funzioni che girano da sole ──────────────────────────────────────────

# Quale esito di un giro dice lo stato dell'app: il peggiore.
_WORST = ("error", "quarantined", "missing_secret", "unreachable", "refused", "ok")


def _record(app: LoadedApp, fn: AppFunction, outcome: Outcome, now: datetime) -> dict[str, Any]:
    """Scrive com'è andato un giro nello stato dei giri dell'app."""
    from jenny.board.micro import BROKEN_AFTER

    state = read_state(app.dir)
    at = outcome.at or now.isoformat(timespec="seconds")
    state["lastRunAt"] = at
    ran = state.get("ran") if isinstance(state.get("ran"), dict) else {}
    ran[fn.name] = at
    state["ran"] = ran
    if outcome.status in ("ok", "refused"):
        state.update({"status": "ok", "failures": 0, "lastError": "", "lastOkAt": at})
    elif outcome.status in ("unreachable", "quarantined", "missing_secret"):
        state.update({"status": "unreachable" if outcome.status == "missing_secret"
                      else outcome.status, "lastError": outcome.error[:2000]})
    else:
        failures = int(state.get("failures") or 0) + 1
        state.update({
            "status": "broken" if failures >= BROKEN_AFTER else "error",
            "failures": failures,
            "lastError": outcome.error[:2000],
        })
    write_state(app.dir, state)
    return state


def _due(fn: AppFunction, state: dict[str, Any], now: datetime) -> bool:
    from jenny.board.micro import is_due

    if fn.every is None:
        return False
    ran = state.get("ran") if isinstance(state.get("ran"), dict) else {}
    return is_due({"every": fn.every}, {**state, "lastRunAt": ran.get(fn.name)}, now)


def _turn_notebook() -> str | None:
    from jenny.security.workspace_access import current_place

    place = current_place()
    return place.name if place is not None and place.is_notebook else None


async def _run_unattended(workspace: Path, app: LoadedApp, fn: AppFunction, *, now: datetime,
                          live_dir: Path | None, draft: bool,
                          notebook: str | None, event: str | None = None,
                          by: str | None = None) -> dict[str, Any]:
    """Un giro di *fn* senza nessuno che chiami: uno per quaderno per un'app di
    quaderno, ognuno coi suoi dati. La prova di una bozza salva solo lo stato, e
    nella bozza."""
    if not lives_in_notebook(app):
        names: list[str | None] = [None]
    elif notebook is not None:
        names = [notebook]
    elif draft:
        here = _turn_notebook()
        names = [here] if here else notebooks_with(workspace, app.slug)[:1] or [None]
    else:
        names = list(notebooks_with(workspace, app.slug)[:MAX_SERIES]) or [None]
    outcomes: list[Outcome] = []
    for name in names:
        async with serial(workspace, app.slug, name):
            outcome = await call(workspace, app, fn, {}, notebook=name, now=now,
                                 data_dir=live_dir, unattended=True,
                                 event={"kind": event or ("every" if fn.every else "run"),
                                        **({"by": by} if by else {})})
            if outcome.status == "ok":
                try:
                    if draft:
                        if outcome.states is not None:
                            assert app.manifest is not None
                            await append_readings(app.dir, list(outcome.states),
                                                  key=app.manifest.state_key, now=now)
                    else:
                        await save(workspace, app, outcome, notebook=name, now=now)
                except Exception as exc:  # noqa: BLE001 — un salvataggio fallito è un giro fallito
                    outcome = Outcome("error", error=f"could not save: {exc}", at=outcome.at)
        if outcome.status == "ok" and outcome.say and not draft:
            # Fuori dal lock: il turno che nasce chiamerà l'app a sua volta.
            from jenny.apps import voice

            await voice.say(workspace, app, name, outcome.say, ring=outcome.ring)
        outcomes.append(outcome)
    worst = min(outcomes, key=lambda o: _WORST.index(o.status) if o.status in _WORST else 0)
    return _record(app, fn, worst, now)


async def refresh(workspace: Path, slug: str, *, now: datetime | None = None,
                  force: bool = False, app_dir: Path | None = None,
                  notebook: str | None = None, event: str | None = None,
                  unattended: bool = False, by: str | None = None) -> dict[str, Any] | None:
    """Fa girare le funzioni di *slug* che girano da sole e a cui tocca.

    Senza *event*: quelle a orario (``every``) che sono in scadenza — tutte, con
    *force*. Con *event*: quelle che lo ascoltano (``on``). Con *unattended*: tutte
    quelle che girano da sole, a orario o a evento (la prova di una versione nuova,
    il primo giro dopo la pubblicazione). Con *app_dir* gira una **bozza** (la prova
    del tool ``app``), che legge i dati dell'app vera. Torna il nuovo stato dei
    giri, o ``None`` se non è girato niente.
    """
    current = now or clock()
    app = load_app(app_dir) if app_dir is not None else find_app(workspace, slug)
    if app is None or app.broken or app.manifest is None:
        return None
    state = read_state(app.dir)
    if app_dir is None and state.get("status") == "paused" and not force:
        return None
    if unattended:
        # Quelle che il nocciolo chiama per un motivo preciso (un momento arrivato, una
        # versione nuova) non girano «per vedere se vanno»: senza quel motivo non hanno
        # niente da fare. La prova di una bozza sì, le carica e le chiama tutte.
        fns = [f for f in app.manifest.functions if f.unattended
               and (app_dir is not None or runs_alone(f))]
    elif event is not None:
        fns = app.manifest.listening(event)
    else:
        fns = [f for f in app.manifest.functions if f.every is not None
               and (force or app_dir is not None or _due(f, state, current))]
    if not fns:
        return None
    live_dir = None
    if app_dir is not None:
        live = find_app(workspace, slug)
        live_dir = live.dir if live is not None else None
    for fn in fns:
        state = await _run_unattended(workspace, app, fn, now=current, live_dir=live_dir,
                                      draft=app_dir is not None, notebook=notebook,
                                      event=event, by=by)
    if app_dir is None:
        # Il valore della polaroid puo' essere cambiato: la WebUI si rilegge.
        from jenny.apps.notify import data_changed

        await data_changed(slug)
    return state


def runs_alone(fn: AppFunction) -> bool:
    """*fn* gira da sola senza che il nocciolo abbia un motivo preciso per chiamarla:
    a orario, o a un evento del quaderno. Una che ascolta solo ``wake``/``arrive``/
    ``update`` no: senza quel momento non ha niente da fare."""
    return fn.every is not None or any(k not in CALL_EVENTS for k in fn.on)


async def started(workspace: Path, slug: str, notebook: str) -> None:
    """L'app *slug* è appena stata posata sulla bacheca di *notebook*: la funzione che
    ascolta ``start`` gira lì, una volta. È da lì che un'app che conduce dice a Jenny
    cosa fare per primo, e apre la conversazione se vuole (``say``). Un errore si scrive
    nel log: l'app resta posata."""
    from jenny.apps.manifest import ON_START

    app = find_app(workspace, slug)
    if app is None or app.broken or app.manifest is None \
            or not app.manifest.listening(ON_START):
        return
    try:
        await refresh(workspace, slug, force=True, notebook=notebook, event=ON_START)
    except Exception:  # noqa: BLE001
        logger.exception("apps: {} did not start in {}", slug, notebook)


async def updated(workspace: Path, slug: str) -> None:
    """È arrivata una versione nuova di *slug*: il codice è nuovo, i dati sono di prima.

    La funzione che ascolta ``update`` gira una volta per quaderno (porta i dati alla
    forma nuova, ridice cosa aspetta); poi i job dell'app tornano quelli del suo elenco,
    che la funzione ci sia o no. Un errore si scrive nel log: l'app resta aggiornata.
    """
    from jenny.apps import wants
    from jenny.apps.manifest import ON_UPDATE

    app = find_app(workspace, slug)
    if app is None or app.broken or app.manifest is None:
        return
    try:
        if app.manifest.listening(ON_UPDATE):
            await refresh(workspace, slug, force=True, event=ON_UPDATE)
        if lives_in_notebook(app):
            for notebook in notebooks_with(workspace, slug):
                await wants.reconcile(workspace, app, notebook)
    except Exception:  # noqa: BLE001
        logger.exception("apps: {} not brought up to date after its update", slug)


async def run_due(workspace: Path, *, now: datetime | None = None) -> int:
    """Le app con una funzione a orario in scadenza, al piu' :data:`MAX_PER_TICK`.
    Torna quante sono girate."""
    slugs = [a.slug for a in scan_apps(workspace)
             if not a.broken and a.manifest is not None
             and any(f.every is not None for f in a.manifest.functions)]
    if not slugs:
        return 0
    current = now or clock()
    ran = 0
    for start in range(0, len(slugs), 2):
        if ran >= MAX_PER_TICK:
            break
        batch = slugs[start:start + 2]
        results = await asyncio.gather(
            *(refresh(workspace, s, now=current) for s in batch), return_exceptions=True)
        for slug, res in zip(batch, results):
            if isinstance(res, BaseException):
                logger.warning("functions of {} failed to run: {}", slug, res)
            elif res is not None:
                ran += 1
    return ran


# ── dopo una scrittura, dopo un evento ──────────────────────────────────────

_pending: dict[str, asyncio.Task] = {}
_written_by: dict[str, str] = {}


async def _wait(task: asyncio.Task) -> None:
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=_DEBOUNCE_S + 8.0)
    except Exception:  # noqa: BLE001 — chi legge legge comunque, anche senza ricalcolo
        return


async def settle(workspace: Path, slug: str, notebook: str | None = None) -> None:
    """Se un ricalcolo dopo una scrittura è in coda, lo aspetta (al più qualche secondo).

    Chi legge lo stato subito dopo aver scritto deve leggere quello nuovo: il diario di
    «Come sto» salvava un questionario e chiedeva il punteggio nello stesso turno, il
    ricalcolo partiva un attimo dopo (:data:`_DEBOUNCE_S`) e il modello, non trovandolo,
    se lo calcolava da sé (prova su jenny_s22, 02/12/2026).
    """
    prefix = f"{workspace}/{slug}/{notebook or ''}/"
    for key, task in list(_pending.items()):
        if key.startswith(prefix) and not task.done():
            await _wait(task)


async def settle_notebook(workspace: Path, notebook: str) -> None:
    """Aspetta i ricalcoli in coda delle app di *notebook* (al più qualche secondo ciascuno).

    Lo chiama chi costruisce un turno del quaderno: un evento del turno prima
    (``jenny/apps/events.py``) ha fatto partire una funzione, e quel che l'app dice a
    Jenny (``jenny/apps/tell.py``) deve già contarlo.
    """
    marker = f"/{notebook}/"
    for key, task in list(_pending.items()):
        if marker in key and key.startswith(f"{workspace}/") and not task.done():
            await _wait(task)


def schedule(workspace: Path, slug: str, notebook: str | None = None, *,
             event: str = ON_WRITE, delay: float = _DEBOUNCE_S, by: str | None = None) -> bool:
    """È successo *event* per l'app *slug*: le sue funzioni che lo ascoltano girano.

    Un attimo dopo, e una volta sola per una raffica: il valore del portafoglio si
    aggiorna dopo l'acquisto, non dieci volte durante. Per un'app di quaderno, il
    giro del quaderno dove è successo. ``False`` se nessuna funzione ascolta.
    """
    app = find_app(workspace, slug)
    if app is None or app.manifest is None or not app.manifest.listening(event):
        return False
    key = f"{workspace}/{slug}/{notebook or ''}/{event}"
    if by is not None:
        # Chi ha scritto, per la funzione che ricalcola: se in una raffica c'è anche
        # un tasto, vale il tasto (è quello che Jenny non sa).
        _written_by[key] = by if _written_by.get(key) in (None, "jenny") else _written_by[key]
    if key in _pending and not _pending[key].done():
        return True
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False

    async def later() -> None:
        try:
            await asyncio.sleep(max(0.0, delay))
            await refresh(workspace, slug, force=True, notebook=notebook, event=event,
                          by=_written_by.pop(key, None))
        except Exception:  # noqa: BLE001 — un ricalcolo mancato non e' un guasto della scrittura
            logger.exception("apps: functions of {} on {} failed", slug, event)
        finally:
            _pending.pop(key, None)

    _pending[key] = loop.create_task(later())
    return True
