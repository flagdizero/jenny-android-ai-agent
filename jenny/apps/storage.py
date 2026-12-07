"""Storage action executor: typed mutations on JSONL collections in data/.

One collection = one ``<app>/data/<collection>.jsonl`` file. Records carry an
auto-assigned ``id`` (12 hex chars) and ``ts`` (ISO-8601). Appends go through
a per-file asyncio.Lock; rewrites (set/update/delete) are atomic.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from loguru import logger

from jenny.apps.languages import with_language
from jenny.apps.manifest import COLLECTION_RE, AppFunction
from jenny.security.workspace_access import (
    READONLY_TOOL_REFUSAL,
    current_turn_is_readonly,
    current_workspace_scope,
)
from jenny.session.keys import is_project_session_key
from jenny.utils.errors import StatusError
from jenny.utils.path import append_lines_durable, atomic_write, iter_jsonl
from jenny.utils.wiki_paths import is_wiki_root

DEFAULT_QUERY_LIMIT = 200
DEFAULT_MAX_COLLECTION_BYTES = 5_000_000

_LOCKS: dict[str, asyncio.Lock] = {}

# La sezione leggi → scrivi di una collezione, per chi non è sul loop: l'annulla
# gira in un thread e toglie da una collezione le sole righe di un turno
# (:func:`rewrite_records`). Si tiene per il tempo di una lettura e una scrittura,
# mai attraverso un ``await``.
_GATE = threading.Lock()


def note_write(path: Path, journal: bool) -> None:
    """Con *journal*, annota *path* nel registro dell'annulla legato al turno, prima
    di scriverlo. Lo chiede chi scrive per conto di Jenny (``use_app``): quel che
    un'app scrive da sé — a orario, a un evento, da un tasto — è suo e non torna
    indietro col turno."""
    if journal:
        from jenny.security.subagent_policy import journal_touch

        journal_touch(path)


def rewrite_records(path: Path, change: Callable[[list[dict] | None], list[dict]]) -> None:
    """Riscrive una collezione con ``change(record di adesso)``, da un thread.

    Per l'annulla (``agent.write_journal``): lettura e scrittura sotto lo stesso
    cancello di chi scrive dal loop, così un tocco dallo schermo arrivato in
    quell'istante non va perso. *change* riceve ``None`` se il file non c'è; se
    solleva, non si scrive niente.
    """
    with _GATE:
        _rewrite(path, change(_read_records(path) if path.is_file() else None))


class StorageError(StatusError):
    """Structured storage failure; ``status`` maps to an HTTP-ish code."""


def _lock_for(path: Path) -> asyncio.Lock:
    key = str(path)
    lock = _LOCKS.get(key)
    if lock is None:
        lock = _LOCKS[key] = asyncio.Lock()
    return lock


def reset_storage_locks() -> None:
    """Dimentica i lock per-collezione prima di un nuovo event loop.

    Simmetrico a ``config.store.reset_config_store_state``, e per la stessa
    ragione: una ``asyncio.Lock`` si lega al loop la prima volta che qualcuno ci
    si accoda, e il gateway riparte apposta nello stesso processo (retry di
    ``run_gateway``). Da quel momento ogni append conteso su quella collezione
    solleva ``RuntimeError: ... is bound to a different event loop``. Va
    chiamata da ``android_entry.run_gateway`` accanto agli altri ``reset_*``.
    """
    _LOCKS.clear()


def _collection_path(app_dir: Path, collection: str) -> Path:
    if not COLLECTION_RE.match(collection):
        raise StorageError(f"invalid collection name '{collection}'")
    return app_dir / "data" / f"{collection}.jsonl"


def _read_records(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    bad: list[str] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        records = list(iter_jsonl(f, on_bad=bad.append))
    if bad:
        logger.warning("Skipped {} corrupt line(s) in {}", len(bad), path)
    return records


def read_collection(app_dir: Path, collection: str, language: str | None = None) -> list[dict]:
    """I record di una collezione, nell'ordine in cui sono stati scritti.

    Lettura pubblica e senza lock, per chi guarda i dati di un'app senza
    passare da un'azione: la sezione compatta della bacheca
    (``jenny/board/sections.py``). Le scritture sono append di righe intere, e
    una riga a metà si salta come una corrotta. Con il set della lingua dell'app,
    se ne porta uno (``jenny/apps/languages.py``): *language*, o quella di partenza.
    """
    return with_language(app_dir, collection, _read_records(_collection_path(app_dir, collection)),
                         language)


def _check_size(path: Path, max_bytes: int) -> None:
    if path.is_file() and path.stat().st_size >= max_bytes:
        raise StorageError(
            f"collection '{path.stem}' exceeds the {max_bytes} byte limit", status=413
        )


def _new_record(params: dict) -> dict:
    record = {k: v for k, v in params.items() if k != "id"}
    return {
        "id": secrets.token_hex(6),
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **record,
    }


# Le op che cambiano il contenuto di una collezione. ``query`` non c'e' apposta:
# una mini-app deve poter ancora *mostrare* i suoi dati.
_MUTATING_OPS = frozenset({"add", "set", "update", "delete"})

def _in_a_project(app_dir: Path) -> bool:
    """Se il turno in corso e' la conversazione di un progetto.

    **Due sorgenti in OR, perche' nessuna delle due copre tutti i chiamanti.**
    Prima era solo la seconda, e la seconda da sola risponde a una domanda di
    filesystem al posto di una domanda sul turno (T4.9, 23/08):

    1. **La chiave del turno.** E' quel che *definisce* una sessione-progetto —
       ``WorkspaceScopeResolver.for_project`` deduce la cartella da lei — quindi
       e' la risposta autorevole quando c'e'. Copre il caso che la sola forma
       della cartella sbaglia: un progetto la cui **cartella manca**.
       ``for_project`` tiene di proposito il percorso che non esiste (le
       scritture falliscono, ma il lavoro non finisce nel workspace personale),
       e una cartella che non esiste non contiene ``wiki/``: il gate si apriva, e
       i dati personali delle mini-app tornavano scrivibili da dentro un
       progetto.
    2. **La forma della cartella dello scope.** Resta perche' la chiave non c'e'
       sempre: il subagent non ne ha una di progetto (la sua e'
       ``subagent:<lineage>``) ma **eredita lo scope**, e le route HTTP delle
       mini-app non hanno nessun turno. E' l'unico segnale che hanno.

    In OR e non in "una vince sull'altra": due segnali parziali su una chiusura
    si compongono chiudendo. Il caso che *apre* e' il terzo ramo — l'app vive
    **dentro** la radice del turno — che non e' un'eccezione ma la domanda del
    confine di scrittura: se ``app_dir`` sta dentro quel che questo turno puo'
    cambiare, non c'e' niente da rifiutare. E' anche quel che evita il rifiuto
    assurdo del caso opposto: un workspace personale che un giorno si trovasse un
    ``wiki/`` in radice diventerebbe "un progetto" per la sola forma, e
    rifiuterebbe *ogni* scrittura personale sulle mini-app.
    """
    # Import dentro la funzione: ``jenny.apps`` sotto ``jenny.agent`` e' una
    # dipendenza che esiste gia' (``executor.py`` importa ``agent.tools.base``),
    # ma questo modulo lo caricano anche le route HTTP delle mini-app, che di
    # ``agent`` non hanno bisogno — e il gateway lo importa all'avvio.
    from jenny.agent.tools.context import current_request_session_key

    if is_project_session_key(current_request_session_key() or ""):
        return True
    scope = current_workspace_scope()
    if scope is None:
        return False
    # ``write_root()`` e non ``project_path``: dal passo T4.4 la radice scrivibile
    # del turno la dice un solo metodo. Risolto da entrambi i lati perche' su
    # Android la dir dati e' raggiungibile con due nomi e ``parents`` confronta
    # per componenti, non per inode (v. il difetto del 23/08 nel giardiniere).
    root = scope.write_root()
    if root in app_dir.resolve(strict=False).parents:
        return False
    return is_wiki_root(root)


def _dump(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False)


def _rewrite(path: Path, records: list[dict]) -> None:
    content = "".join(_dump(r) + "\n" for r in records)
    atomic_write(path, content)


async def edit_collection(
    app_dir: Path,
    collection: str,
    change: Callable[[list[dict]], tuple[list[dict], bool]],
    *,
    journal: bool = False,
) -> list[dict]:
    """Legge, cambia e scrive una collezione sotto il lock delle azioni dell'app.

    Per chi scrive i dati di un'app senza passare da una funzione dei dati: lo stato
    (``jenny/apps/functions.py``), che fino al 02/11/2026 riscriveva
    ``readings.jsonl`` per conto suo, fuori da questo lock. *change* riceve i
    record e torna quelli nuovi, piu' se sono **solo cresciuti in coda**: allora
    si aggiungono le righe nuove, altrimenti il file si riscrive intero. Torna i
    record dopo il cambio. *journal*: :func:`note_write`.
    """
    path = _collection_path(app_dir, collection)
    async with _lock_for(path):
        with _GATE:
            note_write(path, journal)
            records = _read_records(path)
            before = len(records)
            after, grown = change(records)
            path.parent.mkdir(parents=True, exist_ok=True)
            if not grown:
                _rewrite(path, after)
            elif len(after) > before:
                append_lines_durable(
                    path, [_dump(r) for r in after[before:]], tolerate_fsync_error=True
                )
            return after


def check_may_write(app_dir: Path) -> None:
    """Le due chiusure di una scrittura sui dati di un'app; :class:`StorageError` se una vale.

    La sola lettura del turno e la regola «le app sono personali» (da un quaderno si
    scrive solo un'app posata lì: ``jenny/apps/permissions.py``). Vale per le funzioni
    sui dati e per una funzione Python che dichiara ``writes``, prima che giri.
    """
    if current_turn_is_readonly():
        raise StorageError(READONLY_TOOL_REFUSAL)
    from jenny.apps.permissions import write_refusal

    refusal = write_refusal(app_dir)
    if refusal is not None:
        raise StorageError(refusal)


def new_record(fields: dict) -> dict:
    """Un record nuovo coi suoi ``id`` e ``ts``, pronto da scrivere."""
    return _new_record(fields)


def replay(records: list[dict], ops: list[tuple]) -> list[dict]:
    """Applica *ops* a *records*: le scritture di una funzione, nell'ordine in cui le ha fatte.

    ``("add", record)``, ``("set", id, record)``, ``("update", id, fields)``,
    ``("delete", id)``, ``("replace", records)``. Un ``update`` o un ``delete`` di un
    record che nel frattempo non c'è più non fa niente: chi l'ha tolto ha deciso dopo.
    """
    out = list(records)
    for op in ops:
        kind = op[0]
        if kind == "add":
            out.append(op[1])
        elif kind == "replace":
            out = [dict(r) for r in op[1]]
        elif kind == "set":
            for i, record in enumerate(out):
                if _same_record(record, op[1]):
                    out[i] = op[2]
                    break
            else:
                out.append(op[2])
        elif kind == "update":
            for i, record in enumerate(out):
                if _same_record(record, op[1]):
                    out[i] = {**record, **op[2]}
                    break
        elif kind == "delete":
            out = [r for r in out if not _same_record(r, op[1])]
    return out


async def apply_ops(
    writes: list[tuple[Path, str, list[tuple]]],
    *,
    max_bytes: int = DEFAULT_MAX_COLLECTION_BYTES,
    journal: bool = False,
) -> None:
    """Scrive in una volta le scritture che una funzione ha tenuto in mano.

    *writes* sono ``(cartella, collezione, ops)``. Le dimensioni si controllano
    prima di toccare un file, così un rifiuto non lascia metà dei dati; poi ogni
    collezione si rilegge e si riscrive sotto il suo lock (le ops si riapplicano
    ai record di adesso: una scrittura arrivata mentre la funzione girava resta).
    """
    for folder, collection, _ops in writes:
        _check_size(_collection_path(folder, collection), max_bytes)
    for folder, collection, ops in sorted(writes, key=lambda w: (str(w[0]), w[1])):
        only_adds = all(op[0] == "add" for op in ops)
        await edit_collection(
            folder, collection,
            lambda records, ops=ops, grown=only_adds: (replay(records, ops), grown),
            journal=journal,
        )


def _require_id(params: dict) -> str:
    record_id = params.get("id")
    if not isinstance(record_id, str) or not record_id:
        raise StorageError("'id' parameter is required for this operation")
    return record_id


def _same_record(record: dict, record_id: str) -> bool:
    """Il record che un ``set``/``update``/``delete`` tocca: per id. I dati di due
    quaderni stanno in due file (``jenny/apps/data_home.py``), non in righe diverse."""
    return record.get("id") == record_id


async def execute_data_function(
    app_dir: Path,
    action: AppFunction,
    params: dict,
    *,
    max_bytes: int = DEFAULT_MAX_COLLECTION_BYTES,
    read_only: bool = False,
    language: str | None = None,
    journal: bool = False,
) -> dict:
    """Execute one storage op; returns a JSON-safe result dict.

    *app_dir* is the folder that holds the collection (``data_home.collection_dir``):
    the app's own, or the app's folder inside a notebook. *read_only* refuses every
    write: what a notebook app ships is the same for every notebook. *language* is the
    set a query merges (``jenny/apps/languages.py``), the starting one when ``None``.
    *journal*: a write Jenny asked for goes into the turn's undo (:func:`note_write`).
    """
    assert action.collection is not None and action.op is not None
    if read_only and action.op in _MUTATING_OPS:
        raise StorageError(
            f"collection '{action.collection}' comes with the app and is the same in every "
            "notebook: it cannot be changed", status=403)
    # Due chiusure, e sono regole diverse. ``query`` passa in entrambe: una
    # mini-app deve poter *mostrare* i suoi dati sempre.
    #
    # 1. Sola lettura (passo 4): questo turno non cambia niente sul telefono.
    # 2. Progetto (passo 6): **le app sono personali** — deciso il 22/08.
    #    ``app_dir`` viene dalla radice dell'installazione e non da quella del
    #    turno, quindi il confine di scrittura non la vedeva passare: il 22/08
    #    la Todo personale e' stata aggiornata da dentro un progetto, mentre il
    #    prompt di quel progetto diceva «scrivi solo dentro questa cartella».
    #    L'alternativa era dichiarare le app condivise e spendere una riga di
    #    prompt a ogni turno per l'eccezione; una Todo per progetto darebbe
    #    sette liste vuote invece di quella che usi.
    #    Dal 06/10/2026 con un'eccezione: un'app **posata** sulla bacheca di
    #    quel quaderno si scrive da li' (``jenny/apps/permissions.py``).
    if action.op in _MUTATING_OPS:
        check_may_write(app_dir)
    path = _collection_path(app_dir, action.collection)

    async with _lock_for(path):
        with _GATE:
            if action.op in _MUTATING_OPS:
                note_write(path, journal)
            if action.op == "add":
                _check_size(path, max_bytes)
                record = _new_record(params)
                path.parent.mkdir(parents=True, exist_ok=True)
                # La coda rotta di un append interrotto la chiude
                # ``append_lines_durable``; un fsync fallito non fa fallire l'azione.
                append_lines_durable(path, [_dump(record)], tolerate_fsync_error=True)
                return {"ok": True, "record": record}

            if action.op == "query":
                filters = {k: v for k, v in params.items() if k != "limit"}
                limit = params.get("limit")
                if not isinstance(limit, int) or limit <= 0:
                    limit = DEFAULT_QUERY_LIMIT
                # La lingua si unisce qui e mai nelle riscritture qui sotto: il set
                # non finisce dentro il file dei dati.
                records = with_language(app_dir, action.collection, _read_records(path), language)
                matched = [
                    r for r in records
                    if all(r.get(k) == v for k, v in filters.items())
                ]
                return {"ok": True, "records": matched[:limit], "count": len(matched)}

            if action.op == "set":
                _check_size(path, max_bytes)
                record_id = _require_id(params)
                records = _read_records(path)
                replacement = {**{k: v for k, v in params.items() if k != "id"}, "id": record_id}
                for i, record in enumerate(records):
                    if _same_record(record, record_id):
                        replacement.setdefault("ts", record.get("ts"))
                        records[i] = replacement
                        break
                else:
                    replacement.setdefault(
                        "ts", datetime.now(timezone.utc).isoformat(timespec="seconds")
                    )
                    records.append(replacement)
                _rewrite(path, records)
                return {"ok": True, "record": replacement}

            if action.op == "update":
                # Come ``set``: senza, aggiornare lo stesso record con un campo
                # sempre piu' grande faceva crescere la collezione senza tetto.
                _check_size(path, max_bytes)
                record_id = _require_id(params)
                records = _read_records(path)
                for i, record in enumerate(records):
                    if _same_record(record, record_id):
                        updated = {**record, **{k: v for k, v in params.items() if k != "id"}}
                        records[i] = updated
                        _rewrite(path, records)
                        return {"ok": True, "record": updated}
                raise StorageError(f"record '{record_id}' not found", status=404)

            if action.op == "delete":
                record_id = _require_id(params)
                records = _read_records(path)
                remaining = [r for r in records if not _same_record(r, record_id)]
                if len(remaining) == len(records):
                    raise StorageError(f"record '{record_id}' not found", status=404)
                _rewrite(path, remaining)
                return {"ok": True, "deleted": record_id}

    raise StorageError(f"unknown storage op '{action.op}'")
