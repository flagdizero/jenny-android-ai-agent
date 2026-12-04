"""«Chi risponde»: le marche configurate, la chiave, e i modelli.

Tre cose si misurano qui, e nessuna si vedrebbe aprendo la stanza una volta.

**Toccare una mattonella non cambia chi risponde.** Mostra i suoi modelli. Il
cambio e' il tocco su un modello, e salva `model` e `default_provider`
**insieme**: un id di OpenAI attivato con Anthropic come provider e' una config
che non risponde, e fra due chiamate separate esisterebbe davvero.

**Il modello in uso si vede anche quando il provider non lo elenca** — un id
scritto a mano nel file di configurazione, o un elenco che non e' arrivato. Una stanza che
non risponde alla domanda che ha in testa e' peggio di una riga vuota.

**La chiave vera non torna mai al client.** Il campo parte vuoto, il
suggerimento offuscato arriva dal server, e salvare la stringa vuota non fa
niente: sarebbe il modo piu' silenzioso di cancellare la chiave buona.

I membri si ritagliano dal sorgente e girano in node su un DOM finto.
`shared/provider-brand.js` invece si importa **vero**: la tabella delle marche
e degli alias e' proprio cio' che qui non va ricopiato, o il banco misurerebbe
la propria copia.
"""

from __future__ import annotations

import json
import re

from support.js_harness import ASSETS, FAKE_ELEMENT, function, locale, member, requires_node, run_js

MODEL_JS = ASSETS / "home-model.js"
BRAND_JS = ASSETS / "shared" / "provider-brand.js"
CATALOG_JS = ASSETS / "shared" / "model-catalog.js"
I18N_JS = ASSETS / "shared" / "i18n.js"


pytestmark = requires_node


_HARNESS = """
import assert from 'node:assert/strict';

const { getProviderBrand } = await import('__BRAND_URL__');

const TRANSLATIONS = __TRANSLATIONS__;
const i18n = { locale: 'it', translations: TRANSLATIONS, __T__ };

__MAKE_EL__

const nodi = {};
const document = {
  createElement: (tag) => makeEl(tag),
  getElementById: (id) => (nodi[id] ||= makeEl('div')),
};

/* Cosa risponde il server, deciso dal banco. `catalogs` e' quel che ogni
   provider dichiara; `requested` conta le richieste, che e' meta' di cio' che
   si misura qui. */
let catalogs = {};
const requested = [];
const saves = [];
let brokenSave = false;
let lastPayload = null;
/* Una promessa che tiene in volo il salvataggio, finche' il banco la scioglie. */
let hold = null;
const toasts = [];

const api = {
  providerModels(provider) {
    requested.push(provider);
    const c = catalogs[provider];
    if (c === undefined) return Promise.reject(new Error('niente elenco'));
    return Promise.resolve(c);
  },
  updateSettings(params) {
    saves.push({ type: 'settings', ...params });
    if (brokenSave) return Promise.reject(new Error('rifiutato'));
    if (hold) return hold.then(() => lastPayload);
    return Promise.resolve(lastPayload);
  },
  updateProvider(params) {
    saves.push({ type: 'provider', ...params });
    if (brokenSave) return Promise.reject(new Error('rifiutato'));
    return Promise.resolve(lastPayload);
  },
  deleteProvider(params) {
    saves.push({ type: 'delete', ...params });
    if (brokenSave) return Promise.reject(new Error('rifiutato'));
    return Promise.resolve(lastPayload);
  },
};

/* Le due finestre: la conferma risponde quel che il banco decide, il modulo
   ricorda cosa gli si e' chiesto e si compila a mano (`FORM.fill`). */
const CONFIRM = { answer: true, asked: [] };
async function confirmDialog(text, ok, cancel, opts) { CONFIRM.asked.push([text, opts]); return CONFIRM.answer; }
const FORM = { last: null, fields: {} };
function formDialog(opts) {
  FORM.last = opts;
  FORM.fields = {};
  for (const [, id, value] of opts.bodyHtml.matchAll(/id="([a-z-]+)"[^>]*?value="([^"]*)"/gs)) {
    FORM.fields[`#${id}`] = { value, focus() { this.focused = true; } };
  }
  FORM.submit = () => opts.onOk({ querySelector: (sel) => FORM.fields[sel] });
  return Promise.resolve(null);
}
const escapeHtml = (v) => String(v).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
__API_BASE__

function showToast(msg, type) { toasts.push([msg, type]); }
/* I due comandi della stanza sul filo, che qui passano per i finti di sopra. */
const rpc = {
  providerModels: ({ provider }) => api.providerModels(provider),
  updateProvider: (params) => api.updateProvider(params),
};

/* Il foglio dell'aggiunta (`home-provider-add.js`) ha il suo banco: qui un
   finto che ricorda le aperture e le callback che la stanza gli passa. */
class HomeProviderAdd {
  constructor(opts) { this.opts = opts; this.opened = 0; }
  open() { this.opened++; }
}

__CATALOGS__
__SHORT_BRAND__
__TILE_NAMES__
__MODEL_VALUE__

class HomeModel {
  __CTOR__
  __ADDED__
  __OPEN__
  __SET_SETTINGS__
  __VIEW_NAME__
  __VALUE__
  __APPLY_TRANSLATIONS__
  __PICK_PROVIDER__
  __PICK_MODEL__
  __TOGGLE_KEY_EDIT__
  __SAVE_KEY__
  __PROVIDER__
  __APPLY__
  __LOAD_MODELS__
  __PAINT__
  __PAINT_BRANDS__
  __PAINT_KEY__
  __PAINT_MODELS__
  __SAY_MODELS__
  __SAY_RESTART__
  __SYNC_KEY_SAVE__
  __PAINT_BASE__
  __EDIT_PROVIDER__
  __REMOVE_PROVIDER__
  /* Il foglio «Chi risponde al posto di …» ha il suo banco sulla casa vera
     (`test_home_model_next_client.py`): qui risponde quel che il banco decide. */
  async _pickNext(removed, name) { NEXT.asked.push([removed.name, name]); return NEXT.answer; }
}
const NEXT = { answer: null, asked: [] };

/* Un payload della forma di `/api/settings`, con dentro solo cio' che questa
   stanza legge. */
function settings(providers, active, model, extra) {
  return {
    providers,
    default_provider: active,
    agent: { model: model },
    ...(extra || {}),
  };
}

const passed = [];
async function room(data, catalog) {
  for (const k of Object.keys(nodi)) delete nodi[k];
  catalogs = catalog || {};
  requested.length = 0;
  saves.length = 0;
  brokenSave = false;
  toasts.length = 0;
  passed.length = 0;
  lastPayload = null;
  /* Quel che nel markup nasce `hidden`. Il banco parte da li' o misurerebbe
     una stanza che non esiste: che quei quattro nodi lo siano davvero lo
     tiene `test_home_you_contract.py`. */
  for (const id of ['home-key-row', 'home-key-edit', 'home-models-note', 'home-model-restart']) {
    document.getElementById(id).hidden = true;
  }
  const modelsRoom = new HomeModel({ onSettings: (d) => passed.push(d) });
  modelsRoom.setSettings(data);
  modelsRoom.open();
  await new Promise((r) => setImmediate(r));
  return modelsRoom;
}

/* Le righe a schermo, come le legge chi guarda. */
function modelsOnScreen() {
  return nodi['home-models'].children.map((r) => r.dataset.model);
}
function active() {
  const on = nodi['home-models'].children.filter((r) => r.classList.contains.call(null, 'is-on')
    || String(r.className).split(' ').includes('is-on'));
  return on.map((r) => r.dataset.model);
}
function tileEls() {
  return nodi['home-providers'].children.map((t) => ({
    provider: t.dataset.provider,
    name: t.children[1].textContent,
    active: String(t.className).split(' ').includes('is-on'),
    viewed: String(t.className).split(' ').includes('is-viewing'),
  }));
}
"""


def _inline(path) -> str:
    """Un modulo condiviso dentro il banco: senza ``import`` (``api``, ``i18n`` e
    ``showToast`` sono i finti di sopra) e senza ``export``."""
    src = path.read_text(encoding="utf-8")
    return re.sub(r"^import .*?;\n", "", src, flags=re.M | re.S).replace("export ", "")


def _harness() -> str:
    src = MODEL_JS.read_text(encoding="utf-8")
    it = locale("it")
    return (
        _HARNESS.replace("__MAKE_EL__", FAKE_ELEMENT)
        .replace("__TRANSLATIONS__", json.dumps({"it": it}, ensure_ascii=False))
        .replace("__T__", member(I18N_JS.read_text(encoding="utf-8"), "t"))
        .replace("__BRAND_URL__", BRAND_JS.as_uri())
        .replace("__CATALOGS__", _inline(CATALOG_JS))
        .replace("__SHORT_BRAND__", function(src, "shortBrand"))
        .replace("__TILE_NAMES__", function(src, "tileNames"))
        .replace("__MODEL_VALUE__", function(src, "modelValue"))
        .replace("__CTOR__", member(src, "constructor"))
        .replace("__ADDED__", member(src, "added"))
        .replace("__OPEN__", member(src, "open"))
        .replace("__SET_SETTINGS__", member(src, "setSettings"))
        .replace("__VIEW_NAME__", member(src, "viewName"))
        .replace("__VALUE__", member(src, "value"))
        .replace("__APPLY_TRANSLATIONS__", member(src, "applyTranslations"))
        .replace("__PICK_PROVIDER__", member(src, "pickProvider"))
        .replace("__PICK_MODEL__", member(src, "pickModel"))
        .replace("__TOGGLE_KEY_EDIT__", member(src, "toggleKeyEdit"))
        .replace("__SAVE_KEY__", member(src, "saveKey"))
        .replace("__PROVIDER__", member(src, "_provider"))
        .replace("__APPLY__", member(src, "_apply"))
        .replace("__LOAD_MODELS__", member(src, "_loadModels"))
        .replace("__PAINT__", member(src, "_paint"))
        .replace("__PAINT_BRANDS__", member(src, "_paintBrands"))
        .replace("__PAINT_KEY__", member(src, "_paintKey"))
        .replace("__PAINT_MODELS__", member(src, "_paintModels"))
        .replace("__SAY_MODELS__", member(src, "_sayModels"))
        .replace("__SAY_RESTART__", member(src, "_sayRestart"))
        .replace("__SYNC_KEY_SAVE__", member(src, "_syncKeySave"))
        .replace("__PAINT_BASE__", member(src, "_paintBase"))
        .replace("__EDIT_PROVIDER__", member(src, "editProvider"))
        .replace("__REMOVE_PROVIDER__", member(src, "removeProvider"))
        .replace("__API_BASE__", _inline(ASSETS / "shared" / "api-base.js"))
    )


def _run_js(script: str) -> None:
    run_js(_harness() + "\n" + script)


# ── I nomi sulle mattonelle ─────────────────────────────────────────────────


def test_a_tile_shows_the_brand_name() -> None:
    """`opencode_go` si legge «OpenCode»: e' il nome di marca, e la tabella che
    lo sa e' una sola."""
    _run_js("""
      const names = tileNames([{ name: 'opencode_go' }, { name: 'anthropic' }]);
      assert.equal(names[0], getProviderBrand('opencode_go').label);
      assert.equal(names[1], shortBrand(getProviderBrand('anthropic').label));
    """)


def test_two_providers_of_the_same_brand_keep_their_own_names() -> None:
    """`opencode_go` e `opencode_zen` cadono **sulla stessa marca** (v. gli
    alias in `shared/provider-brand.js`).

    Due mattonelle identiche sono peggio di due nomi tecnici: una delle due e'
    accesa, e non si sa quale. In quel caso vincono i nomi configurati, che
    sono unici per costruzione.
    """
    _run_js("""
      const duplicates = [{ name: 'opencode_go' }, { name: 'opencode_zen' }];
      assert.equal(getProviderBrand('opencode_go').label,
                   getProviderBrand('opencode_zen').label,
                   'gli alias sono cambiati: il banco non misura piu' + ' la collisione');
      assert.deepEqual(tileNames(duplicates), ['opencode_go', 'opencode_zen']);

      /* Una sola delle due, e torna a essere la marca. */
      assert.deepEqual(tileNames([{ name: 'opencode_go' }]),
                       [getProviderBrand('opencode_go').label]);
    """)


def test_the_row_says_it_is_not_set_up_when_no_provider_answers() -> None:
    """`default_provider` puo' nominare un provider che non c'e' piu': la riga
    non deve scrivere quel nome come se rispondesse."""
    _run_js("""
      assert.equal(modelValue({ providers: [], active: null }), i18n.t('home.model.none'));
      assert.equal(modelValue({ providers: [{ name: 'groq' }], active: 'sparito' }),
                   i18n.t('home.model.none'));
      assert.equal(modelValue({ providers: [{ name: 'groq' }], active: 'groq' }),
                   getProviderBrand('groq').label);
    """)


# ── Guardare non e' scegliere ───────────────────────────────────────────────


def test_tapping_a_tile_does_not_change_who_answers() -> None:
    """Si guarda un elenco **prima** di sceglierlo. Se toccare la mattonella
    cambiasse anche chi risponde, lo cambierebbe prima di scegliere — e con un
    modello che appartiene all'altra marca."""
    _run_js("""
      const data = settings(
        [{ name: 'groq' }, { name: 'anthropic' }], 'groq', 'llama-3.3-70b');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'llama-3.3-70b' }] },
                                     anthropic: { status: 'available', models: [{ id: 'claude-x' }] } });
      s.pickProvider('anthropic');
      await new Promise((r) => setImmediate(r));

      assert.deepEqual(saves, [], 'guardare un elenco ha salvato qualcosa');
      assert.equal(s.data.default_provider, 'groq', 'chi risponde e cambiato da solo');
      const tiles = tileEls();
      assert.deepEqual(tiles.map((t) => t.active), [true, false], 'l acceso ha seguito lo sguardo');
      assert.deepEqual(tiles.map((t) => t.viewed), [false, true], 'lo sguardo non si e mosso');
      assert.deepEqual(modelsOnScreen(), ['claude-x']);
    """)


def test_picking_a_model_saves_the_provider_with_it() -> None:
    """Modello e provider in **una** chiamata: fra due, per un istante, la
    config avrebbe un modello che il provider attivo non conosce."""
    _run_js("""
      const data = settings(
        [{ name: 'groq' }, { name: 'anthropic' }], 'groq', 'llama-3.3-70b');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'llama-3.3-70b' }] },
                                     anthropic: { status: 'available', models: [{ id: 'claude-x' }] } });
      s.pickProvider('anthropic');
      await new Promise((r) => setImmediate(r));
      lastPayload = settings(data.providers, 'anthropic', 'claude-x');
      await s.pickModel('claude-x');

      assert.equal(saves.length, 1, 'due chiamate invece di una: ' + JSON.stringify(saves));
      assert.deepEqual(saves[0],
        { type: 'settings', model: 'claude-x', default_provider: 'anthropic' });
      assert.equal(s.value(), shortBrand(getProviderBrand('anthropic').label));
      assert.equal(passed.length, 1, 'il guscio non ha ricevuto il payload fresco');
    """)


def test_a_model_that_did_not_save_leaves_the_room_as_it_was() -> None:
    """Il fallimento si dice, e non si finge: la riga resta su chi risponde
    davvero."""
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', 'llama-3.3-70b');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'altro' }] } });
      brokenSave = true;
      await s.pickModel('altro');

      assert.equal(s.data.agent.model, 'llama-3.3-70b', 'la stanza si e creduta salvata');
      assert.equal(toasts.length, 1);
      assert.equal(toasts[0][1], 'error');
      assert.deepEqual(active(), ['llama-3.3-70b'], 'il segno di spunta si e mosso lo stesso');
    """)


def test_one_choice_at_a_time_and_a_restart_is_said() -> None:
    """Due tocchi di fila facevano due scritture, e il toast diceva «adesso
    risponde questo» anche quando il cambio valeva dal prossimo avvio. La
    scelta passa da ``switchModel`` in ``shared/model-catalog.js``."""
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', 'llama-3.3-70b');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'a' }, { id: 'b' }] } });
      let release;
      hold = new Promise((r) => { release = r; });
      lastPayload = settings(data.providers, 'groq', 'a', { requires_restart: true });
      const first = s.pickModel('a');
      await s.pickModel('b');
      release();
      await first;
      hold = null;

      assert.equal(saves.length, 1, 'un secondo tocco in volo ha scritto: ' + JSON.stringify(saves));
      assert.deepEqual(toasts, [[TRANSLATIONS.it.settings.brandModelSavedRestart, 'success']]);
    """)


# ── L'elenco dei modelli ────────────────────────────────────────────────────


def test_the_model_in_use_shows_even_when_the_provider_does_not_list_it() -> None:
    """Un id scritto a mano nel file di configurazione, o un elenco che non e' arrivato: in
    tutti e due i casi la stanza deve dire **chi risponde adesso**."""
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', 'un-id-a-mano');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'llama-3.3-70b' }] } });
      assert.deepEqual(modelsOnScreen(), ['un-id-a-mano', 'llama-3.3-70b'],
        'il modello in uso non e in cima');
      assert.deepEqual(active(), ['un-id-a-mano']);

      /* E anche quando l'elenco non arriva affatto. */
      const empty = await room(data, {});
      assert.deepEqual(modelsOnScreen(), ['un-id-a-mano']);
    """)


def test_the_current_model_is_only_ticked_under_its_own_provider() -> None:
    """Lo stesso id puo' comparire nell'elenco di due marche — `gpt-4o` su
    OpenAI e su un gateway che lo rivende. Spuntarlo sotto quella che **non**
    risponde direbbe che e' attivo mentre non lo e'."""
    _run_js("""
      const data = settings(
        [{ name: 'openai' }, { name: 'openrouter' }], 'openai', 'gpt-4o');
      const s = await room(data, {
        openai: { status: 'available', models: [{ id: 'gpt-4o' }] },
        openrouter: { status: 'available', models: [{ id: 'gpt-4o' }] },
      });
      assert.deepEqual(active(), ['gpt-4o']);

      s.pickProvider('openrouter');
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(modelsOnScreen(), ['gpt-4o']);
      assert.deepEqual(active(), [], 'spuntato sotto la marca che non risponde');
    """)


def test_the_catalogue_is_asked_once_per_provider() -> None:
    """L'elenco lo va a chiedere al provider vero, e passa dalla rete: un
    ridisegno non e' una ragione per rifarlo."""
    _run_js("""
      const data = settings([{ name: 'groq' }, { name: 'anthropic' }], 'groq', 'm');
      const s = await room(data, { groq: { status: 'available', models: [] },
                                     anthropic: { status: 'available', models: [] } });
      s.pickProvider('anthropic');
      await new Promise((r) => setImmediate(r));
      s.pickProvider('groq');
      await new Promise((r) => setImmediate(r));
      s.pickProvider('anthropic');
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(requested, ['groq', 'anthropic'], 'richieste ripetute: ' + requested.join(','));
    """)


def test_a_catalogue_that_arrives_late_does_not_paint_over_the_one_you_read() -> None:
    """Il tempo fra la richiesta e la risposta e' tempo in cui puoi aver
    cambiato marca.

    Cio' che a schermo ci va lo decide **il provider guardato**, non l'ultimo
    catalogo arrivato: e' l'unica forma che regge, perche' le risposte
    tornano nell'ordine della rete e non in quello dei tocchi.
    """
    _run_js("""
      let releaseGroq;
      const expected = new Promise((r) => { releaseGroq = r; });
      const data = settings([{ name: 'groq' }, { name: 'anthropic' }], 'groq', 'm');
      catalogs = {};
      for (const k of Object.keys(nodi)) delete nodi[k];
      requested.length = 0;
      const s = new HomeModel({});
      api.providerModels = (p) => {
        requested.push(p);
        if (p === 'groq') return expected.then(() => ({ status: 'available', models: [{ id: 'tardi' }] }));
        return Promise.resolve({ status: 'available', models: [{ id: 'subito' }] });
      };
      s.setSettings(data);
      s.open();
      s.pickProvider('anthropic');
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(modelsOnScreen(), ['subito']);

      releaseGroq();
      await new Promise((r) => setImmediate(r));
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(modelsOnScreen(), ['subito'],
        'il catalogo di groq ha scavalcato quello che stavi leggendo');
    """)


def test_an_empty_list_says_why() -> None:
    """Gli stati del server hanno una frase ciascuno, nella lingua del
    telefono: `message` e' diagnostica in inglese. Una chiave rifiutata
    (``rejected``) non e' «serve una chiave» (``not_configured``)."""
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', '');
      await room(data, { groq: { status: 'not_configured', models: [], message: 'Configure this provider.' } });
      assert.equal(nodi['home-models-note'].textContent, i18n.t('common.modelsNeedKey'));
      assert.equal(nodi['home-models-note'].hidden, false);

      await room(data, { groq: { status: 'rejected', models: [],
        message: 'The provider rejected the configured credential.' } });
      assert.equal(nodi['home-models-note'].textContent, i18n.t('common.modelsKeyRejected'));
      assert.notEqual(i18n.t('common.modelsKeyRejected'), 'common.modelsKeyRejected');

      await room(data, { groq: { status: 'missing_api_base', models: [] } });
      assert.equal(nodi['home-models-note'].textContent, i18n.t('home.model.needsBase'));

      await room(data, { groq: { status: 'available', models: [{ id: 'x' }] } });
      assert.equal(nodi['home-models-note'].hidden, true, 'una nota sopra un elenco che c e');
    """)


# ── La chiave ───────────────────────────────────────────────────────────────


def test_the_key_field_starts_empty_and_the_hint_comes_from_the_server() -> None:
    """La chiave vera non torna mai al client: quel che si vede e' il
    suggerimento offuscato, e il campo parte vuoto — un salvataggio senza
    riscriverla persisterebbe la maschera."""
    _run_js("""
      const data = settings([{ name: 'groq', api_key_hint: 'gsk_...4f2a' }], 'groq', 'm');
      const s = await room(data, { groq: { status: 'available', models: [] } });
      assert.equal(nodi['home-key-hint'].textContent, 'gsk_...4f2a');
      assert.equal(nodi['home-key-input'].value, '', 'il campo e partito con dentro qualcosa');
      assert.equal(nodi['home-key-btn'].textContent, i18n.t('home.model.keyChange'));

      const without = settings([{ name: 'groq', api_key_hint: '' }], 'groq', 'm');
      const s2 = await room(without, { groq: { status: 'available', models: [] } });
      assert.equal(nodi['home-key-hint'].textContent, i18n.t('home.model.keyNone'));
      assert.equal(nodi['home-key-btn'].textContent, i18n.t('home.model.keyAdd'));
    """)


def test_saving_an_empty_key_does_nothing() -> None:
    """Sarebbe il modo piu' silenzioso di cancellare la chiave buona."""
    _run_js("""
      const data = settings([{ name: 'groq', api_key_hint: 'gsk_...4f2a' }], 'groq', 'm');
      const s = await room(data, { groq: { status: 'available', models: [] } });
      nodi['home-key-input'].value = '   ';
      await s.saveKey();
      assert.deepEqual(saves, [], 'una chiave vuota e arrivata al server');
    """)


def test_a_key_that_is_not_saved_says_so_in_the_readers_language() -> None:
    """Il toast diceva ``err.message``: il testo inglese del server, o
    quello del client («Provider update failed: 500»), in una casa che parla
    italiano. Il motivo resta nel log."""
    _run_js("""
      console.warn = () => {};
      const data = settings([{ name: 'groq', api_key_hint: '' }], 'groq', '');
      const s = await room(data, { groq: { status: 'available', models: [] } });
      brokenSave = true;
      nodi['home-key-input'].value = 'gsk_una_chiave';
      await s.saveKey();
      assert.deepEqual(toasts, [[i18n.t('home.model.keyFailed'), 'error']]);
      assert.notEqual(i18n.t('home.model.keyFailed'), 'home.model.keyFailed', 'la chiave i18n non c\u2019e\u2019');
    """)


def test_a_new_key_makes_the_catalogue_be_asked_again() -> None:
    """Una chiave appena messa puo' essere **esattamente** la ragione per cui
    l'elenco era vuoto."""
    _run_js("""
      const data = settings([{ name: 'groq', api_key_hint: '' }], 'groq', '');
      const s = await room(data, { groq: { status: 'not_configured', models: [] } });
      assert.deepEqual(requested, ['groq']);

      lastPayload = settings([{ name: 'groq', api_key_hint: 'gsk_...4f2a' }], 'groq', '');
      catalogs = { groq: { status: 'available', models: [{ id: 'llama-3.3-70b' }] } };
      nodi['home-key-input'].value = 'gsk_una_chiave_vera';
      await s.saveKey();
      await new Promise((r) => setImmediate(r));

      assert.deepEqual(saves, [{ type: 'provider', name: 'groq', api_key: 'gsk_una_chiave_vera' }]);
      assert.deepEqual(requested, ['groq', 'groq'], 'l elenco non e stato richiesto');
      assert.deepEqual(modelsOnScreen(), ['llama-3.3-70b']);
      assert.equal(nodi['home-key-input'].value, '', 'la chiave e rimasta nel campo');
      assert.equal(nodi['home-key-edit'].hidden, true);
    """)


def test_a_change_that_needs_a_restart_says_so() -> None:
    """Alcuni cambi valgono dal turno dopo, altri no. Il payload lo dice, e la
    stanza lo scrive invece di lasciarlo indovinare."""
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', 'm');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'altro' }] } });
      assert.equal(nodi['home-model-restart'].hidden, true);

      lastPayload = settings(data.providers, 'groq', 'altro', { requires_restart: true });
      await s.pickModel('altro');
      assert.equal(nodi['home-model-restart'].hidden, false);
      assert.equal(nodi['home-model-restart'].textContent, i18n.t('home.model.restart'));
    """)


def test_the_list_is_titled_with_the_brand_you_are_reading() -> None:
    """Visto sul rig: la scheda diceva «Modelli di OpenCode» sopra i modelli
    di Anthropic, perche' il titolo leggeva chi *risponde* invece di chi stai
    *guardando*. E' l'unica frase che dice di chi sono le righe che stai per
    toccare, quindi sbagliarla e' peggio che non averla."""
    _run_js("""
      const data = settings(
        [{ name: 'opencode_go' }, { name: 'anthropic' }], 'opencode_go', 'grok-code-fast-1');
      const s = await room(data, { opencode_go: { status: 'available', models: [] },
                                     anthropic: { status: 'available', models: [] } });
      assert.equal(nodi['home-models-label'].textContent,
        i18n.t('home.model.models', { provider: getProviderBrand('opencode_go').label }));

      s.pickProvider('anthropic');
      await new Promise((r) => setImmediate(r));
      assert.equal(nodi['home-models-label'].textContent,
        i18n.t('home.model.models', { provider: shortBrand(getProviderBrand('anthropic').label) }),
        'il titolo nomina chi risponde invece di chi stai guardando');
      /* E la riga di «Tu e Jenny» continua a dire chi risponde: sono due
         domande diverse, e una sola risposta non puo' servirle entrambe. */
      assert.equal(s.value(), getProviderBrand('opencode_go').label);
    """)


def test_the_brand_that_answers_carries_a_mark_and_not_only_a_ring() -> None:
    """Nei temi chiari `--overlay` e `--overlay-strong` sono quasi lo stesso
    bianco: a schermo non si distingueva quale elenco stessi leggendo (visto
    sul rig, tema Y2K). Adesso la pastiglia guardata e' **piena** e quella che
    risponde porta un segno — e un anello d'accento da solo non basta, perche'
    dove l'accento e' il testo quell'anello e' il fondo della pastiglia."""
    _run_js("""
      const data = settings(
        [{ name: 'opencode_go' }, { name: 'anthropic' }], 'opencode_go', 'm');
      const s = await room(data, { opencode_go: { status: 'available', models: [] },
                                     anthropic: { status: 'available', models: [] } });
      const marks = () => nodi['home-providers'].children.map(
        (t) => t.children.some((c) => String(c.className).includes('ti-check')));
      assert.deepEqual(marks(), [true, false], 'chi risponde non porta nessun segno');

      s.pickProvider('anthropic');
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(marks(), [true, false], 'il segno ha seguito lo sguardo');
      assert.deepEqual(tileEls().map((t) => t.viewed), [false, true]);
    """)


def test_the_word_that_does_not_distinguish_a_brand_falls() -> None:
    """In «Anthropic Compatible» la seconda parola dice che il *formato* e'
    quello. Su una pastiglia, e in
    «Modelli di …», e' solo la parola che non distingue niente — visto sul
    rig, dove riempiva mezza striscia. Stessa forma di `shortThemeName`."""
    _run_js("""
      assert.equal(getProviderBrand('anthropic').label, 'Anthropic Compatible',
        'la tabella delle marche e cambiata: il banco non misura piu la coda');
      assert.equal(shortBrand('Anthropic Compatible'), 'Anthropic');
      /* Non tocca gli altri nomi, e una marca che contiene la parola in mezzo
         resta intera. */
      assert.equal(shortBrand('OpenCode'), 'OpenCode');
      assert.equal(shortBrand('Compatible Systems'), 'Compatible Systems');
      /* In coda, e solo in coda: una marca che si chiamasse cosi' resterebbe
         intera invece di perdere una parola dal mezzo. */
      assert.equal(shortBrand('Anthropic Compatible Systems'), 'Anthropic Compatible Systems');
      assert.deepEqual(tileNames([{ name: 'anthropic' }]), ['Anthropic']);
    """)


def test_save_stays_off_until_there_is_a_key_to_save() -> None:
    """Salvare la stringa vuota non fa niente (v. sopra), ma il bottone
    invitava a farlo: sul telefono si toccava Salva e non succedeva nulla,
    senza un perche'. Spento finche' il campo e' vuoto, non lascia sbagliare."""
    _run_js("""
      const data = settings([{ name: 'groq', api_key_hint: 'gsk_...4f2a' }], 'groq', 'm');
      const s = await room(data, { groq: { status: 'available', models: [] } });
      const input = nodi['home-key-input'];
      const save = nodi['home-key-save'];
      const type = (v) => { input.value = v; for (const fn of input.listeners.input || []) fn(); };

      s.toggleKeyEdit();
      assert.equal(nodi['home-key-edit'].hidden, false);
      assert.equal(save.disabled, true, 'Salva acceso su un campo vuoto');

      type('gsk_');
      assert.equal(save.disabled, false, 'Salva spento con una chiave scritta');

      type('   ');
      assert.equal(save.disabled, true, 'solo spazi non sono una chiave');

      type('gsk_una_chiave_vera');
      lastPayload = data;
      await s.saveKey();
      assert.equal(input.value, '');
      assert.equal(save.disabled, true, 'dopo il salvataggio il campo e vuoto e Salva deve spegnersi');

      s.toggleKeyEdit();
      s.toggleKeyEdit();
      assert.equal(save.disabled, true, 'riaperto vuoto, Salva spento');
    """)


# ── Dal collaudo del 27/09/2026 ─────────────────────────────────────────────


def test_an_error_answer_is_asked_again_on_the_next_opening() -> None:
    """Il server risponde 200 con ``status: 'error'`` quando il provider non si
    raggiunge. Era tenuto come una risposta, e la stanza diceva «non e'
    arrivato» finche' la casa — il launcher — non si ricaricava."""
    _run_js("""
      const data = settings([{ name: 'groq', format: 'openai_compat' }], 'groq', 'm');
      const s = await room(data, { groq: { status: 'error', models: [], message: 'down' } });
      catalogs = { groq: { status: 'available', models: [{ id: 'm' }, { id: 'n' }] } };
      s.open();
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(requested, ['groq', 'groq'], 'l errore e stato tenuto come definitivo');
      assert.deepEqual(modelsOnScreen(), ['m', 'n']);
    """)


def test_an_answer_is_kept_only_while_the_provider_stays_the_same() -> None:
    """«Serve una chiave» e' una risposta e si tiene; ma se
    cambiano formato, indirizzo o chiave, non dice piu' niente."""
    _run_js("""
      const before = settings([{ name: 'groq', format: 'openai_compat', api_key_hint: '' }], 'groq', '');
      const s = await room(before, { groq: { status: 'not_configured', models: [] } });
      s.open();
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(requested, ['groq'], 'una risposta tenuta e stata richiesta di nuovo');

      catalogs = { groq: { status: 'available', models: [{ id: 'x' }] } };
      s.setSettings(settings([{ name: 'groq', format: 'openai_compat', api_key_hint: 'gsk_...4f2a' }], 'groq', ''));
      await new Promise((r) => setImmediate(r));
      assert.deepEqual(requested, ['groq', 'groq'], 'la chiave e cambiata ma l elenco no');
      assert.deepEqual(modelsOnScreen(), ['x']);
    """)


def test_the_model_in_use_is_first_even_when_the_list_has_it_further_down() -> None:
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', 'e');
      await room(data, { groq: { status: 'available',
        models: ['a', 'b', 'c', 'd', 'e', 'f'].map((id) => ({ id })) } });
      assert.deepEqual(modelsOnScreen(), ['e', 'a', 'b', 'c', 'd', 'f']);
      assert.deepEqual(active(), ['e']);
    """)


def test_a_key_saved_from_the_home_carries_the_format() -> None:
    """Senza il formato il server scriveva il suo predefinito, e un provider
    Anthropic diventava OpenAI (corretto anche dal lato server)."""
    _run_js("""
      const data = settings([{ name: 'claude', format: 'anthropic', api_key_hint: '' }], 'claude', '');
      const s = await room(data, { claude: { status: 'not_configured', models: [] } });
      lastPayload = data;
      nodi['home-key-input'].value = 'una-chiave-finta';
      await s.saveKey();
      assert.deepEqual(saves, [{ type: 'provider', name: 'claude', api_key: 'una-chiave-finta',
                                 format: 'anthropic' }]);
    """)


# ── Un provider aggiunto dal foglio ─────────────────────────────────────────


def test_the_add_row_opens_the_sheet() -> None:
    _run_js("""
      const s = await room(settings([{ name: 'groq' }], 'groq', 'llama'), {});
      assert.equal(s.adder.opened, 0);
      for (const fn of nodi['home-provider-add'].listeners.click || []) fn({});
      assert.equal(s.adder.opened, 1, 'la riga non apre il foglio');
      assert.equal(typeof s.adder.opts.onAdded, 'function');
      assert.deepEqual(s.adder.opts.getProviders().map((p) => p.name), ['groq']);
    """)


def test_an_added_provider_is_looked_at_and_answers_through_switch_model() -> None:
    """«Fallo rispondere adesso»: la scheda guarda la marca nuova e la attiva
    con lo stesso salvataggio del tocco su un modello — modello e provider in
    una chiamata."""
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', 'llama');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'llama' }] },
                                   studio: { status: 'available', models: [{ id: 'm-3' }] } });
      const added = settings([{ name: 'groq' }, { name: 'studio' }], 'groq', 'llama');
      lastPayload = settings(added.providers, 'studio', 'm-3');
      await s.added(added, { name: 'studio', model: 'm-3', useNow: true });

      assert.equal(s.viewing, 'studio');
      assert.deepEqual(saves, [{ type: 'settings', model: 'm-3', default_provider: 'studio' }]);
      assert.equal(s.data.default_provider, 'studio');
    """)


def test_an_added_provider_that_should_not_answer_changes_nobody() -> None:
    _run_js("""
      const data = settings([{ name: 'groq' }], 'groq', 'llama');
      const s = await room(data, { groq: { status: 'available', models: [{ id: 'llama' }] },
                                   studio: { status: 'available', models: [{ id: 'm-3' }] } });
      const added = settings([{ name: 'groq' }, { name: 'studio' }], 'groq', 'llama');
      await s.added(added, { name: 'studio', model: 'm-3', useNow: false });

      assert.equal(s.viewing, 'studio', 'la scheda guarda la marca nuova');
      assert.deepEqual(saves, [], 'chi risponde e cambiato');
      assert.equal(s.data.default_provider, 'groq');
      assert.equal(toasts.length, 1);
      assert.equal(toasts[0][1], 'success');
    """)


# ── L'indirizzo, il certificato, togliere una marca ─────────────────────────


def test_the_address_row_says_what_the_provider_uses() -> None:
    """Sotto la chiave: l'indirizzo della marca guardata, o che e' quello di
    fabbrica; col certificato, lo dice."""
    _run_js("""
      const data = settings([
        { name: 'anthropic', format: 'anthropic', api_key_hint: 'sk-a…', api_base: null, ca_bundle: null },
        { name: 'casa', format: 'openai_compat', api_key_hint: 'k…', api_base: 'https://llm.example.test/v1', ca_bundle: 'ca.pem' },
      ], 'anthropic', 'm1');
      const r = await room(data, { anthropic: { status: 'ok', models: ['m1'] }, casa: { status: 'ok', models: [] } });
      assert.equal(nodi['home-provider-base-row'].hidden, false);
      assert.equal(nodi['home-provider-base-hint'].textContent, i18n.t('home.model.edit.baseDefault'));
      assert.ok(nodi['home-provider-remove'].textContent.includes('Anthropic'));
      r.pickProvider('casa');
      assert.equal(nodi['home-provider-base-hint'].textContent,
        'https://llm.example.test/v1 · ' + i18n.t('home.model.edit.caSet'));
    """)


def test_editing_sends_address_and_certificate_and_never_the_key() -> None:
    _run_js("""
      const casa = { name: 'casa', format: 'anthropic', api_key_hint: 'k…', api_base: 'https://old.example.test', ca_bundle: 'ca.pem' };
      const data = settings([casa, { name: 'openai', format: 'openai_compat' }], 'casa', 'm1');
      const r = await room(data, { casa: { status: 'ok', models: ['m1'] } });
      r.editProvider();
      assert.equal(FORM.fields['#home-provider-base'].value, 'https://old.example.test');
      assert.equal(FORM.fields['#home-provider-ca'].value, 'ca.pem');

      /* Un indirizzo che non e' un indirizzo: resta aperta, e non parte niente. */
      FORM.fields['#home-provider-base'].value = 'llm.example.test';
      assert.equal(await FORM.submit(), undefined);
      assert.equal(saves.length, 0);
      assert.deepEqual(toasts.at(-1), [i18n.t('settings.baseUrlInvalid'), 'error']);
      assert.ok(FORM.fields['#home-provider-base'].focused);

      /* Indirizzo nuovo, certificato tolto: il vuoto si dichiara a parte. */
      lastPayload = settings([{ ...casa, api_base: 'https://new.example.test', ca_bundle: null }, { name: 'openai', format: 'openai_compat' }], 'casa', 'm1');
      FORM.fields['#home-provider-base'].value = 'HTTPS://new.example.test';
      FORM.fields['#home-provider-ca'].value = '';
      assert.equal(await FORM.submit(), true);
      assert.deepEqual(saves, [{ type: 'provider', name: 'casa', format: 'anthropic',
        api_base: 'https://new.example.test', ca_bundle: '', ca_bundle_clear: '1' }]);
      assert.ok(!('api_key' in saves[0]), 'la chiave non viaggia');
      assert.equal(nodi['home-provider-base-hint'].textContent, 'https://new.example.test');
      assert.equal(passed.length, 1, 'il guscio non ha avuto il payload nuovo');

      /* Il rifiuto del server si legge intero, e la finestra resta. */
      brokenSave = true;
      r.editProvider();
      FORM.fields['#home-provider-ca'].value = 'missing.pem';
      assert.equal(await FORM.submit(), undefined);
      assert.deepEqual(toasts.at(-1), ['rifiutato', 'error']);
    """)


def test_removing_asks_first_and_never_the_last_one() -> None:
    _run_js("""
      const two = [{ name: 'anthropic', format: 'anthropic' }, { name: 'openai', format: 'openai_compat' }];
      const r = await room(settings(two, 'anthropic', 'm1'), { anthropic: { status: 'ok', models: ['m1'] }, openai: { status: 'ok', models: ['g1'] } });
      CONFIRM.answer = false;
      await r.removeProvider();
      assert.equal(CONFIRM.asked.length, 1);
      assert.deepEqual(CONFIRM.asked[0][1], { danger: true });
      assert.equal(saves.length, 0, 'tolta senza il si');

      /* E' lei che risponde: dopo il si' chiede chi risponde al suo posto, e
         senza una scelta non toglie niente. */
      CONFIRM.answer = true;
      NEXT.answer = null;
      await r.removeProvider();
      assert.deepEqual(NEXT.asked, [['anthropic', 'Anthropic']]);
      assert.equal(saves.length, 0, 'tolta senza dire chi risponde dopo');

      /* Marca e modello viaggiano con la rimozione, in una chiamata. */
      NEXT.answer = { provider: 'openai', model: 'g1' };
      lastPayload = settings([two[1]], 'openai', 'g1');
      await r.removeProvider();
      assert.deepEqual(saves, [{ type: 'delete', name: 'anthropic', then_provider: 'openai', then_model: 'g1' }]);
      assert.deepEqual(tileEls().map((x) => x.provider), ['openai']);
      assert.equal(r.viewing, 'openai', 'la stanza guarda chi risponde adesso');

      /* L'ultima non si toglie: non risponderebbe nessuno. */
      await r.removeProvider();
      assert.equal(saves.length, 1);
      assert.deepEqual(toasts.at(-1), [i18n.t('home.model.edit.last'), 'error']);
      assert.equal(CONFIRM.asked.length, 3, 'ha chiesto per una cosa che non fa');
    """)


def test_removing_a_spare_one_asks_nothing_more() -> None:
    """Una marca che non risponde va via col solo sì: chi risponde non cambia."""
    _run_js("""
      const two = [{ name: 'anthropic', format: 'anthropic' }, { name: 'openai', format: 'openai_compat' }];
      const r = await room(settings(two, 'anthropic', 'm1'), { anthropic: { status: 'ok', models: ['m1'] }, openai: { status: 'ok', models: ['g1'] } });
      r.pickProvider('openai');
      CONFIRM.answer = true;
      NEXT.asked.length = 0;
      lastPayload = settings([two[0]], 'anthropic', 'm1');
      await r.removeProvider();
      assert.equal(NEXT.asked.length, 0);
      assert.deepEqual(saves, [{ type: 'delete', name: 'openai' }]);
    """)
