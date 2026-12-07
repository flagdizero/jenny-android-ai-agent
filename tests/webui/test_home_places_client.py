"""I luoghi di un quaderno nella casa vera: la striscia e il foglio.

Un'app posata nel quaderno può aspettare l'utente in un posto; la casa
(``home-places.js``) dice quanti sono e se la mappa li ha trovati, li elenca nel
foglio della bacheca, e manda i tocchi dell'utente come RPC ``places.*``
(``jenny/webui/places_commands.py``). Qui si fissa il contratto col gateway
finto: quando la striscia si vede e quando avvisa, l'ordine delle righe, «sono
qui», la correzione a mano e quando l'elenco si rilegge.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, frame, until, sent, rpcAnswers, locales, $ } from './boot.mjs';
const P = locales.en.home.places;
const fill = (s, params) => Object.entries(params)
  .reduce((acc, [k, v]) => acc.replaceAll(`{${k}}`, String(v)), s);
// Una riga come la torna `places.list`.
const place = (key, name, over = {}) => ({ app: 'tour', appName: 'Tour', key, name, near: 'Rome',
  label: '', state: 'found', address: `${name} street 1, Rome`, kind: 'address', pinned: false,
  extent: '', map: `https://maps.example/?q=${key}`, armed: true, seen: false, ...over });
let rows = [];
rpcAnswers['places.list'] = () => ({ ok: true, places: rows });
const rpcs = (m) => sent.filter((x) => x.type === 'rpc' && x.method === `places.${m}`);
const strip = () => $('home-places-strip');
const sheet = () => $('home-board-sheet');
const body = () => $('home-board-sheet-body');
const text = (node) => node.textContent.replace(/\\s+/g, ' ').trim();
const row = (key) => body().querySelector(`[data-place="${key}"]`);
const dialog = () => $('oc-detail-dialog');
const action = (id) => dialog().querySelector(`[data-action-id="${id}"]`);
const tap = async (key) => { row(key).click(); await until(() => dialog().open); };
const app = await boot();
const open = async () => {
  await app.openNotebook('orto');
  await until(() => rpcs('list').length > 0);
  await app.places.load('orto');
};
const openSheet = async () => { strip().click(); await until(() => sheet().open && body().children.length); };
"""


def test_without_places_the_strip_is_hidden() -> None:
    run_home(_HEAD + """
await open();
assert.ok(rpcs('list').every((m) => m.params.notebook === 'orto'));
assert.equal(strip().hidden, true);
assert.equal(strip().children.length, 0);
""")


def test_the_strip_counts_the_places_and_does_not_warn_when_all_are_found() -> None:
    run_home(_HEAD + """
rows = [place('forum', 'Forum', { seen: true }), place('trevi', 'Trevi')];
await open();
assert.equal(strip().hidden, false);
assert.ok(!strip().classList.contains('is-warn'));
assert.equal(text(strip().querySelector('.home-places-strip-text')), fill(P.strip.count, { n: 2 }));
assert.equal(text(strip().querySelector('.home-places-strip-sub')),
  fill(P.strip.seen, { seen: 1, total: 2 }));

rows = [place('trevi', 'Trevi')];
await app.places.load('orto');
assert.equal(text(strip().querySelector('.home-places-strip-text')), P.strip.countOne);
""")


def test_a_place_the_map_did_not_find_turns_the_strip_yellow() -> None:
    run_home(_HEAD + """
rows = [place('trevi', 'Trevi'), place('myth', 'Atlantis', { state: 'missing', address: '', map: '' })];
await open();
assert.equal(strip().hidden, false);
assert.ok(strip().classList.contains('is-warn'));
assert.equal(text(strip().querySelector('.home-places-strip-sub')),
  fill(P.strip.missing, { n: 1, total: 2 }));
""")


def test_a_missing_place_already_seen_does_not_warn() -> None:
    """Un posto che la mappa non conosce ma dove l'utente è già stato non chiede
    più niente: né la striscia, né il conto del foglio, né la sua riga avvisano."""
    run_home(_HEAD + """
rows = [place('trevi', 'Trevi'),
  place('myth', 'Atlantis', { state: 'missing', address: '', map: '', seen: true })];
await open();
assert.ok(!strip().classList.contains('is-warn'));
assert.equal(text(strip().querySelector('.home-places-strip-sub')),
  fill(P.strip.seen, { seen: 1, total: 2 }));
await openSheet();
const count = body().querySelector('.home-places-count');
assert.ok(!count.classList.contains('is-warn'));
assert.equal(text(count), fill(P.strip.seen, { seen: 1, total: 2 }));
const sub = row('myth').querySelector('.home-places-sub');
assert.equal(text(sub), P.place.missing);
assert.ok(!sub.classList.contains('is-warn'));
assert.ok(row('myth').classList.contains('is-done'));
""")


def test_the_sheet_lists_awaited_then_later_then_seen() -> None:
    run_home(_HEAD + """
rows = [
  place('forum', 'Forum', { seen: true }),
  place('pier', 'Pier', { armed: false }),
  place('trevi', 'Trevi'),
  place('hotel', 'Hotel', { seen: true }),
  place('myth', 'Atlantis', { state: 'missing', address: '', map: '' }),
];
await open();
await openSheet();
assert.ok(text(sheet()).includes(P.title));
assert.match(text(body().querySelector('.home-places-k')), new RegExp(P.heading));
const keys = [...body().querySelectorAll('.home-places-row')].map((r) => r.dataset.place);
assert.deepEqual(keys, ['trevi', 'myth', 'pier', 'forum', 'hotel']);
for (const k of ['forum', 'hotel']) assert.ok(row(k).classList.contains('is-done'), k);
for (const k of ['trevi', 'myth', 'pier']) assert.ok(!row(k).classList.contains('is-done'), k);
assert.equal(text(row('pier').querySelector('.home-places-sub')),
  `Pier street 1, Rome · ${P.place.later}`);
assert.ok(row('myth').querySelector('.home-places-sub').classList.contains('is-warn'));
assert.ok(body().querySelector('.home-places-count').classList.contains('is-warn'));
""")


def test_im_here_sends_places_here_and_the_sheet_redraws_from_the_answer() -> None:
    run_home(_HEAD + """
rows = [place('trevi', 'Trevi'), place('forum', 'Forum')];
rpcAnswers['places.here'] = (p) => ({ ok: true,
  places: rows.map((r) => (r.key === p.key ? { ...r, seen: true } : r)) });
await open();
await openSheet();
const lists = rpcs('list').length;
await tap('trevi');
assert.deepEqual([...dialog().querySelectorAll('[data-action-id]')].map((b) => b.dataset.actionId),
  ['here', 'map', 'fix']);
action('here').click();
await until(() => rpcs('here').length === 1 && row('trevi').classList.contains('is-done'));
assert.deepEqual(rpcs('here')[0].params, { notebook: 'orto', app: 'tour', key: 'trevi' });
assert.equal(rpcs('list').length, lists, 'la risposta vale come una lettura: niente rilettura');
assert.deepEqual([...body().querySelectorAll('[data-place]')].map((r) => r.dataset.place),
  ['forum', 'trevi']);
assert.equal(text(strip().querySelector('.home-places-strip-sub')),
  fill(P.strip.seen, { seen: 1, total: 2 }));
await until(() => !dialog().open);
// Un posto già visto non offre più «sono qui».
await tap('trevi');
assert.equal(action('here'), null);
dialog().close();
await until(() => !dialog().open);
""")


def test_the_manual_correction_searches_then_sets_the_chosen_point() -> None:
    run_home(_HEAD + """
rows = [place('trevi', 'Trevi')];
const found = [
  { name: 'Trevi Fountain', address: 'Piazza di Trevi, Rome', lat: 41.9, lng: 12.48, kind: 'poi',
    country: 'IT', street: '' },
  { name: 'Trevi', address: 'Trevi', lat: 42.86, lng: 12.74, kind: 'town', country: 'IT', street: '' },
];
rpcAnswers['places.search'] = () => ({ ok: true, places: found });
rpcAnswers['places.set'] = (p) => ({ ok: true,
  places: rows.map((r) => (r.key === p.key ? { ...r, pinned: true, address: p.place.address } : r)) });
await open();
await openSheet();
await tap('trevi');
action('fix').click();
await until(() => rpcs('search').length === 1);
assert.deepEqual(rpcs('search')[0].params, { notebook: 'orto', app: 'tour', key: 'trevi' });
await until(() => dialog().open && action('pick-0'));
assert.deepEqual([...dialog().querySelectorAll('[data-action-id]')].map((b) => text(b)),
  ['Trevi Fountain · Piazza di Trevi, Rome', 'Trevi', P.fix.other, P.fix.ask]);
action('pick-0').click();
await until(() => rpcs('set').length === 1);
// Il contratto di `places.set`: {notebook, app, key, place}, con `place` uno di quelli trovati.
assert.deepEqual(rpcs('set')[0].params, { notebook: 'orto', app: 'tour', key: 'trevi', place: found[0] });
await until(() => text(row('trevi').querySelector('.home-places-sub')) === 'Piazza di Trevi, Rome');
await until(() => !dialog().open);

// Con altre parole: la ricerca porta la `query`.
await tap('trevi');
action('fix').click();
await until(() => rpcs('search').length === 2 && dialog().open && action('other'));
action('other').click();
await until(() => $('oc-prompt-dialog').open);
$('oc-prompt-input').value = 'fontana di trevi';
$('oc-prompt-ok').click();
await until(() => rpcs('search').length === 3);
assert.deepEqual(rpcs('search')[2].params,
  { notebook: 'orto', app: 'tour', key: 'trevi', query: 'fontana di trevi' });
await until(() => dialog().open && action('pick-0'));
dialog().close();
await until(() => !dialog().open);
assert.equal(rpcs('set').length, 1);
""")


def test_a_frame_for_this_notebook_reloads_and_one_for_another_does_not() -> None:
    run_home(_HEAD + """
await open();
assert.equal(strip().hidden, true);

// I dati di un'app cambiati (un posto nuovo): si rilegge.
rows = [place('trevi', 'Trevi')];
let before = rpcs('list').length;
frame({ event: 'app_data_changed', slug: 'tour' });
await until(() => rpcs('list').length > before && !strip().hidden);

// Un board_changed del quaderno a schermo: si rilegge.
rows = [place('trevi', 'Trevi'), place('forum', 'Forum')];
before = rpcs('list').length;
frame({ event: 'board_changed', notebook: 'orto' });
await until(() => rpcs('list').length > before
  && text(strip().querySelector('.home-places-strip-text')) === fill(P.strip.count, { n: 2 }));

// Uno di un altro quaderno: niente.
before = rpcs('list').length;
frame({ event: 'board_changed', notebook: 'altro' });
await new Promise((r) => setTimeout(r, 30));
assert.equal(rpcs('list').filter((m) => m.params.notebook === 'altro').length, 0);
assert.equal(rpcs('list').length, before);
""")
