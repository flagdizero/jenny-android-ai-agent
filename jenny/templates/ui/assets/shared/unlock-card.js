/** La casa — la scheda di una fermata del moderatore (`agent_ui.moderator_stop`).
 *
 *  Il moderatore (`jenny/security/moderator.py`) ha fermato qualcosa che Jenny
 *  voleva fare, o non ha risposto in tempo. Invece di una frase che chiede un
 *  «sì» da scrivere, la scheda dice cosa non è stato fatto e offre due scelte,
 *  una sotto l'altra (come Claude Code):
 *
 *  - **Sì, solo questa volta**: `moderator.unlock` con il gettone della scheda.
 *    Il server apre da sé il turno nuovo: da qui non parte nessun messaggio;
 *  - **Sì, e non chiedere più per** (solo se la scheda porta `always`): le
 *    regole che resterebbero permesse, in monospazio; `moderator.unlock` con
 *    `always: true`. Se `always` manca o è vuoto, c'è solo la prima scelta;
 *  - una scheda di **promemoria fermato** (`reminder: {name, at}`) ha un'altra
 *    intestazione e sopra il titolo il nome e l'ora del promemoria;
 *  - le scelte sono vive solo se la scheda è l'ultima cosa del filo e il gettone
 *    non è scaduto (`expires`, in millisecondi). Un messaggio nuovo, dell'utente
 *    o di Jenny, glielo toglie (`retireUnlockCards`, chiamata da `home-chat.js`);
 *    scaduto ma ancora ultimo, resta il tasto spento col perché.
 *
 *  La disegna il codice: il testo del messaggio è il ripiego per chi non la
 *  disegna. Il testo delle voci è dato del turno: passa da `textContent`.
 */

import { button, el, icon } from './dom.js';
import { i18n } from './i18n.js';
import { showToast } from './utils.js';
import { wsManager } from './ws-manager.js';

const t = (key, params) => i18n.t(`unlockCard.${key}`, params);
const TOKEN_RE = /^[A-Za-z0-9._:-]{1,256}$/;
/* Le schede ancora in cerca di un ultimo posto: servono a toglier loro il tasto. */
const cards = new Set();

/** La scheda che `agent_ui` porta, o `null`. */
export function unlockOf(agentUi) {
  const card = agentUi?.moderator_stop;
  if (!card || typeof card !== 'object') return null;
  if (typeof card.token !== 'string' || !TOKEN_RE.test(card.token)) return null;
  if (!Array.isArray(card.what) || !card.what.some((w) => typeof w === 'string' && w)) return null;
  return card;
}

function timeOf(ms) {
  return new Date(ms).toLocaleTimeString(i18n.locale, { hour: '2-digit', minute: '2-digit' });
}

/** «oggi alle 14:00», «domani alle 09:30», o il giorno per esteso. */
function whenOf(ms, now = Date.now()) {
  const time = timeOf(ms);
  const day = (n) => new Date(n).setHours(0, 0, 0, 0);
  const diff = Math.round((day(ms) - day(now)) / 86400000);
  if (diff === 0) return t('todayAt', { time });
  if (diff === 1) return t('tomorrowAt', { time });
  const date = new Date(ms).toLocaleDateString(i18n.locale, { day: 'numeric', month: 'long' });
  return t('dateAt', { date, time });
}

class UnlockCard {
  constructor(card) {
    this.token = card.token;
    this.silent = card.kind === 'silent';
    this.what = card.what.filter((w) => typeof w === 'string' && w);
    this.expires = Number(card.expires) || 0;
    // Regole offerte da «non chiedere più»: dato del turno, solo testo.
    this.always = (Array.isArray(card.always) ? card.always : [])
      .map((a) => (a && typeof a.rule === 'string' ? a.rule : ''))
      .filter(Boolean);
    const rem = card.reminder;
    this.reminder = rem && typeof rem === 'object' && typeof rem.name === 'string' && rem.name
      ? { name: rem.name, at: Number(rem.at) || 0 } : null;
    this.mode = 'once';     // once | always: quale scelta e' stata premuta
    this.last = true;       // finche' nessuno gli mette qualcosa sotto
    this.state = 'open';    // open | busy | used | gone
    this.usedAt = 0;
    this.node = el('div', 'home-unlock');
    this.timer = null;
    this.paint();
    cards.add(this);
  }

  expired() {
    return !(Date.now() < this.expires);
  }

  /** Non e' piu' l'ultima: niente tasto. */
  retire() {
    if (!this.last) return;
    this.last = false;
    clearTimeout(this.timer);
    this.paint();
  }

  /* Allo scadere il tasto si spegne da solo, se la scheda e' ancora l'ultima. */
  arm() {
    clearTimeout(this.timer);
    const wait = this.expires - Date.now();
    // Oltre ~24 giorni setTimeout sfora: un gettone cosi' lungo non esiste.
    if (this.last && this.state === 'open' && wait > 0 && wait < 2 ** 31) {
      this.timer = setTimeout(() => this.paint(), wait + 50);
    }
  }

  paint() {
    const live = this.last && this.state !== 'used' && this.state !== 'gone' && !this.expired();
    const muted = !this.last || this.state === 'gone' || (this.expired() && this.state !== 'used');
    const kicker = el('div', `home-unlock-kicker${muted ? ' is-muted' : ''}`);
    kicker.append(icon(this.silent ? 'ti-shield-question' : 'ti-shield-x'),
      el('span', null, t(this.reminder ? 'kickerReminder' : this.silent ? 'kickerSilent' : 'kicker')));
    const parts = [kicker];
    if (this.reminder) {
      const head = el('div', 'home-unlock-rhead');
      head.append(icon('ti-alarm'), el('b', null, this.reminder.name));
      if (this.reminder.at) head.append(el('span', null, `· ${whenOf(this.reminder.at)}`));
      parts.push(head);
    }
    const many = this.what.length > 1;
    const base = this.silent ? 'titleSilent' : 'title';
    parts.push(el('div', 'home-unlock-title', many
      ? t(`${base}Many`, { n: this.what.length })
      : t(`${base}One`, { what: this.what[0] })));
    if (many) {
      const list = el('ul', 'home-unlock-list');
      for (const item of this.what) {
        const li = el('li');
        li.append(icon('ti-point'), el('span', null, item));
        list.appendChild(li);
      }
      parts.push(list);
    }
    if (this.state === 'used') {
      const always = this.mode === 'always';
      const done = el('div', 'home-unlock-done');
      done.append(icon(always ? 'ti-infinity' : 'ti-lock-open'),
        el('span', null, t(always ? 'alwaysAt' : 'unlockedAt', { time: timeOf(this.usedAt) })));
      parts.push(done);
    } else if (this.last) {
      const opts = el('div', 'home-unlock-opts');
      const once = button(`home-unlock-opt${live ? ' is-main' : ''}`, null, () => this.press(false));
      once.append(icon('ti-lock-open'), el('span', null, t('once')));
      once.disabled = !live || this.state === 'busy';
      opts.appendChild(once);
      if (this.always.length) {
        const forever = button('home-unlock-opt is-always', null, () => this.press(true));
        forever.append(icon('ti-infinity'), el('span', null, t('always')));
        const rules = el('span', 'home-unlock-rules');
        for (const rule of this.always) rules.appendChild(el('code', null, rule));
        forever.appendChild(rules);
        forever.disabled = !live || this.state === 'busy';
        opts.appendChild(forever);
      }
      parts.push(opts);
      if (!live) parts.push(el('span', 'home-unlock-note', t('expired')));
    }
    this.node.className = `home-unlock${muted ? ' is-muted' : ''}`;
    this.node.replaceChildren(...parts);
    this.arm();
  }

  async press(always) {
    if (this.state !== 'open' || !this.last || this.expired()) return;
    this.state = 'busy';
    this.node.querySelectorAll('.home-unlock-opt').forEach((b) => { b.disabled = true; });
    try {
      await wsManager.request('moderator.unlock',
        always ? { token: this.token, always: true } : { token: this.token });
    } catch (err) {
      if (err?.code === 'gone') {
        this.state = 'gone';
      } else {
        this.state = 'open';
        showToast(t('failed'), 'error');
      }
      this.paint();
      return;
    }
    this.state = 'used';
    this.mode = always ? 'always' : 'once';
    this.usedAt = Date.now();
    this.paint();
  }
}

/** Il nodo della scheda, o `null` se *card* non e' una scheda di sblocco. */
export function unlockCardNode(card) {
  // Anche il record riletto (`moderatorStop`) passa dallo stesso controllo.
  const ok = unlockOf({ moderator_stop: card });
  return ok ? new UnlockCard(ok).node : null;
}

/** Toglie il tasto alle schede che non sono piu' l'ultima cosa del filo.
 *
 *  Con *toTop* il nodo entra in cima (storia piu' vecchia): perdono il tasto le
 *  schede che porta lui; altrimenti tutte quelle fuori da *root*. */
export function retireUnlockCards(root, toTop = false) {
  for (const card of [...cards]) {
    const inside = Boolean(root?.contains(card.node));
    if (toTop ? inside : !inside) {
      card.retire();
      cards.delete(card);
    }
  }
}
