"""Le Jenny App si accorgono dei cambi che arrivano dal gateway.

Due frame: ``apps_list_changed`` (un turno ha scritto in ``apps/``) e
``app_data_changed`` (un'azione di un'app e' girata come tool). Dal 21 al
24/09/2026 non li ascoltava nessuno (`98a0230` si era portato via i gestori
con la scheda «App»): il cassetto non vedeva un'app appena creata e la mini-app
aperta non si rileggeva. Il banco generale sui frame senza ascoltatore e'
``test_ws_events_have_listeners_contract.py``; qui si prova che l'ascolto fa
la cosa giusta.

In node, coi moduli veri (`shared/apps-source.js`, `shared/apps-actions.js`) e
i vicini finti; il WebSocket e' un ``EventTarget`` che il banco fa parlare.
La pagina app della casa ha il suo caso in ``test_home_track_client.py``.
"""

from __future__ import annotations

import shutil
import tempfile
import textwrap
from pathlib import Path

from support.js_harness import ASSETS, requires_node, run_module

pytestmark = requires_node

_NEIGHBORS = {
    # Ogni lettura delle Jenny App si conta: e' la domanda di quasi ogni caso.
    "api-client.js": """
export const api = {
  reads: 0,
  async getJennyApps() { this.reads += 1; return { apps: [{ slug: 'orto', name: 'Orto' }] }; },
  async getAndroidApps() { return { apps: [] }; },
  getSecret() { return 'ok'; },
};
""",
    "utils.js": """
export function escapeHtml(s) { return String(s); }
export function showToast() {}
export function showUndo() { return () => {}; }
""",
    "rpc-client.js": "export const rpc = { calls: [], async apps(m, p) { this.calls.push([m, p]); return { ok: true }; } };\n",
    "dialog.js": ("export async function confirmDialog() { return true; }\n"
                  "export async function promptDialog() { return null; }\n"),
    "i18n.js": "export const i18n = { t: (k) => k, locale: 'it' };\n",
    "ws-manager.js": "export const wsManager = new EventTarget();\n",
    "theme.js": """
export function currentTheme() { return { scheme: 'dark', accent: '#b2543f', onAccent: '#fff' }; }
export function themeTokens() { return ''; }
""",
}

_PRELUDE = """
import assert from 'node:assert/strict';
globalThis.window = { addEventListener() {} };
globalThis.document = { documentElement: { lang: 'it' } };
globalThis.MutationObserver = class { observe() {} };
const { AppsSource } = await import('./shared/apps-source.js');
const { AppsActions } = await import('./shared/apps-actions.js');
const { api } = await import('./shared/api-client.js');
const { wsManager } = await import('./shared/ws-manager.js');

/* Un frame come lo consegna `ws-manager` vero: `chat:message` col frame nel
   `detail`. */
function frame(msg) {
  wsManager.dispatchEvent(new CustomEvent('chat:message', { detail: msg }));
}
const tick = () => new Promise((r) => setTimeout(r, 0));

/* Una mini-app aperta sopra tutto, con la finestra che ricorda la posta. */
function open(actions, slug) {
  const mailbox = [];
  actions._openApp = { slug, iframe: { contentWindow: { postMessage: (m) => mailbox.push(m) } } };
  return mailbox;
}
"""


def _run(body: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "shared").mkdir()
        for name in ("apps-source.js", "apps-actions.js", "sheet.js", "dom.js"):
            shutil.copy(ASSETS / "shared" / name, root / "shared" / name)
        for name, text in _NEIGHBORS.items():
            (root / "shared" / name).write_text(text, encoding="utf-8")
        entry = root / "prova.mjs"
        entry.write_text(_PRELUDE + textwrap.dedent(body), encoding="utf-8")
        run_module(entry)


def test_a_list_already_read_is_read_again() -> None:
    _run(
        """
        const source = new AppsSource();
        await source.loadJennyApps();
        assert.equal(api.reads, 1);
        let notices = 0;
        source.addChangeListener(() => { notices += 1; });
        frame({ event: 'apps_list_changed' });
        // La rilettura non torna «in caricamento»: il cassetto aperto non
        // deve riaccendere lo scheletro per una risposta che arriva subito.
        assert.equal(source.isLoadingLists(), true, 'le Android non sono lette: resta vero');
        assert.equal(source._jennyLoaded, true);
        await tick();
        assert.equal(api.reads, 2);
        assert.equal(notices, 1, 'chi guarda il cassetto deve saperlo');
        """
    )


def test_a_list_nobody_asked_for_is_not_read() -> None:
    """Nessuno l'ha chiesta: non c'e' niente da tenere aggiornato, e la prima
    lettura avverra' quando servira'."""
    _run(
        """
        new AppsSource();
        frame({ event: 'apps_list_changed' });
        await tick();
        assert.equal(api.reads, 0);
        """
    )


def test_a_reopened_socket_reads_the_list_again() -> None:
    """Un ``apps_list_changed`` perso a socket giu' non torna: la riapertura
    rilegge. Il 19/10/2026 sul Titan un'app ripubblicata con lo schermo restava
    «senza schermo» per il telefono, e il tocco nel cassetto apriva il suo
    foglio, fino al riavvio."""
    _run(
        """
        let screen = false;
        api.getJennyApps = async () => {
          api.reads += 1;
          return { apps: [{ slug: 'spesa', name: 'Spesa', has_screen: screen }] };
        };
        const source = new AppsSource();
        await source.loadJennyApps();
        // A socket giu' l'app prende lo schermo, e il frame non arriva.
        screen = true;
        wsManager.dispatchEvent(new CustomEvent('chat:open'));
        await tick();
        assert.equal(api.reads, 2, 'la riapertura non ha riletto l\\u2019elenco');
        assert.equal(source.jennyApps[0].has_screen, true);
        """
    )


def test_a_reopened_socket_does_not_read_a_list_nobody_asked_for() -> None:
    _run(
        """
        new AppsSource();
        wsManager.dispatchEvent(new CustomEvent('chat:open'));
        await tick();
        assert.equal(api.reads, 0);
        """
    )


def test_the_open_app_hears_that_its_data_changed() -> None:
    _run(
        """
        const source = new AppsSource();
        const actions = new AppsActions(source, { sendChatPrompt() {} });
        const mailbox = open(actions, 'orto');
        frame({ event: 'app_data_changed', slug: 'orto' });
        assert.deepEqual(mailbox, [{ type: 'jenny:data-changed', slug: 'orto' }]);
        """
    )


def test_another_app_data_change_is_not_forwarded() -> None:
    _run(
        """
        const source = new AppsSource();
        const actions = new AppsActions(source, { sendChatPrompt() {} });
        const mailbox = open(actions, 'orto');
        frame({ event: 'app_data_changed', slug: 'lampo' });
        frame({ event: 'app_data_changed' });
        assert.deepEqual(mailbox, []);
        // E senza app aperta non si rompe niente.
        actions._openApp = null;
        frame({ event: 'app_data_changed', slug: 'orto' });
        """
    )


def test_a_listener_that_throws_does_not_silence_the_others() -> None:
    _run(
        """
        const source = new AppsSource();
        const seen = [];
        const error = console.error;
        console.error = () => {};
        source.onAppDataChanged(() => { throw new Error('boom'); });
        source.onAppDataChanged((slug) => seen.push(slug));
        frame({ event: 'app_data_changed', slug: 'orto' });
        console.error = error;
        assert.deepEqual(seen, ['orto']);
        """
    )


def test_unrelated_frames_do_nothing() -> None:
    _run(
        """
        const source = new AppsSource();
        await source.loadJennyApps();
        const seen = [];
        source.onAppDataChanged((slug) => seen.push(slug));
        for (const event of ['delta', 'turn_end', 'message', 'runtime_model_updated']) {
          frame({ event, slug: 'orto' });
        }
        await tick();
        assert.equal(api.reads, 1);
        assert.deepEqual(seen, []);
        """
    )


def test_an_older_answer_does_not_overwrite_a_newer_one() -> None:
    """Da quando anche il gateway fa rileggere l'elenco (``apps_list_changed``),
    due letture possono accavallarsi: vince l'ultima partita, non l'ultima
    arrivata. Stessa guardia che ``loadAndroidApps`` ha già (``_seqAndroid``)."""
    _run(
        """
        const source = new AppsSource();
        const expected = [];
        api.getJennyApps = () => new Promise((r) => expected.push(r));
        const before = source.loadJennyApps();
        const second = source.loadJennyApps();
        expected[1]({ apps: [{ slug: 'nuova', name: 'Nuova' }] });
        await second;
        expected[0]({ apps: [{ slug: 'vecchia', name: 'Vecchia' }] });
        await before;
        assert.deepEqual(source.jennyApps.map((a) => a.slug), ['nuova']);
        """
    )


def test_a_failed_refresh_keeps_the_list_that_was_fine() -> None:
    """Una rilettura fallita (un attimo di gateway occupato) non svuota un elenco
    che era buono, e non accende l'errore nel cassetto."""
    _run(
        """
        const source = new AppsSource();
        await source.loadJennyApps();
        api.getJennyApps = async () => { throw new Error('giù'); };
        frame({ event: 'apps_list_changed' });
        await tick();
        assert.deepEqual(source.jennyApps.map((a) => a.slug), ['orto']);
        assert.equal(source.jennyListFailed(), false);
        """
    )


def test_a_first_reading_that_fails_still_says_so() -> None:
    """Senza un elenco buono da tenere, il guasto resta un guasto."""
    _run(
        """
        const source = new AppsSource();
        api.getJennyApps = async () => { throw new Error('giù'); };
        await source.loadJennyApps();
        assert.deepEqual(source.jennyApps, []);
        assert.equal(source.jennyListFailed(), true);
        api.getJennyApps = async () => ({ apps: [{ slug: 'orto' }] });
        await source.loadJennyApps();
        assert.equal(source.jennyListFailed(), false, 'una lettura buona spegne il guasto');
        """
    )


def test_an_app_of_a_notebook_is_not_in_the_drawer() -> None:
    """Si apre solo dalla bacheca del suo quaderno: nel cassetto sarebbe un libro
    senza maestra. Resta nell'elenco, da dove la bacheca la apre."""
    _run(
        """
        const source = new AppsSource();
        source.jennyApps = [{ slug: 'spesa', name: 'Spesa' },
                            { slug: 'lessico', name: 'Lessico', per_notebook: true }];
        assert.deepEqual(source.launcherEntries().map((r) => r.id), ['spesa']);
        assert.equal(source.jennyApps.length, 2);
        """
    )
