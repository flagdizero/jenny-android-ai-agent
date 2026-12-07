/** La casa — i luoghi di un quaderno: la striscia e il foglio.
 *
 *  Un'app posata nel quaderno può aspettare l'utente in un posto («quando arrivi
 *  lì»): il nome lo dice l'app, il punto lo trova la mappa, e a volte lo mette
 *  altrove o non lo trova. Qui l'utente vede dove l'app lo aspetta, se la mappa
 *  ha trovato ogni posto, dice «sono qui» quando la posizione non l'ha visto
 *  arrivare, apre il punto sulla mappa e corregge un punto sbagliato scegliendo
 *  fra quelli che la mappa trova. I tocchi sono RPC `places.*`
 *  (`jenny/webui/places_commands.py`) che nessun tool del modello raggiunge.
 *
 *  Due posti: la striscia in cima alla bacheca e il foglio dal basso della
 *  bacheca (`HomeBoardSheet`).
 */

import { i18n } from './shared/i18n.js';
import { rpc } from './shared/rpc-client.js';
import { escapeHtml, showToast } from './shared/utils.js';
import { detailDialog, promptDialog } from './shared/dialog.js';
import { openOutsideWebView } from './shared/content-link.js';
import { button, el, icon } from './shared/dom.js';

const t = (key, params) => i18n.t(`home.places.${key}`, params);
/** Come `t`, ma con un ripiego: un codice nuovo del gateway arriva prima dei testi. */
const tOr = (key, fallback, params) => i18n.tOr(`home.places.${key}`, fallback, params);

/** L'ordine nel foglio: prima i posti che l'app aspetta già, poi quelli che
 *  aspetterà più avanti, in fondo quelli dove l'utente è già stato. */
function rank(row) {
  if (row.seen) return 2;
  return row.armed === false ? 1 : 0;
}

/** Un posto che la mappa non conosce e dove l'utente non è ancora stato: è il
 *  solo che chiede qualcosa (un indirizzo, o «sono qui»). Uno già visto no. */
const lost = (row) => row.state === 'missing' && !row.seen;

/** Una proposta della mappa in una riga: il nome, e l'indirizzo se dice altro. */
function candidateLabel(place) {
  const name = String(place?.name || '').trim();
  const address = String(place?.address || '').trim();
  if (!address || address === name) return name || address;
  return name ? `${name} · ${address}` : address;
}

export class HomePlaces {
  /**
   * @param opts `{ strip, sheet, currentNotebook(), ask(text) }`: `strip` la riga
   *   in cima alla bacheca; `sheet` il foglio della bacheca; `currentNotebook()`
   *   il quaderno della chat a schermo; `ask(text)` apre la chat del quaderno con
   *   quella frase già scritta.
   */
  constructor({ strip, sheet, currentNotebook, ask }) {
    this.strip = strip;
    this.sheet = sheet;
    this.currentNotebook = currentNotebook || (() => null);
    this.ask = ask || (() => {});
    this.notebook = null;
    this.rows = [];
    this._token = 0;
    this._busy = false;
    this._body = null;
    this.strip?.addEventListener('click', () => this.openSheet());
  }

  // ── letture ──────────────────────────────────────────────────────────────

  async load(notebook) {
    const token = ++this._token;
    if (notebook !== this.notebook) {
      this.rows = [];
      this.renderStrip();
    }
    this.notebook = notebook || null;
    if (!notebook) return;
    try {
      const view = await rpc.places('list', { notebook });
      if (token !== this._token) return;
      this.rows = Array.isArray(view?.places) ? view.places : [];
    } catch (err) {
      if (token !== this._token) return;
      console.warn('home.places: list failed', err);
      this.rows = [];
    }
    this._redraw();
  }

  /** Un `board_changed` del quaderno a schermo (un'app posata o tolta): si rilegge. */
  handleFrame(frame) {
    if (frame?.event !== 'board_changed' || !frame.notebook) return;
    if (frame.notebook === this.notebook || frame.notebook === this.currentNotebook()) {
      this.load(frame.notebook);
    }
  }

  /** I dati di un'app sono cambiati: un posto visto, uno nuovo, un punto trovato.
   *  Non si sa da qui se l'app è posata in questo quaderno, e un'app che non
   *  aspettava ancora nessuno non ha righe: si rilegge comunque, è una lettura. */
  onAppDataChanged() {
    const nb = this.currentNotebook();
    if (nb && nb === this.notebook) this.load(nb);
  }

  /** La chat a schermo è cambiata: i luoghi seguono il suo quaderno (nessuno
   *  nella chat personale). */
  onConversationChanged() {
    const nb = this.currentNotebook() || null;
    if (nb !== this.notebook) this.load(nb);
  }

  /** Una risposta di `places.set` / `places.here`: vale come una lettura appena fatta. */
  _adopt(view) {
    this.rows = Array.isArray(view?.places) ? view.places : [];
    this._redraw();
  }

  _redraw() {
    this.renderStrip();
    if (this._body?.isConnected && this.sheet?.isOpen) this._renderSheet();
  }

  // ── la striscia ──────────────────────────────────────────────────────────

  /** «5 luoghi · 2 di 5 visti»; in giallo se la mappa non ne ha trovato qualcuno. */
  renderStrip() {
    const strip = this.strip;
    if (!strip) return;
    strip.replaceChildren();
    strip.classList.remove('is-warn');
    const rows = this.rows;
    if (!this.notebook || !rows.length) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    const n = rows.length;
    const missing = rows.filter(lost).length;
    const seen = rows.filter((r) => r.seen).length;
    const count = n === 1 ? t('strip.countOne') : t('strip.count', { n });
    const sub = missing ? t('strip.missing', { n: missing, total: n }) : t('strip.seen', { seen, total: n });
    if (missing) strip.classList.add('is-warn');
    strip.append(icon(missing ? 'ti-map-pin-off' : 'ti-map-pin'),
      el('span', 'home-places-strip-text', count),
      el('span', 'home-places-strip-sub', sub),
      el('span', 'home-places-strip-more', '›'));
    strip.setAttribute('aria-label', `${count}: ${sub}`);
  }

  // ── il foglio ────────────────────────────────────────────────────────────

  async openSheet() {
    if (!this.notebook) return;
    await this._renderSheet();
  }

  _renderSheet() {
    const body = el('div', 'home-places');
    const rows = this.rows;
    if (!rows.length) {
      body.appendChild(el('p', 'home-board-muted', t('empty')));
    } else {
      /* Le righe per app, nell'ordine in cui arrivano; il nome dell'app solo
         quando le app sono più d'una. */
      const groups = new Map();
      for (const row of rows) {
        if (!groups.has(row.app)) groups.set(row.app, []);
        groups.get(row.app).push(row);
      }
      const named = groups.size > 1;
      for (const group of groups.values()) body.append(...this._group(group, named));
    }
    /* Un ridisegno a foglio aperto (un posto visto) non riporta in cima. */
    const scroller = this.sheet.body?.parentElement;
    const top = this._body?.isConnected ? scroller?.scrollTop : 0;
    this._body = body;
    this.sheet.open(t('title'), body);
    if (scroller && top) scroller.scrollTop = top;
  }

  /** Un'app: la testa (il suo nome, se serve, e quanti posti sono visti) e le righe. */
  _group(group, named) {
    const sorted = group.map((row, i) => ({ row, i }))
      .sort((a, b) => rank(a.row) - rank(b.row) || a.i - b.i)
      .map((x) => x.row);
    const seen = sorted.filter((r) => r.seen).length;
    const missing = sorted.filter(lost).length;
    const head = el('div', 'home-places-k', named ? (sorted[0].appName || sorted[0].app) : t('heading'));
    head.dataset.app = sorted[0].app;
    const count = el('span', 'home-places-count', missing
      ? t('strip.missing', { n: missing, total: sorted.length })
      : t('strip.seen', { seen, total: sorted.length }));
    if (missing) count.classList.add('is-warn');
    head.appendChild(count);
    const list = el('div', 'home-places-list');
    for (const row of sorted) list.appendChild(this._placeRow(row));
    return [head, list];
  }

  /** Una riga-posto: lo spillo, il nome, sotto
   *  dove l'ha messo la mappa (o che non l'ha trovato, o che lo sta cercando). */
  _placeRow(row) {
    const done = Boolean(row.seen);
    const line = button('home-places-row', '', () => this._placeMenu(row));
    line.dataset.place = row.key;
    line.dataset.app = row.app;
    if (done) line.classList.add('is-done');
    const missing = row.state === 'missing';
    const pin = el('span', 'home-places-pin');
    if (done) pin.classList.add('is-done');
    else if (missing) pin.classList.add('is-warn');
    pin.appendChild(icon(done ? 'ti-check' : missing ? 'ti-map-pin-off' : 'ti-map-pin'));
    const txt = el('span', 'home-places-text');
    txt.appendChild(el('span', 'home-places-name', row.name));
    let sub = '';
    if (missing) sub = t('place.missing');
    else if (row.state === 'pending') sub = t('place.pending');
    else sub = row.address || '';
    const bits = [row.label, sub].filter(Boolean);
    if (!done && row.armed === false) bits.push(t('place.later'));
    if (bits.length) {
      const node = el('span', 'home-places-sub', bits.join(' · '));
      if (missing && !done) node.classList.add('is-warn');
      txt.appendChild(node);
    }
    line.append(pin, txt, el('span', 'home-places-chev', '›'));
    return line;
  }

  /** Il tocco su un posto: dove l'ha messo la mappa, e i gesti. «Sono qui» solo
   *  dove l'app aspetta ancora; «Usa quello della mappa» solo su un punto scelto a mano. */
  async _placeMenu(row) {
    const found = row.state === 'found';
    let where = t('place.missingLong');
    if (found) where = t('place.onMap', { found: row.address || row.name });
    else if (row.state === 'pending') where = t('place.pending');
    const lines = [where];
    if (row.pinned) lines.push(t('place.pinned'));
    const actions = [];
    if (!row.seen) actions.push({ id: 'here', label: t('place.here'), variant: 'primary' });
    if (found && row.map) actions.push({ id: 'map', label: t('place.map') });
    actions.push({ id: 'fix', label: t(found ? 'place.notThere' : 'place.find') });
    if (row.pinned) actions.push({ id: 'unpin', label: t('place.mapOwn') });
    const bodyHtml = lines.map((line) => `<p>${escapeHtml(line)}</p>`).join('');
    const picked = await detailDialog({ title: row.name, bodyHtml, actions, stacked: true });
    if (picked === 'here') {
      if (await this._act('here', row)) showToast(t('place.noted', { place: row.name }));
    } else if (picked === 'map') {
      openOutsideWebView(row.map);
    } else if (picked === 'fix') {
      await this._fix(row);
    } else if (picked === 'unpin') {
      if (await this._act('set', row, { place: null })) showToast(t('place.unpinned', { place: row.name }));
    }
  }

  /** «Non è lì»: i posti che la mappa trova per quel nome (o per altre parole),
   *  uno per tasto; e le due strade se nessuno va bene. */
  async _fix(row, query = null) {
    let found = [];
    let note = '';
    try {
      const params = { notebook: this.notebook, app: row.app, key: row.key };
      if (query) params.query = query;
      const answer = await rpc.places('search', params);
      found = Array.isArray(answer?.places) ? answer.places : [];
      if (!found.length) note = t('fix.nothing', { place: query || row.name });
    } catch (err) {
      if (err?.code !== 'unavailable') {
        this._error(err);
        return;
      }
      note = t('fix.noMap');
    }
    if (note) showToast(note);
    const actions = found.map((place, i) => ({ id: `pick-${i}`, label: candidateLabel(place) }));
    actions.push({ id: 'other', label: t('fix.other') }, { id: 'ask', label: t('fix.ask') });
    const intro = found.length ? t('fix.pick') : note;
    const picked = await detailDialog({
      title: row.name, bodyHtml: `<p>${escapeHtml(intro)}</p>`, actions, stacked: true,
    });
    if (picked?.startsWith('pick-')) {
      const place = found[Number(picked.slice(5))];
      if (place && (await this._act('set', row, { place }))) {
        showToast(t('fix.moved', { place: row.name }));
      }
    } else if (picked === 'other') {
      const words = await promptDialog(t('fix.otherAsk', { place: row.name }), {
        initial: query || row.name, okText: t('fix.search'),
      });
      if (words && words.trim()) await this._fix(row, words.trim());
    } else if (picked === 'ask') {
      this.ask(row.state === 'found'
        ? t('place.askWrong', { place: row.name, found: row.address || row.name })
        : t('place.askMissing', { place: row.name }));
    }
  }

  // ── i gesti ──────────────────────────────────────────────────────────────

  /** `places.here` / `places.set` su una riga: tornano l'elenco nuovo. `false` se non è andato. */
  async _act(method, row, extra = {}) {
    if (this._busy) return false;
    const notebook = this.notebook;
    /* Una lettura partita prima del gesto porterebbe indietro l'elenco; una partita
       dopo (un `board_changed` arrivato nel mezzo) è più nuova della risposta. */
    const token = ++this._token;
    this._busy = true;
    let view;
    try {
      view = await rpc.places(method, { notebook, app: row.app, key: row.key, ...extra });
    } catch (err) {
      this._error(err);
      if (err?.code === 'not_found' || err?.code === 'bad_state') this.load(notebook);
      return false;
    } finally {
      this._busy = false;
    }
    if (notebook !== this.notebook) return false;
    if (token === this._token) this._adopt(view);
    return true;
  }

  _error(err) {
    const code = err?.code || (typeof err === 'string' ? err : 'internal');
    console.warn('home.places:', err);
    showToast(tOr(`error.${code}`, t('error.internal')), 'error');
  }
}
