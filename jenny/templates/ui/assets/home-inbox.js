/** La casa — «piante ha scritto»: i quaderni con risposte che non hai letto.
 *
 *  Un promemoria di quaderno risponde nella chat del quaderno. La notifica
 *  Android passa; qui resta un segno finché non apri quella chat:
 *
 *  - **la pastiglia sopra il campo**, dove sta quella dei risvegli: un quaderno
 *    («🅿 piante ha scritto · 18:30 ›», il tocco ci porta dentro) o piu' d'uno
 *    (le iniziali, i nomi e il conto; il tocco apre il foglio «Hanno scritto»);
 *  - **il pallino** su «Quaderni» nella fila e **il bollino** sulla copertina,
 *    che disegnano la fila e la pagina Quaderni con quel che questo modulo sa.
 *
 *  **Non e' un messaggio**: non entra in nessuna conversazione, quindi nemmeno
 *  nel contesto di Jenny. Lo stato sta sul gateway (`webui/notebook_inbox.py`):
 *  lo riempie il canale a ogni risposta consegnata nella chat di un quaderno, e
 *  lo svuota questo modulo quando quella chat e' a schermo (`settle`). Per
 *  qualunque strada ci arrivi — la pastiglia, la notifica, la copertina — si
 *  spengono insieme pastiglia, pallino, bollino e (lato Android) la notifica.
 *
 *  Si rilegge all'avvio, al frame `notebook_inbox_changed` e quando torni a
 *  guardare la casa.
 */

import { rpc } from './shared/rpc-client.js';
import { i18n } from './shared/i18n.js';
import { button, el, icon } from './shared/dom.js';
import { chatTime } from './shared/chat-time.js';
import { closeActionSheet, openActionSheet, sheetHead } from './shared/sheet.js';
import { initialOf, paintSpine } from './shared/spines.js';

/** Quanti quaderni la pastiglia nomina: oltre, «+N». */
export const NAMES_SHOWN = 3;

/** Le voci da mostrare: tutte, tranne quella del quaderno in cui sei. */
export function shownEntries(entries, here) {
  return (Array.isArray(entries) ? entries : []).filter((e) => e && e.name && e.name !== here);
}

/** Quante risposte non lette in tutto. */
export function totalCount(entries) {
  return (entries || []).reduce((sum, e) => sum + (Number(e.count) || 0), 0);
}

/** I nomi come si leggono in fila, con la congiunzione della lingua: pezzi
 *  `{name}` (in grassetto nella pastiglia) e `{text}` (virgole, «e»). */
export function nameParts(names, locale) {
  const list = names.slice(0, NAMES_SHOWN);
  const extra = names.length - list.length;
  let parts;
  try {
    parts = new Intl.ListFormat(locale || undefined, { type: 'conjunction' })
      .formatToParts(list)
      .map((p) => (p.type === 'element' ? { name: p.value } : { text: p.value }));
  } catch {
    parts = list.flatMap((name, i) => (i ? [{ text: ', ' }, { name }] : [{ name }]));
  }
  if (extra > 0) parts.push({ text: ` ${i18n.t('home.inbox.more', { n: extra })}` });
  return parts;
}

/** Il quadratino col colore e l'iniziale della copertina di *name*. */
export function miniCover(name, cls = 'home-inbox-mini') {
  const node = el('span', cls, initialOf(name));
  node.setAttribute('aria-hidden', 'true');
  paintSpine(node, name);
  return node;
}

/** Due bollini su una copertina (il piano aperto e le risposte non lette):
 *  uno accanto all'altro, con un'etichetta sola per TalkBack. */
export function joinBadges(...badges) {
  const shown = badges.filter(Boolean);
  if (shown.length < 2) return shown[0] || null;
  const box = el('span', 'home-who-badges');
  box.dataset.label = shown.map((b) => b.dataset.label || b.textContent).join(', ');
  box.append(...shown);
  return box;
}

export class HomeInbox {
  /** @param pill   `#home-inbox`, la pastiglia sopra il campo.
   *  @param sheet  `#home-inbox-sheet`, il foglio «Hanno scritto».
   *  @param here   `() => nome`: il quaderno la cui chat e' a schermo **adesso**
   *                (e la casa e' davanti), o `null`. Le sue risposte sono lette.
   *  @param current `() => nome`: il quaderno della conversazione della chat,
   *                anche se non e' a schermo; la pastiglia non lo nomina.
   *  @param onOpen  il tocco su un quaderno (pastiglia o riga del foglio).
   *  @param onSeen  una voce appena segnata letta, con `divider` vero se la
   *                chat e' arrivata a schermo adesso (v. `settle`).
   *  @param onChange ogni volta che l'elenco cambia: la fila e le copertine. */
  constructor({ pill, sheet, here, current, onOpen, onSeen, onChange } = {}) {
    this.pill = pill || document.getElementById('home-inbox');
    this.sheet = sheet || document.getElementById('home-inbox-sheet');
    this.here = here || (() => null);
    this.current = current || (() => null);
    this.onOpen = onOpen || null;
    this.onSeen = onSeen || null;
    this.onChange = onChange || null;
    this.entries = [];
    this._sig = '[]';
    this.pill?.addEventListener('click', () => this._tap());
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState !== 'hidden') this.refresh();
    });
  }

  /** Il frame `notebook_inbox_changed`: qualcuno ha scritto, o letto. */
  handleFrame(msg) {
    if (msg?.event !== 'notebook_inbox_changed') return;
    this.refresh();
  }

  async refresh() {
    let out;
    try {
      out = await rpc.inbox('list');
    } catch {
      return;   // il gateway non risponde: i segni restano com'erano
    }
    this.entries = Array.isArray(out?.inbox) ? out.inbox : [];
    /* Una risposta arrivata mentre guardi quella chat: la vedi arrivare, ed
       e' gia' letta. Niente riga «Nuovo» sopra un messaggio che hai sotto gli
       occhi. */
    this.settle({ divider: false });
  }

  /** La chat di un quaderno e' a schermo: le sue risposte sono lette.
   *
   *  *divider*: la chat e' appena arrivata a schermo (ci sei entrato, o sei
   *  tornato a guardare la casa), quindi c'e' un confine fra quel che avevi
   *  letto e quel che e' arrivato dopo, e chi apre la chat lo disegna. */
  settle({ divider = true } = {}) {
    const here = this.here();
    const entry = here ? this.entries.find((e) => e.name === here) : null;
    if (!entry) {
      this._draw();
      return null;
    }
    this.entries = this.entries.filter((e) => e !== entry);
    this._draw();
    rpc.inbox('seen', { name: entry.name }).catch(() => {
      /* Non segnata: alla prossima lettura torna, e si risegna. */
    });
    this.onSeen?.(entry, { divider });
    return entry;
  }

  /** La voce di *name*, o `null`. */
  unread(name) {
    return this.entries.find((e) => e.name === name) || null;
  }

  /** Il bollino sulla copertina di *name*, o `null`. */
  badgeFor(name) {
    const entry = this.unread(name);
    if (!entry) return null;
    const badge = el('span', 'home-inbox-badge', String(entry.count));
    badge.dataset.label = i18n.t('home.inbox.badge', { n: entry.count });
    return badge;
  }

  applyTranslations() {
    this._draw();
  }

  _shown() {
    return shownEntries(this.entries, this.current());
  }

  _draw() {
    const shown = this._shown();
    if (this.pill) {
      this.pill.hidden = !shown.length;
      if (shown.length) this._fillPill(shown);
    }
    if (this.sheet?.open) {
      if (shown.length > 1) this._fillSheet(shown);
      else closeActionSheet(this.sheet);
    }
    /* Solo se e' cambiato qualcosa: ogni ritorno alla chat passa di qui
       (`settle`), e ridisegnare i Quaderni a vuoto costa. */
    const sig = JSON.stringify(this.entries.map((e) => [e.name, e.count]));
    if (sig !== this._sig) {
      this._sig = sig;
      this.onChange?.(this.entries);
    }
  }

  _fillPill(shown) {
    const text = el('span', 'home-inbox-text');
    if (shown.length === 1) {
      const [entry] = shown;
      text.append(el('b', null, entry.name), ` ${i18n.t('home.inbox.wrote')}`);
      const when = chatTime(entry.last_at);
      this.pill.replaceChildren(miniCover(entry.name), text,
        ...(when ? [el('span', 'home-inbox-when', `· ${when}`)] : []),
        el('span', 'home-inbox-go'));
      this.pill.setAttribute('aria-label', i18n.t('home.inbox.oneLabel', { name: entry.name }));
      return;
    }
    const minis = el('span', 'home-inbox-minis');
    shown.slice(0, NAMES_SHOWN).forEach((e) => minis.appendChild(miniCover(e.name)));
    const names = shown.map((e) => e.name);
    for (const part of nameParts(names, i18n.locale)) {
      text.append(part.name !== undefined ? el('b', null, part.name) : part.text);
    }
    const total = totalCount(shown);
    this.pill.replaceChildren(minis, text, el('span', 'home-inbox-count', String(total)));
    this.pill.setAttribute('aria-label',
      i18n.t('home.inbox.manyLabel', { n: total, names: names.join(', ') }));
  }

  _tap() {
    const shown = this._shown();
    if (shown.length === 1) this.onOpen?.(shown[0].name);
    else if (shown.length > 1) this._fillSheet(shown);
  }

  _fillSheet(shown) {
    const rows = el('div', 'home-inbox-rows');
    for (const entry of shown) rows.appendChild(this._row(entry));
    openActionSheet(this.sheet, {
      closeLabel: i18n.t('home.inbox.close'),
      onClose: () => closeActionSheet(this.sheet),
      children: [...sheetHead(i18n.t('home.inbox.title'), i18n.t('home.inbox.sub')), rows],
    });
  }

  _row(entry) {
    const row = button('home-inbox-row', null, () => {
      closeActionSheet(this.sheet);
      this.onOpen?.(entry.name);
    });
    row.dataset.name = entry.name;
    row.appendChild(miniCover(entry.name, 'home-inbox-mini is-big'));
    const main = el('span', 'home-inbox-row-main');
    const top = el('span', 'home-inbox-row-top');
    const when = [chatTime(entry.last_at),
      entry.count > 1 ? i18n.t('home.inbox.newCount', { n: entry.count }) : '']
      .filter(Boolean).join(' · ');
    top.append(el('span', 'home-inbox-row-name', entry.name),
      el('span', 'home-inbox-row-when', when));
    main.appendChild(top);
    main.appendChild(el('span', 'home-inbox-row-text',
      entry.preview || i18n.t('home.inbox.noText')));
    if (entry.label) {
      const from = el('span', 'home-inbox-row-from');
      from.append(icon('ti-alarm'), entry.label);
      main.appendChild(from);
    }
    row.appendChild(main);
    return row;
  }
}
