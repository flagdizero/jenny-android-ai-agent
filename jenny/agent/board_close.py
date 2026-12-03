"""La bacheca alla chiusura: le pagine nuove trovano una scheda, senza chiederlo.

È la metà con il modello di :mod:`jenny.board.grow`, e gira in coda al
passaggio di Dream (``agent/dream.py::_pass``) — stesso momento, stessi freni,
stesso registro di annullamento — ma **fuori dal suo turno**. Misurato su un
emulatore il 03/12/2026 con un modello piccolo: un compito in più nel prompt di
Dream è un compito che un modello piccolo sbaglia, mentre una domanda chiusa
fatta a parte la azzecca (69 pagine su 69, mai una scheda sbagliata).

Tre domande, ognuna senza strumenti e con una risposta che il codice valida
prima di scrivere una riga:

- **dove va questa pagina** (``board_place.md``): una riga sola, ``CARD <id>``,
  ``NEW <titolo>`` o ``NONE``;
- **la prima bacheca** di un quaderno che non ne ha (``board_first.md``): le
  pagine raggruppate in schede, come JSON;
- **il cassetto** di una scheda nata o cresciuta qui (``board_drawer.md``):
  dalle sue pagine, col cassetto di adesso davanti quando c'è — è quel che
  evita di riscriverlo da capo e più povero.

Il modello sceglie; a scrivere è il codice, per la strada delle scritture
dell'utente. Una risposta che non si legge non scrive niente: la pagina resta
fuori bacheca, e dopo due risposte illeggibili non si chiede più. Un guasto del
provider ferma il passo e lascia tutto com'è, per la chiusura dopo.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.board import drawers, edit, grow, model
from jenny.board.store import read_board, read_card_summary
from jenny.utils.page_notes import page_body
from jenny.utils.prompt_templates import render_template

# Quante pagine trovano posto a una chiusura, e quante schede nuove ne possono
# nascere. Il resto aspetta la chiusura dopo: una conversazione che lascia venti
# pagine non deve ridisegnare la bacheca in un colpo.
MAX_PAGES_ASKED = 5
MAX_NEW_CARDS = 2
# Dopo quante prime bacheche illeggibili non si riprova più da soli.
FIRST_BOARD_TRIES = 3

ASK_TIMEOUT_S = 120.0
_PAGE_EXCERPT_CHARS = 1200
_FIRST_HINT_CHARS = 110
_DRAWER_PAGE_CHARS = 6000
_DRAWER_TOTAL_CHARS = 24000
_DRAWER_PAGE_FLOOR = 800
_DRAWERS_AT_ONCE = 3

_LINE_RE = re.compile(r"^\s*(CARD|NEW|NONE)\b[\s:—-]*(.*)$", re.IGNORECASE)
_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)
_TRIES_KEY = "firstBoardTries"


@dataclass(frozen=True)
class Growth:
    """Cosa è cambiato in bacheca a una chiusura."""

    born: int = 0
    """Le schede della prima bacheca, se è nata adesso."""
    cards: tuple[str, ...] = ()
    """I titoli delle schede nuove su una bacheca che c'era già."""
    placed: tuple[str, ...] = ()
    """I titoli delle pagine entrate in una scheda che c'era già."""
    drawers: int = 0
    stopped: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.born or self.cards or self.placed)


class _UnreadableError(ValueError):
    """Una risposta del modello che non è nella forma chiesta."""


class _StopError(Exception):
    """L'utente è tornato: il passo si ferma dov'è."""


# ── le domande ──────────────────────────────────────────────────────────────


async def _ask(agent: Any, session_key: str, system: str, user: str) -> str:
    """Una domanda senza strumenti al modello dell'agente. Solleva se non risponde."""
    from jenny.providers.opencode import conversation_scope

    with conversation_scope(session_key):
        response = await asyncio.wait_for(
            agent.provider.chat_with_retry(
                model=agent.model,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": user}],
                tools=None,
                tool_choice=None,
            ),
            timeout=ASK_TIMEOUT_S,
        )
    if getattr(response, "finish_reason", None) == "error":
        raise RuntimeError("provider error")
    content = getattr(response, "content", None)
    return content if isinstance(content, str) else ""


def _icons() -> str:
    return ", ".join(model.GLYPHS)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "\n[…]"


def _page(root: Path, rel: str, limit: int) -> str:
    return _clip(page_body(drawers.page_text(root, rel)), limit)


def _cards_block(root: Path, board: Mapping[str, Any], titles: Mapping[str, str]) -> str:
    lines = []
    for card in board["cards"]:
        if card.get("app"):
            continue
        summary = read_card_summary(root, card["id"]) or {}
        pages = ", ".join(titles.get(p, p) for p in card["pages"] if p in titles) or "none"
        brief = f" — {summary['brief']}" if summary.get("brief") else ""
        lines.append(f"- `{card['id']}` «{card['title']}» — pages: {pages}{brief}")
    return "\n".join(lines)


def parse_place(answer: str, card_ids: Sequence[str]) -> tuple[str, str, str]:
    """``("card", id, "")``, ``("new", titolo, glifo)`` o ``("none", "", "")``.

    Si legge la prima riga che comincia con una delle tre parole; un id che la
    bacheca non ha, o una scheda nuova senza nome, è una risposta illeggibile.
    """
    for raw in answer.splitlines():
        match = _LINE_RE.match(raw.strip().strip("`*"))
        if not match:
            continue
        kind, rest = match.group(1).upper(), match.group(2).strip()
        if kind == "NONE":
            return "none", "", ""
        if kind == "CARD":
            ref = rest.strip("`<>«»\"' ").split()[0] if rest.strip("`<>«»\"' ") else ""
            if ref in card_ids:
                return "card", ref, ""
            raise _UnreadableError(f"no such card: {rest!r}")
        title, _, glyph = rest.partition("|")
        title = model.clean_text(title.strip("`<>«»\"' "), model.MAX_TITLE)
        if not title:
            raise _UnreadableError("a new card with no title")
        return "new", title, glyph.strip("`<>\"' ").lower()
    raise _UnreadableError(f"not an answer: {answer[:80]!r}")


def _json(answer: str) -> dict[str, Any]:
    match = _JSON_RE.search(answer or "")
    if not match:
        raise _UnreadableError("no JSON in the answer")
    try:
        data = json.loads(match.group(0))
    except ValueError as exc:
        raise _UnreadableError(f"broken JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise _UnreadableError("not a JSON object")
    return data


def parse_first(answer: str, pages: Sequence[str]) -> tuple[list[str], list[dict[str, Any]],
                                                         list[str]]:
    """Lo scheletro, i gruppi e le pagine lasciate fuori di una prima bacheca.

    Una pagina inventata, una pagina su due schede, nessuna scheda o troppe
    rendono la risposta illeggibile: una bacheca sbagliata alla nascita è peggio
    di nessuna. Una pagina che la risposta ha dimenticato non la rompe: resta
    fuori bacheca e trova posto alla chiusura dopo.
    """
    data = _json(answer)
    known, seen = set(pages), set()
    groups: list[dict[str, Any]] = []
    titles: set[str] = set()
    for item in data.get("cards") or []:
        if not isinstance(item, dict):
            raise _UnreadableError("a card that is not an object")
        title = model.clean_text(item.get("title"), model.MAX_TITLE)
        listed = [p for p in drawers.as_list(item.get("pages")) if isinstance(p, str)]
        if not title or not listed:
            raise _UnreadableError("a card with no title or no pages")
        if title.casefold() in titles:
            raise _UnreadableError(f"two cards called {title!r}")
        bad = [p for p in listed if p not in known or p in seen]
        if bad:
            raise _UnreadableError(f"pages invented or used twice: {bad}")
        seen.update(listed)
        titles.add(title.casefold())
        groups.append({"title": title, "pages": listed, "glyph": str(item.get("icon") or "")})
    if not groups or len(groups) > grow.FIRST_BOARD_MAX_CARDS:
        raise _UnreadableError(f"{len(groups)} cards")
    off = [p for p in drawers.as_list(data.get("off"))
           if isinstance(p, str) and p in known and p not in seen]
    skeleton = [s for s in (model.clean_text(x, 24) for x in drawers.as_list(data.get("sections")))
                if s]
    skeleton = list(dict.fromkeys(skeleton))[:5]
    return (skeleton if len(skeleton) >= 2 else []), groups, off


def parse_drawer(answer: str, pages: Sequence[str]) -> tuple[str, list[dict[str, Any]]]:
    """Il ``brief`` e le sezioni di un cassetto; le fonti mancanti sono le pagine."""
    data = _json(answer)
    sections = []
    for item in data.get("sections") or []:
        if not isinstance(item, dict):
            continue
        sources = [p for p in drawers.as_list(item.get("sources"))
                   if isinstance(p, str) and p in pages]
        sections.append({"title": item.get("title"), "text": item.get("text"),
                         "sources": sources or list(pages)[:8]})
    if not sections or not isinstance(data.get("brief"), str):
        raise _UnreadableError("a drawer with no brief or no sections")
    return data["brief"], sections


# ── le scritture ────────────────────────────────────────────────────────────


class _Step:
    """Un passo sulla bacheca di un quaderno: le domande e quel che ne segue."""

    def __init__(self, agent: Any, root: Path, session_key: str,
                 stop: Callable[[], bool] | None, turn: str | None = None) -> None:
        self.agent = agent
        self.root = root
        self.session_key = session_key
        self.turn = turn
        self._stop = stop
        # Le schede a cui scrivere il cassetto: nate qui, o che hanno preso una pagina.
        self.touched: list[str] = []
        # Quel che è già scritto, tenuto qui e non in una variabile del metodo:
        # uno stop a metà non lo perde.
        self.born = 0
        self.cards: list[str] = []
        self.placed: list[str] = []

    def _check(self) -> None:
        if self._stop is not None and self._stop():
            raise _StopError()

    async def _ask_twice(self, system: str, user: str, parse: Callable[[str], Any]) -> Any:
        """La risposta letta, riprovando una volta se non si legge."""
        last: _UnreadableError | None = None
        for _ in range(2):
            self._check()
            try:
                return parse(await _ask(self.agent, self.session_key, system, user))
            except _UnreadableError as exc:
                last = exc
        assert last is not None
        raise last

    def _touch(self, card_id: str) -> None:
        if card_id not in self.touched:
            self.touched.append(card_id)

    async def first(self, pages: Sequence[str]) -> None:
        from jenny.board.view import wiki_titles

        titles = await asyncio.to_thread(wiki_titles, self.root)
        listing = []
        for rel in pages:
            body = await asyncio.to_thread(_page, self.root, rel, 4000)
            heads = [line[3:].strip() for line in body.splitlines() if line.startswith("## ")]
            first_line = next((line.lstrip("-*# ").strip() for line in body.splitlines()
                               if line.strip() and not line.startswith("#")), "")
            hint = ("sections: " + ", ".join(heads)) if heads else first_line
            listing.append(f"- {rel} — «{titles.get(rel, rel)}» — {hint[:_FIRST_HINT_CHARS]}")
        system = render_template("agent/board_first.md", strip=True,
                                 max_cards=grow.FIRST_BOARD_MAX_CARDS, icons=_icons())
        try:
            skeleton, groups, off = await self._ask_twice(
                system, "PAGES:\n" + "\n".join(listing), lambda a: parse_first(a, pages))
        except _UnreadableError as exc:
            logger.warning("board: no first board for {}: {}", self.root.name, exc)
            await asyncio.to_thread(_count_first_try, self.root)
            return
        self._check()
        made = await asyncio.to_thread(grow.first_board, self.root, skeleton, groups, off=off, turn=self.turn)
        for card in made:
            self._touch(card["id"])
        self.born = len(made)

    async def place(self, pages: Sequence[str]) -> None:
        from jenny.board.view import wiki_titles

        titles = await asyncio.to_thread(wiki_titles, self.root)
        system = render_template("agent/board_place.md", strip=True, icons=_icons())
        for rel in pages[:MAX_PAGES_ASKED]:
            board = await asyncio.to_thread(read_board, self.root)
            if board is None or rel in model.page_owners(board) or rel not in titles:
                continue
            ids = [c["id"] for c in board["cards"] if not c.get("app")]
            user = (f"CARDS:\n{_cards_block(self.root, board, titles) or '(none)'}\n\n"
                    f"PAGE: `{rel}` «{titles[rel]}»\n{await asyncio.to_thread(_page, self.root, rel, _PAGE_EXCERPT_CHARS)}")
            try:
                kind, value, glyph = await self._ask_twice(
                    system, user, lambda a, ids=ids: parse_place(a, ids))
            except _UnreadableError as exc:
                logger.warning("board: {} stays off the board of {}: {}", rel, self.root.name, exc)
                await asyncio.to_thread(grow.leave_off, self.root, [rel])
                continue
            self._check()
            if kind == "new":
                same = next((c["id"] for c in board["cards"]
                             if c["title"].casefold() == value.casefold()), None)
                if same is not None:
                    kind, value = "card", same
            try:
                if kind == "none":
                    await asyncio.to_thread(grow.leave_off, self.root, [rel])
                elif kind == "card":
                    card = await asyncio.to_thread(grow.attach, self.root, rel, value, turn=self.turn)
                    self._touch(card["id"])
                    self.placed.append(titles[rel])
                elif len(self.cards) >= MAX_NEW_CARDS:
                    continue  # aspetta la chiusura dopo
                else:
                    card = await asyncio.to_thread(
                        grow.new_card, self.root, value, [rel], glyph=glyph, turn=self.turn)
                    self._touch(card["id"])
                    self.cards.append(card["title"])
            except edit.BoardEditError as exc:
                # La bacheca piena, o qualcuno ha già messo la pagina altrove: non
                # si richiede a ogni chiusura.
                logger.info("board: {} not placed in {}: {}", rel, self.root.name, exc.message)
                await asyncio.to_thread(grow.leave_off, self.root, [rel])

    async def write_drawers(self) -> int:
        """I cassetti delle schede toccate. Torna quanti ne ha scritti."""
        board = await asyncio.to_thread(read_board, self.root)
        if board is None or not self.touched:
            return 0
        gate = asyncio.Semaphore(_DRAWERS_AT_ONCE)

        async def one(card_id: str) -> bool:
            card = model.card_by_id(board, card_id)
            if card is None or not card["pages"]:
                return False
            async with gate:
                try:
                    return await self._drawer(board, card)
                except _UnreadableError as exc:
                    logger.warning("board: drawer of {} not written: {}", card_id, exc)
                    return False

        done = await asyncio.gather(*(one(cid) for cid in self.touched))
        return sum(1 for ok in done if ok)

    async def _drawer(self, board: Mapping[str, Any], card: Mapping[str, Any]) -> bool:
        from jenny.board.view import wiki_titles

        titles = await asyncio.to_thread(wiki_titles, self.root)
        pages = [p for p in card["pages"] if p in titles]
        if not pages:
            return False
        old = await asyncio.to_thread(read_card_summary, self.root, card["id"]) or {}
        has_drawer = bool(old.get("sections"))
        skeleton = list(board["skeleton"])
        parts = [f"CARD: «{card['title']}»"]
        if skeleton:
            parts.append("SECTIONS ALLOWED: " + " · ".join(skeleton))
        # Ogni pagina dà il suo inizio: con tante pagine, leggere le prime per
        # intero e le altre per niente faceva un cassetto che parlava di una
        # cosa sola (visto su una scheda di 17 pagine).
        share = max(_DRAWER_PAGE_FLOOR, min(_DRAWER_PAGE_CHARS, _DRAWER_TOTAL_CHARS // len(pages)))
        blocks = []
        for rel in pages:
            text = await asyncio.to_thread(_page, self.root, rel, share)
            blocks.append(f"--- {rel}\n{text}")
        parts.append("PAGES:\n\n" + "\n\n".join(blocks))
        if has_drawer:
            lines = [f"brief: {old.get('brief', '')}"]
            lines += [f"[{sec['title']}] {sec['text']}" for sec in old["sections"]]
            parts.append("DRAWER NOW:\n" + "\n".join(lines))
        system = render_template(
            "agent/board_drawer.md", strip=True, skeleton=skeleton, has_drawer=has_drawer,
            section_chars=drawers.MAX_SECTION_CHARS, brief_chars=drawers.MAX_BRIEF_CHARS)
        user = "\n\n".join(parts)
        brief, sections = await self._ask_twice(system, user, lambda a: parse_drawer(a, pages))
        long = await asyncio.to_thread(drawers.over_limit, self.root, brief, sections)
        if long:
            # Tagliato perderebbe la coda di una frase: lo si richiede più corto,
            # una volta. Se è ancora lungo, un cassetto che c'è resta com'è;
            # una scheda che non ne ha prende quello tagliato, meglio di niente.
            again = (f"{user}\n\nYOUR LAST ANSWER WAS TOO LONG: {'; '.join(long)}. Write it "
                     "again shorter: keep the names and the numbers, drop the filler.")
            brief, sections = await self._ask_twice(
                system, again, lambda a: parse_drawer(a, pages))
            if has_drawer and await asyncio.to_thread(
                    drawers.over_limit, self.root, brief, sections):
                raise _UnreadableError("a drawer still over its limits")
        self._check()
        try:
            await asyncio.to_thread(
                drawers.write_drawer, self.root, card["id"], pages=list(card["pages"]),
                skeleton=skeleton, brief=brief, sections=sections)
        except drawers.DrawerError as exc:
            raise _UnreadableError(str(exc)) from exc
        return True


def _count_first_try(root: Path) -> None:
    """Una prima bacheca che non si è letta: dopo :data:`FIRST_BOARD_TRIES` non
    si riprova da soli (resta chiederla a Jenny)."""
    from jenny.board.store import mutate_board

    def apply(board: dict[str, Any]) -> None:
        board[_TRIES_KEY] = int(board.get(_TRIES_KEY) or 0) + 1

    mutate_board(root, apply)


def waiting(root: Path) -> grow.Pending:
    """Quel che la bacheca di *root* aspetta dal modello, o niente.

    Come :func:`jenny.board.grow.pending`, meno una prima bacheca già tentata
    troppe volte.
    """
    todo = grow.pending(root)
    if todo.kind == grow.FIRST:
        board = read_board(root) or {}
        tries = board.get(_TRIES_KEY)
        if isinstance(tries, int) and tries >= FIRST_BOARD_TRIES:
            return grow.Pending()
    return todo


async def grow_board(
    agent: Any, place: Any, *, turn: str, session_key: str,
    stop: Callable[[], bool] | None = None,
) -> Growth:
    """Il passo sulla bacheca di *place*, nel registro del turno *turn*.

    Non solleva: una bacheca che non cresce non fa fallire la chiusura. *stop*
    dice che l'utente è tornato a scrivere lì: ci si ferma prima della
    scrittura dopo.
    """
    from jenny.agent import turn_work
    from jenny.agent.write_journal import bind_journal, journal_for
    from jenny.board.notify import board_changed

    if not getattr(place, "is_notebook", False):
        return Growth()
    root: Path = place.root
    try:
        todo = await asyncio.to_thread(waiting, root)
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).warning("board: {} could not be read", root.name)
        return Growth()
    if not todo.asks_a_model:
        return Growth()
    step = _Step(agent, root, session_key, stop, turn)
    drawn, stopped = 0, False
    journal = journal_for(place.workspace, turn_work.turn_journal_key(turn))
    try:
        with bind_journal(journal):
            try:
                if todo.kind == grow.FIRST:
                    await step.first(todo.pages)
                else:
                    await step.place(todo.pages)
                drawn = await step.write_drawers()
            except _StopError:
                stopped = True
            except Exception:  # noqa: BLE001 — il provider, un file: si riprova alla chiusura dopo
                logger.opt(exception=True).warning("board: the step on {} stopped", root.name)
            finally:
                journal.settle("board")
    finally:
        turn_work.end(
            turn_work.ref_for(place.workspace, turn, session=session_key), journal)
    if step.touched:
        await board_changed(root.name)
    return Growth(born=step.born, cards=tuple(step.cards), placed=tuple(step.placed),
                  drawers=drawn, stopped=stopped)
