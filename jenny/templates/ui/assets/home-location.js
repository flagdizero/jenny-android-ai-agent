/* «Posizione», nella stanza di Jenny: se lei puo' sapere dove sei.
 *
 * E' una cosa che Jenny sa di te,
 * come «Usa il telefono» e' una cosa che fa per te, e sta accanto a quella.
 *
 * L'interruttore dice la preferenza, non se Android la concede: acceso col
 * permesso negato la posizione non arriva, e niente lo diceva (collaudo del
 * 27/09/2026). Per questo sotto c'e' l'avviso col suo tasto, solo nel guscio
 * Android e solo quando serve.
 *
 * Lo stato arriva dalla sezione `location` di `/api/settings`.
 */

import { api } from './shared/api-client.js';
import { i18n } from './shared/i18n.js';
import { botName } from './shared/bot-name.js';
import { showToast } from './shared/utils.js';

const t = (key, params) => i18n.t(`settings.location.${key}`, params);

export class HomeLocation {
  /** @param onChange  l'interruttore e' cambiato: la riga di lei in
   *    Impostazioni («flottante · posizione») si riscrive. */
  constructor({ onChange } = {}) {
    this._onChange = onChange;
    this.root = document.getElementById('home-jenny-location');
    this.label = document.getElementById('home-jenny-location-label');
    this.toggle = document.getElementById('home-jenny-location-toggle');
    this.note = document.getElementById('home-jenny-location-note');
    this.denied = document.getElementById('home-jenny-location-denied');
    this.allow = document.getElementById('home-jenny-location-allow');
    this.section = null;
    this.toggle?.addEventListener('click', () => this.set(!this.section?.enabled));
    this.root?.querySelector('.home-row')?.addEventListener('click', (e) => {
      if (!e.target.closest('.home-switch')) this.set(!this.section?.enabled);
    });
    this.allow?.addEventListener('click', () => this.ask());
    /* Il permesso si concede fuori dalla WebView: l'esito torna come evento
       (`MainActivity`), o rientrando nell'app. */
    const again = () => this.render();
    window.addEventListener('jenny-location-permission', again);
    document.addEventListener('visibilitychange', again);
  }

  /** La sezione `location` di `/api/settings`, o `null` se non si sa. */
  paint(section) {
    this.section = section;
    this.render();
  }

  /** Accesa, spenta o `null` se non si sa. */
  get state() {
    return this.section ? Boolean(this.section.enabled) : null;
  }

  async set(enabled) {
    if (!this.section) return;
    const before = this.section;
    this.section = { ...before, enabled };
    this.render();
    this._onChange?.();
    /* Accenderla senza il permesso vuol dire chiederlo, nello stesso tocco:
       e' quel che Android vuole per mostrare la domanda. */
    if (enabled) this.ask();
    try {
      await api.updateLocation({ enabled: enabled ? '1' : '0' });
      showToast(t(enabled ? 'on' : 'off'));
    } catch {
      this.section = before;
      this.render();
      this._onChange?.();
      showToast(i18n.t('settings.saveError'), 'error');
    }
  }

  /** Chiede il permesso ad Android; se non puo' piu' chiederlo, il guscio
   *  apre la scheda di Jenny nelle impostazioni di sistema. */
  ask() {
    const native = window.JennyNative;
    if (typeof native?.requestLocationPermission !== 'function') return;
    if (!this._granted()) native.requestLocationPermission();
  }

  /* Fuori da Android non c'e' un permesso da chiedere: vale come concesso. */
  _granted() {
    const native = window.JennyNative;
    if (typeof native?.hasLocationPermission !== 'function') return true;
    try { return !!native.hasLocationPermission(); } catch { return true; }
  }

  applyTranslations() {
    this.render();
  }

  render() {
    if (!this.root) return;
    const s = this.section;
    this.root.hidden = !s;
    if (!s) return;
    const on = Boolean(s.enabled);
    this.label.textContent = t('enable');
    this.toggle.classList.toggle('is-on', on);
    this.toggle.setAttribute('aria-checked', on ? 'true' : 'false');
    this.toggle.setAttribute('aria-label', t('enable'));
    this.note.textContent = t('hint', { name: botName.get() });
    const missing = on && !this._granted();
    this.denied.hidden = !missing;
    this.denied.textContent = t('denied');
    this.allow.hidden = !missing || typeof window.JennyNative?.requestLocationPermission !== 'function';
    this.allow.textContent = t('allow');
  }
}
