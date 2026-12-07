/** La casa — il percorso di un quaderno: la riga, il foglio, i segni dei passaggi.
 *
 *  Il percorso è dell'app che conduce il quaderno (`conducts`): le sue tappe e dov'è
 *  adesso li dice lei (`jenny/apps/path_state.py`); qui si legge `path.get`
 *  (`jenny/apps/path_view.py`) e lo si disegna. Tutto da leggere: i dati stanno nei
 *  componenti dell'app, e un riquadro toccato apre l'app su quella pagina. L'unico
 *  gesto è cambiare tappa a mano: il quaderno lo chiede all'app (`path.go_to`), e
 *  decide lei — un suo no torna sotto la tappa, con le sue parole.
 *
 *  Tre posti, com'era il flusso fino al 03/12/2026 (`home-flow.js`, tolto con il
 *  motore dei flussi): la riga sotto la testata, sulla bacheca e in chat; il foglio
 *  dal basso (quello della bacheca, `HomeBoardSheet`); un segno per ogni passaggio
 *  nel filo della chat del quaderno, l'ultimo con il suo Annulla quando l'ha fatto
 *  Jenny (è l'annulla del suo turno, `turn.undo`).
 */

import { i18n } from './shared/i18n.js';
import { rpc } from './shared/rpc-client.js';
import { showToast } from './shared/utils.js';
import { confirmDialog } from './shared/dialog.js';
import { button, el, icon } from './shared/dom.js';
import { metaText, renderBlock } from './home-board-blocks.js';

const t = (key, params) => i18n.t(`home.journey.${key}`, params);
/** Come `t`, ma con un ripiego: un codice nuovo del gateway arriva prima dei testi. */
const tOr = (key, fallback, params) => i18n.tOr(`home.journey.${key}`, fallback, params);

/** Un istante in parole brevi, sull'orologio del telefono: «oggi alle 19:00», «12 apr, 07:15». */
function when(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const time = d.toLocaleTimeString(i18n.locale, { hour: '2-digit', minute: '2-digit' });
  const days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return t('today', { time });
  if (days === 1) return t('tomorrow', { time });
  return t('on', { day: d.toLocaleDateString(i18n.locale, { day: 'numeric', month: 'short' }), time });
}

export class HomeJourney {
  /**
   * @param opts `{ strips, sheet, live, currentNotebook(), onChange(), openApp(slug, {page}),
   *   openPlaces(), ask(text), hasOlder() }`: `strips` le righe (sopra la bacheca e
   *   sopra il filo della chat); `sheet` il foglio della bacheca; `live` il posto vivo
   *   della chat; `currentNotebook()` il quaderno della chat a schermo; `onChange()`
   *   dopo che i segni in chat sono cambiati; `openApp` apre l'app (su una pagina);
   *   `openPlaces()` apre il foglio dei luoghi; `ask(text)` porta una frase nella chat
   *   del quaderno; `hasOlder()` se sopra la storia a schermo ce n'è altra.
   */
  constructor({ strips, sheet, live, currentNotebook, onChange, openApp, openPlaces, ask, hasOlder }) {
    this.strips = (strips || []).filter(Boolean);
    this.sheet = sheet;
    this.live = live;
    this.currentNotebook = currentNotebook || (() => null);
    this.onChange = onChange || (() => {});
    this.openApp = openApp || (() => {});
    this.openPlaces = openPlaces || (() => {});
    this.ask = ask || (() => {});
    this.hasOlder = hasOlder || (() => false);
    this.notebook = null;
    this.view = null;
    this.marks = [];
    this._token = 0;
    this._busy = false;
    this._body = null;
    this._earlierOpen = false;
    /* Il no dell'app a una tappa scelta a mano: resta sotto quella tappa finché il
       foglio è aperto. */
    this._refused = null;
    for (const strip of this.strips) strip.addEventListener('click', () => this.openSheet());
  }

  // ── letture ──────────────────────────────────────────────────────────────

  async load(notebook) {
    const token = ++this._token;
    if (notebook !== this.notebook) {
      this.view = null;
      this._refused = null;
      this.renderStrip();
    }
    this.notebook = notebook || null;
    if (!notebook) {
      this.renderMarks();
      return;
    }
    try {
      const view = await rpc.path('get', { notebook });
      if (token !== this._token) return;
      this.view = view;
    } catch (err) {
      if (token !== this._token) return;
      console.warn('home.journey: get failed', err);
      this.view = null;
    }
    this._redraw();
  }

  /** Un `board_changed` del quaderno a schermo (l'app ha cambiato tappa o schedine,
   *  un annulla l'ha riportata indietro): il percorso si rilegge. */
  handleFrame(frame) {
    if (frame?.event !== 'board_changed' || !frame.notebook) return;
    if (frame.notebook === this.notebook || frame.notebook === this.currentNotebook()) {
      this.load(frame.notebook);
    }
  }

  /** I dati di un'app sono cambiati: se è quella che conduce, i riquadri si rileggono. */
  onAppDataChanged(slug) {
    if (this.notebook && this.view?.app?.slug === slug) this.load(this.notebook);
  }

  /** La chat a schermo è cambiata: i segni seguono il suo quaderno. */
  onConversationChanged() {
    const nb = this.currentNotebook() || null;
    if (nb !== this.notebook) {
      this.load(nb);
      return;
    }
    this.renderMarks();
  }

  get path() {
    return this.view?.path || null;
  }

  _phase(id) {
    return (this.path?.phases || []).find((p) => p.id === id) || null;
  }

  _redraw() {
    this.renderStrip();
    this.renderMarks();
    if (this._body?.isConnected && this.sheet?.isOpen) this._renderSheet();
  }

  // ── la riga ──────────────────────────────────────────────────────────────

  /** Dov'è il percorso dentro la tappa: la frase dell'app («giorno 3 di 7»), se la
   *  dice; se no, per una tappa che si ripete, «3 di 7» della casa. Le due insieme
   *  dicevano due volte lo stesso numero. */
  _where() {
    if (this.view?.step) return this.view.step;
    const copy = this.view?.copy;
    return copy ? t('copyOf', { n: copy.n, of: copy.of }) : '';
  }

  renderStrip() {
    for (const strip of this.strips) this._paintStrip(strip);
  }

  _paintStrip(strip) {
    strip.replaceChildren();
    strip.classList.remove('is-active', 'is-done', 'is-broken');
    const path = this.path;
    const app = this.view?.app;
    if (!this.notebook || !path) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    if (app?.broken) {
      strip.classList.add('is-broken');
      const text = t('strip.broken', { app: app.name || app.slug });
      strip.append(icon('ti-alert-triangle'), el('span', 'home-journey-strip-text', text),
        el('span', 'home-journey-strip-more', '›'));
      strip.setAttribute('aria-label', text);
      return;
    }
    if (path.status === 'done') {
      strip.classList.add('is-done');
      const sub = t('strip.finished');
      strip.append(icon('ti-circle-check'), el('span', 'home-journey-strip-text', app?.name || ''),
        el('span', 'home-journey-strip-sub', sub), el('span', 'home-journey-strip-more', '›'));
      strip.setAttribute('aria-label', `${app?.name || ''}: ${sub}`);
      return;
    }
    strip.classList.add('is-active');
    const phases = path.phases;
    const i = Math.max(0, phases.findIndex((p) => p.id === path.now.id));
    /* Un pallino per ogni altra tappa, stretti in due gruppi: il nome viene prima. */
    const dots = (n, cls) => {
      const group = el('span', 'home-journey-dots');
      for (let k = 0; k < n; k += 1) group.appendChild(el('span', cls));
      if (n > 0) strip.appendChild(group);
    };
    dots(i, 'home-journey-dot is-done');
    strip.appendChild(el('span', 'home-journey-now', phases[i]?.name || ''));
    /* Senza una frase dell'app la riga erano un nome e dei pallini vuoti: «Prenotazioni
       ○○○○○○○» non diceva a che punto sei. Allora dice la tappa, «2 di 8». */
    const where = this._where()
      || (phases.length > 1 ? t('phaseOf', { n: i + 1, of: phases.length }) : '');
    if (where) strip.appendChild(el('span', 'home-journey-days', where));
    dots(phases.length - i - 1, 'home-journey-dot');
    strip.appendChild(el('span', 'home-journey-strip-more', '›'));
    strip.setAttribute('aria-label', t('strip.activeLabel', { phase: phases[i]?.name || '' }));
  }

  // ── il foglio ────────────────────────────────────────────────────────────

  async openSheet() {
    if (!this.notebook) return;
    if (!this.view) await this.load(this.notebook);
    if (!this.path) return;
    this._earlierOpen = false;
    this._refused = null;
    this._renderSheet();
  }

  _renderSheet() {
    const app = this.view?.app;
    let body;
    if (app?.broken) body = this._brokenBody(app);
    else if (this.path?.status === 'done') body = this._doneBody();
    else body = this._activeBody();
    /* Un ridisegno a foglio aperto (l'app ha scritto) non riporta in cima. */
    const scroller = this.sheet.body?.parentElement;
    const top = this._body?.isConnected ? scroller?.scrollTop : 0;
    this._body = body;
    this.sheet.open(app?.name || t('title'), body);
    if (scroller && top) scroller.scrollTop = top;
  }

  /** Un componente dell'app come riquadro del foglio: i suoi blocchi, da leggere;
   *  toccato apre l'app sulla sua pagina. */
  _component(slip) {
    const box = button('home-journey-component', '', () => this._open(slip.opens || ''));
    box.dataset.component = slip.id;
    const head = el('div', 'home-journey-component-head');
    head.append(el('span', 'home-journey-component-name', slip.title || ''),
      el('span', 'home-journey-component-meta', metaText(slip)),
      el('span', 'home-journey-chev', '›'));
    const blocks = el('div', 'home-drawer-slip home-journey-component-body');
    for (const b of slip.blocks || []) blocks.appendChild(renderBlock(b, {}));
    box.append(head, blocks);
    box.setAttribute('aria-label', t('openPage', { page: slip.title || '' }));
    return box;
  }

  _open(page) {
    const slug = this.view?.app?.slug;
    if (!slug) return;
    this.sheet.close();
    this.openApp(slug, { page });
  }

  /** «Oggi»: i posti dove l'app aspetta l'utente adesso. Il tocco apre il foglio dei
   *  luoghi, dove si dice «sono qui» o si corregge un punto. */
  _today(rows) {
    const head = el('div', 'home-journey-k', t('todayTitle'));
    const seen = rows.filter((r) => r.seen).length;
    head.appendChild(el('span', 'home-journey-count', t('todayCount', { done: seen, total: rows.length })));
    const list = el('div', 'home-journey-list');
    for (const row of rows) {
      const line = button('home-journey-row home-journey-place', '', () => {
        this.sheet.close();
        this.openPlaces();
      });
      line.dataset.place = row.key;
      if (row.seen) line.classList.add('is-done');
      const missing = row.state === 'missing' && !row.seen;
      const pin = el('span', 'home-journey-pin');
      if (row.seen) pin.classList.add('is-done');
      else if (missing) pin.classList.add('is-warn');
      pin.appendChild(icon(row.seen ? 'ti-check' : missing ? 'ti-map-pin-off' : 'ti-map-pin'));
      const txt = el('span', 'home-journey-row-text');
      txt.appendChild(el('span', 'home-journey-row-name', row.label || row.name));
      const sub = missing ? t('placeMissing') : row.address || '';
      if (sub) {
        const node = el('span', 'home-journey-row-sub', sub);
        if (missing) node.classList.add('is-warn');
        txt.appendChild(node);
      }
      line.append(pin, txt, el('span', 'home-journey-chev', '›'));
      list.appendChild(line);
    }
    return [head, list];
  }

  /** «In programma»: i momenti che l'app aspetta, il più vicino per primo. */
  _upcoming(rows) {
    const list = el('div', 'home-journey-list');
    for (const row of rows) {
      const line = el('div', 'home-journey-row home-journey-moment');
      line.dataset.want = row.id;
      const txt = el('span', 'home-journey-row-text');
      txt.append(el('span', 'home-journey-row-name', row.label || t('moment')),
        el('span', 'home-journey-row-sub', when(row.at)));
      line.append(icon('ti-clock'), txt);
      list.appendChild(line);
    }
    return [el('div', 'home-journey-k', t('upcomingTitle')), list];
  }

  /** Le tappe in fila. Quella di adesso è segnata; le altre si toccano per chiedere
   *  all'app di passarci, se l'app dice che si può. */
  _phaseList() {
    const path = this.path;
    const active = path.status === 'active' && !this.view?.app?.broken;
    const list = el('div', 'home-journey-list');
    const ci = Math.max(0, path.phases.findIndex((p) => p.id === path.now.id));
    path.phases.forEach((phase, i) => {
      const isNow = i === ci && path.status === 'active';
      const can = active && !isNow && phase.reachable !== false;
      const row = can
        ? button('home-journey-phase', '', () => this._goTo(phase))
        : el('div', 'home-journey-phase');
      row.dataset.phase = phase.id;
      if (!isNow && phase.reachable === false) row.classList.add('is-off');
      const done = phase.state === 'done';
      const badge = el('span', 'home-journey-n', done ? '✓' : String(i + 1));
      if (done) badge.classList.add('is-done');
      const txt = el('span', 'home-journey-row-text');
      txt.appendChild(el('span', 'home-journey-row-name', phase.name));
      if (isNow) {
        badge.classList.add('is-now');
        row.setAttribute('aria-current', 'step');
        const where = this._where();
        if (where) txt.appendChild(el('span', 'home-journey-row-sub', where));
      }
      if (this._refused?.phase === phase.id) {
        txt.appendChild(el('span', 'home-journey-row-sub is-warn home-journey-refused', this._refused.text));
      }
      row.append(badge, txt);
      if (phase.copies?.length) {
        const mark = el('span', 'home-journey-repeat');
        mark.title = t('repeated');
        mark.setAttribute('aria-label', t('repeated'));
        mark.appendChild(icon('ti-repeat'));
        row.appendChild(mark);
      }
      list.appendChild(row);
    });
    return list;
  }

  /** In corso: adesso, oggi, i componenti della tappa, in programma, le tappe, prima.
   *  Quel che si guarda in viaggio sta in cima: le tappe possono essere dieci. */
  _activeBody() {
    const v = this.view;
    const body = el('div', 'home-journey');
    const now = el('div', 'home-journey-step');
    const here = this._phase(this.path.now.id);
    now.append(el('div', 'home-journey-k', t('nowTitle')),
      el('p', 'home-journey-now-text', [here?.name, this._where()].filter(Boolean).join(' · ')));
    body.appendChild(now);
    const today = v.today || [];
    if (today.length) body.append(...this._today(today));
    for (const slip of v.components || []) body.appendChild(this._component(slip));
    if ((v.upcoming || []).length) body.append(...this._upcoming(v.upcoming));
    body.append(el('div', 'home-journey-k', t('phasesTitle')), this._phaseList());
    if ((v.earlier || []).length) {
      const fold = el('details', 'home-journey-earlier');
      fold.open = this._earlierOpen;
      fold.addEventListener('toggle', () => { this._earlierOpen = fold.open; });
      fold.appendChild(el('summary', 'home-journey-k', t('earlier')));
      for (const slip of v.earlier) fold.appendChild(this._component(slip));
      body.appendChild(fold);
    }
    body.appendChild(this._openAppRow());
    return body;
  }

  /** Finito: quel che l'app ha tenuto, e le tappe. */
  _doneBody() {
    const v = this.view;
    const body = el('div', 'home-journey');
    body.appendChild(el('p', 'home-journey-status', t('doneStatus')));
    for (const slip of [...(v.components || []), ...(v.earlier || [])]) {
      body.appendChild(this._component(slip));
    }
    body.append(el('div', 'home-journey-k', t('phasesTitle')), this._phaseList(), this._openAppRow());
    return body;
  }

  /** L'app non risponde: il quaderno non è guidato finché qualcuno non la ripara. */
  _brokenBody(app) {
    const body = el('div', 'home-journey');
    body.appendChild(el('p', 'home-journey-status is-warn', t('brokenStatus', { app: app.name || app.slug })));
    if (app.error) body.appendChild(el('p', 'home-board-muted home-journey-error', app.error));
    if (this.path) body.append(el('div', 'home-journey-k', t('phasesTitle')), this._phaseList());
    const fix = button('home-board-btn is-primary home-journey-fix', t('fix'), () => {
      this.sheet.close();
      this.ask(t('fixPrompt', { app: app.name || app.slug, error: app.error || '' }));
    });
    body.appendChild(fix);
    return body;
  }

  _openAppRow() {
    const app = this.view?.app;
    const row = el('div', 'home-journey-actions');
    if (app?.hasScreen) {
      row.appendChild(button('home-board-btn home-journey-open', t('openApp', { app: app.name || '' }),
        () => this._open('')));
    }
    return row;
  }

  // ── il gesto: una tappa scelta a mano ────────────────────────────────────

  async _goTo(phase) {
    if (this._busy) return;
    const ok = await confirmDialog(t('moveAsk', { phase: phase.name }), t('moveGo'), t('cancel'));
    if (!ok) return;
    const notebook = this.notebook;
    this._busy = true;
    let view;
    try {
      view = await rpc.path('go_to', { notebook, phase: phase.id });
    } catch (err) {
      this._busy = false;
      if (err?.code === 'refused') {
        this._refused = { phase: phase.id, text: String(err.message || '') };
        this._renderSheet();
        return;
      }
      this._error(err);
      return;
    }
    this._busy = false;
    if (notebook !== this.notebook) return;
    this._refused = null;
    /* Una lettura partita prima del gesto porterebbe indietro la vista. */
    this._token += 1;
    this.view = view;
    this._redraw();
    showToast(t('passed', { phase: this._phase(view?.path?.now?.id)?.name || phase.name }));
  }

  _error(err) {
    const code = err?.code || (typeof err === 'string' ? err : 'internal');
    console.warn('home.journey:', err);
    showToast(tOr(`error.${code}`, t('error.internal')), 'error');
  }

  // ── i segni dei passaggi, nella chat del quaderno ────────────────────────

  /** Il nome di un capo del passaggio; fra due copie della stessa tappa, col nome della copia. */
  _passageName(where, numbered) {
    const phase = this._phase(where?.id);
    const name = phase?.name || '';
    if (!numbered || where?.copy === undefined || where?.copy === null) return name;
    const copy = (phase?.copies || []).find((c) => c.id === where.copy);
    return copy ? t('markCopy', { phase: name, copy: copy.name }) : name;
  }

  /* Un segno per passaggio: una riga sottile nel filo col nome della tappa nuova e,
     sotto, «da …». «annulla» c'è solo sull'ultimo, e solo se il passaggio l'ha fatto
     Jenny in un suo turno: è l'annulla di quel turno, che porta indietro anche quel
     che l'app ha scritto con lui. Un passaggio scelto dall'utente si cambia dal
     foglio. */
  renderMarks() {
    const nb = this.currentNotebook();
    const passages = nb && nb === this.notebook && !this.view?.app?.broken
      ? (this.view?.passages || []).filter((p) => this._phase(p.from?.id) && this._phase(p.to?.id))
      : [];
    /* Mai due serie, in tutta la pagina: una vecchia direbbe un passaggio annullato. */
    const old = [...document.querySelectorAll('.home-journey-mark')];
    old.forEach((m) => m.remove());
    const had = this.marks.length || old.length;
    this.marks = passages.map((h, i) => this._mark(nb, h, i === passages.length - 1));
    this.place();
    if (had || this.marks.length) this.onChange();
  }

  _mark(nb, h, last) {
    const numbered = h.from?.id === h.to?.id;
    const from = this._passageName(h.from, numbered);
    const to = this._passageName(h.to, numbered);
    const mark = el('div', 'home-journey-mark');
    mark.dataset.journeyMark = nb;
    mark.dataset.at = String(Date.parse(h.at || '') || 0);
    const line = el('div', 'home-journey-mark-line');
    const name = el('span', 'home-journey-mark-name');
    name.append(icon('ti-route'), el('span', null, to));
    line.appendChild(name);
    const sub = el('div', 'home-journey-mark-sub', t('markFrom', { phase: from }));
    if (last && h.by === 'jenny' && h.turn) {
      const back = button('home-journey-mark-undo', t('markUndo'), () => this._undo(h, from));
      back.setAttribute('aria-label', t('markUndoLabel', { phase: to }));
      sub.append(document.createTextNode(' · '), back);
    }
    mark.append(line, sub);
    return mark;
  }

  async _undo(h, from) {
    if (this._busy) return;
    this._busy = true;
    try {
      await rpc.turn('undo', { turn: h.turn });
      showToast(t('undone', { phase: from }));
    } catch (err) {
      this._error(err);
    } finally {
      this._busy = false;
    }
    if (this.notebook) this.load(this.notebook);
  }

  /* Dove sta ogni segno: nel filo, prima del primo messaggio arrivato dopo il suo
     passaggio (sopra quel che Jenny ha detto entrando nella tappa nuova); in fondo se
     dopo non c'è ancora niente. Un passaggio il cui punto non è ancora caricato
     (sopra c'è altra storia) resta fuori dal filo finché la pagina non arriva. La
     chiama anche il filo quando rilegge la storia (`HomeChat.onThreadChange`). Si va
     dal più nuovo al più vecchio: due passaggi fra gli stessi due messaggi stanno in
     fila, il più vecchio sopra. */
  place() {
    const thread = this.live?.parentNode;
    if (!this.marks.length || !thread) return;
    const messages = [...thread.querySelectorAll(':scope > .home-msg')];
    let next = null;
    let nextAfter = null;
    for (const mark of [...this.marks].reverse()) {
      const at = Number(mark.dataset.at) || 0;
      if (at && this.hasOlder() && !messages.some((n) => Number(n.dataset.at) <= at)) {
        mark.remove();
        continue;
      }
      const after = (at ? messages.find((n) => Number(n.dataset.at) > at) : null) || this.live;
      const target = next && nextAfter === after ? next : after;
      if (mark.parentNode !== thread || mark.nextSibling !== target) {
        thread.insertBefore(mark, target);
      }
      next = mark;
      nextAfter = after;
    }
  }
}
