/* «Usa il telefono», nella stanza di Jenny: le mani sulle altre app.
 *
 * Un interruttore e un elenco, e niente che sulla pagina non faccia qualcosa:
 *
 *   - l'interruttore: spento, Jenny non tocca le altre app;
 *   - acceso, tutte le app installate, ognuna col suo interruttore: quelle
 *     accese le usa senza chiedere, per le altre chiede prima (Ok vale una
 *     volta, Sempre accende l'app qui). «Tutte» e «Nessuna» in cima. Sotto le
 *     app, i siti messi su «Sempre» da una domanda, che da qui si spengono.
 *     L'elenco e' chiuso: la sua testa dice quante sono accese («3 su 28»), e
 *     un tocco lo apre;
 *   - il servizio di accessibilita' di Android, che si accende solo da li':
 *     qui lo si dice e ci si porta l'utente.
 *
 * Fino al 10/12/2026 c'erano tre modi (Spento / Chiede prima / Non chiede) e
 * sotto le sole app su «Sempre», uguali con tutti e tre: si leggevano come
 * «le app che usa in questo modo», e con «Non chiede» non contavano affatto.
 *
 * Lo stato arriva dalla sezione `phone` di `/api/settings` (`phone_api.py`),
 * le app installate da `/api/webui/android-apps` (quelle del launcher).
 * Dove il telefono non c'e' (`available` falso) la sezione non compare.
 */

import { api } from './shared/api-client.js';
import { rpc } from './shared/rpc-client.js';
import { i18n } from './shared/i18n.js';
import { botName } from './shared/bot-name.js';

/* Jenny stessa non e' un'app da usare con le mani. */
const SELF = 'com.flagdizero.jenny';

export class HomePhone {
  constructor() {
    this.root = document.getElementById('home-jenny-phone');
    this.label = document.getElementById('home-jenny-phone-label');
    this.switch = document.getElementById('home-jenny-phone-switch');
    this.note = document.getElementById('home-jenny-phone-note');
    this.allow = document.getElementById('home-jenny-phone-allow');
    this.apps = document.getElementById('home-jenny-phone-apps');
    this.appsHead = document.getElementById('home-jenny-phone-apps-head');
    this.appsBody = document.getElementById('home-jenny-phone-apps-body');
    this.appsTitle = document.getElementById('home-jenny-phone-apps-title');
    this.appsCount = document.getElementById('home-jenny-phone-apps-count');
    this.appsNote = document.getElementById('home-jenny-phone-apps-note');
    this.allBtn = document.getElementById('home-jenny-phone-all');
    this.noneBtn = document.getElementById('home-jenny-phone-none');
    this.list = document.getElementById('home-jenny-phone-list');
    this.section = null;
    /* Chiuso all'apertura della pagina: dice solo quante app sono accese. */
    this.expanded = false;
    /* Le app installate: `null` finche' non si sono lette, `[]` se non si
       possono leggere (allora l'elenco mostra solo quelle gia' accese). */
    this.installed = null;
    this._loading = null;
    this.switch?.addEventListener('click', () => this.toggleAll());
    this.appsHead?.addEventListener('click', () => {
      this.expanded = !this.expanded;
      this.render();
    });
    this.allow?.addEventListener('click', () => this.openService());
    this.allBtn?.addEventListener('click', () => this.trustEvery());
    this.noneBtn?.addEventListener('click', () => this._update({ forgetAll: true }));
    this.list?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-target]');
      if (btn) this.flip(btn.dataset.target);
    });
    /* Il servizio si accende e si spegne in Android, fuori da qui, e un'app
       si installa o si toglie: tornando nell'app stato ed elenco si
       rileggono. Prima restava quello dell'apertura delle Impostazioni, e a
       servizio spento la pagina non lo diceva (Titan, 23/11/2026). */
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') this.refresh();
    });
  }

  /** Rilegge la sezione dal server, se la pagina la sta mostrando. */
  async refresh() {
    if (!this.section?.available || !this.root || this.root.offsetParent === null) return;
    this.installed = null;
    try {
      const payload = await api.getSettings();
      if (payload?.phone) this.set(payload.phone);
    } catch (err) {
      console.warn('home.phone: state not reread', err);
    }
  }

  /** La sezione `phone` di `/api/settings`, o `null` se non si sa. */
  set(section) {
    this.section = section;
    this.render();
  }

  get on() {
    return !!this.section && this.section.mode !== 'off';
  }

  trustedSet() {
    return new Set((this.section?.trusted || []).map((t) => t.target));
  }

  async toggleAll() {
    if (!this.section) return;
    await this._update({ mode: this.on ? 'off' : 'confirm' });
  }

  async flip(target) {
    if (!this.section) return;
    const isOn = this.trustedSet().has(target);
    await this._update(isOn ? { forget: [target] } : { trust: [target] });
  }

  async trustEvery() {
    const trusted = this.trustedSet();
    const missing = (this.installed || []).map((a) => a.packageName).filter((p) => !trusted.has(p));
    if (missing.length) await this._update({ trust: missing });
  }

  async openService() {
    try {
      await api.openPhoneService();
    } catch (err) {
      console.warn('home.phone: accessibility settings not opened', err);
    }
  }

  async _update(params) {
    try {
      const payload = await rpc.phone('update', params);
      if (payload?.phone) this.section = payload.phone;
    } catch (err) {
      console.warn('home.phone: not updated', err);
    }
    this.render();
  }

  /** Legge le app installate una volta per apertura della pagina. */
  _loadInstalled() {
    if (this.installed !== null || this._loading) return;
    this._loading = api.getAndroidApps()
      .then((payload) => (Array.isArray(payload?.apps) ? payload.apps : []))
      .catch((err) => {
        console.warn('home.phone: installed apps not read', err);
        return [];
      })
      .then((apps) => {
        this.installed = apps.filter((a) => a?.packageName && a.packageName !== SELF);
        this._loading = null;
        this.render();
      });
  }

  render() {
    if (!this.root) return;
    const s = this.section;
    this.root.hidden = !s?.available;
    if (!s?.available) return;
    const name = botName.get();
    const on = this.on;
    if (this.label) this.label.textContent = i18n.t('settings.phone.title');
    if (this.switch) {
      this.switch.classList.toggle('is-on', on);
      this.switch.setAttribute('aria-checked', String(on));
    }
    /* Una frase sola: cosa manca per farla funzionare, oppure cosa fa. */
    const needsService = on && s.service === 'off';
    const unsupported = s.service === 'unsupported';
    if (this.note) {
      const key = unsupported ? 'settings.phone.unsupported'
        : needsService ? 'settings.phone.serviceOff'
        : on ? 'settings.phone.hint.on' : 'settings.phone.hint.off';
      this.note.textContent = i18n.t(key, { name });
      this.note.classList.toggle('is-warn', needsService || unsupported);
    }
    if (this.allow) {
      this.allow.hidden = !needsService;
      this.allow.textContent = i18n.t('settings.phone.openService');
    }
    if (this.apps) this.apps.hidden = !on || unsupported;
    if (!on || unsupported) return;
    this._loadInstalled();
    if (this.appsTitle) this.appsTitle.textContent = i18n.t('settings.phone.apps.title');
    if (this.appsHead) this.appsHead.setAttribute('aria-expanded', String(this.expanded));
    if (this.appsBody) this.appsBody.hidden = !this.expanded;
    if (this.appsCount) this.appsCount.textContent = this._count();
    if (this.appsNote) this.appsNote.textContent = i18n.t('settings.phone.apps.note', { name });
    if (this.allBtn) this.allBtn.textContent = i18n.t('settings.phone.apps.all');
    if (this.noneBtn) this.noneBtn.textContent = i18n.t('settings.phone.apps.none');
    this._renderList();
  }

  /** «3 su 28»: le accese fra quelle installate, piu' i siti accesi. Finche'
   *  l'elenco non arriva (o se non si legge), solo quante sono accese. */
  _count() {
    const trusted = this.trustedSet();
    const installed = this.installed || [];
    if (!installed.length) return i18n.t('settings.phone.apps.countOn', { on: trusted.size });
    /* Le righe dell'elenco: le app installate e, in fondo, i siti accesi.
       Contare i siti fra le accese e non nel totale dava «24 su 23» (Titan,
       10/12/2026). */
    const names = new Set(installed.map((a) => a.packageName));
    const sites = [...trusted].filter((t) => t.startsWith('link:')).length;
    const on = [...trusted].filter((t) => names.has(t)).length + sites;
    return i18n.t('settings.phone.apps.count', { on, total: installed.length + sites });
  }

  _renderList() {
    if (!this.list) return;
    const trusted = this.trustedSet();
    const rows = [];
    const shown = new Set();
    for (const app of this.installed || []) {
      shown.add(app.packageName);
      rows.push(this._row(app.packageName, app.label || app.packageName, app.icon,
        trusted.has(app.packageName)));
    }
    /* Quello che e' acceso e non sta fra le app lette: i siti, e tutte le
       accese finche' l'elenco non arriva o se non si puo' leggere. */
    for (const t of this.section?.trusted || []) {
      if (shown.has(t.target)) continue;
      if (this.installed && this.installed.length && !t.target.startsWith('link:')) continue;
      rows.push(this._row(t.target, t.label || t.target, null, true));
    }
    this.list.replaceChildren(...rows);
    if (this.allBtn) this.allBtn.disabled = !(this.installed || []).length;
    if (this.noneBtn) this.noneBtn.disabled = !trusted.size;
  }

  _row(target, label, icon, isOn) {
    const row = document.createElement('div');
    row.className = 'home-row home-phone-app';
    if (icon) {
      const img = document.createElement('img');
      img.className = 'home-phone-app-icon';
      img.src = icon;
      img.alt = '';
      row.append(img);
    }
    const text = document.createElement('span');
    text.className = 'home-row-label';
    text.textContent = label;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'home-switch';
    btn.classList.toggle('is-on', isOn);
    btn.setAttribute('role', 'switch');
    btn.setAttribute('aria-checked', String(isOn));
    btn.setAttribute('aria-label', label);
    btn.dataset.target = target;
    const knob = document.createElement('span');
    knob.className = 'home-switch-knob';
    btn.append(knob);
    row.append(text, btn);
    return row;
  }
}
