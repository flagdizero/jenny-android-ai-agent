/* «Usa il telefono», nella stanza di Jenny: le mani sulle altre app.
 *
 * Un interruttore, e niente che sulla pagina non faccia qualcosa:
 *
 *   - l'interruttore: spento, Jenny non tocca le altre app; acceso, le usa
 *     tutte, e prima di toccarne una che non le hai nominato tu, o di premere
 *     un tasto che costa, guarda il moderatore (`security/moderator.py`);
 *   - il servizio di accessibilita' di Android, che si accende solo da li':
 *     qui lo si dice e ci si porta l'utente.
 *
 * Fino al 14/12/2026 sotto c'era l'elenco delle app installate, ognuna col suo
 * interruttore («le usa senza chiedere»), e per le altre una domanda con Ok,
 * Sempre e No. Le domande le ha prese il moderatore, e l'elenco non avrebbe
 * piu' fatto niente.
 *
 * Lo stato arriva dalla sezione `phone` di `/api/settings` (`phone_api.py`).
 * Dove il telefono non c'e' (`available` falso) la sezione non compare.
 */

import { api } from './shared/api-client.js';
import { rpc } from './shared/rpc-client.js';
import { i18n } from './shared/i18n.js';
import { botName } from './shared/bot-name.js';

export class HomePhone {
  /** @param onChange  l'interruttore e' cambiato: la riga di lei in
   *    Impostazioni («flottante · telefono») si riscrive. */
  constructor({ onChange } = {}) {
    this._onChange = onChange;
    this.root = document.getElementById('home-jenny-phone');
    this.label = document.getElementById('home-jenny-phone-label');
    this.switch = document.getElementById('home-jenny-phone-switch');
    this.note = document.getElementById('home-jenny-phone-note');
    this.allow = document.getElementById('home-jenny-phone-allow');
    this.section = null;
    this.switch?.addEventListener('click', () => this.toggle());
    this.allow?.addEventListener('click', () => this.openService());
    /* Il servizio si accende e si spegne in Android, fuori da qui: tornando
       nell'app lo stato si rilegge. Prima restava quello dell'apertura delle
       Impostazioni, e a servizio spento la pagina non lo diceva (Titan,
       23/11/2026). */
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') this.refresh();
    });
  }

  /** Rilegge la sezione dal server, se la pagina la sta mostrando. */
  async refresh() {
    if (!this.section?.available || !this.root || this.root.offsetParent === null) return;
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
    this._onChange?.();
  }

  /** Acceso, spento o `null`: non si sa, o qui il telefono non c'e'. */
  get state() {
    return this.section?.available ? this.on : null;
  }

  get on() {
    return !!this.section && this.section.mode !== 'off';
  }

  async toggle() {
    if (!this.section) return;
    try {
      const payload = await rpc.phone('update', { mode: this.on ? 'off' : 'confirm' });
      if (payload?.phone) this.section = payload.phone;
    } catch (err) {
      console.warn('home.phone: not updated', err);
    }
    this.render();
    this._onChange?.();
  }

  async openService() {
    try {
      await api.openPhoneService();
    } catch (err) {
      console.warn('home.phone: accessibility settings not opened', err);
    }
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
  }
}
