/** La casa — «Chi risponde»: quale modello parla, e per conto di quale marca.
 *
 *  In casa si sceglie chi risponde come si sceglie il tema.
 *
 *  **Le mattonelle sono i provider gia' configurati**, non un catalogo di
 *  marche fra cui aggiungerne una nuova: scegliere una marca che non c'e'
 *  vuol dire conoscerne l'endpoint — per OpenCode Go sono tre campi — e quel
 *  meccanismo ha un piano suo, proposto e non
 *  fatto. Qui si sceglie fra quelli che esistono.
 *
 *  **Toccare una mattonella non cambia chi risponde**, mostra i suoi modelli.
 *  Il cambio e' il tocco su un modello, e salva le due cose **insieme** —
 *  `model` e `default_provider` in una chiamata sola: un modello di OpenAI attivato con Anthropic come provider e'
 *  una config che non risponde, e per un attimo esisterebbe davvero.
 *
 *  **Le parole accanto ai modelli non ci sono**, e non e' una dimenticanza:
 *  «veloce, economico» non viene da nessuna API — i provider tornano id e
 *  basta. Scriverle noi vorrebbe dire una tabella di modelli che invecchia da
 *  sola. C'e' l'id, sotto la marca a cui appartiene.
 *
 *  **L'indirizzo, il certificato, e togliere una marca** stanno sotto la
 *  chiave. Togliere chiede conferma, e l'ultima marca non
 *  si toglie: senza, non risponderebbe nessuno.
 *
 *  **La chiave la incolli tu.** Il campo c'e' e il suggerimento offuscato
 *  arriva dal server (`api_key_hint`): la chiave vera non torna mai al
 *  client, quindi il campo parte vuoto e quel che non riscrivi resta com'e'.
 */

import { api } from './shared/api-client.js';
import { DEFAULT_API_BASE, NO_AUTOCORRECT, normalizeApiBase } from './shared/api-base.js';
import { confirmDialog, formDialog } from './shared/dialog.js';
import { el } from './shared/dom.js';
import { rpc } from './shared/rpc-client.js';
import { i18n } from './shared/i18n.js';
import { closeActionSheet, openActionSheet, sheetHead, sheetRow } from './shared/sheet.js';
import { getProviderBrand } from './shared/provider-brand.js';
import { escapeHtml, showToast } from './shared/utils.js';
import { CATALOG_NOTE_KEYS, ModelCatalogs, switchModel } from './shared/model-catalog.js';
import { HomeProviderAdd } from './home-provider-add.js';

/** Il nome di marca, per una pastiglia e per un titolo.
 *
 *  In «Anthropic Compatible» la seconda parola dice che il formato e' quello,
 *  non che la marca e' quella. In una striscia di pastiglie, e in «Modelli di
 *  …», e' la parola che non distingue niente — e occupa il posto di quella
 *  che distingue. Stessa ragione, e stessa forma, di `shortThemeName` in
 *  `home-you.js`: il nome intero resta dov'e' largo.
 */
export function shortBrand(label) {
  return String(label || '').replace(/\s+Compatible$/, '');
}

/** I nomi da scrivere sulle mattonelle, uno per provider configurato.
 *
 *  Di norma e' il nome di marca — «OpenCode» si legge meglio di
 *  `opencode_go`. Ma due provider configurati possono cadere sulla **stessa**
 *  marca (`opencode_go` e `opencode_zen` sono entrambi «OpenCode», v. gli
 *  alias in `shared/provider-brand.js`): due mattonelle identiche sono peggio
 *  di due nomi tecnici, perche' una delle due e' accesa e non si sa quale.
 *  In quel caso vincono i nomi configurati, che sono unici per costruzione.
 */
export function tileNames(providers) {
  const brands = (providers || []).map((p) => shortBrand(getProviderBrand(p.name).label));
  const howMany = {};
  for (const brand of brands) howMany[brand] = (howMany[brand] || 0) + 1;
  return (providers || []).map((p, i) => (howMany[brands[i]] > 1 ? p.name : brands[i]));
}

/** La riga che si legge senza entrare: la marca di chi risponde adesso. */
export function modelValue({ providers, active }) {
  const list = providers || [];
  const i = list.findIndex((p) => p.name === active);
  if (i < 0) return i18n.t('home.model.none');
  return tileNames(list)[i];
}

export class HomeModel {
  /** @param onSettings  il payload fresco che torna da un salvataggio: e' la
   *                     stessa forma di `/api/settings`, quindi il guscio lo
   *                     ridistribuisce invece di richiederlo. */
  constructor({ onSettings } = {}) {
    this.el = document.getElementById('home-model-room');
    this.brandsEl = document.getElementById('home-providers');
    this.brandsLabel = document.getElementById('home-providers-label');
    this.brandsValue = document.getElementById('home-providers-value');
    this.keyRow = document.getElementById('home-key-row');
    this.keyLabel = document.getElementById('home-key-label');
    this.keyHint = document.getElementById('home-key-hint');
    this.keyBtn = document.getElementById('home-key-btn');
    this.keyEdit = document.getElementById('home-key-edit');
    this.keyInput = document.getElementById('home-key-input');
    this.keySave = document.getElementById('home-key-save');
    this.modelsLabel = document.getElementById('home-models-label');
    this.modelsEl = document.getElementById('home-models');
    this.modelsNote = document.getElementById('home-models-note');
    this.restartNote = document.getElementById('home-model-restart');

    this._onSettings = onSettings;
    /** Quel che il server dice: `null` finche' non l'ha detto. */
    this.data = null;
    /** Di quale provider si stanno guardando i modelli. Non e' quello attivo:
     *  si guarda un elenco prima di sceglierne uno. */
    this.viewing = null;
    /** Gli elenchi gia' chiesti, con la regola di `shared/model-catalog.js` per
     *  tenerli e riprovarli: una visita e' un'apertura. */
    this.catalogs = new ModelCatalogs((provider) => rpc.providerModels({ provider }));
    /** Per quale provider, e con quale chiave di cache, si e' chiesto
     *  l'ultimo elenco: v. `setSettings`. */
    this._askedFor = null;

    this.brandsEl?.addEventListener('click', (e) => {
      const tile = e.target.closest('[data-provider]');
      if (tile) this.pickProvider(tile.dataset.provider);
    });
    this.modelsEl?.addEventListener('click', (e) => {
      const row = e.target.closest('[data-model]');
      if (row) this.pickModel(row.dataset.model);
    });
    this.keyBtn?.addEventListener('click', () => this.toggleKeyEdit());
    this.keySave?.addEventListener('click', () => this.saveKey());
    this.keyInput?.addEventListener('input', () => this._syncKeySave());

    this.baseRow = document.getElementById('home-provider-base-row');
    this.baseLabel = document.getElementById('home-provider-base-label');
    this.baseHint = document.getElementById('home-provider-base-hint');
    this.editBtn = document.getElementById('home-provider-edit');
    this.removeBtn = document.getElementById('home-provider-remove');
    this.editBtn?.addEventListener('click', () => this.editProvider());
    this.removeBtn?.addEventListener('click', () => this.removeProvider());

    /* Un provider nuovo: il foglio in tre passi di `home-provider-add.js`. */
    this.addRow = document.getElementById('home-provider-add');
    this.addLabel = document.getElementById('home-provider-add-label');
    this.adder = new HomeProviderAdd({
      getProviders: () => this.data?.providers || [],
      onAdded: (payload, added) => this.added(payload, added),
    });
    this.addRow?.addEventListener('click', () => this.adder.open());
  }

  /** Un provider appena aggiunto dal foglio. La scheda guarda i suoi modelli
   *  e, se l'hai chiesto, lo fa rispondere con il modello della prova — con
   *  `switchModel`, come un tocco su un modello: modello e provider insieme,
   *  scambio a caldo, e il toast che dice se serve un riavvio. Se l'attivazione
   *  non riesce il provider resta fra le marche, e il toast l'ha gia' detto. */
  async added(payload, { name, model, useNow } = {}) {
    this.viewing = name || this.viewing;
    this._apply(payload);
    this._loadModels(this.viewing);
    if (useNow && name && model) {
      await this.pickModel(model);
    } else {
      showToast(i18n.t('home.model.add.added', { name: this.viewName() || name }), 'success');
    }
  }

  /** La stanza si apre. I dati sono gia' arrivati: li porta chi la apre. */
  open() {
    this.catalogs.newVisit();
    this._paint();
    this._loadModels(this.viewing);
  }

  /** Quel che sa il server. La stessa forma di `/api/settings`. */
  setSettings(data) {
    this.data = data || null;
    const active = this.data?.default_provider || null;
    /* Il provider guardato segue quello attivo finche' non ne scegli un
       altro: dopo un salvataggio i due coincidono comunque, e ripiombare
       sull'attivo mentre stai guardando l'elenco di un'altra marca vorrebbe
       dire cambiare pagina sotto le mani. */
    if (!this.viewing || !this._provider(this.viewing)) this.viewing = active;
    /* Un elenco tenuto vale per il provider com'era quando lo si e' chiesto:
       formato, indirizzo o chiave cambiati e la
       risposta di allora — «serve una chiave», «manca l'indirizzo» — non dice
       piu' niente. La cache lo sa da se' (la chiave e' fatta di quelle cose);
       qui si richiede subito quello guardato, gli altri alla prossima
       apertura. */
    const viewed = this._provider(this.viewing);
    const stale = viewed && this._askedFor?.name === viewed.name
      && this._askedFor.key !== ModelCatalogs.key(viewed);
    this._paint();
    if (stale) this._loadModels(this.viewing);
  }

  /** Il nome della marca che stai **guardando**, per il titolo dell'elenco.
   *
   *  Non e' `value()`: quella e' chi risponde. Confonderle vuol dire una
   *  scheda che dice «Modelli di OpenCode» sopra i modelli di Anthropic —
   *  visto sul rig, e non e' un dettaglio: e' l'unica frase che dice di chi
   *  sono le righe che stai per toccare.
   */
  viewName() {
    const list = this.data?.providers || [];
    const i = list.findIndex((p) => p.name === this.viewing);
    return i < 0 ? '' : tileNames(list)[i];
  }

  /** Il valore per la riga di «Tu e Jenny»: la marca di chi risponde. */
  value() {
    return modelValue({
      providers: this.data?.providers || [],
      active: this.data?.default_provider || null,
    });
  }

  applyTranslations() {
    if (this.brandsLabel) this.brandsLabel.textContent = i18n.t('home.model.who');
    if (this.keyLabel) this.keyLabel.textContent = i18n.t('home.model.key');
    if (this.keySave) this.keySave.textContent = i18n.t('common.save');
    if (this.keyInput) this.keyInput.placeholder = i18n.t('home.model.keyPlaceholder');
    if (this.addLabel) this.addLabel.textContent = i18n.t('home.model.add.row');
    this._paint();
  }

  /** Guarda i modelli di un'altra marca. **Non** cambia chi risponde. */
  pickProvider(name) {
    if (!this._provider(name)) return;
    this.viewing = name;
    this._paint();
    this._loadModels(name);
  }

  /** Cambia modello — e provider, nella stessa chiamata (v. `switchModel`). */
  async pickModel(model) {
    const payload = await switchModel(this.viewing, model);
    if (payload) this._apply(payload);
  }

  /** Apre o chiude il campo della chiave. */
  toggleKeyEdit() {
    if (!this.keyEdit) return;
    const open = !this.keyEdit.hidden;
    this.keyEdit.hidden = open;
    if (!open) this.keyInput?.focus();
    else if (this.keyInput) this.keyInput.value = '';
    this._syncKeySave();
  }

  /** Salva si accende solo quando c'e' una chiave da salvare.
   *
   *  La stringa vuota `saveKey` non la manda (sarebbe il modo piu' silenzioso
   *  di cancellare la chiave buona), ma il bottone acceso invitava a provarci:
   *  sul telefono il tocco non faceva niente e non diceva perche'. Spento, non
   *  lascia nemmeno sbagliare. Il controllo in `saveKey` resta. */
  _syncKeySave() {
    if (this.keySave) this.keySave.disabled = !(this.keyInput?.value || '').trim();
  }

  /** Salva la chiave che hai incollato. Vuota non salva niente: sarebbe il
   *  modo piu' silenzioso di cancellare la chiave buona. */
  async saveKey() {
    const provider = this.viewing;
    const key = (this.keyInput?.value || '').trim();
    if (!provider || !key) return;
    try {
      /* Il formato va sempre con la chiave: senza, il server lo considerava
         assente e ci scriveva il suo predefinito, `openai_compat`. */
      const format = this._provider(provider)?.format;
      const payload = await rpc.updateProvider({ name: provider, api_key: key, ...(format ? { format } : {}) });
      if (this.keyInput) this.keyInput.value = '';
      if (this.keyEdit) this.keyEdit.hidden = true;
      this._syncKeySave();
      this._apply(payload);
      /* Il catalogo si richiede: una chiave nuova puo' essere esattamente la
         ragione per cui l'elenco era vuoto. Di solito l'ha gia' richiesto
         `setSettings`, vedendo cambiare la chiave: allora non si raddoppia. */
      this.catalogs.forget(this._provider(provider));
      this._loadModels(provider);
      showToast(i18n.t('home.model.keySaved'), 'success');
    } catch (err) {
      /* Il motivo nel log, e a schermo una frase nella lingua di chi legge:
         `err.message` era il testo inglese del server. */
      console.warn('home.model: key not saved', err);
      showToast(i18n.t('home.model.keyFailed'), 'error');
    }
  }

  /** L'indirizzo e il certificato della marca guardata, in una finestra.
   *
   *  L'indirizzo vuoto non cambia quello salvato (il server legge il vuoto
   *  come «invariato»); il certificato vuoto invece vuol dire «nessuno», e
   *  toglierlo si dichiara a parte (`ca_bundle_clear`). La chiave non viaggia:
   *  resta quella salvata. */
  editProvider() {
    const p = this._provider(this.viewing);
    if (!p) return null;
    const te = (key, params) => i18n.t(`home.model.edit.${key}`, params);
    const field = (id, label, input, hint = '') => `<div class="settings-field">
        <label class="settings-label" for="${id}">${escapeHtml(label)}</label>${input}
        ${hint ? `<span class="settings-field-hint">${escapeHtml(hint)}</span>` : ''}</div>`;
    return formDialog({
      id: 'home-provider-dialog',
      title: te('title', { name: this.viewName() }),
      okText: i18n.t('common.save'),
      cancelText: i18n.t('common.cancel'),
      bodyHtml: [
        field('home-provider-base', te('base'),
          `<input type="url" inputmode="url" class="settings-input" id="home-provider-base" ${NO_AUTOCORRECT}
             placeholder="${escapeHtml(DEFAULT_API_BASE[p.format] || '')}" value="${escapeHtml(p.api_base || '')}" />`,
          te('baseHint')),
        field('home-provider-ca', te('ca'),
          `<input type="text" class="settings-input" id="home-provider-ca" ${NO_AUTOCORRECT}
             placeholder="${escapeHtml(te('caPlaceholder'))}" value="${escapeHtml(p.ca_bundle || '')}" />`,
          te('caHint')),
      ].join(''),
      onOk: async (dialog) => {
        const baseEl = dialog.querySelector('#home-provider-base');
        const base = normalizeApiBase(baseEl.value);
        if (base.error) {
          showToast(i18n.t('settings.baseUrlInvalid'), 'error');
          baseEl.focus();
          return undefined;
        }
        const ca = dialog.querySelector('#home-provider-ca').value.trim();
        try {
          const payload = await rpc.updateProvider({
            name: p.name, format: p.format, api_base: base.value,
            ca_bundle: ca, ca_bundle_clear: !ca && p.ca_bundle ? '1' : '',
          });
          this._apply(payload);
          showToast(te('saved'), 'success');
          return true;
        } catch (err) {
          /* Il motivo e' del server, e qui serve intero: quale file CA non ha
             letto, e dove l'ha cercato. */
          showToast(err?.message || te('failed'), 'error');
          return undefined;
        }
      },
    });
  }

  /** Toglie la marca guardata. Non l'ultima; e se era lei a rispondere, prima
   *  scegli chi risponde al suo posto (`_pickNext`): marca e modello viaggiano
   *  con la rimozione, e il server le scrive insieme. Passare la parola alla
   *  prima rimasta tenendo il modello di quella tolta lasciava una Jenny che
   *  da' errore a ogni messaggio. Chiuso il foglio senza scegliere, non si
   *  toglie niente. */
  async removeProvider() {
    const p = this._provider(this.viewing);
    if (!p) return;
    const te = (key, params) => i18n.t(`home.model.edit.${key}`, params);
    const name = this.viewName();
    if ((this.data?.providers || []).length <= 1) {
      showToast(te('last'), 'error');
      return;
    }
    if (!(await confirmDialog(te('removeConfirm', { name }), te('removeOk'), undefined, { danger: true }))) return;
    let next = null;
    if (p.name === this.data?.default_provider) {
      next = await this._pickNext(p, name);
      if (!next) return;
    }
    try {
      const payload = await api.deleteProvider({
        name: p.name,
        ...(next ? { then_provider: next.provider, then_model: next.model } : {}),
      });
      this.catalogs.forget(p);
      this.viewing = null;
      this._apply(payload);
      showToast(te('removed', { name }), 'success');
    } catch (err) {
      console.warn('home.model: provider not removed', err);
      showToast(te('failed'), 'error');
    }
  }

  /** «Chi risponde al posto di …»: i modelli delle altre marche, una sotto
   *  l'altra. Torna `{ provider, model }`, o `null` se il foglio si chiude
   *  senza una scelta (la ✕, Indietro). Una marca il cui elenco non arriva
   *  dice perche', con le frasi della stanza; se non ne arriva nessuno resta
   *  la strada di sempre — scegliere prima un modello di un'altra marca — e il
   *  foglio lo dice. */
  _pickNext(removed, removedName) {
    const sheet = document.getElementById('home-model-sheet');
    if (!sheet) return Promise.resolve(null);
    const te = (key, params) => i18n.t(`home.model.edit.${key}`, params);
    const all = this.data?.providers || [];
    const names = tileNames(all);
    const others = all.map((q, i) => ({ q, label: names[i] })).filter(({ q }) => q.name !== removed.name);
    const noteKeys = { ...CATALOG_NOTE_KEYS, missing_api_base: 'home.model.needsBase', error: 'home.model.listFailed' };

    return new Promise((resolve) => {
      let chosen = null;
      const draw = () => {
        const nodes = [...sheetHead(te('nextTitle', { name: removedName }), te('nextSub', { name: removedName }))];
        let listed = 0;
        let waiting = false;
        for (const { q, label } of others) {
          const catalog = this.catalogs.get(q);
          nodes.push(el('p', 'home-compose-eyebrow', label));
          for (const id of catalog.models) {
            listed += 1;
            nodes.push(sheetRow('ti-message-2', id, '', 'home-model-next', () => {
              chosen = { provider: q.name, model: id };
              closeActionSheet(sheet);
            }, { nextProvider: q.name, nextModel: id }));
          }
          if (catalog.status === 'loading') waiting = true;
          const key = noteKeys[catalog.status];
          if (key || !catalog.models.length) {
            nodes.push(el('p', 'home-plan-sheet-note', key ? i18n.t(key) : catalog.message || te('nextEmpty')));
          }
        }
        if (!listed && !waiting) nodes.push(el('p', 'home-plan-sheet-sub', te('nextNone')));
        openActionSheet(sheet, {
          children: nodes, closeLabel: i18n.t('common.close'), onClose: () => closeActionSheet(sheet),
        });
      };
      sheet.addEventListener('close', () => resolve(chosen), { once: true });
      draw();
      /* Gli elenchi non ancora chiesti si chiedono adesso; ognuno ridisegna
         quando arriva, se il foglio e' ancora li'. */
      for (const { q } of others) {
        this.catalogs.load(q).then((asked) => { if (asked && sheet.open) draw(); });
      }
    });
  }

  /* ── Sotto ──────────────────────────────────────────────────────────── */

  _provider(name) {
    return (this.data?.providers || []).find((p) => p.name === name) || null;
  }

  /** Quel che di un provider decide il suo elenco dei modelli. */
  /* Il payload che torna da un salvataggio e' gia' quello di `/api/settings`:
     si usa qui e si passa al guscio, invece di chiederlo una seconda volta. */
  _apply(payload) {
    if (!payload) return;
    this.setSettings(payload);
    this._sayRestart(!!payload.requires_restart);
    this._onSettings?.(payload);
  }

  /* La regola per tenere e riprovare un elenco e' quella di
     `shared/model-catalog.js`: si tiene finche' il provider resta quello, e
     uno non arrivato — l'eccezione della chiamata o lo stato `error` che il
     server risponde con un 200 — si richiede alla prossima apertura. Tenuto,
     la stanza diceva «non e' arrivato» fino al riavvio della casa, che e' il
     launcher e vive per giorni. */
  async _loadModels(provider) {
    if (!provider || !this.modelsEl) return;
    const p = this._provider(provider);
    if (p) this._askedFor = { name: p.name, key: ModelCatalogs.key(p) };
    const asked = this.catalogs.load(p);
    this._paintModels();
    if (!(await asked)) return;
    /* Il ridisegno si salta se nel frattempo hai cambiato marca. Non e' quel
       che impedisce a una risposta in ritardo di scavalcare l'elenco che stai
       leggendo — quello lo fa `_paintModels`, che dipinge **il provider
       guardato** e non quello appena arrivato: e' solo un ridisegno che non
       serve a nessuno. */
    if (this.viewing === provider) this._paintModels();
  }

  _paint() {
    this._paintBrands();
    this._paintModels();
  }

  /* Le mattonelle si ridisegnano a ogni passaggio: l'elenco dei provider
     cambia da sotto (una chiave salvata cambia `configured`), ed e' corto. */
  _paintBrands() {
    if (!this.brandsEl) return;
    const list = this.data?.providers || [];
    const names = tileNames(list);
    this.brandsEl.replaceChildren();
    for (const [i, p] of list.entries()) {
      const tile = document.createElement('button');
      tile.type = 'button';
      tile.className = 'home-brand';
      tile.dataset.provider = p.name;
      tile.setAttribute('role', 'radio');
      const active = p.name === this.data?.default_provider;
      /* Due cose diverse, e vanno dette diversamente: **acceso** e' chi
         risponde adesso, **guardato** e' l'elenco che stai leggendo. */
      tile.classList.toggle('is-on', active);
      tile.classList.toggle('is-viewing', p.name === this.viewing);
      tile.setAttribute('aria-checked', String(active));

      const dot = document.createElement('span');
      dot.className = 'home-brand-dot';
      dot.style.background = getProviderBrand(p.name).color;
      tile.appendChild(dot);

      const name = document.createElement('span');
      name.className = 'home-brand-name';
      name.textContent = names[i];
      tile.appendChild(name);

      /* Chi risponde porta il segno, e non solo un anello d'accento: nei temi
         chiari `--overlay` e `--overlay-strong` sono quasi lo stesso bianco, e
         a schermo non si distingueva quale elenco stessi leggendo (visto sul
         rig, tema Y2K). Il segno prende `currentColor`, quindi resta leggibile
         sia sulla pastiglia piena sia su quella vuota. */
      if (active) {
        const mark = document.createElement('i');
        mark.className = 'ti ti-check';
        mark.setAttribute('aria-hidden', 'true');
        tile.appendChild(mark);
      }
      this.brandsEl.appendChild(tile);
    }
    if (this.brandsValue) this.brandsValue.textContent = this.value();
    this._paintKey();
    this._paintBase();
  }

  _paintKey() {
    if (!this.keyRow) return;
    const p = this._provider(this.viewing);
    this.keyRow.hidden = !p;
    if (!p) return;
    if (this.keyHint) {
      this.keyHint.textContent = p.api_key_hint || i18n.t('home.model.keyNone');
      this.keyHint.classList.toggle('is-faint', !p.api_key_hint);
    }
    if (this.keyBtn) {
      this.keyBtn.textContent = i18n.t(
        p.api_key_hint ? 'home.model.keyChange' : 'home.model.keyAdd',
      );
    }
  }

  /* L'indirizzo della marca guardata (o che e' quello di fabbrica), col
     certificato accanto se ne ha uno; e sotto, toglierla. */
  _paintBase() {
    const p = this._provider(this.viewing);
    if (this.baseRow) this.baseRow.hidden = !p;
    if (this.removeBtn) this.removeBtn.hidden = !p;
    if (!p) return;
    if (this.baseLabel) this.baseLabel.textContent = i18n.t('home.model.edit.base');
    if (this.baseHint) {
      const base = p.api_base || i18n.t('home.model.edit.baseDefault');
      this.baseHint.textContent = p.ca_bundle ? `${base} · ${i18n.t('home.model.edit.caSet')}` : base;
      this.baseHint.classList.toggle('is-faint', !p.api_base);
    }
    if (this.editBtn) this.editBtn.textContent = i18n.t('home.model.edit.change');
    if (this.removeBtn) this.removeBtn.textContent = i18n.t('home.model.edit.remove', { name: this.viewName() });
  }

  _paintModels() {
    if (!this.modelsEl) return;
    const p = this._provider(this.viewing);
    if (this.modelsLabel) {
      this.modelsLabel.textContent = p
        ? i18n.t('home.model.models', { provider: this.viewName() })
        : i18n.t('home.model.none');
    }
    const catalog = this.catalogs.get(p);
    const current = this.data?.agent?.model || '';
    const active = this.viewing === this.data?.default_provider;
    /* Il modello in uso sta in cima **anche se il provider non lo elenca**:
       puo' essere un id scritto a mano nel file di configurazione, o l'elenco puo' non
       essere arrivato. Non vederlo da nessuna parte vorrebbe dire una stanza
       che non risponde alla domanda che ha in testa. */
    /* E sta in cima sempre, non solo quando manca: in quinta riga di un
       elenco lungo non si vedeva senza scorrere. */
    const rows = catalog.models.filter((id) => !(active && id === current));
    if (active && current) rows.unshift(current);

    this.modelsEl.replaceChildren();
    for (const id of rows) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'home-model';
      row.dataset.model = id;
      const on = active && id === current;
      row.classList.toggle('is-on', on);
      row.setAttribute('aria-checked', String(on));
      row.setAttribute('role', 'radio');

      const name = document.createElement('span');
      name.className = 'home-model-id';
      name.textContent = id;
      row.appendChild(name);

      const mark = document.createElement('i');
      mark.className = on ? 'ti ti-check' : 'ti';
      mark.setAttribute('aria-hidden', 'true');
      row.appendChild(mark);
      this.modelsEl.appendChild(row);
    }
    this._sayModels(catalog, rows.length);
  }

  /* Perche' l'elenco e' corto o vuoto. Gli stati del server (`not_configured`,
     `rejected`, `missing_api_base`, `error`) e il `loading` del client hanno una
     frase ciascuno: `message` e' diagnostica in inglese, e in casa la lingua
     e' quella del telefono. Se lo stato non si riconosce si mostra comunque
     quel che il server ha detto, che e' meglio del silenzio. */
  _sayModels(catalog, howMany) {
    if (!this.modelsNote) return;
    const keys = {
      ...CATALOG_NOTE_KEYS,
      missing_api_base: 'home.model.needsBase',
      error: 'home.model.listFailed',
    };
    const key = keys[catalog.status];
    const text = key ? i18n.t(key) : (howMany ? '' : catalog.message || '');
    this.modelsNote.textContent = text;
    this.modelsNote.hidden = !text;
  }

  _sayRestart(serve) {
    if (!this.restartNote) return;
    this.restartNote.hidden = !serve;
    if (serve) this.restartNote.textContent = i18n.t('home.model.restart');
  }
}
