"""I comandi ``apps.*`` dell'interfaccia: «Elimina», il cestino e le chiavi delle app.

Sono RPC sul WebSocket della WebUI, come i ``board.*``: le chiama solo
l'interfaccia, con il segreto della WebUI. Jenny non ha un tool che le
raggiunga, ed e' questo che le rende **dell'utente**: «Elimina per sempre» lo
preme una persona.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext, CommandError, required_str


async def apps_delete(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """«Elimina» un'app: la sposta nel cestino (``apps/.trash/``), dati compresi.

    Fino al 06/10/2026 era ``rmtree``, senza ritorno; adesso si rimette con
    ``apps.restore`` e si butta davvero solo con ``apps.purge``. Fino al
    02/11/2026 era un GET di ``/api/webui/apps/<slug>/delete``: una scrittura su
    una superficie che accetta il token anche nell'indirizzo, dove un
    ``<img src>`` poteva raggiungerla. Qui come le cancellazioni del file
    manager. La bozza e la pagina della casa che portava all'app si tolgono insieme
    (:func:`jenny.apps.trash.delete_app`, la stessa dello strumento ``app``).

    Non guarda ``apps.enabled``, come ``apps.restore`` e ``apps.purge``: quel
    cancello tiene ferme le app (servirle, eseguirle), e mettere via un'app non
    ne fa partire nessuna. La route GET lo guardava solo perché stava fra quelle.
    """
    from jenny.apps.trash import delete_app

    slug = required_str(params, "slug")
    try:
        trashed = await delete_app(ctx.get_workspace_root(), slug)
    except ValueError as exc:
        raise CommandError("bad_request", "invalid app slug") from exc
    except FileNotFoundError as exc:
        raise CommandError("not_found", "app not found") from exc
    return {"ok": True, "deleted": True, "trashed": trashed}


async def apps_trash_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Il cestino delle app, la voce più recente per prima."""
    from jenny.apps.trash import list_trash

    return {"ok": True, "trash": await asyncio.to_thread(list_trash, ctx.get_workspace_root())}


async def apps_restore(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Rimette un'app dal cestino (``id`` = la voce del cestino)."""
    from jenny.apps.trash import restore_app

    try:
        slug = await asyncio.to_thread(restore_app, ctx.get_workspace_root(), required_str(params, "id"))
    except ValueError as exc:
        raise CommandError("bad_request", str(exc)) from exc
    except FileNotFoundError as exc:
        raise CommandError("not_found", str(exc)) from exc
    except FileExistsError as exc:
        raise CommandError("conflict", str(exc)) from exc
    return {"ok": True, "slug": slug}


async def apps_purge(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Butta per sempre una voce del cestino, dati compresi."""
    from jenny.apps.trash import purge_app

    try:
        slug = await asyncio.to_thread(purge_app, ctx.get_workspace_root(), required_str(params, "id"))
    except ValueError as exc:
        raise CommandError("bad_request", str(exc)) from exc
    except FileNotFoundError as exc:
        raise CommandError("not_found", str(exc)) from exc
    return {"ok": True, "slug": slug}


def _app_with_secrets(ctx: CommandContext, params: Mapping[str, Any]) -> Any:
    from jenny.apps.manifest import find_app

    app = find_app(ctx.get_workspace_root(), required_str(params, "slug"))
    if app is None or app.manifest is None:
        raise CommandError("not_found", "app not found")
    return app


async def apps_secret_status(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Le chiavi che un'app chiede e se ci sono (``jenny/apps/keyring.py``). Mai il valore."""
    from jenny.apps import keyring

    app = _app_with_secrets(ctx, params)
    return {"ok": True, "secrets": keyring.status(ctx.get_workspace_root(), app.slug,
                                                  app.manifest)}


async def apps_secret_set(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """L'utente dà una chiave a un'app: da qui in poi Jenny la aggiunge alle richieste
    verso l'host che il manifest le dichiara. La scrive una persona, dallo schermo:
    nessun tool arriva qui, e nessuna risposta la riporta."""
    from jenny.apps import keyring

    app = _app_with_secrets(ctx, params)
    secret = app.manifest.secrets.get(required_str(params, "name"))
    if secret is None:
        raise CommandError("not_found", "this app does not ask for that key")
    try:
        await asyncio.to_thread(keyring.set_secret, ctx.get_workspace_root(), app.slug, secret,
                                required_str(params, "value"))
    except ValueError as exc:
        raise CommandError("bad_request", str(exc)) from exc
    return {"ok": True, "secrets": keyring.status(ctx.get_workspace_root(), app.slug,
                                                  app.manifest)}


async def apps_secret_clear(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Toglie una chiave data a un'app."""
    from jenny.apps import keyring

    app = _app_with_secrets(ctx, params)
    await asyncio.to_thread(keyring.clear_secret, ctx.get_workspace_root(), app.slug,
                            required_str(params, "name"))
    return {"ok": True, "secrets": keyring.status(ctx.get_workspace_root(), app.slug,
                                                  app.manifest)}


APPS_COMMANDS = {
    "apps.delete": apps_delete,
    "apps.trash": apps_trash_list,
    "apps.restore": apps_restore,
    "apps.purge": apps_purge,
    "apps.secret.status": apps_secret_status,
    "apps.secret.set": apps_secret_set,
    "apps.secret.clear": apps_secret_clear,
}
