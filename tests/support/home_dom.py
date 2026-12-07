"""La casa intera in jsdom: l'``index.html`` vero, i moduli veri, rete e socket finti.

Gli altri banchi della casa ritagliano un metodo e lo mettono in una classe
finta: bastano quando la domanda riguarda un metodo. Non bastano quando il
difetto sta **fra** i pezzi — una lettura del filo che arriva dopo i frame
vivi, due riletture che si incrociano, un dialogo condiviso che resta aperto
sopra un'altra pagina — perche' la classe finta e' proprio il posto in cui
quel legame si riscrive a mano. Qui ``home-app.js`` si importa com'e', e
costruisce la casa sul markup vero.

Finti restano i confini: ``fetch`` (una tabella di rotte, piu' un gancio per
fallire o rallentare una rotta), il ``WebSocket`` (ricorda cosa gli si manda,
e ``frame()`` gli fa arrivare un frame), e ``showModal``/``show`` dove jsdom non li ha.
Gli script che la casa carica su richiesta (``ensureVendor``) arrivano dalla
cartella della UI, come dall'APK.

jsdom **non** e' una dipendenza del repo: senza, questi test si saltano con
:data:`requires_jsdom`. Si trova con ``NODE_PATH`` (``require`` lo rispetta,
``import`` no: per questo il banco lo carica con ``createRequire``).
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from support.js_harness import NODE, ROOT

UI = ROOT / "jenny" / "templates" / "ui"


def _has_jsdom() -> bool:
    if NODE is None:
        return False
    proc = subprocess.run(
        [NODE, "-e", "require.resolve('jsdom')"],
        capture_output=True,
        text=True,
        env=os.environ.copy(),
    )
    return proc.returncode == 0


requires_jsdom = pytest.mark.skipif(not _has_jsdom(), reason="jsdom non disponibile")


_BOOT = r"""
import { createRequire } from 'node:module';
import fs from 'node:fs';
const require = createRequire(import.meta.url);
const { JSDOM } = require('jsdom');

const UI = __UI__;
const html = fs.readFileSync(UI + '/index.html', 'utf8').replace(/<script[^>]*><\/script>/g, '');
export const dom = new JSDOM(html, {
  url: 'http://127.0.0.1:18790/html-mobile/index.html#bs=secret',
  pretendToBeVisual: true,
});
const w = dom.window;
globalThis.window = w;
for (const k of Object.getOwnPropertyNames(w)) {
  if (k in globalThis) continue;
  try { globalThis[k] = w[k]; } catch {}
}
for (const k of ['document', 'navigator', 'location', 'history', 'localStorage',
  'sessionStorage', 'getComputedStyle', 'requestAnimationFrame', 'cancelAnimationFrame',
  'CustomEvent', 'Event', 'EventTarget', 'HTMLElement', 'MouseEvent', 'KeyboardEvent']) {
  try { Object.defineProperty(globalThis, k, { value: w[k], configurable: true, writable: true }); } catch {}
}
globalThis.CSS = w.CSS || { escape: (s) => String(s) };
if (!w.HTMLDialogElement.prototype.showModal) {
  w.HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  // Le domande si aprono con `show()`, sotto Jenny (`openQuestion` in dialog.js).
  w.HTMLDialogElement.prototype.show = function () { this.setAttribute('open', ''); };
  w.HTMLDialogElement.prototype.close = function () {
    if (!this.hasAttribute('open')) return;
    this.removeAttribute('open');
    this.dispatchEvent(new w.Event('close'));
  };
}
w.matchMedia = w.matchMedia || (() => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
globalThis.matchMedia = w.matchMedia;

/* Uno `<script src>` messo nella testa (`ensureVendor`) si carica dalla
   cartella della UI: jsdom senza risorse non lo caricherebbe mai, e non
   direbbe nemmeno di aver fallito. Un UMD si appoggia su `globalThis`, che qui
   e' la finestra; un file che non c'e' e' un `onerror`, come nella WebView. */
const appendToHead = w.document.head.appendChild.bind(w.document.head);
w.document.head.appendChild = (el) => {
  const src = el.tagName === 'SCRIPT' ? el.getAttribute('src') || '' : '';
  const node = appendToHead(el);
  if (src.startsWith('/html-mobile/')) {
    setTimeout(() => {
      let code;
      try {
        code = fs.readFileSync(UI + src.slice('/html-mobile'.length), 'utf8');
      } catch {
        el.onerror?.();
        return;
      }
      new Function('window', 'self', 'globalThis', code)(w, w, w);
      el.onload?.();
    }, 0);
  }
  return node;
};

export const locales = {
  it: JSON.parse(fs.readFileSync(UI + '/assets/i18n/it.json', 'utf8')),
  en: JSON.parse(fs.readFileSync(UI + '/assets/i18n/en.json', 'utf8')),
};

/* Le rotte: il corpo che torna, per percorso. Chi vuole fallire o rallentare
   una rotta mette un gancio in `hooks.fetch`, che vede la richiesta prima
   della tabella e puo' rispondere lui (tornando qualcosa) o lasciarla passare
   (tornando `undefined`). */
export const calls = [];
export const routes = {
  '/assets/i18n/it.json': locales.it,
  '/assets/i18n/en.json': locales.en,
  '/webui/bootstrap': { ok: true },
  '/api/home/pages': { pages: [], order: ['app', 'chat', 'notebooks', 'settings'],
    fixed: ['app', 'chat', 'notebooks', 'settings'], max: 8 },
  '/api/settings': { agent: { bot_name: 'Jenny', model: 'm1' }, providers: [],
    default_provider: null, version: {}, backup: {} },
  '/api/projects': { projects: [{ name: 'orto', modified: 1, pages: 3 }], unopenable: [] },
};
/* La storia di una conversazione, per chiave. */
export const threads = {};
export const hooks = { fetch: null };
export const ok = (body) => ({
  ok: true, status: 200,
  json: async () => JSON.parse(JSON.stringify(body)),
  text: async () => JSON.stringify(body),
});
export const failed = (status = 503) => ({
  ok: false, status, json: async () => ({}), text: async () => '',
});
globalThis.fetch = async (url, init) => {
  const u = new URL(url, 'http://127.0.0.1:18790');
  calls.push(u.pathname + u.search);
  if (hooks.fetch) {
    const answer = await hooks.fetch(u, init);
    if (answer !== undefined) return answer;
  }
  if (u.pathname.endsWith('/webui-thread')) {
    const key = decodeURIComponent(u.pathname.split('/')[3]);
    return ok(threads[key] || { messages: [] });
  }
  const body = routes[u.pathname];
  return body === undefined ? failed(404) : ok(body);
};

/* Il socket: ricorda cosa gli si manda, e si apre al giro dopo. Un comando
   (`rpc`) il cui metodo sta in `rpcAnswers` riceve la risposta al giro dopo,
   col risultato che la funzione calcola dai parametri. Una funzione che torna
   `rpcFailed(...)` fa rispondere un rifiuto (`ok: false`), come un comando
   che il gateway non ha potuto eseguire.

   Un metodo che non sta in `rpcAnswers` riceve subito un rifiuto
   (`unknown_method`), come da un gateway che non lo conosce. Prima restava
   senza risposta, e la richiesta aspettava il suo timeout di venti secondi:
   e' successo due volte (`apps.trash`, `plan.changes`) prima che qualcuno se ne
   accorgesse. Chi vuole davvero un gateway muto su un metodo lo mette in
   `rpcSilent`. */
export const sent = [];
export const rpcSilent = new Set();
export const rpcAnswers = {
  /* La pagina App chiede il cestino ogni volta che si accende: un gateway vero
     risponde sempre, e senza risposta la richiesta aspetterebbe il suo
     timeout tenendo vivo node per venti secondi a test. */
  'apps.trash': () => ({ ok: true, trash: [] }),
  /* Le bozze da approvare si rileggono a ogni apertura del socket: stessa
     ragione, una casa senza bozze. */
  'staged.list': () => ({ ok: true, staged: [] }),
  /* I quaderni che hanno scritto, idem: nessuno. */
  'inbox.list': () => ({ ok: true, inbox: [] }),
  'inbox.seen': () => ({ ok: true, removed: true }),
  /* I piani a lista, idem: si rileggono a ogni apertura (il lucchetto e il
     bollino dei quaderni) e a ogni cambio di conversazione. Una casa senza piani. */
  'plan.list': () => ({ ok: true, plans: [] }),
  'plan.get': () => ({ ok: true, plan: null }),
  /* Il percorso del quaderno: la bacheca lo chiede ogni volta che si apre. Un
     quaderno che nessuna app conduce. */
  'path.get': (p) => ({ ok: true, notebook: p.notebook, path: null }),
  /* I luoghi del quaderno: la bacheca li chiede ogni volta che si apre. Nessuna
     app che aspetta l'utente in un posto. */
  'places.list': () => ({ ok: true, places: [] }),
  /* I conti di un piano finito o fermato: la scheda li chiede appena lo vede
     chiuso. Senza risposta erano venti secondi in piu' per ogni prova che ne
     chiude uno. Un piano che non ha cambiato niente. */
  'plan.changes': () => ({ ok: true, added: [], changed: [], removed: [], groups: {} }),
};
const RPC_FAILED = Symbol('rpcFailed');
export const rpcFailed = (code = 'unavailable', message = 'failed') => ({ [RPC_FAILED]: { code, message } });
/* Le risposte del socket gia' partite e non ancora consegnate: le conta
   `send`, le aspetta `tick`. */
let inFlight = 0;
export class FakeWS {
  constructor(u) {
    this.url = u;
    this.readyState = 0;
    FakeWS.last = this;
    setTimeout(() => { this.readyState = 1; this.onopen?.(); }, 0);
  }
  send(d) {
    const msg = JSON.parse(d);
    sent.push(msg);
    if (msg.type !== 'rpc' || rpcSilent.has(msg.method)) return;
    const answer = rpcAnswers[msg.method]
      || (() => rpcFailed('unknown_method', `${msg.method} non ha risposta nel banco`));
    const out = answer(msg.params || {});
    const reply = out && out[RPC_FAILED]
      ? { event: 'rpc_result', id: msg.id, ok: false, error: out[RPC_FAILED] }
      : { event: 'rpc_result', id: msg.id, ok: true, result: out };
    inFlight += 1;
    setTimeout(() => {
      inFlight -= 1;
      this.onmessage?.({ data: JSON.stringify(reply) });
    }, 0);
  }
  close() {}
}
FakeWS.OPEN = 1;
FakeWS.CONNECTING = 0;
globalThis.WebSocket = FakeWS;
w.WebSocket = FakeWS;
export const frame = (m) => FakeWS.last.onmessage({ data: JSON.stringify(m) });

export const unhandled = [];
process.on('unhandledRejection', (e) => unhandled.push(String((e && e.message) || e)));

/* I timer che la prova stessa ha messo e che non sono ancora partiti. A fine
   prova node esce subito (v. `_POSTLUDE`), senza aspettare i timer della
   pagina: un `setTimeout` scritto nella prova senza `await`, con gli assert
   dentro, verrebbe tagliato e la prova passerebbe senza averli eseguiti. Qui
   lo si vede: conta solo chi chiama `setTimeout` direttamente da `case.mjs`. */
export const caseTimers = new Map();
const realSetTimeout = globalThis.setTimeout;
const realClearTimeout = globalThis.clearTimeout;
globalThis.setTimeout = function (fn, ms, ...args) {
  const caller = (new Error().stack || '').split('\n')[2] || '';
  if (!caller.includes('/case.mjs:')) return realSetTimeout(fn, ms, ...args);
  const id = realSetTimeout((...a) => { caseTimers.delete(id); fn(...a); }, ms, ...args);
  caseTimers.set(id, caller.trim());
  return id;
};
globalThis.clearTimeout = function (id) {
  caseTimers.delete(id);
  return realClearTimeout(id);
};

/* Aspetta `ms`, e poi le risposte del socket finto che a quel punto sono
   ancora in viaggio. Solo il tempo non bastava: dopo un tocco i giri sono
   spesso due (la risposta al comando, poi quella alla rilettura che la prima
   fa partire), e se node resta fermo piu' di `ms` — una CI carica — al
   risveglio scadono insieme la prima risposta e questo timer, mentre la seconda
   risposta nasce in quel momento e arriva dopo. La prova guardava la pagina a
   meta': cinque rossi in un mese su `test_home_plan_client.py`, ogni volta su
   una prova diversa (v. `test_home_dom_harness.py`). Il tetto e' in giri e non
   in tempo, perche' un fermo di node non consumi anche questo; serve a chi
   finge i timer, dove una risposta resta in viaggio finche' la prova non
   sposta l'orologio. Chi aspetta un effetto che non passa dal socket usa
   `until`. */
const QUIET_ROUNDS = 25;
export const tick = async (ms = 0) => {
  await new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < QUIET_ROUNDS && inFlight > 0; i += 1) {
    await new Promise((r) => realSetTimeout(r, 0));
  }
};

/* Aspetta che `pred()` sia vero, ricontrollando a ogni macrotask; oltre
   `timeout` ms fallisce, sempre (come `support.aio.wait_until`). Da usare al
   posto di `await tick(n)` quando dopo viene un assert su un effetto: sotto
   carico (`-n auto`) i 10 ms di un tick passano prima che la pagina abbia
   finito, e la prova diventa rossa a caso. Un `pred` che lancia conta come
   «non ancora»: alla scadenza si rilancia il suo ultimo errore, cosi' dentro
   ci puo' stare un `assert` col suo messaggio. Orologio e timer sono quelli
   veri, presi qui: alcune prove li fingono. */
const realNow = performance.now.bind(performance);
export async function until(pred, { timeout = 5000, msg } = {}) {
  const deadline = realNow() + timeout;
  for (;;) {
    let last;
    try {
      const v = await pred();
      if (v) return v;
    } catch (e) {
      last = e;
    }
    if (realNow() >= deadline) {
      if (last) throw last;
      throw new Error(msg || `until: condizione non raggiunta in ${timeout} ms: ${pred}`);
    }
    await new Promise((r) => realSetTimeout(r, 0));
  }
}
export const $ = (id) => document.getElementById(id);
/* I testi degli avvisi a schermo (`showToast`). */
export const toasts = () => [...document.querySelectorAll('.mobile-toast')].map((t) => t.textContent);

/* Il filo com'e' a schermo, dall'alto: chi parla e cosa dice. */
export function thread() {
  return [...$('home-thread').children]
    .filter((n) => n.classList.contains('home-msg') || n.classList.contains('home-note'))
    .map((n) => {
      if (n.classList.contains('home-note')) return 'note: ' + n.textContent.trim();
      const who = n.classList.contains('home-msg-user') ? 'you' : 'jenny';
      const text = [...n.querySelectorAll('.home-block')].map((b) => b.textContent.trim()).join(' ');
      return `${who}: ${text}`;
    });
}

export async function boot() {
  await import(UI + '/assets/home-app.js');
  /* La casa si apre col socket aperto: prima, `_send` rifiuta il messaggio e
     lo lascia nel campo (`sendToChat` torna falso). Sotto carico i 50 ms
     sotto non bastavano, e una prova che mandava subito non mandava niente. */
  await until(() => FakeWS.last?.readyState === FakeWS.OPEN,
    { msg: 'boot: il socket della casa non si e’ aperto' });
  await tick(50);
  return w.mobileApp;
}
"""


# In coda a ogni prova: node esce appena l'ultimo assert e' passato. Senza,
# restava vivo circa un secondo ad aspettare i timer della pagina (animazioni,
# riletture), e su ~350 prove erano minuti. Prima di uscire guarda due cose che
# l'attesa lasciava passare in silenzio: un rifiuto di promessa non gestito e un
# timer della prova non ancora partito. Lo stdout si chiude prima di `exit`: su
# macOS una pipe e' asincrona, e un `process.exit` secco ne tronca la coda.
_POSTLUDE = r"""
;{
  const { unhandled: __unhandled, caseTimers: __timers } = await import('./boot.mjs');
  await new Promise((r) => setImmediate(r));
  const __problems = [];
  if (__unhandled.length) {
    __problems.push('rifiuti non gestiti:\n  ' + __unhandled.join('\n  '));
  }
  if (__timers.size) {
    __problems.push('timer della prova mai partiti (manca un await?):\n  '
      + [...__timers.values()].join('\n  '));
  }
  const __code = __problems.length ? 1 : 0;
  process.stderr.write(__problems.join('\n') + (__code ? '\n' : ''), () =>
    process.stdout.write('', () => process.exit(__code)));
}
"""


def run_home(script: str, *, timeout: float = 20) -> str:
    """Esegue *script* (un modulo ES che importa da ``./boot.mjs``) e ne
    ritorna lo stdout. ``assert`` di node che fallisce fa fallire il test, e
    cosi' un rifiuto di promessa non gestito o un timer della prova rimasto in
    sospeso (v. ``_POSTLUDE``).

    *timeout* e' un tetto, non una stima: la prova piu' lenta oggi dura meno di
    quattro secondi. Era 60, e una richiesta senza risposta che aspettava i suoi
    venti secondi ci stava dentro senza che nessuno se ne accorgesse."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "boot.mjs").write_text(
            _BOOT.replace("__UI__", json.dumps(str(UI))), encoding="utf-8"
        )
        entry = root / "case.mjs"
        entry.write_text(script + _POSTLUDE, encoding="utf-8")
        proc = subprocess.run(
            [str(NODE), str(entry)],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=os.environ.copy(),
        )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return proc.stdout
