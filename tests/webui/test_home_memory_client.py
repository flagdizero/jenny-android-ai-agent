"""«Cosa ricorda di te» in casa: la riga, i temi e i gesti.

Si guida la casa intera (``support.home_dom``) con un finto gateway che tiene
le voci in memoria e risponde ai comandi ``memory.*``: conta il legame fra la
stanza, il foglio (correggi, togli), l'«Annulla» e «Tolte da te».
I dati sono inventati (il repo e' pubblico).
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, rpcAnswers, rpcFailed, sent, $ } from './boot.mjs';
const mem = {
  sorting: false,
  user: [
    { id: 'a1', text: 'Name: Alex Doe', heading: '', locked: false, theme: 'identity' },
    { id: 'b2', text: 'Lives in Lodi', heading: '', locked: true, theme: 'identity' },
    { id: 'c3', text: 'Has a sister, Marta', heading: '', locked: false, theme: 'people' },
    { id: 'd4', text: 'Wants short answers', heading: '', locked: false, theme: 'answers' },
    { id: 'e5', text: 'Collects stamps', heading: '', locked: false, theme: '' },
  ],
  pages: [{ path: 'casa.md', title: 'Casa' }],
  recent: [{ kind: 'removed', id: 'r1', text: 'Likes jazz', date: '2026-11-21', file: 'user' }],
};
const calls = [];
rpcAnswers['memory.list'] = () => ({ ok: true, sorting: mem.sorting,
  files: [{ file: 'user', entries: mem.user }], pages: mem.pages,
  recent: mem.recent, shelved: mem.shelved || [] });
rpcAnswers['memory.correct'] = (p) => {
  calls.push(['correct', p]);
  if (p.id === 'gone') return rpcFailed('conflict', 'changed');
  const e = mem.user.find((x) => x.id === p.id);
  Object.assign(e, { id: 'n' + e.id, text: p.text, locked: true });
  return { ok: true, id: e.id };
};
rpcAnswers['memory.remove'] = (p) => {
  calls.push(['remove', p]);
  const e = mem.user.find((x) => x.id === p.id);
  mem.user = mem.user.filter((x) => x.id !== p.id);
  mem.recent.unshift({ kind: 'removed', id: e.id, text: e.text, date: '2026-11-25', file: 'user' });
  return { ok: true, id: p.id };
};
rpcAnswers['memory.restore'] = (p) => { calls.push(['restore', p]); return { ok: true, id: p.id, file: 'user' }; };
rpcAnswers['memory.page'] = (p) => { calls.push(['page', p]); return { ok: true, path: p.path, title: 'Casa', text: '# Casa\\n\\nThe boiler is a Calidus K24.\\n' }; };
rpcAnswers['memory.pin'] = (p) => {
  calls.push(['pin', p]);
  mem.user.find((x) => x.id === p.id).locked = p.pinned;
  return { ok: true, id: p.id, pinned: p.pinned };
};
const room = () => $('home-memory-body');
const sheet = () => $('home-memory-sheet');
const themes = () => [...room().querySelectorAll('.home-memory-theme')].map((n) => n.dataset.theme);
const inTheme = (key) => [...room().querySelectorAll(`.home-memory-theme[data-theme="${key}"] .home-memory-sentence`)].map((n) => n.textContent);
const row = (id) => room().querySelector(`.home-memory-section[data-file] .home-memory-row[data-id="${id}"]`);
const open = async (id) => { row(id).querySelector('.home-memory-text').click(); await until(() => sheet().open, { msg: 'il foglio non si apre' }); };
const ready = async () => { const app = await boot(); app.openMemory(); await until(() => room().querySelector('.home-memory-row'), { msg: 'la stanza e\\u2019 vuota' }); return app; };
"""


def test_the_row_and_the_portrait_by_theme() -> None:
    run_home(_HEAD + """
const app = await boot();
await app._openSettings();
await until(() => $('home-memory-value').textContent, { msg: 'la riga non dice niente' });
assert.match($('home-memory-value').textContent, /5/);
app.openMemory();
await until(() => themes().length, { msg: 'nessun tema' });
assert.equal(app.view, 'memory');
assert.equal(app._backTarget(), 'settings');
// I temi nell'ordine fisso, «Altro» in fondo con la frase che non ne ha uno.
assert.deepEqual(themes(), ['identity', 'people', 'answers', 'other']);
assert.deepEqual(inTheme('identity'), ['Name: Alex Doe', 'Lives in Lodi']);
assert.deepEqual(inTheme('other'), ['Collects stamps']);
// Solo testo: nessuna icona sulle righe, nessun segno sulla frase corretta da te.
assert.equal(room().querySelector('.home-memory-row .ti'), null, 'c\\u2019e\\u2019 un\\u2019icona su una riga');
assert.equal(room().querySelector('.home-memory-locked'), null);
""")


def test_without_themes_the_sentences_stay_in_a_row() -> None:
    # Il modello non le ha ancora ordinate: niente «Altro» che le contiene tutte.
    run_home(_HEAD + """
for (const e of mem.user) e.theme = '';
mem.sorting = true;
await ready();
assert.deepEqual(themes(), []);
assert.equal(room().querySelectorAll('.home-memory-section[data-file="user"] .home-memory-row').length, 5);
assert.ok(room().querySelector('.home-memory-sorting'), 'non dice che le sta ordinando');
// Quando l'ordine arriva, la stanza si rilegge da sola.
mem.sorting = false;
for (const e of mem.user) e.theme = 'tastes';
await until(() => themes().length, { timeout: 6000, msg: 'non si e\\u2019 riletta' });
assert.deepEqual(themes(), ['tastes']);
assert.equal(room().querySelector('.home-memory-sorting'), null);
""")


def test_the_two_closed_sections_open_in_place() -> None:
    run_home(_HEAD + """
await ready();
const fold = (kind) => room().querySelector(`.home-memory-section.is-${kind} .home-memory-fold`);
assert.equal(room().querySelector('.is-notes .home-memory-row'), null, 'gli appunti sono gia\\u2019 aperti');
assert.equal(fold('notes').getAttribute('aria-expanded'), 'false');
fold('notes').click();
await until(() => room().querySelector('.is-notes .home-memory-row'), { msg: 'gli appunti non si aprono' });
assert.equal(fold('notes').getAttribute('aria-expanded'), 'true');
// Gli appunti sono le sue pagine, per titolo: un tocco la fa leggere.
assert.equal(room().querySelector('.is-notes .home-memory-sentence').textContent, 'Casa');
room().querySelector('.is-notes .home-memory-text').click();
await until(() => sheet().open, { msg: 'la pagina non si apre' });
assert.deepEqual(calls.find(([m]) => m === 'page')[1], { path: 'casa.md' });
assert.ok(sheet().querySelector('.home-memory-page').textContent.includes('Calidus K24'));
assert.equal(sheet().querySelector('.home-memory-save'), null, 'una pagina qui si legge e basta');
fold('removed').click();
await until(() => room().querySelector('.is-removed .home-memory-putback'), { msg: '«Tolte da te» non si apre' });
room().querySelector('.is-removed .home-memory-putback').click();
await until(() => calls.some(([m]) => m === 'restore'));
assert.deepEqual(calls.find(([m]) => m === 'restore')[1], { id: 'r1' });
""")


def test_no_removed_section_when_nothing_was_removed() -> None:
    run_home(_HEAD + """
mem.recent = [];
await ready();
assert.equal(room().querySelector('.home-memory-section.is-removed'), null);
""")


def test_correcting_is_one_save() -> None:
    run_home(_HEAD + """
await ready();
await open('a1');
assert.equal(sheet().querySelectorAll('.home-memory-save').length, 1);
sheet().querySelector('.home-memory-field').value = 'Name: Alex D. Doe';
sheet().querySelector('.home-memory-save').click();
await until(() => calls.some(([m]) => m === 'correct'), { msg: 'la correzione non e\\u2019 partita' });
assert.deepEqual(calls.find(([m]) => m === 'correct')[1],
  { file: 'user', id: 'a1', text: 'Name: Alex D. Doe', reason: 'wrong' });
await until(() => !sheet().open, { msg: 'il foglio e\\u2019 rimasto aperto' });
await until(() => inTheme('identity').includes('Name: Alex D. Doe'));
""")


def test_removing_is_in_the_sheet_and_undo_puts_it_back_as_it_was() -> None:
    # «Annulla» su una voce senza lucchetto non glielo mette; su una che l'aveva, si'.
    run_home(_HEAD + """
await ready();
await open('c3');
sheet().querySelector('.home-memory-drop').click();
await until(() => !row('c3'), { msg: '«Togli» non ha tolto' });
assert.ok(!sheet().open, 'il foglio e\\u2019 rimasto aperto');
const undo = () => [...document.querySelectorAll('.mobile-toast-action')].pop();
assert.ok(undo(), 'nessun Annulla');
undo().click();
await until(() => calls.some(([m]) => m === 'restore'));
assert.deepEqual(calls.find(([m]) => m === 'restore')[1], { id: 'c3', lock: false });
calls.length = 0;
await open('b2');
sheet().querySelector('.home-memory-drop').click();
await until(() => !row('b2'));
undo().click();
await until(() => calls.some(([m]) => m === 'restore'));
assert.deepEqual(calls.find(([m]) => m === 'restore')[1], { id: 'b2' });
""")


def test_a_gesture_keeps_your_place_in_the_list() -> None:
    # Una finta impaginazione: ogni riga e ogni titolo alti 100, la stanza 600.
    # Sei a meta' pagina; togli una frase sopra di te: quella che vedevi in cima
    # resta dov'era, invece di saltare.
    run_home(_HEAD + """
const app = await ready();
const body = room();
let st = 0;
Object.defineProperty(body, 'scrollTop', { get: () => st, set: (v) => { st = v; }, configurable: true });
const real = Element.prototype.getBoundingClientRect;
Element.prototype.getBoundingClientRect = function () {
  if (this === body) return { top: 0, bottom: 600, height: 600 };
  const marks = [...body.querySelectorAll('[data-place]')];
  const i = marks.indexOf(this);
  if (i < 0) return real.call(this);
  const top = i * 100 - st;
  return { top, bottom: top + 100, height: 100 };
};
const marks = () => [...body.querySelectorAll('[data-place]')];
st = marks().findIndex((n) => n.dataset.place === 'c3') * 100 + 50;
const seen = () => marks().find((n) => n.getBoundingClientRect().bottom > 0).dataset.place;
assert.equal(seen(), 'c3');
await app.memoryRoom._remove('user', mem.user.find((x) => x.id === 'a1'));
assert.equal(seen(), 'c3', 'dopo aver tolto una frase la stanza mostra un\\u2019altra voce');
assert.equal(marks().find((n) => n.dataset.place === 'c3').getBoundingClientRect().top, -50);
""")


def test_a_conflict_says_it_changed_and_rereads() -> None:
    run_home(_HEAD + """
const app = await ready();
const reads = () => sent.filter((m) => m.method === 'memory.list').length;
const before = reads();
await app.memoryRoom._correct('user', { id: 'gone' }, 'x');
assert.ok(reads() > before, 'dopo un conflitto non rilegge');
assert.ok([...document.querySelectorAll('.mobile-toast')].some((t) => t.textContent.length), 'nessun avviso');
""")


def test_an_empty_memory_says_how_it_fills() -> None:
    run_home(_HEAD + """
mem.user = []; mem.pages = []; mem.recent = [];
const app = await boot();
app.openMemory();
await until(() => room().querySelector('.home-memory-empty'), { msg: 'la stanza vuota non dice niente' });
assert.equal(room().querySelector('.home-memory-foot'), null, 'la stanza vuota lo dice due volte');
""")


def test_a_sentence_is_pinned_and_let_go_from_its_sheet() -> None:
    """«Tienila sempre in mano» sta nel foglio, non sulla riga: sulle righe non
    c'e' nessuna icona. Una frase gia' fissata offre di liberarla."""
    run_home(_HEAD + """
const list = rpcAnswers['memory.list'];
let lists = 0;
rpcAnswers['memory.list'] = () => { lists += 1; return list(); };
await ready();
await open('c3');
const pin = () => sheet().querySelector('.home-memory-pin');
assert.equal(pin().getAttribute('aria-pressed'), 'false');
const before = lists;
pin().click();
await until(() => calls.some(([m]) => m === 'pin'), { msg: 'il comando non e\\u2019 partito' });
assert.deepEqual(calls.find(([m]) => m === 'pin')[1], { file: 'user', id: 'c3', pinned: true });
// Dopo il gesto la stanza si rilegge: il foglio riaperto parla della frase com'e' ora.
await until(() => lists > before && !sheet().open, { msg: 'la stanza non si e\\u2019 riletta' });
await tick();
assert.equal(row('c3').querySelector('.ti'), null, 'nessuna icona sulla riga');
calls.length = 0;
await open('c3');
assert.equal(pin().getAttribute('aria-pressed'), 'true');
pin().click();
await until(() => calls.some(([m]) => m === 'pin'));
assert.deepEqual(calls.find(([m]) => m === 'pin')[1], { file: 'user', id: 'c3', pinned: false });
""")


def test_what_is_only_in_the_register_is_listed_closed_and_can_come_back() -> None:
    run_home(_HEAD + """
mem.shelved = [{ kind: 'shelved', id: 's1', text: 'The boiler is a Calidus K24', date: '2026-11-27', file: 'user' }];
await ready();
const fold = () => room().querySelector('.home-memory-section.is-shelved .home-memory-fold');
assert.equal(fold().getAttribute('aria-expanded'), 'false');
assert.equal(room().querySelector('.is-shelved .home-memory-row'), null);
fold().click();
await until(() => room().querySelector('.is-shelved .home-memory-putback'), { msg: 'la lista non si apre' });
assert.equal(room().querySelector('.is-shelved .home-memory-sentence').textContent, 'The boiler is a Calidus K24');
room().querySelector('.is-shelved .home-memory-putback').click();
await until(() => calls.some(([m]) => m === 'restore'));
assert.deepEqual(calls.find(([m]) => m === 'restore')[1], { id: 's1' });
""")


def test_no_register_section_when_everything_is_in_hand() -> None:
    run_home(_HEAD + """
await ready();
assert.equal(room().querySelector('.home-memory-section.is-shelved'), null);
""")
