"""«Officina» in casa: la stanza a indice e le sue pagine, sulla casa vera.

Quel che si regola di rado sta in una stanza della casa
(``home-workshop.js``). Qui si fissa che la porta in fondo a Impostazioni apra
la stanza, che l'indice dica lo stato di ogni cosa, che Indietro faccia un passo
alla volta, e che ogni tocco mandi quel che mandava prima: il web, un server
SSH, un indirizzo di casa, la CPU sveglia. E che «Posizione» stia da Jenny.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, sent, calls, rpcAnswers, rpcFailed, routes, hooks, ok, locales, toasts, $ } from './boot.mjs';
const W = locales.en.home.workshopRoom;
const S = locales.en.settings;
const HOST = { alias: 'nas', host: '192.168.1.20', port: 22, username: 'ada', description: 'the box in the hall',
  auth: 'key', has_key: true, has_password: false, pinned: false, public_key: 'ssh-ed25519 AAAAexample ada@jenny' };
let ssh = { enabled: true, hosts: [HOST], credentials_lost: [] };
routes['/api/settings'] = { agent: { bot_name: 'Jenny', model: 'm1' }, providers: [], default_provider: null,
  version: {}, backup: {}, web_search: { enabled: true }, location: { enabled: false },
  home_network: { entries: [{ entry: '192.168.1.30', address: '192.168.1.30', name: 'printer', single: true }] },
  power: { keep_awake: 'turns', modes: ['off', 'turns', 'always'] } };
routes['/api/settings/ssh'] = ssh;
routes['/api/telegram/status'] = { enabled: true, configured: true, paired: true, paired_username: 'ada' };
routes['/api/settings/power/diagnostics'] = { android: false };
rpcAnswers['remote.status'] = () => ({ enabled: false, listening: false, peers: [] });
const app = await boot();
await tick(30);
const body = () => $('home-workshop-body');
const row = (name) => body().querySelector(`[data-workshop="${name}"]`);
const rpcs = (m) => sent.filter((x) => x.type === 'rpc' && x.method === m);
const openRoom = async () => {
  $('home-workshop').click();
  await until(() => row('ssh')?.textContent.includes('1 server'), { msg: 'l\\'indice non ha letto i server' });
};
const head = () => document.querySelector('.home-path-here')?.textContent.trim();
"""


def test_the_door_opens_a_room_of_the_house() -> None:
    run_home(_HEAD + """
await openRoom();
assert.equal(app.view, 'workshop');
assert.equal(document.querySelector('.home-shell').dataset.view, 'workshop');
assert.equal(head(), W.title);
// Ogni riga dice il suo stato.
assert.match(row('telegram').textContent, /ada/);
assert.ok(row('remote').textContent.includes(S.remote.summaryOff));
assert.ok(row('ssh').textContent.includes('1 server'));
assert.ok(row('network').textContent.includes('1 address'));
assert.equal(row('web').querySelector('.home-switch').getAttribute('aria-checked'), 'true');
// Nessuna riga porta fuori dalla casa.
assert.equal(row('old'), null);
""")


def test_back_takes_one_step_at_a_time() -> None:
    run_home(_HEAD + """
await openRoom();
row('ssh').click();
assert.equal(app.workshopRoom.view, 'ssh');
assert.equal(head(), W.ssh.title);
assert.equal(document.querySelector('.home-path-root')?.textContent.trim(), W.title, 'Officina › Server SSH');
body().querySelector('[data-ssh-open="nas"]').click();
assert.equal(app.workshopRoom.view, 'sshHost');
assert.equal(head(), 'nas');
app.handleHardwareBack();
assert.equal(app.workshopRoom.view, 'ssh');
app.handleHardwareBack();
assert.equal(app.workshopRoom.view, 'index');
assert.equal(app.view, 'workshop');
app.handleHardwareBack();
assert.notEqual(app.view, 'workshop', 'dall\\'indice si esce dalla stanza');
// La radice del percorso porta all'indice, da dovunque.
await openRoom();
row('network').click();
app.goToPathRoot();
assert.equal(app.workshopRoom.view, 'index');
assert.equal(app.view, 'workshop');
""")


def test_the_web_switch_saves_and_goes_back_when_it_fails() -> None:
    run_home(_HEAD + """
await openRoom();
rpcAnswers['network.web_access'] = (p) => ({ web_search: { enabled: p.enabled }, requires_restart: true });
row('web').querySelector('.home-switch').click();
await until(() => rpcs('network.web_access').length === 1);
assert.deepEqual(rpcs('network.web_access')[0].params, { enabled: false });
await until(() => row('web').querySelector('.home-switch').getAttribute('aria-checked') === 'false');
// Rifiutato: torna com'era, e lo dice.
rpcAnswers['network.web_access'] = () => rpcFailed('unavailable', 'no');
row('web').click();
await until(() => toasts().includes(S.saveError));
assert.equal(row('web').querySelector('.home-switch').getAttribute('aria-checked'), 'false');
""")


def test_a_server_shows_its_two_steps_and_its_actions() -> None:
    run_home(_HEAD + """
await openRoom();
row('ssh').click();
const line = body().querySelector('[data-ssh-open="nas"]');
assert.match(line.textContent, /ada@192\\.168\\.1\\.20:22/);
const marks = [...line.querySelectorAll('.home-workshop-mark')];
assert.deepEqual(marks.map((m) => m.classList.contains('is-ok')), [true, false],
  'la chiave c\\'e\\', l\\'impronta no: i due passi stanno sulla riga');
// Spegnere l'accesso passa dalla rotta di prima.
row('ssh-enabled').querySelector('.home-switch').click();
await until(() => calls.some((c) => c.startsWith('/api/settings/ssh/update?enabled=0')));
line.click();
assert.match(body().textContent, /ssh-ed25519 AAAAexample/, 'la chiave pubblica resta a schermo');
assert.match(body().textContent, /the box in the hall/);
for (const name of ['ssh-generate', 'ssh-verify', 'ssh-edit', 'ssh-delete']) assert.ok(row(name), name);
// Un'impronta gia' accettata non chiede niente.
routes['/api/settings/ssh/host-key/probe'] = { probe: { already_accepted: true, fingerprint: 'SHA256:x' } };
row('ssh-verify').click();
await until(() => toasts().includes(S.ssh.alreadyAccepted));
assert.equal(calls.some((c) => c.startsWith('/api/settings/ssh/host-key/accept')), false);
""")


def test_a_host_with_a_password_has_no_key_to_copy() -> None:
    run_home(_HEAD.replace("auth: 'key', has_key: true, has_password: false",
                           "auth: 'password', has_key: false, has_password: true") + """
await openRoom();
row('ssh').click();
body().querySelector('[data-ssh-open="nas"]').click();
assert.equal(body().querySelector('.home-workshop-key'), null);
assert.equal(row('ssh-generate'), null);
assert.ok(row('ssh-verify'));
""")


def test_home_addresses_are_added_and_removed() -> None:
    run_home(_HEAD + """
await openRoom();
row('network').click();
assert.match(body().textContent, /printer/);
rpcAnswers['network.add'] = (p) => ({ home_network: { entries: [
  { entry: '192.168.1.30', address: '192.168.1.30', name: 'printer', single: true },
  { entry: p.address, address: p.address, name: p.name, single: true }] } });
$('home-workshop-net-name').value = 'NAS';
$('home-workshop-net-address').value = ' 192.168.1.20 ';
body().querySelector('.home-workshop-add').click();
await until(() => /NAS/.test(body().textContent), { msg: 'l\\'indirizzo nuovo non e\\' comparso' });
assert.deepEqual(rpcs('network.add')[0].params, { address: '192.168.1.20', name: 'NAS' });
rpcAnswers['network.remove'] = () => ({ home_network: { entries: [] } });
body().querySelector('[data-net-remove="192.168.1.30"]').click();
await until(() => body().textContent.includes(S.homeNet.empty));
assert.deepEqual(rpcs('network.remove')[0].params, { entry: '192.168.1.30' });
// Un rifiuto dice perche', con la frase sua.
rpcAnswers['network.add'] = () => rpcFailed('not_home', 'not_home');
$('home-workshop-net-address').value = '8.8.8.8';
body().querySelector('.home-workshop-add').click();
await until(() => toasts().includes(S.homeNet.error.not_home));
""")


def test_keeping_the_cpu_awake_is_one_of_three() -> None:
    run_home(_HEAD + """
await openRoom();
row('background').click();
const seg = () => body().querySelector('.home-workshop-seg');
const on = () => seg().querySelector('.is-on').dataset.keepAwake;
assert.equal(on(), 'turns');
assert.ok(body().textContent.includes(S.battery.keepAwakeCost.turns), 'il costo della scelta sta sotto');
seg().querySelector('[data-keep-awake="always"]').click();
assert.equal(on(), 'always');
assert.ok(body().textContent.includes(S.battery.keepAwakeCost.always), 'e segue la selezione subito');
await until(() => calls.some((c) => c.startsWith('/api/settings/power/update?keep_awake=always')));
""")


def test_the_three_facts_are_read_again_after_a_system_screen() -> None:
    """Sul telefono la scheda dell'esenzione e' montata, e con lei la pagina non
    si ridisegna: al ritorno dalle impostazioni di sistema «Sveglie precise»
    restava «No» finche' non si usciva dalla pagina."""
    run_home(_HEAD + """
window.JennyNative = { isBatteryExempt: () => false, requestBatteryExemption: () => {},
  requestExactAlarmPermission: async () => true };
const diag = { android: true, battery_exempt: false, exact_alarms: false, wakelock_held: true,
  gaps: [], gap_warning_min: 20 };
routes['/api/settings/power/diagnostics'] = diag;
await openRoom();
row('background').click();
const reads = () => calls.filter((c) => c.startsWith('/api/settings/power/diagnostics')).length;
await until(() => body().textContent.includes(S.battery.exactAlarmsHint), { msg: 'manca l\\'avviso delle sveglie' });
assert.ok(body().querySelector('.home-workshop-panel.is-battery'), 'la scheda dell\\'esenzione e\\' montata');
const before = reads();
// L'utente concede le sveglie nella schermata di sistema, e torna.
diag.exact_alarms = true;
document.dispatchEvent(new window.Event('visibilitychange'));
await until(() => !body().textContent.includes(S.battery.exactAlarmsHint), { msg: 'l\\'avviso e\\' rimasto' });
assert.equal(reads(), before + 1, 'una rilettura, non di piu\\'');
// La scelta della CPU sveglia e' ancora quella di prima: la pagina non e' stata rifatta.
assert.equal(body().querySelector('.home-workshop-seg .is-on').dataset.keepAwake, 'turns');
""")


def test_location_lives_in_jennys_room() -> None:
    run_home(_HEAD + """
const data = await app._askSettings();
app._paintSettings(data);
const toggle = $('home-jenny-location-toggle');
assert.equal($('home-jenny-location').hidden, false);
assert.equal(toggle.getAttribute('aria-checked'), 'false');
assert.equal($('home-jenny-location-label').textContent, S.location.enable);
toggle.click();
assert.equal(toggle.getAttribute('aria-checked'), 'true');
await until(() => calls.some((c) => c.startsWith('/api/settings/location/update?enabled=1')));
// Fuori da Android non c'e' un permesso da chiedere: niente avviso.
assert.equal($('home-jenny-location-denied').hidden, true);
// Acceso, ma Android dice di no: lo si dice, col tasto per chiederlo.
const asked = [];
window.JennyNative = { hasLocationPermission: () => false, requestLocationPermission: () => asked.push(1) };
app.locationRows.render();
assert.equal($('home-jenny-location-denied').hidden, false);
assert.equal($('home-jenny-location-allow').hidden, false);
$('home-jenny-location-allow').click();
assert.equal(asked.length, 1);
""")
