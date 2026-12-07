"""I comandi ``store.*``: la bottega dell'interfaccia.

Sono RPC sul WebSocket della WebUI, come ``apps.*``: le chiama
solo l'interfaccia, con il segreto della WebUI, e nessun tool le raggiunge.
È questo che fa di «Installa» un gesto **dell'utente**: Jenny può proporre un
pezzo con una scheda, non metterlo sul telefono.

- ``store.list``: la vetrina dall'ultima copia dell'indice (mai rete), con lo
  stato di ogni pezzo (da prendere, installato, da aggiornare, nel cestino), per
  un pezzo di quaderno i quaderni dove sta già (``running_in``), e da dove
  arriva (``shop``);
- ``store.refresh``: aggiorna la copia dal server, se ha più di un'ora (o con
  ``force``); la chiama la casa quando apri la bottega;
- ``store.installed``: «Già tue», cioè il registro più le app e le skill che
  Jenny ha fatto per te;
- ``store.get``: la scheda intera di un pezzo;
- ``store.install`` / ``store.update`` / ``store.remove`` / ``store.restore``
  / ``store.purge``: i gesti;
- ``store.take {id, notebook? | new: true, lang, language?}``: un pezzo che vive nei
  quaderni (un flusso, un'app o una skill ``lives: notebook``) messo in un
  quaderno in un colpo: un flusso parte, un'app va sulla bacheca, una skill si
  copia. Un flusso — un quaderno pronto — solo in un quaderno **nuovo**
  (``new: true``); un'app o una skill anche in uno che c'è. Torna ``{notebook,
  installed, copied, placed, created}``; un flusso chiesto in un quaderno che c'è è
  rifiutato prima di toccare qualsiasi cosa. Questi pezzi non si installano (``store.install`` li rifiuta):
  stanno nei quaderni che li hanno presi, e ``store.get`` dice quali. Un corso
  che si segue in più lingue (``languages`` nel pacchetto) prende anche
  ``language``: il modello del flusso, il nome del quaderno e la lingua delle sue
  app (``data_home.choose_language``) sono di quella;
- ``store.export``, ``store.inspect``, ``store.import``: un pezzo come file
  ``.jenny``, e un file guardato prima di entrare. **Chiusi** finché
  :data:`FILE_DOOR_OPEN` è falso: rispondono ``unavailable``.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import functools
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.store import catalog as catalog_mod
from jenny.store import installer, ledger, remote
from jenny.store.package import Package, PackageError, read_zip
from jenny.webui.commands import Command, CommandContext, CommandError, required_str

_COVER_TYPES = {"svg": "image/svg+xml", "png": "image/png", "webp": "image/webp", "jpg": "image/jpeg"}


def _error(exc: Exception) -> CommandError:
    code = getattr(exc, "code", "bad_request")
    mapped = {"not_found": "not_found", "installed": "conflict", "name_taken": "conflict",
              "folder_taken": "conflict"}
    return CommandError(mapped.get(code, "bad_request"), str(exc))


_SLUG_RE = re.compile(r"\A[a-z0-9]+(?:[-_][a-z0-9]+)*\Z")


def readable_title(name: str) -> str:
    """Il nome di una cosa fatta da Jenny come si legge in «Già tue».

    Un'app o una skill senza un nome suo porta quello della cartella
    (``wishlist-piante``, ``consigliare_film``): diventa «Wishlist piante». Un nome
    che ha già maiuscole o spazi è di qualcuno e resta com'è.
    """
    if not _SLUG_RE.match(name):
        return name
    words = re.sub(r"[-_]+", " ", name)
    return words[:1].upper() + words[1:]


def _lang(params: Mapping[str, Any]) -> str:
    lang = params.get("lang")
    return lang if isinstance(lang, str) and len(lang) == 2 else "it"


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def _cover_url(package: Package) -> str | None:
    """La copertina come ``data:``: di un pezzo della bottega dalla copia locale, mai dalla rete."""
    return _image_url(package.cover, package, "cover")


def _icon_url(package: Package) -> str | None:
    """L'icona quadrata come ``data:``, se il pezzo ne ha una; se no la casa ritaglia la copertina."""
    return _image_url(package.icon_image, package, "icon")


def _image_url(image: tuple[str, bytes] | None, package: Package, key: str) -> str | None:
    if image is None and package.partial:
        ref = (package.remote or {}).get(key) or {}
        name = str(ref.get("url") or "").removeprefix("c/") if isinstance(ref, dict) else ""
        workspace = catalog_mod.current_workspace()
        path = remote.cover_path(workspace, name) if name and workspace is not None else None
        if path is None:
            return None
        image = (name, path.read_bytes())
    if image is None:
        return None
    name, data = image
    mime = _COVER_TYPES.get(name.rsplit(".", 1)[-1], "application/octet-stream")
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _shop_error(exc: remote.ShopError) -> CommandError:
    """I no della bottega, coi loro codici: la casa sa dire ognuno."""
    return CommandError(exc.code, str(exc))


async def _full(workspace: Path, pkg_id: str) -> tuple[Package, installer.Finder]:
    """Il pezzo intero e chi trova le sue parti intere: l'unica strada verso l'installatore."""
    try:
        pieces = await catalog_mod.with_parts(workspace, pkg_id)
    except remote.ShopError as exc:
        raise _shop_error(exc) from exc
    return pieces[pkg_id], pieces.get


def _text(value: Any, lang: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for candidate in (lang, "en", "it"):
            if isinstance(value.get(candidate), str):
                return value[candidate]
    return ""


def _preview(meta: Mapping[str, Any], lang: str) -> list[dict[str, str]]:
    # ``who`` è già ``user``/``jenny``: lo controlla ``package.parse_meta``.
    return [{"who": str(line.get("who")), "text": _text(line.get("text"), lang)}
            for line in meta.get("preview") or [] if isinstance(line, dict)]


def _course_languages(package: Package) -> list[dict[str, str]]:
    """Le lingue in cui il pezzo si segue, ``[{code, name}]``, la prima quella di partenza."""
    langs = package.meta.get("languages")
    if not isinstance(langs, list):
        return []
    return [{"code": e["code"], "name": e["name"]} for e in langs
            if isinstance(e, dict) and isinstance(e.get("code"), str)
            and isinstance(e.get("name"), str)]


def _course_language(package: Package, params: Mapping[str, Any]) -> str | None:
    """La lingua scelta per seguire il pezzo: ``language``, se no quella della casa se il
    pezzo l'ha, se no la sua di partenza; ``None`` per un pezzo senza lingue."""
    codes = [entry["code"] for entry in _course_languages(package)]
    if not codes:
        return None
    for wanted in (params.get("language"), params.get("lang")):
        if isinstance(wanted, str) and wanted in codes:
            return wanted
    return codes[0]


def _state(workspace: Path, package: Package) -> tuple[str, ledger.Item | None]:
    item = ledger.get(workspace, package.id)
    if item is None:
        return "available", None
    if item.trash_id is not None:
        return "trashed", item
    if _version_key(package.version) > _version_key(item.version):
        return "update", item
    if installer.stale_parts(workspace, package, find=catalog_mod.find):
        # Si vede il corso, non i suoi pezzi: una parte vecchia si aggiorna da lui.
        return "update", item
    return "installed", item


def _card(workspace: Path, package: Package, lang: str) -> dict[str, Any]:
    state, item = _state(workspace, package)
    return {
        "id": package.id, "kind": package.kind, "version": package.version,
        "title": package.text("title", lang), "summary": package.text("summary", lang),
        "group": _text(package.meta.get("group"), lang),
        "cover": _cover_url(package),
        "icon_image": _icon_url(package),
        "state": state, "folder": item.folder if item else None,
        "part_of": package.meta.get("part_of"), "lives": package.lives,
        "ready": package.ready_notebook,
        "includes": _includes(workspace, package, lang),
        "needs_newer": remote.too_new(package.remote or {}),
        # La versione in vetrina è in un formato che questa Jenny non legge più.
        "outdated": package.outdated,
    }


def _includes(workspace: Path, package: Package, lang: str) -> list[dict[str, Any]]:
    """I pezzi che entrano con *package*: ``[{id, kind, title, state}]``."""
    out = []
    for part_id in package.meta.get("includes") or []:
        part = catalog_mod.find(part_id)
        if part is None:
            continue
        state, _ = _state(workspace, part)
        out.append({"id": part.id, "kind": part.kind, "title": part.text("title", lang),
                    "state": state})
    return out


def _texts_for_jenny(package: Package) -> list[dict[str, str]]:
    """Il testo che Jenny seguirà: lo vede l'utente prima che entri."""
    out = []
    for rel in ("SKILL.md", "AGENT.md"):
        if rel in package.payload:
            out.append({"file": rel, "text": package.payload[rel].decode("utf-8", "replace")})
    for rel in sorted(package.payload):
        if rel.startswith("references/"):
            out.append({"file": rel, "text": package.payload[rel].decode("utf-8", "replace")})
    return out


def _detail(workspace: Path, package: Package, lang: str) -> dict[str, Any]:
    card = _card(workspace, package, lang)
    card.update({
        "description": package.text("description", lang),
        "say": package.text("say", lang),
        "preview": _preview(package.meta, lang),
        "hosts": package.hosts, "has_code": package.has_code,
        # Il codice del pezzo nel repo pubblico della bottega, se l'indice lo dice.
        "source": remote.source_link(package.remote, package.id),
    })
    if package.lives == "notebook":
        # Non «installato»: sta nei quaderni che l'hanno preso (``jenny/store/homes.py``).
        from jenny.store.homes import notebook_roots, notebooks_of

        roots = notebook_roots(workspace)
        has = set(notebooks_of(workspace, package, roots))
        card["notebooks"] = [{"name": n, "has": n in has} for n in roots]
    card["languages"] = _course_languages(package)
    if "notebooks" in card:
        taken = {n["name"] for n in card["notebooks"]}
        card["new_notebook"] = _free_notebook_name(
            workspace, _notebook_name(package, _course_language(package, {"lang": lang}) or lang),
            taken)
        # Il nome del quaderno nuovo per ogni lingua del corso: il foglio lo mostra
        # dopo la scelta.
        card["new_notebooks"] = {
            entry["code"]: _free_notebook_name(workspace, _notebook_name(package, entry["code"]),
                                               taken)
            for entry in card["languages"]}
    return card


def _notebook_name(package: Package, lang: str) -> str:
    """Il nome del quaderno nuovo: quello che il pezzo dice, o il suo titolo come nome."""
    from jenny.session.keys import is_valid_project_name

    wanted = package.meta.get("notebook")
    if isinstance(wanted, dict):
        for candidate in (lang, "en", "it", *wanted):
            value = wanted.get(candidate)
            if isinstance(value, str) and is_valid_project_name(value):
                return value
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", package.text("title", lang)).strip("-._")[:40]
    return name if name and is_valid_project_name(name) else package.name


def _free_notebook_name(workspace: Path, base: str, taken: set[str]) -> str:
    """*base*, o *base*-2, -3…: il primo che non è un quaderno né una chat rimasta."""
    from jenny.config.paths import get_wikis_path
    from jenny.session.keys import project_session_key
    from jenny.session.project_traces import describe_project_traces

    wikis = get_wikis_path(workspace)
    lowered = {t.lower() for t in taken}
    for n in range(1, 50):
        name = base if n == 1 else f"{base}-{n}"
        if name.lower() in lowered or (wikis / name).exists():
            continue
        if describe_project_traces(workspace, project_session_key(name)).exists:
            continue
        return name
    raise CommandError("conflict", f"no free notebook name for {base!r}")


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


def _shop(workspace: Path) -> dict[str, Any]:
    """Da dove arriva la vetrina, per la riga sulla porta e per «aggiornata il …»."""
    last = remote.state(workspace)
    return {"enabled": remote.enabled(), "online": catalog_mod.from_shop(),
            "host": remote.host(), "fetched_ms": last.get("fetched_ms"),
            "status": last.get("status")}


async def store_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """La vetrina dalla copia che c'è: **mai rete**. Per aggiornarla, ``store.refresh``."""
    workspace = ctx.get_workspace_root()
    lang = _lang(params)

    def build() -> list[dict[str, Any]]:
        from jenny.store.homes import notebook_roots, notebooks_of

        roots = notebook_roots(workspace)
        cards = []
        for package in catalog_mod.catalog():
            card = _card(workspace, package, lang)
            # Dove un pezzo di quaderno sta già: la vetrina non lo annuncia come nuovo e
            # al posto del prezzo dice il quaderno.
            if package.lives == "notebook":
                card["running_in"] = notebooks_of(workspace, package, roots)
            cards.append(card)
        return cards

    return {"ok": True, "items": await asyncio.to_thread(build), "shop": _shop(workspace)}


async def store_refresh(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Aggiorna la vetrina dal server, se serve (la copia ha più di un'ora, o ``force``).

    La chiama la casa quando apri la bottega, dopo averla già disegnata dalla copia:
    ``changed`` le dice se ridisegnarla. Con la bottega spenta non parte niente.
    ``force`` è l'«Aggiorna» a mano: va in rete subito e passa oltre la cache.
    """
    workspace = ctx.get_workspace_root()
    force = params.get("force") is True
    result = await remote.refresh(workspace, force=force, past_cache=force)
    return {"ok": True, "status": result["status"],
            "changed": result["status"] == "updated", "shop": _shop(workspace)}


async def store_get(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    package = catalog_mod.find(required_str(params, "id"))
    if package is None:
        raise CommandError("not_found", "no such piece in the store")
    workspace = ctx.get_workspace_root()
    return {"ok": True, "item": await asyncio.to_thread(_detail, workspace, package, _lang(params))}


# ── «Già tue» ───────────────────────────────────────────────────────────


def _installed_view(workspace: Path, lang: str) -> list[dict[str, Any]]:
    """Le cose generali che hai: quelle di un quaderno stanno nel quaderno, non qui.

    Un flusso o un'app di quaderno non sono «installati» (``jenny/store/homes.py``):
    toglierli da qui lascerebbe un quaderno senza la sua app; vanno via col quaderno.
    """
    from jenny.agent.skills import SkillsLoader
    from jenny.apps.data_home import lives_in_notebook
    from jenny.apps.manifest import scan_apps
    from jenny.store.homes import item_lives_in_notebook
    from jenny.utils.android_assets import bundled_skill_names

    out: list[dict[str, Any]] = []
    known: set[tuple[str, str]] = set()
    loader = SkillsLoader(workspace)
    for item in ledger.all_items(workspace):
        known.add((item.kind, item.folder))
        if item_lives_in_notebook(workspace, item):
            continue
        entry = {
            "id": item.id, "kind": item.kind, "folder": item.folder, "version": item.version,
            "origin": item.origin, "reviewed": item.reviewed,
            "title": _text(item.meta.get("title"), lang) or item.folder,
            "summary": _text(item.meta.get("summary"), lang),
            "trashed": item.trash_id is not None,
            "changed": installer.changed_by_you(workspace, item),
        }
        package = catalog_mod.find(item.id)
        # Dentro chi sta: la voce lo sa da quando l'ha installata; una installata
        # prima che il catalogo lo dicesse lo prende dal catalogo.
        entry["part_of"] = item.meta.get("part_of") or (
            package.meta.get("part_of") if package is not None else None)
        gone = catalog_mod.retired(item.id)
        if gone is not None:
            entry["retired"] = {"reason": _text(gone.get("reason"), lang),
                                "security": bool(gone.get("security"))}
        if package is not None:
            entry["cover"] = _cover_url(package)
            entry["icon_image"] = _icon_url(package)
            entry["update"] = (item.trash_id is None
                               and _version_key(package.version) > _version_key(item.version))
        if item.kind == "skill":
            meta = loader.get_skill_metadata(item.folder) or {}
            entry["disabled"] = bool(meta.get("disabled"))
        out.append(entry)
    from jenny.runtime.user_text import current_language

    for app in scan_apps(workspace):
        if ("app", app.slug) in known or lives_in_notebook(app):
            continue
        manifest = app.manifest
        out.append({"id": None, "kind": "app", "folder": app.slug, "origin": "jenny",
                    "title": readable_title(
                        manifest.name_for(current_language()) if manifest else app.slug),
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
                        "title": readable_title(str(meta.get("name") or name)),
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
    if _takes_a_notebook(package):
        raise CommandError("bad_request", "this piece lives in a notebook: take it into one")
    _refuse_outdated(package)
    workspace = ctx.get_workspace_root()
    package, find = await _full(workspace, package.id)
    try:
        items = await asyncio.to_thread(
            installer.install_with_parts, workspace, package,
            origin="bottega", reviewed=True, find=find)
    except (installer.StoreError, PackageError) as exc:
        raise _error(exc) from exc
    # Il pezzo chiesto è l'ultimo: i pezzi che include entrano prima di lui.
    return {"ok": True, "item": items[-1].as_dict(), "installed": [i.id for i in items]}


def _refuse_outdated(package: Package) -> None:
    """Il no a un pezzo in un formato di prima, detto prima di ogni scrittura."""
    if package.outdated:
        raise CommandError("outdated", f"{package.id} is in a format this Jenny no longer "
                           "reads: the shop needs a newer version of it")


def _takes_a_notebook(package: Package) -> bool:
    """Un pezzo che non si installa: si prende in un quaderno (``lives: notebook``)."""
    return package.lives == "notebook"


async def store_take(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Un pezzo che vive nei quaderni, messo in un quaderno: ``{id, notebook | new, lang}``.

    Un gesto solo per l'utente, e un posto solo che lo fa, qui, invece di una
    catena di chiamate nel client che si può fermare a metà:

    - un'app di quaderno: installa la sua macchina (una volta sola, in ``apps/``)
      e la posa sulla bacheca, se non c'è già; una che conduce il quaderno comincia
      (Jenny apre la conversazione);
    - una skill di quaderno: la copia nel quaderno.

    Le parti incluse seguono la stessa strada, ognuna secondo dove vive. Il
    controllo che può dire di no senza danni (il quaderno non c'è) viene prima di
    ogni scrittura. Torna ``{notebook, installed, copied, placed, created}``.
    """
    from jenny.session.keys import is_valid_project_name

    package = catalog_mod.find(required_str(params, "id"))
    if package is None:
        raise CommandError("not_found", "no such piece in the store")
    if not _takes_a_notebook(package):
        raise CommandError("bad_request", "this piece is installed, not taken into a notebook")
    _refuse_outdated(package)
    lang = _lang(params)
    language = _course_language(package, params)
    # Il nome del quaderno segue la lingua del corso, se ne ha.
    notebook_lang = language or lang
    workspace = ctx.get_workspace_root()
    new = params.get("new") is True
    name = None
    if not new and package.ready_notebook:
        # Un quaderno pronto nasce sempre nuovo: è il pezzo a dire come funziona, e in un
        # quaderno che c'è già le sue regole si mescolerebbero a quelle dell'utente
        # (``AGENTS.md``), le pagine alle sue, e un quaderno privato non sarebbe privato
        # dalla prima parola. App e skill di quaderno sono attrezzi: entrano anche lì.
        raise CommandError("bad_request", "a ready notebook is always taken into a new one")
    if not new:
        name = required_str(params, "notebook").strip()
        if not is_valid_project_name(name):
            raise CommandError("bad_request", "invalid notebook name")
        _notebook_root(workspace, name)

    installed: list[str] = []
    find: installer.Finder = catalog_mod.find
    package, find = await _full(workspace, package.id)
    if _state(workspace, package)[0] == "update":
        # La scheda offre le lingue del catalogo: con la versione di prima ancora
        # installata l'app non le avrebbe (un corso preso in inglese
        # da una 1.5 senza inglese). Prendere un corso porta la sua versione nuova,
        # come «Aggiorna».
        await _bring_up_to_date(workspace, package.id)
    if not installer.copied_to_notebook(package):
        try:
            items = await asyncio.to_thread(
                installer.install_with_parts, workspace, package, origin="bottega",
                reviewed=True, find=find, exist_ok=True)
        except (installer.StoreError, PackageError) as exc:
            raise _error(exc) from exc
        installed = [i.id for i in items]
    if new:
        name = await _create_notebook(ctx, package, lang, notebook_lang)
    assert name is not None
    root = _notebook_root(workspace, name)

    fresh: list[str] = []

    def put() -> tuple[list[str], list[str]]:
        # Le parti che vivono nel quaderno (la skill di conversazione) entrano lì
        # prima che Jenny apra la conversazione.
        copied = installer.put_parts_in_notebook(workspace, package, root, find=find)
        placed: list[str] = []
        if installer.copied_to_notebook(package):
            installer.put_in_notebook(workspace, package, root)
            copied.append(package.id)
        elif package.kind == "app":
            from jenny.board.place import place_app
            from jenny.board.placements import placed_slugs

            item = ledger.get(workspace, package.id)
            slug = item.folder if item is not None else package.name
            if slug not in placed_slugs(root):
                try:
                    place_app(root, slug, workspace=workspace)
                except ValueError as exc:
                    raise CommandError("conflict", str(exc)) from exc
                fresh.append(slug)
            placed.append(slug)
        if language is not None:
            _choose_language(workspace, package, root.name, language)
        if new and package.ready_notebook:
            # Il quaderno nato da un pezzo che lo conduce porta le copertine del pezzo: la pagina
            # Quaderni lo mostra così, non col colore del nome (``store/covers.py``).
            from jenny.store.covers import put_notebook_cover

            put_notebook_cover(root, package)
        return copied, placed

    try:
        copied, placed = await asyncio.to_thread(put)
    except (installer.StoreError, PackageError) as exc:
        raise _error(exc) from exc
    # Un'app appena posata comincia (``"on": ["start"]``): una che conduce il quaderno
    # dice a Jenny cosa fare per primo e apre la conversazione.
    from jenny.apps import functions as app_functions

    for slug in fresh:
        await app_functions.started(workspace, slug, name)
    return {"ok": True, "notebook": name, "installed": installed, "copied": copied,
            "placed": placed, "created": new}


def _notebook_root(workspace: Path, name: str) -> Path:
    """La cartella del quaderno *name*, o ``not_found``."""
    from jenny.store.homes import notebook_roots

    root = notebook_roots(workspace).get(name)
    if root is None:
        raise CommandError("not_found", f"no notebook named {name!r}")
    return root


def _choose_language(workspace: Path, package: Package, notebook: str, code: str) -> None:
    """La lingua *code* per le app del pezzo (lui e le sue parti) che vivono in *notebook*.

    Prima che l'app cominci: il primo turno di Jenny legge già quella lingua.
    """
    from jenny.apps.data_home import choose_language, lives_in_notebook
    from jenny.apps.manifest import find_app

    for piece_id in (package.id, *(package.meta.get("includes") or [])):
        piece = catalog_mod.find(piece_id) if piece_id != package.id else package
        if piece is None or piece.kind != "app":
            continue
        item = ledger.get(workspace, piece.id)
        app = find_app(workspace, item.folder if item is not None else piece.name)
        if app is None or not lives_in_notebook(app):
            continue
        if not choose_language(workspace, app, notebook, code):
            logger.warning("store: {} has no {!r} set, it stays in its own language",
                           piece.id, code)


async def _create_notebook(ctx: CommandContext, package: Package, lang: str,
                           name_lang: str | None = None) -> str:
    from jenny.webui.commands import _require_wiki_enabled, _skill_scripts_dir, _wikis_dir
    from jenny.webui.project_create import ProjectCreateError, create_project

    _require_wiki_enabled()
    workspace = ctx.get_workspace_root()
    seed = " ".join(package.text("summary", lang).split())[:500] or package.text("title", lang)
    base = _notebook_name(package, name_lang or lang)

    def make() -> str:
        taken: set[str] = set()
        for _ in range(10):
            name = _free_notebook_name(workspace, base, taken)
            try:
                result = create_project(wikis_dir=_wikis_dir(ctx), scripts_dir=_skill_scripts_dir(ctx),
                                        workspace=workspace, name=name, seed=seed)
            except ProjectCreateError:
                taken.add(name)
                continue
            if result.get("status") == "created":
                if package.meta.get("private") is True:
                    _mark_private(_wikis_dir(ctx) / name / "AGENTS.md")
                return name
            taken.add(name)
        raise CommandError("conflict", f"no free notebook name for {base!r}")

    try:
        return await asyncio.to_thread(make)
    except OSError as exc:
        raise CommandError("bad_request", str(exc)) from exc


def _mark_private(agents_md: Path) -> None:
    """Il quaderno appena nato diventa privato: ``private: true`` nella sua frontmatter.

    Quel che si dice in un quaderno privato non diventa mai un fatto di ``USER.md``
    (``jenny.wiki_paths``); il segno lo mette chi crea il quaderno, qui la bottega per un
    flusso che lo chiede (``"private": true`` nel suo ``package.json``).
    """
    text = agents_md.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        text = "---\nprivate: true\n---\n\n" + text
    else:
        end = text.find("\n---", 4)
        if end < 0:
            raise CommandError("conflict", "the new notebook has a broken AGENTS.md")
        head = text[:end]
        if "\nprivate:" not in "\n" + head[4:]:
            text = head + "\nprivate: true" + text[end:]
    agents_md.write_text(text, encoding="utf-8")


async def store_update(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    package = catalog_mod.find(required_str(params, "id"))
    if package is None:
        raise CommandError("not_found", "no such piece in the store")
    workspace = ctx.get_workspace_root()
    updated = await _bring_up_to_date(workspace, package.id)
    item = ledger.get(workspace, package.id)
    return {"ok": True, "item": item.as_dict() if item else None, "updated": updated}


async def _bring_up_to_date(workspace: Path, pkg_id: str) -> list[str]:
    """Il pezzo *pkg_id* e le sue parti alla versione del catalogo: gli aggiornati.

    Si scaricano interi solo i pezzi che cambiano: il pezzo, se è lui vecchio (o se
    nessuna parte lo è), e le parti vecchie.
    """
    listing = catalog_mod.find(pkg_id)
    if listing is None:
        raise CommandError("not_found", "no such piece in the store")
    stale = installer.stale_parts(workspace, listing, find=catalog_mod.find)
    pieces: dict[str, Package] = {}
    try:
        if installer._stale(workspace, listing) or not stale:
            pieces[listing.id] = await catalog_mod.package(workspace, listing.id)
        for part in stale:
            pieces[part.id] = await catalog_mod.package(workspace, part.id)
    except remote.ShopError as exc:
        raise _shop_error(exc) from exc
    package = pieces.get(listing.id, listing)

    def find(part_id: str) -> Package | None:
        return pieces.get(part_id) or catalog_mod.find(part_id)

    try:
        updated = await asyncio.to_thread(installer.update_with_parts, workspace, package,
                                          find=find)
    except (installer.StoreError, PackageError) as exc:
        raise _error(exc) from exc
    # Le app aggiornate: il codice è nuovo e i dati di prima (``functions.updated``).
    from jenny.apps import functions as app_functions

    for piece_id in updated:
        item = ledger.get(workspace, piece_id)
        if item is not None and item.kind == "app":
            await app_functions.updated(workspace, item.folder)
    return updated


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
    """Spegni / riaccendi una skill (scrive ``disabled`` nel suo ``SKILL.md``)."""
    from jenny.agent.skills import SkillFrontmatterError
    from jenny.webui.skills_api import update_workspace_skill

    folder = required_str(params, "folder")
    on = params.get("on")
    if not isinstance(on, bool):
        raise CommandError("bad_request", "on must be true or false")
    try:
        await asyncio.to_thread(update_workspace_skill, ctx.get_workspace_root(), folder, disabled=not on)
    except SkillFrontmatterError as exc:
        # Un frontmatter che non si legge: il file resta com'è, e il codice è suo
        # perché la casa dica cosa non va invece di «non ci sono riuscita».
        raise CommandError("skill_unreadable", str(exc)) from exc
    except PermissionError as exc:
        # Una skill dell'app: non si spegne dal suo file.
        raise CommandError("bad_request", str(exc)) from exc
    except FileNotFoundError as exc:
        raise CommandError("not_found", str(exc)) from exc
    return {"ok": True, "folder": folder, "on": on}


# ── file ────────────────────────────────────────────────────────────────

# La porta dei file, chiusa nella prima release della bottega: un pezzo che
# entra da un file è l'unico che non passa da noi, e nel flavor che va sul Play
# Store una skill con ``scripts/`` presa da un file è codice scaricato, su cui la
# regola del Play non è ancora chiarita. Si riapre insieme al catalogo in rete.
# Chiusa in tutti e due i flavor perché il core non sa in quale gira.
FILE_DOOR_OPEN = False


def _file_door() -> None:
    if not FILE_DOOR_OPEN:
        raise CommandError("unavailable", "store files are not available in this version")


async def store_export(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    _file_door()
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
    _file_door()
    package = _package_from_params(params)
    workspace = ctx.get_workspace_root()
    detail = await asyncio.to_thread(_detail, workspace, package, _lang(params))
    detail["reviewed"] = False
    detail["texts"] = _texts_for_jenny(package)
    return {"ok": True, "item": detail}


async def store_import(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    _file_door()
    package = _package_from_params(params)
    try:
        item = await asyncio.to_thread(installer.install, ctx.get_workspace_root(), package,
                                       origin="file", reviewed=False)
    except installer.StoreError as exc:
        raise _error(exc) from exc
    return {"ok": True, "item": item.as_dict()}


# ── l'elenco delle app ──────────────────────────────────────────────────


async def _tell_the_house(ctx: CommandContext) -> None:
    """Dice a ogni schermo aperto di rileggere l'elenco delle Jenny App.

    La casa che fa il gesto si rilegge da sé, ma gli altri schermi no: il
    01/12/2026 un'app installata con una RPC mandata dal Mac non compariva nella
    pagina App del Titan finché il socket della casa non si è riaperto. È lo
    stesso avviso che manda il turno dell'agente quando cambia un'app
    (``_sync_apps_and_notify``). Il gesto è già riuscito: un avviso che non parte
    va nel log, non fa fallire l'installazione.
    """
    bus = getattr(ctx, "bus", None)
    if bus is None:
        return
    from jenny.bus.events import WEBSOCKET_CHANNEL, OutboundMessage

    try:
        await bus.publish_outbound(OutboundMessage(
            channel=WEBSOCKET_CHANNEL, chat_id="webui", content="",
            metadata={"_apps_list_changed": True}))
    except Exception:
        logger.exception("store: could not tell the house that the app list changed")


def _changes_the_apps(command: Command) -> Command:
    """*command*, che a gesto riuscito fa rileggere l'elenco delle app agli schermi."""

    @functools.wraps(command)
    async def run(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
        out = await command(ctx, params)
        await _tell_the_house(ctx)
        return out

    return run


STORE_COMMANDS = {
    "store.list": store_list,
    "store.refresh": store_refresh,
    "store.get": store_get,
    "store.installed": store_installed,
    # I gesti che mettono, tolgono o cambiano un'app installata.
    "store.install": _changes_the_apps(store_install),
    "store.take": _changes_the_apps(store_take),
    "store.update": _changes_the_apps(store_update),
    "store.remove": _changes_the_apps(store_remove),
    "store.restore": _changes_the_apps(store_restore),
    "store.purge": store_purge,
    "store.toggle": store_toggle,
    "store.export": store_export,
    "store.inspect": store_inspect,
    "store.import": _changes_the_apps(store_import),
}
