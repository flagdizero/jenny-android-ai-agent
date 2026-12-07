/** La scheda di un pezzo della bottega nella chat.
 *
 *  Jenny propone un pezzo con il link che le da' il tool `store`
 *  (`jenny://store/<id>`), da solo su una riga, come i posti
 *  (`shared/place-card.js`). Qui quel paragrafo diventa la stessa scheda dello
 *  scaffale: copertina, nome, cosa e', prezzo, e due tasti, «Installa» (o
 *  «Aggiorna») e «Guarda». Lo stato si legge ogni volta (`store.get`): una storia riletta
 *  domani dice «Installata», non ripropone il tasto. Dopo «Aggiorna» la scheda
 *  se ne va e al suo posto resta «Aggiornamento fatto».
 *
 *  Installare e' un tocco dell'utente su questa scheda: la RPC `store.install`
 *  non la raggiunge nessun tool. Una cosa che vive in un quaderno (`inNotebook`)
 *  non si installa: «Comincia» o «Aggiungi a un quaderno» lo chiedono alla casa
 *  (`jenny:store-take`), che nella chat di un quaderno la prende li', e fuori
 *  chiede «Dove lo prendi?» (`HomeStore.take`).
 */

import { rpc } from './rpc-client.js';
import { i18n } from './i18n.js';
import { projectNameOf } from './conversation-list.js';
import { sessionManager } from './session-manager.js';
import { showToast } from './utils.js';

const SCHEME = 'jenny://store/';
const t = (key, vars) => i18n.t(`home.store.${key}`, vars);

/** L'id del pezzo se *href* e' un link della bottega, altrimenti `null`. */
export function storeIdOf(href) {
  const value = String(href || '');
  if (!value.startsWith(SCHEME)) return null;
  const id = value.slice(SCHEME.length).split(/[?#]/, 1)[0];
  return /^[a-z0-9]+(?:-[a-z0-9]+)*\.[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id) ? id : null;
}

function soleStoreLink(block) {
  const links = block.querySelectorAll('a[href]');
  if (links.length !== 1) return null;
  const a = links[0];
  if (block.textContent.trim() !== a.textContent.trim()) return null;
  return storeIdOf(a.getAttribute('href')) ? a : null;
}

function node(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function key(label, main, run) {
  const b = node('button', main ? 'is-main' : '', label);
  b.type = 'button';
  b.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    run();
  });
  return b;
}

function okPill(label, glyph = 'ti-check') {
  const pill = node('span', 'store-card-ok');
  pill.append(node('i', `ti ${glyph}`), document.createTextNode(label));
  return pill;
}

function look(id) {
  window.dispatchEvent(new CustomEvent('jenny:store-open', { detail: { id } }));
}

function take(id) {
  window.dispatchEvent(new CustomEvent('jenny:store-take', { detail: { id } }));
}

/** Vive in un quaderno: un pezzo `lives: notebook`. Non si installa, si
 *  prende in un quaderno; non e' mai «installato». */
export function inNotebook(item) {
  return item.lives === 'notebook';
}

/** Un quaderno pronto: il pezzo dice lui come funziona il quaderno (un'app che
 *  lo conduce), e per questo nasce sempre in un quaderno nuovo. */
export function isReady(item) {
  return item.ready === true;
}

/** Lo scaffale di *item* nella Bottega: quello che ottieni prendendolo. */
export function shelfOf(item) {
  if (isReady(item)) return 'ready';
  if (item.lives === 'notebook') return 'notebook';
  return item.kind === 'app' ? 'tools' : 'learn';
}

/** Il quaderno *nb* (una riga di `notebooks` di `store.get`) ha gia' *item*. */
export function isHere(item, nb) {
  return Boolean(nb.has);
}

/** Il primo quaderno dove *item* sta adesso, o `null`. */
export function runningIn(item) {
  return (item.notebooks || []).find((n) => isHere(item, n))?.name || null;
}

function draw(card, item) {
  /* Un quaderno pronto porta la copertina larga, come una skill; un'app che e'
     uno strumento la sua icona. */
  const banner = Boolean(item.cover) && (item.kind !== 'app' || isReady(item));
  card.className = `store-card is-${banner && item.kind === 'app' ? 'ready' : item.kind}`;
  card.replaceChildren();
  const art = node('div', 'store-card-art');
  const picture = (cls, src = item.cover) => {
    const img = document.createElement('img');
    img.src = src;
    img.alt = '';
    img.draggable = false;
    if (cls) img.className = cls;
    return img;
  };
  /* L'app siede al centro sul suo colore sfocato, come nella scheda della
     bottega: con la sua icona quadrata, se ce l'ha, se no con la copertina. */
  const square = item.icon_image || item.cover;
  if (square && item.kind === 'app' && !banner) art.append(picture('is-blur', square), picture('is-icon', square));
  else if (item.cover) art.appendChild(picture());
  const text = node('div', 'store-card-text');
  const head = node('div', 'store-card-head', item.title);
  head.appendChild(node('small', '', `${t(`one.${shelfOf(item)}`)} · ${t('state.free')}`));
  text.append(head, node('div', 'store-card-sum', item.summary));
  const keys = node('div', 'store-card-keys');
  const installed = item.state === 'installed';
  const here = inNotebook(item) ? runningIn(item) : null;
  /* Installa e la scheda si ridisegna con lo stato nuovo; aggiorna e la
     scheda lascia il posto a «Aggiornamento fatto»: non resta niente da fare. */
  const fetchAndRedraw = (method) => async () => {
    try {
      await rpc.store(method, { id: item.id });
    } catch (err) {
      console.warn(`store card: ${method} failed`, err?.code || err);
      showToast(t('failed'), 'error');
      return;
    }
    if (method === 'update') {
      card.className = 'store-card-done';
      card.replaceChildren(okPill(t('card.updated')));
      return;
    }
    const fresh = await fetchItem(item.id);
    if (fresh) draw(card, fresh);
  };
  if (here) {
    /* «C'e' in German» serve solo fuori da German: nella sua chat lo sai. */
    if (here !== projectNameOf(sessionManager.currentKey)) {
      keys.appendChild(okPill(t('card.here', { name: here })));
    }
    /* Un corso che corre gia' con una parte vecchia si aggiorna da qui. */
    if (item.state === 'update') keys.appendChild(key(t('update'), true, fetchAndRedraw('update')));
    keys.appendChild(key(t('card.look'), false, () => look(item.id)));
  } else if (inNotebook(item) && item.state !== 'update') {
    const verb = isReady(item) ? 'begin' : 'add';
    keys.appendChild(key(t(verb), true, () => take(item.id)));
    keys.appendChild(key(t('card.look'), false, () => look(item.id)));
  } else if (installed) {
    keys.appendChild(okPill(t('card.installedOther')));
    keys.appendChild(key(t('card.look'), false, () => look(item.id)));
  } else {
    const label = item.state === 'update' ? t('update') : t('install');
    keys.appendChild(key(label, true,
      fetchAndRedraw(item.state === 'update' ? 'update' : 'install')));
    keys.appendChild(key(t('card.look'), false, () => look(item.id)));
  }
  text.appendChild(keys);
  card.append(art, text);
}

async function fetchItem(id) {
  try {
    return (await rpc.store('get', { id, lang: i18n.locale })).item;
  } catch {
    return null;
  }
}

/** Trasforma in schede i paragrafi di *root* che sono solo un link della bottega. */
export function renderStoreCards(root) {
  if (!root?.querySelectorAll) return;
  for (const block of root.querySelectorAll('p, li')) {
    if (block.dataset.storeCard) continue;
    const a = soleStoreLink(block);
    if (!a) continue;
    block.dataset.storeCard = '1';
    const id = storeIdOf(a.getAttribute('href'));
    const card = node('div', 'store-card');
    card.dataset.storeId = id;
    block.replaceWith(card);
    fetchItem(id).then((item) => {
      if (item) draw(card, item);
      else card.replaceWith(block);
    });
  }
  /* Un pezzo nominato dentro una frase resta un link: il tocco apre la sua
     scheda nella Bottega, invece di finire nel vuoto di uno schema `jenny:`. */
  for (const a of root.querySelectorAll('a[href^="jenny://store/"]')) {
    if (a.dataset.storeLook) continue;
    const id = storeIdOf(a.getAttribute('href'));
    if (!id) continue;
    a.dataset.storeLook = '1';
    a.addEventListener('click', (event) => {
      event.preventDefault();
      event.stopPropagation();
      look(id);
    });
  }
}
