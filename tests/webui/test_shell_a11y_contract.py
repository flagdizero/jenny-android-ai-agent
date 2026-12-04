"""I nomi accessibili e la tastiera dei documenti.

Struttura, non comportamento: il markup di `index.html` e `onboarding.html` letto
come un albero. La misura vera — i nomi che l'albero AX di Chrome calcola, e il
Tab con la tastiera fisica — e' nel rapporto della correzione; qui ci sono le
cose che la tengono in piedi e che si rompono in silenzio:

- una `<label>` che avvolge un bottone presta al campo il nome del bottone
  (il composer della casa si chiamava «Allega» per TalkBack);
- una `<label>` senza testo toglie al campo il nome che il segnaposto gli dava;
- un'icona Tabler e' un glifo nell'area privata di Unicode: se non e' nascosta,
  entra nel nome del bottone (« Jenny») o *e'* il nome.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

from support.js_harness import ASSETS, UI, locale

SHELLS = ("index.html", "onboarding.html")

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
         "source", "track", "wbr"}


class _Node:
    def __init__(self, tag: str, attrs: dict[str, str | None], parent: _Node | None):
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[_Node] = []
        self.text = ""

    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def ancestors(self):
        n = self.parent
        while n is not None:
            yield n
            n = n.parent


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, dict(attrs), self.cur)
        self.cur.children.append(node)
        if tag not in _VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(_Node(tag, dict(attrs), self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.text += data


def _tree(shell: str) -> _Node:
    t = _Tree()
    t.feed((UI / shell).read_text(encoding="utf-8"))
    return t.root


def _by_id(root: _Node, ident: str) -> _Node:
    found = [n for n in root.walk() if n.attrs.get("id") == ident]
    assert len(found) == 1, f"#{ident}: {len(found)} elementi"
    return found[0]


# ── La label del composer ──────────────────────────────────────────────


def test_no_label_wraps_a_button() -> None:
    """Una `<label>` non puo' contenere un bottone (HTML non valido), e se lo
    contiene il nome del bottone entra in quello del campo."""
    offenders = []
    for shell in SHELLS:
        for label in (n for n in _tree(shell).walk() if n.tag == "label"):
            inner = [n for n in label.walk() if n is not label
                     and n.tag in ("button", "select", "textarea", "input")]
            if any(n.tag == "button" for n in inner) or len(inner) > 1:
                offenders.append(f"{shell}: label.{'.'.join(label.classes())}")
    assert not offenders, offenders


def test_the_home_composer_takes_its_name_from_its_placeholder() -> None:
    """Il campo della casa non ha piu' una `<label>` attorno: il nome e' il
    segnaposto, che `home-app.js` scrive da i18n (nessun `aria-label` italiano
    fisso che la lingua inglese non riscriverebbe)."""
    root = _tree("index.html")
    field = _by_id(root, "home-input")
    assert not any(a.tag == "label" for a in field.ancestors())
    assert "home-field" in field.parent.classes() and field.parent.tag == "div"
    assert "aria-label" not in field.attrs
    app = (ASSETS / "home-app.js").read_text(encoding="utf-8")
    assert re.search(r"this\.input\.placeholder\s*=\s*i18n\.t\(", app), (
        "home-app.js non scrive piu' il segnaposto del campo: il campo resta senza nome"
    )


def test_a_tap_on_the_composer_margin_still_lands_in_the_field() -> None:
    """La `<label>` serviva a una cosa: un tocco sul margine sinistro della
    pastiglia metteva il cursore nel campo. Senza label il margine deve stare
    sul campo stesso, non sulla pastiglia."""
    css = (ASSETS / "home-style.css").read_text(encoding="utf-8")
    field = re.search(r"\n\.home-field \{([^}]*)\}", css).group(1)
    assert re.search(r"padding:\s*0 4px 0 0;", field), field
    inp = re.search(r"\n\.home-input \{([^}]*)\}", css).group(1)
    assert re.search(r"padding:\s*10px 0 10px 14px;", inp), inp


def test_the_board_search_has_a_name() -> None:
    """La lente della bacheca e' un bottone con un'icona sola: il nome glielo
    da' il guscio, tradotto; e il campo che apre porta il segnaposto anche
    come nome, perche' TalkBack non legge un segnaposto da solo."""
    root = _tree("index.html")
    lens = _by_id(root, "home-board-search-open")
    assert lens.tag == "button"
    app = (ASSETS / "home-app.js").read_text(encoding="utf-8")
    assert "this.boardSearchBtn?.setAttribute('aria-label', i18n.t('board.search.title'))" in app
    # Anche il + della bacheca, e i nomi si danno appena i bottoni ci sono.
    assert _by_id(root, "home-board-add").tag == "button"
    assert "this.boardAddBtn?.setAttribute('aria-label', i18n.t('board.add.title'))" in app
    board = (ASSETS / "home-board.js").read_text(encoding="utf-8")
    assert "input.setAttribute('aria-label', i18n.t('board.search.placeholder'))" in board


# ── Icone e nomi ──────────────────────────────────────────────────────


def test_every_tabler_icon_is_hidden_from_the_accessibility_tree() -> None:
    offenders = []
    for shell in SHELLS:
        for n in _tree(shell).walk():
            if n.tag == "i" and "ti" in n.classes() and n.attrs.get("aria-hidden") != "true":
                offenders.append(f"{shell}: i.{'.'.join(n.classes())}")
    assert not offenders, offenders


_HOME_LABELLED = {
    "home-name": "home-name-label",
    "home-jenny-floating": "home-jenny-floating-label",
}


def test_the_home_fields_are_named_by_the_label_they_sit_next_to() -> None:
    """Il nome del campo e' l'etichetta gia' scritta accanto (tradotta dal JS
    della stanza): `aria-labelledby` la segue in ogni lingua da solo."""
    root = _tree("index.html")
    for ident, label in _HOME_LABELLED.items():
        node = _by_id(root, ident)
        assert node.attrs.get("aria-labelledby") == label, ident
        _by_id(root, label)


# ── Il FAB nascosto fuori dal Tab ─────────────────────────────────────


def test_the_first_run_says_its_steps_and_its_choices() -> None:
    """Il primo avvio aveva zero attributi aria (giro UX dell'11/10/2026, §9):
    i pallini non dicevano a che passo sei, le schede del formato non dicevano
    quale era scelta, e i modelli erano `div` che la tastiera non raggiungeva."""
    wizard = (ASSETS / "onboarding-wizard.js").read_text(encoding="utf-8")
    assert 'role="progressbar"' in wizard and "onboarding.stepOf" in wizard
    assert wizard.count('aria-pressed="${this.format ===') == 2
    assert 'role="button" tabindex="0"' in wizard
    assert "overlay.setAttribute('role', 'status')" in wizard
    assert "_announceStep()" in wizard
    for lang in ("it", "en"):
        assert "{n}" in locale(lang)["onboarding"]["stepOf"]
