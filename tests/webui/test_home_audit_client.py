"""«Segnala»: dalla frase scelta al messaggio nella chat del quaderno.

La selezione avviene nel reso, ma a Jenny la frase arriva citata, e lei la cerca
nel **`.md`**. Il sorgente e' gia' in mano — `/api/page` manda `raw` — quindi
basta ritrovarci dentro il testo scelto.

**Il valore di questo banco sta nei due rifiuti**, non nel caso che riesce. Un
commento attaccato al punto sbagliato e' peggio di un commento non scritto,
perche' nessuno dei due lati se ne accorge: Jenny lo legge, e parla di una frase
diversa da quella che avevi in mente.

Fino al 29/11/2026 una segnalazione scriveva anche un file in `audit/` (comando
`audit.create`). Il file non lo rileggeva piu' nessuno ed e' uscito: qui si
misura anche che non rientri.
"""

from __future__ import annotations

import json

from support.js_harness import ASSETS, function, locale, member, requires_node, run_js

AUDIT_JS = ASSETS / "home-audit.js"
APP_JS = ASSETS / "home-app.js"
API_JS = ASSETS / "shared" / "api-client.js"
RPC_JS = ASSETS / "shared" / "rpc-client.js"
I18N_JS = ASSETS / "shared" / "i18n.js"


pytestmark = requires_node


def _run(script: str) -> None:
    src = AUDIT_JS.read_text(encoding="utf-8")
    harness = "import assert from 'node:assert/strict';\n" + function(src, "offsetsIn")
    run_js(harness + "\n" + script)


def test_a_unique_selection_gives_its_offsets_in_the_source() -> None:
    _run("""
      const raw = '# Orto\\n\\nI pomodori vanno legati a giugno.\\n';
      const r = offsetsIn(raw, 'legati a giugno');
      assert.equal(r.ok, true);
      assert.equal(raw.slice(r.start, r.end), 'legati a giugno');
    """)


def test_a_selection_that_appears_twice_is_refused() -> None:
    """Ambigua vuol dire **non si ancora**, non «si prende la prima».

    Prendere la prima darebbe un messaggio ben formato, che Jenny legge e
    applica a una frase che non e' quella che avevi scelto: un guasto che
    nessuno dei due lati puo' vedere.
    """
    _run("""
      const raw = 'legare a giugno.\\n\\nMa non tutto: legare a giugno.\\n';
      const r = offsetsIn(raw, 'legare a giugno');
      assert.equal(r.ok, false);
      assert.equal(r.reason, 'ambiguous');
    """)


def test_a_selection_across_formatting_is_refused_and_not_guessed() -> None:
    """Nel reso c'e' «molto importante», nel sorgente «**molto** importante».

    E' il caso vero piu' comune del rifiuto, ed e' la ragione per cui la
    risposta dice cosa fare — scegli un pezzo senza grassetti dentro — invece
    di limitarsi a fallire.
    """
    _run("""
      const raw = 'Questo e\\' **molto** importante.\\n';
      const r = offsetsIn(raw, 'molto importante');
      assert.equal(r.ok, false);
      assert.equal(r.reason, 'notFound');
    """)


def test_an_empty_selection_is_not_an_anchor() -> None:
    _run("""
      for (const s of ['', '   ', '\\n', null, undefined]) {
        assert.equal(offsetsIn('qualcosa', s).reason, 'empty', JSON.stringify(s));
      }
    """)


def test_a_report_writes_no_file_and_asks_no_command() -> None:
    """Una segnalazione e' un messaggio in chat, e basta.

    Il file in `audit/` lo rileggeva una passata a orario, tolta il 27/11/2026:
    da allora ogni segnalazione ne lasciava uno aperto per sempre. Qui si misura
    che la casa non lo chieda piu' a nessuno: ne' un comando, ne' una rotta."""
    audit = AUDIT_JS.read_text(encoding="utf-8")
    assert "rpc-client" not in audit
    assert "createAudit" not in audit
    for src in (RPC_JS, API_JS):
        text = src.read_text(encoding="utf-8")
        assert "createAudit" not in text, src.name
        assert "audit.create" not in text, src.name
    for lang in ("it", "en"):
        assert "msgRef" not in locale(lang)["home"]["audit"], lang


def test_nothing_in_the_flow_asks_for_a_severity() -> None:
    """La gravita' e' uscita dal formato il 22/09/2026, e qui va misurata assente.

    Qui c'erano due banchi: uno teneva le quattro voci del client pari a quelle
    del linter della skill, l'altro le teneva tradotte in due lingue. Erano
    banchi giusti su una cosa sbagliata — un menu' che chiede a chi segnala di
    dare un voto alla propria lamentela, cioe' un campo da coda di smistamento
    in un posto dove chi segnala e chi corregge sono la stessa persona.

    **Quel che resta da misurare e' il verso opposto**, e in due punti, perche'
    sono due modi diversi di lasciarla rientrare: il client non la manda, e le
    lingue non ne portano piu' le parole.
    """
    client = (AUDIT_JS.read_text(encoding="utf-8")
              + API_JS.read_text(encoding="utf-8"))
    assert "severity" not in client
    assert "SEVERITIES" not in client

    for lang in ("it", "en"):
        data = locale(lang)
        assert "sev" not in data["home"]["audit"], lang


# ── L'atterraggio in chat ───────────────────────────────────────────────────


def _member(source: str, name: str) -> str:
    return member(source, name, prefixes=("async ",))


_HARNESS = """
import assert from 'node:assert/strict';

/* Le frasi vere e il `t` vero: i segnaposto li riempie lui, ed e' proprio il
   modo in cui li riempie che il banco deve misurare. */
const i18n = {
  locale: 'it',
  translations: { it: { home: { audit: __AUDIT_WORDS__ } } },
  __T__
};

__MESSAGE__

const sent = [];
class Home {
  constructor() {
    this.input = { value: '', };
    this.view = 'reader';
    this.autosize = 0;
  }
  _setView(v) { this.view = v; }
  /* Dal 05/10/2026 la chat del quaderno sale sopra il lettore: la stanza
     resta, la chat le sta davanti. */
  openChatOver() { this.chatOver = true; return true; }
  /* Come il vero: col filo giu' il messaggio non parte e resta nella casella. */
  _send() {
    if (this.wireDown) return false;
    sent.push(this.input.value);
    this.input.value = '';
    return true;
  }
  _autosize() { this.autosize += 1; }
  __BRING__
}
"""


def _run_app(script: str) -> None:
    words = locale("it")["home"]["audit"]
    harness = (
        _HARNESS
        .replace("__AUDIT_WORDS__", json.dumps(words, ensure_ascii=False))
        .replace("__T__", member(I18N_JS.read_text(encoding="utf-8"), "t"))
        .replace("__MESSAGE__", function(AUDIT_JS.read_text(encoding="utf-8"),
                                            "reportMessage"))
        .replace("__BRING__", _member(APP_JS.read_text(encoding="utf-8"), "_bringToChat"))
    )
    run_js(harness + "\n" + script)


def test_the_message_carries_the_page_the_quote_and_the_comment() -> None:
    """I tre pezzi, e ognuno serve a una cosa sola: quale pagina, quale frase,
    cosa non va. Nient'altro: l'id del file che non c'e' piu' non torna."""
    _run_app("""
      const m = reportMessage({
        title: 'Orto', quote: 'legare a giugno', comment: 'e\\' marzo',
      });
      assert.ok(m.includes('Orto'), m);
      assert.ok(m.includes('legare a giugno'), m);
      assert.ok(m.endsWith("e\\' marzo"), m);
      assert.ok(!m.includes('('), m);
    """)


def test_a_quoted_formula_reaches_jenny_as_it_was_written() -> None:
    """`String.replace(string, text)` legge `$$`, `$&` e `$'` nel testo come
    comandi: una formula citata arrivava a Jenny storpiata — `$$` diventava `$`,
    `$&` il segnaposto stesso, `$'` il resto della frase."""
    _run_app("""
      const quote = "$$E = mc^2$$ e $& e $' e $1";
      const m = reportMessage({ title: 'Fisica $&', quote, comment: 'c' });
      assert.ok(m.includes(quote), m);
      assert.ok(m.includes('«Fisica $&»'), m);
    """)


def test_filing_lands_in_the_chat_with_the_message_already_sent() -> None:
    """Il foglio e' gia' chiuso quando si arriva qui, e il commento sta solo
    in questo messaggio.

    Lasciarlo nella casella senza inviarlo vorrebbe dire che chi ha toccato
    Invia non ha segnalato niente. Quindi le asserzioni sono due: **la stanza**
    e **la partenza**.
    """
    _run_app("""
      const c = new Home();
      c._bringToChat({ title: 'Orto', quote: 'q', comment: 'non va' });
      assert.equal(c.chatOver, true, 'la chat del quaderno non e\u2019 salita');
      assert.equal(c.view, 'reader', 'il lettore e\u2019 sparito da sotto la chat');
      assert.equal(sent.length, 1);
      assert.ok(sent[0].includes('non va'), sent[0]);
      sent.length = 0;
    """)


def test_a_draft_in_the_composer_is_not_eaten() -> None:
    """Quel che stavi scrivendo non e' un danno collaterale.

    La casella viene usata come veicolo — e' l'unico modo di far disegnare la
    bolla da chi la disegna sempre — quindi la bozza va tolta e rimessa.
    """
    _run_app("""
      const c = new Home();
      c.input.value = 'stavo scrivendo questo';
      c._bringToChat({ title: 'X', quote: 'q', comment: 'w' });
      assert.equal(sent.length, 1);
      assert.ok(!sent[0].includes('stavo scrivendo'), sent[0]);
      assert.equal(c.input.value, 'stavo scrivendo questo');
      sent.length = 0;
    """)


def test_a_report_that_did_not_leave_stays_in_the_composer() -> None:
    """Col filo giu' `_send` non manda niente e lascia il messaggio nella
    casella: la bozza rimessa al suo posto lo cancellava, e la segnalazione
    tornava nel vuoto. Restano tutti e due, prima la segnalazione."""
    _run_app("""
      const c = new Home();
      c.wireDown = true;
      c.input.value = 'stavo scrivendo questo';
      c._bringToChat({ title: 'Orto', quote: 'q', comment: 'non va' });
      assert.equal(sent.length, 0);
      assert.ok(c.input.value.includes('non va'), 'la segnalazione non partita e\\u2019 sparita: ' + c.input.value);
      assert.ok(c.input.value.endsWith('stavo scrivendo questo'), 'la bozza si e\\u2019 persa: ' + c.input.value);
    """)


def test_a_report_that_did_not_leave_without_a_draft_is_left_alone() -> None:
    _run_app("""
      const c = new Home();
      c.wireDown = true;
      c._bringToChat({ title: 'Orto', quote: 'q', comment: 'non va' });
      assert.ok(c.input.value.includes('non va'), c.input.value);
      assert.ok(!c.input.value.endsWith('\\n'), c.input.value);
    """)


# ── Il foglio: quando si apre, e un invio solo ──────────────────────────────

_SHEET = """
import assert from 'node:assert/strict';

const notices = [];
function showToast(t, type) { notices.push([t, type]); }
// `shared/sheet.js`: qui il foglio non sale, il fuoco arriva subito.
const focusWhenSettled = (field) => field?.focus();
const i18n = { t: (k) => k };
let chosen = '';
const document = {
  getSelection: () => ({ toString: () => chosen, removeAllRanges() {} }),
};
__OFFSETS__

class Sheet {
  constructor(raw) {
    this.reader = { raw, notebook: 'orto', path: 'semina.md', title: 'Semina', editing: false };
    this.dialog = { open: false, showModal() { this.open = true; }, close() { this.open = false; } };
    this.quoteEl = { textContent: '' };
    this.commentEl = { value: '', focus() {} };
    this._selected = '';
    this.filed = [];
    this.onFiled = (s) => this.filed.push(s);
  }
  refresh() {}
  __OPEN__
  __SEND__
}
"""


def _run_sheet(script: str) -> None:
    src = AUDIT_JS.read_text(encoding="utf-8")
    harness = (
        _SHEET.replace("__OFFSETS__", function(src, "offsetsIn"))
        .replace("__OPEN__", member(src, "open", prefixes=()))
        .replace("__SEND__", member(src, "send", prefixes=()))
    )
    run_js(harness + "\n" + script)


def test_an_anchor_that_cannot_hold_is_said_before_the_comment_is_written() -> None:
    """Il controllo stava solo all'invio: chi sceglieva una frase ripetuta, o
    a cavallo di un grassetto, scriveva il commento e poi se lo vedeva
    rifiutare. Ora il foglio non si apre, e l'avviso dice perche'."""
    _run_sheet("""
      const f = new Sheet('legare a giugno. E poi: legare a giugno.');
      chosen = 'legare a giugno';
      f.open();
      assert.equal(f.dialog.open, false, 'il foglio si e\\u2019 aperto su un\\u2019ancora ambigua');
      assert.deepEqual(notices, [['home.audit.ambiguous', 'error']]);
      chosen = 'E poi';
      f.open();
      assert.equal(f.dialog.open, true);
      assert.equal(f._selected, 'E poi');
    """)


def test_a_second_tap_on_send_says_it_once() -> None:
    """Due tocchi su Invia facevano due messaggi in chat. Il foglio si chiude
    al primo, e il secondo non trova piu' niente da mandare."""
    _run_sheet("""
      const f = new Sheet('legare a giugno.');
      chosen = 'legare a giugno';
      f.open();
      f.commentEl.value = 'e\\u2019 marzo';
      f.send();
      f.send();
      assert.equal(f.dialog.open, false);
      assert.deepEqual(f.filed, [{ title: 'Semina', quote: 'legare a giugno', comment: 'e\\u2019 marzo' }]);
    """)


def test_an_empty_comment_keeps_the_sheet_open() -> None:
    _run_sheet("""
      const f = new Sheet('legare a giugno.');
      chosen = 'legare a giugno';
      f.open();
      f.commentEl.value = '   ';
      f.send();
      assert.equal(f.dialog.open, true);
      assert.deepEqual(f.filed, []);
      assert.deepEqual(notices.at(-1), ['home.audit.needComment', 'info']);
    """)


def test_a_page_that_changed_under_the_sheet_is_said_not_sent() -> None:
    """Jenny puo' riscrivere la pagina mentre il foglio e' aperto: se la frase
    scelta non c'e' piu', la citazione non la ritroverebbe nemmeno lei. Si dice,
    e il commento resta nel foglio."""
    _run_sheet("""
      const f = new Sheet('legare a giugno.');
      chosen = 'legare a giugno';
      f.open();
      f.commentEl.value = 'e\\u2019 marzo';
      f.reader.raw = 'legare a marzo.';
      f.send();
      assert.equal(f.dialog.open, true);
      assert.deepEqual(f.filed, []);
      assert.deepEqual(notices.at(-1), ['home.audit.notFound', 'error']);
    """)
