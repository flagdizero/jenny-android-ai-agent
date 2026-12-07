"""La scheda di un quaderno, e il seguito di una cancellazione in casa.

Tenere premuto un quaderno nella tendina «Con chi parli» apre la sua scheda:
Apri · Metti come pagina · Rinomina · Elimina — le stesse righe, nello stesso
ordine, della scheda di un'app nel cassetto. **Una cosa si appende dal posto
dove vive**.

`home-notebook.js` si importa vero, coi suoi vicini finti; `apps-actions.js`
invece e' vero anche lui, perche' la riga la disegna la sua `drawRow` — la
scheda e' la stessa cosa a vedersi, e una seconda copia del disegno
divergerebbe al primo ritocco.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import textwrap
from pathlib import Path

import pytest
from support.home_dom import requires_jsdom, run_home
from support.js_harness import ASSETS, ROOT, member, requires_node, run_js, run_module

pytestmark = requires_node

_NEIGHBORS = {
    "api-client.js": "export const api = { getSecret() { return 'ok'; } };\n",
    "utils.js": """
export function escapeHtml(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;'); }
export function showToast() {}
export function showUndo() { return () => {}; }
""",
    "rpc-client.js": "export const rpc = { calls: [], async apps(m, p) { this.calls.push([m, p]); return { ok: true }; } };\n",
    "dialog.js": ("export async function confirmDialog() { return true; }\n"
                  "export async function promptDialog() { return null; }\n"),
    "i18n.js": "export const i18n = { t: (k) => k };\n",
    "ws-manager.js": "export const wsManager = { on() {}, off() {}, request() {} };\n",
    "theme.js": "export function currentTheme() { return {}; }\nexport function themeTokens() { return ''; }\n",
    "conversation-list.js": "export const projectKey = (n) => 'project:' + n;\n",
}

_FAKE_DOM = """
const elements = new Map();
function createEl(id) {
  const el = {
    id, innerHTML: '', textContent: '', open: false, onclick: null,
    showModal() { this.open = true; },
    close() { this.open = false; },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    addEventListener() {},
  };
  if (id) elements.set(id, el);
  return el;
}
for (const id of ['home-notebook-sheet', 'home-notebook-sheet-title',
                  'home-notebook-sheet-actions', 'home-notebook-sheet-cancel']) createEl(id);
globalThis.document = {
  getElementById: (id) => elements.get(id) || null,
  createElement: () => createEl(null),
  documentElement: { lang: 'it' },
};
globalThis.window = { addEventListener() {} };
globalThis.MutationObserver = class { observe() {} };

function rows() {
  const html = elements.get('home-notebook-sheet-actions').innerHTML;
  return [...html.matchAll(/<button[^>]*data-action="([^"]+)"([^>]*)>/g)]
    .map(([, action, attr]) => ({ action, off: /\\bdisabled\\b/.test(attr) }));
}
"""


def _run(body: str, *, state: str | None = "free", rename: bool = False) -> None:
    door = (
        "null"
        if state is None
        else "{ state: (k, r) => { calls.push(['stato', k, r]); return '" + state + "'; },"
        "  append: async (k, r) => { calls.push(['append', k, r]); return true; },"
        "  detach: async (k, r) => { calls.push(['detach', k, r]); return true; } }"
    )
    script = (
        "import assert from 'node:assert/strict';\n"
        + _FAKE_DOM
        + textwrap.dedent(
            f"""
            const {{ NotebookCard }} = await import('./home-notebook.js');
            const calls = [];
            const DOOR = {door};
            const shell = {{
              homePages: () => DOOR,
              open: (n) => calls.push(['open', n]),
              delete: (n) => calls.push(['delete', n]),
            }};
            if ({json.dumps(rename)}) shell.rename = (n) => calls.push(['rename', n]);
            const card = new NotebookCard(shell);
            """
        )
        + body
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "shared").mkdir()
        shutil.copy(ASSETS / "home-notebook.js", root / "home-notebook.js")
        shutil.copy(ASSETS / "shared" / "apps-actions.js", root / "shared" / "apps-actions.js")
        # `apps-actions.js` cambia altezza ai fogli con `shared/sheet.js`: vero, coi suoi vicini.
        for name in ("sheet.js", "dom.js"):
            shutil.copy(ASSETS / "shared" / name, root / "shared" / name)
        shutil.copy(ASSETS / "shared" / "spines.js", root / "shared" / "spines.js")
        for name, text in _NEIGHBORS.items():
            (root / "shared" / name).write_text(text, encoding="utf-8")
        entry = root / "prova.mjs"
        entry.write_text(script, encoding="utf-8")
        run_module(entry)


# ── Le righe ────────────────────────────────────────────────────────────────


def test_the_rows_are_the_app_sheets_rows_in_the_same_order() -> None:
    """Chi ha imparato la scheda di un'app ha imparato questa."""
    _run(
        "card.show('piante');\n"
        "assert.deepEqual(rows().map((r) => r.action), ['open', 'pin', 'rename', 'delete']);\n"
        "assert.deepEqual(calls[0], ['stato', 'conversation', 'project:piante']);\n"
        "assert.equal(document.getElementById('home-notebook-sheet').open, true);\n",
        rename=True,
    )


def test_without_a_way_to_rename_there_is_no_rename_row() -> None:
    """Una riga che non fa niente e' peggio di una riga che manca."""
    _run(
        "card.show('piante');\n"
        "assert.deepEqual(rows().map((r) => r.action), ['open', 'pin', 'delete']);\n",
        rename=False,
    )


def test_a_pinned_notebook_offers_to_unpin_it() -> None:
    _run(
        "card.show('piante');\n"
        "assert.equal(rows()[1].action, 'unpin');\n",
        state="pending",
    )


def test_with_the_pages_full_the_pin_row_is_off() -> None:
    _run(
        "card.show('piante');\n"
        "assert.equal(rows()[1].action, 'pin');\n"
        "assert.equal(rows()[1].off, true);\n",
        state="full",
    )


def test_the_name_in_the_title_is_text_not_markup() -> None:
    """Il nome del quaderno viene dal disco: nel titolo e' testo."""
    _run(
        "card.show('<b>x');\n"
        "const t = document.getElementById('home-notebook-sheet-title').innerHTML;\n"
        "assert.ok(t.includes('&lt;b>x'), t);\n"
    )


# ── Cosa fanno ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("open", ["open", "piante"]),
        ("pin", ["append", "conversation", "project:piante"]),
        ("unpin", ["detach", "conversation", "project:piante"]),
        ("rename", ["rename", "piante"]),
        ("delete", ["delete", "piante"]),
    ],
)
def test_each_row_asks_the_shell(action, expected) -> None:
    _run(
        f"await card.perform({json.dumps(action)}, 'piante');\n"
        f"assert.deepEqual(calls.at(-1), {json.dumps(expected)});\n",
        rename=True,
    )


# ── Il seguito di una cancellazione, in casa ────────────────────────────────


def _member(source: str, name: str) -> str:
    return member(source, name, prefixes=("async ",))


def _run_follow_up(body: str, *, confirmed: bool, current_key: str | None) -> None:
    method = _member((ASSETS / "home-app.js").read_text(encoding="utf-8"), "deleteNotebook")
    script = textwrap.dedent(
        f"""
        import assert from 'node:assert/strict';
        const history = [];
        async function deleteProjectFlow(...args) {{
          history.push(['chiede', args[0], args.length]);
          return {json.dumps(confirmed)};
        }}
        const projectNameOf = (k) => (k && k.startsWith('project:') ? k.slice(8) : null);
        const projectKey = (n) => 'project:' + n;
        const sessionManager = {{ currentKey: {json.dumps(current_key)}, personalKey: 'websocket:default' }};
        const i18n = {{ t: (k) => k }};
        const NOTEBOOK_ROOMS = ['board', 'drawer', 'reader'];
        function showToast(t) {{ history.push(['avviso', t]); }}
        class Shell {{
          constructor() {{
            this.who = {{ refresh: async () => history.push(['tendina']) }};
            this._drafts = new Map();
            /* Si cancella dalla scheda dei Quaderni, ma un quaderno aperto e'
               una bacheca (05/10/2026): da li' si esce. */
            this.view = 'board';
            /* La chat torna alla personale dietro la sua foto, senza farsi
               vedere: e' il trasloco (banco suo). */
            this.chatMove = {{ retune: async (home, k) => history.push(['conversation', k]) }};
          }}
          _setView(v) {{ history.push(['stanza', v]); this.view = v; return true; }}
          /* La chat cambia dove sta: passare dalla regola delle pagine, dalla
             pagina Quaderni, porterebbe alla pagina chat. */
          async showConversation(k) {{ history.push(['conversation', k]); }}
          async switchConversation(k) {{ history.push(['dirottata', k]); }}
          pagesPort() {{ return {{ reload: async () => history.push(['pagine']) }}; }}
          {method}
        }}
        const g = new Shell();
        """
    ) + body
    run_js(script)


def test_a_delete_asks_with_the_one_vocabulary() -> None:
    """Il vocabolario e' uno solo: la casa non passa parole proprie."""
    _run_follow_up(
        "await g.deleteNotebook('piante');\n"
        "assert.deepEqual(history[0], ['chiede', 'piante', 1]);\n",
        confirmed=True,
        current_key=None,
    )


def test_deleting_the_notebook_you_are_in_takes_you_home() -> None:
    """Restare in una chat che non esiste piu' vorrebbe dire scrivere a vuoto."""
    _run_follow_up(
        "await g.deleteNotebook('piante');\n"
        "assert.deepEqual(history.map((x) => x[0]), ['chiede', 'stanza', 'conversation', 'tendina', 'pagine', 'avviso']);\n"
        "assert.deepEqual(history[1], ['stanza', 'chat'], 'si resta sulla bacheca di un quaderno cancellato');\n"
        "assert.deepEqual(history[2], ['conversation', 'websocket:default']);\n",
        confirmed=True,
        current_key="project:piante",
    )


def test_deleting_another_notebook_leaves_you_where_you_are() -> None:
    _run_follow_up(
        "await g.deleteNotebook('piante');\n"
        "assert.ok(!history.some((x) => x[0] === 'conversation'), 'ti ha spostato');\n"
        "assert.ok(history.some((x) => x[0] === 'pagine'), 'le pagine non sono state rilette');\n"
        "assert.ok(history.some((x) => x[0] === 'tendina'), 'la tendina non si e ridisegnata');\n",
        confirmed=True,
        current_key="project:altro",
    )


def test_saying_no_changes_nothing() -> None:
    _run_follow_up(
        "const done = await g.deleteNotebook('piante');\n"
        "assert.equal(done, false);\n"
        "assert.deepEqual(history.map((x) => x[0]), ['chiede']);\n",
        confirmed=False,
        current_key="project:piante",
    )


# ── Il guscio ───────────────────────────────────────────────────────────────


def test_back_closes_the_notebook_sheet_before_anything_else() -> None:
    """La scheda sta nel top layer, **sopra** la pagina Quaderni da cui si
    apre: Indietro chiude prima lei, e solo alla pressione dopo lascia la
    pagina."""
    app_js = (ASSETS / "home-app.js").read_text(encoding="utf-8")
    chain = app_js.split("_closeOverlays({ editor = true } = {}) {", 1)[1].split("\n  }\n", 1)[0]
    html = (ASSETS.parent / "index.html").read_text(encoding="utf-8")
    assert '<dialog class="oc-sheet" id="home-notebook-sheet">' in html, (
        "la scheda non e' piu' un <dialog>: Indietro, che guarda dialog[open], non la vede"
    )
    assert chain.index("dismissTopDialog()") < chain.index("handleBack()")


def test_the_sheet_is_in_the_page_and_shipped() -> None:
    html = (ASSETS.parent / "index.html").read_text(encoding="utf-8")
    for id_ in ("home-notebook-sheet", "home-notebook-sheet-title",
                "home-notebook-sheet-actions", "home-notebook-sheet-cancel"):
        assert f'id="{id_}"' in html, id_
    manifest = (ROOT / "jenny" / "utils" / "android_assets.py").read_text(encoding="utf-8")
    assert '"assets/home-notebook.js"' in manifest


def test_the_delete_flow_has_a_single_notebook_vocabulary() -> None:
    """Le parole sono una sola serie: quel che si cancella e' un quaderno."""
    src = (ASSETS / "shared" / "project-delete.js").read_text(encoding="utf-8")
    words = src.split("export const NOTEBOOK_DELETE_WORDS = {", 1)[1].split("};", 1)[0]
    assert "confirm: 'workspace.deleteProjectConfirm'" in words
    assert "confirmWithChat: 'workspace.deleteProjectConfirmWithChat'" in words
    assert "failed: 'workspace.deleteProjectFailed'" in words
    assert "export async function deleteProjectFlow(name, words = NOTEBOOK_DELETE_WORDS)" in src


# ── Rinomina, dal lato della casa ───────────────────────────────────────────


def _run_rename(
    body: str, *, written: str | None, current_key: str | None, refuses: bool | str = False,
) -> None:
    app_js = (ASSETS / "home-app.js").read_text(encoding="utf-8")
    method = _member(app_js, "renameNotebook")
    draft = _member(app_js, "_renameDraft")
    script = textwrap.dedent(
        f"""
        import assert from 'node:assert/strict';
        const {{ isOpenableProjectName }} = await import({json.dumps((ASSETS / "shared" / "conversation-list.js").as_uri())});
        const history = [];
        const projectKey = (n) => 'project:' + n;
        async function promptDialog(msg, opts) {{
          history.push(['chiede', opts.initial]);
          /* Il dialog vero, con un `validate` che dice no, resta aperto: qui
             l'errore si segna, e chi l'ha scritto annulla. */
          const answer = {json.dumps(written)};
          const problem = opts.validate && typeof answer === "string" ? opts.validate(answer) : null;
          if (problem) {{ history.push(['resta aperto', problem]); return null; }}
          return {json.dumps(written)};
        }}
        const rpc = {{
          async renameProject(a, b) {{
            history.push(['rpc', a, b]);
            const refusal = {json.dumps(refuses)};
            if (refusal) {{
              const err = new Error('a folder named viaggi already exists');
              if (typeof refusal === 'string') err.code = refusal;
              throw err;
            }}
          }},
        }};
        // La disposizione della mappa: la misura test_map_layout_client.py.
        async function moveLayoutKey(a, b) {{ history.push(['mappa', a, b]); return true; }}
        const sessionManager = {{ currentKey: {json.dumps(current_key)} }};
        const i18n = {{ t: (k, p) => p && p.error !== undefined ? k + ':' + p.error
          : p && p.name !== undefined ? k + '|' + p.name : k }};
        function showToast(t, type) {{ history.push(['avviso', t, type]); }}
        class Shell {{
          constructor() {{
            this.who = {{ refresh: async () => history.push(['tendina']) }};
            this.homePages = {{ renameConversation: (a, b) => history.push(['pagina0', a, b]) }};
            this._drafts = new Map();
            this.input = {{ value: '' }};
          }}
          async showConversation(k) {{ history.push(['conversation', k]); }}
          async switchConversation(k) {{ history.push(['dirottata', k]); }}
          pagesPort() {{ return {{ reload: async () => history.push(['pagine']) }}; }}
          {method}
          {draft}
        }}
        const g = new Shell();
        """
    ) + body
    run_js(script)


def test_renaming_the_notebook_you_are_in_keeps_you_there_under_the_new_name() -> None:
    _run_rename(
        "assert.equal(await g.renameNotebook('viaggio'), true);\n"
        "assert.deepEqual(history[0], ['chiede', 'viaggio'], 'la domanda non parte dal nome attuale');\n"
        "assert.deepEqual(history[1], ['rpc', 'viaggio', 'viaggi']);\n"
        "assert.ok(history.some((x) => x[0] === 'pagina0' && x[2] === 'project:viaggi'));\n"
        "assert.ok(history.some((x) => x[0] === 'conversation' && x[1] === 'project:viaggi'),\n"
        "  'eri nel quaderno e non ci sei rimasta');\n"
        "assert.ok(history.some((x) => x[0] === 'tendina'));\n"
        "assert.ok(history.some((x) => x[0] === 'pagine'));\n"
        # La tendina rilegge prima del cambio: il titolo chiede alla sua cache
        # quante pagine ha il quaderno, e sul telefono la pastiglia perdeva il
        # numero (23/09/2026).
        "const order = history.map((x) => x[0]);\n"
        "assert.ok(order.indexOf('tendina') < order.indexOf('conversation'),\n"
        "  'la tendina rilegge dopo il cambio: la pastiglia perde il numero');\n",
        written=" viaggi ",
        current_key="project:viaggio",
    )


def test_renaming_another_notebook_leaves_you_where_you_are() -> None:
    _run_rename(
        "await g.renameNotebook('viaggio');\n"
        "assert.ok(!history.some((x) => x[0] === 'conversation'), 'ti ha spostato');\n"
        "assert.ok(history.some((x) => x[0] === 'pagine'));\n",
        written="viaggi",
        current_key=None,
    )


@pytest.mark.parametrize("written", [None, "", "   ", "viaggio"], ids=["cancel", "vuoto", "spazi", "uguale"])
def test_nothing_to_rename_asks_nothing_of_the_gateway(written) -> None:
    _run_rename(
        "assert.equal(await g.renameNotebook('viaggio'), false);\n"
        "assert.deepEqual(history.map((x) => x[0]), ['chiede']);\n",
        written=written,
        current_key="project:viaggio",
    )


def test_a_name_that_would_not_open_is_said_before_the_round_trip() -> None:
    """La stessa regola del gateway, detta subito: senza, «Ricerca ETNA»
    andrebbe e tornerebbe col suo rifiuto. Dal 29/09/2026 la si dice **dentro**
    il dialog, che resta aperto col testo scritto (collaudo del 27/09)."""
    _run_rename(
        "assert.equal(await g.renameNotebook('viaggio'), false);\n"
        "assert.ok(!history.some((x) => x[0] === 'rpc'), 'un nome non valido e arrivato al gateway');\n"
        "assert.deepEqual(history.at(-1), ['resta aperto', 'scope.invalidName']);\n",
        written="Ricerca ETNA",
        current_key=None,
    )


def test_a_refused_rename_changes_nothing_at_home() -> None:
    _run_rename(
        "assert.equal(await g.renameNotebook('viaggio'), false);\n"
        "assert.deepEqual(history.map((x) => x[0]), ['chiede', 'rpc', 'avviso']);\n"
        "assert.equal(history.at(-1)[2], 'error');\n",
        written="viaggi",
        current_key="project:viaggio",
        refuses=True,
    )


def test_a_rename_refused_while_jenny_works_there_is_said_in_the_readers_language() -> None:
    """Il rifiuto ``conflict`` (un turno, un subagent, una passata del giardiniere
    in corso) e' una condizione attesa: la sua frase sta nell'i18n, non nel testo
    inglese del server. Neanche un errore imprevisto lo mostra (10/10/2026): il
    motivo inglese finiva nel toast italiano, e resta nel log."""
    _run_rename(
        "assert.equal(await g.renameNotebook('viaggio'), false);\n"
        "assert.deepEqual(history.at(-1), ['avviso', 'home.notebook.renameBusy|viaggio', 'error']);\n",
        written="viaggi",
        current_key="project:viaggio",
        refuses="conflict",
    )
    _run_rename(
        "await g.renameNotebook('viaggio');\n"
        "assert.deepEqual(history.at(-1), ['avviso', 'home.notebook.renameFailed|viaggio', 'error']);\n",
        written="viaggi",
        current_key="project:viaggio",
        refuses=True,
    )


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("name_taken", "home.notebook.renameTaken|viaggi"),
        ("not_found", "home.notebook.renameMissing|viaggio"),
    ],
)
def test_the_expected_refusals_are_said_in_the_readers_language(code, expected) -> None:
    """«a folder named viaggi already exists» finiva
    tale e quale dentro la frase italiana. Il nome occupato e' quello **nuovo**,
    il quaderno sparito e' il **vecchio**; nessuno dei due porta il testo del
    server."""
    _run_rename(
        "assert.equal(await g.renameNotebook('viaggio'), false);\n"
        f"assert.deepEqual(history.at(-1), ['avviso', {json.dumps(expected)}, 'error']);\n",
        written="viaggi",
        current_key="project:viaggio",
        refuses=code,
    )


def test_the_refusal_keys_exist_in_both_languages() -> None:
    from support.js_harness import locale

    for language in ("it", "en"):
        notebook = locale(language)["home"]["notebook"]
        for key in ("renameBusy", "renameTaken", "renameMissing", "renameFailed"):
            assert notebook.get(key), f"{language}: home.notebook.{key}"


def test_the_sheet_gets_its_rename_row_from_the_shell() -> None:
    """La riga «Rinomina» c'e' solo se il guscio sa rinominare: adesso sa."""
    app_js = (ASSETS / "home-app.js").read_text(encoding="utf-8")
    card = app_js.split("notebookCard() {", 1)[1].split("\n  }\n", 1)[0]
    assert "rename: (name) => this.renameNotebook(name)" in card


# ── La casa vera, in jsdom ───────────────────────────────────────────────────


@requires_jsdom
def test_with_the_real_home_full_no_sheet_offers_to_pin() -> None:
    """Il valore di ``pagesPort().state`` attraversa ``shared/apps-actions.js``:
    rinominato da una parte sola (``'piena'`` in casa, ``'full'`` nella scheda),
    le pagine piene non spegnevano piu' niente."""
    run_home(
        """
import assert from 'node:assert/strict';
import { boot, tick, routes } from './boot.mjs';
routes['/api/home/pages'] = {
  pages: [{ id: 'p1', kind: 'app', ref: 'todo' }, { id: 'p2', kind: 'app', ref: 'meteo' }],
  order: ['app', 'chat', 'p1', 'p2', 'notebooks', 'settings'],
  fixed: ['app', 'chat', 'notebooks', 'settings'], max: 2,
};
const app = await boot();
await tick(30);
assert.equal(app.homePages.full, true, 'la prova parte da una casa piena');
assert.equal(app.pagesPort().state('app', 'orto'), 'full');
app.notebookCard().show('orto');
await tick(10);
const pin = document.querySelector('[data-action="pin"]');
assert.ok(pin, document.body.innerHTML.slice(0, 400));
assert.equal(pin.disabled, true, 'con le pagine piene si puo\\u2019 ancora appendere');

// La scheda di una Jenny App e' quella di `shared/apps-actions.js`: e' li' che
// il nome diverso spegneva il cancello.
app.appsSource().jennyApps = [{ slug: 'garden', name: 'Garden' }];
app.appsActions().showJennyAppSheet('garden');
const appPin = document.querySelector('#jenny-app-sheet-actions [data-action="pin"]');
assert.ok(appPin, document.getElementById('jenny-app-sheet-actions')?.innerHTML);
assert.equal(appPin.disabled, true, 'la scheda di una app appende a casa piena');
"""
    )
