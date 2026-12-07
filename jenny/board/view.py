"""Quel che la bacheca e un cassetto mostrano, calcolato dal server.

Il client non legge mai ``board.json``: riceve una vista già risolta — i
segnali di ogni scheda, i post-it dei promemoria (i job del quaderno, v.
``jenny/board/cron_link.py::note_of``), le righe di «dall'ultima volta» successive all'ultima apertura, quante pagine stanno fuori bacheca. Così
le regole (un segnale per scheda, e in quale ordine) stanno in un posto solo, e
la WebView disegna e basta.

Le funzioni qui leggono file e non scrivono niente.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any

from jenny.board import model
from jenny.board.store import read_board, read_card_summary
from jenny.utils.wiki_paths import iter_wiki_pages

# Una sezione mini app che dice «allarme» o «dato vecchio» per una scheda.
# Iniettata: il calcolo legge i dati delle app (``jenny/board/sections.py``), e
# la vista della bacheca non deve sapere come.
AlertProbe = Callable[[Mapping[str, Any]], bool]

_EPOCH = datetime(1970, 1, 1).astimezone()
def wiki_titles(project_root: Path) -> dict[str, str]:
    """``{percorso relativo a wiki/: titolo}`` di ogni pagina del quaderno."""
    return dict(iter_wiki_pages(project_root / "wiki"))


def offboard_pages(board: Mapping[str, Any], titles: Mapping[str, str]) -> list[str]:
    """Le pagine che non stanno in nessun cassetto, in ordine di percorso."""
    owners = model.page_owners(board)
    return sorted(p for p in titles if p not in owners)


def missing_pages(board: Mapping[str, Any], titles: Mapping[str, str]) -> dict[str, list[str]]:
    """``{id scheda: [pagine]}`` dei riferimenti a pagine che sotto ``wiki/`` non ci sono.

    Il cassetto li nasconde già; li deve vedere chi cura la bacheca, perché
    nessuno li toglie da solo (v. :func:`jenny.board.edit.remove_pages`).
    """
    gone: dict[str, list[str]] = {}
    for card in board.get("cards") or []:
        dead = [p for p in card.get("pages") or [] if p not in titles]
        if dead:
            gone[card["id"]] = dead
    return gone


def _stamp(value: Any) -> datetime:
    return model.parse_iso(value) or _EPOCH


def card_last_change(card: Mapping[str, Any], summary: Mapping[str, Any] | None) -> datetime:
    """L'ultima volta che il cassetto è cambiato: un riassunto riscritto, o la nascita."""
    moments = [_stamp(card.get("created"))]
    for section in (summary or {}).get("sections") or []:
        moments.append(_stamp(section.get("changed")))
    return max(moments)


def card_signal(
    card: Mapping[str, Any],
    summary: Mapping[str, Any] | None,
    notes: list[dict[str, Any]],
    *,
    today: date | None = None,
    alert: bool = False,
) -> str | None:
    """L'unico segnale di una scheda, nell'ordine di priorità del disegno.

    1. ``alert`` — un problema (una sezione mini app in allarme o ferma);
    2. ``soon`` — un promemoria a data vicino (*notes* sono le righe dei post-it);
    3. ``new`` — il cassetto è cambiato dopo l'ultima volta che l'hai aperto.

    Nessun segnale vuol dire «tutto tranquillo». Uno solo, al massimo: se
    qualcosa si accende, deve voler dire che conta.
    """
    if alert:
        return "alert"
    nxt = model.next_note(notes, card["id"])
    if nxt is not None and model.note_is_soon(nxt, today):
        return "soon"
    if summary and card_last_change(card, summary) > _stamp(card.get("lastOpened")):
        return "new"
    return None


def _place_near(
    board: Mapping[str, Any],
    notes: list[dict[str, Any]],
    near: tuple[float, float],
    box: tuple[float, float],
    placed: list[tuple[float, float, float, float]],
    anchor: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    """Il posto libero più vicino a *near* per un oggetto di ingombro *box*.

    Calcolato e non salvato: l'oggetto nasce accanto alla sua scheda senza
    coprire niente (né le schede né gli altri oggetti già messi in questo giro),
    e resta lì finché qualcuno non lo porta altrove. Con *anchor* (il riquadro
    della scheda) «vicino» si misura dal bordo della scheda: vedi
    :func:`model.free_slot`.
    """
    x, y = model.free_slot(board, notes, box=box, near=near, extra=placed, anchor=anchor)
    placed.append((x, y, x + box[0], y + box[1]))
    return {"x": x, "y": y, "by": model.JENNY}


def _place_free(
    board: Mapping[str, Any],
    notes: list[dict[str, Any]],
    box: tuple[float, float],
    placed: list[tuple[float, float, float, float]],
) -> dict[str, Any]:
    """Il primo posto libero del muro per un oggetto senza scheda (di tutto il quaderno)."""
    x, y = model.free_slot(board, notes, box=box, extra=placed)
    placed.append((x, y, x + box[0], y + box[1]))
    return {"x": x, "y": y, "by": model.JENNY}


def _postit_pos(
    board: Mapping[str, Any],
    notes: list[dict[str, Any]],
    card: Mapping[str, Any],
    placed: list[tuple[float, float, float, float]],
) -> dict[str, Any]:
    """Il posto del post-it delle attese finché l'utente non lo sposta: vicino
    all'angolo in basso a destra della sua polaroid."""
    w, h = model.card_box(card)
    near = (float(card["pos"]["x"]) + w * 0.6, float(card["pos"]["y"]) + h * 0.75)
    return _place_near(board, notes, near, model.POSTIT_BOX, placed)


def _card_notes(card: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Le note dell'utente su una scheda, dalla più recente."""
    notes = [s for s in card.get("userSections") or [] if s.get("kind") == "note"]
    return sorted(notes, key=lambda s: s.get("created") or "", reverse=True)


def _card_photos(project_root: Path, card: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Le foto di una scheda il cui file c'è ancora, dalla più recente."""
    photos = [s for s in card.get("userSections") or []
              if s.get("kind") == "photo" and (project_root / str(s.get("path"))).is_file()]
    return sorted(photos, key=lambda s: s.get("created") or "", reverse=True)


def _app_card(workspace: Path, card: Mapping[str, Any], notebook: str = "") -> dict[str, Any]:
    """L'app di una scheda-app: la sua icona e le schedine che mostra adesso.

    La scheda **e'** l'app: un'icona, che toccata apre la sua home. Accanto, legate da
    un filo, le schedine dei suoi componenti (``jenny/apps/slip_view.py``): da leggere,
    e toccate aprono l'app su quella pagina. Quali, lo dice l'app (``show``,
    ``apps/path_state.py``); il posto lo calcola :func:`build_board_view`.
    ``hasScreen`` dice al tocco se aprire lo schermo dell'app o il cassetto.
    """
    from jenny.apps import path_state
    from jenny.apps.data_home import readings_dir
    from jenny.apps.manifest import find_app
    from jenny.apps.slip_view import slip_view
    from jenny.board.sections import section_view
    from jenny.store.covers import app_icon_url

    if not isinstance(card.get("app"), dict):
        return {}
    slug = card["app"]["slug"]
    params = card["app"].get("params") or {}
    # Il quaderno della bacheca, sempre: un'app che tiene i dati per quaderno ne filtra le
    # schedine (``where: {notebook: "$notebook"}``). Alla casa tornano i parametri della posa.
    seen = {**params, "notebook": notebook} if notebook else dict(params)
    section = {"id": model.APP_CARD, "kind": "app", "app": slug, "params": seen}
    view = section_view(workspace, section) or {}
    # ``live`` si apre; ``missing``, ``trashed`` e ``broken`` aprono il
    # cassetto, che dice cosa e' successo.
    state = view["state"] if view.get("state") in ("missing", "trashed", "broken") else "live"
    app = find_app(workspace, slug) if state == "live" else None
    manifest = app.manifest if app is not None else None
    out: dict[str, Any] = {"app": {
        "slug": slug, "params": params,
        "hasScreen": bool(view.get("hasScreen")), "state": state,
        "icon": view.get("icon") or "",
        # L'icona venuta con l'app dalla bottega: la polaroid è quella, non il glifo.
        "iconImage": app_icon_url(app.dir) if app is not None else None,
        "conducts": bool(manifest is not None and manifest.conducts),
    }}
    if manifest is None or not manifest.components:
        return out
    home = readings_dir(workspace, app, notebook or None) if app is not None else None
    comps = []
    for cid in path_state.shown(manifest, home):
        slip = slip_view(workspace, app, seen, component=cid)
        if slip:
            comps.append({"id": cid, "title": slip.get("title") or "", "opens": slip.get("opens"),
                          "slip": slip, "box": list(model.SLIP_BOX[slip["size"]])})
    out["components"] = comps
    return out


def automations(
    board: Mapping[str, Any], cron_jobs: Mapping[str, Any] | None, scope: str,
    replies: Mapping[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """I cron del quaderno con ambito *scope*, dal prossimo giro, ognuno col suo ultimo esito.

    Derivati dai job dello scheduler (``cron_link.notebook_jobs``), mai da una
    sezione del cassetto: il job è l'unica cosa che dice se un cron esiste.

    Un promemoria (``mode`` non ``monitor``) apre un discorso nella chat del
    quaderno: il suo esito porta anche ``replied``, se l'utente ha scritto dopo
    il suo ultimo giro (*replies*, per id del job: ``session.last_said.cron_replies``).
    Il post-it dice quello, non ripete il messaggio. Senza notizie, niente ``replied``.
    """
    from jenny.board.cron_link import result_of

    results = board.get("cronResults") or {}
    out = []
    for job_id, snap in (cron_jobs or {}).items():
        # Un job «una volta sola» già scattato resta nello store spento: non è più niente.
        if snap.get("scope") != scope or not (snap.get("enabled") or snap.get("paused")):
            continue
        item = dict(snap)
        result = result_of(results, job_id) or None
        if (result is not None and result.get("text") and snap.get("mode") != "monitor"
                and replies is not None and job_id in replies):
            result = {**result, "replied": bool(replies[job_id])}
        item["result"] = result
        out.append(item)
    out.sort(key=lambda a: (a.get("nextRunAtMs") is None, a.get("nextRunAtMs") or 0, a["id"]))
    return out


def board_notes(
    board: Mapping[str, Any], cron_jobs: Mapping[str, Any] | None,
    timezone_name: str | None = None,
) -> list[dict[str, Any]]:
    """Le righe dei post-it: i promemoria del quaderno che stanno sulla bacheca.

    Un promemoria è un job (``cron_link.notes_from_jobs``): un singolo a data o
    un ricorrente con un filtro. Quelli di una scheda nel cestino non si vedono,
    finché la scheda non torna.
    """
    from jenny.board.cron_link import notes_from_jobs

    return [n for n in notes_from_jobs(cron_jobs, timezone_name)
            if model.scope_state(board, n["card"]) != model.SCOPE_HIDDEN]


def _recurring(
    board: Mapping[str, Any], cron_jobs: Mapping[str, Any] | None, scope: str,
    replies: Mapping[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """I cron che si ripetono dell'ambito *scope*: le righe della sua etichetta.

    Un singolo e un ricorrente con un filtro sono promemoria, e stanno sul post-it
    (:func:`board_notes`): mai due volte.
    """
    from jenny.board.cron_link import is_note

    return [a for a in automations(board, cron_jobs, scope, replies)
            if not is_note((a.get("schedule") or {}).get("kind"), a.get("condition"),
                           a.get("once"))]


def build_board_view(
    project_root: Path,
    *,
    today: date | None = None,
    alert_probe: AlertProbe | None = None,
    workspace: Path | None = None,
    cron_jobs: Mapping[str, Any] | None = None,
    timezone_name: str | None = None,
    replies: Mapping[str, bool] | None = None,
) -> dict[str, Any]:
    """La risposta di ``GET /api/board``.

    Con *workspace*, una scheda che e' un'app porta anche le **schedine** dei componenti
    che l'app mostra adesso (``components``: ognuna coi suoi blocchi, l'ingombro e il
    posto).
    *cron_jobs* sono i job legati al quaderno (``{id: istantanea}``), presi sul
    loop da chi chiama: da loro vengono anche i promemoria dei post-it, nel fuso
    *timezone_name* (quello dell'utente, se non lo si dà).
    """
    from jenny.board.cron_link import user_timezone

    board = read_board(project_root)
    titles = wiki_titles(project_root)
    if board is None:
        return {
            "exists": False,
            "cards": [],
            "notes": [],
            "postits": [],
            "notePostits": [],
            "galleries": [],
            "autoLabels": [],
            "connections": [],
            "since": [],
            "offboard": len(titles),
            "pages": len(titles),
        }
    # I promemoria, dalla più vicina: un post-it per ogni scheda che ne ha, con le
    # sue prime righe e un filo verso la scheda, e quello libero del quaderno.
    notes = board_notes(board, cron_jobs, timezone_name or user_timezone())
    cards_out: list[dict[str, Any]] = []
    on_board: dict[str, dict[str, Any]] = {}
    for card in board["cards"]:
        summary = read_card_summary(project_root, card["id"])
        # L'app della scheda-app conta come una sezione: accende l'angolo
        # rosso e il ⟳ come le altre.
        live_sections = list(card.get("userSections") or [])
        if isinstance(card.get("app"), dict):
            live_sections.append({"id": model.APP_CARD, "kind": "app",
                                  "app": card["app"]["slug"],
                                  "params": card["app"].get("params") or {}})
        alert = bool(alert_probe and any(
            alert_probe(section) for section in live_sections
            if section.get("kind") == "app"
        ))
        # Il segno ⟳: la scheda ha qualcosa che gira da solo (un cron). E' un
        # segno, non un segnale: non e' rosso.
        auto = bool(_recurring(board, cron_jobs, card["id"]))
        on_board[card["id"]] = card
        cards_out.append({
            "id": card["id"],
            "title": card["title"],
            "glyph": card.get("glyph") or "",
            "pos": card["pos"],
            "box": list(model.card_box(card)),
            "pinned": card.get("pinned", False),
            "pages": len(card.get("pages") or []),
            "signal": card_signal(card, summary, notes, today=today, alert=alert),
            "auto": auto,
            **(_app_card(workspace, card, project_root.name) if workspace is not None else {}),
        })
    with_notes = {n["card"] for n in notes}
    placed: list[tuple[float, float, float, float]] = []
    postits = [
        {"card": card["id"],
         "pos": card.get("postitPos") or _postit_pos(board, notes, card, placed)}
        for card in board["cards"] if card["id"] in with_notes
    ]
    # Il post-it libero dei promemoria di tutto il quaderno: senza filo, dopo
    # quelli delle schede (i loro posti calcolati restano quelli di sempre).
    if model.NOTEBOOK in with_notes:
        postits.append({
            "card": model.NOTEBOOK,
            "pos": board.get("notebookPostitPos")
            or _place_free(board, notes, model.POSTIT_BOX, placed),
        })
    # Le note dell'utente, accorpate in un post-it lilla per scheda (sotto la
    # polaroid), e le sue foto in un mazzetto (a destra). Dopo i gialli, così i
    # posti calcolati dei gialli restano quelli di sempre.
    note_postits = []
    for card in board["cards"]:
        jots = _card_notes(card)
        if not jots:
            continue
        h = model.card_box(card)[1]
        near = (float(card["pos"]["x"]), float(card["pos"]["y"]) + h + 1)
        note_postits.append({
            "card": card["id"],
            "pos": card.get("notesPos")
            or _place_near(board, notes, near, model.NOTES_BOX, placed),
            "count": len(jots),
            "rows": [{"text": n.get("text") or "", "created": n.get("created") or ""}
                     for n in jots[:model.NOTE_ROWS]],
        })
    galleries = []
    for card in board["cards"]:
        photos = _card_photos(project_root, card)
        if not photos:
            continue
        w = model.card_box(card)[0]
        near = (float(card["pos"]["x"]) + w + 3, float(card["pos"]["y"]))
        galleries.append({
            "card": card["id"],
            "pos": card.get("photosPos")
            or _place_near(board, notes, near, model.GALLERY_BOX, placed),
            "count": len(photos),
            "photos": [{"id": p["id"], "path": p["path"], "caption": p.get("caption") or ""}
                       for p in photos[:model.GALLERY_SHOWN]],
        })
    # Le schedine delle app: accanto alla loro icona, una sotto l'altra, a destra. Il
    # posto scelto dall'utente resta suo; dopo i gialli, il lilla e le gallerie.
    for out in cards_out:
        comps = out.get("components")
        if not comps:
            continue
        card = on_board[out["id"]]
        mine = card.get("componentsPos") or {}
        w, _h = model.card_box(card)
        cx, cy = float(card["pos"]["x"]), float(card["pos"]["y"])
        below = cy
        for comp in comps:
            if comp["id"] in mine:
                comp["pos"] = mine[comp["id"]]
                continue
            box = (float(comp["box"][0]), float(comp["box"][1]))
            # Il posto giusto è proprio lì, a destra dell'icona: la ricerca su griglia
            # (passo 4) ci cadeva accanto e preferiva il bordo di sotto, col filo che
            # attraversava la polaroid. Solo se lì c'è altro si cerca intorno.
            spot = (cx + w + 2, below)
            rect = (spot[0], spot[1], spot[0] + box[0], spot[1] + box[1])
            if model.is_free(board, notes, rect, placed):
                placed.append(rect)
                comp["pos"] = {"x": spot[0], "y": spot[1], "by": model.JENNY}
            else:
                near = (cx + w + 2 + box[0] / 2, below + box[1] / 2)
                comp["pos"] = _place_near(board, notes, near, box, placed,
                                          anchor=(cx, cy, cx + w, cy + _h))
            below = comp["pos"]["y"] + box[1] + 1
    # Le etichette menta dei cron che si ripetono: una per scheda, col suo filo.
    # Dopo tutto il resto, così i posti calcolati degli altri oggetti non cambiano.
    # Un cron «una volta sola» è una data, e sta sul post-it (non qui).
    auto_labels = []
    for card in board["cards"]:
        rows = _recurring(board, cron_jobs, card["id"], replies)
        if not rows:
            continue
        w, h = model.card_box(card)
        cx, cy = float(card["pos"]["x"]), float(card["pos"]["y"])
        box = model.auto_box(len(rows))
        near = (cx - box[0] * 0.5, cy + h * 0.8)
        auto_labels.append({
            "card": card["id"],
            "pos": card.get("autoPos")
            or _place_near(board, notes, near, box, placed, anchor=(cx, cy, cx + w, cy + h)),
            "rows": rows,
        })
    # L'etichetta di tutto il quaderno: libera, senza filo, e c'è anche su una
    # bacheca senza schede.
    rows = _recurring(board, cron_jobs, model.NOTEBOOK, replies)
    if rows:
        auto_labels.append({
            "card": model.NOTEBOOK,
            "pos": board.get("notebookAutoPos")
            or _place_free(board, notes, model.auto_box(len(rows)), placed),
            "rows": rows,
        })
    last_seen = _stamp(board.get("lastSeen"))
    since = [row for row in board.get("since") or [] if _stamp(row.get("at")) > last_seen]
    offboard = offboard_pages(board, titles)
    return {
        "exists": True,
        "skeleton": board["skeleton"],
        "cards": cards_out,
        "notes": notes,
        "postits": postits,
        "postitRows": model.POSTIT_ROWS,
        "notePostits": note_postits,
        "galleries": galleries,
        "autoLabels": auto_labels,
        "autoRows": model.AUTO_ROWS,
        "connections": [
            c for c in board["connections"] if c["a"] in on_board and c["b"] in on_board
        ],
        "since": since,
        "offboard": len(offboard),
        "pages": len(titles),
        "lastSeen": board.get("lastSeen") or "",
        # A quale cassetto appartiene ogni pagina: la ricerca lo scrive accanto a
        # ogni risultato («in Acero», «fuori bacheca»).
        "pageOwners": model.page_owners(board),
        "full": model.is_full(board, notes),
    }


def build_card_view(
    project_root: Path,
    card_id: str,
    *,
    sections_resolver: Callable[[Mapping[str, Any], Mapping[str, Any]], dict[str, Any]]
    | None = None,
    corrections: list[dict[str, Any]] | None = None,
    cron_jobs: Mapping[str, Any] | None = None,
    timezone_name: str | None = None,
    replies: Mapping[str, bool] | None = None,
) -> dict[str, Any] | None:
    """La risposta di ``GET /api/board/card``, o ``None`` se la scheda non c'è.

    *cron_jobs* sono i job dello scheduler legati a questo quaderno (``{id:
    istantanea}``): i promemoria della scheda sono il suo calendario di cura, gli
    altri cron le sue ``automations``, col prossimo giro e l'esito.
    """
    from jenny.board.cron_link import notes_from_jobs, user_timezone

    board = read_board(project_root)
    if board is None:
        return None
    card = model.card_by_id(board, card_id)
    if card is None:
        return None
    titles = wiki_titles(project_root)
    summary = read_card_summary(project_root, card_id) or {}
    opened = _stamp(card.get("lastOpened"))
    sections = []
    for section in summary.get("sections") or []:
        sources = [
            {"path": p, "title": titles.get(p) or Path(p).stem, "exists": p in titles}
            for p in section.get("sources") or []
        ]
        sections.append({
            "title": section["title"],
            "text": section["text"],
            "sources": sources,
            "fresh": _stamp(section.get("changed")) > opened,
        })
    # Le sezioni nello stesso ordine dello scheletro del quaderno, così l'utente
    # sa sempre dove guardare; quelle che lo scheletro non conosce vanno in coda.
    order = {title: i for i, title in enumerate(board["skeleton"])}
    sections.sort(key=lambda s: order.get(s["title"], len(order)))
    by_id = {c["id"]: c for c in board["cards"]}
    connections = []
    for conn in board["connections"]:
        if card_id not in (conn["a"], conn["b"]):
            continue
        other = conn["b"] if conn["a"] == card_id else conn["a"]
        if other in by_id:
            connections.append({
                "to": other, "title": by_id[other]["title"], "label": conn["label"],
                "by": conn["by"],
            })
    user_sections = []
    notes = []
    photos = []
    # Il cassetto di una scheda che **e'** un'app comincia dall'app: la sua
    # striscia intera (la scheda senza schermo si apre qui, non altrove).
    own = ([{"id": model.APP_CARD, "kind": "app", "app": card["app"]["slug"],
             "params": card["app"].get("params") or {}, "own": True}]
           if isinstance(card.get("app"), dict) else [])
    for section in [*own, *(card.get("userSections") or [])]:
        # Un promemoria o un cron scritti prima del 20/10/2026 hanno ancora una
        # sezione, ma un promemoria è un job e un cron anche: si mostrano dal job,
        # nel calendario di cura o fra le ``automations``.
        if section.get("kind") in ("reminder", "cron"):
            continue
        resolved = dict(section)
        if sections_resolver is not None:
            resolved.update(sections_resolver(section, {
                "card": card["id"],
                "cronJobs": cron_jobs or {},
                "cronResults": board.get("cronResults") or {},
            }))
        # Le note e le foto dell'utente non sono sezioni fra le altre: sono i
        # due mazzetti sotto il brief, post-it lilla e polaroid
        # (``home-board-notes.js``, ``home-board-photos.js``).
        if section.get("kind") == "note":
            notes.append({key: resolved[key] for key in ("id", "text", "created", "status")
                          if key in resolved})
        elif section.get("kind") == "photo":
            photos.append({key: resolved[key] for key in
                           ("id", "path", "caption", "created", "exists", "status")
                           if key in resolved})
        else:
            user_sections.append(resolved)
    notes.sort(key=lambda n: n.get("created") or "", reverse=True)
    photos.sort(key=lambda p: p.get("created") or "", reverse=True)
    return {
        "id": card["id"],
        "title": card["title"],
        "glyph": card.get("glyph") or "",
        "pages": [
            {"path": p, "title": titles.get(p) or Path(p).stem}
            for p in card.get("pages") or [] if p in titles
        ],
        "generated": summary.get("generated") or "",
        "brief": summary.get("brief") or "",
        "sections": sections,
        # Il calendario di cura: i promemoria della scheda, dal più vicino. Il nome
        # sul filo resta ``reminders``.
        "reminders": [n for n in notes_from_jobs(cron_jobs, timezone_name or user_timezone())
                      if n["card"] == card_id],
        # I cron della scheda che si ripetono, dal prossimo giro.
        "automations": _recurring(board, cron_jobs, card_id, replies),
        # Le note e le foto dell'utente, dalla più recente.
        "notes": notes,
        "photos": photos,
        "userSections": user_sections,
        "connections": connections,
        # Una correzione integrata mostra la sua ✓ fino alla prossima apertura
        # del cassetto, poi resta solo il riassunto rigenerato.
        "corrections": [
            c for c in corrections or []
            if c.get("status") == "pending" or _stamp(c.get("at")) > opened
        ],
        "skeleton": board["skeleton"],
    }
