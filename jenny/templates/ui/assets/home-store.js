/** «Bottega»: app, skill e flussi pronti, e quelli che hai già.
 *
 *  La stanza ha due lati. **Da prendere** è la vetrina (`store.list`): uno
 *  scaffale per tipo, ogni pezzo con la sua copertina, e quando un tipo ha
 *  molti pezzi una griglia divisa per gruppi. **Già tue** (`store.installed`)
 *  è l'inventario: i pezzi presi dalla bottega e le app e le skill che Jenny ha
 *  fatto per te, con da dove vengono e com'e' adesso.
 *
 *  Un tocco su un pezzo apre la sua scheda (`store.get`): copertina, anteprima
 *  in tre battute, e **un tasto solo**, «Installa». Installare, togliere e
 *  rimettere sono RPC `store.*` che nessun tool raggiunge: e' l'utente che le
 *  preme. Togliere non chiede conferma: va nel cestino, e l'avviso ha Annulla.
 *
 *  Le tre forme dicono il tipo prima del nome: l'app e' una tessera quadrata,
 *  la skill ha la costa come un manuale, il flusso e' tratteggiato con la fila
 *  delle fasi. In cima a «Tutto» un pezzo in vetrina, grande; un tipo con uno
 *  o due pezzi li mostra a tutta larghezza, perche' uno scaffale mezzo vuoto
 *  sembra un errore.
 */

import { rpc } from './shared/rpc-client.js';
import { i18n } from './shared/i18n.js';
import { button, el, icon } from './shared/dom.js';
import { closeActionSheet, openActionSheet, sheetHead, sheetRow } from './shared/sheet.js';
import { showToast, showUndo } from './shared/utils.js';

const t = (key, vars) => i18n.t(`home.store.${key}`, vars);
const KINDS = ['app', 'skill', 'flow'];
const KIND_GLYPH = { app: 'ti-apps', skill: 'ti-book-2', flow: 'ti-route' };
/* Oltre questo numero un tipo non sta piu' in una fila che scorre: diventa una
   griglia a due colonne, divisa per gruppi. */
const SHELF_MAX = 6;
/* Fino a questo numero un tipo non fa scaffale: le sue schede vanno a tutta
   larghezza. */
const WIDE_MAX = 2;

export function stateLabel(item) {
  if (item.state === 'installed' || item.state === 'builtin') return t('state.installed');
  if (item.state === 'update') return t('state.update');
  return item.price || t('state.free');
}

/** Il bollino dello stato: il prezzo, «Installata» o «Aggiornamento». */
function statePill(item) {
  const pill = el('span', `home-store-pill is-${item.state}`);
  if (item.state === 'installed' || item.state === 'builtin') pill.appendChild(icon('ti-check'));
  pill.appendChild(document.createTextNode(stateLabel(item)));
  return pill;
}

/** Il pezzo in vetrina: quello col `featured` del catalogo, se no il primo da
 *  prendere con una copertina larga (una skill o un flusso), se no il primo. */
export function featuredOf(items) {
  const free = items.filter((i) => i.state === 'available');
  return free.find((i) => i.featured) || free.find((i) => i.kind !== 'app' && i.cover)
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

/* La copertina come `<img>`, mai come pagina: un SVG con dentro uno script non
   deve girare. Senza copertina, il glifo del tipo. */
function cover(item, cls) {
  const box = el('span', `home-store-art ${cls || ''} is-${item.kind}`);
  if (item.cover) {
    const img = document.createElement('img');
    img.src = item.cover;
    img.alt = '';
    img.draggable = false;
    box.appendChild(img);
  } else {
    box.appendChild(icon(item.icon || KIND_GLYPH[item.kind] || 'ti-apps'));
    box.classList.add('is-glyph');
  }
  return box;
}

function phasesLine(count) {
  const line = el('span', 'home-store-phases');
  for (let i = 0; i < count; i += 1) {
    line.appendChild(el('i'));
    if (i < count - 1) line.appendChild(el('u'));
  }
  line.appendChild(el('em', '', t('phases', { count })));
  return line;
}

export class HomeStore {
  /**
   * @param body       il contenitore che scorre della stanza.
   * @param sheet      il `<dialog>` della scheda (forma dei fogli del piano).
   * @param onOpenApp  `(slug)`: apri l'app installata.
   * @param onUseSkill `(phrase)`: apri la chat con la frase che accende la skill.
   * @param onFlowNew  `(templateId)`: un quaderno nuovo col flusso, avviato.
   * @param onFlowInto `(notebook, templateId)`: il flusso in un quaderno che c'e', in bozza.
   * @param notebooks  `async () => [{name}]`: i quaderni, per «In quale quaderno?».
   * @param onChange   dopo ogni lettura: la porta della pagina App si ridisegna.
   */
  constructor({ body, sheet, onOpenApp, onUseSkill, onFlowNew, onFlowInto, notebooks, onChange } = {}) {
    this.body = body;
    this.sheet = sheet;
    this.onOpenApp = onOpenApp || (() => {});
    this.onUseSkill = onUseSkill || (() => {});
    this.onFlowNew = onFlowNew || (() => {});
    this.onFlowInto = onFlowInto || (() => {});
    this.notebooks = notebooks || (async () => []);
    this.onChange = onChange || (() => {});
    this.side = 'take';
    this.filter = 'all';
    this.query = '';
    this.items = [];
    this.mine = [];
    this._open = false;
  }

  /* ── Ciclo di vita ───────────────────────────────────────────────────── */

  /** *item*: apri subito la scheda di quel pezzo (dalla chat, «Guarda»). */
  async open({ side = 'take', item = null } = {}) {
    this._open = true;
    this.side = side;
    this.render();
    await this.refresh();
    if (item) this.openItem(item);
  }

  close() {
    this._open = false;
    closeActionSheet(this.sheet);
  }

  async refresh() {
    const lang = i18n.locale;
    try {
      const [list, mine] = await Promise.all([
        rpc.store('list', { lang }), rpc.store('installed', { lang }),
      ]);
      this.items = list.items || [];
      this.mine = mine.items || [];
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
    return this.items.filter((i) => i.state === 'available').length;
  }

  /* ── Disegno ─────────────────────────────────────────────────────────── */

  render() {
    if (!this.body) return;
    const wrap = el('div', 'home-store');
    wrap.append(this._searchRow(), this._sides(), this._chips());
    const visible = (this.side === 'take' ? this.items : this.mine.filter((i) => !i.trashed))
      .filter((i) => this.filter === 'all' || i.kind === this.filter)
      .filter((i) => !this.query || `${i.title} ${i.summary}`.toLowerCase().includes(this.query));
    if (!visible.length) {
      wrap.appendChild(el('p', 'home-card-note', t(this.side === 'take' ? 'emptyTake' : 'emptyMine')));
    }
    const hero = this.side === 'take' && this.filter === 'all' && !this.query
      ? featuredOf(visible) : null;
    if (hero) wrap.appendChild(this._hero(hero));
    for (const kind of KINDS) {
      const of = visible.filter((i) => i.kind === kind && i !== hero);
      if (!of.length) continue;
      wrap.appendChild(this._head(kind, of.length));
      wrap.appendChild(this.side === 'take' ? this._shelf(kind, of) : this._list(of));
    }
    if (this.side === 'take') {
      const ask = button('home-store-ask', null, () => this.onUseSkill(t('askExample')));
      ask.append(icon('ti-sparkles'), el('span', '', ''));
      ask.lastChild.append(el('b', '', t('askTitle')), el('small', '', t('askSub')));
      wrap.appendChild(ask);
    }
    this.body.replaceChildren(wrap);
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

  _chips() {
    const row = el('div', 'home-store-chips');
    for (const id of ['all', ...KINDS]) {
      const chip = button(`home-store-chip is-${id}${this.filter === id ? ' is-on' : ''}`, null, () => {
        this.filter = id;
        this.render();
      });
      if (id !== 'all') chip.appendChild(el('i', 'home-store-dot'));
      chip.appendChild(document.createTextNode(t(`kind.${id}`)));
      chip.setAttribute('aria-pressed', String(this.filter === id));
      row.appendChild(chip);
    }
    return row;
  }

  _head(kind, count) {
    const head = el('div', `home-store-head is-${kind}`);
    head.append(el('i', 'home-store-dot'), el('span', '', t(`kind.${kind}`)),
      el('small', '', this.side === 'take' ? t(`gesture.${kind}`) : String(count)));
    return head;
  }

  _hero(item) {
    const hero = button(`home-store-hero is-${item.kind}`, null, () => this.openItem(item.id));
    hero.appendChild(cover(item, 'is-wide'));
    const text = el('span', 'home-store-hero-text');
    const words = el('span', 'home-store-hero-words');
    words.append(el('span', `home-store-kind is-${item.kind}`, t(`one.${item.kind}`)),
      el('b', '', item.title), el('small', '', item.summary));
    text.append(words, statePill(item));
    hero.appendChild(text);
    hero.setAttribute('aria-label', `${item.title}, ${t(`one.${item.kind}`)}, ${stateLabel(item)}`);
    return hero;
  }

  /* Uno o due pezzi di un tipo: schede a tutta larghezza. L'app tiene la sua
     tessera quadrata a sinistra; skill e flusso la copertina larga sopra. */
  _wide(items) {
    const box = el('div', 'home-store-wides');
    for (const item of items) {
      const card = button(`home-store-wide is-${item.kind}`, null, () => this.openItem(item.id));
      card.appendChild(cover(item, item.kind === 'app' ? 'is-icon' : 'is-wide'));
      const text = el('span', 'home-store-wide-text');
      const top = el('span', 'home-store-wide-top');
      top.append(el('b', '', item.title), statePill(item));
      text.append(top, el('span', 'home-store-wide-sum', item.summary));
      if (item.kind === 'flow' && item.phases) text.appendChild(phasesLine(item.phases));
      card.appendChild(text);
      card.setAttribute('aria-label', `${item.title}, ${t(`one.${item.kind}`)}, ${stateLabel(item)}`);
      box.appendChild(card);
    }
    return box;
  }

  _shelf(kind, items) {
    if (items.length <= WIDE_MAX) return this._wide(items);
    if (items.length > SHELF_MAX) return this._grid(items);
    const shelf = el('div', `home-store-shelf is-${kind}`);
    for (const item of items) shelf.appendChild(this._tile(item));
    return shelf;
  }

  _grid(items) {
    const box = el('div', 'home-store-groups');
    const groups = new Map();
    for (const item of items) {
      const name = item.group || '';
      if (!groups.has(name)) groups.set(name, []);
      groups.get(name).push(item);
    }
    for (const [name, of] of groups) {
      if (name) box.appendChild(el('div', 'home-store-group', name));
      const grid = el('div', 'home-store-grid');
      for (const item of of) grid.appendChild(this._tile(item));
      box.appendChild(grid);
    }
    return box;
  }

  _tile(item) {
    const tile = button(`home-store-tile is-${item.kind}`, null, () => this.openItem(item.id));
    tile.appendChild(cover(item, 'is-tile'));
    const text = el('span', 'home-store-tile-text');
    text.appendChild(el('b', '', item.title));
    if (item.kind !== 'app') text.appendChild(el('span', '', item.summary));
    if (item.kind === 'flow' && item.phases) text.appendChild(phasesLine(item.phases));
    text.appendChild(statePill(item));
    tile.appendChild(text);
    tile.setAttribute('aria-label', `${item.title}, ${t(`one.${item.kind}`)}, ${stateLabel(item)}`);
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

  async openItem(id) {
    let item;
    try {
      item = (await rpc.store('get', { id, lang: i18n.locale })).item;
    } catch (err) {
      showToast(t('failed'), 'error');
      return;
    }
    this._sheetFor(item);
  }

  _sheetFor(item) {
    /* La copertina intera, mai tagliata: un'app (quadrata) siede al centro sul
       suo stesso colore sfocato; una skill o un flusso tengono le proporzioni. */
    const top = el('div', `home-store-sheet-top is-${item.kind}`);
    if (item.kind === 'app' && item.cover) {
      const blur = document.createElement('img');
      blur.src = item.cover;
      blur.alt = '';
      blur.className = 'home-store-sheet-blur';
      top.append(blur, cover(item, 'is-sheet-icon'));
    } else {
      top.appendChild(cover(item, 'is-hero'));
    }
    const title = el('div', 'home-store-sheet-title');
    const meta = el('span', 'home-store-sheet-meta');
    meta.append(el('span', `home-store-kind is-${item.kind}`, t(`one.${item.kind}`)), statePill(item));
    title.append(meta, el('h2', '', item.title));
    const children = [top, title, el('p', 'home-store-desc', item.description || item.summary)];
    if (item.preview?.length) children.push(this._preview(item.preview));
    if (item.kind === 'flow' && item.phase_list?.length) children.push(this._steps(item.phase_list));
    const facts = this._facts(item);
    if (facts) children.push(facts);
    const foot = el('div', 'home-store-foot');
    foot.append(this._primary(item), el('p', 'home-store-under', t(item.price ? 'underPaid' : 'under')));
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

  _steps(phases) {
    const list = el('ol', 'home-store-steps');
    for (const phase of phases) {
      const step = el('li');
      step.appendChild(el('b', '', phase.name));
      if (phase.hint) step.appendChild(el('small', '', phase.hint));
      list.appendChild(step);
    }
    return list;
  }

  _facts(item) {
    const rows = [];
    if (item.say) rows.push(['ti-message-2', t('fact.say'), t('quoted', { text: item.say })]);
    if (item.hosts?.length) rows.push(['ti-world', t('fact.hosts'), item.hosts.join(', ')]);
    if (item.has_code) rows.push(['ti-code', t('fact.code'), t('fact.codeSub')]);
    if (!rows.length) return null;
    const box = el('div', 'home-store-facts');
    for (const [glyph, head, sub] of rows) {
      const row = el('div', 'home-store-fact');
      const text = el('span');
      text.append(document.createTextNode(head), el('small', '', sub));
      row.append(icon(glyph), text);
      box.appendChild(row);
    }
    return box;
  }

  _primary(item) {
    if (item.state === 'available') {
      const label = item.price ? t('installPrice', { price: item.price }) : t('install');
      return button('home-store-big', label, () => this._install(item));
    }
    if (item.state === 'update') return button('home-store-big', t('update'), () => this._update(item));
    return button('home-store-big', t(`use.${item.kind}`), () => this._use(item));
  }

  /* ── I gesti ─────────────────────────────────────────────────────────── */

  async _install(item) {
    try {
      await rpc.store('install', { id: item.id });
    } catch (err) {
      showToast(t('failed'), 'error');
      return;
    }
    await this.refresh();
    const fresh = this.items.find((i) => i.id === item.id) || item;
    if (item.kind === 'flow') {
      this._where({ ...item, ...fresh });
      return;
    }
    closeActionSheet(this.sheet);
    showToast(t('installed', { name: item.title }), 'success');
  }

  async _update(item) {
    try {
      await rpc.store('update', { id: item.id });
    } catch (err) {
      showToast(t('failed'), 'error');
      return;
    }
    showToast(t('updated', { name: item.title }), 'success');
    closeActionSheet(this.sheet);
    await this.refresh();
  }

  _template(item) {
    const ids = item.templates || {};
    return ids[i18n.locale] || ids.en || Object.values(ids)[0] || null;
  }

  _use(item) {
    if (item.kind === 'flow') {
      this._where(item);
      return;
    }
    closeActionSheet(this.sheet);
    if (item.kind === 'app' && item.folder) this.onOpenApp(item.folder);
    if (item.kind === 'skill') this.onUseSkill(item.say || item.title);
  }

  /* «In quale quaderno?»: un flusso vive in un quaderno, uno per quaderno. Un
     quaderno nuovo nasce col flusso gia' avviato (il tocco e' tuo); in uno che
     c'e' arriva in bozza e parte con Avvia, come sempre. */
  async _where(item) {
    const template = this._template(item);
    if (!template) return;
    const rows = [
      ...sheetHead(t('where.title'), t('where.sub')),
      sheetRow('ti-plus', t('where.new'), t('where.newSub'), 'is-primary', () => {
        closeActionSheet(this.sheet);
        this.onFlowNew(template);
      }),
    ];
    let notebooks = [];
    try {
      notebooks = await this.notebooks();
    } catch {
      notebooks = [];
    }
    for (const nb of notebooks) {
      rows.push(sheetRow('ti-notebook', nb.name, '', '', () => {
        closeActionSheet(this.sheet);
        this.onFlowInto(nb.name, template);
      }));
    }
    rows.push(button('home-store-second', t('later'), () => closeActionSheet(this.sheet)));
    openActionSheet(this.sheet, {
      children: rows, cls: 'home-store-sheet', closeLabel: t('close'),
      onClose: () => closeActionSheet(this.sheet),
    });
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
    if (item.kind === 'flow') {
      rows.push(sheetRow('ti-notebook', t('use.flow'), '', '', () => this._where({
        ...item, templates: this.items.find((i) => i.id === item.id)?.templates,
      })));
    }
    rows.push(sheetRow('ti-file-export', t('menu.export'), t('menu.exportSub'), '', () => this._export(item)));
    rows.push(sheetRow('ti-trash', t('menu.remove'), t('menu.removeSub'), 'is-danger', () => this._remove(item)));
    openActionSheet(this.sheet, {
      children: rows, closeLabel: t('close'), onClose: () => closeActionSheet(this.sheet),
    });
  }

  async _toggle(item) {
    closeActionSheet(this.sheet);
    try {
      await rpc.store('toggle', { folder: item.folder, on: Boolean(item.disabled) });
    } catch {
      showToast(t('failed'), 'error');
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
