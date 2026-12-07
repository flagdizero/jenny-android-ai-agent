"""I comandi ``places.*``: il foglio dei luoghi di un quaderno.

Un'app che aspetta l'utente in un posto lo dice per nome (``jenny/apps/wants.py``); il
punto lo trova il codice, e a volte lo trova sbagliato, o non lo trova. Qui l'utente
vede dove l'app lo aspetta, corregge un punto, e dice «sono qui» quando la posizione non
l'ha visto arrivare. Come ``plan.*``, nessun tool del modello li raggiunge: il punto di
un luogo lo sceglie l'utente.

Il contratto (ogni risposta riuscita ha ``ok: true``):

- ``places.list {notebook}`` → ``{ok, places: [...]}``: un posto per riga, per ogni app
  posata nel quaderno che ascolta gli arrivi. Una riga è ``{app, appName, key, name,
  near, label, state, address, kind, pinned, extent, map, armed, seen}``: ``state`` è
  ``found``, ``missing`` (cercato e non trovato) o ``pending`` (non ancora cercato);
  ``extent`` ``outline`` (tutto il posto, dal suo contorno o dalla sua linea),
  ``street`` (tutta la via, dal nome) o vuoto (un cerchio attorno al punto); ``map``
  l'indirizzo che apre quel punto sulla mappa; ``armed`` falso per un posto che l'app
  non aspetta ancora (dopodomani); ``seen`` vero quando l'utente c'è già stato.
- ``places.search {notebook, app, key, query?}`` → ``{ok, places: [{name, address, lat,
  lng, kind, country, street}]}``: «non è lì». I posti che la mappa dà per *query* (o
  per il nome del luogo), cercati attorno al suo «vicino a».
- ``places.set {notebook, app, key, place}`` → come ``places.list``: il punto di quel
  luogo è ``place`` (uno di quelli trovati), o con ``place: null`` lo si fa ricercare
  alla mappa.
- ``places.here {notebook, app, key}`` → come ``places.list``: «sono qui». L'app fa quel
  che avrebbe fatto vedendo l'utente arrivare, e può svegliare Jenny.

Errori: ``not_found`` (il quaderno, l'app, il luogo), ``bad_request``, ``bad_state``
(l'app non aspetta più lì), ``unavailable`` (il telefono non ha una mappa).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jenny.webui.commands import CommandContext, CommandError


def _notebook(ctx: CommandContext, params: Mapping[str, Any]) -> tuple[Path, str, Path]:
    from jenny.session.places import notebook_place

    name = params.get("notebook")
    workspace = Path(ctx.get_workspace_root())
    place = notebook_place(workspace, name.strip()) \
        if isinstance(name, str) and name.strip() else None
    if place is None or not place.root.is_dir():
        raise CommandError("not_found", "no such notebook")
    return workspace, place.name, place.root


def _apps(workspace: Path, root: Path) -> list[Any]:
    """Le app posate nel quaderno che aspettano l'utente in un posto."""
    from jenny.apps.manifest import ON_ARRIVE, find_app
    from jenny.board.placements import placed_slugs

    out = []
    for slug in sorted(placed_slugs(root)):
        app = find_app(workspace, slug)
        if app is not None and not app.broken and app.manifest is not None \
                and app.manifest.listening(ON_ARRIVE):
            out.append(app)
    return out


def _rows(workspace: Path, notebook: str, app: Any) -> list[dict[str, Any]]:
    from jenny.apps import wants

    return wants.place_rows(workspace, notebook, app)


def _view(workspace: Path, notebook: str, root: Path) -> dict[str, Any]:
    return {"ok": True, "places": [row for app in _apps(workspace, root)
                                   for row in _rows(workspace, notebook, app)]}


def _target(ctx: CommandContext, params: Mapping[str, Any]) -> tuple[Path, str, Path, Any,
                                                                    dict[str, Any]]:
    """Il quaderno, l'app e la riga del luogo che un comando nomina."""
    workspace, notebook, root = _notebook(ctx, params)
    slug, key = params.get("app"), params.get("key")
    if not isinstance(key, str) or not key.strip():
        raise CommandError("bad_request", "key required")
    apps = _apps(workspace, root)
    app = next((a for a in apps if a.slug == slug), None) if isinstance(slug, str) \
        else apps[0] if len(apps) == 1 else None
    if app is None:
        raise CommandError("not_found", "no such app waiting at places in this notebook")
    row = next((r for r in _rows(workspace, notebook, app) if r["key"] == key.strip()), None)
    if row is None:
        raise CommandError("not_found", "the app does not wait at this place")
    return workspace, notebook, root, app, row


async def places_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    return _view(*_notebook(ctx, params))


async def places_search(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.places import book as places_book

    *_rest, row = _target(ctx, params)
    try:
        found = await places_book.search(row["name"], row["near"] or None, params.get("query"))
    except LookupError as exc:
        raise CommandError("unavailable", str(exc)) from exc
    return {"ok": True, "places": found}


async def places_set(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Il punto di un luogo lo sceglie l'utente (``place``), o torna alla mappa (``null``)."""
    from jenny.apps import functions, wants
    from jenny.apps.data_home import readings_dir
    from jenny.apps.notify import data_changed
    from jenny.places import book as places_book

    workspace, notebook, root, app, row = _target(ctx, params)
    choice = params.get("place")
    if choice is not None and not isinstance(choice, Mapping):
        raise CommandError("bad_request", "place must be an object or null")
    try:
        pinned = places_book.pinned(row["name"], row["near"] or None, choice) \
            if choice is not None else None
    except ValueError as exc:
        raise CommandError("bad_request", str(exc)) from exc
    home = readings_dir(workspace, app, notebook)
    if home is None:
        raise CommandError("not_found", "no such notebook")
    async with functions.serial(workspace, app.slug, notebook):
        where = wants.places_home(home)
        book = places_book.read(where)
        if pinned is None:
            book.pop(row["key"], None)
        else:
            book[row["key"]] = pinned
        places_book.write(where, book)
        # Un punto nuovo è una zona nuova; uno tolto si ricerca un attimo dopo.
        await wants.reconcile(workspace, app, notebook)
    await data_changed(app.slug)
    return _view(workspace, notebook, root)


async def places_here(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.apps.executor import BY_SCREEN, AppFunctionError, call_function
    from jenny.apps.manifest import HERE_FN

    workspace, notebook, root, app, row = _target(ctx, params)
    try:
        await call_function(workspace, app.slug, HERE_FN, {"place": row["name"]},
                            notebook=notebook, by=BY_SCREEN)
    except AppFunctionError as exc:
        raise CommandError("bad_state" if exc.status == 409 else "invalid", str(exc)) from exc
    return _view(workspace, notebook, root)


PLACES_COMMANDS = {
    "places.list": places_list,
    "places.search": places_search,
    "places.set": places_set,
    "places.here": places_here,
}
