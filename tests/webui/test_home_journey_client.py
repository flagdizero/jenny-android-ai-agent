"""Il percorso di un quaderno nella casa vera: la riga, il foglio, i segni.

Un'app che conduce un quaderno dice le sue tappe e dov'è (``path``); la casa
(``home-journey.js``) legge ``path.get`` (``jenny/apps/path_view.py``) e lo
disegna da leggere: la riga sulla bacheca e in chat, il foglio coi componenti
dell'app (un tocco apre l'app su quella pagina), i segni dei passaggi nel filo.
L'unico gesto è una tappa scelta a mano: ``path.go_to``, e decide l'app.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, frame, until, tick, sent, rpcAnswers, rpcFailed, threads, locales, $ } from './boot.mjs';
const J = locales.en.home.journey;
const fill = (s, params) => Object.entries(params)
  .reduce((acc, [k, v]) => acc.replaceAll(`{${k}}`, String(v)), s);
const text = (node) => node.textContent.replace(/\\s+/g, ' ').trim();
const phases = [
  { id: 'who', name: 'Who', state: 'done' },
  { id: 'plan', name: 'Plan', state: 'now' },
  { id: 'book', name: 'Bookings', state: 'next' },
  { id: 'far', name: 'Far', state: 'next', reachable: false },
];
const comp = (id, title) => ({ id, title, opens: id, size: 'M', state: 'ok', blocks: [] });
// Una vista come la torna `path.get` per un quaderno condotto.
const view = (over = {}) => ({ ok: true, notebook: 'orto',
  app: { slug: 'tour', name: 'Tour', icon: 'ti-map', hasScreen: true, broken: false, error: '' },
  path: { status: 'active', phases, now: { id: 'plan' } },
  copy: null, step: 'day 3 of 7', components: [comp('today', 'Today')],
  earlier: [comp('who', 'Who goes')], today: [], places: [], upcoming: [], passages: [], ...over });
let current = view();
rpcAnswers['path.get'] = () => current;
const rpcs = (m) => sent.filter((x) => x.type === 'rpc' && x.method === `path.${m}`);
const boardStrip = () => $('home-journey-strip-board');
const chatStrip = () => $('home-journey-strip-chat');
const sheet = () => $('home-board-sheet');
const body = () => $('home-board-sheet-body');
const app = await boot();
const opened = [];
app.journey.openApp = (slug, opts) => opened.push([slug, opts?.page]);
const open = async () => {
  await app.openNotebook('orto');
  await until(() => rpcs('get').length > 0);
  await app.journey.load('orto');
};
const openSheet = async () => { boardStrip().click(); await until(() => sheet().open && body().children.length); };
const phaseRow = (id) => body().querySelector(`[data-phase="${id}"]`);
"""


def test_without_a_conductor_both_rows_are_hidden() -> None:
    run_home(_HEAD + """
current = { ok: true, notebook: 'orto', path: null };
await open();
assert.equal(boardStrip().hidden, true);
assert.equal(chatStrip().hidden, true);
""")


def test_the_row_says_the_stage_of_now_among_the_dots_on_board_and_chat() -> None:
    run_home(_HEAD + """
await open();
for (const strip of [boardStrip(), chatStrip()]) {
  assert.equal(strip.hidden, false);
  assert.ok(strip.classList.contains('is-active'));
  assert.equal(text(strip.querySelector('.home-journey-now')), 'Plan');
  assert.equal(text(strip.querySelector('.home-journey-days')), 'day 3 of 7');
  assert.equal(strip.querySelectorAll('.home-journey-dot.is-done').length, 1);
  assert.equal(strip.querySelectorAll('.home-journey-dot:not(.is-done)').length, 2);
}
""")


def test_the_row_says_the_apps_step_or_else_which_copy() -> None:
    run_home(_HEAD + """
current = view({ copy: { n: 3, of: 7, name: 'Sofia' } });
await open();
assert.equal(text(boardStrip().querySelector('.home-journey-days')), 'day 3 of 7', 'non due volte');
current = view({ copy: { n: 3, of: 7, name: 'Sofia' }, step: '' });
await app.journey.load('orto');
assert.equal(text(boardStrip().querySelector('.home-journey-days')), fill(J.copyOf, { n: 3, of: 7 }));
""")


def test_a_broken_conductor_turns_the_row_yellow() -> None:
    run_home(_HEAD + """
current = view({ app: { slug: 'tour', name: 'Tour', broken: true, error: 'boom' } });
await open();
assert.ok(boardStrip().classList.contains('is-broken'));
assert.equal(text(boardStrip().querySelector('.home-journey-strip-text')),
  fill(J.strip.broken, { app: 'Tour' }));
await openSheet();
assert.ok(text(body()).includes('boom'));
assert.equal(body().querySelector('button.home-journey-phase'), null, 'niente tappe da toccare');
""")


def test_the_sheet_reads_and_a_component_opens_the_app_on_its_page() -> None:
    run_home(_HEAD + """
await open();
await openSheet();
const names = [...body().querySelectorAll('.home-journey-k')].map(text);
assert.ok(names.includes(J.nowTitle) && names.includes(J.phasesTitle) && names.includes(J.earlier));
assert.equal(body().querySelector('details.home-journey-earlier').open, false, 'Prima è piegato');
assert.equal(body().querySelectorAll('input, select, textarea').length, 0, 'tutto da leggere');
body().querySelector('[data-component="today"]').click();
assert.deepEqual(opened, [['tour', 'today']]);
assert.equal(sheet().open, false);
""")


def test_a_stage_picked_by_hand_asks_the_app_and_redraws_from_its_answer() -> None:
    run_home(_HEAD + """
rpcAnswers['path.go_to'] = (p) => view({ path: { status: 'active',
  phases: phases.map((x) => ({ ...x, state: x.id === p.phase ? 'now' : x.state })),
  now: { id: p.phase } } });
await open();
await openSheet();
assert.equal(phaseRow('plan').tagName, 'DIV', 'quella di adesso non si tocca');
assert.equal(phaseRow('far').tagName, 'DIV', 'una tappa irraggiungibile è spenta');
assert.ok(phaseRow('far').classList.contains('is-off'));
phaseRow('book').click();
await until(() => $('oc-confirm-dialog').open);
$('oc-confirm-ok').click();
await until(() => rpcs('go_to').length === 1);
assert.deepEqual(rpcs('go_to')[0].params, { notebook: 'orto', phase: 'book' });
await until(() => text(boardStrip().querySelector('.home-journey-now')) === 'Bookings');
""")


def test_a_refusal_of_the_app_is_read_under_the_stage() -> None:
    run_home(_HEAD + """
rpcAnswers['path.go_to'] = () => rpcFailed('refused', 'First say who goes.');
await open();
await openSheet();
phaseRow('book').click();
await until(() => $('oc-confirm-dialog').open);
$('oc-confirm-ok').click();
await until(() => phaseRow('book')?.querySelector('.home-journey-refused'));
assert.equal(text(phaseRow('book').querySelector('.home-journey-refused')), 'First say who goes.');
assert.equal(text(boardStrip().querySelector('.home-journey-now')), 'Plan', 'non si è mosso');
""")


def test_passages_mark_the_thread_and_only_the_last_by_jenny_undoes() -> None:
    run_home(_HEAD + """
threads['project:orto'] = { messages: [
  { role: 'user', content: 'ok', sentAt: 1000 },
  { role: 'assistant', content: 'eccomi', turnId: 't1', sentAt: 3000 }] };
current = view({ passages: [
  { at: new Date(500).toISOString(), from: { id: 'who' }, to: { id: 'plan' }, by: 'notebook' },
  { at: new Date(2000).toISOString(), from: { id: 'plan' }, to: { id: 'plan' }, by: 'jenny', turn: 't9' }] });
let undone = null;
rpcAnswers['turn.undo'] = (p) => { undone = p; return { ok: true }; };
await open();
await until(() => document.querySelectorAll('.home-journey-mark').length === 2);
const marks = [...document.querySelectorAll('#home-thread > .home-journey-mark')];
assert.equal(marks.length, 2);
assert.equal(marks[0].querySelector('.home-journey-mark-undo'), null, 'un passaggio scelto a mano');
const back = marks[1].querySelector('.home-journey-mark-undo');
assert.ok(back);
// Il secondo sta prima della risposta arrivata dopo di lui.
assert.ok(marks[1].nextElementSibling.classList.contains('home-msg'));
back.click();
await until(() => undone);
assert.deepEqual(undone, { turn: 't9' });
""")


def test_a_board_changed_frame_rereads_the_path() -> None:
    run_home(_HEAD + """
await open();
const before = rpcs('get').length;
current = view({ path: { status: 'done', phases, now: { id: 'far' } } });
frame({ event: 'board_changed', notebook: 'orto' });
await until(() => rpcs('get').length > before && boardStrip().classList.contains('is-done'));
assert.equal(text(boardStrip().querySelector('.home-journey-strip-sub')), J.strip.finished);
""")
