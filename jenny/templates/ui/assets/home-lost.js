/** La casa — la scheda di un riordino che ha tolto qualcosa (`agent_ui.dream_lost`).
 *
 *  Un passaggio di Dream partito da solo, a chat ferma, ha riscritto una pagina e
 *  ne sono cadute delle parti con dentro nomi o numeri. Prima lo diceva una frase
 *  con le parole staccate dal loro posto («non ci sono più: 3, Ada»), che non si
 *  capiva; adesso la scheda dice chi è stato e quando (il riordino, l'ora), cosa
 *  è sparito con le sue parole (un titolo col suo testo, o una frase), e cosa si
 *  può fare:
 *
 *  - **Rimetti com'era**: torna a prima del passaggio, con `turn.undo` sul suo
 *    turno (lo stesso di «Ho fatto · Torna a prima», `home-did.js`). Le note che
 *    il passaggio aveva sistemato tornano ad aspettare in fondo alla pagina.
 *    «Annulla» (`turn.redo`) rimette il riordino;
 *  - **Prima e dopo**: la pagina com'era, con in rosso quel che non c'è più
 *    (`turn.compare`, `jenny/agent/dream_card.py`);
 *  - **Va bene così**: la scheda si chiude in una riga (`turn.keep`), e resta
 *    chiusa riaprendo la chat. «Vedi» la riapre.
 *
 *  Le parti mostrate sono al massimo {@link SHOWN}, raggruppate per pagina: con
 *  nove parti su due pagine la scheda copriva più di uno schermo, e la chat
 *  spariva dietro un avviso (caso difficile della tela, 30/11/2026). Le altre si
 *  contano, e si vedono tutte in «Prima e dopo».
 *
 *  La disegna il codice (`dream_card.card`), come la scheda di un'altra Jenny: il
 *  testo del messaggio è il ripiego per chi non la disegna. Lo stato (aperta,
 *  tenuta, rimessa) sta sul server, nella riga del turno: riletta domani, la chat
 *  non lascia domande aperte.
 */

import { i18n } from './shared/i18n.js';
import { rpc } from './shared/rpc-client.js';
import { button, el, icon } from './shared/dom.js';
import { showToast, showUndo } from './shared/utils.js';

const t = (key, params) => i18n.t(`home.lost.${key}`, params);
/** Quante parti mostra la scheda, in tutto. */
export const SHOWN = 3;
const TURN_RE = /^[A-Za-z0-9._:-]{1,128}$/;
/* Lo stato già saputo di ogni turno, perché un nuovo disegno (la chat che si
   rifà da capo) non riparta da «aperta» per un attimo. */
const known = new Map();

/** La scheda che `agent_ui` porta, o `null`. */
export function lostOf(agentUi) {
  const card = agentUi?.dream_lost;
  return card && typeof card === 'object' && Array.isArray(card.pages) ? card : null;
}

function timeOf(ms) {
  const n = Number(ms);
  if (!(n > 0)) return '';
  return new Date(n).toLocaleTimeString(i18n.locale, { hour: '2-digit', minute: '2-digit' });
}

/* Le pagine della scheda con le loro parti, e quante sono in tutto. */
function pagesOf(card) {
  const pages = card.pages
    .filter((p) => p && typeof p.title === 'string' && p.title)
    .map((p) => ({
      title: p.title,
      items: (Array.isArray(p.items) ? p.items : [])
        .filter((i) => i && typeof i.head === 'string' && i.head),
      more: Math.max(0, Number(p.more) || 0),
    }));
  const total = pages.reduce((n, p) => n + p.items.length + p.more, 0);
  return { pages, total };
}

/* Il titolo di una pagina come rimando: tocca e si apre nel lettore, come un
   `[[pagina]]` in una risposta (`shared/wiki-refs.js`, `home-app.js`). */
function pageRef(title) {
  const btn = button('home-lost-ref', title, (event) => {
    event.stopPropagation();
    window.dispatchEvent(new CustomEvent('jenny:wiki-ref', { detail: { target: title, label: title } }));
  });
  return btn;
}

/* Una frase con dentro il rimando a una pagina: la chiave porta `{page}`, e il
   rimando prende il suo posto (il resto passa da `textContent`). */
function withPage(node, text, title) {
  const [before, after] = text.split('\u0000');
  node.append(document.createTextNode(before || ''), pageRef(title),
    document.createTextNode(after || ''));
  return node;
}

function countKey(base, n) {
  return `${base}${n === 1 ? 'One' : 'Many'}`;
}

function kicker(card, muted = false) {
  const row = el('div', `home-lost-kicker${muted ? ' is-muted' : ''}`);
  row.append(icon('ti-wand'),
    el('span', null, t(card.place === 'personal' ? 'kickerMain' : 'kicker')));
  const time = timeOf(card.at);
  if (time) row.appendChild(el('time', null, time));
  return row;
}

function itemNode(item) {
  const li = el('li', 'home-lost-item');
  const minus = el('span', 'home-lost-minus');
  minus.appendChild(icon('ti-minus'));
  const main = el('span', 'home-lost-main');
  const text = item.kind === 'text';
  main.appendChild(el('span', `home-lost-head${text ? ' is-text' : ''}`,
    text ? `«${item.head}»` : item.head));
  if (typeof item.ex === 'string' && item.ex) main.appendChild(el('span', 'home-lost-ex', item.ex));
  li.append(minus, main);
  return li;
}

/* Le parti, al massimo `SHOWN`, raggruppate per pagina; il resto contato. */
function listNode(pages, total) {
  const list = el('ul', 'home-lost-list');
  let shown = 0;
  for (const page of pages) {
    if (shown >= SHOWN) break;
    if (pages.length > 1) {
      const head = el('li', 'home-lost-page');
      head.append(icon('ti-file-text'), el('span', null, page.title));
      list.appendChild(head);
    }
    for (const item of page.items) {
      if (shown >= SHOWN) break;
      list.appendChild(itemNode(item));
      shown += 1;
    }
  }
  if (total > shown) list.appendChild(el('li', 'home-lost-more', t('more', { n: total - shown })));
  return list;
}

/* «Prima e dopo»: per ogni pagina, le righe di prima con segnate le sparite. */
function diffNode(pages) {
  const box = el('div', 'home-lost-diff');
  if (!pages.length) {
    box.appendChild(el('div', 'home-lost-diff-none', t('diffNone')));
    return box;
  }
  for (const page of pages) {
    const head = el('div', 'home-lost-diff-page');
    head.append(icon('ti-file-text'), el('span', null, t('diffHead', { page: page.title })));
    box.appendChild(head);
    for (const row of page.rows || []) {
      if (Array.isArray(row.gap)) {
        const names = row.gap.filter((x) => typeof x === 'string' && x);
        box.appendChild(el('div', 'home-lost-diff-row is-gap',
          names.length ? `… ${names.join(' · ')} …` : '…'));
        continue;
      }
      const cls = `home-lost-diff-row${row.gone ? ' is-gone' : ''}${row.h ? ' is-h' : ''}`;
      const line = el('div', cls);
      line.appendChild(el('span', null, typeof row.text === 'string' ? row.text : ''));
      box.appendChild(line);
    }
  }
  return box;
}

class LostCard {
  constructor(card) {
    this.card = card;
    this.turn = TURN_RE.test(card.turn || '') ? card.turn : '';
    const { pages, total } = pagesOf(card);
    this.pages = pages;
    this.total = total;
    this.node = el('div', 'home-lost');
    this.node.dataset.turn = this.turn;
    this.peek = false;   // «Vedi» su una scheda tenuta: aperta, ma tenuta
    this.paint(known.get(this.turn) || { state: 'open', kept: false });
    if (this.turn) this.refresh();
  }

  /** Lo stato dal server: la riga del turno (`turn.summaries`). */
  async refresh() {
    let answer;
    try {
      answer = await rpc.turn('summaries', { turns: [this.turn] });
    } catch {
      return;
    }
    const row = answer?.turns?.[this.turn];
    this.learn(row ? { state: row.state || 'open', kept: Boolean(row.kept) } : { state: 'open', kept: false });
  }

  learn(status) {
    known.set(this.turn, status);
    this.paint(status);
  }

  paint(status) {
    this.status = status;
    if (status.state === 'undone') this.paintUndone();
    else if (status.state === 'expired') this.paintLine('expired');
    else if (status.kept && !this.peek) this.paintLine('kept');
    else this.paintOpen();
  }

  paintOpen() {
    const { card, pages, total } = this;
    this.node.className = 'home-lost';
    const parts = [kicker(card)];
    const title = el('div', 'home-lost-title');
    if (pages.length === 1) {
      withPage(title, t(countKey('titleOne', total), { page: '\u0000', n: total }), pages[0].title);
    } else {
      title.textContent = t(countKey('titleMany', total), { count: pages.length, n: total });
    }
    parts.push(title, el('div', 'home-lost-why', t('why')));
    parts.push(listNode(pages, total));
    if (typeof card.tell === 'string' && card.tell) parts.push(el('p', 'home-lost-tell', card.tell));
    const acts = el('div', 'home-lost-acts');
    if (this.turn) {
      const back = button('home-lost-btn is-main', null, () => this.undo(back));
      back.append(icon('ti-arrow-back-up'), el('span', null, t('putBack')));
      const diff = button('home-lost-btn', null, () => this.toggleDiff(diff));
      diff.setAttribute('aria-expanded', 'false');
      diff.append(icon('ti-columns-2'), el('span', null, t('compare')));
      const keep = button('home-lost-btn is-quiet', t('keep'), () => this.keep(keep));
      acts.append(back, diff, keep);
    }
    parts.push(acts);
    this.node.replaceChildren(...parts);
  }

  /* Una scheda chiusa in una riga: tenuta, o troppo vecchia per tornare. */
  paintLine(kind) {
    const { card, pages, total } = this;
    this.node.className = 'home-lost is-done';
    const line = el('div', 'home-lost-done');
    line.appendChild(icon(kind === 'kept' ? 'ti-circle-check' : 'ti-history'));
    const text = el('span');
    if (pages.length === 1) {
      withPage(text, t(countKey(`${kind}One`, total), { page: '\u0000', n: total }), pages[0].title);
    } else {
      text.textContent = t(countKey(`${kind}Many`, total), { count: pages.length, n: total });
    }
    line.appendChild(text);
    if (kind === 'kept') {
      line.appendChild(button('home-lost-btn is-small', t('see'), () => {
        this.peek = true;
        this.paint(this.status);
      }));
    }
    this.node.replaceChildren(kicker(card, true), line);
  }

  paintUndone() {
    const { card, pages } = this;
    this.node.className = 'home-lost is-done';
    const line = el('div', 'home-lost-done');
    line.appendChild(icon('ti-check'));
    const text = el('span');
    if (pages.length === 1) withPage(text, t('undoneOne', { page: '\u0000' }), pages[0].title);
    else text.textContent = t('undoneMany', { count: pages.length });
    line.appendChild(text);
    const note = el('div', 'home-lost-why is-note', t('undoneNote'));
    const redo = button('home-lost-btn is-small', t('redo'), () => this.redo(redo));
    line.appendChild(redo);
    this.node.replaceChildren(kicker(card, true), line, note);
  }

  async undo(btn) {
    btn.disabled = true;
    let work;
    try {
      work = await rpc.turn('work', { turn: this.turn });
    } catch {
      showToast(t('failed'), 'error');
      btn.disabled = false;
      return;
    }
    if (work?.state === 'undone') {
      this.learn({ ...this.status, state: 'undone' });
      return;
    }
    if (!work?.expect_end) {
      const key = work?.running ? 'running' : work?.working ? 'working'
        : work?.state === 'expired' ? 'expired' : 'failed';
      showToast(t(key), 'error');
      btn.disabled = false;
      return;
    }
    try {
      await rpc.turn('undo', { turn: this.turn, expect_end: work.expect_end });
    } catch (err) {
      const key = { conflict: 'conflict', busy: 'working', running: 'running' }[err?.code] || 'failed';
      showToast(t(key), 'error');
      btn.disabled = false;
      return;
    }
    this.learn({ ...this.status, state: 'undone' });
    showUndo(t('undoneToast'), () => this.redo(null), { label: i18n.t('apps.undo') });
  }

  async redo(btn) {
    if (btn) btn.disabled = true;
    try {
      await rpc.turn('redo', { turn: this.turn });
    } catch {
      showToast(t('failed'), 'error');
      if (btn) btn.disabled = false;
      return;
    }
    this.peek = true;
    this.learn({ ...this.status, state: 'open' });
  }

  async keep(btn) {
    btn.disabled = true;
    try {
      await rpc.turn('keep', { turn: this.turn, kept: true });
    } catch {
      showToast(t('failed'), 'error');
      btn.disabled = false;
      return;
    }
    this.peek = false;
    this.learn({ ...this.status, kept: true });
  }

  async toggleDiff(btn) {
    const open = this.node.querySelector('.home-lost-diff');
    if (open) {
      open.remove();
      btn.setAttribute('aria-expanded', 'false');
      btn.classList.remove('is-on');
      return;
    }
    btn.disabled = true;
    let answer;
    try {
      answer = await rpc.turn('compare', { turn: this.turn });
    } catch {
      showToast(t('compareFailed'), 'error');
      btn.disabled = false;
      return;
    }
    btn.disabled = false;
    btn.setAttribute('aria-expanded', 'true');
    btn.classList.add('is-on');
    const acts = this.node.querySelector('.home-lost-acts');
    this.node.insertBefore(diffNode(Array.isArray(answer?.pages) ? answer.pages : []), acts);
  }
}

/** Il nodo della scheda, o `null` se *card* non è una scheda di perdita. */
export function lostCardNode(card) {
  if (!card || !Array.isArray(card.pages) || !card.pages.length) return null;
  return new LostCard(card).node;
}
