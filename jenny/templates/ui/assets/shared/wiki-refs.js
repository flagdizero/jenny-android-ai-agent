/** I rimandi alle pagine in una risposta: `[[Titolo]]` diventa un collegamento.
 *
 *  Il prompt chiede a Jenny di nominare le pagine che ha usato come
 *  `[[Titolo pagina]]`, e il messaggio del Dream e la nota sui nomi persi le
 *  scrivono così (`runtime/user_text.py`). Il lettore delle pagine le
 *  trasformava già; la chat le lasciava con le parentesi (prova di rilascio del
 *  29/11/2026).
 *
 *  È una passata **dopo** il markdown e il sanificatore, sul DOM: si toccano solo
 *  nodi di testo, e il collegamento si costruisce con `textContent`, quindi
 *  nessun testo della risposta diventa markup. Il codice (`code`, `pre`) e i
 *  collegamenti veri restano come sono.
 *
 *  Il collegamento è un `<button>`, non un `<a href>`: un `href` dentro una
 *  risposta passerebbe dalla guardia dei collegamenti esterni
 *  (`content-link.js`). Il tocco manda l'evento `jenny:wiki-ref` con il
 *  bersaglio; chi sa in che posto è la chat (la casa) lo apre. L'officina non
 *  lo ascolta: lì il rimando si legge, senza parentesi.
 */

const REF = /\[\[([^[\]\n]{1,200})\]\]/g;
const SKIP = new Set(['CODE', 'PRE', 'A', 'BUTTON', 'KBD', 'SAMP', 'SCRIPT', 'STYLE']);

/** `{target, label}` di quello che sta fra le parentesi, o `null`.
 *
 *  `[[pagina|etichetta]]` mostra l'etichetta; `[[cartella/pagina.md#titolo]]`
 *  mostra «pagina». Il bersaglio resta intero, ancora compreso: lo risolve il
 *  server, con la stessa regola delle pagine (`resolve_wikilink`).
 */
export function parseWikiRef(inner) {
  const raw = String(inner || '').trim();
  if (!raw) return null;
  const bar = raw.indexOf('|');
  const target = (bar >= 0 ? raw.slice(0, bar) : raw).trim();
  if (!target) return null;
  let label = bar >= 0 ? raw.slice(bar + 1).trim() : '';
  if (!label) {
    const page = target.split('#')[0];
    label = page.split('/').pop().replace(/\.md$/i, '').trim() || target;
  }
  return { target, label };
}

function refButton(doc, ref) {
  const btn = doc.createElement('button');
  btn.type = 'button';
  btn.className = 'wiki-ref';
  btn.dataset.wikiRef = ref.target;
  btn.textContent = ref.label;
  return btn;
}

function skipped(node, root) {
  for (let el = node.parentElement; el && el !== root; el = el.parentElement) {
    if (SKIP.has(el.tagName)) return true;
  }
  return false;
}

/** Trasforma i `[[…]]` dentro *root*. Ripeterla non cambia niente. */
export function renderWikiRefsIn(root) {
  if (!root || typeof root.ownerDocument?.createTreeWalker !== 'function') return;
  const doc = root.ownerDocument;
  const walker = doc.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */);
  const hits = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.nodeValue.includes('[[') && !skipped(node, root)) hits.push(node);
  }
  for (const node of hits) {
    const text = node.nodeValue;
    const frag = doc.createDocumentFragment();
    let last = 0;
    let changed = false;
    REF.lastIndex = 0;
    for (let m = REF.exec(text); m; m = REF.exec(text)) {
      const ref = parseWikiRef(m[1]);
      if (!ref) continue;
      if (m.index > last) frag.appendChild(doc.createTextNode(text.slice(last, m.index)));
      frag.appendChild(refButton(doc, ref));
      last = m.index + m[0].length;
      changed = true;
    }
    if (!changed) continue;
    if (last < text.length) frag.appendChild(doc.createTextNode(text.slice(last)));
    node.parentNode.replaceChild(frag, node);
  }
  if (!root.dataset || root.dataset.wikiRefs === 'on') return;
  root.dataset.wikiRefs = 'on';
  root.addEventListener('click', (event) => {
    const btn = event.target?.closest?.('.wiki-ref');
    if (!btn || !root.contains(btn)) return;
    event.preventDefault();
    event.stopPropagation();
    root.ownerDocument.defaultView?.dispatchEvent(new CustomEvent('jenny:wiki-ref', {
      detail: { target: btn.dataset.wikiRef, label: btn.textContent },
    }));
  });
}
