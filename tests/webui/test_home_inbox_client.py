"""«piante ha scritto»: i quaderni con risposte non lette, nella casa vera.

Un promemoria di quaderno risponde nella chat del quaderno; la casa ne tiene un
segno finché quella chat non arriva a schermo: la pastiglia sopra il campo, il
pallino su «Quaderni», il bollino sulla copertina. Qui si fissa quando
compaiono, dove porta il tocco, e che la chat a schermo — per qualunque strada
ci si arrivi — le segna lette (``inbox.seen``), con la riga «Nuovo» solo quando
ci si entra.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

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
