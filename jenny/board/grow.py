"""La bacheca che cresce da sola: le pagine che non stanno su nessuna scheda.

Fino al 27/11/2026 le portava in bacheca la passata del giardiniere, che
proponeva e aspettava un sì. Tolta quella, una pagina nuova restava fuori finché
l'utente non lo chiedeva, e un quaderno nuovo non aveva mai la sua prima
bacheca: la sola faccia del quaderno che l'utente guarda smetteva di muoversi.

Qui sta la parte che **non chiede un modello**: quali pagine aspettano un posto
(:func:`pending`) e le scritture che glielo danno. Dove va una pagina lo decide
una domanda chiusa fatta alla chiusura della conversazione
(``jenny/agent/board_close.py``); la risposta arriva qui come una scelta già
validata, e a scrivere è sempre il codice, per la stessa strada delle scritture
dell'utente (:mod:`jenny.board.edit`).

**Niente busta.** Jenny la bacheca la può già scrivere quando glielo si chiede:
un sì da dare prima non proteggerebbe niente. Una scheda nata qui si toglie col
dito (il cestino della bacheca la tiene sette giorni) e si annulla col «Torna a
prima» della chiusura che l'ha fatta; la riga «dall'ultima volta» dice cos'è
successo, scritta dal codice.

**Solo le pagine nuove.** La prima volta su una bacheca che ha già schede
(:func:`start`) le pagine fuori bacheca di quel momento si segnano come già
viste: sono lì da prima, e chi ha curato quella bacheca le ha lasciate fuori —
o le aveva già giudicate il giardiniere. Da allora ogni pagina nuova trova
posto. Una pagina che l'utente toglie da ogni scheda è già vista anche lei
(``edit.remove_pages``): non torna da sola.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jenny.board import edit, model
from jenny.board.store import delete_card_summary, mutate_board, read_board
from jenny.utils.wiki_paths import iter_wiki_pages

# Sotto queste pagine un quaderno non ha ancora di che fare una bacheca: una
# scheda sola è un titolo, non una vista.
FIRST_BOARD_MIN_PAGES = 3
# Quante schede può avere la bacheca alla nascita. Oltre, il raggruppamento non
# ha raggruppato: si rifiuta, e si riprova alla chiusura dopo.
FIRST_BOARD_MAX_CARDS = 12

FIRST = "first"
PLACE = "place"
START = "start"


@dataclass(frozen=True)
class Pending:
    """Cosa aspetta la bacheca di un quaderno, visto senza aprire una pagina.

    ``kind``: ``""`` niente; :data:`FIRST` il quaderno non ha schede e ha
    abbastanza pagine per la prima bacheca; :data:`PLACE` ci sono pagine nuove
    senza scheda; :data:`START` la bacheca ha schede e non è mai cresciuta da
    sola (va solo segnato da quando, v. :func:`start`).
    """

    kind: str = ""
    pages: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.kind)

    @property
    def asks_a_model(self) -> bool:
        return self.kind in (FIRST, PLACE)


def _page_names(root: Path) -> list[str]:
    return list(iter_wiki_pages(root / "wiki", titles=False))


def _has_cards(board: Mapping[str, Any]) -> bool:
    return bool(board.get("cards"))


def pending(root: Path) -> Pending:
    """Cosa c'è da fare sulla bacheca di *root*. Non scrive e non apre pagine.

    Un quaderno senza schede aspetta la sua prima bacheca solo se nessuno l'ha
    già avuta e tolta: schede nel cestino, pagine tolte a mano o un «no» detto
    alla vecchia proposta vogliono dire che l'utente la bacheca la vuole vuota.
    """
    board = read_board(root) or model.empty_board()
    names = _page_names(root)
    if not _has_cards(board):
        emptied = (board.get("removedCards") or board.get("orphansSeen")
                   or model.first_board_hold(board) == "declined")
        if emptied or len(names) < FIRST_BOARD_MIN_PAGES:
            return Pending()
        return Pending(FIRST, tuple(names))
    if not board.get(model.GROWS_SINCE):
        return Pending(START)
    owners = model.page_owners(board)
    seen = set(board.get("orphansSeen") or ())
    waiting = tuple(p for p in names if p not in owners and p not in seen)
    return Pending(PLACE, waiting) if waiting else Pending()


def start(root: Path) -> int:
    """Segna da quando la bacheca di *root* cresce da sola. Torna quante pagine
    fuori bacheca ha lasciato dov'erano.

    Solo su una bacheca con schede che non l'ha mai fatto: le pagine senza
    scheda di adesso diventano «già viste», e da qui in poi contano le nuove.
    """
    names = _page_names(root)
    left: list[str] = []

    def apply(board: dict[str, Any]) -> bool | None:
        if not _has_cards(board) or board.get(model.GROWS_SINCE):
            return False
        owners = model.page_owners(board)
        seen = set(board["orphansSeen"])
        left.extend(p for p in names if p not in owners and p not in seen)
        board["orphansSeen"] = sorted(seen | set(left))
        board[model.GROWS_SINCE] = model.now_iso()
        return None

    mutate_board(root, apply)
    return len(left)


def take_back(root: Path, turn: str) -> bool:
    """Toglie dalla bacheca di *root* quel che la chiusura *turn* ci ha messo,
    letto dalle sue righe di «dall'ultima volta». Torna se ha tolto qualcosa.

    È il seguito dell'annulla di quel turno, per quando il registro non ha
    potuto rimettere ``board.json`` com'era: la casa, aprendo la bacheca, la
    timbra «vista», e una bacheca nata da quella chiusura e poi timbrata non è
    più il file che la chiusura aveva lasciato — restavano le schede, senza i
    cassetti (provato sull'emulatore il 03/12/2026). Se il registro la bacheca
    l'ha già rimessa, le righe del turno non ci sono più e qui non succede
    niente.

    Le schede nate lì si tolgono per intero (non vanno nel cestino: non le ha
    buttate l'utente), le pagine attaccate lì tornano senza scheda.
    """
    born: set[str] = set()
    took: list[bool] = []

    def apply(board: dict[str, Any]) -> bool | None:
        rows = [r for r in board["since"] if r.get("turn") == turn]
        if not rows:
            return False
        took.append(True)
        for row in rows:
            if row.get("kind") == "card_added" and isinstance(row.get("card"), str):
                born.add(row["card"])
            elif row.get("kind") == "board_created":
                born.update(i for i in row.get("ids") or () if isinstance(i, str))
        for row in rows:
            if row.get("kind") != "page_attached":
                continue
            card = model.card_by_id(board, str(row.get("card") or ""))
            if card is not None and row.get("page") in card["pages"]:
                card["pages"].remove(row["page"])
        board["cards"] = [c for c in board["cards"] if c["id"] not in born]
        board["connections"] = [c for c in board["connections"]
                                if c.get("a") not in born and c.get("b") not in born]
        board["since"] = [r for r in board["since"] if r.get("turn") != turn]
        return None

    mutate_board(root, apply)
    for card_id in born:
        delete_card_summary(root, card_id)
    return bool(took)


def undone(root: Path) -> int:
    """L'utente ha annullato una crescita della bacheca di *root*: le pagine
    senza scheda di adesso restano fuori, e non si richiede dove vanno.

    Senza, la chiusura dopo rifarebbe quel che è stato appena tolto. Vale anche
    per la prima bacheca: annullata, il quaderno resta senza finché l'utente
    non la chiede. Torna quante pagine ha segnato.
    """
    names = _page_names(root)
    left: list[str] = []

    def apply(board: dict[str, Any]) -> bool | None:
        owners = model.page_owners(board)
        seen = set(board["orphansSeen"])
        left.extend(p for p in names if p not in owners and p not in seen)
        if not left and board.get(model.GROWS_SINCE):
            return False
        board["orphansSeen"] = sorted(seen | set(left))
        board[model.GROWS_SINCE] = board.get(model.GROWS_SINCE) or model.now_iso()
        return None

    mutate_board(root, apply)
    return len(left)


def leave_off(root: Path, pages: Iterable[str]) -> None:
    """*pages* restano fuori bacheca e non si chiede più dove vanno."""
    wanted = {p for p in pages if isinstance(p, str) and p}
    if not wanted:
        return

    def apply(board: dict[str, Any]) -> bool | None:
        seen = set(board["orphansSeen"])
        if wanted <= seen:
            return False
        board["orphansSeen"] = sorted(seen | wanted)
        return None

    mutate_board(root, apply)


def attach(root: Path, page: str, card_ref: str, *, turn: str | None = None) -> dict[str, Any]:
    """*page* entra nel cassetto di *card_ref*. Torna la scheda.

    Solo una pagina che non sta ancora su nessuna scheda: questa strada non ne
    sposta una che l'utente ha già messo altrove.
    """
    board = read_board(root) or model.empty_board()
    if page in model.page_owners(board):
        raise edit.BoardEditError("conflict", f"{page} is already on a card")
    card = edit.need_card(board, card_ref)
    edit.move_pages(root, [page], card["id"])
    _since(root, "page_attached", card=card["id"], title=card["title"], page=page, turn=turn)
    return card


def new_card(root: Path, title: Any, pages: Sequence[str], *, glyph: str = "",
             near_card: str | None = None, turn: str | None = None) -> dict[str, Any]:
    """Una scheda nata da una pagina senza posto, col nome e il posto di Jenny."""
    board = read_board(root) or model.empty_board()
    owners = model.page_owners(board)
    taken = [p for p in pages if p in owners]
    if taken:
        raise edit.BoardEditError("conflict", f"{', '.join(taken)} already on a card")
    made, _ = edit.add_card(root, title, glyph=_glyph(glyph), pages=pages,
                            near_card=near_card, by=model.JENNY)
    _since(root, "card_added", card=made["id"], title=made["title"], turn=turn)
    return made


def first_board(root: Path, skeleton: Sequence[str], groups: Sequence[Mapping[str, Any]],
                *, off: Iterable[str] = (), turn: str | None = None) -> list[dict[str, Any]]:
    """La prima bacheca di un quaderno: lo scheletro, le schede, le pagine lasciate fuori.

    *groups* sono ``{"title", "pages", "glyph"?}`` già validati da chi chiama
    (ogni pagina esiste e sta in un gruppo solo). Se nel frattempo la bacheca
    ha avuto una scheda non si fa niente: l'ha cominciata qualcun altro.
    """
    current = read_board(root) or model.empty_board()
    if _has_cards(current):
        raise edit.BoardEditError("conflict", "the board already has cards")
    if skeleton and not current["skeleton"]:
        edit.set_skeleton(root, list(skeleton))
    made: list[dict[str, Any]] = []
    for group in groups:
        card, _ = edit.add_card(root, group.get("title"), glyph=_glyph(group.get("glyph")),
                                pages=list(group.get("pages") or ()), by=model.JENNY)
        made.append(card)

    def apply(board: dict[str, Any]) -> None:
        board[model.GROWS_SINCE] = model.now_iso()
        model.add_since(board, "board_created", cards=len(made), turn=turn,
                        ids=[card["id"] for card in made] if turn else None)

    mutate_board(root, apply)
    leave_off(root, off)
    return made


def _glyph(value: Any) -> str:
    return value if isinstance(value, str) and value in model.GLYPHS else ""


# Una riga di «dall'ultima volta» porta il turno che l'ha scritta: da lì la
# casa offre «Rimetti com'era», che è l'annulla di quel turno.
def _since(root: Path, kind: str, **params: Any) -> None:
    mutate_board(root, lambda board: model.add_since(board, kind, **params))
