"""Le domande di ``shared/dialog.js`` come foglio dal basso, sotto Jenny.

Erano una scheda a metà schermo nel top layer di ``showModal()``: sopra ogni
``z-index``, quindi anche sopra Jenny, che nella casa sta sopra a tutto. Dal
01/12/2026 (proposta A) il foglio sale dal fondo, lascia a destra il posto per
lei, e si apre con ``show()``: il velo è il ``<dialog>`` stesso, a un livello
sotto il suo, e il resto della pagina diventa ``inert`` finché la domanda è
aperta. Sopra un altro modale si torna a ``showModal()``, perché un dialog
fuori dal top layer resterebbe sotto il suo velo, intoccabile.

Qui: come un messaggio si divide in domanda e spiegazione, come si apre e cosa
rimette a posto chiudendosi, e il livello nel foglio di stile.
"""

from __future__ import annotations

import json
import re

from support import css_levels
from support.home_dom import UI, requires_jsdom, run_home
from support.js_harness import ASSETS, function, requires_node, run_js

DIALOG_JS = ASSETS / "shared" / "dialog.js"
STYLE = ASSETS / "mobile-style.css"


def _source() -> str:
    return DIALOG_JS.read_text(encoding="utf-8")


def _split_harness() -> str:
    src = _source()
    title_max = re.search(r"const TITLE_MAX = \d+;", src)
    assert title_max, "TITLE_MAX non c'e' piu'"
    return (
        "import assert from 'node:assert/strict';\n"
        + title_max.group(0)
        + "\n"
        + function(src, "splitQuestion")
    )


@requires_node
def test_the_question_becomes_the_title_and_the_rest_the_explanation() -> None:
    run_js(_split_harness() + """
const cases = [
  ['Esci senza salvare? Le modifiche a questa pagina si perdono.',
   'Esci senza salvare?', 'Le modifiche a questa pagina si perdono.'],
  // Solo la domanda.
  ['Togliere «pane»?', 'Togliere «pane»?', ''],
  // La domanda in mezzo: il resto, nell'ordine, fa da spiegazione.
  ['Jenny ha cambiato questa pagina mentre la modificavi. La ricarico? Quel che hai scritto qui si perde.',
   'La ricarico?', 'Jenny ha cambiato questa pagina mentre la modificavi. Quel che hai scritto qui si perde.'],
  // Nessuna domanda, corto: tutto titolo.
  ['Nuovo nome:', 'Nuovo nome:', ''],
  // Inglese: la stessa regola.
  ['Delete "notes"? It cannot be undone.', 'Delete "notes"?', 'It cannot be undone.'],
];
for (const [message, title, body] of cases) {
  assert.deepEqual(splitQuestion(message), { title, body }, message);
}
""")


@requires_node
def test_a_long_message_is_never_a_wall_in_the_title_font() -> None:
    """Il carattere dei titoli è a 21 px: tre righe lì dentro sono un muro."""
    run_js(_split_harness() + """
const long = 'Questa frase non chiede niente ma va avanti abbastanza da riempire '
  + 'tre righe del foglio, e nel carattere dei titoli sarebbe un muro di testo.';
assert.deepEqual(splitQuestion(long), { title: '', body: long });
const longQuestion = 'Vuoi davvero che Jenny ricominci da capo questa pagina, '
  + 'buttando via tutte le sezioni che avete scritto insieme negli ultimi giorni? Si perde tutto.';
assert.equal(splitQuestion(longQuestion).title, '', 'una domanda lunga è finita nel titolo');
assert.equal(splitQuestion(longQuestion).body, longQuestion);
assert.deepEqual(splitQuestion(''), { title: '', body: '' });
""")


_OPEN_HARNESS = """
import assert from 'node:assert/strict';

class El {
  constructor(name) { this.name = name; this.inert = false; this.localName = 'div'; this.listeners = {}; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  removeEventListener(t, fn) { this.listeners[t] = (this.listeners[t] || []).filter((f) => f !== fn); }
  dispatchEvent(ev) { for (const fn of (this.listeners[ev.type] || []).slice()) fn(ev); return !ev.defaultPrevented; }
}
class Dialog extends El {
  constructor() { super('dialog'); this.localName = 'dialog'; this.open = false; this.how = null; }
  show() { this.open = true; this.how = 'show'; }
  showModal() { this.open = true; this.how = 'modal'; }
  close() { if (!this.open) return; this.open = false; this.dispatchEvent(new Event('close')); }
}
let modalOpen = false;
const keys = [];
const body = {
  children: [],
  appendChild(el) { this.children = this.children.filter((c) => c !== el); this.children.push(el); },
};
const document = {
  body,
  querySelector: (sel) => (sel === 'dialog:modal' && modalOpen ? {} : null),
  addEventListener: (t, fn) => keys.push(fn),
  removeEventListener: (t, fn) => { const i = keys.indexOf(fn); if (i >= 0) keys.splice(i, 1); },
};
"""


def _open_harness() -> str:
    return _OPEN_HARNESS + function(_source(), "openQuestion")


@requires_node
def test_a_question_opens_under_jenny_and_puts_the_page_back_on_close() -> None:
    run_js(_open_harness() + """
const house = new El('main');
const script = new El('script'); script.localName = 'script';
const dialog = new Dialog();
const form = new El('form-dialog');
body.children = [dialog, house, script, form];

const release = openQuestion(dialog);
assert.equal(dialog.how, 'show', 'showModal la mette sopra Jenny');
assert.equal(body.children.at(-1), dialog, 'non è in cima per Indietro (dismissTopDialog)');
assert.equal(house.inert, true, 'la casa sotto il velo resta toccabile');
assert.equal(form.inert, true);
assert.equal(script.inert, false);
assert.equal(dialog.inert, false, 'la domanda ha addormentato sé stessa');
assert.equal(keys.length, 1, 'Esc non ha nessuno che lo senta');

// Esc: il `cancel` annullabile, come Indietro.
let cancelled = 0;
dialog.addEventListener('cancel', () => { cancelled++; });
const ev = { key: 'Escape', preventDefault() {} };
keys[0](ev);
assert.equal(cancelled, 1);
assert.equal(dialog.open, false);
assert.equal(house.inert, false, 'chiusa la domanda, la casa è rimasta addormentata');
assert.equal(form.inert, false);
assert.equal(keys.length, 0, 'il tasto Esc resta in ascolto dopo la chiusura');
release();  // una seconda volta non fa niente
assert.equal(house.inert, false);
""")


@requires_node
def test_esc_refused_by_the_dialog_keeps_it_open() -> None:
    """Il modulo occupato rifiuta il `cancel`: Esc non deve chiuderlo lo stesso."""
    run_js(_open_harness() + """
const dialog = new Dialog();
body.children = [dialog];
openQuestion(dialog);
dialog.addEventListener('cancel', (e) => e.preventDefault());
keys[0]({ key: 'Escape', preventDefault() {} });
assert.equal(dialog.open, true);
""")


@requires_node
def test_on_top_of_another_modal_it_goes_back_to_the_top_layer() -> None:
    """Un modale rende inerte il resto del documento: una domanda fuori dal top
    layer resterebbe sotto il suo velo, senza che nessun tocco la raggiunga."""
    run_js(_open_harness() + """
const sheet = new El('sheet');
const dialog = new Dialog();
body.children = [dialog, sheet];
modalOpen = true;
const release = openQuestion(dialog);
assert.equal(dialog.how, 'modal');
assert.equal(sheet.inert, false, 'ci pensa il browser: niente inert a mano');
assert.equal(keys.length, 0);
release();
""")


@requires_node
def test_no_question_reaches_the_top_layer_by_itself() -> None:
    """Le tre domande passano da `openQuestion`: un `showModal()` scritto a
    mano in una di loro la rimetterebbe sopra Jenny."""
    src = _source()
    for name in ("confirmDialog", "promptDialog", "formDialog"):
        body = function(src, name)
        assert "openQuestion(dialog)" in body, name
        assert "dialog.showModal(" not in body, f"{name} apre ancora con showModal()"


def test_the_veil_sits_under_jenny_and_over_the_lightbox() -> None:
    levels = css_levels.levels(STYLE.read_text(encoding="utf-8"))

    def level(selector: str) -> int:
        found = [z for sel, z in levels if sel == selector]
        assert len(found) == 1, f"{selector}: {found}"
        return found[0]

    jenny = level(".jenny-duo")
    veil = level(".oc-dialog")
    assert veil < jenny, f"il velo delle domande ({veil}) copre Jenny ({jenny})"
    # Una domanda chiesta da una foto a tutto schermo deve starle sopra.
    assert veil > level(".image-lightbox")


@requires_jsdom
def test_in_the_house_a_danger_question_says_it_and_splits_the_message() -> None:
    run_home(f"""
import assert from 'node:assert/strict';
import {{ boot, tick, $ }} from './boot.mjs';
await boot();
const {{ confirmDialog }} = await import({json.dumps(str(UI))} + '/assets/shared/dialog.js');
const asked = confirmDialog('Eliminare «cucina» per sempre? Spariscono pagine e bacheca.',
  'Elimina per sempre', null, {{ danger: true }});
await tick(5);
const d = $('oc-confirm-dialog');
assert.equal(d.open, true);
assert.equal($('oc-confirm-title').textContent, 'Eliminare «cucina» per sempre?');
assert.equal($('oc-confirm-message').textContent, 'Spariscono pagine e bacheca.');
const kicker = $('oc-confirm-kicker');
assert.equal(kicker.hidden, false, 'un sì che non si annulla non lo dice');
const {{ i18n }} = await import({json.dumps(str(UI))} + '/assets/shared/i18n.js');
assert.equal(kicker.textContent.trim(), i18n.t('dialog.irreversible'));
assert.ok(i18n.t('dialog.irreversible') !== 'dialog.irreversible', 'manca nel dizionario');
const shell = document.querySelector('.home-shell');
const top = [...document.body.children].find((el) => el.contains(shell));
assert.equal(top.inert, true, 'la casa sotto il velo resta toccabile');
// Il tocco sul velo è un no.
d.dispatchEvent(new MouseEvent('click', {{ bubbles: true }}));
assert.equal(await asked, false);
assert.equal(top.inert, false, 'chiusa la domanda, la casa è rimasta addormentata');

// Una conferma di tutti i giorni: niente riga rossa.
const plain = confirmDialog('Togliere questa nota?');
await tick(5);
assert.equal(kicker.hidden, true);
assert.equal($('oc-confirm-message').hidden, true, 'una spiegazione vuota occupa una riga');
$('oc-confirm-ok').click();
assert.equal(await plain, true);
""")
