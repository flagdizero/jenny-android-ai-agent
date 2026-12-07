"""Il tool ``board``: la bacheca di un quaderno cambiata come l'ha chiesto l'utente.

Ce l'hanno Jenny (scope ``core`` e ``orchestrator``) e l'editore dei quaderni
(scope ``notebook``). Fino al 26/11/2026 era solo dell'editore: per spostare una
scheda serviva un aiutante. Gli altri aiutanti non lo ereditano. Dal 09/10/2026
un quaderno si cambia tutto su richiesta — pagine, mappa e bacheca. Fino
al 27/11/2026 c'era un'altra metà, la passata del giardiniere, che lavorava di
sua iniziativa e proponeva: non c'è più, e Dream della bacheca ha solo
``show`` e ``write_drawer`` (``jenny/agent/dream.py``).

Ogni scrittura passa da :mod:`jenny.board.edit`, la stessa strada
dell'interfaccia, e vale come dell'utente
(:func:`jenny.board.model.ownership_violations`). Il cassetto di una scheda le
cui pagine cambiano lo riscrive chi le ha cambiate, con le regole di
:mod:`jenny.board.drawers`.

Lavora sul quaderno del turno (``security.workspace_access.current_place``), o
su uno nominato dall'utente (``notebook=``). Un promemoria che scatta la legge e
non la cambia — una scrittura qui vale come dell'utente, e lì l'utente non c'è —
e così un turno di sola lettura.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.context import current_request_context
from jenny.agent.tools.place_files import place_for
from jenny.agent.tools.schema import (
    ArraySchema,
    BooleanSchema,
    ObjectSchema,
    StringSchema,
    tool_parameters_schema,
)
from jenny.board import edit, model
from jenny.board.cron_link import (
    note_words,
    notebook_jobs_on_disk,
    notes_on_disk,
    snapshot_is_note,
)
from jenny.board.drawers import (
    DrawerError,
    as_list,
    over_limit,
    page_text,
    pages_fingerprint,
    write_drawer,
)
from jenny.board.store import read_board, read_card_summary
from jenny.cron.session_turns import is_cron_turn
from jenny.security.workspace_access import READONLY_TOOL_REFUSAL, current_turn_is_readonly

_WRITES = (
    "add_card", "rename_card", "move_card", "remove_card", "restore_card", "move_pages",
    "remove_pages", "connect", "disconnect", "add_note", "add_reminder", "attach_reminder",
    "update_reminder", "close_reminder", "drop_reminder", "remove_section",
    "set_skeleton", "write_drawer",
)
_ACTIONS = ("show", *_WRITES)
# Quelle che toccano lo scheduler — fermano, riprendono o tolgono un cron, o
# scrivono un promemoria, che è un job — vogliono il loop (v.
# :mod:`jenny.board.edit`), quindi non passano da ``asyncio.to_thread``.
_ON_THE_LOOP = ("remove_card", "restore_card", "remove_section",
                "add_reminder", "attach_reminder", "update_reminder", "close_reminder",
                "drop_reminder")

# Di quante schede non aggiornate ``show`` stampa il cassetto: una bacheca intera
# rimasta indietro non deve diventare un muro di testo nel turno.
_DRAWERS_SHOWN = 8

_SECTION = ObjectSchema(
    title=StringSchema("One of the board's skeleton sections, spelled exactly as `show` lists it."),
    text=StringSchema("At most two short sentences: what the pages say about this, now."
                      " Plain prose, no [[links]]: the drawer lists the pages under it."),
    sources=ArraySchema(StringSchema("A page of this card, relative to wiki/."),
                        description="The pages this section comes from, most relevant first."),
    required=["title", "text", "sources"],
)


@tool_parameters(tool_parameters_schema(
    action=StringSchema(
        "show: the board as the user sees it — read it first. "
        "Cards: add_card (title, pages?, glyph?, near?); rename_card (card, title); "
        "move_card (card, near); remove_card (card) to the trash, restore_card (card) back. "
        "Pages: move_pages (pages, card) onto a card; remove_pages (pages, card?) off that "
        "card, or off every card — the files stay in the wiki. "
        "Threads: connect (card, other, label?), disconnect (card, other). "
        "add_note (card, text). "
        "Reminders: add_reminder (card?, text, date, precision?, why?) rings once, on its "
        "date, in the notebook's chat — tie it to the card it is about, or leave card empty "
        "for the whole notebook; attach_reminder (card?, id) moves one to another card (it "
        "gets a new id); update_reminder (id, text?, date?, precision?, why?, clear_why?); "
        "close_reminder (id): done, noted in the journal; drop_reminder (id). "
        "remove_section (card, id). "
        "set_skeleton (skeleton): the drawer sections, only while the board has no cards. "
        "write_drawer (card, brief, sections): bring a drawer up to date with its pages — "
        "every section, also the ones that stay as they are.",
        enum=list(_ACTIONS),
    ),
    card=StringSchema("A card's id or title."),
    other=StringSchema("connect / disconnect: the other card."),
    near=StringSchema("add_card / move_card: the card to put it next to."),
    title=StringSchema("The card's name, in the user's words."),
    glyph=StringSchema("add_card: an icon name, e.g. leaf, tree, flower, book, coin."),
    pages=ArraySchema(StringSchema("A page path relative to wiki/, as `show` lists it.")),
    label=StringSchema("connect: why the two belong together, in a few words."),
    text=StringSchema("A note's or a reminder's text, in the user's language."),
    date=StringSchema("A reminder's day, YYYY-MM-DD. For 'in March', the first of the month."),
    precision=StringSchema("`day`, or `month` for 'in March'.", enum=["day", "month"]),
    why=StringSchema("The page that explains the reminder, relative to wiki/ (it must exist)."),
    clear_why=BooleanSchema(description="update_reminder: true removes the reminder's page."),
    id=StringSchema("attach_reminder / update_reminder / close_reminder / drop_reminder: the "
                    "reminder id. remove_section: the section id."),
    skeleton=ArraySchema(StringSchema("A section title.")),
    brief=StringSchema("write_drawer: one or two sentences — the state of this subject now."),
    sections=ArraySchema(_SECTION, description="write_drawer: the skeleton sections that "
                                               "have material in the card's pages."),
    notebook=StringSchema("Another notebook's board, by name — to change it, only when the "
                          "user named it. Empty: the notebook you are in."),
    required=["action"],
))
class BoardTool(Tool):
    """La bacheca di un quaderno, cambiata come l'ha chiesto l'utente."""

    # ``notebook`` per l'editore dei quaderni, che lo carica accanto a
    # ``subagent``: per questo qui ``subagent`` non c'è (due classi con lo stesso
    # nome in un registro sono un errore all'avvio).
    _scopes = {"notebook", "core", "orchestrator"}

    def __init__(self, origin_session_key: str | None = None, cron: Any = None,
                 timezone: str | None = None, workspace: str | Path | None = None,
                 actions: tuple[str, ...] | None = None) -> None:
        # Tenuto per chi lo passava: il quaderno ora viene dal posto del turno,
        # che un aiutante eredita da chi lo lancia.
        self._origin = origin_session_key
        self._cron = cron
        self._timezone = timezone
        self._workspace = Path(workspace) if workspace else None
        # Le azioni che questa istanza concede; ``None`` = tutte. Chi monta una
        # cassetta stretta (un passaggio interno) ne passa poche.
        self._actions = actions

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return True

    def follow_timezone(self, name: str | None) -> None:
        self._timezone = name

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(origin_session_key=getattr(ctx, "origin_session_key", None),
                   cron=getattr(ctx, "cron_service", None),
                   timezone=getattr(ctx, "timezone", None),
                   workspace=getattr(ctx, "workspace", None))

    @property
    def name(self) -> str:
        return "board"

    @property
    def description(self) -> str:
        return (
            "A notebook's board, changed exactly as the user asked: cards, which pages each "
            "holds, threads, notes, reminders, drawers. Every write counts as the "
            "user's own. Start with action=show: it prints the drawers that are out of date. "
            "When a card's pages change, the reply lists the drawers to rewrite: rewrite each "
            "with action=write_drawer, keeping the sentences its pages still say and changing "
            "only what they now contradict."
        )

    async def execute(self, action: str = "", notebook: str = "", **kw: Any) -> str:
        allowed = _ACTIONS if self._actions is None else self._actions
        if action not in allowed:
            return f"Unknown action: use {', '.join(allowed)}."
        place, refusal = place_for(notebook, workspace=self._workspace, writes=action != "show")
        if refusal:
            return refusal
        if place is None or not place.is_notebook:
            return ("Not from here: the main chat has no board. Name the notebook whose "
                    "board you mean in `notebook`. Nothing was done.")
        root = place.root
        if action == "show":
            return await asyncio.to_thread(show, root)
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        request = current_request_context()
        if request is not None and is_cron_turn(request.metadata):
            return ("Not now: a reminder that fires reads the board and does not change it — "
                    "a change here counts as the user's own, and the user is not in this "
                    "turn. Say what you would change, and they can ask for it.")
        try:
            if action in _ON_THE_LOOP:
                out = await self._write_on_the_loop(root, action, kw)
            else:
                out = await asyncio.to_thread(self._write, root, action, kw)
        except edit.BoardEditError as exc:
            return f"Not done: {exc.message}"
        except DrawerError as exc:
            return f"Drawer not written: {exc}"
        from jenny.board.notify import board_changed

        await board_changed(root.name)
        return out

    def _write(self, root: Path, action: str, kw: dict[str, Any]) -> str:
        card = str(kw.get("card") or "")
        if action == "add_card":
            made, redraw = edit.add_card(root, kw.get("title"), glyph=kw.get("glyph") or "",
                                         pages=_strings(kw.get("pages")),
                                         near_card=str(kw.get("near") or "") or None)
            return f"Card `{made['id']}` «{made['title']}» added.{_redraw(root, redraw)}"
        if action == "rename_card":
            edit.rename_card(root, card, kw.get("title"))
            return "Renamed."
        if action == "move_card":
            edit.move_card(root, card, str(kw.get("near") or ""))
            return "Moved."
        if action == "move_pages":
            redraw = edit.move_pages(root, _strings(kw.get("pages")), card)
            return f"Pages moved.{_redraw(root, redraw)}"
        if action == "remove_pages":
            taken, redraw = edit.remove_pages(root, _strings(kw.get("pages")), card or None)
            return _removed(root, taken, redraw, one_card=bool(card))
        if action == "connect":
            edit.connect(root, card, str(kw.get("other") or ""), kw.get("label"))
            return "Tied."
        if action == "disconnect":
            if not edit.disconnect(root, card, str(kw.get("other") or "")):
                return "Those two were not tied: nothing changed."
            return "Thread removed."
        if action == "add_note":
            sid = edit.add_note(root, card, kw.get("text"), timezone_name=self._timezone)
            return f"Note `{sid}` added (it is also a [said] line in the journal)."
        if action == "set_skeleton":
            board = read_board(root)
            if board is not None and board["cards"]:
                raise edit.BoardEditError(
                    "conflict", "the skeleton is set while the board has no cards")
            skeleton = edit.set_skeleton(root, as_list(kw.get("skeleton")))
            return f"Skeleton: {' · '.join(skeleton) or '(empty)'}."
        return self._write_drawer(root, card, kw)

    async def _write_on_the_loop(self, root: Path, action: str, kw: dict[str, Any]) -> str:
        card = str(kw.get("card") or "")
        if action.endswith("_reminder"):
            return await self._reminder(root, action, card, kw)
        if action == "remove_card":
            entry = await edit.remove_card(root, card, cron=self._cron)
            if entry.get("orphan"):
                cid = entry["card"]["id"]
                return (f"No card `{cid}` on the board: its leftover drawer "
                        f"board/cards/{cid}.json is deleted. Nothing to restore.")
            stopped = _jobs_note(entry["paused"], "paused until restore_card")
            return (f"«{entry['card']['title']}» is in the trash (restore_card brings it back). "
                    f"Its pages stay in the wiki, now off the board.{stopped}")
        if action == "restore_card":
            back = await edit.restore_card(root, card, cron=self._cron)
            title, resumed = back["card"]["title"], _jobs_note(back, "running again")
            if not back["card"]["pages"]:
                return (f"«{title}» is back on the board, with no pages: they are on other cards "
                        f"now. It has no drawer until it gets pages (move_pages).{resumed}")
            redraw = await asyncio.to_thread(_redraw_if_stale, root, back["card"])
            return f"«{title}» is back on the board.{resumed}{redraw}"
        if not await edit.remove_section(root, card, str(kw.get("id") or ""), cron=self._cron):
            return "No such section on that card: nothing changed."
        return "Section removed."

    async def _reminder(self, root: Path, action: str, card: str, kw: dict[str, Any]) -> str:
        """I promemoria: job dello scheduler, scritti sul loop."""
        rid = str(kw.get("id") or "")
        if action == "add_reminder":
            when = {"kind": "date", "date": kw.get("date"),
                    "precision": kw.get("precision") or "day"}
            rid = await edit.add_reminder(root, card, kw.get("text"), when, cron=self._cron,
                                          why=kw.get("why"), timezone_name=self._timezone)
            if not card:
                return (f"Reminder `{rid}` added for the whole notebook: a line on the board's "
                        "free sticky note.")
            return (f"Reminder `{rid}` added: a line on the card's sticky note and in its care "
                    "calendar.")
        if action == "attach_reminder":
            return await _attach_reminder(root, card, rid, self._cron)
        if action == "update_reminder":
            return await _update_reminder(root, rid, kw, self._cron, self._timezone)
        if action == "close_reminder":
            text = await edit.close_reminder(root, rid, cron=self._cron,
                                             timezone_name=self._timezone)
            return f"Done: «{text}» (it is now a line in the journal)."
        await edit.drop_reminder(root, rid, cron=self._cron)
        return f"Reminder `{rid}` removed."

    @staticmethod
    def _write_drawer(root: Path, ref: str, kw: dict[str, Any]) -> str:
        board = read_board(root) or model.empty_board()
        card = edit.need_card(board, ref)
        if not card["pages"]:
            raise edit.BoardEditError("conflict", f"«{card['title']}» has no pages to write from")
        # Un testo troppo lungo verrebbe tagliato, e la coda di una frase sono
        # fatti: non si scrive, e chi scrive lo ridice più corto.
        long = over_limit(root, kw.get("brief"), kw.get("sections"))
        if long:
            raise edit.BoardEditError(
                "bad_request",
                "nothing written, it would be cut: " + "; ".join(long) + ". Say it in fewer "
                "words — keep the names and the numbers, drop the filler — or move part of it "
                "to another section, then call write_drawer again")
        before = read_card_summary(root, card["id"])
        sections, changed, problems = write_drawer(
            root, card["id"], pages=card["pages"], skeleton=board["skeleton"],
            brief=kw.get("brief"), sections=kw.get("sections"),
        )
        note = f" Skipped: {'; '.join(problems)}." if problems else ""
        note += _dropped(root, card, before)
        return f"Drawer of «{card['title']}» written: {len(sections)} sections, {changed} changed.{note}"


async def _update_reminder(root: Path, rid: str, kw: dict[str, Any], cron: Any,
                           timezone_name: str | None) -> str:
    """Testo, data e ``why`` di un promemoria, in una scrittura sola.

    ``why`` assente o vuoto lascia la pagina com'è: un campo vuoto non deve
    staccarla in silenzio. Per toglierla c'è ``clear_why``.
    """
    text, date = kw.get("text"), kw.get("date")
    why = str(kw.get("why") or "").strip()
    clear = kw.get("clear_why") is True
    if not (text or date or why or clear):
        raise edit.BoardEditError("bad_request", "give text, date, why or clear_why to change")
    when = ({"kind": "date", "date": date, "precision": kw.get("precision") or "day"}
            if date else None)
    rem = await edit.update_reminder(root, rid, cron=cron, text=text, when=when,
                                     why=why or None, clear_why=clear and not why,
                                     timezone_name=timezone_name)
    if why:
        return f"Reminder `{rid}` updated; why: {rem['why']}."
    if clear:
        return f"Reminder `{rid}` updated; it no longer points to a page."
    return f"Reminder `{rid}` updated."


async def _attach_reminder(root: Path, card: str, rid: str, cron: Any) -> str:
    """La risposta di ``attach_reminder``: dove sta ora, e da dove è venuto."""
    done = await edit.attach_reminder(root, card, rid, cron=cron)
    rem = done["reminder"]
    where = _where(rem["card"])
    if not done["changed"]:
        return f"Reminder `{rem['id']}` is already {where}: nothing changed."
    tail = ("a line on the board's free sticky note" if rem["card"] == model.NOTEBOOK
            else "a line on the card's sticky note and in its care calendar")
    return (f"Reminder «{rem['text']}» is now {where} (it was {_where(done['from'])}): {tail}. "
            f"Its id is now `{rem['id']}` (it was `{rid}`).")


def _jobs_note(what: dict[str, Any], state: str) -> str:
    """«Its 1 cron job: paused…» — quel che la scheda fa da sé."""
    jobs = len(what.get("jobs") or [])
    if not jobs:
        return ""
    return f" What it did by itself — {jobs} cron job(s) — is {state}."


def _strings(value: Any) -> list[str]:
    return [p for p in as_list(value) if isinstance(p, str)]


def _workspace() -> Path | None:
    try:
        from jenny.config.paths import get_workspace_path

        return get_workspace_path()
    except Exception:  # noqa: BLE001 — serve solo alle proposte di un'app
        return None


def _removed(root: Path, taken: dict[str, list[str]], redraw: list[str], *,
             one_card: bool) -> str:
    """La risposta di ``remove_pages``: da dove sono uscite, e i cassetti da riscrivere."""
    if not taken:
        where = "that card" if one_card else "any card"
        return f"None of those pages was on {where}: nothing changed."
    where = "; ".join(f"`{cid}`: {', '.join(pages)}" for cid, pages in taken.items())
    return f"Taken off the board — {where}. The wiki is untouched.{_redraw(root, redraw)}"


def _redraw(root: Path, cards: list[str]) -> str:
    """La coda della risposta: i cassetti da riscrivere, con le pagine di ognuno."""
    if not cards:
        return ""
    board = read_board(root) or model.empty_board()
    lines = []
    for cid in cards:
        card = model.card_by_id(board, cid)
        if card is not None:
            lines.append(f"- `{cid}` «{card['title']}»: {', '.join(card['pages'])}")
    return "\nDrawers to rewrite (write_drawer, from these pages):\n" + "\n".join(lines)


def _redraw_if_stale(root: Path, card: dict[str, Any]) -> str:
    """Dopo un ripristino: il cassetto da riscrivere solo se non è aggiornato."""
    from jenny.board.view import wiki_titles

    if _drawer_state(root, card, wiki_titles(root)) == "up to date":
        return ""
    return _redraw(root, [card["id"]])


def _section_words(section: dict) -> str:
    """Una sezione dell'utente nella vista della bacheca; una foto con percorso e
    nota, perché chi lavora sulla scheda sappia cos'è e dove aprirla."""
    words = f"`{section['id']}` {section['kind']}"
    if section["kind"] == "photo":
        caption = section.get("caption") or ""
        words += f" {section.get('path')}" + (f" «{caption}»" if caption else "")
    return words

def show(root: Path) -> str:
    """La bacheca in testo: quel che serve all'editore per decidere, e gli id per agire."""
    from jenny.board.view import missing_pages, offboard_pages, wiki_titles

    board = read_board(root)
    titles = wiki_titles(root)
    if board is None:
        pages = ", ".join(sorted(titles)) or "none"
        return (f"This notebook has no board yet. Set the skeleton (set_skeleton), then add cards "
                f"with their pages. Pages: {pages}")
    notes = notes_on_disk(root.name)
    gone = missing_pages(board, titles)
    lines = [
        f"Skeleton: {' · '.join(board['skeleton']) or '(none yet)'}",
        f"Items on the board: {model.items_on_board(board, notes)} of {model.MAX_ITEMS}",
        "",
        "Cards:",
    ]
    shown = 0
    for card in board["cards"]:
        if card.get("app"):
            lines.append(f"- `{card['id']}` «{card['title']}» — the app `{card['app']['slug']}`")
            continue
        # Un cron scritto prima del 20/10/2026 ha ancora una sezione: si elenca una
        # volta sola, fra le automazioni qui sotto.
        sections = ", ".join(_section_words(s) for s in card["userSections"]
                             if s["kind"] != "cron")
        dead = gone.get(card["id"]) or []
        pages = [p for p in card["pages"] if p not in dead]
        lines.append(
            f"- `{card['id']}` «{card['title']}» — pages: {', '.join(pages) or 'none'}"
            + (f"; MISSING (no such file): {', '.join(dead)}" if dead else "")
            + f"; drawer: {_drawer_state(root, card, titles)}"
            + (f"; sections: {sections}" if sections else "")
        )
        if shown < _DRAWERS_SHOWN and _drawer_state(root, card, titles) == "out of date":
            # Il cassetto di adesso, davanti a chi lo deve aggiornare. Senza,
            # «out of date» voleva dire riscriverlo da capo: su un emulatore, il
            # 03/12/2026, un modello piccolo teneva il 53% dei nomi e dei numeri
            # che le pagine dicevano ancora; col cassetto in vista, il 97%.
            lines += _drawer_lines(root, card["id"])
            shown += 1
    if board["connections"]:
        lines += ["", "Threads:"]
        lines += [f"- `{c['a']}` — `{c['b']}`" + (f": {c['label']}" if c["label"] else "")
                  for c in board["connections"]]
    if notes:
        lines += ["", "Reminders:"]
        lines += [f"- `{n['id']}` {_where(n['card'])}: {n['text']} ({note_words(n)})"
                  + _off_board(board, n["card"]) for n in notes]
    # I cron che si ripetono li tiene lo scheduler: qui si vedono, li cambia il
    # tool ``cron``. I promemoria sono job anche loro, ma stanno qui sopra.
    jobs = [j for j in notebook_jobs_on_disk(root.name)
            if not snapshot_is_note(j)]
    if jobs:
        lines += ["", "Automations (the cron tool changes them):"]
        lines += [f"- `{j['id']}` {_where(j['scope'])}: {j['name']}"
                  + (" (paused)" if j["paused"] else "") for j in jobs]
    off = offboard_pages(board, titles)
    lines += ["", f"Off the board ({len(off)}): {', '.join(off) or 'none'}"]
    if gone:
        # Nessuno li pota da solo (v. ``edit.remove_pages``): chi legge qui li toglie.
        dead = sum(len(pages) for pages in gone.values())
        lines += ["", f"{dead} page(s) on cards no longer exist under wiki/: take them off with "
                      "remove_pages, or move_pages the page that replaced them."]
    orphans = edit.orphan_drawers(root, board)
    if orphans:
        # Un cassetto senza la sua scheda: lo mostra solo questa vista, e lo
        # toglie ``remove_card`` (v. ``edit.orphan_drawers``).
        lines += ["", "Drawers with no card (remove_card deletes them): "
                      + ", ".join(f"`{cid}`" for cid in orphans)]
    if board["removedCards"]:
        lines += ["", "In the trash (restore_card):"]
        lines += [f"- `{r['card']['id']}` «{r['card']['title']}»" for r in board["removedCards"]]
    return "\n".join(lines)


def _off_board(board: dict[str, Any], scope: str) -> str:
    """Un'attesa la cui scheda non è sulla bacheca non ha post-it: lo si dice, e come rimediare."""
    if model.scope_state(board, scope) != model.SCOPE_HIDDEN:
        return ""
    if any(r["card"]["id"] == scope for r in board["removedCards"]):
        return " — NOT ON THE BOARD: its card is in the trash (restore_card, or attach_reminder)"
    return " — NOT ON THE BOARD: no such card (attach_reminder puts it on one)"


def _where(scope: str) -> str:
    """Dove sta un promemoria o un cron: su una scheda, o su tutto il quaderno."""
    return "on the whole notebook" if scope == model.NOTEBOOK else f"on `{scope}`"


def _drawer_lines(root: Path, card_id: str) -> list[str]:
    """Il cassetto di una scheda com'è scritto adesso, rientrato sotto la sua riga."""
    summary = read_card_summary(root, card_id) or {}
    if not summary.get("sections"):
        return []
    return [f"    its drawer now — brief: {summary.get('brief') or '(none)'}",
            *(f"    [{sec['title']}] {sec['text']}" for sec in summary["sections"])]


def _drawer_text(summary: dict[str, Any] | None) -> str:
    """Le frasi di un cassetto una per riga: per contarne i nomi e i numeri."""
    summary = summary or {}
    lines = [str(summary.get("brief") or ""),
             *(str(sec.get("text") or "") for sec in summary.get("sections") or [])]
    return "\n".join(f"- {line}" for line in lines if line)


def _dropped(root: Path, card: dict[str, Any], before: dict[str, Any] | None) -> str:
    """I nomi e i numeri che il cassetto di prima aveva, le pagine dicono ancora
    e quello nuovo non ha più — come ``page`` fa per una sezione riscritta."""
    from jenny.agent import anchors

    if not before or not before.get("sections"):
        return ""
    old, new = _drawer_text(before), _drawer_text(read_card_summary(root, card["id"]))
    lost, _ = anchors.delta(old, new)
    if not lost:
        return ""
    pages = "\n".join(page_text(root, p) for p in card["pages"])
    still = lost & anchors.extract(pages)
    if not still:
        return ""
    forms = anchors.surface_forms([old])
    named = ", ".join(sorted(forms.get(key, key) for key in still)[:12])
    return (f" No longer in the drawer, though its pages still say them: {named}. Write the "
            "drawer again with them if they still matter.")


def _drawer_state(root: Path, card: dict[str, Any], titles: dict[str, str]) -> str:
    if not card["pages"]:
        return "none (no pages to write it from)"
    summary = read_card_summary(root, card["id"])
    if summary is None:
        return "never written"
    now = pages_fingerprint(card["pages"], titles, lambda p: page_text(root, p))
    return "up to date" if summary.get("fingerprint") == now else "out of date"


TOOLS = [BoardTool]
