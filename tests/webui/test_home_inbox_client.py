"""«piante ha scritto»: i quaderni con risposte non lette, nella casa vera.

Un promemoria di quaderno risponde nella chat del quaderno; la casa ne tiene un
segno finché quella chat non arriva a schermo: la pastiglia sopra il campo, il
pallino su «Quaderni», il bollino sulla copertina. Qui si fissa quando
compaiono, dove porta il tocco, e che la chat a schermo — per qualunque strada
ci si arrivi — le segna lette (``inbox.seen``), con la riga «Nuovo» solo quando
ci si entra.
"""

from __future__ import annotations

import json
from pathlib import Path

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_SESSION_JS = (Path(__file__).resolve().parents[2]
               / "jenny/templates/ui/assets/shared/session-manager.js")

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, frame, sent, rpcAnswers, routes, threads, locales } from './boot.mjs';
const I = locales.en.home.inbox;
routes['/api/projects'] = { projects: [
  { name: 'orto', modified: 1, pages: 3 }, { name: 'casa', modified: 2, pages: 1 },
  { name: 'tedesco', modified: 3, pages: 2 },
], unopenable: [] };
threads['project:orto'] = { messages: [
  { role: 'user', text: 'ogni quanto annaffio?', at: 1000 },
  { role: 'assistant', text: 'due volte a settimana', turnId: 'a', at: 2000 },
  { role: 'assistant', text: 'il basilico ha sete', turnId: 'b', at: 9000 },
] };
const entry = (name, over = {}) => ({ name, count: 1, first_at: 9000, last_at: 9000,
  preview: 'il basilico ha sete', label: 'Controllo del lunedì', ...over });
let inbox = [entry('orto')];
rpcAnswers['inbox.list'] = () => ({ ok: true, inbox });
rpcAnswers['inbox.seen'] = (p) => {
  const before = inbox.length;
  inbox = inbox.filter((e) => e.name !== p.name);
  return { ok: true, removed: inbox.length < before };
};
const pill = () => document.getElementById('home-inbox');
const seen = () => sent.filter((x) => x.type === 'rpc' && x.method === 'inbox.seen')
  .map((x) => x.params.name);
const lists = () => sent.filter((x) => x.type === 'rpc' && x.method === 'inbox.list').length;
const stripAlert = () => document.querySelector('.home-strip-entry[data-id="notebooks"] .home-strip-alert');
const text = (node) => node.textContent.replace(/\\s+/g, ' ').trim();
"""


def test_one_notebook_shows_the_pill_and_the_dot_and_the_tap_opens_it() -> None:
    run_home(_HEAD + """
const app = await boot();
await until(() => pill() && !pill().hidden, { msg: 'la pastiglia compare all\\'apertura' });
assert.match(text(pill()), new RegExp('orto ' + I.wrote));
assert.ok(stripAlert(), 'il pallino su «Quaderni»');
assert.deepEqual(seen(), [], 'aprire la casa non segna niente');
pill().click();
await until(() => app.currentKey() === 'project:orto' && seen().includes('orto'),
  { msg: 'il tocco porta nella chat del quaderno, e la segna letta' });
assert.equal(app.chatOnScreenKey(), 'project:orto', 'la chat, non la bacheca');
await until(() => pill().hidden && !stripAlert());
const line = document.querySelector('#home-thread > .home-new');
assert.ok(line, 'la riga «Nuovo»');
assert.equal(line.textContent, I.divider);
assert.match(text(line.nextElementSibling), /il basilico ha sete/, 'sopra l\\'ultima risposta, la nuova');
""")


def test_from_a_busy_personal_chat_the_line_lands_in_the_notebook_thread() -> None:
    # Il «letto» arriva con la conversazione già del quaderno ma il filo a
    # schermo ancora della personale: la riga messa lì restava in cima al filo
    # del quaderno, sopra i suoi messaggi vecchi, e la risposta nuova senza segno.
    run_home(_HEAD + """
threads['websocket:default'] = { messages: [
  { role: 'user', text: 'p1', at: 100 }, { role: 'assistant', text: 'r1', turnId: 'p1', at: 110 },
  { role: 'user', text: 'p2', at: 200 }, { role: 'assistant', text: 'r2', turnId: 'p2', at: 210 },
  { role: 'user', text: 'p3', at: 300 }, { role: 'assistant', text: 'r3', turnId: 'p3', at: 310 },
] };
inbox = [];
const app = await boot();
await until(() => document.querySelectorAll('#home-thread > .home-msg-jenny').length === 3,
  { msg: 'la personale a schermo, con le sue risposte' });
/* L'ordine del tocco vero sull'emulatore: il «letto» del quaderno (`onSeen`)
   arriva col cambio di conversazione, prima che parta la lettura del filo.
   In jsdom il «letto» arriva dopo, e il difetto non si vedrebbe. */
const { sessionManager } = await import(__SESSION__);
sessionManager.addEventListener('chat:switch', () => {
  if (sessionManager.currentKey !== 'project:orto') return;
  app._newMark = { key: 'project:orto', count: 1 };
  app._markNew();
});
app.openChat('project:orto');
await until(() => app.chatOnScreenKey() === 'project:orto'
  && /il basilico ha sete/.test(text(document.getElementById('home-thread'))));
await tick(50);
const lines = document.querySelectorAll('#home-thread > .home-new');
assert.equal(lines.length, 1, 'una riga sola');
assert.match(text(lines[0].nextElementSibling), /il basilico ha sete/,
  'sopra la risposta nuova, non in cima al filo');
assert.doesNotMatch(text(document.getElementById('home-thread')), /\\br[123]\\b/,
  'nessun messaggio della personale nel filo del quaderno');
""".replace("__SESSION__", json.dumps(_SESSION_JS.as_uri())))


def test_a_reread_of_the_same_notebook_keeps_the_line_in_place() -> None:
    run_home(_HEAD + """
const app = await boot();
await until(() => !pill().hidden);
pill().click();
await until(() => app.chatOnScreenKey() === 'project:orto' && document.querySelector('#home-thread > .home-new'));
await tick(30);
await app.chat.reload();
const lines = document.querySelectorAll('#home-thread > .home-new');
assert.equal(lines.length, 1);
assert.match(text(lines[0].nextElementSibling), /il basilico ha sete/,
  'una rilettura non la manda in cima');
""")


def test_several_notebooks_open_the_sheet_and_a_row_opens_its_notebook() -> None:
    run_home(_HEAD + """
inbox = [entry('orto', { count: 2, last_at: 9000 }), entry('tedesco', { last_at: 8000,
  preview: 'der Schlüssel', label: '' }), entry('casa', { last_at: 7000, preview: '' })];
const app = await boot();
await until(() => pill() && !pill().hidden);
assert.match(text(pill()), /orto, tedesco,? and casa/);
assert.equal(pill().querySelector('.home-inbox-count').textContent, '4');
pill().click();
const sheet = document.getElementById('home-inbox-sheet');
await until(() => sheet.open, { msg: 'con più quaderni il tocco apre il foglio' });
const rows = [...sheet.querySelectorAll('.home-inbox-row')];
assert.deepEqual(rows.map((r) => r.dataset.name), ['orto', 'tedesco', 'casa']);
assert.match(text(rows[0]), /il basilico ha sete/);
assert.match(text(rows[0]), /Controllo del lunedì/);
assert.match(text(rows[0]), new RegExp(I.newCount.replace('{n}', '2')));
assert.match(text(rows[2]), new RegExp(I.noText), 'un allegato senza testo lo dice');
rows[0].click();
await until(() => app.currentKey() === 'project:orto' && seen().includes('orto'));
assert.ok(!sheet.open, 'il foglio si chiude');
""")


def test_the_frame_rereads_and_a_reply_while_you_look_is_read_without_a_line() -> None:
    run_home(_HEAD + """
inbox = [];
const app = await boot();
await tick(30);
assert.ok(pill().hidden, 'niente da leggere: niente pastiglia');
assert.equal(stripAlert(), null);
/* Si entra nel quaderno dalla notifica: niente da leggere, niente riga. */
app.openChat('project:orto');
await until(() => app.chatOnScreenKey() === 'project:orto');
assert.equal(document.querySelector('#home-thread > .home-new'), null);
/* Una risposta arriva mentre la guardi. */
const before = lists();
inbox = [entry('orto')];
frame({ event: 'notebook_inbox_changed', notebook: 'orto' });
await until(() => seen().includes('orto'), { msg: 'il frame rilegge, e la chat a schermo la segna' });
assert.ok(lists() > before);
assert.equal(document.querySelector('#home-thread > .home-new'), null,
  'nessuna riga sopra un messaggio che hai sotto gli occhi');
assert.ok(pill().hidden);
""")


def test_the_notification_path_marks_it_read_too() -> None:
    run_home(_HEAD + """
const app = await boot();
await until(() => !pill().hidden);
app.openChat('project:orto');
await until(() => seen().includes('orto') && pill().hidden,
  { msg: 'entrare dalla notifica spegne pastiglia e pallino' });
assert.equal(stripAlert(), null);
""")


def test_the_cover_carries_a_badge_with_a_label() -> None:
    run_home(_HEAD + """
inbox = [entry('casa', { count: 3 })];
const app = await boot();
await until(() => !pill().hidden);
app.homePages.goToId('notebooks');
const cover = () => document.querySelector('.home-who-cover[data-name="casa"]');
await until(() => cover()?.querySelector('.home-inbox-badge'), { msg: 'il bollino sulla copertina' });
assert.equal(cover().querySelector('.home-inbox-badge').textContent, '3');
assert.match(cover().getAttribute('aria-label'), new RegExp(I.badge.replace('{n}', '3')));
assert.equal(document.querySelector('.home-who-cover[data-name="orto"] .home-inbox-badge'), null);
assert.equal(stripAlert(), null, 'sulla pagina Quaderni il suo pallino non serve');
""")


def test_a_failed_list_leaves_the_signs_as_they_were() -> None:
    run_home(_HEAD + """
const app = await boot();
await until(() => !pill().hidden);
rpcAnswers['inbox.list'] = () => { throw new Error('down'); };
frame({ event: 'notebook_inbox_changed' });
await tick(50);
assert.ok(!pill().hidden, 'un gateway che non risponde non spegne i segni');
""")


# jsdom non impagina: il filo ha misure finte, coerenti con lo scroll. La riga
# «Nuovo» sta a *line* px dall'inizio del filo, alto 3000, in uno schermo di 600.
_GEOMETRY = """
const geometry = (line) => {
  const el = document.getElementById('home-thread');
  let top = 0;
  Object.defineProperty(el, 'clientHeight', { configurable: true, get: () => 600 });
  Object.defineProperty(el, 'scrollHeight', { configurable: true, get: () => 3000 });
  Object.defineProperty(el, 'scrollTop', { configurable: true, get: () => top,
    set: (v) => { top = Math.max(0, Math.min(v, 2400)); } });
  const rect = Element.prototype.getBoundingClientRect;
  Element.prototype.getBoundingClientRect = function () {
    if (this === el) return { top: 100, bottom: 700, left: 0, right: 400, height: 600, width: 400 };
    if (this.classList?.contains('home-new')) {
      const t = 100 + line - top;
      return { top: t, bottom: t + 20, left: 0, right: 400, height: 20, width: 400 };
    }
    return rect.call(this);
  };
  return el;
};
"""


def test_new_answers_taller_than_the_screen_open_on_the_line() -> None:
    run_home(_HEAD + _GEOMETRY + """
const app = await boot();
await until(() => !pill().hidden);
const el = geometry(2000);   // sotto la riga 1000 px: non stanno in 600
pill().click();
await until(() => app.chatOnScreenKey() === 'project:orto' && document.querySelector('#home-thread > .home-new'));
await tick(50);
assert.equal(el.scrollTop, 2000 - 24, 'la riga in cima, con un accenno di quel che c\\'era');
assert.equal(app.chat.following, false, 'stai leggendo piu\\' su: il nuovo non ti trascina in fondo');
""")


def test_new_answers_that_fit_open_at_the_bottom_as_always() -> None:
    run_home(_HEAD + _GEOMETRY + """
const app = await boot();
await until(() => !pill().hidden);
const el = geometry(2600);   // sotto la riga 400 px: stanno nello schermo
pill().click();
await until(() => app.chatOnScreenKey() === 'project:orto' && document.querySelector('#home-thread > .home-new'));
await tick(50);
assert.equal(el.scrollTop, 2400, 'in fondo: da li\\' la riga si vede gia\\'');
assert.equal(app.chat.following, true);
""")
