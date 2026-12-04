"""«Come pensa» nella stanza dell'officina: motore, aiutanti, consumo.

Sulla casa vera (``home-workshop-think.js``). Qui si fissa che l'indice dica lo
stato dei tre, che ogni pastiglia mandi la sua scelta alla rotta giusta — i
numeri di Jenny a ``/api/settings/update``, quelli degli aiutanti a
``/api/settings/helpers/update`` —, che «come tutti» viaggi come campo vuoto e
non venga scartato, e che il mese si disegni dai trenta giorni del server.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, sent, calls, rpcAnswers, routes, hooks, ok, locales, $ } from './boot.mjs';
const W = locales.en.home.workshopRoom;
const type = (name, chosen = {}, cap = 60, def = null) => ({
  name, cap, default_iterations: def,
  chosen: { model: null, reasoning_effort: null, context_window_tokens: null, max_iterations: null, ...chosen },
  effective: {} });
const days = Array.from({ length: 30 }, (_, i) => ({
  date: `2026-11-${String(i + 1).padStart(2, '0')}`, total_tokens: i === 21 ? 212000 : (i % 7) * 1000 }));
const settings = {
  agent: { bot_name: 'Jenny', model: 'm1', context_window_tokens: 131072,
    context_window_options: [65536, 131072, 262144], reasoning_effort: 'medium', main_reasoning_effort: 'low',
    max_tool_iterations: 200, max_concurrent_subagents: 3,
    helpers: { all: { model: null, context_window_tokens: null, max_iterations: null },
      types: [type('researcher', { model: 'small-fast', max_iterations: 25 }, 60, 25), type('writer', {}, 40),
        type('coder', {}, 120), type('operator', {}, null)] } },
  providers: [{ name: 'acme', format: 'openai_compat' }], default_provider: 'acme',
  version: {}, backup: {}, web_search: { enabled: true }, location: { enabled: false },
  home_network: { entries: [] }, power: { keep_awake: 'turns', modes: ['off', 'turns', 'always'] },
  usage: { total_tokens: 19600000, total_tokens_30d: 1800000, total_tokens_365d: 14200000,
    requests_30d: 1240, active_days_30d: 26, days_30: days } };
routes['/api/settings'] = settings;
routes['/api/settings/ssh'] = { enabled: false, hosts: [], credentials_lost: [] };
routes['/api/telegram/status'] = { enabled: false, configured: false, paired: false };
rpcAnswers['remote.status'] = () => ({ enabled: false, listening: false, peers: [] });
// Oggetti, come li manda il gateway: presi per stringhe erano «[object Object]».
rpcAnswers['settings.provider.models'] = () => ({ status: 'ok', models: [{ id: 'small-fast', owned_by: 'x' }, { id: 'big-slow' }] });
// Le due rotte di scrittura rimandano le impostazioni con dentro la scelta.
const writes = [];
hooks.fetch = (u) => {
  const q = Object.fromEntries(u.searchParams);
  if (u.pathname === '/api/settings/update') {
    writes.push({ to: 'agent', ...q });
    for (const [k, v] of Object.entries(q)) settings.agent[k] = /^\\d+$/.test(v) ? Number(v) : v;
    return ok(settings);
  }
  if (u.pathname === '/api/settings/helpers/update') {
    writes.push({ to: 'helpers', ...q });
    const target = q.type ? settings.agent.helpers.types.find((x) => x.name === q.type).chosen : settings.agent.helpers.all;
    for (const [k, v] of Object.entries(q)) {
      if (k !== 'type') target[k] = v === '' ? null : (/^\\d+$/.test(v) ? Number(v) : v);
    }
    return ok(settings);
  }
  return undefined;
};
const app = await boot();
await tick(30);
const body = () => $('home-workshop-body');
const row = (name) => body().querySelector(`[data-workshop="${name}"]`);
const seg = (name) => body().querySelector(`[data-stack="${name}"]`);
const pill = (name, value) => seg(name).querySelector(`[data-value="${value}"]`);
const lit = (name) => seg(name).querySelector('.is-on')?.dataset.value;
const head = () => document.querySelector('.home-path-here')?.textContent.trim();
const openRoom = async () => {
  $('home-workshop').click();
  await until(() => row('engine')?.textContent.includes('131k'), { msg: 'l\\'indice non ha letto il motore' });
};
"""


def test_the_index_says_how_she_thinks() -> None:
    run_home(_HEAD + """
await openRoom();
assert.ok(row('engine').textContent.includes('131k · ' + W.engine.effortShort.low));
assert.ok(row('helpers').textContent.includes('1 with its own choice'));
assert.ok(row('usage').textContent.includes('1.8M in 30 days'));
""")


def test_the_engine_is_three_choices_of_jenny() -> None:
    run_home(_HEAD + """
await openRoom();
row('engine').click();
assert.equal(head(), W.engine.title);
assert.deepEqual([...seg('window').children].map((b) => b.textContent), ['65k', '131k', '262k']);
assert.equal(lit('window'), '131072');
assert.equal(lit('effort'), 'low');
assert.equal(lit('steps'), '200');
pill('window', '262144').click();
await until(() => lit('window') === '262144', { msg: 'la finestra non e\\' cambiata' });
pill('effort', 'high').click();
await until(() => lit('effort') === 'high');
pill('steps', '50').click();
await until(() => lit('steps') === '50');
assert.deepEqual(writes, [
  { to: 'agent', context_window_tokens: '262144' },
  { to: 'agent', main_reasoning_effort: 'high' },
  { to: 'agent', max_tool_iterations: '50' },
]);
// La pastiglia accesa non rimanda niente.
pill('steps', '50').click();
await tick(20);
assert.equal(writes.length, 3);
// Un numero scritto a mano nel file ha la sua pastiglia, al suo posto.
app.workshopRoom.data.agent.max_tool_iterations = 80;
app.workshopRoom.render();
assert.deepEqual([...seg('steps').children].map((b) => b.textContent), ['50', '80', '100', '200']);
assert.equal(lit('steps'), '80');
// Indietro torna all'indice, che dice la scelta nuova.
app.handleHardwareBack();
await until(() => row('engine'), { msg: 'non e\\' tornata all\\'indice' });
assert.ok(row('engine').textContent.includes('262k · ' + W.engine.effortShort.high));
""")


def test_helpers_for_all_and_one_by_one() -> None:
    run_home(_HEAD + """
await openRoom();
row('helpers').click();
assert.equal(head(), W.helpers.title);
// Chi ha una scelta sua lo dice sulla riga; gli altri dicono «come tutti».
const helper = (name) => body().querySelector(`[data-helper="${name}"]`);
assert.ok(helper('researcher').textContent.includes('small-fast · 25 steps'));
assert.ok(helper('researcher').querySelector('.home-workshop-pill'));
assert.ok(helper('writer').textContent.includes(W.helpers.likeAllLine));
assert.equal(helper('writer').querySelector('.home-workshop-pill'), null);
assert.equal(helper('writer').firstChild.nextSibling.firstChild.textContent, W.helpers.type.writer.name);
// Quanti insieme e' un numero di Jenny; la finestra per tutti e' degli aiutanti.
assert.equal(lit('together'), '3');
pill('together', '2').click();
await until(() => lit('together') === '2');
assert.equal(lit('all-window'), '');
pill('all-window', '65536').click();
await until(() => lit('all-window') === '65536');
// Il modello per tutti: lo stesso provider di Jenny.
row('helper-model').click();
const sheet = $('home-workshop-sheet');
await until(() => sheet.querySelector('[data-workshop-model="big-slow"]'), { msg: 'i modelli non sono arrivati' });
assert.ok(sent.some((x) => x.type === 'rpc' && x.method === 'settings.provider.models' && x.params.provider === 'acme'));
sheet.querySelector('[data-workshop-model="big-slow"]').click();
await until(() => row('helper-model').textContent.includes('big-slow'));
assert.equal(sheet.open, false);
assert.deepEqual(writes, [
  { to: 'agent', max_concurrent_subagents: '2' },
  { to: 'helpers', context_window_tokens: '65536' },
  { to: 'helpers', model: 'big-slow' },
]);
""")


def test_one_helper_starts_from_same_as_all_and_goes_back_to_it() -> None:
    run_home(_HEAD + """
await openRoom();
row('helpers').click();
body().querySelector('[data-helper="researcher"]').click();
assert.equal(head(), W.helpers.type.researcher.name);
assert.ok(body().textContent.includes(W.helpers.type.researcher.about));
// I passi offerti sono i suoi: il solito, una via di mezzo, il tetto.
assert.deepEqual([...seg('steps').children].map((b) => b.textContent), [W.helpers.likeAll, '25', '40', '60']);
assert.equal(lit('steps'), '25');
assert.equal(lit('effort'), '');
assert.ok(row('helper-model').textContent.includes('small-fast'));
pill('effort', 'low').click();
await until(() => lit('effort') === 'low');
// «Come tutti» viaggia vuoto: e' il modo di togliere una scelta.
pill('steps', '').click();
await until(() => lit('steps') === '');
assert.deepEqual(writes, [
  { to: 'helpers', type: 'researcher', reasoning_effort: 'low' },
  { to: 'helpers', type: 'researcher', max_iterations: '' },
]);
assert.ok(calls.some((c) => c.startsWith('/api/settings/helpers/update?') && c.includes('max_iterations=')));
// In fondo, tutto in una volta.
row('helper-reset').click();
await until(() => !row('helper-reset'), { msg: 'il tasto resta anche senza scelte' });
assert.deepEqual(writes.at(-1), { to: 'helpers', type: 'researcher',
  model: '', reasoning_effort: '', context_window_tokens: '', max_iterations: '' });
assert.ok(row('helper-model').textContent.includes(W.helpers.likeAllLine));
// Indietro: un passo, agli aiutanti; e la riga non porta piu' la pastiglia.
app.handleHardwareBack();
assert.equal(head(), W.helpers.title);
assert.equal(body().querySelector('[data-helper="researcher"] .home-workshop-pill'), null);
// Un tuttofare non ha un tetto: tre misure tonde.
body().querySelector('[data-helper="operator"]').click();
assert.deepEqual([...seg('steps').children].map((b) => b.textContent), [W.helpers.likeAll, '25', '50', '100']);
""")


def test_usage_is_three_numbers_and_the_month() -> None:
    run_home(_HEAD + """
await openRoom();
row('usage').click();
assert.equal(head(), W.usage.title);
const nums = [...body().querySelectorAll('.home-workshop-num b')].map((b) => b.textContent);
assert.deepEqual(nums, ['1.8M', '14.2M', '19.6M']);
const bars = [...body().querySelectorAll('.home-workshop-bars i')];
assert.equal(bars.length, 30);
const peak = bars.filter((b) => b.classList.contains('is-peak'));
assert.equal(peak.length, 1);
assert.equal(peak[0].dataset.day, '2026-11-22');
assert.equal(peak[0].style.height, '100%');
assert.equal(bars[0].style.height, '0%');
assert.ok(body().textContent.includes('212k tokens'));
assert.ok(body().textContent.includes('1,240'));
assert.ok(body().textContent.includes('26 of 30'));
// Senza consumo: una frase, niente grafico vuoto.
app.workshopRoom.data.usage = { total_tokens: 0, total_tokens_30d: 0, days_30: [] };
app.workshopRoom.render();
assert.ok(body().textContent.includes(W.usage.empty));
assert.equal(body().querySelector('.home-workshop-bars'), null);
""")
