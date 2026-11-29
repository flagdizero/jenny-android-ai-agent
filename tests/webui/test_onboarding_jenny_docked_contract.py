"""La mini Jenny dell'onboarding sta in fondo al contenuto, e non copre niente.

Fino al 29/11/2026 era ``position: absolute`` sul fondo della vista: nella build
play il passo ha in piu' il blocco del Drive, supera lo schermo, e lei copriva
«Ripristina da backup» (prova di rilascio su jenny_s22). Ora e' l'ultimo
elemento di ``.onboarding-content``, e il wizard ce la rimette dopo ogni
ridisegno di un passo, che riscrive il contenitore.
"""

from __future__ import annotations

import re

from support.js_harness import ASSETS, member, requires_node, run_js

CSS = (ASSETS / "mobile-style.css").read_text(encoding="utf-8")
WIZARD = (ASSETS / "onboarding-wizard.js").read_text(encoding="utf-8")


def _rule(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match, selector
    return match.group(1)


def test_jenny_is_in_the_flow_not_over_it() -> None:
    rule = _rule(".onboarding-jenny")
    assert "position: relative" in rule
    assert "absolute" not in rule and "fixed" not in rule
    assert "padding-bottom: 165px" not in CSS
    # Il passo non si restringe: altrimenti trabocca sopra di lei (provato su jenny_s22).
    assert "flex-shrink: 0" in _rule(".onboarding-center")


def test_the_heading_keeps_its_focus_without_the_white_box() -> None:
    assert "outline: none" in _rule(".onboarding-heading:focus")
    assert "heading.focus?.(" in WIZARD


@requires_node
def test_every_render_puts_jenny_back_at_the_end() -> None:
    run_js(
        "import assert from 'node:assert/strict';\n"
        "class W {\n"
        + member(WIZARD, "render")
        + member(WIZARD, "_dockJenny")
        + """
          _renderStep0() { this.contentEl.children = [{ id: 'step' }]; }
          _announceStep() {}
        }
        const content = {
          children: [],
          get lastElementChild() { return this.children[this.children.length - 1] || null; },
          appendChild(el) { this.children = this.children.filter((c) => c !== el).concat(el); },
        };
        const w = new W();
        w.contentEl = content; w.step = 0; w.jennyEl = { id: 'jenny' };
        w.render();
        assert.deepEqual(content.children.map((c) => c.id), ['step', 'jenny']);
        w.render();
        assert.deepEqual(content.children.map((c) => c.id), ['step', 'jenny']);
        """
    )
