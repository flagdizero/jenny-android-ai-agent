"""``page`` — una pagina cambiata un pezzo alla volta, indicata per nome.

Jenny scrive le pagine da sé, nel turno, senza un aiutante per ogni ritocco. Ma
non con la scrittura libera dei file: riscrivere una pagina intera è come una
pagina decade (un modello piccolo la rimpasta, ed era stato misurato), quindi
qui si può soltanto:

- ``replace_section`` — sostituire il corpo di **una** sezione. Il resto della
  pagina non cambia di un byte, e le sottosezioni nemmeno quando il testo nuovo
  non ha titoli (``utils/page_sections.py``). Le note in fondo (``utils/page_notes.py``) che
  il testo nuovo ha assorbito si dichiarano con ``settles``, e il codice le
  toglie solo se i loro nomi e numeri ci sono davvero. Un titolo che non c'è
  diventa una sezione nuova in fondo.
- ``create`` — una pagina nuova, sotto una scheda nominata.
- ``split`` — spostare delle sezioni **alla lettera** in una pagina nuova: i
  byte li muove il codice, quindi niente può cadere per strada.

Ciò che si perde in una sostituzione torna nel risultato come **avviso**, mai
come rifiuto: un rifiuto che non si può soddisfare è come un turno finisce a
girare in tondo. L'unico rifiuto è un testo coi suoi titoli che lascia fuori
una sottosezione: lì non si perde un nome ma un blocco intero, e la via per
passare c'è sempre (solo l'apertura, senza titoli, o tutte le sottosezioni).
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.agent import anchors
from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.place_files import find_page, page_title, place_for, write_page
from jenny.agent.tools.schema import (
    ArraySchema,
    IntegerSchema,
    StringSchema,
    tool_parameters_schema,
)
from jenny.security.workspace_access import READONLY_TOOL_REFUSAL, current_turn_is_readonly
from jenny.session.places import Place
from jenny.utils.page_notes import (
    page_body,
    pending_notes,
    settle_notes,
    split_notes,
    with_body,
)
from jenny.utils.page_sections import (
    SectionNotFoundError,
    SubsectionsDroppedError,
    append_section,
    headings,
    replace_section,
    subsections,
    take_sections,
)
from jenny.utils.wiki_paths import resolve_wikilink, slugify

__all__ = ["PageTool"]

_ACTIONS = ("replace_section", "create", "split")
_MAX_TEXT_CHARS = 6000
_MAX_TITLE_CHARS = 120
_WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")

_PARAMETERS = tool_parameters_schema(
    action=StringSchema(
        "replace_section (page, heading, text, settles?): put `text` in place of the body "
        "under `heading`; nothing else on the page changes. Text with no headings replaces "
        "only the opening of the section, and its subsections stay as they are. A heading "
        "that is not there is added as a new section at the bottom. "
        "create (page, text, card?): a new page titled `page`, on the board card `card`. "
        "split (page, headings, title): move those sections, word for word, into a new page "
        "titled `title`.",
        enum=list(_ACTIONS),
    ),
    page=StringSchema("The page, by its title. For create: the title of the new page."),
    heading=StringSchema("replace_section: the section's heading, as written on the page."),
    text=StringSchema(
        "replace_section: the section's new body, without its heading. Keep every name, "
        "number and date that still holds. create: the page's body, without the title."
    ),
    settles=ArraySchema(
        IntegerSchema(minimum=1, maximum=200),
        description="replace_section: the numbers of the notes at the bottom of the page "
                    "that `text` now includes. They are removed from the bottom.",
    ),
    card=StringSchema("create: the board card the new page belongs to, by title."),
    headings=ArraySchema(StringSchema("A heading on the page."),
                         description="split: the sections to move."),
    title=StringSchema("split: the title of the new page."),
    notebook=StringSchema(
        "Another notebook to work in, by name — only when the user named it. Leave it empty "
        "for the place you are in."
    ),
    required=["action", "page"],
)


@tool_parameters(_PARAMETERS)
class PageTool(Tool):
    """Change one section of a page, add a page, or split one — never a whole rewrite."""

    # Non nello scope ``subagent``: l'aiutante dei quaderni carica ``subagent`` e
    # ``notebook`` nello stesso registro, e una classe in tutti e due farebbe
    # collidere il nome. Gli altri aiutanti hanno gli strumenti dei file.
    _scopes = {"core", "orchestrator", "notebook"}

    def __init__(self, *, workspace: str | Path | None = None) -> None:
        self._workspace = Path(workspace) if workspace else None

    @classmethod
    def enabled(cls, ctx: Any) -> bool:
        return True

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(workspace=getattr(ctx, "workspace", None))

    @property
    def name(self) -> str:
        return "page"

    @property
    def description(self) -> str:
        return (
            "Change a page, named by its title: rewrite the body of one section "
            "(replace_section), add a page (create), or move some sections word for word "
            "into a new page (split). It never rewrites a whole page: the rest stays exactly "
            "as it is. Read the page first. The reply says what the new text dropped."
        )

    async def execute(self, action: str = "", page: str = "", notebook: str = "",
                      **kw: Any) -> str:
        if action not in _ACTIONS:
            return f"Unknown action {action!r}: use {', '.join(_ACTIONS)}."
        name = " ".join((page or "").split())
        if not name:
            return "Name the page: `page` was empty."
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        place, refusal = place_for(notebook, workspace=self._workspace, writes=True)
        if refusal:
            return refusal
        assert place is not None
        try:
            if action == "create":
                return await asyncio.to_thread(self._create, place, name, kw)
            if action == "split":
                return await asyncio.to_thread(self._split, place, name, kw)
            return await asyncio.to_thread(self._replace, place, name, kw)
        except PermissionError as exc:
            # Un recinto: il quaderno tenuto da un piano, un file che non è di
            # questo lavoro. Detto com'è, senza inventare un'altra strada.
            logger.info("page {} in {} refused: {}", action, place.id, exc)
            return f"Not written: {exc}"
        except (OSError, UnicodeDecodeError) as exc:
            logger.warning("page {} in {} failed: {}", action, place.id, exc)
            return f"Not written: {exc}"

    def _find(self, place: Place, name: str) -> tuple[Path | None, str]:
        found, near = find_page(place.root, name)
        if found is not None:
            return found, ""
        listed = ", ".join(f"[[{title}]]" for title in near)
        return None, (
            f"No page named '{name}'" + (f" (closest: {listed})" if listed else "")
            + ". Nothing was written."
        )

    # ── replace_section ──────────────────────────────────────────────────────

    def _replace(self, place: Place, name: str, kw: dict[str, Any]) -> str:
        heading = " ".join(str(kw.get("heading") or "").split())
        text = str(kw.get("text") or "")
        if not heading:
            return "Name the section: `heading` was empty."
        if not text.strip():
            return "Nothing to write: `text` was empty. A section is not emptied from here."
        if len(text) > _MAX_TEXT_CHARS:
            return (f"Too long for one section ({len(text)} characters, max "
                    f"{_MAX_TEXT_CHARS}): split it into two sections.")
        path, missing = self._find(place, name)
        if path is None:
            return missing
        whole = path.read_text(encoding="utf-8")
        body, _ = split_notes(whole)
        added = False
        stayed: list[str] = []
        try:
            new_body, old = replace_section(body, heading, text)
            stayed = _kept_subsections(body, heading, text)
        except SubsectionsDroppedError as exc:
            listed = ", ".join(f"«{title}»" for title in exc.missing)
            return (f"Nothing was written: the new text has headings of its own but leaves out "
                    f"these subsections of «{exc.heading}»: {listed}. To rewrite only the "
                    "opening of the section, send text with no headings — its subsections "
                    "stay as they are. To change a subsection, use its own heading.")
        except SectionNotFoundError as exc:
            if exc.near:
                listed = ", ".join(f"«{title}»" for title in exc.near)
                return (f"No section «{heading}» on [[{page_title(place.root, path)}]] "
                        f"(closest: {listed}). Nothing was written: use one of those, or a "
                        "heading that does not resemble any to add a new section.")
            new_body, old, added = append_section(body, heading, text), "", True
        after = with_body(whole, new_body)
        settled, kept = [], []
        wanted = [n for n in (kw.get("settles") or []) if isinstance(n, int)]
        if wanted:
            after, settled, kept = _settle(after, wanted, page_body(after))
        write_page(place.root, path, after)

        title = page_title(place.root, path)
        lines = [f"Section «{heading}» of [[{title}]] {'added' if added else 'rewritten'}."]
        if stayed:
            lines.append("Only its opening: its subsections stay as they were ("
                         + ", ".join(f"«{k}»" for k in stayed) + ").")
        if settled:
            lines.append(f"Notes settled: {len(settled)}.")
        if kept:
            lines.append(
                "Still at the bottom, because the new text does not carry their names or "
                "numbers: " + "; ".join(kept) + "."
            )
        left = len(pending_notes(after))
        if left and not wanted:
            lines.append(f"{left} note(s) still wait at the bottom of the page.")
        dropped = _dropped(old, text)
        if dropped:
            lines.append(
                "No longer in this section: " + ", ".join(dropped)
                + ". Put them back with another replace_section if they still hold."
            )
        dead = _dead_links(place.root, text)
        if dead:
            lines.append("Links that point to no page: " + ", ".join(f"[[{d}]]" for d in dead)
                         + ".")
        return "\n".join(lines)

    # ── create ───────────────────────────────────────────────────────────────

    def _create(self, place: Place, name: str, kw: dict[str, Any]) -> str:
        text = str(kw.get("text") or "").strip()
        title = name[:_MAX_TITLE_CHARS]
        if not text:
            return "Nothing to write: `text` was empty."
        if len(text) > _MAX_TEXT_CHARS:
            return (f"Too long for a new page ({len(text)} characters, max {_MAX_TEXT_CHARS}): "
                    "create it shorter, then add sections.")
        existing, _ = find_page(place.root, title)
        if existing is not None:
            return (f"[[{page_title(place.root, existing)}]] already exists. Nothing was "
                    "written: change it with replace_section.")
        slug = slugify(title)
        if not slug:
            return "That title has no letters or digits to name a file with."
        path = place.pages_dir / f"{slug}.md"
        if path.exists():
            return f"A file named {slug}.md already exists. Nothing was written."
        write_page(place.root, path, f"# {title}\n\n{text}\n")
        rel = path.relative_to(place.pages_dir).as_posix()
        return f"Page [[{title}]] created.{self._on_card(place, rel, str(kw.get('card') or ''))}"

    def _on_card(self, place: Place, rel: str, card: str) -> str:
        """Mette la pagina nuova su una scheda, se il posto ha una bacheca."""
        from jenny.board import edit
        from jenny.board.store import read_board

        board = read_board(place.root) if place.is_notebook else None
        if not board or not board.get("cards"):
            return ""
        if not card.strip():
            return (" It is on no card yet: put it on one with board move_pages, or tell the "
                    "user it is off the board.")
        try:
            edit.move_pages(place.root, [rel], card.strip())
        except edit.BoardEditError as exc:
            return f" It is on no card yet: {exc.message}"
        return f" It is on the card «{edit.need_card(read_board(place.root) or {}, card)['title']}»."

    # ── split ────────────────────────────────────────────────────────────────

    def _split(self, place: Place, name: str, kw: dict[str, Any]) -> str:
        wanted = [" ".join(h.split()) for h in (kw.get("headings") or [])
                  if isinstance(h, str) and h.strip()]
        title = " ".join(str(kw.get("title") or "").split())[:_MAX_TITLE_CHARS]
        if not wanted or not title:
            return "split needs `headings` (the sections to move) and `title` (the new page)."
        path, missing = self._find(place, name)
        if path is None:
            return missing
        existing, _ = find_page(place.root, title)
        slug = slugify(title)
        target = place.pages_dir / f"{slug}.md"
        if existing is not None or not slug or target.exists():
            return f"A page titled '{title}' already exists. Nothing was moved."
        whole = path.read_text(encoding="utf-8")
        body, notes = split_notes(whole)
        rest, moved, not_found = take_sections(body, wanted)
        if not moved:
            return ("None of those sections is on the page: nothing was moved ("
                    + ", ".join(f"«{h}»" for h in not_found) + ").")
        link = f"[[{title}]]"
        after = with_body(whole, f"{rest.rstrip(chr(10))}\n\n{link}\n")
        # Prima la pagina nuova, poi quella da cui si toglie: se la seconda
        # scrittura fallisce il testo sta in due posti, non in nessuno.
        write_page(place.root, target, f"# {title}\n\n{moved}\n")
        write_page(place.root, path, after)
        source = page_title(place.root, path)
        rel = target.relative_to(place.pages_dir).as_posix()
        card = self._card_of(place, path.relative_to(place.pages_dir).as_posix())
        out = [f"Moved {moved.count(chr(10) + '#') + 1} section(s) from [[{source}]] to the "
               f"new page {link}, word for word; [[{source}]] now links to it."
               + (self._on_card(place, rel, card) if card else "")]
        if not_found:
            out.append("Not on the page, so not moved: " + ", ".join(f"«{h}»" for h in not_found)
                       + ".")
        if notes:
            out.append(f"The {len(notes)} note(s) at the bottom stay on [[{source}]].")
        return "\n".join(out)

    @staticmethod
    def _card_of(place: Place, rel: str) -> str:
        from jenny.board.store import read_board

        board = read_board(place.root) if place.is_notebook else None
        for card in (board or {}).get("cards") or []:
            if rel in (card.get("pages") or []):
                return str(card.get("id") or "")
        return ""


def _settle(text: str, numbers: list[int], body: str) -> tuple[str, list[str], list[str]]:
    """Toglie le note *numbers* che *body* ha davvero assorbito.

    Una nota i cui nomi e numeri non stanno nella pagina resta dov'è: chi
    scrive ha dichiarato di averla integrata, e il codice controlla. Torna il
    testo, le note tolte e quelle rimaste (dette com'erano scritte).
    """
    notes = pending_notes(text)
    words = anchors.words(body)
    carried, kept = [], []
    for n in sorted(set(numbers)):
        if not 1 <= n <= len(notes):
            continue
        if anchors.extract(_fact_of(notes[n - 1])) <= words:
            carried.append(n)
        else:
            kept.append(f"{n}. {_fact_of(notes[n - 1])}")
    out, gone = settle_notes(text, carried)
    return out, gone, kept


def _fact_of(note: str) -> str:
    """Il fatto di una riga datata, senza data e senza marcatore."""
    fact = note.split(" — ", 1)[-1].strip()
    for marker in ("[said]", "[inferred]", "[recovered]"):
        fact = fact.removeprefix(marker).strip()
    return fact


def _kept_subsections(body: str, heading: str, text: str) -> list[str]:
    """Le sottosezioni che il testo nuovo non ha riscritto, quindi rimaste."""
    given = {" ".join(h.casefold().split()) for h in headings(text)}
    return [k for k in subsections(body, heading) if " ".join(k.casefold().split()) not in given]


def _dropped(old: str, new: str) -> list[str]:
    """I nomi e i numeri che stavano nella sezione e nel testo nuovo non ci sono più."""
    if not old.strip():
        return []
    gone, _ = anchors.delta(old, new)
    forms = anchors.surface_forms([old])
    return sorted(forms.get(key, key) for key in gone)


def _dead_links(root: Path, text: str) -> list[str]:
    seen: list[str] = []
    for hit in _WIKILINK.finditer(text):
        target = hit.group(1).strip()
        if target and target not in seen and resolve_wikilink(root, target) is None:
            seen.append(target)
    return seen[:10]


TOOLS = [PageTool]
