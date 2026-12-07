/** La casa — la bacheca di un quaderno.
 *
 *  **Un quaderno si apre sulla bacheca, non sulle pagine.** La wiki resta dov'e'
 *  e resta la fonte di verita', ma diventa l'archivio di Jenny: qui ci sono
 *  poche schede curate (una per soggetto, ognuna col suo cassetto), i post-it
 *  delle attese, i fili fra le schede e la busta con le proposte di Jenny.
 *
 *  La grammatica, e ogni oggetto ne dice una sola cosa:
 *  - **polaroid** = un soggetto. Tocca: apre il cassetto. Trascina: la sposti, e
 *    la puntina diventa rossa — da li' Jenny non la tocca piu'. Tieni premuto:
 *    si accendono i suoi fili, con l'etichetta, il resto si attenua, e in basso
 *    sale la barra della scheda (Rinomina · Togli dalla bacheca).
 *  - **il muro vuoto**: tienilo premuto e nasce una scheda li', sotto il dito
 *    (lo stesso del + in alto, che la mette al centro di quel che guardi).
 *  - **post-it** = le attese di una scheda, uno per scheda: le prossime tre,
 *    e «+N» per le altre; un filo dal suo chiodo a quello della sua polaroid.
 *    Tocca: il cassetto della scheda, col calendario intero. Trascina: lo
 *    sposti, come una scheda. Fino al 12/10/2026 ogni *attesa* era un post-it a
 *    se', senza filo: sette foglietti per tre piante, e di chi fossero lo
 *    diceva solo la vicinanza.
 *  - **post-it lilla** = le tue note di una scheda, accorpate: le ultime due e
 *    «+N note». **galleria** = le sue foto, un mazzetto di polaroid col numero.
 *    Stessa grammatica del giallo (un filo verso la scheda, trascina per
 *    spostarli), ma il tocco apre il foglio delle note o la galleria **qui**,
 *    sulla bacheca, senza passare dal cassetto. Fino al 14/10/2026 le note
 *    stavano solo nel cassetto e le foto erano sezioni in fondo al cassetto.
 *  - **busta** = le proposte di Jenny. E' l'unico modo in cui la bacheca cambia
 *    forma senza che sia tu a farlo.
 *  - **un segnale per scheda, al massimo**: angolo rosso (un problema), angolo
 *    giallo (un'attesa vicina), puntino blu (novita' dall'ultima apertura).
 *
 *  **Il muro**: le posizioni sono in percento dello schermo, anche negative, e
 *  le decide il server; il client le disegna, e quando sposti qualcosa lo dice
 *  al server (`board.move`) — mai a `localStorage`, che la WebView perde al
 *  kill. Spostare e ingrandire il muro e' di d3-zoom; un dito su una scheda e'
 *  della scheda, finche' non ne arriva un secondo.
 *
 *  La bacheca e' anche **un elenco**: ogni oggetto e' un `role="button"`
 *  focalizzabile, e la vista elenco mostra le stesse schede in fila, per chi
 *  non ama le bacheche e per lo screen reader.
 */

import { shortDate } from './shared/when.js';
import { api } from './shared/api-client.js';
import { rpc } from './shared/rpc-client.js';
import { i18n } from './shared/i18n.js';
import { focusWhenSettled, keepSheetHeight } from './shared/sheet.js';
import { zoneWatchText } from './shared/cron-view.js';
import { ensureVendor, escapeHtml, showToast, showUndo } from './shared/utils.js';
import { sanitizeContent } from './shared/markdown.js';
import { WikiSearchIndex, foldText } from './shared/wiki-search.js';
import { metaText, renderBlock } from './home-board-blocks.js';
import { DrawerNotes } from './home-board-notes.js';
import { DrawerPhotos, PhotoUrls } from './home-board-photos.js';
import { automationRow, rhythmLabel } from './home-board-automation.js';
import { agendaList, reminderForm } from './home-board-agenda.js';
import { confirmDialog } from './shared/dialog.js';
import { lockLine, writeFailedToast } from './shared/dom.js';

/* Le misure del gesto, prese dal mockup e provate sul quadrato del Titan 2. */
const LONG_PRESS_MS = 450;
const DRAG_THRESHOLD_PX = 6;
/* L'etichetta di un filo acceso sta al 62% verso l'altro capo: a meta' finiva
   sotto la scheda sollevata. */
const LABEL_AT = 0.62;
/* L'anteprima di una pagina fuori bacheca: le prime righe, non la pagina. */
const PREVIEW_CHARS = 170;
/* Le pagine che il vuoto della bacheca mostra, al piu': le altre dalla lente. */
const EMPTY_PAGES = 5;

/** Il colore della «foto» di una polaroid, da quello che la scheda e'.
 *
 *  Una tinta per id, stabile fra due aperture e fra due telefoni: la memoria di
 *  *dove* sta una cosa passa anche dal suo colore. Saturazione e luce restano
 *  basse, cosi' il colore e' un indizio e non una decorazione che grida. */
export function tintFor(id) {
  let h = 0;
  for (const ch of String(id || '')) h = (h * 31 + ch.codePointAt(0)) % 360;
  return [`hsl(${h} 32% 46%)`, `hsl(${(h + 18) % 360} 38% 28%)`];
}

/** La data di un'attesa, come la scrive un post-it: «10 ott», «mar 2027».
 *  Una condizione si scrive per quello che misura: «umidita' < 30». */
export function whenLabel(when, locale = i18n.locale) {
  if (!when) return '';
  if (when.kind === 'condition') return `${when.field} ${when.op} ${when.value}`;
  /* «Quando arrivi a…»: un posto, non un giorno. Ferma (posizione illeggibile)
     lo dice subito, o il post-it promette un arrivo che nessuno guarda. */
  if (when.kind === 'zone') {
    const label = i18n.t('board.reminder.zone', { place: when.name || '' });
    const stuck = when.watch === 'blind' || when.watch === 'no_permission' || when.watch === 'off';
    return stuck ? `${label} · ${zoneWatchText(when.watch, (k, p) => i18n.t(k, p))}` : label;
  }
  const [y, m, d] = String(when.date || '').split('-').map(Number);
  if (!y || !m) return '';
  const day = new Date(y, m - 1, d || 1);
  const opts = when.precision === 'month'
    ? { month: 'short', year: 'numeric' }
    : { day: 'numeric', month: 'short' };
  try {
    const date = new Intl.DateTimeFormat(locale, opts).format(day);
    /* Un cron «una volta sola» ha anche l'ora: «21 ott, 09:00». */
    return when.time ? `${date}, ${when.time}` : date;
  } catch (_) {
    return when.date;
  }
}

/** Un istante in breve, per i fogli della bacheca: «dom 25, 18:30». */
function shortStamp(iso, locale = i18n.locale) {
  const at = iso ? new Date(iso) : null;
  if (!at || Number.isNaN(at.getTime())) return '';
  try {
    return new Intl.DateTimeFormat(locale, {
      weekday: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    }).format(at);
  } catch {
    return at.toISOString();
  }
}

/** L'ultima riga dell'etichetta di un cron: com'è andato l'ultimo giro.
 *
 *  In pausa lo dice per primo; poi un monitor che non riesce a guardare (va
 *  detto, o il suo silenzio sembra un «niente da dire»); poi l'ultimo esito, o
 *  l'ultimo giro muto. Un monitor che non ha ancora girato dice come lavora. */
function autoLastLine(job, locale = i18n.locale) {
  if (job.paused) return i18n.t('board.cron.paused');
  if (job.couldNotCheck > 0) return i18n.t('board.auto.trouble', { count: job.couldNotCheck });
  const result = job.result;
  /* Un promemoria apre un discorso nella chat del quaderno: qui si dice com'è
     andata, non si ripete il messaggio (una seduta serale riempiva la bacheca
     coi suoi tre paragrafi). Il testo intero resta nel cassetto. */
  if (result?.text && job.mode !== 'monitor') {
    const when = shortStamp(result.textAt || result.at, locale);
    if (result.replied === true) return i18n.t('board.auto.replied', { when });
    if (result.replied === false) return i18n.t('board.auto.waiting', { when });
    return i18n.t('board.auto.wrote', { when });
  }
  if (result?.text) return i18n.t('board.auto.last', { text: result.text });
  if (result?.at) {
    let when = '';
    try {
      when = new Intl.DateTimeFormat(locale, { weekday: 'short', day: 'numeric' })
        .format(new Date(result.at));
    } catch {
      when = '';
    }
    return i18n.t('board.auto.quiet', { when });
  }
  return job.mode === 'monitor' ? i18n.t('board.auto.onlyIf') : '';
}

/** Il giorno di *d* come `AAAA-MM-GG`, nell'ora di chi guarda (non in UTC). */
function localDay(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Le attese in gruppi, nell'ordine del calendario di cura: quelle gia'
 *  passate e ancora aperte («in ritardo»), poi un gruppo per mese, poi quelle a
 *  condizione, che un giorno non ce l'hanno («quando succede»).
 *
 *  Arrivano gia' ordinate dal gateway (`model.sorted_notes`), quindi ogni
 *  gruppo e' una corsa di righe vicine. Un'attesa «a marzo» non e' in ritardo
 *  finche' marzo non e' finito. Il nome del mese porta l'anno solo se non e'
 *  quello in corso. */
export function reminderGroups(rems, today = new Date(), locale = i18n.locale) {
  const now = localDay(today);
  const groups = [];
  let cur = null;
  for (const rem of rems || []) {
    const when = rem.when || {};
    const date = String(when.date || '');
    let key = 'whenever';
    if (when.kind !== 'condition' && date) {
      const late = when.precision === 'month' ? date.slice(0, 7) < now.slice(0, 7) : date < now;
      key = late ? 'overdue' : date.slice(0, 7);
    }
    if (!cur || cur.key !== key) {
      const kind = key === 'overdue' || key === 'whenever' ? key : 'month';
      cur = { key, kind, label: kind === 'month' ? monthLabel(key, today, locale) : '', items: [] };
      groups.push(cur);
    }
    cur.items.push(rem);
  }
  return groups;
}

function monthLabel(ym, today, locale) {
  const [y, m] = ym.split('-').map(Number);
  const opts = y === today.getFullYear() ? { month: 'long' } : { month: 'long', year: 'numeric' };
  try {
    return new Intl.DateTimeFormat(locale, opts).format(new Date(y, m - 1, 1));
  } catch (_) {
    return ym;
  }
}

/** Una riga di «dall'ultima volta», nella lingua di chi guarda.
 *
 *  Le righe le scrive il codice (i comandi, l'orologio, i cron agganciati), mai il
 *  modello: raccontano quel che e' stato fatto davvero. Arrivano come tipo e
 *  parametri, e la frase si compone qui. */
export function sinceText(row) {
  const key = `board.since.kind.${row?.kind}`;
  const params = { ...(row || {}) };
  /* Lo stato di un'app arriva come parola chiave (`alarm`, `stale`…): la
     frase la dice nella lingua di chi guarda. */
  if (row?.kind === 'app_event') params.state = i18n.t(`board.app.event.${row.state}`);
  return i18n.tOr(key, i18n.t('board.since.kind.other'), params);
}

/* Il muro, in percento dello schermo (come le posizioni): dall'origine fino a
   dieci schermi per lato, anche in negativo (`model.WALL_MAX`). Lo schermo
   d'aria oltre l'oggetto piu' lontano e l'ingrandimento possibile. L'ingombro
   degli oggetti e' `model.CARD_BOX`/`AGENDA_BOX`. */
const WALL_MAX = 1000;
const AIR = 100;
const ZOOM_EXTENT = [0.3, 2.2];
const ITEM_BOX = { card: [20, 40], postit: [24, 44], notes: [24, 36], photos: [21, 32], auto: [30, 40] };
/* Entrando, la bacheca si inquadra tutta (`zoomToFit`): l'aria in pixel fra le
   schede e il bordo, e l'ingrandimento massimo di quell'inquadratura — a
   grandezza naturale, non oltre: due schede sole non diventano due manifesti. */
const FIT_PAD = 16;
const FIT_MAX_K = 1;
/* d3, che sposta e ingrandisce il muro: gia' spedito per le Jenny App, e
   caricato alla prima bacheca aperta, non all'avvio della casa. */
const D3_JS = '/html-mobile/assets/vendor/d3@7/d3.min.js';
/* A quanti pixel dal bordo il muro comincia a scorrere sotto una scheda
   trascinata, e di quanto a ogni movimento. */
const EDGE_SCROLL_PX = 36;
const EDGE_SCROLL_STEP = 14;

/** Il puntatore resta all'elemento anche fuori dai suoi bordi. Puo' rifiutare
 *  (un puntatore gia' finito, un evento sintetico): il gesto va avanti lo stesso. */
function capture(el, pointerId) {
  try {
    el.setPointerCapture?.(pointerId);
  } catch {
    /* niente: senza cattura il gesto funziona finche' il dito resta sopra */
  }
}

/** Dove sta il centro di una puntina, nelle coordinate del muro (senza zoom). */
function pinCenter(el, box, zoom = 1) {
  const pin = el.querySelector('.home-board-pin');
  const r = (pin || el).getBoundingClientRect();
  return {
    x: (r.left - box.left + r.width / 2) / zoom,
    y: (r.top - box.top + r.height / 2) / zoom,
  };
}

export class HomeBoard {
  /**
   * @param onOpenCard  `(cardId, title)` — apre il cassetto.
   * @param onOpenApp   `(slug, {page})` — apre lo schermo di un'app, sulla sua home o su
   *                    *page* (la pagina di una schedina).
   * @param onOpenPage  `(path, label, cardId)` — apre una pagina nel lettore.
   * @param onAskJenny  `(text)` — porta una frase gia' scritta nella chat.
   * @param sheet       il foglio condiviso della bacheca (`HomeBoardSheet`).
   */
  constructor({ onOpenCard, onOpenApp, onOpenPage, onAskJenny, sheet } = {}) {
    this.el = document.getElementById('home-board');
    this.canvas = document.getElementById('home-board-canvas');
    this.wall = document.getElementById('home-board-wall');
    this.threads = document.getElementById('home-board-threads');
    /* I fili delle schedine delle app hanno uno strato loro: sopra le schede (l'icona
       dell'app compresa), sotto le schedine. Senza `z-index`: lo dice l'ordine nel DOM. */
    this.componentThreads = document.getElementById('home-board-component-threads');
    this.sinceBtn = document.getElementById('home-board-since');
    this.listEl = document.getElementById('home-board-list');
    this.emptyEl = document.getElementById('home-board-empty');
    this.onOpenCard = onOpenCard;
    this.onOpenApp = onOpenApp;
    this.onOpenPage = onOpenPage;
    this.onAskJenny = onAskJenny;
    this.sheet = sheet;
    this.notebook = null;
    this.data = null;
    /** La scheda coi fili accesi, o `null`. */
    this.focus = null;
    this.listView = false;
    this._token = 0;
    this._graph = null;

    /** Dove si guarda il muro: lo spostamento in pixel e l'ingrandimento, una
     *  `ZoomTransform` di d3 (`{x, y, k}`) che solo d3-zoom cambia. Non si
     *  ricorda: dal 06/10/2026 ogni ingresso nella bacheca la inquadra tutta
     *  (`zoomToFit`). */
    this.view = { x: 0, y: 0, k: 1 };
    /** Il muro e' stato mosso da un dito dopo l'ingresso: la risposta del
     *  server, se arriva dopo, non gli rifa' l'inquadratura sotto il dito. */
    this._touched = false;
    /** L'inquadratura e' in attesa che la tela abbia una misura (v. `_fit`). */
    this._fitOnSize = false;
    /** d3-zoom e la tela a cui e' legato, dalla prima bacheca aperta. */
    this._zoom = null;
    this._sel = null;
    /** Il trascinamento di una scheda in corso, con il modo di annullarlo. */
    this._itemDrag = null;
    /** La barra della scheda tenuta premuta, creata la prima volta che serve. */
    this._cardBar = null;
    /** Un piano aperto tiene il quaderno (`home-plan.js`): la bacheca si
     *  guarda, si aprono schede e cassetti, ma non si sposta, non si crea e
     *  non si rinomina niente. Il server rifiuta comunque le scritture. */
    this.locked = false;
    this.lockEl = document.getElementById('home-board-lock');

    /* Le note e le foto di una scheda si aprono anche da qui, nello stesso
       foglio del cassetto: una scrittura rilegge la scheda e ridisegna il muro. */
    this.photoUrls = new PhotoUrls();
    const write = (method, params) => this._writeAttached(method, params);
    this.cardNotes = sheet ? new DrawerNotes({ sheet, write }) : null;
    this.cardPhotos = sheet
      ? new DrawerPhotos({ sheet, write, notebook: () => this.notebook, urls: this.photoUrls })
      : null;
    if (this.cardPhotos) this.cardPhotos.onFailed = () => showToast(i18n.t('board.section.failed'), 'error');

    this.sinceBtn?.addEventListener('click', () => this.openSince());
    /* Il menu del browser sulla pressione lunga non deve mai comparire sopra
       una scheda. */
    this.canvas?.addEventListener('contextmenu', (e) => e.preventDefault());
    /* I fili si ridisegnano quando la tela cambia misura: la tastiera che sale,
       la rotazione. Senza `ResizeObserver` (un banco senza layout) si
       ridisegnano solo quando la bacheca si ridisegna. */
    if (this.canvas && typeof ResizeObserver !== 'undefined') {
      this._resize = new ResizeObserver(() => {
        this._fitExtent();
        if (this._fitOnSize && this.zoomToFit()) this._showWall();
        this.drawThreads();
      });
      this._resize.observe(this.canvas);
    }
    document.fonts?.ready?.then(() => this.drawThreads());
  }

  /** Carica e disegna la bacheca di *notebook*.
   *
   *  *fit* e' chi entra nel quaderno da fuori — i Quaderni, la sua scheda, la
   *  porta appesa, un quaderno appena nato (v. `HomeApp.openNotebook`): la
   *  bacheca si inquadra tutta. Chi ci torna da dentro — Indietro da un
   *  cassetto o da una pagina, il percorso in alto — la ritrova dove l'aveva
   *  lasciata. Si inquadra comunque quando una vista a cui tornare non c'e':
   *  questo muro non e' ancora stato disegnato, o l'ultimo era di un altro
   *  quaderno. */
  async load(notebook, { fit = false } = {}) {
    const token = ++this._token;
    /* Un altro quaderno: il muro di quello di prima si toglie **subito**. Restava
       a schermo finche' la bacheca nuova non arrivava, e per quel momento
       sembrava la sua. Lo stesso quaderno invece resta com'e' fino alla
       risposta: ridisegnare da vuoto sarebbe un lampo per niente. */
    if (notebook !== this.notebook) {
      this.photoUrls.drop();
      this._graph = null;
      this.focus = null;
      this.data = null;
      this._clear();
      if (this.emptyEl) this.emptyEl.hidden = true;
    }
    const same = notebook === this.notebook && Boolean(this.data);
    const frame = fit || !same;
    this.notebook = notebook;
    this._touched = false;
    /* Lo stesso quaderno ha gia' il suo muro a schermo: se va inquadrato, lo si
       fa subito, prima che la bacheca si veda, invece di mostrarlo dove lo si
       era lasciato e farlo saltare all'arrivo della risposta. */
    if (frame && same) this._fit();
    let data;
    try {
      if (!this._zoom) {
        await ensureVendor(D3_JS);
        this._bindZoom();
      }
      data = await api.getBoard(notebook);
    } catch (err) {
      if (token !== this._token) return;
      console.warn('home.board: board failed', err);
      this.data = null;
      this._clear();
      this._empty(err?.status === 503 ? 'scope.createWikiOff' : 'board.failed');
      return;
    }
    if (token !== this._token) return;
    this.data = data;
    this.render();
    /* Nello stesso giro del disegno, quindi prima del primo fotogramma: la
       bacheca compare gia' inquadrata, mai all'origine e poi zoomata. */
    if (frame && !this._touched) this._fit();
    /* «L'ultima volta» e' adesso: la riga di novita' che hai appena visto non
       deve riaccendersi alla prossima apertura. */
    if (data.exists) {
      rpc.board('seen', notebook).catch((err) => console.warn('home.board: seen failed', err));
    }
  }

  /** Ridisegna da quel che si sa, senza chiedere al server. */
  render() {
    const data = this.data;
    this._clear();
    for (const url of this._mediaUrls || []) URL.revokeObjectURL(url);
    this._mediaUrls = [];
    if (!data) return;
    this._fitExtent();
    this._drawSince();
    /* Una bacheca senza schede può avere lo stesso le cose di tutto il quaderno:
       il post-it libero dei promemoria, l'etichetta libera dei cron. */
    const free = (data.postits || []).some((p) => !p.card)
      || (data.autoLabels || []).some((l) => !l.card);
    if (!data.cards.length && !free) {
      this._empty('board.empty.title');
      return;
    }
    this.emptyEl.hidden = true;
    if (this.listView) {
      this._drawList();
      return;
    }
    /* I post-it prima delle schede: se una gli sta sopra, si legge la scheda.
       Il giallo, il lilla, la galleria. */
    for (const postit of data.postits || []) {
      const el = this._postit(postit, data);
      if (el) this.wall.appendChild(el);
    }
    for (const np of data.notePostits || []) {
      const el = this._notePostit(np, data);
      if (el) this.wall.appendChild(el);
    }
    for (const g of data.galleries || []) {
      const el = this._gallery(g, data);
      if (el) this.wall.appendChild(el);
    }
    /* Le etichette menta dei cron: una per scheda, e una di tutto il quaderno. */
    for (const label of data.autoLabels || []) {
      const el = this._autoLabel(label, data);
      if (el) this.wall.appendChild(el);
    }
    /* Le schede: una scheda-app e' la sua icona, una polaroid. Poi i fili delle
       schedine delle app, e sopra le schedine: il tratteggio passa sopra l'icona e
       sotto ogni schedina, sempre. */
    for (const card of data.cards) this.wall.appendChild(this._polaroid(card));
    this.wall.appendChild(this.componentThreads);
    for (const card of data.cards) {
      for (const comp of card.components || []) this.wall.appendChild(this._component(comp, card));
    }
    /* I fili sopra le schede, e niente `z-index` (la casa ne ha uno solo, quello
       di Jenny): li mette sopra l'ordine nel DOM. */
    this.wall.appendChild(this.threads);
    this.drawThreads();
    this._drawCardBar();
    requestAnimationFrame(() => this.drawThreads());
  }

  /** Bacheca o elenco: la stessa cosa, due forme. */
  toggleList() {
    this.listView = !this.listView;
    this.render();
    return this.listView;
  }

  applyTranslations() {
    if (this.data) this.render();
  }

  /* ── Il muro: spostare, ingrandire ── */

  _applyView() {
    const v = this.view;
    this.wall.style.transform = `translate(${v.x}px, ${v.y}px) scale(${v.k})`;
  }

  /** Lega d3-zoom alla tela, una volta. Un dito sul fondo sposta il muro, due lo
   *  ingrandiscono e lo spostano come una mappa; Ctrl+rotella (e la pinza del
   *  trackpad) ingrandisce, la rotella sola sposta. Un dito da solo su una
   *  scheda e' della scheda (`_bind`); il secondo dito ne fa una pinza, e la
   *  scheda torna dov'era. */
  _bindZoom() {
    if (this._zoom) return;
    const { d3 } = window;
    const onItem = (e) => e.target?.closest?.('.home-board-item');
    this._sel = d3.select(this.canvas);
    this._zoom = d3.zoom()
      .scaleExtent(ZOOM_EXTENT)
      .filter((e) => (e.type === 'wheel'
        ? e.ctrlKey
        : !e.button && (e.touches?.length > 1 || !onItem(e))))
      .on('start', (e) => {
        /* Solo un gesto vero: lo scorrimento al bordo sotto una scheda
           trascinata e' un gesto del codice, e non deve lasciarla. */
        if (e.sourceEvent) this._itemDrag?.cancel();
      })
      .on('zoom', (e) => {
        if (e.sourceEvent) this._touched = true;
        this.view = e.transform;
        this._applyView();
      });
    this._sel.call(this._zoom)
      /* Il doppio tocco (e il doppio clic) sul fondo inquadra tutto, come
         l'ingresso. */
      .on('dblclick.zoom', (e) => {
        if (!onItem(e)) this.zoomToFit();
      });
    /* Un tocco sul fondo spegne i fili accesi. */
    this.canvas.addEventListener('click', (e) => {
      if (this._wallLong) {
        this._wallLong = false;
        return;
      }
      if (!onItem(e) && !e.target?.closest?.('.home-board-cardbar') && this.focus) {
        this.setFocus(null);
      }
    });
    this._bindWallPress(onItem);
    this.canvas.addEventListener('wheel', (e) => {
      if (e.ctrlKey) return;
      e.preventDefault();
      const k = this.view.k;
      this._zoom.translateBy(this._sel, -e.deltaX / k, -e.deltaY / k);
    }, { passive: false });
  }

  /** Tenere premuto il muro vuoto fa nascere una scheda li', sotto il dito.
   *
   *  Il fondo e' di d3-zoom, che pero' ascolta mouse e tocco, non i pointer
   *  event: un timer proprio, che qualunque movimento oltre la soglia, un
   *  secondo dito o il dito alzato annullano. Cosi' il gesto non ruba niente
   *  allo spostamento del muro, che parte appena il dito si muove. */
  _bindWallPress(onItem) {
    let press = null;
    const cancel = () => {
      if (press) clearTimeout(press.timer);
      press = null;
    };
    this.canvas.addEventListener('pointerdown', (e) => {
      this._wallLong = false;
      if ((e.button !== undefined && e.button !== 0) || onItem(e)
          || e.target?.closest?.('.home-board-cardbar')) return;
      if (press || e.isPrimary === false) {
        cancel();
        return;
      }
      const box = this.canvas.getBoundingClientRect();
      press = {
        x: e.clientX, y: e.clientY,
        timer: setTimeout(() => {
          const at = this.wallPoint(press.x, press.y, box);
          press = null;
          this._wallLong = true;
          this.openNewCard(at);
        }, LONG_PRESS_MS),
      };
    });
    this.canvas.addEventListener('pointermove', (e) => {
      if (press && Math.hypot(e.clientX - press.x, e.clientY - press.y) >= DRAG_THRESHOLD_PX) cancel();
    });
    for (const type of ['pointerup', 'pointercancel', 'pointerleave']) {
      this.canvas.addEventListener(type, cancel);
    }
  }

  /** Il punto del muro sotto (*clientX*, *clientY*), in percento dello schermo:
   *  la stessa misura delle posizioni delle schede. */
  wallPoint(clientX, clientY, box = this.canvas?.getBoundingClientRect()) {
    if (!box?.width) return this.viewCenter();
    const v = this.view;
    return {
      x: Math.round((((clientX - box.left - v.x) / v.k) / box.width) * 1000) / 10,
      y: Math.round((((clientY - box.top - v.y) / v.k) / box.height) * 1000) / 10,
    };
  }

  /** Il muro non si perde: si puo' andare fin dove c'e' qualcosa, piu' uno
   *  schermo d'aria per lato (e lo schermo dell'origine c'e' sempre). Piu'
   *  piccolo della finestra, d3 lo centra. In pixel del muro, quindi da rifare
   *  quando la tela cambia misura o un oggetto si sposta. */
  _fitExtent() {
    const W = this.canvas?.clientWidth;
    const H = this.canvas?.clientHeight;
    if (!this._zoom || !W || !this.data) return;
    let x0 = 0, y0 = 0, x1 = 100, y1 = 100;
    const take = (pos, w, h) => {
      x0 = Math.min(x0, pos.x); y0 = Math.min(y0, pos.y);
      x1 = Math.max(x1, pos.x + w); y1 = Math.max(y1, pos.y + h);
    };
    /* L'ingombro lo dice il gateway (`box`: una polaroid o una striscia della
       sua taglia); `ITEM_BOX` resta per una risposta di prima. */
    for (const c of this.data.cards) {
      const [w, h] = Array.isArray(c.box) ? c.box : ITEM_BOX.card;
      take(c.pos, w, h);
    }
    for (const p of this.data.postits || []) take(p.pos, ITEM_BOX.postit[0], ITEM_BOX.postit[1]);
    for (const p of this.data.notePostits || []) take(p.pos, ITEM_BOX.notes[0], ITEM_BOX.notes[1]);
    for (const p of this.data.galleries || []) take(p.pos, ITEM_BOX.photos[0], ITEM_BOX.photos[1]);
    for (const p of this.data.autoLabels || []) take(p.pos, ITEM_BOX.auto[0], ITEM_BOX.auto[1]);
    for (const c of this.data.cards) {
      for (const comp of c.components || []) take(comp.pos, comp.box[0], comp.box[1]);
    }
    this._zoom.translateExtent([
      [((x0 - AIR) / 100) * W, ((y0 - AIR) / 100) * H],
      [((x1 + AIR) / 100) * W, ((y1 + AIR) / 100) * H],
    ]);
    /* Un `translateExtent` nuovo non sposta niente da solo: uno spostamento
       nullo rimette la vista dentro. */
    this._zoom.translateBy(this._sel, 0, 0);
  }

  /** Porta il muro alla vista *t*, dentro i suoi bordi. */
  _lookAt(t) {
    this._zoom.transform(this._sel, t);
    this._zoom.translateBy(this._sel, 0, 0);
  }

  /** Il punto del muro al centro della finestra, in coordinate del muro: e' li'
   *  che nasce una scheda accettata dalla busta. */
  viewCenter() {
    const box = this.canvas?.getBoundingClientRect();
    if (!box?.width) return { x: 50, y: 50 };
    const v = this.view;
    return {
      x: Math.round((((box.width / 2 - v.x) / v.k) / box.width) * 1000) / 10,
      y: Math.round((((box.height / 2 - v.y) / v.k) / box.height) * 1000) / 10,
    };
  }

  /** Porta in vista la scheda *id*, se e' fuori (anche solo in parte): una
   *  scheda appena nata o rimessa deve farsi vedere intera, non mezza sotto
   *  l'intestazione. Si sposta il muro quanto basta, con un margine. */
  reveal(id) {
    const el = this.wall?.querySelector(`.home-board-card[data-id="${CSS.escape(id)}"]`);
    const box = this.canvas?.getBoundingClientRect();
    if (!el || !box?.width || !this._zoom) return;
    const r = el.getBoundingClientRect();
    const pad = 12;
    let dx = 0;
    let dy = 0;
    if (r.top < box.top + pad) dy = box.top + pad - r.top;
    else if (r.bottom > box.bottom - pad) dy = box.bottom - pad - r.bottom;
    if (r.left < box.left + pad) dx = box.left + pad - r.left;
    else if (r.right > box.right - pad) dx = box.right - pad - r.right;
    if (dx || dy) this._zoom.translateBy(this._sel, dx / this.view.k, dy / this.view.k);
  }

  /** Inquadra tutto quel che sta sul muro: le schede, i post-it e i foglietti
   *  delle app (che pendono dalla loro tessera e possono stare lontani), misurati
   *  dove sono davvero (inclinati, con la didascalia), centrati nella finestra
   *  con `FIT_PAD` d'aria e sopra la busta, che sta ferma in basso. Fra 0,3 e
   *  grandezza naturale; un muro vuoto torna all'origine. Falso se la tela non
   *  ha ancora una misura, e allora non si e' mosso niente. */
  zoomToFit() {
    if (!this._zoom || !this.canvas || this.listView) return false;
    const box = this.canvas.getBoundingClientRect();
    if (!box?.width || !box?.height) return false;
    const items = this.wall.querySelectorAll(
      '.home-board-card, .home-board-postit, .home-board-gallery, .home-board-autolabel, '
      + '.home-board-component');
    if (!items.length) {
      this._lookAt(window.d3.zoomIdentity);
      return true;
    }
    const v = this.view;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const el of items) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height) return false;  // ancora senza layout
      x0 = Math.min(x0, (r.left - box.left - v.x) / v.k);
      y0 = Math.min(y0, (r.top - box.top - v.y) / v.k);
      x1 = Math.max(x1, (r.right - box.left - v.x) / v.k);
      y1 = Math.max(y1, (r.bottom - box.top - v.y) / v.k);
    }
    const bottom = FIT_PAD;
    const w = box.width - 2 * FIT_PAD;
    const h = Math.max(1, box.height - FIT_PAD - bottom);
    const k = Math.max(ZOOM_EXTENT[0], Math.min(FIT_MAX_K, w / (x1 - x0), h / (y1 - y0)));
    const t = window.d3.zoomIdentity
      .translate(FIT_PAD + w / 2 - ((x0 + x1) / 2) * k, FIT_PAD + h / 2 - ((y0 + y1) / 2) * k)
      .scale(k);
    this._lookAt(t);
    return true;
  }

  /* L'inquadratura dell'ingresso. Se la tela non ha ancora una misura, il muro
     resta nascosto finche' non ce l'ha (`ResizeObserver`): meglio un istante
     vuoto che le schede all'origine e poi un salto. */
  _fit() {
    if (this.zoomToFit()) {
      this._showWall();
      return;
    }
    if (!this._zoom || !this.data || this.listView || typeof ResizeObserver === 'undefined') return;
    this._fitOnSize = true;
    if (this.wall) this.wall.style.visibility = 'hidden';
  }

  _showWall() {
    this._fitOnSize = false;
    if (this.wall) this.wall.style.visibility = '';
  }

  _clear() {
    if (!this.canvas) return;
    this._itemDrag?.cancel();
    for (const el of [...this.wall.children]) {
      if (el !== this.threads && el !== this.componentThreads) el.remove();
    }
    if (this._cardBar) this._cardBar.hidden = true;
    if (this.threads) this.threads.innerHTML = '';
    if (this.componentThreads) this.componentThreads.innerHTML = '';
    if (this.listEl) {
      this.listEl.innerHTML = '';
      this.listEl.hidden = true;
    }
    this.canvas.hidden = false;
    if (this.sinceBtn) this.sinceBtn.hidden = true;
  }

  /** Il vuoto e' il tutorial: una frase, e un esempio che si tocca. */
  _empty(key) {
    if (!this.emptyEl) return;
    this.emptyEl.hidden = false;
    this.emptyEl.innerHTML = '';
    const title = document.createElement('p');
    title.className = 'home-board-empty-title';
    title.textContent = i18n.t(key);
    this.emptyEl.appendChild(title);
    if (key !== 'board.empty.title') return;
    const hint = document.createElement('p');
    hint.className = 'home-board-empty-hint';
    hint.textContent = i18n.t('board.empty.hint');
    const example = document.createElement('button');
    example.type = 'button';
    example.className = 'home-board-empty-example';
    example.textContent = `«${i18n.t('board.empty.example').trim()}…»`;
    example.addEventListener('click', () => this.onAskJenny?.(i18n.t('board.empty.example')));
    this.emptyEl.append(hint, example);
    this._emptyPages(hint, example);
  }

  /** Una bacheca vuota in un quaderno che ha gia' pagine — quelle che la 2.0.0
   *  scriveva senza costruire la bacheca, o quelle di una chat che non l'ha mai
   *  chiesta — non sembra piu' un quaderno nuovo: dice quante sono, ne mostra le
   *  piu' collegate da aprire, e l'esempio chiede la bacheca fatta con quelle.
   *  Fino al 29/11/2026 ci si arrivava solo dalla lente. */
  async _emptyPages(hint, example) {
    const notebook = this.notebook;
    if (!notebook) return;
    let graph = this._graph;
    if (!graph) {
      try {
        graph = await api.getGraph(notebook);
      } catch {
        return;
      }
      if (notebook !== this.notebook) return;
      this._graph = graph;
    }
    if (!hint.isConnected) return;
    const pages = (graph.nodes || []).filter((n) => n.path && n.path !== 'index.md');
    if (!pages.length) return;
    const shown = [...pages].sort((a, b) => (b.degree || 0) - (a.degree || 0)).slice(0, EMPTY_PAGES);
    hint.textContent = i18n.t(pages.length === 1 ? 'board.empty.pagesHintOne' : 'board.empty.pagesHint',
      { count: pages.length });
    const list = document.createElement('div');
    list.className = 'home-board-empty-pages';
    for (const node of shown) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'home-board-empty-page';
      const icon = document.createElement('i');
      icon.className = 'ti ti-file-text';
      icon.setAttribute('aria-hidden', 'true');
      const name = document.createElement('span');
      name.textContent = node.title || node.label || node.path;
      row.append(icon, name);
      row.addEventListener('click', () => this.preview(node.path, null));
      list.appendChild(row);
    }
    if (pages.length > shown.length) {
      const more = document.createElement('button');
      more.type = 'button';
      more.className = 'home-board-empty-more';
      const rest = pages.length - shown.length;
      more.textContent = i18n.t(rest === 1 ? 'board.empty.morePagesOne' : 'board.empty.morePages',
        { count: rest });
      more.addEventListener('click', () => this.openSearch());
      list.appendChild(more);
    }
    hint.after(list);
    /* Un tasto nuovo al posto dell'esempio: quello di `_empty` chiede la
       bacheca da zero. */
    const ask = i18n.t('board.empty.examplePages');
    const fresh = example.cloneNode(false);
    fresh.textContent = `«${ask.trim()}…»`;
    fresh.addEventListener('click', () => this.onAskJenny?.(ask));
    example.replaceWith(fresh);
  }

  /* ── «Dall'ultima volta» ── */

  _sinceCount() {
    const data = this.data;
    if (!data) return 0;
    return data.since.length;
  }

  _drawSince() {
    const n = this._sinceCount();
    if (!this.sinceBtn) return;
    this.sinceBtn.hidden = !n;
    if (!n) return;
    this.sinceBtn.innerHTML = '';
    const dot = document.createElement('span');
    dot.className = 'home-board-since-dot';
    const text = document.createElement('span');
    text.innerHTML = escapeHtml(i18n.t('board.since.row', { count: n }))
      .replace(String(n), `<b>${n}</b>`);
    const chev = document.createElement('i');
    chev.className = 'ti ti-chevron-right home-board-since-chev';
    chev.setAttribute('aria-hidden', 'true');
    this.sinceBtn.append(dot, text, chev);
  }

  openSince() {
    const data = this.data;
    if (!data) return;
    const body = document.createElement('div');
    const list = document.createElement('ul');
    list.className = 'home-board-since-list';
    /* Quel che Jenny ha fatto da sola alla chiusura di una conversazione porta
       il suo turno: sotto l'ultima riga di ogni chiusura c'e' «Rimetti
       com'era», che torna a prima di quella chiusura. Per farlo annulla anche
       le chiusure venute dopo, dall'ultima all'indietro (`turn.undo`): una
       chiusura di prima, annullata da sola con un'altra sopra, lasciava la
       bacheca com'era e toglieva i cassetti (provato sull'emulatore il
       03/12/2026). */
    const order = [];
    const last = new Map();
    data.since.forEach((row, at) => {
      if (!row?.turn) return;
      if (!last.has(row.turn)) order.push(row.turn);
      last.set(row.turn, at);
    });
    data.since.forEach((row, at) => {
      const li = document.createElement('li');
      li.textContent = sinceText(row);
      list.appendChild(li);
      if (row?.turn && last.get(row.turn) === at) {
        list.appendChild(this._sinceUndo(order.slice(order.indexOf(row.turn)).reverse()));
      }
    });
    const note = document.createElement('p');
    note.className = 'home-board-muted';
    note.textContent = i18n.t('board.since.note');
    body.append(list, note);
    this.sheet.open(i18n.t('board.since.title'), body);
  }

  /** La riga «Rimetti com'era» di una chiusura: toglie quel che quel turno e
   *  quelli dopo hanno fatto alla bacheca (schede nate, pagine attaccate,
   *  cassetti), e lascia a portata di dito il contrario. *turns* sono i turni
   *  da annullare, dal piu' recente. */
  _sinceUndo(turns) {
    const li = document.createElement('li');
    li.className = 'home-board-since-undo';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'home-board-since-undo-btn';
    btn.textContent = i18n.t('board.since.undo');
    btn.addEventListener('click', async () => {
      if (btn.disabled) return;
      btn.disabled = true;
      const notebook = this.notebook;
      /* Dal piu' recente all'indietro, e ci si ferma al primo che non torna:
         quelli prima di lui poggiano su di lui. */
      const done = [];
      let left = 0;
      let failed = null;
      for (const turn of turns) {
        let out;
        try {
          out = await rpc.turn('undo', { turn });
        } catch (err) {
          console.warn('home.board: undo of a close failed', err);
          failed = err?.code === 'bad_state' ? 'board.since.undoGone' : 'board.since.undoFailed';
          break;
        }
        if (!((out?.restored || 0) + (out?.removed || 0))) {
          /* Niente e' tornato com'era (tutto cambiato dopo): il turno non
             resta segnato «annullato» per una cosa che non e' successa. */
          await rpc.turn('redo', { turn }).catch(() => {});
          failed = 'board.since.undoFailed';
          break;
        }
        done.push(turn);
        left += out.left || 0;
      }
      if (!done.length) {
        btn.disabled = false;
        showToast(i18n.t(failed), 'error');
        return;
      }
      this.sheet.close();
      await this.load(notebook);
      const partly = left || failed;
      showUndo(i18n.t(partly ? 'board.since.undonePartly' : 'board.since.undone'), async () => {
        try {
          for (const turn of [...done].reverse()) await rpc.turn('redo', { turn });
        } catch (err) {
          console.warn('home.board: redo of a close failed', err);
          showToast(i18n.t('board.since.undoFailed'), 'error');
        }
        await this.load(notebook);
      }, { label: i18n.t('board.since.redo') });
    });
    li.appendChild(btn);
    return li;
  }

  /* ── Gli oggetti ── */

  _place(el, item) {
    /* Percento dello schermo, non del muro: un oggetto non si sposta quando il
       muro cresce. `cqw`/`cqh` sono quelli della tela, che e' la finestra. */
    el.style.left = `${item.pos.x}cqw`;
    el.style.top = `${item.pos.y}cqh`;
    el.dataset.id = item.id;
    const pin = document.createElement('span');
    pin.className = `home-board-pin is-${item.pos.by === 'user' ? 'user' : 'jenny'}`;
    pin.setAttribute('aria-hidden', 'true');
    el.appendChild(pin);
  }

  _polaroid(card) {
    const el = document.createElement('div');
    el.className = `home-board-item home-board-card home-board-polaroid${card.app ? ' is-app' : ''}`;
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    el.style.setProperty('--tilt', `${this._tilt(card.id)}deg`);
    const [a, b] = tintFor(card.id);
    const photo = document.createElement('div');
    photo.className = 'home-board-photo';
    photo.style.background = `linear-gradient(160deg, ${a}, ${b})`;
    if (card.app?.iconImage && !card.glyph) {
      /* Una scheda-app e' la sua icona: quella venuta dalla bottega, intera, come
         nella pagina App e nella testata del quaderno. */
      photo.classList.add('has-image');
      photo.style.background = `center / cover no-repeat url("${card.app.iconImage}")`;
    } else if (card.glyph || card.app?.icon) {
      /* Una scheda-app e' la sua icona: le schedine stanno accanto (`_component`). */
      const icon = document.createElement('i');
      icon.className = `ti ${card.glyph ? `ti-${card.glyph}` : card.app.icon}`;
      icon.setAttribute('aria-hidden', 'true');
      photo.appendChild(icon);
    } else {
      const initial = document.createElement('span');
      initial.className = 'home-board-initial';
      initial.textContent = (card.title || '?').trim().charAt(0).toUpperCase();
      photo.appendChild(initial);
    }
    if (card.signal) {
      const sig = document.createElement('span');
      sig.className = card.signal === 'new' ? 'home-board-sig-dot' : `home-board-sig-corner is-${card.signal}`;
      photo.appendChild(sig);
    }
    /* Il segno ⟳: qualcosa in questo cassetto gira da solo (un cron). Un
       segno e non un segnale: in basso, e mai rosso. */
    if (card.auto) {
      const auto = document.createElement('i');
      auto.className = 'ti ti-refresh home-board-auto';
      auto.setAttribute('aria-hidden', 'true');
      photo.appendChild(auto);
    }
    const label = document.createElement('div');
    label.className = 'home-board-label';
    label.textContent = card.title;
    el.append(photo, label);
    const sigWord = card.signal ? `, ${i18n.t(`board.signal.${card.signal}`)}` : '';
    const autoWord = card.auto ? `, ${i18n.t('board.signal.auto')}` : '';
    el.setAttribute('aria-label', `${card.title}${sigWord}${autoWord}`);
    this._place(el, card);
    this._bind(el, card, 'card');
    return el;
  }

  /** Una schedina: un componente dell'app di una scheda-app, da leggere.
   *
   *  Carta larga due polaroid, alta la sua taglia (S/M/L/XL): in testa il nome del
   *  componente e un dato a destra (quello dell'app, o il suo stato), sotto i
   *  blocchi di `home-board-blocks.js`. Un filo suo la lega all'icona dell'app
   *  (`drawThreads`). Il tocco apre l'app su quella pagina; si trascina come un
   *  post-it; non si toglie: la toglie chi toglie l'icona, cioe' l'app. */
  _component(comp, card) {
    const slip = comp.slip || {};
    const item = comp;
    item.card = card.id;
    const el = document.createElement('div');
    el.className = `home-board-item home-board-slip home-board-component is-${slip.size || 'S'} is-${slip.state || 'ok'}`;
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    el.style.setProperty('--tilt', `${this._tilt(`${card.id}:${comp.id}`) / 3}deg`);
    const head = document.createElement('div');
    head.className = 'home-board-slip-head';
    const name = document.createElement('span');
    name.className = 'home-board-slip-name';
    name.textContent = comp.title || card.title;
    const meta = document.createElement('span');
    meta.className = 'home-board-slip-meta';
    meta.textContent = metaText(slip);
    head.append(name, meta);
    const body = document.createElement('div');
    body.className = 'home-board-slip-body';
    const ctx = { media: (file) => this._media(card, file) };
    for (const b of slip.blocks || []) body.appendChild(renderBlock(b, ctx));
    el.append(head, body);
    const metaWord = meta.textContent ? `, ${meta.textContent}` : '';
    el.setAttribute('aria-label', i18n.t('board.component.label', {
      app: card.title, name: comp.title || card.title }) + metaWord);
    el.dataset.card = card.id;
    el.dataset.component = comp.id;
    this._place(el, { ...item, id: `${card.id}:${comp.id}` });
    this._bind(el, item, 'component');
    return el;
  }

  /** Un'immagine del blocco Foto: un `blob:` che si rilascia al prossimo disegno. */
  async _media(card, name) {
    const url = await api.getAppMediaUrl(card.app?.slug, name, { notebook: this.notebook || '' });
    (this._mediaUrls ||= []).push(url);
    return url;
  }

  /** Il post-it delle attese di una scheda: le prime `postitRows` (tre),
   *  dalla piu' vicina, data e testo; le altre come «+N». Il soggetto non si
   *  scrive: lo dice il filo verso la sua polaroid (`drawThreads`). Si tocca
   *  tutto intero e apre il cassetto, dove c'e' il calendario completo. */
  _postit(postit, data) {
    /* `card` vuoto: il post-it libero di tutto il quaderno, senza scheda né filo. */
    const card = postit.card ? data.cards.find((c) => c.id === postit.card) : null;
    const notes = data.notes.filter((n) => n.card === postit.card);
    if ((postit.card && !card) || !notes.length) return null;
    const shown = notes.slice(0, data.postitRows || 3);
    /* L'oggetto della vista stesso: trascinato, il posto nuovo e' subito quello
       che `_fitExtent` misura. L'id e' quello della scheda, come vuole `board.move`. */
    const item = postit;
    item.id = postit.card;
    const el = document.createElement('div');
    el.className = 'home-board-item home-board-postit';
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    el.style.setProperty('--tilt', `${this._tilt(postit.card) + 3}deg`);
    const today = localDay();
    const words = [];
    for (const note of shown) {
      const late = note.when?.kind !== 'condition' && note.when?.precision !== 'month'
        && String(note.when?.date || '') < today;
      const row = document.createElement('span');
      /* In pausa: la riga resta (l'utente l'ha fermata, non tolta), smorzata e detta. */
      row.className = `home-board-postit-row${late && !note.paused ? ' is-late' : ''}${note.paused ? ' is-paused' : ''}`;
      const when = document.createElement('span');
      when.className = 'home-board-postit-when';
      when.textContent = note.paused ? `${whenLabel(note.when)} · ${i18n.t('board.cron.paused')}` : whenLabel(note.when);
      const text = document.createElement('span');
      text.className = 'home-board-postit-text';
      text.textContent = note.text;
      row.append(when, text);
      el.appendChild(row);
      words.push(`${when.textContent}: ${note.text}`);
    }
    const rest = notes.length - shown.length;
    if (rest > 0) {
      const more = document.createElement('span');
      more.className = 'home-board-postit-more';
      more.textContent = i18n.t('board.postit.more', { count: rest });
      el.appendChild(more);
      words.push(more.textContent);
    }
    el.setAttribute('aria-label', `${card ? card.title : i18n.t('board.auto.notebook')} — ${words.join('; ')}`);
    if (card) el.dataset.card = postit.card;
    else el.classList.add('is-notebook');
    this._place(el, item);
    this._bind(el, item, 'postit');
    return el;
  }

  /** L'etichetta menta dei cron di un ambito: una riga per cron (il ritmo in
   *  grande, il suo nome, l'ultimo giro), le prime `autoRows`, e «+N». Con la
   *  scheda ha il suo filo; quella di tutto il quaderno sta libera. Il tocco apre
   *  il cassetto della scheda, o il foglio dei cron di tutto il quaderno. */
  _autoLabel(label, data) {
    const card = label.card ? data.cards.find((c) => c.id === label.card) : null;
    if ((label.card && !card) || !label.rows?.length) return null;
    const item = label;
    item.id = label.card || '';
    const el = document.createElement('div');
    el.className = `home-board-item home-board-autolabel${label.card ? '' : ' is-notebook'}`;
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    el.style.setProperty('--tilt', `${this._tilt(`auto-${item.id}`) - 1}deg`);
    const icon = document.createElement('span');
    icon.className = 'home-board-autolabel-icon';
    icon.innerHTML = '<i class="ti ti-repeat" aria-hidden="true"></i>';
    const list = document.createElement('div');
    list.className = 'home-board-autolabel-rows';
    const shown = label.rows.slice(0, data.autoRows || 3);
    const words = [];
    for (const job of shown) {
      const row = document.createElement('div');
      row.className = 'home-board-autolabel-row';
      row.classList.toggle('is-paused', Boolean(job.paused));
      row.classList.toggle('is-trouble', !job.paused && job.couldNotCheck > 0);
      row.classList.toggle('is-alert', !job.paused && job.lastStatus === 'error');
      const rhythm = document.createElement('span');
      rhythm.className = 'home-board-autolabel-rhythm';
      rhythm.textContent = rhythmLabel(job);
      const what = document.createElement('span');
      what.className = 'home-board-autolabel-what';
      what.textContent = job.name;
      row.append(rhythm, what);
      const last = autoLastLine(job);
      if (last) {
        const line = document.createElement('span');
        line.className = 'home-board-autolabel-last';
        line.textContent = last;
        row.appendChild(line);
      }
      list.appendChild(row);
      words.push([rhythm.textContent, job.name, last].filter(Boolean).join(', '));
    }
    const rest = label.rows.length - shown.length;
    if (rest > 0) {
      const more = document.createElement('span');
      more.className = 'home-board-autolabel-more';
      more.textContent = i18n.t('board.auto.more', { count: rest });
      list.appendChild(more);
      words.push(more.textContent);
    }
    el.append(icon, list);
    const owner = card ? card.title : i18n.t('board.auto.notebook');
    el.setAttribute('aria-label', `${owner} — ${words.join('; ')}`);
    if (label.card) el.dataset.card = label.card;
    this._place(el, item);
    this._bind(el, item, 'auto');
    return el;
  }

  /** Il post-it lilla delle note di una scheda: le ultime `noteRows` (due),
   *  data e testo, e «+N note». Una nota sola e' un foglio; di piu', sotto ne
   *  spunta un secondo. Il tocco apre le note della scheda nel foglio, qui. */
  _notePostit(np, data) {
    const card = data.cards.find((c) => c.id === np.card);
    if (!card || !np.rows?.length) return null;
    const item = np;
    item.id = np.card;
    const el = document.createElement('div');
    el.className = `home-board-item home-board-postit is-notes${np.count > 1 ? ' is-many' : ''}`;
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    el.style.setProperty('--tilt', `${this._tilt(np.card) - 2}deg`);
    const words = [];
    for (const note of np.rows) {
      const row = document.createElement('span');
      row.className = 'home-board-postit-row';
      const when = document.createElement('span');
      when.className = 'home-board-postit-when';
      when.textContent = shortDate(note.created);
      const text = document.createElement('span');
      text.className = 'home-board-postit-text';
      text.textContent = note.text;
      row.append(when, text);
      el.appendChild(row);
      words.push(`${when.textContent}: ${note.text}`);
    }
    const rest = np.count - np.rows.length;
    if (rest > 0) {
      const more = document.createElement('span');
      more.className = 'home-board-postit-more';
      more.textContent = i18n.t(rest === 1 ? 'board.notesPostit.moreOne' : 'board.notesPostit.more',
        { count: rest });
      el.appendChild(more);
      words.push(more.textContent);
    }
    el.setAttribute('aria-label', i18n.t('board.notesPostit.label',
      { card: card.title, notes: words.join('; ') }));
    el.dataset.card = np.card;
    this._place(el, item);
    this._bind(el, item, 'notes');
    return el;
  }

  /** La galleria di una scheda: le ultime tre foto a ventaglio, la prima con la
   *  sua nota, e quante sono. Il tocco apre la galleria nel foglio, qui. */
  _gallery(g, data) {
    const card = data.cards.find((c) => c.id === g.card);
    if (!card || !g.photos?.length) return null;
    const item = g;
    item.id = g.card;
    const el = document.createElement('div');
    /* Grande quanto le polaroid che porta: v. `.home-board-gallery` nel CSS. */
    el.className = `home-board-item home-board-gallery is-n${Math.min(3, g.photos.length)}`;
    el.setAttribute('role', 'button');
    el.tabIndex = 0;
    el.style.setProperty('--tilt', `${this._tilt(g.card) + 1}deg`);
    /* Dal fondo: l'ultima nel DOM e' quella davanti, senza `z-index`. */
    g.photos.slice(0, 3).forEach((photo, i) => {
      const pol = document.createElement('span');
      pol.className = `home-board-gallery-photo is-${i}`;
      const img = document.createElement('img');
      img.alt = '';
      this.photoUrls.fill(img, this.notebook, photo.path);
      const cap = document.createElement('span');
      cap.className = 'home-board-gallery-cap';
      cap.textContent = i === 0 ? photo.caption : '';
      pol.append(img, cap);
      el.prepend(pol);
    });
    const count = document.createElement('span');
    count.className = 'home-board-gallery-count';
    count.textContent = String(g.count);
    el.appendChild(count);
    el.setAttribute('aria-label', i18n.t(g.count === 1 ? 'board.gallery.labelOne' : 'board.gallery.label',
      { card: card.title, count: g.count }));
    el.dataset.card = g.card;
    this._place(el, item);
    this._bind(el, item, 'photos');
    return el;
  }

  /** Le note o le foto di una scheda nel foglio, sopra la bacheca. */
  async _openAttached(kind, cardId) {
    const view = kind === 'notes' ? this.cardNotes : this.cardPhotos;
    if (!view) return;
    let data;
    try {
      data = await api.getBoardCard(this.notebook, cardId);
    } catch (err) {
      console.warn('home.board: card failed', err);
      writeFailedToast(err, 'board.failed');
      return;
    }
    view.render(data);
    view.openList();
  }

  /** Una scrittura dal foglio aperto sulla bacheca: poi la scheda si rilegge
   *  (il foglio si ridisegna dai dati nuovi) e il muro si ridisegna. */
  async _writeAttached(method, params) {
    try {
      await rpc.board(method, this.notebook, params);
    } catch (err) {
      console.warn(`home.board: ${method} failed`, err);
      writeFailedToast(err, 'board.section.failed');
      return false;
    }
    try {
      const data = await api.getBoardCard(this.notebook, params.card);
      this.cardNotes?.render(data);
      this.cardPhotos?.render(data);
    } catch (err) {
      console.warn('home.board: card failed', err);
    }
    await this.load(this.notebook);
    return true;
  }

  /* Un'inclinazione piccola e stabile per oggetto: la bacheca deve sembrare
     appuntata a mano, non stampata — ma sempre allo stesso modo. */
  _tilt(id) {
    let h = 7;
    for (const ch of String(id)) h = (h * 17 + ch.codePointAt(0)) % 997;
    return (h % 7) - 3;
  }

  _drawList() {
    this.canvas.hidden = true;
    this.listEl.hidden = false;
    for (const card of this.data.cards) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'home-board-list-row';
      row.setAttribute('role', 'listitem');
      const name = document.createElement('span');
      name.className = 'home-board-list-name';
      name.textContent = card.title;
      row.appendChild(name);
      const next = this.data.notes.find((n) => n.card === card.id);
      if (next) {
        const when = document.createElement('span');
        when.className = 'home-board-list-next';
        when.textContent = `${next.text} · ${whenLabel(next.when)}`;
        row.appendChild(when);
      }
      /* Quante note e quante foto, a parole: le immagini nell'elenco no. */
      const counts = [];
      const nNotes = this.data.notePostits?.find((p) => p.card === card.id)?.count || 0;
      const nPhotos = this.data.galleries?.find((g) => g.card === card.id)?.count || 0;
      const nAuto = this.data.autoLabels?.find((l) => l.card === card.id)?.rows?.length || 0;
      if (nNotes) counts.push(i18n.t(nNotes === 1 ? 'board.list.notesOne' : 'board.list.notes', { count: nNotes }));
      if (nPhotos) counts.push(i18n.t(nPhotos === 1 ? 'board.list.photosOne' : 'board.list.photos', { count: nPhotos }));
      if (nAuto) counts.push(i18n.t(nAuto === 1 ? 'board.list.autoOne' : 'board.list.auto', { count: nAuto }));
      if (counts.length) {
        const kept = document.createElement('span');
        kept.className = 'home-board-list-kept';
        kept.textContent = counts.join(' · ');
        row.appendChild(kept);
      }
      if (card.signal) {
        const sig = document.createElement('span');
        sig.className = `home-board-list-sig is-${card.signal}`;
        sig.textContent = i18n.t(`board.signal.${card.signal}`);
        row.appendChild(sig);
      }
      row.addEventListener('click', () => this.openCard(card));
      this.listEl.appendChild(row);
    }
    this._drawListNotebook();
  }

  /** La riga di tutto il quaderno nell'elenco: il suo promemoria più vicino e
   *  quanti cron ha. Il tocco apre i promemoria, o i cron se ha solo quelli. */
  _drawListNotebook() {
    const rems = this.data.notes.filter((n) => !n.card);
    const nAuto = this.data.autoLabels?.find((l) => !l.card)?.rows?.length || 0;
    if (!rems.length && !nAuto) return;
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'home-board-list-row home-board-list-notebook';
    row.setAttribute('role', 'listitem');
    const name = document.createElement('span');
    name.className = 'home-board-list-name';
    name.textContent = i18n.t('board.auto.notebook');
    row.appendChild(name);
    if (rems.length) {
      const when = document.createElement('span');
      when.className = 'home-board-list-next';
      when.textContent = `${rems[0].text} · ${whenLabel(rems[0].when)}`;
      row.appendChild(when);
    }
    if (nAuto) {
      const kept = document.createElement('span');
      kept.className = 'home-board-list-kept';
      kept.textContent = i18n.t(nAuto === 1 ? 'board.list.autoOne' : 'board.list.auto', { count: nAuto });
      row.appendChild(kept);
    }
    row.addEventListener('click', () => this.openNotebookObject(rems.length ? 'postit' : 'auto'));
    this.listEl.appendChild(row);
  }

  /* ── Il gesto: tocca, trascina, tieni premuto ── */

  _bind(el, item, kind) {
    /* Il ⋯ della scheda: la sua barra (Rinomina, Togli), come la pressione
       lunga, per chi non sa che si puo' tenere premuto (10/10/2026). Il suo
       tocco non e' un tocco della scheda: niente trascinamento, niente
       cassetto. */
    if (kind === 'card') {
      const more = document.createElement('span');
      more.className = 'home-more home-board-more';
      more.setAttribute('aria-hidden', 'true');
      more.innerHTML = '<i class="ti ti-dots" aria-hidden="true"></i>';
      more.addEventListener('pointerdown', (e) => e.stopPropagation());
      more.addEventListener('click', (e) => {
        e.stopPropagation();
        e.preventDefault();
        this.setFocus(this.focus === item.id ? null : item.id, { quiet: true });
      });
      el.appendChild(more);
    }
    let start = null;
    let moved = false;
    let longFired = false;
    let timer = null;
    const open = () => {
      const card = this.data?.cards.find((c) => c.id === item.id);
      /* Il post-it e l'etichetta aprono sempre il cassetto della loro scheda,
         anche di un'app; quelli di tutto il quaderno, il loro foglio qui. */
      if (kind === 'postit' || kind === 'auto') {
        if (!item.id) {
          this.openNotebookObject(kind);
          return;
        }
        this.onOpenCard?.(item.id, card?.title || '');
        return;
      }
      /* Il lilla e la galleria aprono il loro foglio qui, sulla bacheca. */
      if (kind === 'notes' || kind === 'photos') {
        this._openAttached(kind, item.id);
        return;
      }
      /* Una schedina apre la sua app, sulla pagina che mostra. */
      if (kind === 'component') {
        const owner = this.data?.cards.find((c) => c.id === item.card);
        if (owner) this.openCard(owner, { page: item.opens || '' });
        return;
      }
      /* La polaroid di un'app apre l'app. */
      if (card) this.openCard(card);
      else this.onOpenCard?.(item.id, '');
    };
    /* La scheda torna dov'era e smette di seguire il dito: arriva una pinza,
       il gesto si interrompe, o la bacheca si ridisegna sotto il dito. */
    const drop = () => {
      clearTimeout(timer);
      if (moved) {
        el.classList.remove('is-dragging');
        el.style.left = `${item.pos.x}cqw`;
        el.style.top = `${item.pos.y}cqh`;
      }
      el._suppress = true;
      start = null;
      moved = false;
      this._itemDrag = null;
    };
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== undefined && e.button !== 0) return;
      /* Un secondo dito mentre un altro e' gia' giu': e' una pinza, non un
         trascinamento (la prende d3-zoom, v. `_bindZoom`). */
      if (e.isPrimary === false || this._itemDrag) return;
      const box = this.canvas.getBoundingClientRect();
      start = {
        px: e.clientX, py: e.clientY, x: item.pos.x, y: item.pos.y, w: box.width, h: box.height,
        vx: this.view.x, vy: this.view.y, box,
      };
      moved = false;
      longFired = false;
      this._itemDrag = { cancel: drop };
      capture(el, e.pointerId);
      if (kind === 'card') {
        timer = setTimeout(() => {
          longFired = true;
          this.setFocus(this.focus === item.id ? null : item.id, { quiet: true });
        }, LONG_PRESS_MS);
      }
    });
    el.addEventListener('pointermove', (e) => {
      if (!start || longFired || this.locked) return;
      const dx = e.clientX - start.px;
      const dy = e.clientY - start.py;
      if (!moved && Math.hypot(dx, dy) < DRAG_THRESHOLD_PX) return;
      clearTimeout(timer);
      if (!moved) {
        moved = true;
        el.classList.add('is-dragging');
        /* In cima a tutto mentre la porti, fili compresi: l'ultimo nel DOM.
           Spostarla nel DOM le toglie il puntatore, e senza il dito andrebbe
           al muro: lo si riprende subito. */
        this.wall.appendChild(el);
        capture(el, e.pointerId);
        if (this.focus) this.setFocus(null);
      }
      /* Vicino al bordo della finestra il muro scorre da se', e la scheda va
         con lui: cosi' la porti su un altro schermo senza lasciarla. */
      const b = start.box;
      const edge = EDGE_SCROLL_PX;
      const step = (lo, hi, at) => (at > hi - edge ? -EDGE_SCROLL_STEP
        : at < lo + edge ? EDGE_SCROLL_STEP : 0);
      const ex = step(b.left, b.right, e.clientX);
      const ey = step(b.top, b.bottom, e.clientY);
      if (ex || ey) this._zoom.translateBy(this._sel, ex / this.view.k, ey / this.view.k);
      /* Il dito si muove in pixel dello schermo; la scheda in percento dello
         schermo *del muro*, che puo' essere ingrandito. */
      const k = this.view.k;
      const sdx = (dx - (this.view.x - start.vx)) / k;
      const sdy = (dy - (this.view.y - start.vy)) / k;
      const w = (el.offsetWidth / start.w) * 100;
      const h = (el.offsetHeight / start.h) * 100;
      const x = Math.max(-WALL_MAX, Math.min(WALL_MAX - w, start.x + (sdx / start.w) * 100));
      const y = Math.max(-WALL_MAX, Math.min(WALL_MAX - h, start.y + (sdy / start.h) * 100));
      el.style.left = `${x}cqw`;
      el.style.top = `${y}cqh`;
      el._next = { x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100 };
      this.drawThreads();
    });
    const end = () => {
      if (!start) return;
      clearTimeout(timer);
      if (moved && el._next) {
        el.classList.remove('is-dragging');
        /* Posata, torna nel suo strato (portandola era l'ultima nel DOM): una
           schedina sopra il suo tratteggio, ogni altra cosa sotto. */
        this.wall.insertBefore(el, kind === 'component' ? this.threads : this.componentThreads);
        item.pos = { ...el._next, by: 'user' };
        el.querySelector('.home-board-pin')?.classList.replace('is-jenny', 'is-user');
        this._fitExtent();
        this.drawThreads();
        const where = kind === 'component'
          ? { kind, id: item.card, component: item.id }
          : { kind, id: item.id };
        rpc.board('move', this.notebook, { ...where, x: item.pos.x, y: item.pos.y })
          .catch((err) => {
            console.warn('home.board: move failed', err);
            writeFailedToast(err, 'board.moveFailed');
            this.load(this.notebook);
          });
      }
      el._suppress = moved || longFired;
      start = null;
      this._itemDrag = null;
    };
    el.addEventListener('pointerup', end);
    el.addEventListener('pointercancel', () => {
      if (start) drop();
    });
    el.addEventListener('click', (e) => {
      if (el._suppress) {
        el._suppress = false;
        return;
      }
      open();
    });
    el.addEventListener('keydown', (e) => {
      if (e.target !== el) return;
      /* ⇧⏎: la barra della scheda, come ⇧⏎ su un quaderno o su un'app.
         Prima a tastiera Rinomina e Togli non si raggiungevano. */
      if (kind === 'card' && e.key === 'Enter' && e.shiftKey) {
        e.preventDefault();
        this.setFocus(this.focus === item.id ? null : item.id, { quiet: true });
        return;
      }
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        open();
      }
    });
  }

  /** Chiude o riapre la bacheca alla modifica, con la riga che lo dice. */
  setLocked(locked) {
    this.locked = Boolean(locked);
    this.el?.classList.toggle('is-plan-locked', this.locked);
    if (this.lockEl) lockLine(this.lockEl, this.locked);
    if (this.locked) this.closeCardBar();
  }

  /* Il gesto che cambierebbe la bacheca, a quaderno chiuso: non parte, e la
     riga in cima lo dice gia'. Vero se e' stato fermato. */
  _refuseLocked() {
    if (!this.locked) return false;
    showToast(i18n.t('home.plan.lock'), 'info');
    return true;
  }

  /** Accende i fili di una scheda (o li spegne tutti, con `null`).
   *
   *  Con la barra della scheda (`quiet`, dalla pressione lunga) l'avviso «non
   *  ha fili» non serve: la barra che sale e' gia' la risposta al gesto. */
  setFocus(id, { quiet = false } = {}) {
    this.focus = id;
    const lit = this.drawThreads();
    if (id && !lit && !quiet) showToast(i18n.t('board.noThreads'), 'info');
    this._drawCardBar();
  }

  /* ── La barra della scheda: quel che si fa a una scheda intera ── */

  /** La barra in basso sulla tela, per la scheda coi fili accesi. Sta sulla
   *  tela e non sul muro, come la busta: non si sposta col muro e non si
   *  ingrandisce, e non copre i fili, che stanno sopra. */
  _drawCardBar() {
    const card = this.focus && this.data?.cards.find((c) => c.id === this.focus);
    if (!card || this.locked) {
      if (this._cardBar) this._cardBar.hidden = true;
      return;
    }
    if (!this._cardBar) {
      this._cardBar = document.createElement('div');
      this._cardBar.className = 'home-board-cardbar';
      this._cardBar.setAttribute('role', 'toolbar');
    }
    const bar = this._cardBar;
    bar.innerHTML = '';
    bar.setAttribute('aria-label', i18n.t('board.card.actions', { title: card.title }));
    const act = (icon, key, fn) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'home-board-cardbar-btn';
      const i = document.createElement('i');
      i.className = `ti ti-${icon}`;
      i.setAttribute('aria-hidden', 'true');
      const label = document.createElement('span');
      label.textContent = i18n.t(key);
      b.append(i, label);
      b.addEventListener('click', (e) => {
        e.stopPropagation();
        fn();
      });
      return b;
    };
    bar.append(act('pencil', 'board.card.rename', () => this.openRename(card.id, card.title)));
    bar.append(act('square-x', 'board.card.remove', () => this.removeCard(card.id, card.title)));
    const close = act('x', 'board.card.close', () => this.setFocus(null));
    close.classList.add('is-close');
    close.setAttribute('aria-label', i18n.t('common.close'));
    close.querySelector('span').remove();
    bar.appendChild(close);
    if (bar.parentNode !== this.canvas) this.canvas.appendChild(bar);
    bar.hidden = false;
  }

  /** Il tocco su una polaroid. Una scheda che **e'** un'app apre il suo
   *  schermo — la home, o *page* se lo tocca una sua schedina. Un'app senza
   *  schermo, o che non c'e' piu' (nel cestino, rotta), apre il cassetto, che
   *  dice il resto. */
  openCard(card, { page = '' } = {}) {
    const app = card.app;
    if (app && this.onOpenApp && app.state === 'live' && app.hasScreen) {
      this.onOpenApp(app.slug, { page });
      return;
    }
    this.onOpenCard?.(card.id, card.title || '');
  }

  /** I dati di un'app sono cambiati (una scrittura dallo schermo o in chat, un
   *  lettore che ricalcola), o la sua finestra si e' chiusa: se l'app e' una
   *  polaroid di questa bacheca, la bacheca si rilegge e il valore si
   *  aggiorna. Un colpo solo per una raffica; mai sotto il dito. */
  refreshApp(slug) {
    if (!this.notebook || !this.data?.cards.some((c) => c.app?.slug === slug)) return;
    this._reloadSoon();
  }

  /** La bacheca di *notebook* e' cambiata fuori da qui (l'editore lanciato
   *  dalla chat, un'app posata, una passata di Dream): se e' quella
   *  aperta, si rilegge. */
  refreshNotebook(notebook) {
    if (!this.notebook || notebook !== this.notebook || !this.data) return;
    this._reloadSoon({ frameShape: true });
  }

  /** Un colpo solo per una raffica; mai sotto il dito. Con *frameShape*, se la
   *  forma e' cambiata fuori da qui — schede nate o spostate dall'editore, un
   *  oggetto nuovo sul muro — la bacheca si inquadra: sul telefono il 09/10/2026
   *  due schede su tre erano fuori dallo schermo, e il 21/10 l'etichetta di un
   *  cron di tutto il quaderno e' nata sopra il bordo della vista. Un cassetto
   *  riscritto, una riga in piu' su un post-it o un oggetto tolto non spostano
   *  la vista. */
  _reloadSoon({ frameShape = false } = {}) {
    clearTimeout(this._refreshTimer);
    this._refreshTimer = setTimeout(async () => {
      if (this._itemDrag) return;
      const before = this._shape();
      await this.load(this.notebook);
      if (frameShape && this._grew(before, this._shape())) this.zoomToFit();
    }, 250);
  }

  /** La firma di cio' che si vede del muro: le schede e dove stanno, e quali
   *  oggetti ci sono (post-it, etichette, note, gallerie, anche quelli liberi
   *  di tutto il quaderno, che hanno ``card: ''``). */
  _shape() {
    const d = this.data || {};
    const items = [
      ...(d.postits || []).map((p) => `postit:${p.card}`),
      ...(d.autoLabels || []).map((l) => `auto:${l.card}`),
      ...(d.notePostits || []).map((p) => `notes:${p.card}`),
      ...(d.galleries || []).map((g) => `gallery:${g.card}`),
      ...(d.cards || []).flatMap((c) => (c.components || []).map((k) => `component:${c.id}:${k.id}`)),
    ];
    return {
      cards: JSON.stringify((d.cards || []).map((c) => [c.id, c.pos?.x, c.pos?.y])),
      items: new Set(items),
    };
  }

  /** Va inquadrata? Se le schede sono cambiate o e' comparso un oggetto nuovo. */
  _grew(before, after) {
    return before.cards !== after.cards || [...after.items].some((k) => !before.items.has(k));
  }

  /** Indietro: chiude la barra (e spegne i fili). Vero se c'era da chiudere. */
  closeCardBar() {
    if (!this.focus) return false;
    this.setFocus(null);
    return true;
  }

  /** Il foglio «Nuova scheda»: un nome, e la scheda nasce in *at* (un punto del
   *  muro) o al centro di quel che guardi. */
  openNewCard(at = null) {
    if (!this.notebook || !this.data || this._refuseLocked()) return;
    const near = at || this.viewCenter();
    this._nameSheet({
      title: i18n.t('board.card.newTitle'),
      value: '',
      submit: i18n.t('board.card.create'),
      withApp: true,
      send: async (title, app) => {
        const out = await rpc.board('card.add', this.notebook,
          app ? { title, near, app } : { title, near });
        await this.load(this.notebook);
        const id = out?.card?.id;
        if (id) {
          this.wall.querySelector(`.home-board-card[data-id="${CSS.escape(id)}"]`)
            ?.classList.add('is-appearing');
          this.reveal(id);
        }
      },
    });
  }

  /** Il foglio «Rinomina». *after* si chiama a nome cambiato (il cassetto si
   *  ricarica). */
  openRename(cardId, current, after = null) {
    if (!this.notebook || this._refuseLocked()) return;
    this._nameSheet({
      title: i18n.t('board.card.renameTitle'),
      value: current || '',
      submit: i18n.t('common.save'),
      send: async (title) => {
        await rpc.board('card.rename', this.notebook, { id: cardId, title });
        await this.load(this.notebook);
        if (this.focus === cardId) this.setFocus(cardId, { quiet: true });
        await after?.();
      },
    });
  }

  _nameSheet({ title, value, submit, send, withApp = false }) {
    const body = document.createElement('div');
    body.className = 'home-board-form';
    /* «Cosa ci metti?»: niente per ora, o un'app che hai gia' — allora la
       scheda *e'* l'app, e il suo valore va al posto della foto. Le app si
       leggono quando il foglio si apre; senza, la domanda non c'e'. */
    let picked = null;
    let paramInputs = {};
    const appBox = document.createElement('div');
    appBox.className = 'home-board-form';
    if (withApp) {
      api.getJennyApps().then((out) => {
        const apps = (out?.apps || []).filter((a) => !a.broken && a.section);
        if (!apps.length) return;
        const label = document.createElement('label');
        label.className = 'home-board-form-label';
        label.textContent = i18n.t('board.card.what');
        const select = document.createElement('select');
        select.className = 'home-board-input';
        const none = document.createElement('option');
        none.value = '';
        none.textContent = i18n.t('board.card.whatNothing');
        select.appendChild(none);
        for (const a of apps) {
          const o = document.createElement('option');
          o.value = a.slug;
          o.textContent = a.name || a.slug;
          select.appendChild(o);
        }
        label.appendChild(select);
        const params = document.createElement('div');
        params.className = 'home-board-form';
        select.addEventListener('change', () => {
          picked = apps.find((a) => a.slug === select.value) || null;
          params.innerHTML = '';
          paramInputs = {};
          for (const name of Object.keys(picked?.section?.params || {})) {
            const pl = document.createElement('label');
            pl.className = 'home-board-form-label';
            pl.textContent = i18n.t('apps.placeParam', { name });
            const pi = document.createElement('input');
            pi.type = 'text';
            pi.className = 'home-board-input';
            pl.appendChild(pi);
            params.appendChild(pl);
            paramInputs[name] = pi;
          }
          input.placeholder = picked ? (picked.name || picked.slug)
            : i18n.t('board.card.namePlaceholder');
          sync();
        });
        appBox.append(label, params);
      }).catch((err) => console.warn('home.board: apps for a card failed', err));
    }
    const label = document.createElement('label');
    label.className = 'home-board-form-label';
    label.textContent = i18n.t('board.card.name');
    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'home-board-input';
    input.maxLength = 60;
    input.value = value;
    input.placeholder = i18n.t('board.card.namePlaceholder');
    input.autocapitalize = 'sentences';
    label.appendChild(input);
    const actions = document.createElement('div');
    actions.className = 'home-board-actions';
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'home-board-btn';
    cancel.textContent = i18n.t('common.cancel');
    cancel.addEventListener('click', () => this.sheet.close());
    const ok = document.createElement('button');
    ok.type = 'button';
    ok.className = 'home-board-btn is-primary';
    ok.textContent = submit;
    const sync = () => { ok.disabled = !input.value.trim() && !picked; };
    const go = async () => {
      const name = input.value.trim() || (picked ? picked.name || picked.slug : '');
      if (!name || ok.disabled) return;
      ok.disabled = true;
      const app = picked ? {
        slug: picked.slug,
        params: Object.fromEntries(Object.entries(paramInputs)
          .map(([k, el]) => [k, el.value.trim()]).filter(([, v]) => v)),
      } : null;
      try {
        await send(name, app);
        this.sheet.close();
      } catch (err) {
        console.warn('home.board: card failed', err);
        writeFailedToast(err, err?.code === 'conflict' ? 'board.card.full' : 'board.card.failed');
        ok.disabled = false;
      }
    };
    ok.addEventListener('click', go);
    input.addEventListener('input', sync);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        go();
      }
    });
    sync();
    actions.append(cancel, ok);
    body.append(label, appBox, actions);
    this.sheet.open(title, body);
    focusWhenSettled(input, this.sheet.dialog);
  }

  /** «Togli dalla bacheca»: subito, con un Annulla di qualche secondo al posto
   *  di una domanda. L'Annulla rimette la scheda dov'era, coi suoi fili. */
  async removeCard(cardId, title) {
    const notebook = this.notebook;
    if (!notebook || this._refuseLocked()) return;
    /* L'app che conduce il quaderno: con lei si ferma il percorso, e lo si chiede
       prima. Le altre schede se ne vanno con l'Annulla. */
    const card = this.data?.cards.find((c) => c.id === cardId);
    if (card?.app?.conducts
      && !(await confirmDialog(i18n.t('board.card.removeConducting', { title })))) return;
    try {
      await rpc.board('card.remove', notebook, { id: cardId });
    } catch (err) {
      console.warn('home.board: remove failed', err);
      writeFailedToast(err, 'board.card.failed');
      return;
    }
    if (this.focus === cardId) this.focus = null;
    await this.load(notebook);
    showUndo(i18n.t('board.card.removed', { title }), async () => {
      try {
        await rpc.board('card.restore', notebook, { id: cardId });
      } catch (err) {
        console.warn('home.board: restore failed', err);
        showToast(i18n.t(err?.code === 'conflict' ? 'board.card.full' : 'apps.restoreFailed'),
          'error');
        return;
      }
      if (this.notebook === notebook) {
        await this.load(notebook);
        this.wall.querySelector(`.home-board-card[data-id="${CSS.escape(cardId)}"]`)
          ?.classList.add('is-appearing');
        this.reveal(cardId);
      }
    }, { label: i18n.t('apps.undo') });
  }

  /** I fili: sempre visibili, sottili e senza scritte; quelli della scheda
   *  tenuta premuta si accendono, con l'etichetta, e il resto si attenua.
   *  Vero se ne ha acceso almeno uno. */
  drawThreads() {
    const svg = this.threads;
    if (!svg || !this.canvas || !this.data || this.listView) return false;
    svg.innerHTML = '';
    this.componentThreads.innerHTML = '';
    this.wall.querySelectorAll('.home-board-thread-label').forEach((l) => l.remove());
    this.wall.querySelectorAll('.home-board-item').forEach((i) => i.classList.remove('is-lifted', 'is-linked'));
    /* Le coordinate dei fili sono quelle del muro (origine e ingrandimento
       tolti), cosi' si spostano e si ingrandiscono con le schede. */
    const box = this.wall.getBoundingClientRect();
    if (!this.canvas.getBoundingClientRect().width) return false;
    const zoom = this.view.k;
    const elOf = (id) => this.wall.querySelector(`.home-board-card[data-id="${CSS.escape(id)}"]`);
    const self = this.focus ? elOf(this.focus) : null;
    if (this.focus && !self) this.focus = null;
    this.canvas.classList.toggle('is-focus', Boolean(this.focus));
    self?.classList.add('is-lifted');
    /* La scheda sollevata sopra le altre e sotto i fili (e le schedine delle app). */
    if (self && self.nextElementSibling !== this.componentThreads) {
      this.wall.insertBefore(self, this.componentThreads);
    }
    let lit = false;
    for (const conn of this.data.connections) {
      const ea = elOf(conn.a);
      const eb = elOf(conn.b);
      if (!ea || !eb) continue;
      const on = Boolean(this.focus) && (conn.a === this.focus || conn.b === this.focus);
      const a = pinCenter(ea, box, zoom);
      const b = pinCenter(eb, box, zoom);
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      line.setAttribute('x1', a.x);
      line.setAttribute('y1', a.y);
      line.setAttribute('x2', b.x);
      line.setAttribute('y2', b.y);
      line.setAttribute('class', !this.focus ? 'is-rest' : on ? 'is-on' : 'is-off');
      svg.appendChild(line);
      if (!on) continue;
      lit = true;
      (conn.a === this.focus ? eb : ea).classList.add('is-linked');
      if (!conn.label) continue;
      const from = conn.a === this.focus ? a : b;
      const to = conn.a === this.focus ? b : a;
      const label = document.createElement('span');
      label.className = 'home-board-thread-label';
      label.textContent = conn.label;
      label.style.left = `${from.x + (to.x - from.x) * LABEL_AT}px`;
      label.style.top = `${from.y + (to.y - from.y) * LABEL_AT}px`;
      this.wall.appendChild(label);
    }
    /* Il filo di ogni post-it (giallo e lilla), di ogni galleria e di ogni
       etichetta, dal suo chiodo a quello della sua scheda. Quelli di tutto il
       quaderno non hanno una scheda, e quindi niente filo. */
    for (const postit of this.wall.querySelectorAll(
      '.home-board-postit, .home-board-gallery, .home-board-autolabel, .home-board-component')) {
      const card = elOf(postit.dataset.card);
      if (!card) continue;
      const on = this.focus === postit.dataset.card;
      const a = pinCenter(postit, box, zoom);
      const b = pinCenter(card, box, zoom);
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      line.setAttribute('x1', a.x);
      line.setAttribute('y1', a.y);
      line.setAttribute('x2', b.x);
      line.setAttribute('y2', b.y);
      const tone = postit.classList.contains('home-board-autolabel') ? 'is-auto'
        : postit.classList.contains('home-board-component') ? 'is-component' : 'is-postit';
      line.setAttribute('class', `${tone} ${!this.focus ? 'is-rest' : on ? 'is-on' : 'is-off'}`);
      (tone === 'is-component' ? this.componentThreads : svg).appendChild(line);
      if (!on) continue;
      lit = true;
      postit.classList.add('is-linked');
    }
    return lit;
  }

  /* ── Gli oggetti di tutto il quaderno ── */

  /** Il «+» in testa alla bacheca: una scheda, un promemoria di tutto il quaderno,
   *  o un'automazione — questa la chiede a Jenny, che decide dove appenderla. */
  openAddMenu(at = null) {
    if (this._refuseLocked()) return;
    const menu = document.createElement('div');
    menu.className = 'home-board-menu home-board-add-menu';
    const items = [
      ['card', 'ti-photo', () => this.openNewCard(at)],
      ['reminder', 'ti-clock', () => this.newNotebookReminder()],
      ['automation', 'ti-repeat', () => {
        this.sheet.close();
        this.onAskJenny?.(i18n.t('board.add.automationPrompt'));
      }],
    ];
    for (const [key, icon, run] of items) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = `home-board-menu-row is-${key}`;
      row.innerHTML = `<i class="ti ${icon}" aria-hidden="true"></i>`;
      const name = document.createElement('span');
      name.className = 'home-board-menu-name';
      name.textContent = i18n.t(`board.add.${key}`);
      row.appendChild(name);
      row.addEventListener('click', () => {
        if (key !== 'automation') this.sheet.close();
        run();
      });
      menu.appendChild(row);
    }
    this.sheet.open(i18n.t('board.add.title'), menu);
  }

  /** Il foglio di un oggetto libero: i cron di tutto il quaderno, o i suoi promemoria. */
  openNotebookObject(kind) {
    if (kind === 'auto') this._openNotebookAutomations();
    else this.openNotebookReminders();
  }

  /** Il foglio del post-it libero: i promemoria di tutto il quaderno, e «+ Promemoria». */
  openNotebookReminders() {
    const rems = (this.data?.notes || []).filter((n) => !n.card);
    const body = document.createElement('div');
    body.appendChild(agendaList(rems, {
      when: (rem) => whenLabel(rem.when),
      /* Un promemoria è un job dello scheduler, e il suo id è quello del job:
         «Fatto» e «Togli» lo tolgono. */
      onDone: (rem) => this._cronAct('reminder.done', { id: rem.id }),
      onDrop: async (rem) => {
        if (!(await confirmDialog(i18n.t('board.reminder.dropConfirm', { text: rem.text })))) return;
        await this._cronAct('reminder.drop', { id: rem.id });
      },
    }));
    const add = document.createElement('button');
    add.type = 'button';
    add.className = 'home-board-btn';
    add.textContent = i18n.t('board.agenda.add');
    add.addEventListener('click', () => this.newNotebookReminder());
    body.appendChild(add);
    this.sheet.open(i18n.t('board.agenda.title'), body);
  }

  /** Un promemoria nuovo di tutto il quaderno: il modulo nel foglio. */
  newNotebookReminder() {
    const form = reminderForm({
      onCancel: () => this.sheet.close(),
      onSave: ({ text, when }) => this._cronAct('reminder.add', { card: '', text, when }),
    });
    this.sheet.open(i18n.t('board.agenda.new'), form);
    focusWhenSettled(form.querySelector('input'), this.sheet.dialog);
  }

  _openNotebookAutomations() {
    const label = (this.data?.autoLabels || []).find((l) => !l.card);
    const body = document.createElement('div');
    body.className = 'home-board-automations';
    for (const job of label?.rows || []) {
      body.appendChild(automationRow(job, {
        stamp: shortStamp,
        onPause: (j) => this._cronAct('cron.pause', { job: j.id, paused: !j.paused }),
        onChange: (j) => {
          this.sheet.close();
          this.onAskJenny?.(i18n.t('board.cron.changeNotebookPrompt', { name: j.name }));
        },
        onRemove: async (j) => {
          if (!(await confirmDialog(i18n.t('board.cron.removeConfirm', { name: j.name })))) return;
          await this._cronAct('cron.remove', { job: j.id });
        },
      }));
    }
    this.sheet.open(i18n.t('board.auto.notebook'), body);
  }

  /** Un gesto su un cron dal foglio: lo dice al gateway, chiude e ridisegna. */
  async _cronAct(method, params) {
    try {
      await rpc.board(method, this.notebook, params);
    } catch (err) {
      console.warn(`home.board: ${method} failed`, err);
      writeFailedToast(err, 'board.section.failed');
      return;
    }
    this.sheet.close();
    await this.load(this.notebook);
  }

  /* ── La ricerca: l'unica porta verso tutto ── */

  /** *query*: si torna a una ricerca gia' fatta (da una pagina aperta fra i
   *  suoi risultati), con la frase ancora scritta. */
  async openSearch(query = '') {
    const body = document.createElement('div');
    body.className = 'home-board-search';
    const input = document.createElement('input');
    input.type = 'search';
    input.className = 'home-board-search-input';
    input.placeholder = i18n.t('board.search.placeholder');
    input.setAttribute('aria-label', i18n.t('board.search.placeholder'));
    input.autocomplete = 'off';
    input.spellcheck = false;
    const results = document.createElement('div');
    results.className = 'home-board-results';
    body.append(input, results);
    input.value = query;
    this.searchQuery = query;
    this.sheet.open(i18n.t('board.search.title'), body);
    focusWhenSettled(input, this.sheet.dialog);
    try {
      this._graph ||= await api.getGraph(this.notebook);
    } catch (err) {
      console.warn('home.board: search index failed', err);
    }
    const index = this._graph ? WikiSearchIndex.from(this._graph.search) : null;
    const draw = () => this._drawResults(results, input.value, index);
    input.addEventListener('input', () => {
      this.searchQuery = input.value;
      draw();
    });
    draw();
  }

  /** I risultati: le schede per nome, poi le pagine per titolo e testo. Ogni
   *  risultato dice dove sta — il cassetto, o «fuori bacheca». */
  searchResults(query, index) {
    const q = foldText(query || '').trim();
    if (!q) return [];
    const data = this.data || { cards: [], pageOwners: {} };
    const owners = data.pageOwners || {};
    const titleOf = Object.fromEntries((data.cards || []).map((c) => [c.id, c.title]));
    const out = (data.cards || [])
      .filter((c) => foldText(c.title).includes(q))
      .map((c) => ({ kind: 'card', card: c.id, title: c.title }));
    const nodes = this._graph?.nodes || [];
    const hit = index ? index.query(query) : null;
    nodes.forEach((node, i) => {
      if (node.path === 'index.md') return;
      if (hit ? !hit.mask[i] : !foldText(node.title || node.label || '').includes(q)) return;
      const card = owners[node.path] || null;
      out.push({
        kind: card ? 'page' : 'offboard',
        path: node.path,
        title: node.title || node.label,
        card,
        cardTitle: card ? titleOf[card] : '',
      });
    });
    return out.slice(0, 40);
  }

  _drawResults(el, query, index) {
    el.innerHTML = '';
    const results = this.searchResults(query, index);
    if (!results.length) {
      if (query.trim()) {
        const none = document.createElement('p');
        none.className = 'home-board-muted';
        none.textContent = i18n.t('board.search.none');
        el.appendChild(none);
      }
      return;
    }
    for (const r of results) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'home-board-result';
      const name = document.createElement('span');
      name.textContent = r.title;
      const badge = document.createElement('span');
      badge.className = `home-board-result-badge${r.kind === 'offboard' ? '' : ' is-in'}`;
      badge.textContent = r.kind === 'card' ? i18n.t('board.search.card')
        : r.kind === 'page' ? r.cardTitle : i18n.t('board.offboard');
      row.append(name, badge);
      row.addEventListener('click', () => {
        this.sheet.close();
        if (r.kind === 'card') {
          const card = this.data?.cards.find((c) => c.id === r.card);
          if (card) this.openCard(card);
          else this.onOpenCard?.(r.card, r.title);
        }
        /* Aperta da qui, Indietro torna alla ricerca con la frase scritta, per
           provare il risultato dopo (v. `HomeApp._searchReturn`). */
        else if (r.kind === 'page') this.onOpenPage?.(r.path, r.title, r.card, { fromSearch: query });
        else this.preview(r.path, null);
      });
      el.appendChild(row);
    }
  }

  /* ── L'anteprima di una pagina fuori bacheca ── */

  /** Le prime righe di una pagina che non sta in nessun cassetto, con la
   *  strada per chiederla in bacheca. *from* e' la scheda da cui la si e'
   *  aperta: di solito e' li' che la si aggancia. */
  async preview(path, from) {
    let page;
    try {
      page = await api.getPage({ wiki: this.notebook, page: path });
    } catch (err) {
      console.warn('home.board: preview failed', err);
      showToast(i18n.t('home.reader.failed'), 'error');
      return;
    }
    /* Contata: le pagine aperte spesso in anteprima sono quelle che la bacheca
       trascura, e la passata dopo lo legge. Un conto perso non e' un guasto. */
    rpc.board('preview', this.notebook, { page: path }).catch(() => {});
    const tmp = document.createElement('div');
    tmp.innerHTML = typeof DOMPurify !== 'undefined' ? sanitizeContent(page.html) : '';
    tmp.querySelector('h1')?.remove();
    const text = (tmp.textContent || page.raw || '').replace(/\s+/g, ' ').trim();
    const short = text.length > PREVIEW_CHARS
      ? `${text.slice(0, PREVIEW_CHARS).replace(/\s\S*$/, '')}…`
      : text;
    const body = document.createElement('div');
    const p = document.createElement('p');
    p.textContent = short;
    const note = document.createElement('p');
    note.className = 'home-board-muted';
    note.textContent = i18n.t('board.preview.notOnBoard');
    const actions = document.createElement('div');
    actions.className = 'home-board-actions';
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'home-board-btn';
    close.textContent = i18n.t('common.close');
    close.addEventListener('click', () => this.sheet.close());
    const want = document.createElement('button');
    want.type = 'button';
    want.className = 'home-board-btn is-primary';
    want.textContent = i18n.t('board.preview.want');
    want.addEventListener('click', async () => {
      want.disabled = true;
      try {
        /* La scheda nasce subito, col titolo della pagina, accanto a quella
           da cui arrivi: fino al 27/11/2026 era una richiesta lasciata alla
           passata dopo, e una risposta nella busta. */
        await rpc.board('offboard.want', this.notebook,
          { page: path, from: from || undefined, near: this.viewCenter() });
        this.sheet.close();
        showToast(i18n.t('board.preview.wanted'), 'success');
        await this.load(this.notebook);
      } catch (err) {
        console.warn('home.board: want failed', err);
        want.disabled = false;
        writeFailedToast(err, err?.code === 'conflict' ? 'board.card.full' : 'board.card.failed');
      }
    });
    actions.append(close, want);
    body.append(p, note, actions);
    this.sheet.open(page.title || path, body);
  }
}

/** Il foglio dal basso della bacheca: uno solo, per tutto quel che sale —
 *  «dall'ultima volta», la busta, la ricerca, l'anteprima, «aggiungi sezione».
 *
 *  Un `<dialog>` con `showModal()`, come le schede della casa: sta nel top
 *  layer, sopra la mascotte, e Indietro lo chiude per primo. */
export class HomeBoardSheet {
  constructor() {
    this.dialog = document.getElementById('home-board-sheet');
    this.titleEl = document.getElementById('home-board-sheet-title');
    this.body = document.getElementById('home-board-sheet-body');
    this.dialog?.addEventListener('click', (e) => {
      if (e.target === this.dialog) this.close();
    });
  }

  get isOpen() {
    return Boolean(this.dialog?.open);
  }

  open(title, content) {
    if (!this.dialog) return;
    /* Gia' aperto (l'elenco dei foglietti che diventa una nota, la ricerca che
       diventa l'anteprima): cambia altezza scivolando, non a scatto. */
    keepSheetHeight(this.dialog, () => {
      this.titleEl.textContent = title || '';
      this.body.innerHTML = '';
      this.body.appendChild(content);
    });
    if (!this.dialog.open) this.dialog.showModal();
  }

  close() {
    if (this.dialog?.open) this.dialog.close();
  }
}
