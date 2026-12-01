"""``browser_do type`` scrive come una tastiera, e i giorni di un calendario si vedono.

Due buchi trovati il 01/12/2026 provando la ricerca dei treni su Trainline dal
telefono:

* ``type`` assegnava ``el.value``: React tiene sull'elemento un ``value`` suo che
  ricorda l'ultimo valore scritto, l'assegnazione aggiorna anche quel ricordo e
  l'evento ``input`` arrivava come «niente di nuovo». Il campo mostrava il testo,
  ``type`` rispondeva ``ok``, ma i suggerimenti delle stazioni non cambiavano;
* i giorni del calendario sono ``<button role="gridcell">``: il ruolo esplicito
  non era fra quelli accettati e lo snapshot li toglieva, quindi la data non si
  poteva scegliere;
* l'ora sono due ``<select>``: la pagina mette l'etichetta «Partenza alle» sui
  minuti e nessuna sulle ore, e lo snapshot chiamava le ore col loro valore
  (``combobox "11"``). Il modello ha mandato «17» ai minuti. Ora una tendina senza
  etichetta resta senza nome, lo stato dice che opzioni ha, e un ``select``
  sbagliato risponde con le opzioni che ci sono.

(Il quarto buco, il viewport di 0×0 della WebView mai misurata, è in Kotlin:
``HiddenWebView.create``.)

Arrivati ai risultati, la ricerca ha preso un 403 da DataDome e la pagina ha
aperto il suo captcha in un iframe; il testo sotto diceva «Nessun biglietto
disponibile» e l'aiutante l'ha riferito come vero. Ora snapshot e lettura dicono
quando in pagina c'è un captcha che si vede.

Le funzioni vere di ``browser_agent.js`` girano in node su elementi finti; il
campo «alla React» rifà il meccanismo del value tracker, e un caso di controllo
mostra che con la vecchia assegnazione l'evento andrebbe perso.
"""

from __future__ import annotations

import json
import pathlib

import pytest
from support.js_harness import member, requires_node, run_js

from jenny.agent.tools import browser

_JS = pathlib.Path(__file__).resolve().parents[3] / "android/app/src/main/res/raw/browser_agent.js"


def _js_functions(*names: str) -> str:
    src = _JS.read_text(encoding="utf-8")
    return "\n".join(member(src, n, prefixes=("function ",)) for n in names)


# Un <input> con il value tracker di React: il prototipo tiene il valore vero,
# l'elemento ha un `value` proprio che passa al prototipo e intanto se lo segna.
# Il gestore di `input` scarta l'evento se il valore è quello segnato.
_REACT_FIELD = """
globalThis.window = globalThis;
class HTMLInputElement {
  get value() { return this._v ?? ''; }
  set value(v) { this._v = String(v); }
}
globalThis.HTMLInputElement = HTMLInputElement;
globalThis.HTMLTextAreaElement = class {};
globalThis.Event = class { constructor(t, o) { this.type = t; Object.assign(this, o); } };
globalThis.InputEvent = class extends Event {};
globalThis.KeyboardEvent = class extends Event {};
const proto = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
function reactField() {
  const el = Object.create(HTMLInputElement.prototype);
  let tracked = '';
  Object.defineProperty(el, 'value', {
    get() { return proto.get.call(this); },
    set(v) { tracked = String(v); proto.set.call(this, v); },
  });
  el.tagName = 'INPUT';
  el.seen = [];
  el.events = [];
  el.getAttribute = () => null;
  el.focus = () => {};
  el.dispatchEvent = (ev) => {
    el.events.push(ev.type + (ev.key ? ':' + ev.key : '') +
                   (ev.inputType ? ':' + ev.inputType : ''));
    if (ev.type === 'input' && el.value !== tracked) {
      tracked = el.value;
      el.seen.push(el.value);
    }
  };
  return el;
}
"""


@requires_node
class TestTypingReachesTheFramework:
    def test_the_old_assignment_is_lost_on_a_react_field(self):
        """Controllo del banco: il campo finto si comporta come React."""
        script = _REACT_FIELD + """
        const el = reactField();
        el.value = 'Bologna';
        el.dispatchEvent(new Event('input', {bubbles: true}));
        console.log(JSON.stringify(el.seen));
        """
        assert json.loads(run_js(script)) == []

    def test_type_is_seen_by_a_react_field(self):
        script = _REACT_FIELD + _js_functions(
            "clean", "fire", "protoSetter", "typeInto", "isPassword", "act") + """
        const el = reactField();
        function resolve() { return {el}; }
        const out = act({steps: [{action: 'type', ref: '1:e0', text: 'Bologna'}]});
        console.log(JSON.stringify({out, seen: el.seen, events: el.events}));
        """
        out = json.loads(run_js(script))
        assert out["seen"] == ["Bologna"]
        step = out["out"]["results"][0]
        assert step["ok"] is True and step["value"] == "Bologna"

    def test_the_keys_and_the_input_event_arrive_in_order(self):
        """Gli autocomplete vecchi ascoltano i tasti, quelli nuovi `input`."""
        script = _REACT_FIELD + _js_functions(
            "clean", "fire", "protoSetter", "typeInto", "isPassword", "act") + """
        const el = reactField();
        function resolve() { return {el}; }
        act({steps: [{action: 'type', ref: '1:e0', text: 'Roma'}]});
        console.log(JSON.stringify(el.events));
        """
        assert json.loads(run_js(script)) == [
            "keydown:a", "input:insertText", "keyup:a", "change",
        ]

    def test_a_field_that_rewrites_the_text_still_fails(self):
        script = _REACT_FIELD + _js_functions(
            "clean", "fire", "protoSetter", "typeInto", "isPassword", "act") + """
        const el = reactField();
        const plain = el.dispatchEvent;
        el.dispatchEvent = (ev) => { plain(ev); if (ev.type === 'input') proto.set.call(el, 'X'); };
        function resolve() { return {el}; }
        const out = act({steps: [{action: 'type', ref: '1:e0', text: 'Roma'}]});
        console.log(JSON.stringify(out.results[0]));
        """
        step = json.loads(run_js(script))
        assert step["ok"] is False and "did not keep" in step["error"]

    def test_a_contenteditable_is_written_by_the_browser_not_by_value(self):
        """Prima `el.value = …` su un contenteditable inventava una proprietà e diceva ok."""
        script = _REACT_FIELD + _js_functions(
            "clean", "fire", "protoSetter", "typeInto", "isPassword", "act") + """
        const inserted = [];
        globalThis.document = {
          createRange: () => ({selectNodeContents() {}}),
          execCommand: (cmd, ui, text) => { inserted.push(cmd); el.textContent = text; return true; },
        };
        globalThis.getSelection = () => ({removeAllRanges() {}, addRange() {}});
        const el = {tagName: 'DIV', isContentEditable: true, textContent: '',
                    get innerText() { return this.textContent; },
                    getAttribute: () => null, focus() {}, dispatchEvent() {}};
        function resolve() { return {el}; }
        const out = act({steps: [{action: 'type', ref: '1:e0', text: 'ciao  Jenny'}]});
        console.log(JSON.stringify({step: out.results[0], inserted, own: 'value' in el}));
        """
        out = json.loads(run_js(script))
        assert out["inserted"] == ["insertText"]
        assert out["own"] is False
        assert out["step"]["ok"] is True and out["step"]["value"] == "ciao Jenny"


def _fake_el(tag: str, attrs: dict[str, str]) -> str:
    return "({tagName: %s, getAttribute: (k) => (%s)[k] ?? null, hasAttribute: (k) => k in %s})" % (
        json.dumps(tag.upper()), json.dumps(attrs), json.dumps(attrs))


@requires_node
class TestCalendarDaysAreReachable:
    def _roles(self, *elements: str) -> list:
        src = _JS.read_text(encoding="utf-8")
        consts = src[src.index("  var ACTIONABLE"):src.index("  function isPassword")]
        script = consts + _js_functions("isPassword", "role") + f"""
        console.log(JSON.stringify([{", ".join(f"role({e})" for e in elements)}]));
        """
        return json.loads(run_js(script))

    def test_a_day_of_the_calendar_is_a_gridcell(self):
        day = _fake_el("button", {"role": "gridcell",
                                  "aria-label": "Seleziona mercoledì, dicembre 2, 2026"})
        assert self._roles(day) == ["gridcell"]

    def test_a_button_with_a_role_we_do_not_know_stays_a_button(self):
        assert self._roles(
            _fake_el("button", {"role": "row"}),
            _fake_el("a", {"role": "img", "href": "/x"}),
            _fake_el("input", {"role": "presentation", "type": "text"}),
        ) == ["button", "link", "textbox"]

    def test_other_tags_with_an_unknown_role_stay_out(self):
        assert self._roles(
            _fake_el("div", {"role": "row"}),
            _fake_el("td", {"role": "none"}),
            _fake_el("a", {"role": "img"}),
        ) == [None, None, None]


_SELECTS = """
function sel(opts, value, attrs) {
  attrs = attrs || {};
  const options = opts.map((t) => ({text: t, value: t}));
  const el = {
    tagName: 'SELECT', options, selectedIndex: Math.max(0, opts.indexOf(value)),
    getAttribute: (k) => attrs[k] ?? null, hasAttribute: (k) => k in attrs,
    closest: () => null, querySelector: () => null,
    get value() { return options[this.selectedIndex].value; },
    innerText: opts.join(' '), events: [],
    dispatchEvent(ev) { this.events.push(ev.type); },
  };
  return el;
}
globalThis.Event = class { constructor(t, o) { this.type = t; Object.assign(this, o); } };
globalThis.document = {getElementById: () => null, querySelector: () => null};
"""
_HOURS = [f"{h:02d}" for h in range(24)]


@requires_node
class TestDropdownsSayWhatTheyHold:
    def _run(self, body: str):
        script = _SELECTS + _js_functions(
            "clean", "accessibleName", "optionsHint", "state", "fire", "protoSetter",
            "typeInto", "isPassword", "act") + body
        return json.loads(run_js(script))

    def test_an_unlabelled_dropdown_is_not_named_after_its_value(self):
        out = self._run(f"""
        const hours = sel({json.dumps(_HOURS)}, '11');
        console.log(JSON.stringify(accessibleName(hours, 'combobox')));
        """)
        assert out == ""

    def test_the_state_says_which_options_a_dropdown_has(self):
        out = self._run(f"""
        const hours = sel({json.dumps(_HOURS)}, '11');
        const minutes = sel(['00', '15', '30', '45'], '30', {{'aria-label': 'Partenza alle'}});
        console.log(JSON.stringify([state(hours, 'combobox'), state(minutes, 'combobox')]));
        """)
        assert out == [
            ['value="11"', 'options="00, 01, 02 … 23 (24)"'],
            ['value="30"', 'options="00, 15, 30, 45"'],
        ]

    def test_a_dropdown_is_found_by_what_it_offers(self):
        """filter="17" deve trovare le ore, non solo il 17 del calendario."""
        out = json.loads(run_js(_SELECTS + _js_functions("clean", "offers") + f"""
        const hours = sel({json.dumps(_HOURS)}, '11');
        const cities = sel(['Milano Centrale', 'Roma Termini'], 'Roma Termini');
        console.log(JSON.stringify([
          offers(hours, '17'), offers(hours, '1'), offers(hours, '99'),
          offers(cities, 'termini'), offers(cities, 'ro'), offers(cities, ''),
        ]));
        """))
        assert out == [True, False, False, True, False, False]

    def test_the_snapshot_filter_asks_the_options(self):
        snapshot = member(_JS.read_text(encoding="utf-8"), "snapshot", prefixes=("function ",))
        assert "(it.role === 'combobox' && offers(it.el, filter))" in snapshot
        assert 'a role works as a filter too (filter="combobox")' in snapshot

    def test_a_wrong_select_lists_the_options_that_exist(self):
        out = self._run("""
        const minutes = sel(['00', '15', '30', '45'], '30');
        function resolve() { return {el: minutes}; }
        const res = act({steps: [{action: 'select', ref: '1:e0', value: '17'}]});
        console.log(JSON.stringify(res.results[0]));
        """)
        assert out["ok"] is False
        assert out["error"] == 'no option "17" in this list; it has: 00, 15, 30, 45'

    def test_a_right_select_still_picks(self):
        out = self._run(f"""
        const hours = sel({json.dumps(_HOURS)}, '11');
        function resolve() {{ return {{el: hours}}; }}
        const res = act({{steps: [{{action: 'select', ref: '1:e0', value: '17'}}]}});
        console.log(JSON.stringify({{step: res.results[0], value: hours.value, events: hours.events}}));
        """)
        assert out["step"]["ok"] is True and out["value"] == "17"
        assert out["events"] == ["input", "change"]


_FRAMES = """
globalThis.location = {href: 'https://www.esempio.test/book/results'};
function frames(list) {
  globalThis.document = {querySelectorAll: () => list.map(([src, w, h]) => ({
    getAttribute: () => src, getBoundingClientRect: () => ({width: w, height: h}),
  }))};
}
"""


@requires_node
class TestACaptchaIsNamed:
    def _wall(self, *frames: tuple[str, int, int]) -> str:
        script = _FRAMES + _js_functions("wallHost", "botWall").replace(
            "function wallHost", _wall_hosts() + "function wallHost", 1) + f"""
        frames({json.dumps([list(f) for f in frames])});
        console.log(JSON.stringify(botWall()));
        """
        return json.loads(run_js(script))

    def test_the_datadome_captcha_of_trainline(self):
        src = "https://geo.captcha-delivery.com/captcha/?initialCid=x&hash=y"
        assert self._wall((src, 360, 640)) == "captcha-delivery.com"

    def test_an_invisible_recaptcha_does_not_count(self):
        """Il bollino di reCAPTCHA v3 sta su tante pagine qualsiasi."""
        src = "https://www.google.com/recaptcha/api2/anchor?k=x&size=invisible"
        assert self._wall((src, 256, 60 - 1)) == ""
        assert self._wall((src, 304, 78)) == "recaptcha"

    def test_other_frames_and_lookalike_hosts_do_not_count(self):
        assert self._wall(
            ("https://www.youtube.com/embed/abc", 640, 360),
            ("https://evilcaptcha-delivery.com/x", 640, 360),
            ("https://www.google.com/maps/embed?pb=1", 640, 360),
            ("not a url", 640, 360),
        ) == ""


def _wall_hosts() -> str:
    src = _JS.read_text(encoding="utf-8")
    start = src.index("  var WALL_HOSTS")
    return src[start:src.index(";", start) + 1] + "\n"


@pytest.fixture
def _clean_browser():
    browser.reset_browser_state()
    yield
    browser.reset_browser_state()


class TestTheModelIsToldOfTheCaptcha:
    def test_the_snapshot_says_it_first(self):
        from jenny.agent.tools.browser import _render_snapshot, _Session

        out = _render_snapshot(_Session("t"), {
            "url": "https://www.esempio.test/book/results", "title": "Risultati",
            "text": '- region "Nessun biglietto disponibile"', "wall": "captcha-delivery.com",
        })
        head, body = out.split("\n\n", 1)
        assert "bot check" in head and "captcha-delivery.com" in head
        assert "not an answer" in head and "Do not solve" in head
        assert "Nessun biglietto" in body

    def test_without_a_captcha_nothing_changes(self):
        from jenny.agent.tools.browser import _render_snapshot, _Session

        out = _render_snapshot(_Session("t"), {"url": "https://x.test/", "text": "- a", "wall": ""})
        assert "bot check" not in out

    async def test_the_read_says_it_too(self, monkeypatch, _clean_browser):
        from tests.agent.tools.test_browser import FakeBridge, _install, _tool

        class Walled(FakeBridge):
            def read(self, ref, max_chars, timeout):
                return self._js({"url": "https://x.test/r", "chars": 30,
                                 "text": "Nessun biglietto disponibile", "wall": "hcaptcha.com"})

        _install(monkeypatch, Walled)
        out = await _tool(browser.BrowserReadTool).execute()
        assert "bot check on this page (hcaptcha.com)" in out
        assert out.index("bot check") < out.index("Nessun biglietto")
