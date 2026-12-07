"""Posare un'app su una bacheca: una polaroid che **e'** l'app.

L'app non entra nel cassetto di un'altra scheda: ha la sua polaroid, col suo
valore al posto della foto, e il tocco apre il suo schermo. Se c'entra con una
scheda che c'e' gia' (il portafoglio con «ETF»), le due si legano con un filo.

Un solo posto per le strade che lo fanno — l'RPC ``board.card.add``
dell'interfaccia, il tool ``app`` di Jenny quando l'utente glielo chiede e
l'avvio di un flusso che legge un'app — cosi' la scheda nasce uguale chiunque
la chieda. Scrive come ``user``: una posa la decide l'utente (anche quando la
chiede a Jenny, e allora la scheda porta ``appBy: "jenny-on-request"``). Di sua iniziativa Jenny non posa niente:
propone dalla busta (``add_app_card``).
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from jenny.board import model
from jenny.board.store import mutate_board, read_board


def find_card(board: dict[str, Any], ref: str) -> dict[str, Any] | None:
    """Una scheda per id o per titolo (senza badare a maiuscole e accenti).

    L'unica ricerca per nome delle schede: la usano la bacheca, la posa delle app e
    il tool cron, cosi' «ciliegio» trova «Ciliégio» da tutte le strade. Prima l'id;
    poi lo slug del titolo, ma solo se una scheda sola ce l'ha: con due «Rosa» non
    sceglie a caso, e il chiamante elenca le schede (con gli id) per farla scegliere.
    """
    ref = str(ref or "").strip()
    card = model.card_by_id(board, ref) if model.is_valid_id(ref) else None
    if card is not None:
        return card
    want = model.slugify(ref, fallback="")
    if not want:
        return None
    matches = [c for c in board["cards"] if model.slugify(c["title"], fallback="") == want]
    return matches[0] if len(matches) == 1 else None


def tie(board: dict[str, Any], a: str, b: str, by: str = model.USER) -> bool:
    """Un filo fra *a* e *b*, se non c'e' gia' e la bacheca ne ha posto."""
    if a == b or any({c["a"], c["b"]} == {a, b} for c in board["connections"]):
        return False
    if len(board["connections"]) >= model.MAX_CONNECTIONS:
        return False
    board["connections"].append({"a": a, "b": b, "label": "", "by": by})
    return True


def app_size(workspace: Path | None, slug: str) -> str | None:
    """La taglia della scheda di *slug*: nessuna. La scheda-app e' la sua icona, con
    l'ingombro di una polaroid; le schedine dei componenti stanno accanto, ognuna col
    suo posto (``board/view.py``). Le schede posate prima, con la taglia della
    striscia, la perdono al primo :func:`refresh_app_cards`."""
    del workspace, slug
    return None


def app_title(workspace: Path | None, slug: str) -> str:
    """Il nome dell'app sulla sua scheda: lo legge l'utente, quindi nella sua lingua."""
    from jenny.apps.data_home import user_language
    from jenny.apps.manifest import find_app

    if workspace is not None:
        app = find_app(workspace, slug)
        if app is not None and app.manifest is not None:
            return app.manifest.name_for(user_language(None, None, None))
    return slug


def rename_app_cards(roots: Iterable[Path], slug: str, old: str, new: str) -> int:
    """Le schede di *slug* che portano ancora il nome *old* prendono *new*: quante.

    Una scheda-app nasce col nome dell'app (:func:`place_app`) e da lì è sua:
    quando un aggiornamento cambia il nome, lo segue solo la scheda che nessuno ha
    rinominato, cioè quella che ha ancora il nome di prima.
    """
    if not old or not new or old == new:
        return 0
    count = 0
    for root in roots:
        if read_board(root) is None:
            continue

        def apply(board: dict[str, Any]) -> bool:
            nonlocal count
            hit = [c for c in board["cards"]
                   if (c.get("app") or {}).get("slug") == slug and c.get("title") == old]
            for card in hit:
                card["title"] = new
            count += len(hit)
            return bool(hit)

        mutate_board(root, apply)
    return count


def place_app(root: Path, slug: str, *, params: dict[str, Any] | None = None,
              link: Any = None, near: tuple[float, float] | None = None,
              title: str | None = None, by: str | None = None,
              workspace: Path | None = None) -> str:
    """Posa *slug* sul quaderno *root*. Torna dove, in parole.

    Nasce una scheda che **e'** l'app: la sua icona, con le schedine accanto. Con
    *link* (id o titolo di una scheda) la nuova scheda si lega a quella con un
    filo, e nasce accanto. ``ValueError`` con un messaggio che si legge se non
    si puo'.
    """
    from jenny.board.cron_link import notes_on_disk
    from jenny.config.paths import get_workspace_path

    try:
        ws = workspace or get_workspace_path()
    except Exception:  # noqa: BLE001
        ws = None
    params = dict(params or {})
    # Una sola app conduce un quaderno (``jenny/apps/conduct.py``).
    from jenny.apps.conduct import check_can_place

    check_can_place(ws, root, slug)
    name = title or app_title(ws, slug)
    size = app_size(ws, slug)
    box = model.card_box({"size": size})
    notes = notes_on_disk(root.name, ws)
    done: dict[str, Any] = {}

    def apply(board: dict[str, Any]) -> None:
        nonlocal near
        other = None
        if link:
            other = find_card(board, str(link))
            if other is None:
                titles = ", ".join(
                    f"«{c['title']}» ({c['id']})" for c in board["cards"]
                ) or "none"
                raise ValueError(f"No card {link!r} on this board (cards: {titles}).")
        if model.is_full(board, notes):
            raise ValueError("The board is full: the user has to remove a card first.")
        taken = {c["id"] for c in board["cards"]} | model.removed_card_ids(board)
        card_id = model.unique_id(model.slugify(name), taken)
        if near is None and other is not None:
            ow, oh = model.card_box(other)
            near = (other["pos"]["x"] + ow + box[0] / 2, other["pos"]["y"] + oh / 2)
        target = (near[0] - box[0] / 2, near[1] - box[1] / 2) if near is not None else None
        x, y = model.free_slot(board, notes, box=box, near=target)
        card = model.normalize_board({"cards": [{
            "id": card_id, "title": name, "titleBy": model.USER, "pages": [],
            "pos": {"x": x, "y": y, "by": model.USER}, "glyph": "",
            "userSections": [], "created": model.now_iso(),
            "app": {"slug": slug, "params": params},
            **({"size": size} if size else {}),
        }]})["cards"][0]
        if by:
            card["appBy"] = by
        board["cards"].append(card)
        where = f"as the card «{name}»"
        if other is not None:
            where += (f", tied to «{other['title']}»" if tie(board, card_id, other["id"])
                      else f" (no thread to «{other['title']}»: the board has no room for one)")
        done.update(where=where, card=card_id)

    mutate_board(root, apply)
    return str(done["where"])


def settle_app_card(root: Path, card_id: str, *, params: dict[str, Any],
                    link: Any = None) -> str:
    """Dà parametri e filo alla scheda-app *card_id* che c'è già, invece di farne un'altra.

    Serve alla scheda con cui un'app nata in un quaderno arriva sulla sua bacheca
    (senza parametri, senza filo): la prima posa che Jenny chiede per lei la
    completa, così sulla bacheca non restano due schede della stessa app.
    ``ValueError`` con un messaggio che si legge se la scheda da legare non c'è.
    """
    done: dict[str, Any] = {}

    def apply(board: dict[str, Any]) -> None:
        card = model.card_by_id(board, card_id)
        if card is None or not isinstance(card.get("app"), dict):
            raise ValueError("The app's card is no longer on this board.")
        other = None
        if link:
            other = find_card(board, str(link))
            if other is None:
                titles = ", ".join(
                    f"«{c['title']}» ({c['id']})" for c in board["cards"]
                ) or "none"
                raise ValueError(f"No card {link!r} on this board (cards: {titles}).")
        card["app"] = {**card["app"], "params": dict(params)}
        where = f"as the card «{card['title']}»"
        if other is not None:
            tied = any({c["a"], c["b"]} == {card_id, other["id"]} for c in board["connections"])
            where += (f", tied to «{other['title']}»" if tied or tie(board, card_id, other["id"])
                      else f" (no thread to «{other['title']}»: the board has no room for one)")
        done["where"] = where

    mutate_board(root, apply)
    return str(done["where"])


def refresh_app_cards(workspace: Path, slug: str | None = None) -> int:
    """Riallinea la taglia delle schede-app al manifest della loro app. Torna quante.

    La taglia sta sulla scheda (il posto libero la usa senza leggere le app), ma
    viene dal manifest: quando Jenny cambia un'app, o all'avvio dopo un
    aggiornamento, le schede che la mostrano prendono la taglia nuova. Senza
    *slug*, tutte le app di tutti i quaderni.
    """
    from jenny.config.paths import get_wikis_path
    from jenny.utils.wiki_paths import discover_wiki_roots

    sizes: dict[str, str | None] = {}
    changed = 0
    for _name, root in sorted(discover_wiki_roots(get_wikis_path(workspace)).items()):
        from jenny.board.store import read_board

        board = read_board(root)
        if board is None:
            continue
        todo = []
        for card in board["cards"]:
            app = card.get("app")
            if not isinstance(app, dict) or (slug is not None and app.get("slug") != slug):
                continue
            want = sizes.setdefault(app["slug"], app_size(workspace, app["slug"]))
            if card.get("size") != want:
                todo.append((card["id"], want))
        if not todo:
            continue

        def apply(b: dict[str, Any], todo=todo) -> None:
            for card_id, want in todo:
                card = model.card_by_id(b, card_id)
                if card is None:
                    continue
                if want:
                    card["size"] = want
                else:
                    card.pop("size", None)

        mutate_board(root, apply)
        changed += len(todo)
    return changed
