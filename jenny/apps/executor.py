"""La porta unica da cui si chiama una funzione di un'app.

Da qui passano Jenny (``use_app``), i tasti dello schermo e della bacheca (la
rotta ``/api/apps/<slug>/actions/<nome>``) e i flussi: si trova l'app, si
controllano i parametri contro il manifest, si applicano le regole di chi può
cambiare cosa, e la funzione gira — una già pronta sui dati
(``jenny/apps/storage.py``) o una Python (``jenny/apps/functions.py``).
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from loguru import logger

from jenny.agent.tools.base import Schema
from jenny.apps.data_home import collection_dir, language_of, lives_in_notebook
from jenny.apps.manifest import (
    GO_TO_FN,
    KIND_HERE,
    ON_ARRIVE,
    ON_WRITE,
    AppFunction,
    LoadedApp,
    find_app,
    function_param_schema,
)
from jenny.apps.storage import (
    DEFAULT_MAX_COLLECTION_BYTES,
    StorageError,
    check_may_write,
    execute_data_function,
)
from jenny.security.workspace_access import READONLY_TOOL_REFUSAL, current_turn_is_readonly
from jenny.utils.errors import StatusError

# Chi chiama una funzione: Jenny in un turno, un tasto dello schermo, o il quaderno
# (l'utente che sceglie una tappa nel foglio del percorso: ``go_to``).
BY_JENNY = "jenny"
BY_SCREEN = "screen"
BY_NOTEBOOK = "notebook"
# L'utente, con la nota rapida dal polso (``jenny/runtime/wear_note.py``): un suo
# gesto come un tasto, quindi senza journal di annullamento.
BY_WATCH = "watch"


class AppFunctionError(StatusError):
    """Structured failure of a function call; ``status`` maps to an HTTP-ish code."""


# Come un esito di ``functions.call`` diventa un errore per chi ha chiamato.
_STATUS = {"refused": 422, "unreachable": 502, "missing_secret": 424, "quarantined": 409,
           "error": 500}


def not_in_a_notebook(workspace: Path, slug: str) -> str:
    """Il rifiuto per una funzione di un'app di quaderno chiamata fuori da un quaderno (la
    chat personale, lo schermo aperto da fuori), con i quaderni dove l'app è posata."""
    try:
        from jenny.board.placements import all_placements

        where = sorted({p["notebook"] for p in all_placements(workspace) if p["app"] == slug})
    except Exception:  # noqa: BLE001 — il rifiuto resta leggibile anche senza l'elenco
        where = []
    tail = (f" It is placed in: {', '.join(where)}." if where
            else " It is not placed on any notebook's board yet: place it on one first.")
    return (f"The app '{slug}' lives in a notebook: use it from the chat or the board "
            f"of a notebook where it is placed, never from outside one.{tail}")


def placed_in(workspace: Path, slug: str, notebook: str | None) -> bool:
    """*slug* è posata sulla bacheca del quaderno *notebook*."""
    from jenny.apps.data_home import notebook_root
    from jenny.board.placements import placed_slugs

    root = notebook_root(workspace, notebook or "")
    return root is not None and slug in placed_slugs(root)


def resolve_function(app: LoadedApp, name: str) -> AppFunction:
    """Find one function in a loaded app; raises AppFunctionError."""
    if app.broken or app.manifest is None:
        raise AppFunctionError(f"app '{app.slug}' is broken: {app.error}", status=409)
    fn = app.manifest.function(name)
    if fn is None:
        raise AppFunctionError(f"app '{app.slug}' has no function '{name}'", status=404)
    return fn


def as_meant(value: object, schema: object) -> object:
    """Un nome solo dove la funzione vuole una lista di nomi diventa la lista di quel nome.

    «where: "Lisbon"» invece di «["Lisbon"]» è lo sbaglio che un modello fa più spesso
    con una funzione d'app (visto sul telefono il 03/12/2026: una chiamata rifiutata a
    conversazione), e il rifiuto gli costava un giro per riscrivere la stessa cosa. Solo
    questo: un testo con una virgola potrebbe essere due nomi, e resta un rifiuto che lo
    dice; un numero scritto come testo resta un errore.
    """
    if not isinstance(schema, dict):
        return value
    kind = schema.get("type")
    items = schema.get("items")
    if kind == "array":
        if isinstance(value, str) and isinstance(items, dict) \
                and items.get("type") == "string" and value.strip() and "," not in value:
            return [value]
        if isinstance(value, list):
            return [as_meant(item, items) for item in value]
    elif kind == "object" and isinstance(value, dict):
        props = schema.get("properties")
        if isinstance(props, dict):
            return {key: as_meant(item, props.get(key)) for key, item in value.items()}
    return value


def validate_params(fn: AppFunction, params: dict) -> None:
    """Validate params against the function's JSON Schema; raises AppFunctionError."""
    if not isinstance(params, dict):
        raise AppFunctionError("params must be a JSON object")
    schema = function_param_schema(fn)
    errors = Schema.validate_json_schema_value(params, schema)
    # The shared validator ignores additionalProperties; the params of a data
    # function become record fields, so undeclared keys must not slip through.
    unknown = sorted(set(params) - set(schema["properties"]))
    if unknown:
        errors = list(errors) + [f"unknown params: {', '.join(unknown)}"]
    if errors:
        raise AppFunctionError("invalid params: " + "; ".join(errors))


def _after_write(workspace: Path, slug: str, notebook: str | None, by: str) -> bool:
    """I dati sono cambiati: le funzioni che ascoltano ``write`` ricalcolano, e sanno chi
    ha scritto (*by*). ``False`` se nessuna ascolta (allora l'avviso alla WebUI parte
    subito)."""
    from jenny.apps.functions import schedule

    return schedule(workspace, slug, notebook, event=ON_WRITE, by=by)


def _check_may_act(app: LoadedApp, fn: AppFunction) -> None:
    """La sola lettura del turno e la regola della posa, per una funzione che cambia
    qualcosa: i dati dell'app, o — in rete — un dispositivo o un server."""
    if not fn.acts:
        return
    # Chiesto qui per nome, prima della regola della posa: una funzione che manda
    # fuori (apri l'acqua, accendi) non tocca nessun file, e in sola lettura non parte.
    if current_turn_is_readonly():
        raise AppFunctionError(READONLY_TOOL_REFUSAL, status=403)
    try:
        check_may_write(app.dir)
    except StorageError as exc:
        raise AppFunctionError(str(exc), status=403) from exc


# Le funzioni partite in background e non ancora finite, per id.
_background: dict[str, asyncio.Task] = {}


async def call_function(
    workspace: Path,
    slug: str,
    name: str,
    params: dict,
    *,
    max_collection_bytes: int = DEFAULT_MAX_COLLECTION_BYTES,
    notebook: str | None = None,
    by: str = BY_SCREEN,
) -> dict:
    """Call one function of one app; returns a JSON-safe result dict.

    A write tells the WebUI (``jenny/apps/notify.py``), whoever made it. *by* is who
    calls: Jenny in a turn (``use_app``), or a button of the screen or of the board.
    The app's code reads it in ``ctx.event`` — a button pressed is something the app
    may want to tell Jenny about (``say``); what Jenny did herself, she knows.

    Raises AppFunctionError with a readable message and an HTTP-ish status on
    any failure. Never half-executes: validation happens before anything runs,
    and a Python function's writes land together at its end, or not at all.
    """
    app = find_app(workspace, slug)
    if app is None:
        raise AppFunctionError(f"app '{slug}' not found", status=404)
    fn = resolve_function(app, name)
    if fn.name == GO_TO_FN and app.manifest is not None and app.manifest.conducts \
            and by != BY_NOTEBOOK:
        # Cambiare tappa a mano è dell'utente, dal foglio del percorso del quaderno:
        # Jenny va avanti con le funzioni dell'app, che sanno perché.
        raise AppFunctionError(
            "go_to is for the user, from the notebook's path sheet: move the notebook on "
            "with the app's own functions", status=403)
    in_notebook = lives_in_notebook(app)
    if isinstance(params, dict):
        params = dict(as_meant(params, function_param_schema(fn)))  # type: ignore[call-overload]
    validate_params(fn, params)
    if fn.kind == KIND_HERE and in_notebook and not notebook:
        notebook = _notebook_said(workspace, app, params)
    if in_notebook and not placed_in(workspace, app.slug, notebook):
        # Anche per leggere quel che arriva con l'app: fuori dai quaderni dove è posata
        # un'app di quaderno non si usa.
        raise AppFunctionError(not_in_a_notebook(workspace, app.slug), status=409)
    where = notebook if in_notebook else None
    assert app.manifest is not None
    if fn.kind == "data":
        return await _call_data(workspace, app, fn, params, where,
                                max_bytes=max_collection_bytes, by=by)
    if fn.kind == KIND_HERE:
        return await _said_here(workspace, app, params, where,
                                max_bytes=max_collection_bytes, by=by)
    _check_may_act(app, fn)
    if fn.background:
        return _start_background(workspace, app, fn, params, where,
                                 max_bytes=max_collection_bytes, by=by)
    return await _call_python(workspace, app, fn, params, where,
                              max_bytes=max_collection_bytes, by=by,
                              journal=by == BY_JENNY)


async def _call_data(workspace: Path, app: LoadedApp, fn: AppFunction, params: dict,
                     notebook: str | None, *, max_bytes: int, by: str = BY_SCREEN) -> dict:
    assert fn.collection is not None and app.manifest is not None
    folder = collection_dir(workspace, app, fn.collection, notebook)
    if folder is None:
        raise AppFunctionError(f"the notebook {notebook!r} does not exist", status=404)
    shared = folder == app.dir and lives_in_notebook(app)
    try:
        if fn.op == "query":
            # Una lettura subito dopo una scrittura aspetta il ricalcolo in coda.
            from jenny.apps.functions import settle

            await settle(workspace, app.slug, notebook)
        result = await execute_data_function(
            folder, fn, params, max_bytes=max_bytes, read_only=shared,
            language=(language_of(workspace, app, notebook)
                      if fn.op == "query" and folder == app.dir else None),
            journal=by == BY_JENNY,
        )
    except StorageError as exc:
        raise AppFunctionError(str(exc), status=exc.status) from exc
    if fn.op != "query" and not _after_write(workspace, app.slug, notebook, by):
        # Nessuna funzione ricalcola: il riassunto si legge dai dati, e la
        # polaroid e lo schermo aperto possono rileggersi subito. Altrimenti
        # l'avviso parte dopo il ricalcolo (``functions.refresh``).
        from jenny.apps.notify import data_changed

        await data_changed(app.slug)
    return result


def _notebook_said(workspace: Path, app: LoadedApp, params: dict) -> str:
    """«Sono qui» detto fuori dai quaderni: in quale quaderno l'app aspetta lì.

    Chi è in giro parla con la mascotte o risponde a una notifica, e arriva nella chat
    personale: «siamo al mercato» detto lì deve raggiungere l'app del quaderno che lo
    aspetta al mercato (``tell.personal_lines`` dice a Jenny dove). Il quaderno lo trova
    il nome del posto; se due quaderni aspettano lì, lo dice chi chiama (``notebook``).
    """
    import json

    from jenny.apps import wants
    from jenny.apps.data_home import notebooks_with, readings_dir

    place, asked = params.get("place"), params.get("notebook")
    waits: dict[str, list[dict]] = {}
    for name in notebooks_with(workspace, app.slug):
        home = readings_dir(workspace, app, name)
        if home is None or not placed_in(workspace, app.slug, name):
            continue
        there = wants.waiting(wants.read(home), armed_only=False)
        if there:
            waits[name] = there
    if isinstance(asked, str) and asked.strip():
        waits = {name: there for name, there in waits.items() if name == asked.strip()}
    if not waits:
        raise AppFunctionError(
            "Nothing to do: the app is not waiting for the user anywhere now. Help them "
            "with what they ask.", status=409)
    hits = [name for name, there in waits.items() if wants.match_place(there, place)]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise AppFunctionError(
            f"The app waits at {json.dumps(place, ensure_ascii=False)} in more than one "
            f"notebook: {json.dumps(hits, ensure_ascii=False)}. Ask the user which one, "
            "then call again with `notebook`.", status=409)
    names = {name: list(dict.fromkeys(w["place"] for w in there))
             for name, there in waits.items()}
    raise AppFunctionError(
        f"No place the app waits at matches {json.dumps(place, ensure_ascii=False)}. It "
        f"waits for the user at (by notebook): {json.dumps(names, ensure_ascii=False)}. If "
        "they are at one of those, call again with that name exactly; otherwise just help "
        "them.", status=409)


async def _said_here(workspace: Path, app: LoadedApp, params: dict, notebook: str | None,
                     *, max_bytes: int, by: str) -> dict:
    """«Sono qui»: l'utente dice di essere in un posto dove l'app lo aspetta.

    La mappa dà un punto solo per un posto intero, e un arrivo può sfuggire alla
    posizione: questa è la rete. Il nocciolo trova la voce per nome
    (``wants.match_place``) e chiama la funzione che ascolta ``arrive`` come avrebbe
    fatto vedendo l'arrivo, con ``ctx.event["said"]``; la voce risulta suonata, e la
    sua zona se ne va. Da Jenny (``use_app``) la risposta è quel che la funzione le dice;
    dal tasto del foglio dei luoghi la funzione può svegliarla (``say``).
    """
    import json

    from jenny.apps import wants
    from jenny.apps.data_home import readings_dir

    assert app.manifest is not None
    listener = app.manifest.listening(ON_ARRIVE)[0]
    home = readings_dir(workspace, app, notebook)
    data = wants.read(home) if home is not None else {"wants": [], "fired": {}}
    waits = wants.waiting(data, armed_only=False)
    place = params.get("place")
    hit = wants.match_place(waits, place)
    if not hit:
        names = list(dict.fromkeys(w["place"] for w in waits))
        if not names:
            raise AppFunctionError(
                "Nothing to do: the app is not waiting for the user anywhere now. Help "
                "them with what they ask.", status=409)
        raise AppFunctionError(
            f"No place the app waits at matches {json.dumps(place, ensure_ascii=False)}. It "
            f"waits for the user at: {json.dumps(names, ensure_ascii=False)}. If they are "
            "at one of those, call again with that name exactly; otherwise just help them.",
            status=409)
    event = {"kind": ON_ARRIVE, "id": hit[0]["id"], "place": hit[0]["place"],
             "near": hit[0].get("near") or "", "said": True, "by": by,
             "also": [{"id": w["id"], "place": w["place"]} for w in hit[1:]]}
    return await _call_python(workspace, app, listener, {}, notebook, max_bytes=max_bytes,
                              by=by, event=event, seen=tuple(w["id"] for w in hit),
                              journal=by == BY_JENNY)


async def _call_python(workspace: Path, app: LoadedApp, fn: AppFunction, params: dict,
                       notebook: str | None, *, max_bytes: int, by: str = BY_SCREEN,
                       event: dict | None = None, seen: tuple[str, ...] = (),
                       journal: bool = False) -> dict:
    """*event* e *seen*: una chiamata che porta un fatto suo (un arrivo detto a voce) al
    posto di «un tasto premuto», e le voci di ``wants`` che con lei risultano suonate.
    *journal*: quel che salva entra nell'annulla del turno — solo per una chiamata di
    Jenny che finisce dentro il suo turno (mai una ``background``, che salva dopo)."""
    from jenny.apps import functions, wants
    from jenny.apps.data_home import readings_dir

    # Un tasto premuto non è Jenny: la funzione lo sa (``ctx.event``) e può svegliarla.
    pressed = by != BY_JENNY
    if event is None and pressed:
        event = {"kind": "call", "by": by}
    async with functions.serial(workspace, app.slug, notebook):
        if seen:
            # Mentre si aspettava il turno, la posizione può averlo già detto all'app.
            home = readings_dir(workspace, app, notebook)
            still = {w["id"] for w in wants.waiting(wants.read(home), armed_only=False)} \
                if home is not None else set()
            if not still.intersection(seen):
                raise AppFunctionError(
                    "Nothing to do: the app already knows the user is there.", status=409)
        outcome = await functions.call(workspace, app, fn, params, notebook=notebook,
                                       event=event, speaks=pressed)
        if outcome.status != "ok":
            text = outcome.error if outcome.status != "refused" else f"Refused: {outcome.error}"
            raise AppFunctionError(text, status=_STATUS.get(outcome.status, 500))
        try:
            home = readings_dir(workspace, app, notebook) if seen else None
            for want_id in seen if home is not None else ():
                assert home is not None
                wants.mark_fired(home, want_id, journal=journal)
            await functions.save(workspace, app, outcome, notebook=notebook,
                                 max_bytes=max_bytes, journal=journal)
            if seen and outcome.wants is None and notebook:
                await wants.reconcile(workspace, app, notebook)
        except StorageError as exc:
            raise AppFunctionError(str(exc), status=exc.status) from exc
    if outcome.wrote and not (outcome.writes
                              and _after_write(workspace, app.slug, notebook, by)):
        from jenny.apps.notify import data_changed

        await data_changed(app.slug)
    if outcome.say:
        # Fuori dal lock: il turno che nasce chiamerà l'app a sua volta.
        from jenny.apps import voice

        await voice.say(workspace, app, notebook, outcome.say, ring=outcome.ring)
    return {"ok": True, "result": outcome.result}


def _start_background(workspace: Path, app: LoadedApp, fn: AppFunction, params: dict,
                      notebook: str | None, *, max_bytes: int, by: str = BY_SCREEN) -> dict:
    """Una funzione ``background``: parte e si torna subito. Alla fine salva come le
    altre; l'esito lo dicono lo stato dell'app, l'avviso alla WebUI e, se la funzione
    lo chiede (``wake``), un turno di Jenny nella chat da cui è partita."""
    from jenny.agent.tools.context import current_request_session_key
    from jenny.apps import wake

    run_id = uuid.uuid4().hex[:8]
    session_key = current_request_session_key()

    async def run() -> None:
        ok, text = True, ""
        try:
            result = await _call_python(workspace, app, fn, params, notebook,
                                        max_bytes=max_bytes, by=by)
            text = wake.summary(result.get("result"))
        except AppFunctionError as exc:
            ok, text = False, str(exc)
        except Exception as exc:  # noqa: BLE001 — niente sopra raccoglierebbe l'errore
            logger.exception("apps: background {}.{} failed", app.slug, fn.name)
            ok, text = False, f"{type(exc).__name__}: {exc}"
        finally:
            _background.pop(run_id, None)
        # Lo schermo aperto si rilegge, che la funzione abbia scritto o no: è da
        # lì che chi l'ha fatta partire vede che ha finito.
        from jenny.apps.notify import data_changed

        await data_changed(app.slug)
        if fn.wake:
            assert app.manifest is not None
            await wake.wake(workspace, app.manifest.name, fn.name, ok=ok, text=text,
                            notebook=notebook, session_key=session_key)

    _background[run_id] = asyncio.get_running_loop().create_task(run())
    return {"ok": True, "started": run_id, "background": True,
            "note": f"{fn.name} is running in the background"
                    + (": you will be woken when it ends." if fn.wake else ".")}


def running_in_background() -> list[str]:
    return [run_id for run_id, task in _background.items() if not task.done()]

