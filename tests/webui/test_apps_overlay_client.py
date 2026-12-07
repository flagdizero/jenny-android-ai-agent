"""Il velo di una mini-app: come si apre, cosa porta, come si chiude.

Una Jenny App si apre sopra tutto in un velo (``.app-frame-overlay``) con la
sua testata e la cornice. Le strade sono due — l'app servita dal gateway
(``openApp``) e la vista esterna dietro il proxy (``_openExternalView``) — e
montavano il velo ognuna con la sua copia. Qui si fissa cosa monta ciascuna, e
la differenza vera fra le due: il sandbox della cornice e la chiusura del
proxy.

In node, col modulo vero (``shared/apps-actions.js``) e un DOM ridotto a
quel che il velo tocca.
"""

from __future__ import annotations

import shutil
import tempfile
import textwrap
from pathlib import Path

from support.js_harness import ASSETS, member, requires_node, run_module

API_JS = (ASSETS / "shared" / "api-client.js").read_text(encoding="utf-8")

pytestmark = requires_node

_NEIGHBORS = {
    "api-client.js": (
        "export const api = {\n"
        "  getSecret() { return 'segreto'; },\n"
        # Il token dell'app, non il segreto: e' quello che finisce nella cornice.
        "  async appToken(slug) { return 'app-' + slug; },\n"
        # Il telefono, non un altro dispositivo: v. test_home_remote_phone_only_client.
        "  async isRemote() { return false; },\n"
        # Le due rotte della vista esterna, vere, sopra la `fetch` del banco.
        "  _fetch(url) { return fetch(url); },\n"
        + ",\n".join(
            member(API_JS, n).strip() for n in ("getAppView", "closeAppView")
        )
        + "\n};\n"
    ),
    "utils.js": """
export function escapeHtml(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
export function showToast(text, type) { globalThis.toasts.push([text, type]); }
export function showUndo() { return () => {}; }
""",
    "rpc-client.js": "export const rpc = { calls: [], async apps(m, p) { this.calls.push([m, p]); return { ok: true }; } };\n",
    "dialog.js": ("export async function confirmDialog() { return true; }\n"
                  "export async function promptDialog() { return null; }\n"
                  "export const asked = [];\n"
                  "export async function detailDialog(opts) { asked.push(opts);"
                  " return globalThis.pick ?? null; }\n"),
    "i18n.js": "export const i18n = { t: (k) => k, locale: 'it' };\n",
    "theme.js": """
export function currentTheme() { return { scheme: 'dark', accent: '#b2543f', onAccent: '#fff' }; }
export function themeTokens() { return ''; }
""",
}

_PRELUDE = """
import assert from 'node:assert/strict';
globalThis.toasts = [];
globalThis.fetches = [];
globalThis.window = { addEventListener() {} };
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.MutationObserver = class { observe() {} };

function el(tag) {
  const e = {
    tag, attrs: {}, children: [], on: {}, removed: false, className: '', src: '',
    _html: '', close: null,
    classes: new Set(),
  };
  e.classList = {
    add: (c) => e.classes.add(c), remove: (c) => e.classes.delete(c),
    contains: (c) => e.classes.has(c),
  };
  e.setAttribute = (k, v) => { e.attrs[k] = v; };
  e.appendChild = (c) => { e.children.push(c); };
  e.addEventListener = (t, fn) => { (e.on[t] ||= []).push(fn); };
  e.remove = () => { e.removed = true; };
  Object.defineProperty(e, 'innerHTML', {
    get: () => e._html,
    set: (v) => { e._html = v; e.close = v.includes('app-frame-close') ? el('button') : null; },
  });
  e.querySelector = (sel) => (sel === '.app-frame-close' ? e.close : null);
  return e;
}
globalThis.document = {
  documentElement: { lang: 'it' },
  body: el('body'),
  createElement: (tag) => el(tag),
};
globalThis.fetch = async (url, opts) => {
  fetches.push(url);
  if (url.endsWith('/view')) {
    return { ok: true, status: 200, json: async () => ({ url: 'http://127.0.0.1:4555/' }) };
  }
  return { ok: true, status: 200, json: async () => ({}) };
};

const { AppsActions } = await import('./shared/apps-actions.js');
const source = { onAppDataChanged() {}, jennyApps: [
  { slug: 'orto', name: 'Orto <b>' },
  { slug: 'meteo', name: 'Meteo', view_kind: 'external' },
  { slug: 'corso', name: 'Corso', per_notebook: true, notebooks: ['tedesco-a', 'tedesco-b'] },
  { slug: 'solo', name: 'Solo', per_notebook: true, notebooks: ['tedesco'] },
] };
const prompts = [];
const actions = new AppsActions(source, { sendChatPrompt(text, opts) { prompts.push([text, opts]); } });
const veils = () => document.body.children;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
"""


def _run(body: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "shared").mkdir()
        shutil.copy(ASSETS / "shared" / "apps-actions.js", root / "shared" / "apps-actions.js")
        # `apps-actions.js` cambia altezza ai fogli con `shared/sheet.js`: vero, coi suoi vicini.
        for name in ("sheet.js", "dom.js"):
            shutil.copy(ASSETS / "shared" / name, root / "shared" / name)
        for name, text in _NEIGHBORS.items():
            (root / "shared" / name).write_text(text, encoding="utf-8")
        entry = root / "prova.mjs"
        entry.write_text(_PRELUDE + textwrap.dedent(body), encoding="utf-8")
        run_module(entry)


def test_a_gateway_app_opens_in_a_veil_with_its_frame() -> None:
    _run(
        """
        await actions.openApp('orto');
        assert.equal(veils().length, 1);
        const veil = veils()[0];
        assert.equal(veil.className, 'app-frame-overlay');
        assert.ok(veil.classList.contains('visible'));
        assert.ok(veil.innerHTML.includes('Orto &lt;b&gt;'), 'il nome passa da escapeHtml');
        assert.ok(veil.innerHTML.includes('common.close'));
        const frame = veil.children[0];
        assert.equal(frame.tag, 'iframe');
        assert.equal(frame.attrs.sandbox, 'allow-scripts');
        assert.ok(frame.src.startsWith('/apps/orto/index.html?token=app-orto'),
                  'nella cornice il token dell\u2019app, mai il segreto del gateway');
        assert.ok(!frame.src.includes('segreto'));
        assert.deepEqual(Object.keys(actions._openApp).sort(), ['depth', 'iframe', 'notebook', 'overlay', 'slug']);
        assert.equal(actions._openApp.slug, 'orto');
        assert.equal(actions._openApp.overlay, veil);
        assert.equal(actions._openApp.iframe, frame);
        assert.equal(actions._openApp.depth, 1);
        """
    )


def test_the_close_button_closes_the_veil() -> None:
    _run(
        """
        await actions.openApp('orto');
        const veil = veils()[0];
        veil.close.on.click[0]();
        assert.equal(actions._openApp, null);
        assert.equal(veil.classList.contains('visible'), false);
        await sleep(250);
        assert.equal(veil.removed, true);
        assert.deepEqual(fetches, [], 'un\\'app del gateway non ha un proxy da chiudere');
        """
    )


def test_an_external_view_gets_the_wider_sandbox_and_its_proxy_closed() -> None:
    _run(
        """
        await actions.openApp('meteo');
        assert.deepEqual(fetches, ['/api/webui/apps/meteo/view']);
        const veil = veils()[0];
        assert.equal(veil.className, 'app-frame-overlay');
        assert.ok(veil.innerHTML.includes('Meteo'));
        const frame = veil.children[0];
        assert.equal(frame.src, 'http://127.0.0.1:4555/');
        assert.equal(frame.attrs.sandbox,
                     'allow-scripts allow-same-origin allow-forms allow-popups allow-modals');
        assert.equal(actions._openApp.external, true);
        assert.equal(actions._openApp.depth, 1);
        veil.close.on.click[0]();
        assert.deepEqual(fetches, ['/api/webui/apps/meteo/view', '/api/webui/apps/meteo/view/close']);
        """
    )


def test_opening_another_app_closes_the_first() -> None:
    _run(
        """
        await actions.openApp('meteo');
        const first = veils()[0];
        await actions.openApp('orto');
        assert.equal(first.classList.contains('visible'), false);
        assert.ok(fetches.includes('/api/webui/apps/meteo/view/close'),
                  'il proxy della vista chiusa va chiuso');
        assert.equal(actions._openApp.slug, 'orto');
        assert.equal(veils().length, 2, 'il primo esce dopo la dissolvenza');
        await sleep(250);
        assert.equal(first.removed, true);
        """
    )


def test_a_failed_external_view_leaves_the_open_app_alone() -> None:
    """Il proxy che non risponde non chiude quel che c'è: prima si chiede la
    vista, poi si smonta la vecchia."""
    _run(
        """
        await actions.openApp('orto');
        const open = actions._openApp;
        globalThis.fetch = async () => ({ ok: false, status: 502, json: async () => ({}) });
        await actions.openApp('meteo');
        assert.equal(actions._openApp, open);
        assert.deepEqual(toasts, [['apps.viewProxyFailed', 'error']]);
        assert.equal(veils().length, 1);
        """
    )


def test_an_app_opened_from_a_board_knows_its_notebook_and_talks_there() -> None:
    _run(
        """
        await actions.openApp('orto', { notebook: 'tedesco' });
        const frame = veils()[0].children[0];
        assert.ok(frame.src.includes('&notebook=tedesco'), 'la cornice non dice il quaderno');
        assert.equal(actions._openApp.notebook, 'tedesco');
        actions._onAppMessage({ source: frame.contentWindow,
                                data: { type: 'jenny:discuss', text: 'ciao' } });
        assert.equal(prompts.length, 1);
        assert.deepEqual(prompts[0][1], { notebook: 'tedesco' });
        assert.notEqual(prompts[0][0], '');
        // `jenny.discuss()` senza testo: la chat si apre col campo vuoto.
        await actions.openApp('orto', { notebook: 'tedesco' });
        actions._onAppMessage({ source: veils()[0].children[0].contentWindow,
                                data: { type: 'jenny:discuss', text: '' } });
        assert.deepEqual(prompts[1], ['', { notebook: 'tedesco' }]);
        actions.closeApp();
        await actions.openApp('orto');
        assert.ok(!actions._openApp.iframe.src.includes('notebook='));
        assert.equal(actions._openApp.notebook, '');
        """
    )


def test_an_app_kept_per_notebook_opened_from_outside_asks_which_notebook() -> None:
    _run(
        """
        const { asked } = await import('./shared/dialog.js');
        /* L'elenco in mano è vecchio (letto prima della posa): la casa lo rilegge. */
        const stale = source.jennyApps.find((a) => a.slug === 'solo');
        stale.notebooks = [];
        source.loadJennyApps = async () => { stale.notebooks = ['tedesco']; };
        await actions.openApp('solo');
        assert.equal(actions._openApp.notebook, 'tedesco', 'posata in un quaderno solo: quello');
        actions.closeApp();
        globalThis.pick = 'tedesco-b';
        await actions.openApp('corso');
        assert.deepEqual(asked.at(-1).actions.map((a) => a.id), ['tedesco-a', 'tedesco-b']);
        assert.equal(actions._openApp.notebook, 'tedesco-b');
        actions.closeApp();
        globalThis.pick = null;
        const before = actions._openApp;
        await actions.openApp('corso');
        assert.equal(actions._openApp, before, 'chiuso il dialogo, non si apre niente');
        """
    )
