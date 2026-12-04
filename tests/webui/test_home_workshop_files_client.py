"""«File» nella stanza dell'officina: la cartella di Jenny, sulla casa vera.

``home-workshop-files.js`` sulle rotte ``/api/workspace/*``. Qui si fissa
che i file di servizio non si elenchino, che Indietro risalga una cartella alla
volta, che un testo si apra in lettura e «Modifica» lo salvi con la base letta
(così un cambio di Jenny nel frattempo è un rifiuto, non una sovrascrittura), e
che un testo modificato non si butti senza chiedere.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, sent, calls, rpcAnswers, rpcFailed, routes, hooks, ok, failed, locales, toasts, $ } from './boot.mjs';
const W = locales.en.home.workshopRoom;
routes['/api/settings'] = { agent: { bot_name: 'Jenny', model: 'm1' }, providers: [], default_provider: null,
  version: {}, backup: {}, web_search: { enabled: true }, location: { enabled: false },
  home_network: { entries: [] }, power: { keep_awake: 'turns', modes: ['off', 'turns', 'always'] } };
routes['/api/settings/ssh'] = { enabled: false, hosts: [], credentials_lost: [] };
routes['/api/telegram/status'] = { enabled: false, configured: false, paired: false };
rpcAnswers['remote.status'] = () => ({ enabled: false, listening: false, peers: [] });
const dir = (name) => ({ name, type: 'directory', size: null, modified: 1790000000, extension: null, internal: false });
const file = (name, size = 2100, internal = false) => ({
  name, type: 'file', size, modified: 1790000000, extension: '.' + name.split('.').pop(), internal });
const TREE = {
  '': [file('USER.md'), dir('skills'), file('config.json', 900, true), dir('memory'), file('SOUL.md'), file('photo.png', 80000)],
  'skills': [dir('monthly-invoice')],
  'skills/monthly-invoice': [file('SKILL.md')],
};
const TEXT = { 'SOUL.md': 'Be kind.\\n', 'skills/monthly-invoice/SKILL.md': '# Monthly invoice\\n' };
hooks.fetch = (u) => {
  const path = u.searchParams.get('path') || '';
  if (u.pathname === '/api/workspace/list') return TREE[path] ? ok({ items: TREE[path], path }) : failed(404);
  if (u.pathname === '/api/workspace/read') return path in TEXT ? ok({ content: TEXT[path] }) : failed(415);
  return undefined;
};
const app = await boot();
await tick(30);
const body = () => $('home-workshop-body');
const item = (name) => body().querySelector(`[data-files-item="${name}"]`);
const names = () => [...body().querySelectorAll('[data-files-item]')].map((n) => n.dataset.filesItem);
const key = (name) => body().querySelector(`[data-files="${name}"]`);
const head = () => document.querySelector('.home-path-here')?.textContent.trim();
const openFiles = async () => {
  $('home-workshop').click();
  await until(() => body().querySelector('[data-workshop="files"]'));
  body().querySelector('[data-workshop="files"]').click();
  await until(() => item('SOUL.md'), { msg: 'la cartella non e\\' arrivata' });
};
const openSkill = async () => {
  item('skills').click();
  await until(() => item('monthly-invoice'));
  item('monthly-invoice').click();
  await until(() => item('SKILL.md'));
  item('SKILL.md').click();
  await until(() => body().querySelector('.home-workshop-view'), { msg: 'il file non si e\\' aperto' });
};
"""


def test_folders_first_and_no_service_files() -> None:
    run_home(_HEAD + """
await openFiles();
assert.equal(head(), W.files.title);
assert.deepEqual(names(), ['memory', 'skills', 'photo.png', 'SOUL.md', 'USER.md']);
assert.equal(item('config.json'), null, 'la configurazione non si elenca');
assert.ok(item('SOUL.md').textContent.includes('2 kB'));
assert.ok(body().textContent.includes(W.files.rootNote));
// Una cartella dentro l'altra, e Indietro ne risale una alla volta.
item('skills').click();
await until(() => item('monthly-invoice'));
assert.equal(head(), 'skills');
item('monthly-invoice').click();
await until(() => item('SKILL.md'));
assert.equal(head(), 'monthly-invoice');
app.handleHardwareBack();
await until(() => item('monthly-invoice'));
assert.equal(head(), 'skills');
app.handleHardwareBack();
await until(() => item('SOUL.md'));
app.handleHardwareBack();
await until(() => body().querySelector('[data-workshop="files"]'), { msg: 'dalla radice si torna all\\'indice' });
assert.equal(head(), W.title);
""")


def test_the_crumbs_say_where_you_are_and_take_you_back() -> None:
    run_home(_HEAD + """
await openFiles();
await openSkill();
const crumbs = body().querySelector('.home-workshop-crumbs');
assert.equal(crumbs.querySelector('b').textContent, 'SKILL.md');
assert.deepEqual([...crumbs.querySelectorAll('[data-files-crumb]')].map((b) => b.dataset.filesCrumb),
  ['', 'skills', 'skills/monthly-invoice']);
crumbs.querySelector('[data-files-crumb="skills"]').click();
await until(() => item('monthly-invoice'));
assert.equal(head(), 'skills');
""")


def test_a_text_opens_to_read_and_edit_saves_on_what_was_read() -> None:
    run_home(_HEAD + """
const written = [];
rpcAnswers['workspace.write'] = (p) => { written.push(p); return { ok: true }; };
await openFiles();
await openSkill();
assert.equal(head(), 'SKILL.md');
assert.equal(body().querySelector('.home-workshop-view').textContent, '# Monthly invoice\\n');
assert.equal(body().querySelector('textarea'), null, 'si apre in lettura');
key('edit').click();
const area = body().querySelector('textarea.home-workshop-edit');
assert.equal(area.value, '# Monthly invoice\\n');
assert.equal(key('save').disabled, true, 'niente da salvare finche\\' non cambi');
area.value = '# Monthly invoice\\n\\n1. Read the timesheet.\\n';
area.dispatchEvent(new Event('input', { bubbles: true }));
assert.equal(key('save').disabled, false);
key('save').click();
await until(() => body().querySelector('.home-workshop-view'), { msg: 'salvato, torna in lettura' });
assert.deepEqual(written, [{ path: 'skills/monthly-invoice/SKILL.md',
  content: '# Monthly invoice\\n\\n1. Read the timesheet.\\n', base: '# Monthly invoice\\n' }]);
assert.ok(body().querySelector('.home-workshop-view').textContent.includes('timesheet'));
assert.ok(toasts().includes(W.files.saved));
// Il salvataggio dopo parte da quel che c'e' adesso sul disco.
key('edit').click();
const again = body().querySelector('textarea');
again.value = 'x';
again.dispatchEvent(new Event('input', { bubbles: true }));
key('save').click();
await until(() => written.length === 2);
assert.equal(written[1].base, '# Monthly invoice\\n\\n1. Read the timesheet.\\n');
""")


def test_a_change_underneath_is_refused_and_the_text_stays() -> None:
    run_home(_HEAD + """
rpcAnswers['workspace.write'] = () => rpcFailed('conflict', 'changed on disk');
await openFiles();
await openSkill();
key('edit').click();
const area = body().querySelector('textarea');
area.value = 'mine';
area.dispatchEvent(new Event('input', { bubbles: true }));
key('save').click();
await until(() => toasts().includes(locales.en.workspace.changedOnDisk), { msg: 'il rifiuto non e\\' stato detto' });
assert.equal(body().querySelector('textarea').value, 'mine', 'quel che hai scritto resta nel campo');
assert.equal(key('save').disabled, false);
""")


def test_an_edited_text_is_not_dropped_without_asking() -> None:
    run_home(_HEAD + """
await openFiles();
await openSkill();
key('edit').click();
const area = body().querySelector('textarea');
area.value = 'half a thought';
area.dispatchEvent(new Event('input', { bubbles: true }));
// Indietro chiede; «no» lascia tutto com'e'.
app.handleHardwareBack();
const dialog = $('oc-confirm-dialog');
await until(() => dialog.open, { msg: 'nessuna domanda' });
assert.ok(dialog.textContent.includes('unsaved changes'));
$('oc-confirm-cancel').click();
await until(() => !dialog.open);
assert.equal(body().querySelector('textarea').value, 'half a thought');
// Senza modifiche, Annulla e Indietro non chiedono niente.
body().querySelector('textarea').value = '# Monthly invoice\\n';
body().querySelector('textarea').dispatchEvent(new Event('input', { bubbles: true }));
key('cancel').click();
await until(() => body().querySelector('.home-workshop-view'));
assert.equal(dialog.open, false);
// E «sì» lo butta: si torna alla cartella.
key('edit').click();
body().querySelector('textarea').value = 'again';
body().querySelector('textarea').dispatchEvent(new Event('input', { bubbles: true }));
app.handleHardwareBack();
await until(() => dialog.open);
$('oc-confirm-ok').click();
await until(() => item('SKILL.md'), { msg: 'il file non si e\\' chiuso' });
""")


def test_no_way_out_drops_an_edited_text_without_asking() -> None:
    """Indietro e le briciole chiedevano; la radice del percorso («Officina»
    nella testa) e un cambio di stanza no, e il testo spariva."""
    run_home(_HEAD + """
await openFiles();
await openSkill();
const dialog = $('oc-confirm-dialog');
const type = (text) => {
  key('edit').click();
  const area = body().querySelector('textarea');
  area.value = text;
  area.dispatchEvent(new Event('input', { bubbles: true }));
};
const answer = async (id) => {
  await until(() => dialog.open, { msg: 'nessuna domanda' });
  $(id).click();
  await until(() => !dialog.open);
};
type('half a thought');
// La radice del percorso.
app.goToPathRoot();
await answer('oc-confirm-cancel');
assert.equal(app.workshopRoom.view, 'file');
assert.equal(body().querySelector('textarea').value, 'half a thought');
// Un'altra stanza: un link nel filo, una notifica.
assert.equal(app._setView('jenny'), false);
await answer('oc-confirm-cancel');
assert.equal(app.view, 'workshop');
assert.equal(body().querySelector('textarea').value, 'half a thought');
// «Sì» alla radice porta all'indice.
app.goToPathRoot();
await answer('oc-confirm-ok');
await until(() => app.workshopRoom.view === 'index');
// E «sì» al cambio di stanza cambia stanza.
body().querySelector('[data-workshop="files"]').click();
await until(() => item('SOUL.md'));
await openSkill();
type('again');
app._setView('jenny');
await answer('oc-confirm-ok');
await until(() => app.view === 'jenny', { msg: 'la stanza non e\\' cambiata' });
// Un file aperto ma non toccato non ferma nessuno.
$('home-workshop').click();
await until(() => body().querySelector('[data-workshop="files"]'));
body().querySelector('[data-workshop="files"]').click();
await until(() => item('SOUL.md'));
await openSkill();
key('edit').click();
assert.equal(app._setView('jenny'), true);
assert.equal(dialog.open, false);
""")


def test_what_is_not_text_goes_to_the_system_app() -> None:
    run_home(_HEAD + """
const opened = [];
const shared = [];
window.JennyNative = { openFile: async (p) => { opened.push(p); return true; },
  shareFile: async (p) => { shared.push(p); return true; } };
await openFiles();
item('photo.png').click();
await until(() => opened.length === 1);
assert.deepEqual(opened, ['photo.png']);
assert.ok(!calls.some((c) => c.startsWith('/api/workspace/read?path=photo.png')), 'un\\'immagine non si legge come testo');
assert.ok(item('photo.png'), 'l\\'elenco resta dov\\'e\\'');
// Un file che il server trova binario (415) fa la stessa strada.
item('USER.md').click();
await until(() => opened.length === 2);
assert.equal(opened[1], 'USER.md');
// «Condividi» passa dal ponte nativo.
item('SOUL.md').click();
await until(() => key('share'));
key('share').click();
await until(() => shared.length === 1);
assert.deepEqual(shared, ['SOUL.md']);
""")


_GESTURES = """
const more = (name) => body().querySelector(`[data-files-more="${name}"]`);
const sheet = () => $('home-workshop-sheet');
const act = (what) => sheet().querySelector(`[data-files-do="${what}"]`);
const nameDialog = () => $('home-files-name-dialog');
const typeName = (value) => {
  const input = nameDialog().querySelector('#home-files-name');
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
};
const nameError = () => nameDialog()?.querySelector('#home-files-name-error');
const okName = () => nameDialog().querySelector('[data-form-ok]').click();
const rpcs = (m) => sent.filter((x) => x.type === 'rpc' && x.method === m);
"""


def test_rename_changes_the_name_in_place_and_never_overwrites() -> None:
    run_home(_HEAD + _GESTURES + """
rpcAnswers['workspace.rename'] = (p) => {
  if (p.new_path === 'taken-on-disk.md') return rpcFailed('name_taken');
  TREE[''] = TREE[''].map((i) => (i.name === 'SOUL.md' ? file('heart.md') : i));
  return { success: true };
};
await openFiles();
more('SOUL.md').click();
await until(() => sheet().open && act('rename'));
assert.ok(sheet().textContent.includes('SOUL.md'));
act('rename').click();
await until(() => nameDialog()?.open, { msg: 'nessun foglio per il nome' });
assert.equal(nameDialog().querySelector('#home-files-name').value, 'SOUL.md');

// Un nome che qui c'e' gia': lo dice sotto il campo, e non chiama nessuno.
typeName('user.md');
okName();
await until(() => !nameError().hidden);
assert.equal(nameError().textContent, W.files.nameTaken);
assert.equal(rpcs('workspace.rename').length, 0);
// Una barra sarebbe uno spostamento.
typeName('skills/heart.md');
okName();
await until(() => nameError().textContent === W.files.nameSlash);
assert.equal(rpcs('workspace.rename').length, 0);
// Il server che lo trova occupato dice la stessa frase.
typeName('taken-on-disk.md');
okName();
await until(() => rpcs('workspace.rename').length === 1 && !nameError().hidden);
assert.equal(nameError().textContent, W.files.nameTaken);

typeName('heart.md');
okName();
await until(() => item('heart.md'), { msg: 'l\\'elenco non si e\\' riletto' });
assert.deepEqual(rpcs('workspace.rename').at(-1).params, { old_path: 'SOUL.md', new_path: 'heart.md' });
assert.equal(item('SOUL.md'), null);
""")


def test_delete_always_asks_and_says_what_a_folder_holds() -> None:
    run_home(_HEAD + _GESTURES + """
rpcAnswers['workspace.delete'] = (p) => {
  TREE[''] = TREE[''].filter((i) => i.name !== p.path);
  return { success: true };
};
const dialog = $('oc-confirm-dialog');
await openFiles();

more('skills').click();
await until(() => sheet().open && act('delete'));
act('delete').click();
await until(() => dialog.open, { msg: 'elimina senza chiedere' });
assert.ok(dialog.textContent.includes('“skills”') && dialog.textContent.includes('Items inside: 1.'), dialog.textContent);
$('oc-confirm-cancel').click();
await until(() => !dialog.open);
assert.equal(rpcs('workspace.delete').length, 0);
assert.ok(item('skills'));

more('SOUL.md').click();
await until(() => sheet().open && act('delete'));
act('delete').click();
await until(() => dialog.open);
assert.ok(dialog.textContent.includes(W.files.deleteFile.replace('{name}', 'SOUL.md')));
$('oc-confirm-ok').click();
await until(() => !item('SOUL.md'), { msg: 'il file e\\' ancora in elenco' });
assert.deepEqual(rpcs('workspace.delete')[0].params, { path: 'SOUL.md' });
""")


def test_a_notebook_folder_offers_no_gesture_and_says_why() -> None:
    run_home(_HEAD + _GESTURES + """
TREE[''] = [...TREE[''], { ...dir('wikis'), held: true }];
await openFiles();
more('wikis').click();
await until(() => sheet().open);
assert.equal(act('rename'), null);
assert.equal(act('delete'), null);
assert.ok(sheet().textContent.includes(W.files.held));
""")


def test_a_new_folder_is_made_where_you_are() -> None:
    run_home(_HEAD + _GESTURES + """
const made = [];
const before = hooks.fetch;
hooks.fetch = (u) => {
  if (u.pathname === '/api/workspace/mkdir') {
    const path = u.searchParams.get('path');
    made.push(path);
    TREE['skills'] = [...TREE['skills'], dir(path.split('/').pop())];
    return ok({ success: true, path });
  }
  return before(u);
};
await openFiles();
item('skills').click();
await until(() => item('monthly-invoice'));
key('new-folder').click();
await until(() => nameDialog()?.open);
assert.ok(nameDialog().textContent.includes('workspace › skills'), nameDialog().textContent);
// Vuoto, o gia' preso: resta aperto e non crea niente.
okName();
await until(() => !nameError().hidden);
typeName('Monthly-Invoice');
okName();
await until(() => nameError().textContent === W.files.nameTaken);
assert.equal(made.length, 0);
typeName('yearly-report');
okName();
await until(() => item('yearly-report'), { msg: 'la cartella nuova non e\\' in elenco' });
assert.deepEqual(made, ['skills/yearly-report']);
""")


def test_an_empty_folder_still_offers_a_new_one() -> None:
    run_home(_HEAD + _GESTURES + """
TREE['memory'] = [];
await openFiles();
item('memory').click();
await until(() => key('new-folder') && !item('SOUL.md'));
assert.ok(body().textContent.includes(W.files.empty));
""")


def test_the_keys_sit_above_the_text_which_takes_the_rest_of_the_screen() -> None:
    """Sotto il testo i tasti finivano dietro Jenny, e fra loro e il fondo
    restava un terzo di schermo vuoto: ora stanno sopra, piccoli, e il testo
    scorre in quel che resta. Vale anche in modifica."""
    run_home(_HEAD + """
await openFiles();
await openSkill();
const before = (a, b) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
assert.equal(body().dataset.page, 'file');
const reader = body().querySelector('.home-workshop-reader');
assert.ok(reader.contains(body().querySelector('.home-workshop-view')), 'scorre l\\'involucro');
for (const name of ['edit', 'copy', 'share']) {
  assert.ok(before(key(name), reader), name + ' sta sotto il testo');
  assert.ok(key(name).classList.contains('home-key-btn'), name + ' non e\\' un tasto piccolo');
}
assert.equal(body().querySelector('.home-workshop-note'), null);
key('edit').click();
const area = body().querySelector('textarea');
assert.ok(before(key('save'), area) && before(key('cancel'), area));
assert.equal(key('save').disabled, true);
// Fuori dal file la pagina torna a scorrere intera.
key('cancel').click();
app.handleHardwareBack();
await until(() => item('SKILL.md'));
assert.equal(body().dataset.page, 'files');
""")
