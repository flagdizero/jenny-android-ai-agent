/** La casa — «Sempre permesso».
 *
 *  Le regole che l'utente ha scelto sotto una scheda del moderatore («Sì, e non
 *  chiedere più per…», `shared/unlock-card.js`): quel che passa senza chiedere,
 *  in chat, nei promemoria e negli aiutanti. Una riga per regola, con «Togli».
 *  Togliere non chiede conferma: la prossima volta che il moderatore ferma la
 *  stessa cosa, la scheda offre di nuovo «non chiedere più».
 *
 *  Tutto passa dai comandi `moderator.rules.list` e `moderator.rules.remove`.
 *  Il testo delle regole è dato del turno: solo `textContent`.
 */

import { i18n } from './shared/i18n.js';
import { wsManager } from './shared/ws-manager.js';
import { button, el, icon } from './shared/dom.js';
import { showToast } from './shared/utils.js';

const t = (key, params) => i18n.t(`home.rules.${key}`, params);

/* L'icona per tipo di regola; un tipo che non c'e' qui prende quella del bullone. */
const KIND_ICONS = { web: 'ti-world', ssh: 'ti-terminal-2', app: 'ti-apps', app_send: 'ti-bolt' };

/** Quanto tempo fa, a parole: «2 ore fa», «ieri». */
export function sinceText(ms, now = Date.now()) {
  const rel = new Intl.RelativeTimeFormat(i18n.locale, { numeric: 'auto' });
  const minutes = Math.max(0, Math.round((now - ms) / 60000));
  if (minutes < 60) return rel.format(-minutes, 'minute');
  const hours = Math.round(minutes / 60);
  if (hours < 24) return rel.format(-hours, 'hour');
  return rel.format(-Math.round(hours / 24), 'day');
}

/** La riga grigia sotto una regola: da dove viene, quando, l'ultimo uso. */
export function metaText(rule, now = Date.now()) {
  // Il testo lo scrive il server, già nella lingua giusta («Dalla chat», «Dal quaderno …»).
  const origin = String(rule.origin || '');
  const made = new Date(rule.made_at).toLocaleDateString(i18n.locale, { day: 'numeric', month: 'short' });
  return rule.used_at
    ? t('meta', { origin, made, used: sinceText(rule.used_at, now) })
    : t('metaNever', { origin, made });
}

export class HomeRules {
  /** @param onChange  l'elenco e' cambiato: la riga di Impostazioni si riscrive. */
  constructor({ onChange } = {}) {
    this.body = document.getElementById('home-always-body');
    this.onChange = onChange;
    this.rules = null;
    this.busy = new Set();
    this._failed = false;
  }

  open() {
    this.render();
    return this.refresh();
  }

  /** Il valore della riga di Impostazioni: «3 regole», «nessuna». */
  value() {
    if (!this.rules) return '';
    const n = this.rules.length;
    if (!n) return t('none');
    return n === 1 ? t('countOne') : t('count', { n });
  }

  async refresh() {
    try {
      const answer = await wsManager.request('moderator.rules.list', {});
      this.rules = Array.isArray(answer?.rules) ? answer.rules : [];
      this._failed = false;
    } catch {
      this._failed = true;
    }
    this.render();
    this.onChange?.();
  }

  render() {
    if (!this.body) return;
    if (!this.rules) {
      this.body.replaceChildren(el('div', 'home-card-note', t(this._failed ? 'unavailable' : 'loading')));
      return;
    }
    const parts = [el('p', 'home-always-note', t('note'))];
    if (!this.rules.length) {
      const empty = el('div', 'home-always-empty');
      empty.append(icon('ti-infinity'), el('p', null, t('empty')));
      parts.push(empty);
    } else {
      const list = el('div', 'home-rows home-always-list');
      for (const rule of this.rules) list.appendChild(this._row(rule));
      parts.push(list);
    }
    this.body.replaceChildren(...parts);
  }

  _row(rule) {
    const node = el('div', 'home-row home-always-row');
    node.dataset.rule = rule.id;
    node.appendChild(icon(KIND_ICONS[rule.kind] || 'ti-bolt'));
    const text = el('span', 'home-row-label');
    text.append(el('span', 'home-always-label', rule.label),
      el('code', 'home-always-rule', rule.rule),
      el('span', 'home-always-meta', metaText(rule)));
    node.appendChild(text);
    const drop = button('home-always-drop', t('remove'), () => this._remove(rule, drop));
    drop.setAttribute('aria-label', t('removeLabel', { label: rule.label }));
    drop.disabled = this.busy.has(rule.id);
    node.appendChild(drop);
    return node;
  }

  async _remove(rule, btn) {
    if (this.busy.has(rule.id)) return;
    this.busy.add(rule.id);
    btn.disabled = true;
    try {
      await wsManager.request('moderator.rules.remove', { id: rule.id });
    } catch (err) {
      // `gone`: l'ha gia' tolta qualcun altro, la riga se ne va comunque.
      if (err?.code !== 'gone') {
        this.busy.delete(rule.id);
        btn.disabled = false;
        showToast(t('removeFailed'), 'error');
        return;
      }
    }
    this.busy.delete(rule.id);
    this.rules = (this.rules || []).filter((r) => r.id !== rule.id);
    this.render();
    this.onChange?.();
  }
}
