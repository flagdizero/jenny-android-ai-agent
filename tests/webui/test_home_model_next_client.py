"""«Chi risponde al posto di …»: togliere la marca che risponde, sulla casa vera.

Tolta la marca in uso, il server passava la parola alla prima rimasta tenendo il
modello di quella tolta: un nome che la marca nuova non conosce, e Jenny dava
errore a ogni messaggio finché non se ne sceglieva uno a mano. Ora dopo il sì si
apre un foglio coi modelli delle altre marche: quello scelto viaggia con la
rimozione, e chiuso il foglio senza scegliere non si toglie niente.
"""

from __future__ import annotations

from support.home_dom import requires_jsdom, run_home

pytestmark = requires_jsdom

_HEAD = """
import assert from 'node:assert/strict';
import { boot, tick, until, sent, calls, rpcAnswers, routes, hooks, ok, locales, toasts, $ } from './boot.mjs';
const E = locales.en.home.model.edit;
const three = [
  { name: 'anthropic', format: 'anthropic', api_key_hint: 'sk-a…1' },
  { name: 'openai', format: 'openai_compat', api_key_hint: 'sk-o…2' },
  { name: 'ollama', format: 'openai_compat', api_base: 'http://127.0.0.1:11434/v1' },
];
const settings = (providers, active, model) => ({ agent: { bot_name: 'Jenny', model }, providers, default_provider: active,
  version: {}, backup: {}, web_search: { enabled: true }, location: { enabled: false } });
routes['/api/settings'] = settings(three, 'anthropic', 'made-up-a1');
const LISTS = { anthropic: { status: 'available', models: [{ id: 'made-up-a1' }] },
  openai: { status: 'available', models: [{ id: 'made-up-o1' }, { id: 'made-up-o2' }] },
  ollama: { status: 'missing_api_base', models: [] } };
rpcAnswers['settings.provider.models'] = (p) => LISTS[p.provider];
const deletes = [];
hooks.fetch = (u) => {
  if (u.pathname !== '/api/settings/provider/delete') return undefined;
  deletes.push(Object.fromEntries(u.searchParams));
  return ok(settings(three.filter((p) => p.name !== 'anthropic'), 'openai', u.searchParams.get('then_model')));
};
const app = await boot();
await tick(30);
app._paintSettings(await app._askSettings());
app.openModel();
await until(() => document.querySelector('#home-models [data-model="made-up-a1"]'), { msg: 'la stanza non ha i modelli' });
const sheet = $('home-model-sheet');
const confirm = $('oc-confirm-dialog');
const remove = async () => {
  $('home-provider-remove').click();
  await until(() => confirm.open, { msg: 'nessuna conferma' });
  $('oc-confirm-ok').click();
};
const rows = () => [...sheet.querySelectorAll('[data-next-model]')].map((r) => `${r.dataset.nextProvider}/${r.dataset.nextModel}`);
"""


def test_the_sheet_lists_the_other_brands_models_and_the_pick_travels() -> None:
    run_home(_HEAD + """
await remove();
await until(() => sheet.open && rows().length === 2, { msg: 'il foglio non ha i modelli delle altre' });
assert.deepEqual(rows(), ['openai/made-up-o1', 'openai/made-up-o2']);
assert.ok(sheet.textContent.includes('Anthropic'), 'il titolo dice al posto di chi');
assert.ok(!rows().some((r) => r.startsWith('anthropic/')), 'offre un modello della marca che va via');
// La marca senza elenco dice perche', con la frase della stanza.
assert.ok(sheet.textContent.includes(locales.en.home.model.needsBase));
assert.equal(deletes.length, 0, 'tolta prima della scelta');
sheet.querySelector('[data-next-model="made-up-o2"]').click();
await until(() => deletes.length === 1, { msg: 'la rimozione non e\\' partita' });
assert.deepEqual(deletes[0], { name: 'anthropic', then_provider: 'openai', then_model: 'made-up-o2' });
await until(() => !document.querySelector('#home-providers [data-provider="anthropic"]'));
assert.equal(sheet.open, false);
""")


def test_closing_the_sheet_removes_nothing() -> None:
    run_home(_HEAD + """
await remove();
await until(() => sheet.open && rows().length === 2);
sheet.querySelector('.home-plan-sheet-close').click();
await tick(50);
assert.equal(sheet.open, false);
assert.equal(deletes.length, 0);
assert.ok(document.querySelector('#home-providers [data-provider="anthropic"]'), 'la marca e\\' sparita lo stesso');
// E una seconda volta il foglio si riapre e funziona: la promessa di prima e' chiusa.
await remove();
await until(() => sheet.open && rows().length === 2);
sheet.querySelector('[data-next-model="made-up-o1"]').click();
await until(() => deletes.length === 1);
assert.equal(deletes[0].then_model, 'made-up-o1');
""")


def test_with_no_list_at_all_the_sheet_says_the_other_way() -> None:
    run_home(_HEAD + """
LISTS.openai = { status: 'error', models: [] };
app.modelRoom.catalogs.forget(three[1]);
await remove();
await until(() => sheet.open && sheet.textContent.includes(E.nextNone), { msg: 'non dice come fare' });
assert.equal(rows().length, 0);
assert.equal(deletes.length, 0);
""")


def test_a_spare_brand_goes_with_the_yes_alone() -> None:
    run_home(_HEAD + """
hooks.fetch = (u) => {
  if (u.pathname !== '/api/settings/provider/delete') return undefined;
  deletes.push(Object.fromEntries(u.searchParams));
  return ok(settings(three.filter((p) => p.name !== 'openai'), 'anthropic', 'made-up-a1'));
};
document.querySelector('#home-providers [data-provider="openai"]').click();
await tick(30);
await remove();
await until(() => deletes.length === 1);
assert.deepEqual(deletes[0], { name: 'openai' });
assert.equal(sheet.open, false);
""")
