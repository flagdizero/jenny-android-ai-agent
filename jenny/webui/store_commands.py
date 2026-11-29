"""I comandi ``store.*``: la bottega dell'interfaccia.

Sono RPC sul WebSocket della WebUI, come ``apps.*`` e ``flow.*``: le chiama
solo l'interfaccia, con il segreto della WebUI, e nessun tool le raggiunge.
È questo che fa di «Installa» un gesto **dell'utente**: Jenny può proporre un
pezzo con una scheda, non metterlo sul telefono.

- ``store.list``: la vetrina, cioè il catalogo di serie con lo stato di ogni
  pezzo (da prendere, installato, da aggiornare, nel cestino);
- ``store.installed``: «Già tue», cioè il registro più le app e le skill che
  Jenny ha fatto per te;
- ``store.get``: la scheda intera di un pezzo;
- ``store.install`` / ``store.update`` / ``store.remove`` / ``store.restore``
  / ``store.purge``: i gesti;
- ``store.export``, ``store.inspect``, ``store.import``: un pezzo come file
  ``.jenny``, e un file guardato prima di entrare.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from jenny.store import catalog as catalog_mod
from jenny.store import installer, ledger
from jenny.store.package import Package, PackageError, read_zip
from jenny.webui.commands import CommandContext, CommandError, required_str

_COVER_TYPES = {"svg": "image/svg+xml", "png": "image/png", "webp": "image/webp", "jpg": "image/jpeg"}


def _error(exc: Exception) -> CommandError:
    code = getattr(exc, "code", "bad_request")
    mapped = {"not_found": "not_found", "installed": "conflict", "name_taken": "conflict"}
    return CommandError(mapped.get(code, "bad_request"), str(exc))


def _lang(params: Mapping[str, Any]) -> str:
    lang = params.get("lang")
    return lang if isinstance(lang, str) and len(lang) == 2 else "it"


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def _cover_url(package: Package) -> str | None:
    cover = package.cover
    if cover is None:
        return None
    name, data = cover
    mime = _COVER_TYPES.get(name.rsplit(".", 1)[-1], "application/octet-stream")
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _text(value: Any, lang: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for candidate in (lang, "en", "it"):
            if isinstance(value.get(candidate), str):
                return value[candidate]
    return ""


def _preview(meta: Mapping[str, Any], lang: str) -> list[dict[str, str]]:
    return [{"who": line.get("who"), "text": _text(line.get("text"), lang)}
            for line in meta.get("preview") or [] if isinstance(line, dict)]


def _flow_phases(package: Package, lang: str) -> list[dict[str, str]]:
    langs = package.flow_languages()
    if not langs:
        return []
    pick = lang if lang in langs else ("en" if "en" in langs else langs[0])
    try:
        raw = json.loads(package.payload[f"flow.{pick}.json"].decode("utf-8"))
    except (KeyError, ValueError):
        return []
    return [{"name": str(p.get("name") or p.get("id") or ""), "hint": str(p.get("hint") or "")}
            for p in raw.get("phases") or [] if isinstance(p, dict)]


def _state(workspace: Path, package: Package) -> tuple[str, ledger.Item | None]:
    if isinstance(package.meta.get("builtin"), str):
        # Un modello che Jenny ha già di serie: non si installa, si usa.
        return "builtin", None
    item = ledger.get(workspace, package.id)
    if item is None:
        return "available", None
    if item.trash_id is not None:
        return "trashed", item
    if _version_key(package.version) > _version_key(item.version):
        return "update", item
    return "installed", item


def _card(workspace: Path, package: Package, lang: str) -> dict[str, Any]:
    state, item = _state(workspace, package)
    return {
        "id": package.id, "kind": package.kind, "version": package.version,
        "title": package.text("title", lang), "summary": package.text("summary", lang),
        "group": _text(package.meta.get("group"), lang),
        "price": package.meta.get("price"), "cover": _cover_url(package),
        "state": state, "folder": item.folder if item else None,
        "phases": len(_flow_phases(package, lang)) if package.kind == "flow" else None,
        "templates": _flow_template_ids(package, item) if package.kind == "flow" else None,
    }


def _flow_template_ids(package: Package, item: ledger.Item | None) -> dict[str, str]:
    """Per lingua, l'id con cui ``flow.create`` mette il modello in un quaderno."""
    builtin = package.meta.get("builtin")
    langs = package.flow_languages()
    if isinstance(builtin, str):
        return {lang: f"{builtin}.{lang}" for lang in langs}
    if item is not None and item.trash_id is None:
        return {lang: f"installed/{item.folder}.{lang}" for lang in langs}
    return {}


def _texts_for_jenny(package: Package) -> list[dict[str, str]]:
    """Il testo che Jenny seguirà: lo vede l'utente prima che entri."""
    out = []
    for rel in ("SKILL.md", "AGENT.md"):
        if rel in package.payload:
            out.append({"file": rel, "text": package.payload[rel].decode("utf-8", "replace")})
    for rel in sorted(package.payload):
        if rel.startswith("references/") or rel.startswith("flow."):
            out.append({"file": rel, "text": package.payload[rel].decode("utf-8", "replace")})
    return out


def _detail(workspace: Path, package: Package, lang: str) -> dict[str, Any]:
    card = _card(workspace, package, lang)
    card.update({
        "description": package.text("description", lang),
        "say": package.text("say", lang),
        "preview": _preview(package.meta, lang),
        "hosts": package.hosts, "has_code": package.has_code,
        "phase_list": _flow_phases(package, lang) if package.kind == "flow" else [],
    })
    return card


def _package_from_params(params: Mapping[str, Any]) -> Package:
    raw = required_str(params, "data")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CommandError("bad_request", "data must be base64") from exc
    try:
        return read_zip(data)
    except PackageError as exc:
        raise CommandError("bad_request", str(exc)) from exc


# ── vetrina e scheda ────────────────────────────────────────────────────


async def store_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    workspace = ctx.get_workspace_root()
    lang = _lang(params)

    def build() -> list[dict[str, Any]]:
        return [_card(workspace, p, lang) for p in catalog_mod.catalog()]

    return {"ok": True, "items": await asyncio.to_thread(build)}


async def store_get(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    package = catalog_mod.find(required_str(params, "id"))
    if package is None:
        raise CommandError("not_found", "no such piece in the store")
    workspace = ctx.get_workspace_root()
    return {"ok": True, "item": await asyncio.to_thread(_detail, workspace, package, _lang(params))}


# ── «Già tue» ───────────────────────────────────────────────────────────


def _installed_view(workspace: Path, lang: str) -> list[dict[str, Any]]:
    from jenny.agent.skills import SkillsLoader
    from jenny.apps.manifest import scan_apps
    from jenny.utils.android_assets import bundled_skill_names

    out: list[dict[str, Any]] = []
    known: set[tuple[str, str]] = set()
    loader = SkillsLoader(workspace)
    for item in ledger.all_items(workspace):
        known.add((item.kind, item.folder))
        entry = {
            "id": item.id, "kind": item.kind, "folder": item.folder, "version": item.version,
            "origin": item.origin, "reviewed": item.reviewed,
            "title": _text(item.meta.get("title"), lang) or item.folder,
            "summary": _text(item.meta.get("summary"), lang),
            "trashed": item.trash_id is not None,
            "changed": installer.changed_by_you(workspace, item),
        }
        package = catalog_mod.find(item.id)
        if package is not None:
            entry["cover"] = _cover_url(package)
            entry["update"] = (item.trash_id is None
                               and _version_key(package.version) > _version_key(item.version))
        if item.kind == "skill":
            meta = loader.get_skill_metadata(item.folder) or {}
            entry["disabled"] = bool(meta.get("disabled"))
        out.append(entry)
    for app in scan_apps(workspace):
        if ("app", app.slug) in known:
            continue
        manifest = app.manifest
        out.append({"id": None, "kind": "app", "folder": app.slug, "origin": "jenny",
                    "title": manifest.name if manifest else app.slug,
                    "summary": manifest.description if manifest else app.error,
                    "icon": manifest.icon if manifest else "ti-apps",
                    "broken": app.broken, "trashed": False, "changed": False})
    skills_root = workspace / "skills"
    bundled = bundled_skill_names()
    if skills_root.is_dir():
        for folder in sorted(skills_root.iterdir()):
            name = folder.name
            if (name.startswith(".") or name in bundled or ("skill", name) in known
                    or not (folder / "SKILL.md").is_file()):
                continue
            meta = loader.get_skill_metadata(name) or {}
            out.append({"id": None, "kind": "skill", "folder": name, "origin": "jenny",
                        "title": str(meta.get("name") or name),
                        "summary": str(meta.get("description") or "")[:160],
                        "disabled": bool(meta.get("disabled")), "trashed": False, "changed": False})
    return out


async def store_installed(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    workspace = ctx.get_workspace_root()
    return {"ok": True, "items": await asyncio.to_thread(_installed_view, workspace, _lang(params))}


# ── i gesti ─────────────────────────────────────────────────────────────


async def store_install(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    package = catalog_mod.find(required_str(params, "id"))
    if package is None:
        raise CommandError("not_found", "no such piece in the store")
    if isinstance(package.meta.get("builtin"), str):
        raise CommandError("conflict", "this piece comes with Jenny: nothing to install")
    try:
        item = await asyncio.to_thread(installer.install, ctx.get_workspace_root(), package,
                                       origin="bottega", reviewed=True)
    except (installer.StoreError, PackageError) as exc:
        raise _error(exc) from exc
    return {"ok": True, "item": item.as_dict()}


async def store_update(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    package = catalog_mod.find(required_str(params, "id"))
    if package is None:
        raise CommandError("not_found", "no such piece in the store")
    try:
        item = await asyncio.to_thread(installer.update, ctx.get_workspace_root(), package)
    except (installer.StoreError, PackageError) as exc:
        raise _error(exc) from exc
    return {"ok": True, "item": item.as_dict()}


async def store_remove(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Togli: un pezzo del registro (``id``), o una cosa fatta da Jenny (``kind`` + ``folder``)."""
    workspace = ctx.get_workspace_root()
    item_id = params.get("id")
    if isinstance(item_id, str) and item_id:
        try:
            item = await asyncio.to_thread(installer.remove, workspace, item_id)
        except installer.StoreError as exc:
            raise _error(exc) from exc
        return {"ok": True, "id": item.id, "trash_id": item.trash_id}
    kind = required_str(params, "kind")
    folder = required_str(params, "folder")
    if kind == "app":
        from jenny.apps.trash import delete_app

        try:
            trash_id = await delete_app(workspace, folder)
        except (ValueError, FileNotFoundError) as exc:
            raise CommandError("not_found", str(exc)) from exc
        return {"ok": True, "kind": kind, "folder": folder, "trash_id": trash_id}
    if kind == "skill":
        from jenny.store.trash import trash_folder
        from jenny.utils.android_assets import bundled_skill_names

        if folder in bundled_skill_names():
            raise CommandError("bad_request", "a skill that comes with Jenny cannot be removed")
        try:
            trash_id = await asyncio.to_thread(trash_folder, workspace / "skills", folder)
        except (ValueError, FileNotFoundError) as exc:
            raise CommandError("not_found", str(exc)) from exc
        return {"ok": True, "kind": kind, "folder": folder, "trash_id": trash_id}
    raise CommandError("bad_request", "kind must be app or skill")


async def store_restore(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Annulla di «Togli»: dal registro (``id``) o da una voce del cestino (``kind`` + ``trash_id``)."""
    workspace = ctx.get_workspace_root()
    item_id = params.get("id")
    if isinstance(item_id, str) and item_id:
        try:
            item = await asyncio.to_thread(installer.restore, workspace, item_id)
        except installer.StoreError as exc:
            raise _error(exc) from exc
        return {"ok": True, "item": item.as_dict()}
    kind = required_str(params, "kind")
    trash_id = required_str(params, "trash_id")
    try:
        if kind == "app":
            from jenny.apps.trash import restore_app

            folder = await asyncio.to_thread(restore_app, workspace, trash_id)
        elif kind == "skill":
            from jenny.store.trash import restore_folder

            folder = await asyncio.to_thread(restore_folder, workspace / "skills", trash_id)
        else:
            raise CommandError("bad_request", "kind must be app or skill")
    except FileExistsError as exc:
        raise CommandError("conflict", str(exc)) from exc
    except (ValueError, FileNotFoundError) as exc:
        raise CommandError("not_found", str(exc)) from exc
    return {"ok": True, "kind": kind, "folder": folder}


async def store_purge(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    try:
        await asyncio.to_thread(installer.purge, ctx.get_workspace_root(), required_str(params, "id"))
    except installer.StoreError as exc:
        raise _error(exc) from exc
    return {"ok": True}


async def store_toggle(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Spegni / riaccendi una skill (lo stesso interruttore dell'officina)."""
    from jenny.webui.skills_api import update_workspace_skill

    folder = required_str(params, "folder")
    on = params.get("on")
    if not isinstance(on, bool):
        raise CommandError("bad_request", "on must be true or false")
    try:
        await asyncio.to_thread(update_workspace_skill, ctx.get_workspace_root(), folder, disabled=not on)
    except PermissionError as exc:
        raise CommandError("bad_request", str(exc)) from exc
    except FileNotFoundError as exc:
        raise CommandError("not_found", str(exc)) from exc
    return {"ok": True, "folder": folder, "on": on}


# ── file ────────────────────────────────────────────────────────────────


async def store_export(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.store.package import write_zip

    kind = required_str(params, "kind")
    folder = required_str(params, "folder")
    try:
        package = await asyncio.to_thread(installer.export, ctx.get_workspace_root(), kind, folder)
    except installer.StoreError as exc:
        raise _error(exc) from exc
    data = write_zip(package)
    return {"ok": True, "filename": f"{package.id}-{package.version}.jenny",
            "data": base64.b64encode(data).decode("ascii")}


async def store_inspect(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Un ``.jenny`` arrivato da un file, guardato prima di entrare: niente si scrive."""
    package = _package_from_params(params)
    workspace = ctx.get_workspace_root()
    detail = await asyncio.to_thread(_detail, workspace, package, _lang(params))
    detail["reviewed"] = False
    detail["texts"] = _texts_for_jenny(package)
    return {"ok": True, "item": detail}


async def store_import(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    package = _package_from_params(params)
    try:
        item = await asyncio.to_thread(installer.install, ctx.get_workspace_root(), package,
                                       origin="file", reviewed=False)
    except installer.StoreError as exc:
        raise _error(exc) from exc
    return {"ok": True, "item": item.as_dict()}


STORE_COMMANDS = {
    "store.list": store_list,
    "store.get": store_get,
    "store.installed": store_installed,
    "store.install": store_install,
    "store.update": store_update,
    "store.remove": store_remove,
    "store.restore": store_restore,
    "store.purge": store_purge,
    "store.toggle": store_toggle,
    "store.export": store_export,
    "store.inspect": store_inspect,
    "store.import": store_import,
}
