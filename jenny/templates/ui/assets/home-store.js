/** «Bottega»: le cose pronte da prendere, e quelle generali che hai già.
 *
 *  La stanza ha due lati. **Da prendere** è la vetrina (`store.list`), con gli
 *  scaffali per quello che ottieni, non per il tipo di pezzo (`shelfOf`):
 *  «Quaderni pronti» (un'app che conduce il quaderno: ne nasce uno che fa una cosa), «Strumenti»
 *  (le app generali), «Jenny impara» (le skill generali) e «Per un tuo
 *  quaderno» (un'app o una skill che vive in un quaderno, presa da sola; lo
 *  scaffale non c'è finché è vuoto). **Già tue** (`store.installed`) è
 *  l'inventario delle sole cose generali: quelle di un quaderno stanno nel
 *  quaderno e vanno via con lui.
 *
 *  Un tocco su un pezzo apre la sua scheda (`store.get`) con **un tasto solo**.
 *  Una cosa generale si installa («Prendi»); toglierla non chiede conferma: va
 *  nel cestino, e l'avviso ha Annulla. Una cosa di quaderno (`inNotebook`) non
 *  è mai «installata»: si prende *in* un quaderno — «Comincia» per un quaderno
 *  pronto, «Aggiungi a un quaderno» per il resto, «Continua in …» dove c'è già.
 *  «Dove lo prendi?» ha in cima il quaderno nuovo, già col nome: un tocco e
 *  `store.take` fa quel che serve e la casa apre la chat del quaderno. Tutte
 *  sono RPC `store.*` che nessun tool raggiunge: è l'utente che le preme.
 *
 *  Un pezzo `part_of` di un altro (l'app di un corso) non ha uno scaffale suo:
 *  lo si trova cercandolo, e la sua scheda è quella del pezzo che lo porta.
 *
 *  Le tre forme dicono la cosa prima del nome: l'app è una tessera quadrata,
 *  la skill ha la costa come un manuale. Tre grandezze, una per ruolo: in cima
 *  a «Tutto» un pezzo in vetrina, grande; i quaderni (pronti o per un tuo
 *  quaderno) a righe con il riassunto, perché si scelgono leggendo; strumenti e
 *  skill in file di tessere da sfogliare. Una fila con uno o due pezzi li mostra
 *  a tutta larghezza, perché una fila mezza vuota sembra un errore.
 */

import { rpc } from './shared/rpc-client.js';
import { i18n } from './shared/i18n.js';
import { button, el, icon } from './shared/dom.js';
import { closeActionSheet, closeOnVeil, openActionSheet, sheetHead, sheetRow } from './shared/sheet.js';
import { readStorage, showToast, showUndo, writeStorage } from './shared/utils.js';
import { inNotebook, isHere, isReady, runningIn, shelfOf } from './shared/store-card.js';
import { openOutsideWebView } from './shared/content-link.js';

export { inNotebook, runningIn, shelfOf };

const t = (key, vars) => i18n.t(`home.store.${key}`, vars);
/* Gli scaffali, nell'ordine in cui stanno. */
const SHELVES = ['ready', 'tools', 'learn', 'notebook'];
const KIND_GLYPH = { app: 'ti-apps', skill: 'ti-book-2' };
/* Gli scaffali che si leggono: righe con icona, nome e riassunto, quanti che
   siano i pezzi (`_rows`). Gli altri sono file di tessere da sfogliare. */
const ROW_SHELVES = new Set(['ready', 'notebook']);
/* Un gruppo ha il suo titolo solo da questo numero di pezzi in su. */
const GROUP_MIN = 3;
/* Fino a questo numero una fila non si fa: le schede vanno a tutta larghezza. */
const WIDE_MAX = 2;
/* La prima volta che la vetrina arriva dal server la riga lo dice: da dove, e che
   non manda niente di tuo. Poi non lo ripete. */
const SEEN_HOST_KEY = 'jenny.shop.seenHost';
/* I pezzi che la porta ha gia' annunciato e che l'utente ha visto aprendo la bottega:
   «nuovo» e' quello che non ha ancora visto, non tutto quello che non ha preso. */
const SEEN_NEW_KEY = 'jenny.shop.seenNew';
/* I no della bottega che la casa sa dire uno per uno; il resto e' «non ci sono riuscita». */
const SHOP_ERRORS = new Set([
  'offline', 'needs_newer', 'shop_off', 'outdated', 'skill_unreadable',
]);

function disabledKey(label) {
  const key = button('home-store-big is-off', label, () => {});
  key.disabled = true;
  key.setAttribute('aria-disabled', 'true');
  return key;
}

function errorText(err) {
  const code = err?.code;
  return t(SHOP_ERRORS.has(code) ? `error.${code}` : 'failed');
}

/** I quaderni dove un pezzo di quaderno sta gia' (`running_in` di `store.list`). */
function runningList(item) {
  return Array.isArray(item.running_in) ? item.running_in : [];
}

/** Lo stato in una parola. Una cosa di quaderno dice il quaderno dove sta, se c'e',
 *  se no che e' gratis: prenderla ancora lo dice il suo tasto. */
export function stateLabel(item) {
  if (item.state === 'update') return t('state.update');
  if (inNotebook(item)) {
    const where = runningList(item);
    if (where.length) return t('state.inNotebook', { name: where[0] });
    return t('state.free');
  }
  if (item.state === 'installed') return t('state.installed');
  return t('state.free');
}

function owned(item) {
  if (inNotebook(item)) return item.state !== 'update' && runningList(item).length > 0;
  return item.state === 'installed';
}

/** Gli id gia' visti come novita'; un valore illeggibile vale «nessuno». */
function seenNew() {
  try {
    const list = JSON.parse(readStorage(SEEN_NEW_KEY) || '[]');
    return new Set(Array.isArray(list) ? list.filter((id) => typeof id === 'string') : []);
  } catch {
    return new Set();
  }
}

/** Le novita' della vetrina: da prendere, non dentro un altro pezzo, non gia' in
 *  un quaderno e non ancora viste (`markSeen`). La porta della pagina App le conta. */
export function freshOf(items, seen = seenNew()) {
  return items.filter((i) => i.state === 'available' && !i.part_of
    && !runningList(i).length && !seen.has(i.id));
}

/** Il bollino dello stato: il prezzo, «Installata» o «Aggiornamento». */
function statePill(item) {
  const pill = el('span', `home-store-pill is-${owned(item) ? 'installed' : item.state}`);
  if (owned(item)) pill.appendChild(icon('ti-check'));
  pill.appendChild(el('span', 'home-store-pill-text', stateLabel(item)));
  return pill;
}

/** Il pezzo in vetrina: quello col `featured` del catalogo, se no il primo da
 *  prendere con una copertina larga (un quaderno pronto o una skill: un'app
 *  che e' uno strumento ha solo la tessera quadrata), se no il primo. */
export function featuredOf(items) {
  const free = items.filter((i) => i.state === 'available');
  return free.find((i) => i.featured) || free.find((i) => hasBanner(i))
    || free[0] || null;
}

export function originLine(item) {
  const parts = [];
  if (item.origin === 'jenny') parts.push(t('origin.jenny'));
  else if (item.origin === 'file') parts.push(t(item.reviewed ? 'origin.file' : 'origin.fileUnreviewed'));
  else parts.push(t('origin.bottega'));
  if (item.changed) parts.push(t('origin.changed'));
  if (item.disabled) parts.push(t('origin.off'));
  return parts.join(' · ');
}

/* Le forme dove il pezzo e' piccolo e quadrato: li' va l'icona, se il pezzo ne
   porta una (`listing/icon.*`); se no la copertina, ritagliata come sempre. */
const SQUARE = new Set(['is-thumb', 'is-icon', 'is-sheet-icon']);

/** L'immagine quadrata di *item*: l'icona, o la copertina in mancanza. */
/** Il pezzo si mostra con la copertina larga: un quaderno pronto e una skill.
 *  Un'app che e' uno strumento si mostra con la sua tessera quadrata. */
function hasBanner(item) {
  return Boolean(item.cover) && (item.kind !== 'app' || isReady(item));
}

function squareArt(item) {
  return item.icon_image || item.cover || null;
}

/* La copertina come `<img>`, mai come pagina: un SVG con dentro uno script non
   deve girare. Senza immagine, il glifo del tipo. */
function cover(item, cls) {
  const box = el('span', `home-store-art ${cls || ''} is-${item.kind}`);
  const square = SQUARE.has(cls) || (cls === 'is-tile' && item.kind === 'app');
  const src = square ? squareArt(item) : item.cover;
  if (src) {
    const img = document.createElement('img');
    img.src = src;
    img.alt = '';
    img.draggable = false;
    box.appendChild(img);
  } else {
    box.appendChild(icon(item.icon || KIND_GLYPH[item.kind] || 'ti-apps'));
    box.classList.add('is-glyph');
  }
  return box;
}



/** Il link al codice, se la scheda ne porta uno che e' davvero github.com. */
export function sourceLink(item) {
  const source = item?.source;
  if (!source || typeof source.url !== 'string' || typeof source.commit !== 'string') return null;
  if (!source.url.startsWith('https://github.com/')) return null;
  return source;
}

function busyNode(text) {
  const box = el('div', 'home-store-busy');
  box.setAttribute('role', 'status');
  box.append(el('span', 'home-store-spinner'), el('p', '', text));
  return box;
}

// La porta dei file (Esporta / un .jenny che entra) è chiusa nella prima release:
// i comandi `store.export|inspect|import` rispondono `unavailable`. Si riapre insieme a
// `FILE_DOOR_OPEN` in `jenny/webui/store_commands.py`.
const FILE_DOOR = false;

export class HomeStore {
  /**
   * @param body       il contenitore che scorre della stanza.
   * @param sheet      il `<dialog>` della scheda (forma dei fogli del piano).
   * @param onOpenApp  `(slug)`: apri l'app installata.
   * @param onUseSkill `(phrase)`: apri la chat con la frase che accende la skill.
   * @param onNotebook `(name)`: apri il quaderno e la sua chat (una cosa appena
   *                   presa, o «Continua» dove c'e' gia').
   * @param onChange   dopo ogni lettura: la porta della pagina App si ridisegna.
   */
  constructor({ body, sheet, onOpenApp, onUseSkill, onNotebook, onChange } = {}) {
    this.body = body;
    this.sheet = sheet;
    closeOnVeil(sheet);
    this.onOpenApp = onOpenApp || (() => {});
    this.onUseSkill = onUseSkill || (() => {});
    this.onNotebook = onNotebook || (() => {});
    this.onChange = onChange || (() => {});
    this.side = 'take';
    this.filter = 'all';
    this.query = '';
    this.items = [];
    this.mine = [];
    this.shop = null;
    this._open = false;
  }

  /* ── Ciclo di vita ───────────────────────────────────────────────────── */

  /** *item*: apri subito la scheda di quel pezzo (dalla chat, «Guarda»). */
  async open({ side = 'take', item = null } = {}) {
    this._open = true;
    this.side = side;
    this.render();
    await this.refresh();
    if (this.side === 'take') this._markSeen();
    if (item) this.openItem(item);
    this._sync();
  }

  /** Dopo averla disegnata dalla copia, chiede al server se c'e' di nuovo:
   *  ridisegna solo se l'indice e' cambiato. Con la bottega spenta non parte niente. */
  async _sync({ force = false } = {}) {
    if (this.shop && this.shop.enabled === false) return;
    try {
      const out = await rpc.store('refresh', { force });
      this.shop = out.shop || this.shop;
      if (out.changed) await this.refresh();
      else if (this._open) this.render();
    } catch (err) {
      console.warn('store: sync failed', err?.code || err);
    }
  }

  close() {
    this._open = false;
    this._newHost = undefined;
    this._byHand = null;
    closeActionSheet(this.sheet);
  }

  /** L'«Aggiorna» a mano: in rete subito, oltre la cache davanti al server. L'esito
   *  resta nella riga di stato finche' la bottega e' aperta. */
  async _syncByHand() {
    if (this._syncing) return;
    this._syncing = true;
    this._byHand = null;
    this.render();
    try {
      const out = await rpc.store('refresh', { force: true });
      this.shop = out.shop || this.shop;
      this._byHand = out.status;
      if (out.changed) await this.refresh();
    } catch (err) {
      this._byHand = 'offline';
      console.warn('store: refresh by hand failed', err?.code || err);
    } finally {
      this._syncing = false;
      if (this._open) this.render();
    }
  }

  async refresh() {
    const lang = i18n.locale;
    try {
      const [list, mine] = await Promise.all([
        rpc.store('list', { lang }), rpc.store('installed', { lang }),
      ]);
      this.items = list.items || [];
      this.mine = mine.items || [];
      this.shop = list.shop || null;
      this.onChange();
    } catch (err) {
      console.warn('store: refresh failed', err?.code || err);
      this.body?.replaceChildren(el('div', 'home-card-note', t('unavailable')));
      return;
    }
    if (this._open) this.render();
  }

  /** Quanti pezzi nuovi ci sono: la porta della pagina App lo dice. */
  newCount() {
    return this.fresh().length;
  }

  /** I pezzi che la porta annuncia come nuovi (v. `freshOf`). */
  fresh() {
    return freshOf(this.items);
  }

  /** Aperta la vetrina, le novita' sono viste: la porta smette di contarle. */
  _markSeen() {
    const fresh = this.fresh();
    if (!fresh.length) return;
    const seen = seenNew();
    for (const item of fresh) seen.add(item.id);
    writeStorage(SEEN_NEW_KEY, JSON.stringify([...seen]));
    this.onChange();
  }

  /** Il pezzo che porta *item* e' fra i tuoi: allora *item* sta dentro di lui. */
  _withParent(item) {
    return Boolean(item.part_of) && this.mine.some((m) => m.id === item.part_of && !m.trashed);
  }

  /* ── Disegno ─────────────────────────────────────────────────────────── */

  render() {
    if (!this.body) return;
    const wrap = el('div', 'home-store');
    wrap.append(this._searchRow(), this._sides(), this._chips());
    const status = this._status();
    if (status) wrap.appendChild(status);
    /* Un pezzo che vive dentro un altro (l'app di un corso) non ha uno scaffale
       suo: lo si trova cercandolo. Fra le tue sparisce quando c'e' chi lo porta. */
    const visible = this._sideItems()
      .filter((i) => this.filter === 'all' || shelfOf(i) === this.filter)
      .filter((i) => !this.query || `${i.title} ${i.summary}`.toLowerCase().includes(this.query));
    if (!visible.length) {
      wrap.appendChild(el('p', 'home-card-note', t(this.side === 'take' ? 'emptyTake' : 'emptyMine')));
    }
    const hero = this.side === 'take' && this.filter === 'all' && !this.query
      ? featuredOf(visible) : null;
    if (hero) wrap.appendChild(this._hero(hero));
    for (const shelf of SHELVES) {
      const of = visible.filter((i) => shelfOf(i) === shelf && i !== hero);
      if (!of.length) continue;
      wrap.appendChild(this._head(shelf, of.length));
      wrap.appendChild(this.side === 'take' ? this._shelf(shelf, of) : this._list(of));
    }
    if (this.side === 'take') {
      const ask = button('home-store-ask', null, () => this.onUseSkill(t('askExample')));
      ask.append(icon('ti-sparkles'), el('span', '', ''));
      ask.lastChild.append(el('b', '', t('askTitle')), el('small', '', t('askSub')));
      wrap.appendChild(ask);
    }
    this.body.replaceChildren(wrap);
  }

  /** La riga della bottega in rete: da dove arriva la prima volta, o da quando
   *  non si aggiorna. Niente riga quando va tutto bene. Spenta (`shop.enabled`
   *  in config.json, senza interruttore nella casa) la porta non c'e' nemmeno. */
  _status() {
    const shop = this.shop;
    if (!shop || shop.enabled === false || this.side !== 'take') return null;
    const row = el('div', 'home-store-status');
    if (this._byHand === 'updated' || this._byHand === 'unchanged') {
      row.append(icon('ti-check'), el('span', '', t(`shop.${this._byHand}`)));
      return row;
    }
    if (shop.online && this._newHost === undefined) {
      /* Deciso una volta per apertura: la riga resta finche' la bottega e' aperta. */
      this._newHost = readStorage(SEEN_HOST_KEY) !== shop.host;
      if (this._newHost) writeStorage(SEEN_HOST_KEY, shop.host);
    }
    if (shop.online && this._newHost) {
      row.append(icon('ti-world'), el('span', '', t('shop.from', { host: shop.host })));
      return row;
    }
    if (shop.status === 'offline' && shop.fetched_ms) {
      const when = new Date(shop.fetched_ms).toLocaleDateString(i18n.locale, { day: 'numeric', month: 'long' });
      row.append(icon('ti-cloud-off'), el('span', '', t('shop.stale', { when })));
      return row;
    }
    if (this._byHand === 'offline' || this._byHand === 'rejected') {
      row.append(icon('ti-cloud-off'), el('span', '', t('error.offline')));
      return row;
    }
    return null;
  }

  /** I pezzi del lato aperto, prima di filtri e ricerca. Un pezzo `part_of`
   *  sta dentro chi lo porta: in vetrina lo trova solo la ricerca, e la sua
   *  scheda e' quella del pezzo che lo porta. */
  _sideItems() {
    if (this.side === 'take') return this.items.filter((i) => !i.part_of || this.query);
    return this.mine.filter((i) => !i.trashed && !this._withParent(i) && !inNotebook(i));
  }

  _searchRow() {
    const row = el('label', 'home-store-search');
    const input = document.createElement('input');
    input.type = 'search';
    input.placeholder = t(this.side === 'take' ? 'search' : 'searchMine');
    input.value = this.query;
    input.setAttribute('aria-label', input.placeholder);
    input.addEventListener('input', () => {
      this.query = input.value.trim().toLowerCase();
      const at = input.selectionStart;
      this.render();
      const again = this.body.querySelector('.home-store-search input');
      again?.focus();
      again?.setSelectionRange(at, at);
    });
    row.append(icon('ti-search'), input);
    /* L'«Aggiorna» a mano: la vetrina si rinfresca da sola all'apertura, ma non
       prima di un'ora dall'ultima volta (e la cache davanti al server tiene ore). */
    if (this.side === 'take' && this.shop && this.shop.enabled !== false) {
      const again = button(`home-store-again${this._syncing ? ' is-busy' : ''}`, null,
        () => this._syncByHand());
      again.append(icon('ti-refresh'));
      again.setAttribute('aria-label', t('refresh'));
      again.disabled = Boolean(this._syncing);
      row.appendChild(again);
    }
    return row;
  }

  _sides() {
    const row = el('div', 'home-store-sides');
    row.setAttribute('role', 'tablist');
    const mineCount = this.mine.filter((i) => !i.trashed).length;
    for (const [id, label] of [['take', t('take')], ['mine', t('mine', { count: mineCount })]]) {
      const tab = button(`home-store-side${this.side === id ? ' is-on' : ''}`, label, () => {
        this.side = id;
        this.render();
      });
      tab.setAttribute('role', 'tab');
      tab.setAttribute('aria-selected', String(this.side === id));
      row.appendChild(tab);
    }
    return row;
  }

  /* Un filtro per scaffale che ha qualcosa su questo lato: «Per un tuo
     quaderno» non c'e' finche' e' vuoto, e fra le tue ci sono solo cose generali. */
  _chips() {
    const row = el('div', 'home-store-chips');
    const present = new Set(this._sideItems().map(shelfOf));
    if (this.filter !== 'all' && !present.has(this.filter)) this.filter = 'all';
    for (const id of ['all', ...SHELVES.filter((s) => present.has(s))]) {
      const chip = button(`home-store-chip is-${id}${this.filter === id ? ' is-on' : ''}`, null, () => {
        this.filter = id;
        this.render();
      });
      if (id !== 'all') chip.appendChild(el('i', 'home-store-dot'));
      chip.appendChild(document.createTextNode(t(`shelf.${id}`)));
      chip.setAttribute('aria-pressed', String(this.filter === id));
      row.appendChild(chip);
    }
    return row;
  }

  _head(shelf, count) {
    const head = el('div', `home-store-head is-${shelf}`);
    head.append(el('i', 'home-store-dot'), el('span', '', t(`shelf.${shelf}`)),
      el('small', '', this.side === 'take' ? t(`gesture.${shelf}`) : String(count)));
    return head;
  }

  _hero(item) {
    const hero = button(`home-store-hero is-${item.kind}`, null, () => this.openItem(item.id));
    hero.appendChild(cover(item, 'is-wide'));
    const text = el('span', 'home-store-hero-text');
    const words = el('span', 'home-store-hero-words');
    words.append(el('span', `home-store-kind is-${shelfOf(item)}`, t(`one.${shelfOf(item)}`)),
      el('b', '', item.title), el('small', '', item.summary));
    text.append(words, statePill(item));
    hero.appendChild(text);
    hero.setAttribute('aria-label', `${item.title}, ${t(`one.${shelfOf(item)}`)}, ${stateLabel(item)}`);
    return hero;
  }

  /* Uno o due pezzi di un tipo: schede a tutta larghezza. L'app tiene la sua
     tessera quadrata a sinistra; una skill la copertina larga sopra. */
  _wide(items) {
    const box = el('div', 'home-store-wides');
    for (const item of items) {
      const card = button(`home-store-wide is-${item.kind}`, null, () => this.openItem(item.id));
      card.appendChild(cover(item, item.kind === 'app' ? 'is-icon' : 'is-wide'));
      const text = el('span', 'home-store-wide-text');
      const top = el('span', 'home-store-wide-top');
      top.append(el('b', '', item.title), statePill(item));
      text.append(top, el('span', 'home-store-wide-sum', item.summary));
      card.appendChild(text);
      card.setAttribute('aria-label', `${item.title}, ${t(`one.${shelfOf(item)}`)}, ${stateLabel(item)}`);
      box.appendChild(card);
    }
    return box;
  }

  /* La forma dice il ruolo, non quanti pezzi ci sono: un quaderno si sceglie
     leggendo cosa fa, quindi riga con il riassunto; strumenti e skill si
     sfogliano, quindi fila di tessere (con uno o due pezzi, schede larghe:
     una fila quasi vuota sembra un errore). */
  _shelf(name, items) {
    if (ROW_SHELVES.has(name)) return this._rows(items);
    if (items.length <= WIDE_MAX) return this._wide(items);
    const shelf = el('div', `home-store-shelf is-${name}`);
    for (const item of items) shelf.appendChild(this._tile(item));
    return shelf;
  }

  /* Le righe, con il nome del gruppo solo dove il gruppo ha almeno
     GROUP_MIN pezzi: sopra a un pezzo solo e' rumore. I pezzi dei gruppi
     piccoli vengono prima, senza titolo, perche' non sembrino del gruppo sopra. */
  _rows(items) {
    const groups = new Map();
    for (const item of items) {
      const name = item.group || '';
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(item);
    }
    const named = [...groups].filter(([name, of]) => name && of.length >= GROUP_MIN);
    const loose = items.filter((i) => !named.some(([, of]) => of.includes(i)));
    const box = el('div', 'home-store-groups');
    if (loose.length) box.appendChild(this._wide(loose));
    for (const [name, of] of named) {
      box.append(el('div', 'home-store-group', name), this._wide(of));
    }
    return box;
  }

  _tile(item) {
    const tile = button(`home-store-tile is-${item.kind}`, null, () => this.openItem(item.id));
    tile.appendChild(cover(item, 'is-tile'));
    const text = el('span', 'home-store-tile-text');
    text.appendChild(el('b', '', item.title));
    if (item.kind !== 'app') text.appendChild(el('span', '', item.summary));
    text.appendChild(statePill(item));
    tile.appendChild(text);
    tile.setAttribute('aria-label', `${item.title}, ${t(`one.${shelfOf(item)}`)}, ${stateLabel(item)}`);
    return tile;
  }

  _list(items) {
    const list = el('div', 'home-store-list');
    for (const item of items) {
      const row = el('div', `home-store-row is-${item.kind}`);
      row.appendChild(cover(item, 'is-thumb'));
      const text = el('span', 'home-store-row-text');
      text.append(el('b', '', item.title), el('small', '', originLine(item)));
      row.appendChild(text);
      if (item.update) {
        row.appendChild(button('home-store-update', t('update'), () => this._update(item)));
      } else {
        const more = button('home-store-more', null, () => this._menu(item));
        more.appendChild(icon('ti-dots'));
        more.setAttribute('aria-label', t('more', { name: item.title }));
        row.appendChild(more);
      }
      list.appendChild(row);
    }
    return list;
  }

  /* ── La scheda ───────────────────────────────────────────────────────── */

  /** La scheda di *id*; quella di un pezzo `part_of` e' la scheda di chi lo porta. */
  async openItem(id, { hop = true } = {}) {
    const item = await this._get(id);
    if (!item) return;
    if (hop && item.part_of) {
      await this.openItem(item.part_of, { hop: false });
      return;
    }
    this._sheetFor(item);
  }

  async _get(id) {
    try {
      return (await rpc.store('get', { id, lang: i18n.locale })).item;
    } catch (err) {
      console.warn('store: get failed', err?.code || err);
      showToast(t('failed'), 'error');
      return null;
    }
  }

  _sheetFor(item) {
    /* La copertina intera, mai tagliata: un'app che e' uno strumento (quadrata)
       siede al centro sul suo stesso colore sfocato; un quaderno pronto e una
       skill tengono la copertina larga. */
    const banner = hasBanner(item);
    const top = el('div', `home-store-sheet-top is-${banner && item.kind === 'app' ? 'ready' : item.kind}`);
    if (!banner && item.kind === 'app' && squareArt(item)) {
      const blur = document.createElement('img');
      blur.src = squareArt(item);
      blur.alt = '';
      blur.className = 'home-store-sheet-blur';
      top.append(blur, cover(item, 'is-sheet-icon'));
    } else {
      top.appendChild(cover(item, 'is-hero'));
    }
    const title = el('div', 'home-store-sheet-title');
    const meta = el('span', 'home-store-sheet-meta');
    meta.append(el('span', `home-store-kind is-${shelfOf(item)}`, t(`one.${shelfOf(item)}`)), statePill(item));
    title.append(meta, el('h2', '', item.title));
    const children = [top, title, el('p', 'home-store-desc', item.description || item.summary)];
    if (item.preview?.length) children.push(this._preview(item.preview));
    const facts = this._facts(item);
    if (facts) children.push(facts);
    const foot = el('div', 'home-store-foot');
    /* Sotto il tasto, dove va a finire: una cosa di quaderno non ha cestino,
       va via col suo quaderno. */
    const under = inNotebook(item) ? 'underNotebook' : 'under';
    foot.append(...this._primary(item), el('p', 'home-store-under', t(under)));
    children.push(foot);
    openActionSheet(this.sheet, {
      children, cls: 'home-store-sheet', closeLabel: t('close'),
      onClose: () => closeActionSheet(this.sheet),
    });
  }

  _preview(lines) {
    const box = el('div', 'home-store-try');
    box.appendChild(el('span', 'home-store-try-head', t('preview')));
    for (const line of lines) {
      box.appendChild(el('div', line.who === 'user' ? 'home-store-try-user' : 'home-store-try-jenny', line.text));
    }
    return box;
  }

  _facts(item) {
    const rows = [];
    if (item.say) rows.push(['ti-message-2', t('fact.say'), t('quoted', { text: item.say })]);
    if (item.hosts?.length) rows.push(['ti-world', t('fact.hosts'), item.hosts.join(', ')]);
    if (item.has_code) rows.push(['ti-code', t('fact.code'), t('fact.codeSub')]);
    /* Il codice del pezzo nel repo pubblico della bottega: il server ha gia' controllato
       che il link sia un commit su github.com (`remote.source_link`); si apre fuori. */
    const source = sourceLink(item);
    if (source) {
      rows.push(['ti-brand-github', t('fact.source'), t('fact.sourceSub', { commit: source.commit }),
        source.url]);
    }
    /* Di cosa e' fatta una cosa di quaderno non interessa: si dice cosa fa. */
    if (item.includes?.length && !inNotebook(item)) {
      const names = item.includes.map((p) => (p.state === 'available' ? p.title : t('includesMine', { name: p.title })));
      rows.unshift(['ti-package', t('includes'), names.join(' · ')]);
    }
    if (!rows.length) return null;
    const box = el('div', 'home-store-facts');
    for (const [glyph, head, sub, url] of rows) {
      const row = url
        ? button('home-store-fact is-link', '', () => openOutsideWebView(url))
        : el('div', 'home-store-fact');
      const text = el('span');
      text.append(document.createTextNode(head), el('small', '', sub));
      row.append(icon(glyph), text);
      if (url) row.appendChild(icon('ti-external-link'));
      box.appendChild(row);
    }
    return box;
  }

  /** Il tasto grande; per una cosa di quaderno che c'e' gia', «Continua in …»
   *  e sotto il secondo, per prenderla in un altro quaderno. */
  _primary(item) {
    const here = inNotebook(item) ? runningIn(item) : null;
    if (item.state === 'update') {
      /* Un corso che gira in un quaderno resta raggiungibile anche da vecchio. */
      const update = button('home-store-big', t('update'), () => this._update(item));
      if (!here) return [update];
      return [update, button('home-store-second', t('continue', { name: here }), () => {
        closeActionSheet(this.sheet);
        this.onNotebook(here);
      })];
    }
    if (item.needs_newer && (item.state === 'available' || inNotebook(item))) {
      return [disabledKey(t('newer'))];
    }
    if (item.outdated) {
      /* La versione in vetrina e' in un formato che questa Jenny non legge piu':
         lo dice il tasto, prima di chiedere lingua o quaderno. Dove gira gia', ci
         si torna. */
      const off = disabledKey(t('outdated'));
      if (!here) return [off];
      return [button('home-store-big', t('continue', { name: here }), () => {
        closeActionSheet(this.sheet);
        this.onNotebook(here);
      }), off];
    }
    if (inNotebook(item)) {
      const verb = isReady(item) ? 'begin' : 'add';
      if (here) {
        return [
          button('home-store-big', t('continue', { name: here }), () => {
            closeActionSheet(this.sheet);
            this.onNotebook(here);
          }),
          button('home-store-second', t(`${verb}Elsewhere`), () => this.take(item)),
        ];
      }
      return [button('home-store-big', t(verb), () => this.take(item))];
    }
    if (item.state === 'available') {
      return [button('home-store-big', t('install'), () => this._install(item))];
    }
    return [button('home-store-big', t(`use.${item.kind}`), () => this._use(item))];
  }

  /* ── I gesti ─────────────────────────────────────────────────────────── */

  async _install(item) {
    try {
      await rpc.store('install', { id: item.id });
    } catch (err) {
      showToast(errorText(err), 'error');
      return;
    }
    await this.refresh();
    closeActionSheet(this.sheet);
    showToast(t('installed', { name: item.title }), 'success');
  }

  async _update(item) {
    try {
      await rpc.store('update', { id: item.id });
    } catch (err) {
      showToast(errorText(err), 'error');
      return;
    }
    showToast(t('updated', { name: item.title }), 'success');
    closeActionSheet(this.sheet);
    await this.refresh();
  }

  _use(item) {
    closeActionSheet(this.sheet);
    if (item.kind === 'app' && item.folder) this.onOpenApp(item.folder);
    if (item.kind === 'skill') this.onUseSkill(item.say || item.title);
  }

  /* ── Prendere in un quaderno ─────────────────────────────────────────── */

  /** Prendi in un quaderno la cosa *ref* (il pezzo o il suo id): con *notebook*
   *  dritto li', se no «Dove lo prendi?». Un quaderno pronto (un'app che lo
   *  conduce) nasce sempre nuovo: *notebook* serve solo a riaprirlo se c'e' gia'. Una cosa
   *  generale apre la sua scheda.
   *  La chiamano anche la chat (la scheda di Jenny) e un'app del corso aperta
   *  da fuori. */
  async take(ref, { notebook = null, language = null } = {}) {
    const item = typeof ref === 'object' && ref?.notebooks ? ref
      : await this._get(typeof ref === 'string' ? ref : ref?.id);
    if (!item) return;
    if (!inNotebook(item)) {
      this._sheetFor(item);
      return;
    }
    const there = notebook && (item.notebooks || []).find((n) => n.name === notebook);
    if (there && isHere(item, there)) {
      closeActionSheet(this.sheet);
      await this.onNotebook(notebook);
      return;
    }
    if (item.outdated) {
      showToast(t('error.outdated'), 'error');
      return;
    }
    // Un corso che si segue in piu' lingue chiede prima quale: e' del quaderno.
    const langs = item.languages || [];
    if (langs.length > 1 && !language) {
      this._languageSheet(item, (code) => this.take(item, { notebook, language: code }));
      return;
    }
    /* Un quaderno pronto non entra in uno che c'e': e' lui a dire come funziona
       il quaderno, e le sue regole si mescolerebbero a quelle che ci sono. Il
       foglio resta, come conferma: nasce un quaderno. */
    if (notebook && !isReady(item)) {
      await this._go(item, { notebook, language });
      return;
    }
    this._whereSheet(item, language);
  }

  /* Le lingue del corso, ognuna col suo nome scritto in lei: chi non legge la
     lingua della casa riconosce la sua. */
  _languageSheet(item, then) {
    const rows = [...sheetHead(t('language.title'), t('language.sub'))];
    for (const lang of item.languages || []) {
      rows.push(sheetRow('ti-language', lang.name, '', '', () => then(lang.code),
        { storeLanguage: lang.code }));
    }
    rows.push(button('home-store-second', t('later'), () => closeActionSheet(this.sheet)));
    openActionSheet(this.sheet, {
      children: rows, cls: 'home-store-sheet', closeLabel: t('close'),
      onClose: () => closeActionSheet(this.sheet),
    });
  }

  _newName(item, language) {
    return (language && item.new_notebooks?.[language]) || item.new_notebook || item.title;
  }

  /* In cima il quaderno nuovo, gia' col suo nome: e' quasi sempre la risposta.
     Sotto, per un'app o una skill, i quaderni che ci sono; uno dove la cosa c'e'
     gia' la riapre. Un quaderno pronto (un'app che lo conduce) nasce sempre
     nuovo: sotto ci sono solo i quaderni dove c'e' gia', per riaprirli. */
  _whereSheet(item, language = null) {
    const ready = isReady(item);
    const rows = [
      ...sheetHead(t('where.title'), t(ready ? 'where.sub' : 'where.subPiece')),
      sheetRow('ti-plus', t('where.newNamed', { name: this._newName(item, language) }),
        t(ready ? 'where.newSub' : 'where.newSubPiece'), 'is-primary',
        () => this._go(item, { language }), { storeWhere: 'new' }),
    ];
    for (const nb of item.notebooks || []) {
      if (isHere(item, nb)) {
        rows.push(sheetRow('ti-notebook', nb.name, t('where.here'), '', () => {
          closeActionSheet(this.sheet);
          this.onNotebook(nb.name);
        }, { storeWhere: nb.name }));
        continue;
      }
      if (ready) continue;
      rows.push(sheetRow('ti-notebook', nb.name, '', '',
        () => this._go(item, { notebook: nb.name, language }), { storeWhere: nb.name }));
    }
    rows.push(button('home-store-second', t('later'), () => closeActionSheet(this.sheet)));
    openActionSheet(this.sheet, {
      children: rows, cls: 'home-store-sheet', closeLabel: t('close'),
      onClose: () => closeActionSheet(this.sheet),
    });
  }

  /* Il tocco: un foglio che dice cosa sta facendo, niente domande, poi il
     quaderno con la sua chat, dove Jenny ha gia' scritto. */
  async _go(item, { notebook = null, language = null }) {
    const name = notebook || this._newName(item, language);
    openActionSheet(this.sheet, {
      children: [busyNode(t('busy', { name }))], cls: 'home-store-sheet', closeLabel: t('close'),
      onClose: () => closeActionSheet(this.sheet),
    });
    const params = {
      id: item.id, lang: i18n.locale, ...(language ? { language } : {}),
      ...(notebook ? { notebook } : { new: true }),
    };
    let out;
    try {
      out = await rpc.store('take', params);
    } catch (err) {
      console.warn('store: take failed', err?.code || err);
      closeActionSheet(this.sheet);
      showToast(errorText(err), 'error');
      return;
    }
    closeActionSheet(this.sheet);
    this.refresh();
    await this.onNotebook(out.notebook);
  }

  _menu(item) {
    const rows = [...sheetHead(item.title, originLine(item))];
    if (item.kind === 'app') {
      rows.push(sheetRow('ti-player-play', t('menu.open'), '', '', () => {
        closeActionSheet(this.sheet);
        this.onOpenApp(item.folder);
      }));
    }
    if (item.kind === 'skill') {
      rows.push(sheetRow('ti-message-2', t('menu.use'), '', '', () => {
        closeActionSheet(this.sheet);
        this.onUseSkill(item.title);
      }));
      rows.push(sheetRow(item.disabled ? 'ti-player-play' : 'ti-player-pause',
        t(item.disabled ? 'menu.on' : 'menu.off'), t(item.disabled ? 'menu.onSub' : 'menu.offSub'), '',
        () => this._toggle(item)));
    }
    if (FILE_DOOR) rows.push(sheetRow('ti-file-export', t('menu.export'), t('menu.exportSub'), '', () => this._export(item)));
    rows.push(sheetRow('ti-trash', t('menu.remove'), t('menu.removeSub'), 'is-danger', () => this._remove(item)));
    openActionSheet(this.sheet, {
      children: rows, closeLabel: t('close'), onClose: () => closeActionSheet(this.sheet),
    });
  }

  async _toggle(item) {
    closeActionSheet(this.sheet);
    try {
      await rpc.store('toggle', { folder: item.folder, on: Boolean(item.disabled) });
    } catch (err) {
      showToast(errorText(err), 'error');
      return;
    }
    await this.refresh();
  }

  async _remove(item) {
    closeActionSheet(this.sheet);
    const params = item.id ? { id: item.id } : { kind: item.kind, folder: item.folder };
    let out;
    try {
      out = await rpc.store('remove', params);
    } catch {
      showToast(t('failed'), 'error');
      return;
    }
    await this.refresh();
    showUndo(t('removed', { name: item.title }), async () => {
      const back = item.id ? { id: item.id } : { kind: item.kind, trash_id: out.trash_id };
      try {
        await rpc.store('restore', back);
      } catch {
        showToast(t('failed'), 'error');
      }
      await this.refresh();
    }, { label: t('undo') });
  }

  async _export(item) {
    closeActionSheet(this.sheet);
    let out;
    try {
      out = await rpc.store('export', { kind: item.kind, folder: item.folder });
    } catch {
      showToast(t('failed'), 'error');
      return;
    }
    const bytes = Uint8Array.from(atob(out.data), (c) => c.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: 'application/zip' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = out.filename;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  }
}
