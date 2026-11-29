/** La scheda di un pezzo della bottega nella chat.
 *
 *  Jenny propone un pezzo con il link che le da' il tool `store`
 *  (`jenny://store/<id>`), da solo su una riga, come i posti
 *  (`shared/place-card.js`). Qui quel paragrafo diventa la stessa scheda dello
 *  scaffale: copertina, nome, tipo e prezzo, e due tasti, «Installa» e
 *  «Guarda». Lo stato si legge ogni volta (`store.get`): una storia riletta
 *  domani dice «Installata», non ripropone il tasto.
 *
 *  Installare e' un tocco dell'utente su questa scheda: la RPC `store.install`
 *  non la raggiunge nessun tool. Per un flusso, dopo il tocco la scheda chiede
 *  dove metterlo; «Quaderno nuovo» lo chiede alla casa
 *  (`jenny:store-flow-new`), che ha la domanda del nome.
 */

import { rpc } from './rpc-client.js';
import { i18n } from './i18n.js';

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

function okPill(label) {
  const pill = node('span', 'store-card-ok');
  pill.append(node('i', 'ti ti-check'), document.createTextNode(label));
  return pill;
}

function look(id) {
  window.dispatchEvent(new CustomEvent('jenny:store-open', { detail: { id } }));
}

function templateOf(item) {
  const ids = item.templates || {};
  return ids[i18n.locale] || ids.en || Object.values(ids)[0] || null;
}

function draw(card, item) {
  card.className = `store-card is-${item.kind}`;
  card.replaceChildren();
  const art = node('div', 'store-card-art');
  const picture = (cls) => {
    const img = document.createElement('img');
    img.src = item.cover;
    img.alt = '';
    img.draggable = false;
    if (cls) img.className = cls;
    return img;
  };
  /* L'app ha una copertina quadrata: siede al centro sul suo colore sfocato,
     come nella scheda della bottega, invece di uscire tagliata. */
  if (item.cover && item.kind === 'app') art.append(picture('is-blur'), picture('is-icon'));
  else if (item.cover) art.appendChild(picture());
  const text = node('div', 'store-card-text');
  const head = node('div', 'store-card-head', item.title);
  head.appendChild(node('small', '', `${t(`one.${item.kind}`)} · ${item.price || t('state.free')}`));
  text.append(head, node('div', 'store-card-sum', item.summary));
  const keys = node('div', 'store-card-keys');
  const installed = item.state === 'installed' || item.state === 'builtin';
  if (item.kind === 'flow' && installed) {
    keys.appendChild(okPill(t('card.installed')));
    const template = templateOf(item);
    if (template) {
      keys.appendChild(key(t('where.new'), true, () => window.dispatchEvent(
        new CustomEvent('jenny:store-flow-new', { detail: { template } }))));
    }
    keys.appendChild(key(t('card.look'), false, () => look(item.id)));
  } else if (installed) {
    keys.appendChild(okPill(t('card.installedOther')));
    keys.appendChild(key(t('card.look'), false, () => look(item.id)));
  } else {
    const label = item.state === 'update' ? t('update')
      : (item.price ? t('installPrice', { price: item.price }) : t('install'));
    keys.appendChild(key(label, true, async () => {
      try {
        await rpc.store(item.state === 'update' ? 'update' : 'install', { id: item.id });
      } catch (err) {
        console.warn('store card: install failed', err?.code || err);
        return;
      }
      const fresh = await fetchItem(item.id);
      if (fresh) draw(card, fresh);
    }));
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
}
