"""Il tasto del composer nella casa vera: un tasto, un foglio, un modo alla volta.

Piano e la linea avevano ognuno il suo tasto nel campo, e la sola lettura e i
comandi c'erano solo nell'officina. Qui si fissa cosa fa il tasto unico
(``home-compose-menu.js``): quali righe ha il foglio secondo dove si scrive, che
la sola lettura viaggi nel messaggio e sia della conversazione, che due modi non
restino accesi insieme, e che un comando toccato parta come se lo avessi scritto.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, sent, rpcAnswers, routes, locales, $ } from './boot.mjs';
const C = locales.en.home.compose;
const COMMANDS = [
  { command: '/new', title: 'New chat', description: '', icon: 'message-plus', arg_hint: '', scope: 'any' },
  { command: '/stop', title: 'Stop', description: '', icon: 'player-stop', arg_hint: '', scope: 'any' },
  { command: '/model', title: 'Model', description: '', icon: 'cpu', arg_hint: '[name]', scope: 'personal' },
  { command: '/dream', title: 'Tidy up here now', description: '', icon: 'sparkles', arg_hint: '', scope: 'any' },
  { command: '/skill', title: 'Skills', description: '', icon: 'book-2', arg_hint: '<name>', scope: 'personal' },
  { command: '/history', title: 'History', description: '', icon: 'history', arg_hint: '[n]', scope: 'any' },
];
routes['/api/webui/commands'] = { commands: COMMANDS };
const PEER = { id: 'work', name: 'Work', kind: 'jenny', has_secret: true };
const LINE = { lid: 'l1', peer: 'work', name: 'Work', place: '', state: 'open', items: [] };
const messages = () => sent.filter((x) => x.type === 'message');
const key = () => document.querySelector('.home-compose-key');
const sheet = () => $('home-compose-sheet');
const row = (name) => sheet().querySelector(`[data-compose-action="${name}"]`);
const actions = () => [...sheet().querySelectorAll('[data-compose-action]')].map((n) => n.dataset.composeAction);
const field = () => $('home-input').closest('.home-field');
const hint = () => document.querySelector('.home-compose-hint');
const say = (text) => { $('home-input').value = text; $('home-send').click(); return messages().at(-1); };
const openMenu = () => { key().click(); assert.ok(sheet().open, 'il foglio si apre'); };
"""

_BOOT = _HEAD + """
const app = await boot();
await tick(30);
const toNotebook = async () => { await app.switchConversation('project:orto'); await tick(40); };
const toPersonal = async () => { await app.switchConversation(null); await tick(40); };
"""


def test_one_key_and_a_sheet_that_shows_only_what_holds_here() -> None:
    run_home(_BOOT + """
assert.equal(document.querySelectorAll('.home-compose-key').length, 1, 'un tasto solo nel campo');
assert.equal(document.querySelector('.home-plan-toggle, .home-line-toggle'), null,
  'Piano e la linea non hanno piu\\' un tasto loro');
assert.equal(key().dataset.mode, '');
assert.equal(key().getAttribute('aria-label'), C.key);
// La chat di sempre, senza piani e senza un'altra Jenny: sola lettura e comandi.
openMenu();
assert.deepEqual(actions(), ['readonly', 'commands']);
assert.equal(row('readonly').getAttribute('role'), 'switch');
assert.equal(row('readonly').getAttribute('aria-checked'), 'false');
assert.equal(row('readonly').querySelector('button'), null, 'nessun bottone dentro un bottone');
app.composeMenu.close();
// In un quaderno c'e' anche Piano.
await toNotebook();
openMenu();
assert.deepEqual(actions(), ['plan', 'readonly', 'commands']);
""")


def test_read_only_travels_in_the_message_and_says_so() -> None:
    run_home(_BOOT + """
assert.equal(say('hello').readonly, undefined, 'spenta, il messaggio parte normale');
openMenu();
row('readonly').click();
assert.equal(sheet().open, false, 'scelto il modo, il foglio si chiude');
// Tre segnali: il tasto, la riga sopra il campo, il campo e la freccia.
assert.equal(key().dataset.mode, 'readonly');
assert.ok(key().querySelector('.ti-lock'));
assert.equal(key().getAttribute('aria-label'), C.keyReadonly);
assert.equal(hint().hidden, false);
assert.match(hint().textContent, /nothing changes/);
assert.ok(field().classList.contains('is-readonly'));
assert.ok($('home-send').classList.contains('is-readonly'));
assert.equal($('home-input').placeholder, C.placeholderReadonly);
assert.equal(say('what is on the page?').readonly, true);
assert.equal(say('and below?').readonly, true, 'resta accesa per questa chat');
// Il foglio la mostra accesa.
openMenu();
assert.equal(row('readonly').getAttribute('aria-checked'), 'true');
assert.ok(row('readonly').querySelector('.home-switch.is-on'));
app.composeMenu.close();
// «Esci» sulla riga la spegne.
hint().querySelector('[data-compose-action="exit-readonly"]').click();
assert.equal(key().dataset.mode, '');
assert.equal(hint().hidden, true);
assert.equal(field().classList.contains('is-readonly'), false);
assert.notEqual($('home-input').placeholder, C.placeholderReadonly);
assert.equal(say('write it down').readonly, undefined);
""")


def test_read_only_belongs_to_the_conversation() -> None:
    run_home(_BOOT + """
app.composeMenu.setReadonly(true);
assert.equal(say('one').readonly, true);
await toNotebook();
assert.equal(key().dataset.mode, '', 'il quaderno parte scrivibile');
assert.equal(hint().hidden, true);
assert.equal(say('two').readonly, undefined);
await toPersonal();
assert.equal(key().dataset.mode, 'readonly', 'la chat di sempre resta come l\\'avevi lasciata');
assert.equal(say('three').readonly, true);
""")


def test_one_mode_at_a_time() -> None:
    run_home(_BOOT + """
await toNotebook();
// Sola lettura accesa, poi Piano: la sola lettura gli lascia il posto.
app.composeMenu.setReadonly(true);
openMenu();
row('plan').click();
assert.equal(key().dataset.mode, 'plan');
assert.ok(key().querySelector('.ti-list-check'));
assert.equal(hint().hidden, true, 'una riga sola sopra il campo');
assert.equal(document.querySelector('.home-plan-hint').hidden, false);
assert.equal(field().classList.contains('is-readonly'), false);
let msg = say('rebuild the wiki');
assert.equal(msg.plan, true);
assert.equal(msg.readonly, undefined);
// Piano si lascia dalla sua riga, finche' non e' partito niente.
rpcAnswers['plan.cancel_drafting'] = () => ({ ok: true });
app.plan.toggle();
await tick(40);
assert.equal(app.plan.isOn(), false);
// Piano acceso, poi sola lettura: Piano si spegne.
openMenu();
row('plan').click();
assert.equal(app.plan.isOn(), true);
document.querySelector('.home-plan-hint [data-plan-action="exit-plan"]').click();
assert.equal(app.plan.isOn(), false, '«Esci» sulla riga del piano lo spegne');
openMenu();
row('plan').click();
openMenu();
row('readonly').click();
assert.equal(app.plan.isOn(), false);
assert.equal(key().dataset.mode, 'readonly');
msg = say('just look');
assert.equal(msg.readonly, true);
assert.equal(msg.plan, undefined);
// Piano acceso da un'altra via (qui il gateway che pianifica gia').
app.plan._setToggle(true);
assert.equal(key().dataset.mode, 'plan');
assert.equal(app.composeMenu.readonly, false, 'la sola lettura non resta accesa sotto');
""")


def test_commands_come_from_the_gateway_and_a_tap_sends_one() -> None:
    run_home(_BOOT + """
import { calls } from './boot.mjs';
openMenu();
row('commands').click();
await until(() => sheet().querySelector('[data-compose-command]'), { msg: 'i comandi non sono arrivati' });
const listed = () => [...sheet().querySelectorAll('[data-compose-command]')].map((n) => n.dataset.composeCommand);
assert.deepEqual(listed(), ['/new', '/dream', '/skill', '/history'], '«ferma» e il modello non stanno nell\\'elenco');
assert.ok(calls.some((c) => c.startsWith('/api/webui/commands?key=')), 'l\\'elenco e\\' di questa conversazione');
// Il nome in parole, il comando accanto.
const dream = sheet().querySelector('[data-compose-command="/dream"]');
assert.ok(dream.textContent.includes(locales.en.commands.dream.title), 'il nome viene dai file di lingua');
assert.equal(dream.querySelector('.home-compose-cmd').textContent, '/dream');
dream.click();
assert.equal(sheet().open, false);
assert.equal(messages().at(-1).content, '/dream');
// Uno che vuole un argomento va nel campo, da finire a mano.
const before = messages().length;
openMenu();
row('commands').click();
await until(() => sheet().querySelector('[data-compose-command="/skill"]'));
sheet().querySelector('[data-compose-command="/skill"]').click();
assert.equal($('home-input').value, '/skill ');
assert.equal(messages().length, before, 'non parte da solo');
// Un argomento facoltativo non ferma il comando.
openMenu();
row('commands').click();
await until(() => sheet().querySelector('[data-compose-command="/history"]'));
$('home-input').value = '';
sheet().querySelector('[data-compose-command="/history"]').click();
assert.equal(messages().at(-1).content, '/history');
""")


def test_a_slash_in_the_field_opens_the_same_list() -> None:
    run_home(_BOOT + """
const input = $('home-input');
input.value = '/';
input.dispatchEvent(new Event('input', { bubbles: true }));
await until(() => sheet().open && sheet().querySelector('[data-compose-command]'),
  { msg: 'lo «/» non ha aperto i comandi' });
sheet().querySelector('[data-compose-command="/new"]').click();
assert.equal(messages().at(-1).content, '/new');
assert.equal(input.value, '', 'lo «/» che ha aperto il foglio non resta nel campo');
// Solo come primo e unico carattere: una frase con una barra dentro non lo apre.
input.value = 'a/';
input.dispatchEvent(new Event('input', { bubbles: true }));
await tick(20);
assert.equal(sheet().open, false);
""")


def test_the_other_jenny_is_a_row_and_an_open_line_takes_the_key() -> None:
    run_home(_HEAD + """
rpcAnswers['peer.line.status'] = () => ({ enabled: true, peers: [PEER], line: null });
const app = await boot();
await until(() => app.line.available(), { msg: 'la collegata non e\\' arrivata' });
openMenu();
assert.deepEqual(actions(), ['readonly', 'line', 'commands']);
assert.match(row('line').textContent, /Work/);
row('line').click();
assert.equal(sheet().open, false);
await until(() => $('home-line-sheet').open, { msg: '«Con chi parli» non si e\\' aperto' });
$('home-line-sheet').close();
// A linea aperta il tasto e' della linea, e porta dritto a «Con chi parli».
rpcAnswers['peer.line.open'] = () => ({ enabled: true, peers: [PEER], line: LINE });
rpcAnswers['peer.line.status'] = () => ({ enabled: true, peers: [PEER], line: LINE });
await app.line.open('work', '');
await until(() => app.line.isOpenHere());
assert.equal(key().dataset.mode, 'line');
key().click();
await until(() => $('home-line-sheet').open);
assert.equal(sheet().open, false, 'niente menu sopra la linea');
""")
