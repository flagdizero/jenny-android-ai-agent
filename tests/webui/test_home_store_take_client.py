"""La Bottega nella casa vera: cose, non pezzi; e un corso parte in un tocco.

Il gateway (``store.take``, ``jenny/webui/store_commands.py``) fa quel che
serve, crea il quaderno e ci posa l'app che lo conduce; qui si fissa cosa fa la
casa intorno: gli scaffali per esito, «Dove lo prendi?» col quaderno nuovo in
cima, il tocco che manda ``store.take`` e atterra nel quaderno con la sua chat,
il tasto di una cosa di quaderno che dice dove sta (mai «installata»), l'app di
un corso che non ha uno scaffale suo e che, aperta da fuori senza un quaderno,
porta al corso, e la scheda in chat che dentro un quaderno ne apre uno nuovo.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, until, sent, rpcAnswers, routes, locales, $ } from './boot.mjs';
const S = locales.en.home.store;
const COURSE = 'jenny.corso-tedesco';
const course = (over = {}) => ({
  id: COURSE, kind: 'app', lives: 'notebook', ready: true, title: 'German course',
  summary: 'German, ten minutes a day', description: 'A course.', state: 'available', price: null,
  includes: [
    { id: 'jenny.tedesco', kind: 'app', title: 'German A1', state: 'available' },
    { id: 'jenny.conversazione', kind: 'skill', title: 'Conversation', state: 'installed' },
  ],
  notebooks: [{ name: 'orto', has: false }, { name: 'viaggio', has: false }],
  new_notebook: 'German', ...over,
});
const appPiece = { id: 'jenny.tedesco', kind: 'app', title: 'German A1', summary: 'Cards',
  state: 'available', part_of: COURSE, folder: 'tedesco' };
let detail = course();
rpcAnswers['store.get'] = ({ id }) => ({ ok: true, item: id === COURSE ? detail : appPiece });
rpcAnswers['store.list'] = () => ({ ok: true, items: [course(), appPiece] });
rpcAnswers['store.installed'] = () => ({ ok: true, items: [] });
rpcAnswers['store.take'] = (p) => ({ ok: true, notebook: p.notebook || 'German',
  installed: [], created: !p.notebook });
const rpcs = (m) => sent.filter((x) => x.type === 'rpc' && x.method === m);
const sheet = () => $('home-store-sheet');
const text = (node) => node.textContent.replace(/\\s+/g, ' ').trim();
const where = (key) => sheet().querySelector(`[data-store-where="${key}"]`);
const app = await boot();
const landed = [];
app.openNotebook = async (name) => { landed.push(['notebook', name]); };
app.openChatOver = (opts) => { landed.push(['chat', opts.key]); };
"""


def test_one_tap_on_the_new_notebook_starts_the_course_and_lands_in_its_chat() -> None:
    run_home(_HEAD + """
await app.storeRoom.take(COURSE);
await until(() => sheet().open && where('new'));
assert.equal(text(where('new')), `${S.where.newNamed.replace('{name}', 'German')}${S.where.newSub}`);
assert.ok(where('new').classList.contains('is-primary'));
// Un quaderno pronto nasce sempre nuovo: i quaderni che ci sono non si offrono.
assert.equal(where('orto'), null);
assert.equal(where('viaggio'), null);
assert.ok(text(sheet()).includes(S.where.sub));

where('new').click();
await until(() => landed.length === 2);
assert.deepEqual(rpcs('store.take').map((m) => m.params), [{ id: COURSE, lang: 'en', new: true }]);
assert.equal(rpcs('store.install').length, 0, 'install e avvio sono un comando solo');
assert.deepEqual(landed, [['notebook', 'German'], ['chat', 'project:German']]);
assert.equal(sheet().open, false);
""")



def test_a_course_in_two_languages_asks_which_one_first() -> None:
    """La lingua del corso si sceglie prima del quaderno, col nome di ogni lingua scritto in
    lei; il quaderno nuovo prende il nome in quella lingua, e ``store.take`` la porta."""
    run_home(_HEAD + """
detail = course({ languages: [{ code: 'it', name: 'Italiano' }, { code: 'id', name: 'Bahasa Indonesia' }],
  new_notebook: 'Tedesco', new_notebooks: { it: 'Tedesco', id: 'Jerman' } });
const lang = (code) => sheet().querySelector(`[data-store-language="${code}"]`);
await app.storeRoom.take(COURSE);
await until(() => sheet().open && lang('id'));
assert.ok(text(sheet()).includes(S.language.title));
assert.equal(text(lang('id')), 'Bahasa Indonesia');
assert.equal(where('new'), null, 'prima la lingua, poi il quaderno');
lang('id').click();
await until(() => where('new'));
assert.equal(text(where('new')), `${S.where.newNamed.replace('{name}', 'Jerman')}${S.where.newSub}`);
where('new').click();
await until(() => landed.length === 2);
assert.deepEqual(rpcs('store.take').map((m) => m.params),
  [{ id: COURSE, lang: 'en', language: 'id', new: true }]);

// Chiesto da dentro un quaderno (la scheda di Jenny in chat): la lingua, poi
// sempre un quaderno nuovo, mai quello dove si era.
landed.length = 0;
await app.storeRoom.take(COURSE, { notebook: 'orto' });
await until(() => lang('it'));
lang('it').click();
await until(() => where('new'));
assert.equal(where('orto'), null);
where('new').click();
await until(() => landed.length === 2);
assert.deepEqual(rpcs('store.take')[1].params, { id: COURSE, lang: 'en', language: 'it', new: true });
""")


def test_a_refusal_says_why_and_lands_nowhere() -> None:
    run_home(_HEAD + """
const { rpcFailed, toasts } = await import('./boot.mjs');
rpcAnswers['store.take'] = () => rpcFailed('conflict');
await app.storeRoom.take(COURSE);
await until(() => where('new'));
where('new').click();
await until(() => toasts().length > 0);
assert.ok(toasts().some((t) => t.includes(S.failed)));
assert.equal(landed.length, 0);
""")


def test_the_course_button_follows_its_state() -> None:
    run_home(_HEAD + """
const big = () => sheet().querySelector('.home-store-big');
await app.storeRoom.openItem(COURSE);
await until(() => big());
assert.equal(text(big()), S.begin);
// Di cosa e' fatto non interessa; dove va a finire si'.
assert.equal(sheet().querySelector('.home-store-facts'), null);
assert.equal(text(sheet().querySelector('.home-store-under')), S.underNotebook);

// Un corso gia' preso altrove non e' «installato»: si comincia, come prima.
detail = course({ state: 'installed', notebooks: [{ name: 'orto', has: false }] });
await app.storeRoom.openItem(COURSE);
await until(() => text(big()) === S.begin);
assert.ok(!text(sheet()).includes(S.state.installed), 'niente pillola «Installata»');

// Corre gia' in un quaderno: «Continua» porta li', e sotto si avvia altrove.
detail = course({ state: 'installed',
  notebooks: [{ name: 'German', has: true }, { name: 'orto', has: false }] });
await app.storeRoom.openItem(COURSE);
await until(() => text(big()) === S.continue.replace('{name}', 'German'));
assert.equal(text(sheet().querySelector('.home-store-second')), S.beginElsewhere);
big().click();
await until(() => landed.length === 2);
assert.deepEqual(landed[0], ['notebook', 'German']);
assert.equal(rpcs('store.take').length, 0, 'continuare non avvia niente');

// Nel foglio «Dove» il quaderno dove corre porta li', senza riavviare.
landed.length = 0;
await app.storeRoom.take(COURSE);
await until(() => where('German'));
assert.equal(where('German').disabled, false);
where('German').click();
await until(() => landed.length === 2);
assert.equal(rpcs('store.take').length, 0);
""")


def test_a_piece_of_a_course_has_no_shelf_and_leads_to_the_course() -> None:
    run_home(_HEAD + """
app.openStore();
await until(() => rpcs('store.list').length && $('home-store-body').querySelector('.home-store-hero, .home-store-wide'));
const shown = text($('home-store-body'));
assert.ok(shown.includes('German course'), shown);
assert.ok(!shown.includes('German A1'), 'l app del corso non ha uno scaffale suo');
assert.equal(app.storeRoom.newCount(), 1);

await app.storeRoom.openItem('jenny.tedesco');
await until(() => sheet().open && sheet().querySelector('h2'));
assert.equal(text(sheet().querySelector('h2')), 'German course', 'la scheda e quella del corso');
""")


def test_the_course_app_opened_from_outside_offers_the_course() -> None:
    run_home(_HEAD + """
routes['/api/webui/apps'] = { apps: [{ slug: 'tedesco', name: 'German A1', icon: '', has_screen: true,
  per_notebook: true, notebooks: [], part_of: COURSE }] };
const actions = app.appsActions();
await actions.source.loadJennyApps();
await actions.openApp('tedesco');
await until(() => sheet().open && where('new'));
assert.equal(actions.isAppOpen(), false, 'niente schermo vuoto');
""")


_SHELVES = """
const tool = { id: 'jenny.spese', kind: 'app', lives: 'general', title: 'Trip expenses', summary: 'Splits',
  state: 'installed' };
const learn = { id: 'jenny.colloquio', kind: 'skill', lives: 'general', title: 'Interview', summary: 'Asks',
  state: 'available' };
const loose = { id: 'jenny.irriga', kind: 'app', lives: 'notebook', title: 'Watering', summary: 'Plants',
  state: 'available', folder: 'irriga' };
rpcAnswers['store.list'] = () => ({ ok: true, items: [course(), appPiece, tool, learn, loose] });
rpcAnswers['store.installed'] = () => ({ ok: true, items: [
  { id: 'jenny.spese', kind: 'app', folder: 'spese', title: 'Trip expenses', origin: 'bottega' }] });
const heads = () => [...$('home-store-body').querySelectorAll('.home-store-head > span')].map(text);
"""


def test_the_shelves_say_what_you_get() -> None:
    run_home(_HEAD + _SHELVES + """
app.openStore();
await until(() => heads().length);
// Il corso e' il pezzo in vetrina; sotto, uno scaffale per esito.
assert.deepEqual(heads(), [S.shelf.tools, S.shelf.learn, S.shelf.notebook]);
const chips = [...$('home-store-body').querySelectorAll('.home-store-chip')].map(text);
assert.deepEqual(chips, [S.shelf.all, S.shelf.ready, S.shelf.tools, S.shelf.learn, S.shelf.notebook]);
assert.ok(!text($('home-store-body')).includes('German A1'), 'l app del corso sta nel corso');

// «Già tue»: solo le cose generali, e lo scaffale di quaderno non c'e'.
$('home-store-body').querySelectorAll('.home-store-side')[1].click();
await until(() => heads().length === 1);
assert.deepEqual(heads(), [S.shelf.tools]);
""")


def test_a_piece_of_a_notebook_is_added_to_one_never_installed() -> None:
    run_home(_HEAD + _SHELVES + """
const big = () => sheet().querySelector('.home-store-big');
detail = { ...loose, description: 'Waters.', notebooks: [{ name: 'orto', has: false }], new_notebook: 'Watering' };
rpcAnswers['store.get'] = () => ({ ok: true, item: detail });
await app.storeRoom.openItem('jenny.irriga');
await until(() => big());
assert.equal(text(big()), S.add);
assert.equal(text(sheet().querySelector('.home-store-under')), S.underNotebook);
big().click();
await until(() => where('orto'));
assert.equal(text(where('new')), `${S.where.newNamed.replace('{name}', 'Watering')}${S.where.newSubPiece}`);
where('orto').click();
await until(() => landed.length === 2);
assert.deepEqual(rpcs('store.take')[0].params, { id: 'jenny.irriga', lang: 'en', notebook: 'orto' });
assert.equal(rpcs('store.install').length, 0, 'una cosa di quaderno non si installa');

// Ora c'e': «Continua in orto», e sotto per un altro quaderno.
landed.length = 0;
detail = { ...detail, state: 'installed', notebooks: [{ name: 'orto', has: true }] };
await app.storeRoom.openItem('jenny.irriga');
await until(() => text(big()) === S.continue.replace('{name}', 'orto'));
assert.equal(text(sheet().querySelector('.home-store-second')), S.addElsewhere);
assert.ok(!text(sheet()).includes(S.state.installed));
""")


def test_the_chat_card_in_a_notebook_starts_a_new_one() -> None:
    """La scheda di Jenny dentro un quaderno: un quaderno pronto non entra li', il
    foglio offre il quaderno nuovo."""
    run_home(_HEAD + """
detail = course({ notebooks: [{ name: 'orto', has: false }] });
delete app.openNotebook;
delete app.openChatOver;
await app.switchConversation('project:orto');
await until(() => app.currentKey() === 'project:orto');
window.dispatchEvent(new CustomEvent('jenny:store-take', { detail: { id: COURSE } }));
await until(() => sheet().open && where('new'));
assert.equal(where('orto'), null);
assert.equal(rpcs('store.take').length, 0, 'niente parte senza il tocco');
""")


def test_a_course_with_an_old_part_says_update_and_still_leads_to_its_notebook() -> None:
    run_home(_HEAD + """
const big = () => sheet().querySelector('.home-store-big');
rpcAnswers['store.update'] = () => ({ ok: true, item: null, updated: ['jenny.tedesco'] });
detail = course({ state: 'update',
  notebooks: [{ name: 'German', has: true }] });
await app.storeRoom.openItem(COURSE);
await until(() => text(big()) === S.update);
assert.equal(text(sheet().querySelector('.home-store-second')),
             S.continue.replace('{name}', 'German'));
big().click();
await until(() => rpcs('store.update').length === 1);
assert.deepEqual(rpcs('store.update')[0].params, { id: COURSE });
""")


def test_a_piece_in_an_older_format_asks_nothing_and_says_it_waits() -> None:
    run_home(_HEAD + """
// La vetrina ha ancora la versione di prima, e il pezzo si seguirebbe in due lingue: il
// tasto e' spento e nessuno chiede la lingua.
detail = course({ outdated: true,
  languages: [{ code: 'en', name: 'English' }, { code: 'it', name: 'Italiano' }] });
await app.storeRoom.openItem(COURSE);
await until(() => sheet().open && sheet().querySelector('.home-store-big'));
const key = sheet().querySelector('.home-store-big');
assert.equal(text(key), S.outdated);
assert.equal(key.disabled, true);
await app.storeRoom.take(COURSE);
assert.equal(sheet().querySelector('[data-store-language]'), null, 'niente domanda sulla lingua');
assert.equal(rpcs('store.take').length, 0);
// Dove gira gia', ci si torna.
detail = course({ outdated: true, notebooks: [{ name: 'German', has: true }] });
await app.storeRoom.openItem(COURSE);
await until(() => text(sheet()).includes(S.continue.replace('{name}', 'German')));
""")


def test_a_skill_whose_header_cannot_be_read_says_so_instead_of_just_failing() -> None:
    """L'interruttore rifiutato perché il frontmatter non è YAML ha la sua frase:
    «non ci sono riuscita» non diceva che c'è qualcosa da sistemare nella skill."""
    run_home(_HEAD + """
const { rpcFailed, toasts } = await import('./boot.mjs');
const skill = { kind: 'skill', folder: 'orto', title: 'Orto', disabled: false };
rpcAnswers['store.toggle'] = () => rpcFailed('skill_unreadable');
await app.storeRoom._toggle(skill);
await until(() => toasts().length > 0);
assert.ok(toasts().some((t) => t.includes(S.error.skill_unreadable)), toasts().join(' | '));

rpcAnswers['store.toggle'] = () => rpcFailed('bad_request');
await app.storeRoom._toggle(skill);
await until(() => toasts().some((t) => t.includes(S.failed)));
""")


def test_the_sheet_links_the_code_of_the_piece() -> None:
    """Dall'indice 18 la scheda dice da quale commit viene il pezzo e apre il codice fuori;
    un link che non è github.com non si disegna, e senza ``source`` non c'è la riga."""
    run_home(_HEAD + """
const opened = [];
window.open = (url) => { opened.push(url); return null; };
const URL_ = 'https://github.com/flagdizero/jenny-store/tree/0123456789abcdef0123456789abcdef01234567/catalog/jenny.corso-tedesco';
const codeRow = () => sheet().querySelector('.home-store-fact.is-link');

detail = course({ source: { url: URL_, commit: '0123456' } });
await app.storeRoom.openItem(COURSE);
await until(() => sheet().open && codeRow());
assert.equal(text(codeRow()), `${S.fact.source}${S.fact.sourceSub.replace('{commit}', '0123456')}`);
codeRow().click();
assert.deepEqual(opened, [URL_]);

detail = course({ source: { url: 'https://evil.example/x', commit: '0123456' } });
await app.storeRoom.openItem(COURSE);
await until(() => sheet().open && sheet().querySelector('.home-store-desc'));
assert.equal(codeRow(), null);

detail = course();
await app.storeRoom.openItem(COURSE);
await until(() => sheet().open && sheet().querySelector('.home-store-desc'));
assert.equal(codeRow(), null);
""")


def test_ready_notebooks_are_rows_whatever_their_number_and_tools_stay_tiles() -> None:
    run_home(_HEAD + """
// Otto quaderni pronti (sopra i sei che prima facevano la griglia) in gruppi
// piccoli, e tre strumenti. Il primo dei quaderni va in vetrina.
const nb = (id, group) => ({ id, kind: 'app', lives: 'notebook', ready: true, title: id,
  summary: `${id} does it`, state: 'available', group });
const tool = (id) => ({ id, kind: 'app', lives: 'general', title: id, summary: '', state: 'available' });
const ready = [nb('hero', 'Learn'), nb('feel', 'Wellbeing'), nb('en', 'Learn'), nb('es', 'Learn'),
  nb('de', 'Learn'), nb('meals', 'Home'), nb('trip', 'Travel'), nb('films', 'Free time'),
  nb('study', 'Study')];
rpcAnswers['store.list'] = () => ({ ok: true, items: [...ready, tool('t1'), tool('t2'), tool('t3')] });
app.openStore();
const body = () => $('home-store-body');
await until(() => body().querySelector('.home-store-head.is-ready'));
const shelfAfter = (name) => body().querySelector(`.home-store-head.is-${name}`).nextElementSibling;
const readyShelf = shelfAfter('ready');
assert.equal(readyShelf.querySelectorAll('.home-store-tile').length, 0, 'niente quadratoni');
assert.equal(readyShelf.querySelectorAll('.home-store-wide').length, 8);
assert.ok(readyShelf.textContent.includes('feel does it'), 'la riga porta il riassunto');
// Solo il gruppo con almeno tre pezzi ha il titolo, e i pezzi senza titolo vengono prima.
const titles = [...readyShelf.querySelectorAll('.home-store-group')].map(text);
assert.deepEqual(titles, ['Learn']);
const order = [...readyShelf.querySelectorAll('.home-store-wide b')].map(text);
assert.deepEqual(order, ['feel', 'meals', 'trip', 'films', 'study', 'en', 'es', 'de']);
// Gli strumenti restano una fila di tessere.
const tools = shelfAfter('tools');
assert.ok(tools.classList.contains('home-store-shelf'));
assert.equal(tools.querySelectorAll('.home-store-tile').length, 3);
""")
