"""La scheda di un riordino che ha tolto qualcosa (``home-lost.js``), nella casa vera.

Prima l'avviso era una frase con le parole staccate dal loro posto («non ci sono
più: 3, Ada»), che l'utente non capiva (30/11/2026). La scheda dice cosa è
sparito con le sue parole, e offre «Rimetti com'era», «Prima e dopo» e «Va bene
così»; lo stato sta sul server (``turn.summaries``), così una chat riaperta non
lascia domande aperte. Pagine e parti inventate: il repo è pubblico.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, frame, threads, rpcAnswers, rpcFailed, sent, toasts } from './boot.mjs';
const CARD = {
  turn: 'td1', place: 'personal', at: 1764500000000,
  pages: [{ title: 'Ricette della nonna', more: 0, items: [
    { kind: 'section', head: '3. Ragù della domenica', ex: 'Tre ore di cottura.' },
    { kind: 'text', head: 'Con la salsiccia di Bertolini.' },
  ] }],
};
const state = { row: { files: 1, jobs: 0, others: 0, working: false, state: 'open', kept: false } };
rpcAnswers['turn.summaries'] = ({ turns }) => ({ ok: true,
  turns: Object.fromEntries(turns.filter((t) => t === 'td1').map((t) => [t, state.row])) });
const rpcs = (m) => sent.filter((s) => s.type === 'rpc' && s.method === m);
const card = () => document.querySelector('#home-thread .home-lost');
"""

_LIVE = """
const app = await boot();
await tick(20);
frame({ event: 'message', chat_id: 'default', turn_id: 'td1',
        text: 'In [[Ricette della nonna]] non ci sono più: «3. Ragù della domenica».',
        agent_ui: { dream_lost: CARD } });
await tick(30);
"""


def test_a_live_card_takes_the_place_of_the_sentence() -> None:
    run_home(_HEAD + _LIVE + """
const node = card();
assert.ok(node, document.getElementById('home-thread').innerHTML);
assert.equal(node.className, 'home-lost');
// La frase è il ripiego: nella casa c'è la scheda, non tutte e due.
assert.equal(document.querySelectorAll('#home-thread .home-block').length, 0);
assert.match(node.textContent, /3\\. Ragù della domenica/);
assert.match(node.textContent, /Tre ore di cottura/);
assert.match(node.querySelector('.home-lost-head.is-text').textContent, /«Con la salsiccia/);
// Il titolo della pagina è un rimando: apre la pagina.
const ref = node.querySelector('.home-lost-title .home-lost-ref');
assert.equal(ref.textContent, 'Ricette della nonna');
const opened = [];
window.addEventListener('jenny:wiki-ref', (e) => opened.push(e.detail.target));
ref.click();
assert.deepEqual(opened, ['Ricette della nonna']);
assert.equal(node.querySelectorAll('.home-lost-acts button').length, 3);
// «Ho fatto» non si aggiunge: la scheda dice già cosa ha fatto il turno.
assert.equal(document.querySelector('#home-thread .home-did'), null);
""")


def test_put_back_undoes_the_turn_and_undo_brings_the_tidy_up_back() -> None:
    run_home(_HEAD + """
rpcAnswers['turn.work'] = () => ({ ok: true, state: 'open', items: [], expect_end: 'tok' });
rpcAnswers['turn.undo'] = () => { state.row = { ...state.row, state: 'undone' }; return { ok: true }; };
rpcAnswers['turn.redo'] = () => { state.row = { ...state.row, state: 'open' }; return { ok: true }; };
""" + _LIVE + """
card().querySelector('.home-lost-btn.is-main').click();
await tick(30);
assert.deepEqual(rpcs('turn.undo').map((s) => s.params), [{ turn: 'td1', expect_end: 'tok' }]);
assert.equal(card().className, 'home-lost is-done');
assert.ok(card().querySelector('.home-lost-why.is-note'));
assert.equal(card().querySelector('.home-lost-acts'), null);
card().querySelector('.home-lost-done .home-lost-btn').click();
await tick(30);
assert.equal(rpcs('turn.redo').length, 1);
assert.equal(card().className, 'home-lost');
assert.ok(card().querySelector('.home-lost-acts'));
""")


def test_a_conflict_is_said_and_the_card_stays_open() -> None:
    run_home(_HEAD + """
rpcAnswers['turn.work'] = () => ({ ok: true, state: 'open', items: [], expect_end: 'tok' });
rpcAnswers['turn.undo'] = () => rpcFailed('conflict', 'changed');
""" + _LIVE + """
card().querySelector('.home-lost-btn.is-main').click();
await tick(30);
assert.equal(card().className, 'home-lost');
assert.equal(card().querySelector('.home-lost-btn.is-main').disabled, false);
assert.equal(toasts().length, 1);
""")


def test_that_is_fine_folds_the_card_and_see_opens_it_again() -> None:
    run_home(_HEAD + """
rpcAnswers['turn.keep'] = ({ kept }) => { state.row = { ...state.row, kept }; return { ok: true }; };
""" + _LIVE + """
card().querySelector('.home-lost-btn.is-quiet').click();
await tick(30);
assert.deepEqual(rpcs('turn.keep').map((s) => s.params), [{ turn: 'td1', kept: true }]);
assert.equal(card().className, 'home-lost is-done');
assert.match(card().textContent, /Ricette della nonna/);
card().querySelector('.home-lost-done .home-lost-btn').click();
assert.equal(card().className, 'home-lost');
""")


def test_before_and_after_shows_the_missing_lines() -> None:
    run_home(_HEAD + """
rpcAnswers['turn.compare'] = () => ({ ok: true, pages: [{ title: 'Ricette della nonna', rows: [
  { gap: ['1. Pasta e fagioli'] },
  { text: '3. Ragù della domenica', gone: true, h: true },
  { text: 'Tre ore di cottura.', gone: true, h: false },
  { text: '4. Crostata', gone: false, h: true },
] }] });
""" + _LIVE + """
const toggle = card().querySelectorAll('.home-lost-acts button')[1];
toggle.click();
await tick(30);
const diff = card().querySelector('.home-lost-diff');
assert.ok(diff);
assert.equal(diff.querySelectorAll('.home-lost-diff-row.is-gone').length, 2);
assert.match(diff.querySelector('.is-gap').textContent, /Pasta e fagioli/);
assert.equal(toggle.getAttribute('aria-expanded'), 'true');
toggle.click();
assert.equal(card().querySelector('.home-lost-diff'), null);
""")


def test_after_a_reload_the_card_comes_back_as_it_was_left() -> None:
    run_home(_HEAD + """
state.row = { ...state.row, kept: true };
threads['websocket:default'] = { messages: [
  { role: 'user', text: 'ciao', turnId: 't0' },
  { role: 'assistant', text: 'In [[Ricette della nonna]] non ci sono più: 3.', turnId: 'td1',
    dreamLost: CARD },
] };
const app = await boot();
await tick(40);
assert.ok(card(), document.getElementById('home-thread').innerHTML);
assert.equal(card().className, 'home-lost is-done');
assert.equal(document.querySelectorAll('#home-thread .home-block').length, 1);
""")


def test_many_parts_show_three_and_count_the_rest() -> None:
    run_home(_HEAD + """
const many = { ...CARD, pages: [
  { title: 'Una pagina dal titolo lunghissimo che non sta su una riga del telefono', more: 4,
    items: [{ kind: 'text', head: 'Uno 1' }, { kind: 'text', head: 'Due 2' }] },
  { title: 'Spesa', more: 0, items: [{ kind: 'text', head: 'Tre 3' }, { kind: 'text', head: 'Quattro 4' }] },
] };
const app = await boot();
await tick(20);
frame({ event: 'message', chat_id: 'default', turn_id: 'td1', text: 'x',
        agent_ui: { dream_lost: many } });
await tick(30);
assert.equal(card().querySelectorAll('.home-lost-item').length, 3);
assert.equal(card().querySelectorAll('.home-lost-page').length, 2);
// 2 + 4 contate + 2 = 8 parti, 3 mostrate.
assert.match(card().querySelector('.home-lost-more').textContent, /5/);
assert.doesNotMatch(card().textContent, /Quattro/);
""")
