"""Le scritture della bacheca dall'interfaccia: i comandi ``board.*``.

Sono comandi RPC e non rotte per la ragione di ``webui/commands.py``: una nota o
una correzione sono testo libero, e una foto sono byte. Tutte le scritture di
``board.json`` passano dall'imbuto (:func:`jenny.board.store.mutate_board`)
come ``user``: è l'utente che sposta, risponde alla busta, aggiunge e toglie
sezioni. Un promemoria non sta nella bacheca: è un job dello scheduler
(``board.reminder.*``, v. :mod:`jenny.board.edit`).

Ogni comando prende ``wiki`` (il nome del quaderno) e risolve la cartella lato
server; nessun percorso arriva dal client, tranne il nome di una pagina che si
confronta con le pagine che esistono.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.board import edit, model
from jenny.board.store import (
    mutate_board,
    read_board,
    read_card_summary,
)
from jenny.webui.commands import (
    CommandContext,
    CommandError,
    _require_wiki_enabled,
    _wikis_dir,
)

# Una foto per una sezione: il client la riduce prima di mandarla (lato lungo
# 1600 px, JPEG), quindi questo tetto è una rete, non un limite che si incontra.
MAX_PHOTO_BYTES = 6_000_000
_PHOTO_EXT = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


def _project(ctx: CommandContext, params: Mapping[str, Any]) -> Path:
    from jenny.utils.wiki_paths import is_wiki_root, notebook_dir

    _require_wiki_enabled()
    name = params.get("wiki")
    root = notebook_dir(_wikis_dir(ctx), name) if isinstance(name, str) else None
    if root is None or not is_wiki_root(root):
        raise CommandError("bad_request", "wiki required")
    return root


def _card_id(params: Mapping[str, Any], key: str = "card") -> str:
    value = params.get(key)
    if not model.is_valid_id(value):
        raise CommandError("bad_request", f"invalid {key}")
    return str(value)


def _number(params: Mapping[str, Any], key: str) -> float:
    value = params.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CommandError("bad_request", f"{key} must be a number")
    return float(value)


def _need_card(board: dict[str, Any], card_id: str) -> dict[str, Any]:
    card = model.card_by_id(board, card_id)
    if card is None:
        raise CommandError("not_found", "card not found")
    return card


def _cron(ctx: CommandContext) -> Any:
    return ctx.get_cron_service() if ctx.get_cron_service is not None else None


def _timezone() -> str | None:
    """Il fuso dell'utente: ``cron_link.user_timezone``, l'unico che lo legge."""
    from jenny.board.cron_link import user_timezone

    return user_timezone()


# ── lastSeen / lastOpened ────────────────────────────────────────────────────


async def board_seen(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """«L'ultima volta»: la bacheca aperta, o un cassetto aperto."""
    root = _project(ctx, params)
    card_id = params.get("card")
    stamp = model.now_iso()

    def apply(board: dict[str, Any]) -> bool | None:
        if card_id is None:
            board["lastSeen"] = stamp
            return None
        card = model.card_by_id(board, str(card_id))
        if card is None:
            return False
        card["lastOpened"] = stamp
        return None

    if card_id is not None:
        _card_id(params)
    if not (root / "board" / "board.json").exists():
        return {"ok": True}
    await asyncio.to_thread(mutate_board, root, apply)
    return {"ok": True, "at": stamp}


# ── La forma: spostare ───────────────────────────────────────────────────────


# Gli oggetti appesi a una scheda, e il campo della scheda che ne tiene il posto.
_ATTACHED_POS = {"postit": "postitPos", "auto": "autoPos", "notes": "notesPos",
                 "photos": "photosPos"}
# Quelli che esistono anche per tutto il quaderno (``id`` vuoto), e il campo della
# bacheca che ne tiene il posto.
_NOTEBOOK_POS = {"postit": "notebookPostitPos", "auto": "notebookAutoPos"}
_COMPONENT_RE = re.compile(r"\A[a-z][a-z0-9_]{0,31}\Z")


async def board_move(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Trascina = sposta: la posizione diventa dell'utente, e Jenny non la tocca più."""
    root = _project(ctx, params)
    kind = params.get("kind", "card")
    pos = {"x": _number(params, "x"), "y": _number(params, "y"), "by": model.USER}

    if kind == "card":
        item = _card_id(params, "id")

        def apply(board: dict[str, Any]) -> None:
            _need_card(board, item)["pos"] = pos

        await asyncio.to_thread(mutate_board, root, apply)
    elif kind in _NOTEBOOK_POS and params.get("id") == model.NOTEBOOK:
        # Il post-it e l'etichetta di tutto il quaderno: il posto sta sulla bacheca.
        def apply_notebook(board: dict[str, Any]) -> None:
            board[_NOTEBOOK_POS[kind]] = pos

        await asyncio.to_thread(mutate_board, root, apply_notebook)
    elif kind == "component":
        # Una schedina dell'app di una scheda-app: si sposta, non si toglie (la toglie solo
        # chi toglie l'icona, cioè l'app).
        card_id = _card_id(params, "id")
        comp = params.get("component")
        if not isinstance(comp, str) or not _COMPONENT_RE.match(comp):
            raise CommandError("bad_request", "component must be the id of a component")

        def apply_component(board: dict[str, Any]) -> None:
            card = _need_card(board, card_id)
            if not isinstance(card.get("app"), dict):
                raise CommandError("bad_request", "only an app's card has components")
            card["componentsPos"] = {**(card.get("componentsPos") or {}), comp: pos}

        await asyncio.to_thread(mutate_board, root, apply_component)
    elif kind in _ATTACHED_POS:
        # Il post-it delle attese, l'etichetta dei cron, quello lilla delle note, la
        # galleria: l'id e' quello della scheda, il posto e' un campo suo.
        card_id = _card_id(params, "id")

        def apply_attached(board: dict[str, Any]) -> None:
            _need_card(board, card_id)[_ATTACHED_POS[kind]] = pos

        await asyncio.to_thread(mutate_board, root, apply_attached)
    else:
        raise CommandError("bad_request",
                           "kind must be card, postit, auto, notes, photos or component")
    return {"ok": True}


# ── Le schede dell'utente: crea, rinomina, togli, rimetti ────────────────────
#
# Fino al 06/10/2026 la bacheca cambiava forma solo dalla busta. Adesso è anche
# dell'utente nel senso pieno: una scheda si crea dal «+» o tenendo premuto il
# muro vuoto, si rinomina, si toglie con un Annulla. Jenny continua a non poter
# fare niente di tutto questo da sola (``ownership_violations``): queste
# scritture sono ``user``, e la loro logica sta in ``jenny/board/edit.py``,
# che le condivide con l'editore dei quaderni.


async def board_card_add(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Una scheda nuova, dove l'utente l'ha chiesta (``near``) o al centro della vista.

    Nasce vuota: niente pagine (le attacca Jenny col tool ``board`` o
    l'editore), il titolo e il posto sono dell'utente.
    """
    root = _project(ctx, params)
    app = params.get("app")
    if isinstance(app, Mapping):
        # Una scheda che **e'** un'app: la polaroid porta il suo valore.
        return await _card_from_app(ctx, root, app, params)
    glyph = params.get("glyph") if isinstance(params.get("glyph"), str) else ""
    made, _redraw = await asyncio.to_thread(edit.add_card, root, params.get("title"), glyph=glyph,
                               near=_near(params))
    return {"ok": True, "card": {"id": made["id"], "title": made["title"], "pos": made["pos"]}}


def _app_params(workspace: Path, slug: Any, raw: Any) -> tuple[str, dict[str, Any]]:
    """Lo slug di un'app che esiste e i parametri che il suo riassunto
    dichiara: nient'altro passa."""
    from jenny.apps.manifest import SLUG_RE, find_app

    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise CommandError("bad_request", "invalid app")
    app = find_app(workspace, slug)
    if app is None or app.manifest is None:
        raise CommandError("not_found", "app not found")
    declared = app.manifest.section.params if app.manifest.section is not None else {}
    given = raw if isinstance(raw, Mapping) else {}
    unknown = sorted(set(given) - set(declared))
    if unknown:
        raise CommandError("bad_request", f"unknown params: {', '.join(unknown)}")
    return slug, {k: v for k, v in given.items() if isinstance(v, (str, int, float, bool))}


async def _card_from_app(ctx: CommandContext, root: Path, app: Mapping[str, Any],
                         params: Mapping[str, Any]) -> dict[str, Any]:
    from jenny.board.place import place_app

    workspace = ctx.get_workspace_root()
    slug, app_params = _app_params(workspace, app.get("slug"), app.get("params"))
    title = model.clean_text(params.get("title"), model.MAX_TITLE) or None
    from jenny.board.placements import placed_slugs

    fresh = slug not in await asyncio.to_thread(placed_slugs, root)
    try:
        where = await asyncio.to_thread(place_app, root, slug, params=app_params, near=_near(params),
                           title=title, workspace=workspace, link=params.get("link") or None)
    except ValueError as exc:
        raise CommandError("conflict", str(exc)) from exc
    if fresh:
        # Posata adesso dall'utente: un'app che conduce dice a Jenny da dove si parte,
        # come quando la posa lei o arriva dalla bottega.
        from jenny.apps import functions

        await functions.started(workspace, slug, root.name)
    board = await asyncio.to_thread(read_board, root)
    card = next((c for c in reversed((board or {}).get("cards") or [])
                 if (c.get("app") or {}).get("slug") == slug), None)
    return {"ok": True, "where": where,
            "card": {"id": card["id"], "title": card["title"], "pos": card["pos"]} if card
            else None}


async def board_card_rename(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Il nome di una scheda diventa dell'utente: Jenny non lo riscrive più."""
    root = _project(ctx, params)
    await asyncio.to_thread(edit.rename_card, root, _card_id(params, "id"), params.get("title"))
    return {"ok": True}


async def board_card_remove(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Togli una scheda, con un Annulla: v. :func:`jenny.board.edit.remove_card`."""
    root = _project(ctx, params)
    entry = await edit.remove_card(root, _card_id(params, "id"), cron=_cron(ctx))
    return {"ok": True, "title": entry["card"]["title"]}


async def board_card_restore(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """L'Annulla di «Togli»: v. :func:`jenny.board.edit.restore_card`."""
    root = _project(ctx, params)
    await edit.restore_card(root, _card_id(params, "id"), cron=_cron(ctx))
    return {"ok": True}


# ── La busta ─────────────────────────────────────────────────────────────────


def _near(params: Mapping[str, Any]) -> tuple[float, float] | None:
    """Il punto del muro che l'utente sta guardando, se il client lo manda."""
    raw = params.get("near")
    if not isinstance(raw, Mapping):
        return None
    x, y = raw.get("x"), raw.get("y")
    if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, (int, float)) \
            or not isinstance(y, (int, float)):
        return None
    return (max(-model.WALL_MAX, min(model.WALL_MAX, float(x))),
            max(-model.WALL_MAX, min(model.WALL_MAX, float(y))))


async def board_connection_remove(
    ctx: CommandContext, params: Mapping[str, Any]
) -> dict[str, Any]:
    """Togliere un filo: l'utente sempre, Jenny mai (propone)."""
    root = _project(ctx, params)
    await asyncio.to_thread(edit.disconnect, root, _card_id(params, "a"), _card_id(params, "b"))
    return {"ok": True}


async def board_offboard_want(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """«Voglio vederla in bacheca»: la pagina prende subito una scheda sua.

    La scheda ha il titolo della pagina e nasce accanto a quella da cui si
    arriva (``from``), o al centro della vista. Fino al 27/11/2026 era una
    richiesta lasciata alla passata della bacheca, che rispondeva con una
    proposta nella busta: due attese per una cosa che l'utente ha già deciso.
    """
    root = _project(ctx, params)
    # Il lettore ha in mano il bersaglio del link com'e' scritto
    # (``[[dormienza]]``, senza ``.md``): si risolve come lo risolve
    # ``/api/page``, e si registra la pagina vera.
    page = await _resolve_page(root, params.get("page"))
    origin = params.get("from")

    def add() -> dict[str, Any]:
        from jenny.board.view import wiki_titles

        title = wiki_titles(root).get(page) or Path(page).stem
        made, _redraw = edit.add_card(
            root, title, pages=[page], near=_near(params),
            near_card=origin if model.is_valid_id(origin) else None)
        return made

    made = await asyncio.to_thread(add)
    return {"ok": True, "card": {"id": made["id"], "title": made["title"], "pos": made["pos"]}}


async def board_preview(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Conta un'anteprima di una pagina fuori bacheca.

    Le pagine aperte spesso in anteprima sono proprio quelle che la bacheca sta
    trascurando: il conto lo legge la passata della bacheca (e il lint), non
    l'interfaccia.
    """
    root = _project(ctx, params)
    page = await _resolve_page(root, params.get("page"))

    def apply(board: dict[str, Any]) -> None:
        previews = dict(board.get("previews") or {})
        previews[page] = int(previews.get(page) or 0) + 1
        board["previews"] = previews

    if (root / "board" / "board.json").exists():
        await asyncio.to_thread(mutate_board, root, apply)
    return {"ok": True}


async def _resolve_page(root: Path, page: Any) -> str:
    """Il percorso vero di una pagina, anche da un bersaglio di link senza ``.md``."""
    from jenny.board.view import wiki_titles

    titles = await asyncio.to_thread(wiki_titles, root)
    if isinstance(page, str) and page not in titles and ".." not in page:
        from jenny.utils.wiki_paths import resolve_wikilink

        resolved = await asyncio.to_thread(resolve_wikilink, root, page)
        if resolved is not None:
            page = resolved.relative_to(root / "wiki").as_posix()
    if not isinstance(page, str) or page not in titles:
        raise CommandError("not_found", "page not found")
    return page


# ── Le correzioni ────────────────────────────────────────────────────────────


async def board_fix(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """«Correggi» su una sezione: una riga detta dall'utente, nel diario e in
    fondo alla pagina da cui la sezione viene (``board/corrections.py``)."""
    from jenny.board.corrections import create_correction

    root = _project(ctx, params)
    card_id = _card_id(params)
    section_title = params.get("section")
    text = params.get("text")
    if not isinstance(section_title, str) or not section_title.strip():
        raise CommandError("bad_request", "section required")
    if not isinstance(text, str) or not text.strip():
        raise CommandError("bad_request", "text required")
    if len(text.encode("utf-8")) > 8000:
        raise CommandError("too_large", "correction too long")
    board = await asyncio.to_thread(read_board, root)
    card = model.card_by_id(board or {}, card_id)
    summary = await asyncio.to_thread(read_card_summary, root, card_id)
    if card is None or summary is None:
        raise CommandError("not_found", "card not found")
    section = next((s for s in summary["sections"] if s["title"] == section_title), None)
    if section is None:
        raise CommandError("not_found", "section not found")
    try:
        result = await asyncio.to_thread(
            create_correction, root, card_id=card_id, card_title=card["title"],
            section=section_title, sources=section["sources"], correction=text,
        )
    except FileNotFoundError as exc:
        raise CommandError("not_found", str(exc)) from exc
    return {"ok": True, **result}


# ── Le sezioni dell'utente ───────────────────────────────────────────────────


async def board_section_add(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Aggiungi una sezione a un cassetto: nota, promemoria o foto."""
    root = _project(ctx, params)
    card_id = _card_id(params)
    kind = params.get("kind")
    if kind not in model.SECTION_KINDS:
        raise CommandError("bad_request", "invalid kind")
    if kind in ("micro", "cron"):
        # Un cron nasce da Jenny, su richiesta, col suo job: dal cassetto si
        # chiede a parole. Una micro app non nasce piu'.
        raise CommandError("bad_request", f"a {kind} section is made by Jenny, not added")
    if kind == "app":
        # Un'app non entra nel cassetto di un'altra scheda: e' una polaroid
        # sua, legata a questa da un filo. Le sezioni ``app`` che ci sono gia'
        # (le micro app migrate) restano e si disegnano.
        raise CommandError("bad_request",
                           "an app is a card of its own: use board.card.add with app and link")
    if kind == "note":
        sid = await asyncio.to_thread(edit.add_note, root, card_id, params.get("text"),
                         timezone_name=_timezone())
    elif kind == "reminder":
        # Come ``board.reminder.add`` con la scheda: dal cassetto, il promemoria è suo.
        sid = await _add_reminder(ctx, root, card_id, params)
    else:
        sid = await _add_photo(root, card_id, params)
    return {"ok": True, "id": sid}


async def _add_photo(root: Path, card_id: str, params: Mapping[str, Any]) -> str:
    """Una foto nel cassetto: solo dall'interfaccia, che ha i byte."""
    from jenny.board.sections import PHOTOS_DIR
    from jenny.utils.path import atomic_write

    await asyncio.to_thread(edit.card_id_of, root, card_id)
    mime = params.get("mime")
    data = params.get("data")
    if mime not in _PHOTO_EXT or not isinstance(data, str):
        raise CommandError("bad_request", "photo must be jpeg, png or webp")
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise CommandError("bad_request", "invalid photo data") from exc
    if len(raw) > MAX_PHOTO_BYTES:
        raise CommandError("too_large", "photo too large")
    name = f"{card_id}-{model.now_iso()[:19].replace(':', '').replace('-', '')}"
    rel = f"{PHOTOS_DIR}/{name}{_PHOTO_EXT[mime]}"
    await asyncio.to_thread(atomic_write, root / rel, raw)
    section = {"kind": "photo", "created": model.now_iso(), "path": rel,
               "caption": model.clean_text(params.get("caption"), model.MAX_TEXT)}
    # Con una nota, la foto è anche una riga [said] del diario (prima della
    # sezione, come una nota): Dream la porta nella wiki. Senza nota
    # non c'è niente da portare, e nessuna riga.
    if section["caption"]:
        from jenny.board.sections import journal_note

        try:
            section["journalLine"] = await asyncio.to_thread(
                journal_note, root, section["caption"], photo=rel, timezone_name=_timezone())
        except OSError as exc:
            logger.warning("board: photo note not journaled in {}: {}", root.name, exc)

    def apply(board: dict[str, Any]) -> None:
        card = edit.need_card(board, card_id)
        section["id"] = model.unique_id("s-photo", [s["id"] for s in card["userSections"]])
        card["userSections"].append(section)

    await asyncio.to_thread(mutate_board, root, apply)
    return str(section["id"])


async def board_section_update(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Modifica una nota o la nota di una foto."""
    root = _project(ctx, params)
    card_id = _card_id(params)
    sid = _card_id(params, "id")
    board = await asyncio.to_thread(read_board, root)
    card = model.card_by_id(board or {}, card_id)
    if card is None:
        raise CommandError("not_found", "card not found")
    section = next((s for s in card["userSections"] if s["id"] == sid), None)
    if section is None:
        raise CommandError("not_found", "section not found")
    if section["kind"] == "note":
        await asyncio.to_thread(edit.update_note, root, card_id, sid, params.get("text"),
                   timezone_name=_timezone())
    elif section["kind"] == "photo":
        await asyncio.to_thread(edit.update_photo_caption, root, card_id, sid, params.get("text"),
                   timezone_name=_timezone())
    else:
        # Un promemoria si corregge per id (``board.reminder.update``): è un job.
        raise CommandError("bad_request", "only notes and photos can be edited here")
    return {"ok": True}


async def board_section_remove(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Togli una sezione. La wiki non cambia: togliere è una scelta di forma."""
    root = _project(ctx, params)
    await edit.remove_section(root, _card_id(params), _card_id(params, "id"),
                                    cron=_cron(ctx))
    return {"ok": True}


async def board_section_reorder(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """L'ordine delle sezioni aggiunte è dell'utente."""
    root = _project(ctx, params)
    card_id = _card_id(params)
    order = params.get("order")
    if not isinstance(order, list) or not all(isinstance(x, str) for x in order):
        raise CommandError("bad_request", "order must be a list of ids")

    def apply(board: dict[str, Any]) -> None:
        card = edit.need_card(board, card_id)
        rank = {sid: i for i, sid in enumerate(order)}
        card["userSections"].sort(key=lambda s: rank.get(s["id"], len(rank)))

    await asyncio.to_thread(mutate_board, root, apply)
    return {"ok": True}


# ── I promemoria: job dello scheduler ────────────────────────────────────────
#
# I nomi sul filo sono quelli di quando un promemoria era un'attesa di
# ``reminders.json``; dal 31/10/2026 è un job (v. :mod:`jenny.board.edit`), e
# l'id che il client manda è quello del job. «Fatto» e «Togli» tolgono il job
# (fatto lascia anche una riga di diario); un promemoria a data se ne va da sé
# quando suona.


def _every_ms(params: Mapping[str, Any]) -> Any:
    """La cadenza di un promemoria a condizione, come arriva (``every_ms``)."""
    return params.get("every_ms")


async def _add_reminder(ctx: CommandContext, root: Path, card: str,
                        params: Mapping[str, Any]) -> str:
    return await edit.add_reminder(
        root, card, params.get("text"), params.get("when"), cron=_cron(ctx),
        every_ms=_every_ms(params), why=params.get("why"), timezone_name=_timezone())


async def board_reminder_add(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Un promemoria nuovo: di una scheda (``card``) o di tutto il quaderno (``card`` vuoto).

    ``when`` è ``{kind: "date", date, precision}`` (un singolo) o ``{kind:
    "condition", app, params, field, op, value}`` con ``every_ms``, la cadenza
    scelta dall'utente (un ricorrente col filtro). Risponde con l'id del job.
    """
    root = _project(ctx, params)
    card = params.get("card") or model.NOTEBOOK
    if card != model.NOTEBOOK:
        card = _card_id(params)
    return {"ok": True, "id": await _add_reminder(ctx, root, card, params)}


async def board_reminder_done(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Un promemoria fatto: v. :func:`jenny.board.edit.close_reminder`."""
    root = _project(ctx, params)
    await edit.close_reminder(root, _card_id(params, "id"), cron=_cron(ctx),
                                    timezone_name=_timezone())
    return {"ok": True}


async def board_reminder_update(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Correggi un promemoria dal calendario di cura, per id: ``text``, ``when``,
    ``every_ms`` (solo per uno a condizione)."""
    root = _project(ctx, params)
    await edit.update_reminder(root, _card_id(params, "id"), cron=_cron(ctx),
                                     text=params.get("text"), when=params.get("when"),
                                     every_ms=_every_ms(params), timezone_name=_timezone())
    return {"ok": True}


async def board_reminder_drop(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Togli un promemoria dal calendario di cura: v. :func:`jenny.board.edit.drop_reminder`."""
    root = _project(ctx, params)
    await edit.drop_reminder(root, _card_id(params, "id"), cron=_cron(ctx))
    return {"ok": True}


def _notebook_job(ctx: CommandContext, root: Path, params: Mapping[str, Any]) -> tuple[Any, str]:
    """Lo scheduler e l'id del job ``params["job"]``, se è legato a questo quaderno.

    Il cassetto tocca solo i cron del suo quaderno, non la sveglia della chat
    personale: ``not_found`` per tutti gli altri.
    """
    job_id = _card_id(params, "job")
    cron = ctx.get_cron_service() if ctx.get_cron_service is not None else None
    if cron is None:
        raise CommandError("unavailable", "scheduler not running")
    job = cron.get_job(job_id)
    if job is None or job.notebook != root.name:
        raise CommandError("not_found", "job not found in this notebook")
    return cron, job_id


async def board_cron_pause(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Pausa e ripresa di un cron del quaderno, dal suo cassetto: ``paused: true|false``.

    Solo un job legato a questo quaderno: il cassetto non mette in pausa la
    sveglia della chat personale.
    """
    from jenny.board.cron_link import set_job_paused

    root = _project(ctx, params)
    cron, job_id = _notebook_job(ctx, root, params)
    result = await set_job_paused(cron, job_id, params.get("paused") is True)
    return {"ok": True, "result": result}


async def board_cron_remove(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """Togli un cron del quaderno dalla bacheca: il job e quel che ne resta sulla bacheca.

    Come la pausa, solo un job legato a questo quaderno. Lo smontaggio è quello di
    sempre, ``cron_link.detach_job``: tool, stanza dei promemoria e bacheca ne usano uno solo.
    """
    from jenny.board.cron_link import detach_job

    root = _project(ctx, params)
    cron, job_id = _notebook_job(ctx, root, params)
    result = await detach_job(cron, job_id)
    if result != "removed":
        raise CommandError("conflict", f"cron not removed: {result}")
    return {"ok": True}


BOARD_COMMANDS = {
    "board.card.add": board_card_add,
    "board.card.rename": board_card_rename,
    "board.card.remove": board_card_remove,
    "board.card.restore": board_card_restore,
    "board.cron.pause": board_cron_pause,
    "board.cron.remove": board_cron_remove,
    "board.seen": board_seen,
    "board.move": board_move,
    "board.connection.remove": board_connection_remove,
    "board.offboard.want": board_offboard_want,
    "board.preview": board_preview,
    "board.fix": board_fix,
    "board.section.add": board_section_add,
    "board.section.update": board_section_update,
    "board.section.remove": board_section_remove,
    "board.section.reorder": board_section_reorder,
    "board.reminder.add": board_reminder_add,
    "board.reminder.done": board_reminder_done,
    "board.reminder.update": board_reminder_update,
    "board.reminder.drop": board_reminder_drop,
}
