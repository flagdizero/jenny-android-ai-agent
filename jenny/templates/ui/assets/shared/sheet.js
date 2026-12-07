/** Il foglio d'azioni della casa: una maniglia, la ✕, un titolo, delle righe.
 *
 *  Due fogli lo disegnavano uguale, ognuno col suo codice: quello del piano a
 *  lista (`home-plan.js`, `#home-plan-sheet`) e «Fermala» degli aiutanti
 *  (`home-work.js`, `#home-work-sheet`), che ne ha preso classi e forma. Qui il
 *  disegno, una volta; ognuno tiene il suo `<dialog>` e quel che ci mette
 *  dentro.
 *
 *  Il foglio e' un `<dialog>` aperto con `showModal()`: Indietro lo chiude come
 *  ogni altro (`dialog.js::dismissTopDialog`), e la ✕ c'e' perche' i fogli che
 *  si guardano e basta non hanno un Annulla, e velo e Indietro non si vedono.
 */

import { button, el, icon } from './dom.js';

/** Riempie *sheet* e lo apre (se non lo e' gia'); torna il foglio, o `null`.
 *
 *  - *children*: i nodi sotto la ✕, nell'ordine (i `null` si saltano);
 *  - *closeLabel*: il nome della ✕ per il lettore di schermo;
 *  - *onClose*: la ✕ toccata (di solito `closeActionSheet(sheet)`);
 *  - *cls*: se c'e', le classi del foglio diventano
 *    `oc-sheet home-plan-sheet <cls>` (un foglio che cambia faccia a seconda
 *    di cosa mostra); senza, restano quelle del markup;
 *  - *closeData*: attributi `data-*` della ✕ (`{ planAction: 'sheet-close' }`).
 */
export function openActionSheet(sheet, {
  children = [], closeLabel = '', onClose = null, cls = null, closeData = null,
} = {}) {
  if (!sheet) return null;
  const body = sheet.querySelector('.home-plan-sheet-inner') || sheet;
  const grab = el('div', 'home-plan-sheet-grab');
  const close = button('home-plan-sheet-close', null,
    () => (onClose ? onClose() : closeActionSheet(sheet)));
  if (closeData) Object.assign(close.dataset, closeData);
  close.setAttribute('aria-label', closeLabel);
  close.appendChild(icon('ti-x'));
  keepSheetHeight(sheet, () => {
    if (cls !== null) sheet.className = `oc-sheet home-plan-sheet ${cls}`.trim();
    body.replaceChildren(grab, close, ...children.filter(Boolean));
  });
  if (!sheet.open) {
    /* Per chi chiude col tocco sul velo: il tap che ha aperto il foglio non deve
       chiuderlo subito (v. `closeOnVeil`). */
    sheet._openedAt = Date.now();
    if (typeof sheet.showModal === 'function') sheet.showModal();
    else sheet.setAttribute('open', '');
  }
  return sheet;
}

/** Cambia il contenuto di un foglio *gia' aperto* senza che salti.
 *
 *  Il foglio e' ancorato in basso: se cambia altezza (il piano avanza, arriva un
 *  messaggio in «Hanno scritto», la bacheca passa dall'elenco a una nota) il suo
 *  bordo in alto scattava di colpo su o giu'. Qui *change* gira, e il foglio va
 *  dall'altezza di prima a quella nuova con la curva dei fogli. Chiuso, o con il
 *  movimento ridotto, *change* gira e basta. Un cambio mentre il precedente
 *  scivola ancora riparte dall'altezza a cui era arrivato. */
export function keepSheetHeight(sheet, change) {
  const still = !sheet?.open || typeof sheet.animate !== 'function'
    || globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  if (still) {
    change();
    return;
  }
  const before = sheet.getBoundingClientRect().height;
  sheet._heightMotion?.cancel();
  change();
  const after = sheet.getBoundingClientRect().height;
  if (Math.abs(after - before) < 2) return;
  sheet._heightMotion = sheet.animate(
    [{ height: `${before}px` }, { height: `${after}px` }],
    { duration: 300, easing: 'cubic-bezier(0.32, 0.72, 0, 1)' },
  );
}

/** Da' il fuoco a *field* quando il foglio *mover* (l'elemento che sale) e'
 *  arrivato, senza far scorrere niente.
 *
 *  Un `focus()` mentre il foglio sale lo faceva saltare due volte: il browser
 *  scorreva il contenitore per mostrare il campo, ancora sotto lo schermo (il
 *  foglio balzava in cima e poi ricadeva), e la tastiera, aperta a meta' corsa,
 *  rimpiccioliva la finestra di colpo. Ora il foglio sale tutto, poi arriva la
 *  tastiera. Un foglio gia' fermo (aperto da prima) da' il fuoco subito; se la
 *  fine della transizione non arriva (movimento ridotto, foglio chiuso nel
 *  frattempo) basta l'attesa di riserva. */
export function focusWhenSettled(field, mover) {
  if (!field) return;
  let done = false;
  let timer = null;
  const go = () => {
    if (done) return;
    done = true;
    clearTimeout(timer);
    mover?.removeEventListener('transitionend', onEnd);
    if (field.isConnected && !field.closest('dialog:not([open])')) field.focus({ preventScroll: true });
  };
  const onEnd = (e) => {
    if (e.target === mover && e.propertyName === 'transform') go();
  };
  const moving = mover && typeof getComputedStyle === 'function'
    && !/^(none|matrix\(1, 0, 0, 1, 0, 0\))$/.test(getComputedStyle(mover).transform || 'none');
  if (!moving) {
    go();
    return;
  }
  /* Il browser l'ha gia' dato al primo campo (`show()`/`showModal()` lo fanno
     da se', anche con `autofocus` sul `<dialog>`): lo riporta al dialog nello
     stesso giro, prima che la tastiera parta. */
  const holder = field.closest?.('dialog');
  if (holder && holder.contains(document.activeElement) && document.activeElement !== holder) {
    holder.focus({ preventScroll: true });
  }
  mover.addEventListener('transitionend', onEnd);
  timer = setTimeout(go, 650);
}

/** Un tocco sul velo, fuori dal foglio, lo chiude (*onClose*, o la chiusura
 *  semplice). Un click che cade sul `<dialog>` stesso e non sul suo interno e'
 *  per forza fuori; i primi 400 ms dopo l'apertura no, che sono il tap che l'ha
 *  aperto. Da chiamare una volta per foglio. */
export function closeOnVeil(sheet, onClose = null) {
  sheet?.addEventListener('click', (e) => {
    if (e.target !== sheet || Date.now() - (sheet._openedAt || 0) <= 400) return;
    if (onClose) onClose();
    else closeActionSheet(sheet);
  });
}

export function closeActionSheet(sheet) {
  if (!sheet?.open) return;
  if (typeof sheet.close === 'function') sheet.close();
  else sheet.removeAttribute('open');
}

/** Il titolo del foglio e, se c'e', la riga sotto. */
export function sheetHead(title, sub = '') {
  const nodes = [el('h2', 'home-plan-sheet-title', title)];
  if (sub) nodes.push(el('p', 'home-plan-sheet-sub', sub));
  return nodes;
}

/** Una riga-bottone: l'icona, l'etichetta e, se c'e', la riga piccola sotto.
 *  *data* sono i suoi `data-*` (`{ workAction: 'stop' }`). */
export function sheetRow(glyph, label, sub, cls, run, data = null) {
  const row = button(`home-plan-sheet-row ${cls || ''}`.trim());
  if (data) Object.assign(row.dataset, data);
  row.appendChild(icon(glyph));
  const text = el('span', 'home-plan-row-text');
  text.append(el('span', null, label));
  if (sub) text.appendChild(el('span', 'home-plan-row-sub', sub));
  row.appendChild(text);
  if (run) row.addEventListener('click', run);
  return row;
}
