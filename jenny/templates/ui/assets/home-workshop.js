/** «Officina»: una stanza a indice, e dietro ogni riga la sua pagina.
 *
 *  Quel che si regola di rado, con le righe e gli interruttori della casa:
 *  Telegram, l'accesso da altri dispositivi, i server SSH, la rete di casa,
 *  l'attivita' in background, il web, e poi come pensa Jenny e la sua cartella.
 *
 *  La forma e' quella di «Altre Jenny» (`home-peers.js`): una stanza sola, un
 *  indice, e Indietro che fa un passo alla volta. Per questo le righe portano
 *  le sue classi (`home-peers-menu`, `home-peers-tile`…): e' lo stesso menu.
 *
 *  Telegram e «Da altri dispositivi» montano i loro pannelli cosi' come sono
 *  (`shared/telegram-pairing.js`, che e' anche del primo avvio, e
 *  `mobile-remote-access.js`): hanno stati e passi propri, e una seconda copia
 *  sarebbe una seconda cosa da tenere allineata.
 */

import { api } from './shared/api-client.js';
import { BatteryExemptionCard, batteryExemptionNeeded, batteryExemptionSupported } from './shared/battery-exemption.js';
import { confirmDialog, detailDialog, formDialog } from './shared/dialog.js';
import { button, el, icon } from './shared/dom.js';
import { i18n } from './shared/i18n.js';
import { copyWithToast } from './shared/reply.js';
import { rpc } from './shared/rpc-client.js';
import { TelegramPairingWidget, telegramSummary } from './shared/telegram-pairing.js';
import { escapeHtml, showToast } from './shared/utils.js';
import { dayAndTime } from './shared/when.js';
import { RemoteAccessPanel, remoteSummary } from './mobile-remote-access.js';
import { WorkshopFiles } from './home-workshop-files.js';
import {
  enginePage, engineSummary, helperName, helperPage, helpersPage, helpersSummary, usagePage, usageSummary,
  webPage,
} from './home-workshop-think.js';

const t = (key, params) => i18n.t(`home.workshopRoom.${key}`, params);
const ts = (key, params) => i18n.t(`settings.${key}`, params);

const QR_SRC = '/html-mobile/assets/vendor/qrcode-generator@1.4.4/qrcode.min.js';
const KEEP_AWAKE_MODES = ['off', 'turns', 'always'];
const NET_ERRORS = ['not_an_address', 'not_home', 'too_many'];

/* Dove porta Indietro da ogni pagina; dall'indice si esce dalla stanza. */
const BACK = {
  telegram: 'index', remote: 'index', ssh: 'index', network: 'index', background: 'index', web: 'index',
  sshHost: 'ssh',
  engine: 'index', helpers: 'index', usage: 'index', helper: 'helpers',
  /* I file hanno i loro passi (una cartella sopra l'altra): v. `back()`. */
  files: 'index', file: 'files',
};

/** Il QR di «Da altri dispositivi» vuole la libreria, che la casa carica solo
 *  quando serve. Senza, il pannello non offre il QR e basta. */
function loadQr() {
  if (window.qrcode) return Promise.resolve(true);
  return new Promise((resolve) => {
    const script = document.createElement('script');
    script.src = QR_SRC;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.head.appendChild(script);
  });
}

/** La riga dell'indice per i server: quanti, o che e' spento. */
export function sshSummary(ssh) {
  if (!ssh) return '';
  const count = (ssh.hosts || []).length;
  if (!ssh.enabled) return t('ssh.off');
  if (!count) return t('ssh.none');
  return t(count === 1 ? 'ssh.one' : 'ssh.many', { count });
}

/** La riga dell'indice per la rete di casa. */
export function networkSummary(net) {
  const count = (net?.entries || []).length;
  if (!count) return t('network.none');
  return t(count === 1 ? 'network.one' : 'network.many', { count });
}

/** Quanto e' durato un buco, nella lingua dell'utente («4h 12m»). Mai zero: un
 *  buco registrato e' sopra soglia. */
export function gapDuration(ms) {
  const total = Math.max(1, Math.round((Number(ms) || 0) / 60000));
  const days = Math.floor(total / 1440);
  const hours = Math.floor((total % 1440) / 60);
  const minutes = total % 60;
  if (days) return ts('battery.gapDays', { days, hours });
  if (hours) return ts('battery.gapHours', { hours, minutes });
  return ts('battery.gapMinutes', { minutes });
}

export class HomeWorkshop {
  /**
   * @param body        il contenitore che scorre della stanza.
   * @param settings    `async ({fresh}) => payload` di `/api/settings`, o `null`.
   * @param botName     `() => nome` di lei, per le frasi che la nominano.
   * @param onHead      la pagina a schermo e' cambiata: la testa va riscritta.
   */
  constructor({ body, settings, botName, onHead } = {}) {
    this.body = body;
    this.settings = settings || (async () => null);
    this.botName = botName || (() => 'Jenny');
    this.onHead = onHead || (() => {});
    this.view = 'index';
    this.data = null;
    this.telegram = undefined;
    this.remote = undefined;
    this.ssh = undefined;
    this._host = null;
    /** Il mestiere a schermo nella pagina di un aiutante. */
    this._helper = null;
    this.files = new WorkshopFiles(this);
    this._open = false;
    this._gen = 0;
    this._widget = null;
    /* Di ritorno da una schermata di sistema (le sveglie precise, la batteria)
       i tre «si'/no» vanno riletti. Non con `render()`: con la scheda
       dell'esenzione montata la pagina non si ridisegna (v. `render`), e su
       Android — l'unico posto dove quei valori esistono — restavano quelli di
       prima finche' non si usciva dalla pagina. */
    this._onVisible = () => {
      if (document.visibilityState !== 'visible' || !this._open || this.view !== 'background') return;
      const diag = this.body?.querySelector('.home-workshop-diag');
      if (diag) this._loadDiagnostics(diag);
      else this.render();
    };
  }

  /* ── Ciclo di vita ───────────────────────────────────────────────────── */

  async open() {
    this._open = true;
    this.view = 'index';
    this._host = null;
    document.addEventListener('visibilitychange', this._onVisible);
    this.render();
    await this.refresh();
  }

  close() {
    if (!this._open) return;
    this._open = false;
    this._gen += 1;
    this._dropWidget();
    document.removeEventListener('visibilitychange', this._onVisible);
  }

  /** Vero se Indietro ha fatto un passo dentro la stanza. */
  back() {
    const to = BACK[this.view];
    if (!to) return false;
    /* Un file aperto si chiude (chiedendo, se l'hai modificato); una cartella
       risale di una, e solo dalla radice si torna all'indice. */
    if (this.view === 'file') {
      this.files.closeFile();
      return true;
    }
    if (this.view === 'files' && this.files.up()) return true;
    this._go(to);
    return true;
  }

  /* ── Le pagine che hanno un loro stato ───────────────────────────────── */

  openHelper(name) {
    this._helper = name;
    this._go('helper');
  }

  /** L'elenco dei file (`home-workshop-files.js`): la cartella e' cambiata. */
  showFiles() {
    this.view = 'files';
    this.render();
  }

  showFile() {
    this.view = 'file';
    this.render();
  }

  /** La radice del percorso: all'indice, da dovunque. Da un file modificato
   *  e non salvato, prima chiede. */
  toIndex() {
    if (!this.hasUnsavedFile()) {
      this._go('index');
      return;
    }
    this.files.leave().then((left) => { if (left && this._open) this._go('index'); });
  }

  /** C'e' un testo modificato e non salvato (`home-app.js` lo chiede prima di
   *  cambiare stanza). */
  hasUnsavedFile() {
    return this._open && this.view === 'file' && Boolean(this.files.dirty);
  }

  /** Lascia il file, chiedendo; falso se l'utente resta. */
  leaveFile() {
    return this.files.leave();
  }

  /** Dove porta Indietro, a parole; `null` dall'indice. */
  backLabel() {
    const to = BACK[this.view];
    if (!to) return null;
    if (this.view === 'files' && this.files.path) return t('back.folder');
    return { ssh: t('back.ssh'), helpers: t('back.helpers'), files: t('back.files') }[to] || t('back.index');
  }

  /** Il nome della pagina a schermo, per la testa; `null` sull'indice. */
  headName() {
    if (this.view === 'index') return null;
    if (this.view === 'sshHost') return this._host || ts('ssh.title');
    if (this.view === 'helper') return helperName(this._helper);
    if (this.view === 'files') return this.files.path.split('/').pop() || t('files.title');
    if (this.view === 'file') return this.files.file?.name || t('files.title');
    return {
      engine: t('engine.title'),
      helpers: t('helpers.title'),
      usage: t('usage.title'),
      telegram: ts('telegram.title'),
      remote: t('remote.title'),
      ssh: t('ssh.title'),
      network: ts('homeNet.title'),
      background: ts('battery.title'),
      web: t('web.title'),
    }[this.view] || null;
  }

  _go(view) {
    this._dropWidget();
    this.view = view;
    if (view !== 'sshHost') this._host = null;
    this.render();
    if (view === 'index') this.refresh();
  }

  _dropWidget() {
    this._widget?.destroy?.();
    this._widget = null;
  }

  /** Rilegge quel che l'indice dice: ogni fonte per conto suo, e una che
   *  fallisce lascia la sua riga senza valore invece di fermare le altre. */
  async refresh() {
    const gen = this._gen;
    const [data, telegram, remote, ssh] = await Promise.allSettled([
      this.settings({ fresh: true }), api.getTelegramStatus(), rpc.remote('status'), api.getSsh(),
    ]);
    if (gen !== this._gen || !this._open) return;
    this.data = data.status === 'fulfilled' ? data.value : this.data;
    this.telegram = telegram.status === 'fulfilled' ? telegram.value : null;
    this.remote = remote.status === 'fulfilled' ? remote.value : null;
    this.ssh = ssh.status === 'fulfilled' ? ssh.value : null;
    if (this.view === 'index' || this.view === 'ssh' || this.view === 'sshHost') this.render();
  }

  /* ── Disegno ─────────────────────────────────────────────────────────── */

  render() {
    if (!this.body) return;
    const view = {
      index: () => this._index(),
      telegram: () => this._telegram(),
      remote: () => this._remote(),
      ssh: () => this._ssh(),
      sshHost: () => this._sshHost(),
      network: () => this._network(),
      background: () => this._background(),
      web: () => webPage(this),
      engine: () => enginePage(this),
      helpers: () => helpersPage(this),
      helper: () => helperPage(this, this._helper),
      usage: () => usagePage(this),
      files: () => this.files.listPage(),
      file: () => this.files.filePage(),
    }[this.view] || (() => this._index());
    const where = { helper: this._helper, files: this.files.path, file: this.files.file?.path }[this.view];
    const drawn = `${this.view}:${where || this._host || ''}`;
    /* Le pagine coi pannelli montati si disegnano una volta: il pannello si
       aggiorna da se', e rifarlo gli toglierebbe il terreno da sotto. */
    if (this._widget && drawn === this._drawn) {
      this.onHead();
      return;
    }
    this.body.replaceChildren(...view().filter(Boolean));
    /* Quale pagina: il file aperto prende tutto lo schermo (v. il CSS). */
    this.body.dataset.page = this.view;
    if (drawn !== this._drawn) this.body.scrollTop = 0;
    this._drawn = drawn;
    this.onHead();
  }

  _sec(text) {
    return el('div', 'home-peers-sec', text);
  }

  _menu(rows) {
    const menu = el('div', 'home-rows home-peers-menu home-workshop-menu');
    menu.append(...rows.filter(Boolean));
    return menu;
  }

  _tile(glyph, kind = 'plain') {
    const tile = el('span', `home-peers-tile is-${kind}`);
    tile.appendChild(icon(glyph));
    return tile;
  }

  _switch(on, label, onToggle) {
    const sw = button(`home-switch${on ? ' is-on' : ''}`, null, () => onToggle(!on));
    sw.setAttribute('role', 'switch');
    sw.setAttribute('aria-checked', on ? 'true' : 'false');
    sw.setAttribute('aria-label', label);
    sw.appendChild(el('span', 'home-switch-knob'));
    return sw;
  }

  /** Una riga del menu: la tessera, l'etichetta con la riga piccola sotto, e a
   *  destra un valore con la freccia, o un interruttore (che si muove anche
   *  toccando il testo). */
  _row({ glyph, kind, label, sub = '', value = '', run = null, on = false, toggle = null, action = '' }) {
    const classes = `home-row${sub ? '' : ' is-slim'}`;
    const row = run ? button(classes, null, run) : el('div', classes);
    if (action) row.dataset.workshop = action;
    const text = el('span', 'home-row-label');
    text.appendChild(document.createTextNode(label));
    if (sub) text.appendChild(el('span', 'home-peers-sub', sub));
    row.append(this._tile(glyph, kind), text);
    if (value) row.appendChild(el('span', 'home-row-value', value));
    if (toggle) {
      row.appendChild(this._switch(on, label, toggle));
      row.addEventListener('click', (e) => {
        if (!e.target.closest('.home-switch')) toggle(!on);
      });
    } else if (run) {
      row.appendChild(icon('ti-chevron-right', 'home-row-go'));
    }
    return row;
  }

  _note(text, cls = '') {
    return el('p', `home-card-note home-workshop-note${cls ? ` ${cls}` : ''}`, text);
  }

  _warn(glyph, title, body, action = null, run = null) {
    const card = el('div', 'home-peers-warn');
    const text = el('div', 'home-peers-warn-text');
    text.appendChild(el('b', null, title));
    if (body) text.appendChild(el('span', null, body));
    if (action) text.appendChild(button('home-key-btn', action, run));
    card.append(icon(glyph), text);
    return card;
  }

  /* ── L'indice ────────────────────────────────────────────────────────── */

  _index() {
    const d = this.data || {};
    const web = d.web_search?.enabled !== false;
    const needsBattery = batteryExemptionSupported() && batteryExemptionNeeded();
    return [
      this._recovery(d),
      this._sec(t('group.links')),
      this._menu([
        this._row({
          glyph: 'ti-brand-telegram', label: ts('telegram.title'), sub: t('telegram.sub'), action: 'telegram',
          value: this.telegram === undefined ? '' : telegramSummary(this.telegram),
          run: () => this._go('telegram'),
        }),
        this._row({
          glyph: 'ti-devices', label: t('remote.title'), sub: t('remote.sub'), action: 'remote',
          value: this.remote ? remoteSummary(this.remote) : '',
          run: () => this._go('remote'),
        }),
        this._row({
          glyph: 'ti-terminal-2', label: t('ssh.title'), sub: t('ssh.sub'), action: 'ssh',
          value: sshSummary(this.ssh),
          run: () => this._go('ssh'),
        }),
        this._row({
          glyph: 'ti-home-signal', label: ts('homeNet.title'), sub: t('network.sub'), action: 'network',
          value: this.data ? networkSummary(d.home_network) : '',
          run: () => this._go('network'),
        }),
      ]),
      this._sec(t('group.phone')),
      this._menu([
        this._row({
          glyph: 'ti-battery-charging', label: ts('battery.title'), sub: t('background.sub'), action: 'background',
          kind: needsBattery ? 'danger' : 'plain',
          value: needsBattery ? t('background.todo') : '',
          run: () => this._go('background'),
        }),
        this._row({
          glyph: 'ti-world-search', label: ts('webAccess.enable', { name: this.botName() }),
          sub: t('web.sub'), action: 'web', value: this.data ? t(web ? 'web.on' : 'web.off') : '',
          run: () => this._go('web'),
        }),
      ]),
      this._sec(t('group.think')),
      this._menu([
        this._row({
          glyph: 'ti-cpu', label: t('engine.title'), sub: t('engine.sub', { name: this.botName() }),
          action: 'engine', value: engineSummary(d.agent), run: () => this._go('engine'),
        }),
        this._row({
          glyph: 'ti-users', label: t('helpers.title'), sub: t('helpers.sub'), action: 'helpers',
          value: helpersSummary(d.agent?.helpers, this.botName()), run: () => this._go('helpers'),
        }),
        this._row({
          glyph: 'ti-chart-bar', label: t('usage.title'), sub: t('usage.sub'), action: 'usage',
          value: usageSummary(d.usage), run: () => this._go('usage'),
        }),
      ]),
      this._sec(t('group.folder')),
      this._menu([
        this._row({
          glyph: 'ti-folder', label: t('files.title'), sub: t('files.sub', { name: this.botName() }),
          action: 'files', run: () => this.files.enter(),
        }),
      ]),
    ];
  }

  /* La configurazione recuperata all'avvio: se compare, le impostazioni non
     sono quelle che avevi scelto — e ripartita dai valori di fabbrica manca
     anche la chiave del provider. */
  _recovery(d) {
    const info = d.config_recovery;
    if (!info) return null;
    const defaults = info.restored_from === 'defaults';
    return this._warn('ti-alert-triangle', t('recovery.title'),
      `${ts(defaults ? 'configRecoveredDefaults' : 'configRecoveredBackup')}${info.broken_file ? ` (${info.broken_file})` : ''}`);
  }

  async _setWeb(enabled) {
    const before = this.data?.web_search;
    if (this.data) this.data.web_search = { ...(before || {}), enabled };
    this.render();
    try {
      const res = await rpc.network('web_access', { enabled });
      if (this.data && res?.web_search) this.data.web_search = res.web_search;
      showToast(ts(res?.requires_restart ? 'webAccess.saved' : 'saved'));
    } catch {
      if (this.data) this.data.web_search = before;
      showToast(ts('saveError'), 'error');
    }
    if (this.view === 'web') this.render();
  }

  /* ── Telegram, Da altri dispositivi ──────────────────────────────────── */

  _panel(cls) {
    return el('div', `home-card home-workshop-panel ${cls}`);
  }

  _telegram() {
    const panel = this._panel('is-telegram');
    this._widget = new TelegramPairingWidget(panel, {
      mode: 'settings',
      onStatus: (state) => { this.telegram = state; },
    });
    this._widget.refresh();
    return [panel];
  }

  _remote() {
    const panel = this._panel('is-remote');
    const widget = new RemoteAccessPanel(panel, {
      onStatus: (status) => { this.remote = status; },
      alive: () => this._open && this.view === 'remote' && this._widget === widget,
    });
    this._widget = widget;
    /* Col QR pronto prima del primo disegno, il pannello lo offre. */
    loadQr().then(() => { if (this._widget === widget) widget.refresh(); });
    return [panel];
  }

  /* ── SSH ─────────────────────────────────────────────────────────────── */

  async _loadSsh() {
    const gen = this._gen;
    try {
      const ssh = await api.getSsh();
      if (gen !== this._gen) return;
      this.ssh = ssh;
    } catch {
      if (gen !== this._gen) return;
      this.ssh = null;
    }
    if (this.view === 'sshHost' && !this._hostNow()) this.view = 'ssh';
    if (this.view === 'ssh' || this.view === 'sshHost') this.render();
  }

  _hostNow() {
    return (this.ssh?.hosts || []).find((h) => h.alias === this._host) || null;
  }

  /** Pieno contro vuoto, non solo il colore: su un tema dove l'accento e' il
   *  testo due pallini si somiglierebbero. */
  _mark(word, ok, title) {
    const mark = el('span', `home-workshop-mark${ok ? ' is-ok' : ''}`);
    mark.title = title;
    mark.append(icon(ok ? 'ti-circle-check-filled' : 'ti-circle'), document.createTextNode(word));
    return mark;
  }

  _ssh() {
    if (this.ssh === undefined) return [this._note(ts('loading'))];
    if (this.ssh === null) return [this._note(ts('ssh.loadFailed'), 'is-warn')];
    const d = this.ssh;
    const lost = d.credentials_lost || [];
    const hosts = (d.hosts || []).map((h) => {
      const byPassword = h.auth === 'password';
      const credOk = byPassword ? !!h.has_password : !!h.has_key;
      const row = button('home-row home-workshop-host', null, () => {
        this._host = h.alias;
        this._go('sshHost');
      });
      row.dataset.sshOpen = h.alias;
      const text = el('span', 'home-row-label');
      text.appendChild(document.createTextNode(h.alias));
      text.appendChild(el('span', 'home-peers-sub', `${h.username}@${h.host}:${h.port}`));
      const marks = el('span', 'home-workshop-marks');
      marks.append(
        this._mark(ts(byPassword ? 'ssh.markPassword' : 'ssh.markKey'), credOk,
          ts(byPassword
            ? (h.has_password ? 'ssh.statusPasswordSet' : 'ssh.statusPasswordMissing')
            : (h.has_key ? 'ssh.statusKeyReady' : 'ssh.statusKeyMissing'))),
        this._mark(ts('ssh.markFingerprint'), !!h.pinned,
          ts(h.pinned ? 'ssh.statusPinned' : 'ssh.statusUnpinned')),
      );
      row.append(this._tile('ti-server'), text, marks, icon('ti-chevron-right', 'home-row-go'));
      return row;
    });
    return [
      this._menu([
        this._row({
          glyph: 'ti-terminal-2', label: ts('ssh.enable'), action: 'ssh-enabled',
          on: !!d.enabled, toggle: (next) => this._setSsh(next),
        }),
      ]),
      this._note(ts('ssh.hint')),
      lost.length
        ? this._warn('ti-alert-triangle', t('ssh.lostTitle'), ts('ssh.credentialsLost', { aliases: lost.join(', ') }))
        : null,
      this._sec(t('ssh.servers')),
      hosts.length ? this._menu(hosts) : this._note(ts('ssh.empty')),
      button('home-peers-big home-workshop-add', ts('ssh.addHost'), () => this._hostDialog()),
    ];
  }

  async _setSsh(enabled) {
    const before = this.ssh;
    this.ssh = { ...before, enabled };
    this.render();
    try {
      await api.updateSsh({ enabled: enabled ? '1' : '0' });
      showToast(ts(enabled ? 'ssh.on' : 'ssh.off'));
    } catch (e) {
      this.ssh = before;
      showToast(e.message || ts('saveError'), 'error');
      this.render();
    }
  }

  _sshHost() {
    const h = this._hostNow();
    if (!h) return [this._note(ts('loading'))];
    const byPassword = h.auth === 'password';
    const nodes = [];
    if (h.description) nodes.push(this._note(h.description));
    nodes.push(this._menu([
      this._row({ glyph: 'ti-server', label: ts('ssh.where'), value: `${h.username}@${h.host}:${h.port}` }),
    ]));
    /* La chiave pubblica resta a schermo finche' l'host esiste: incollarla in
       `authorized_keys` avviene su un'altra macchina, e mostrarla una volta
       sola costringerebbe a rigenerarla. Su un host a password non c'e'. */
    if (!byPassword) {
      const card = el('div', 'home-card home-workshop-key');
      if (h.public_key) {
        card.append(
          el('p', 'home-card-note', ts('ssh.publicKeyHint')),
          el('code', 'home-workshop-code', h.public_key),
          button('home-key-btn', ts('ssh.copy'),
            () => copyWithToast(h.public_key, { okKey: 'settings.ssh.copied' })),
        );
      } else {
        card.appendChild(el('p', 'home-card-note', ts('ssh.noKeyYet')));
      }
      nodes.push(card);
    }
    const verify = this._row({
      glyph: 'ti-fingerprint', label: ts('ssh.verify'), action: 'ssh-verify',
      sub: ts(h.pinned ? 'ssh.statusPinned' : 'ssh.statusUnpinned'), run: () => this._verify(h.alias, verify),
    });
    nodes.push(this._menu([
      byPassword ? null : this._row({
        glyph: 'ti-key', label: ts(h.has_key ? 'ssh.regenerateKey' : 'ssh.generateKey'), action: 'ssh-generate',
        sub: ts(h.has_key ? 'ssh.statusKeyReady' : 'ssh.statusKeyMissing'),
        run: () => this._generateKey(h.alias, !!h.has_key),
      }),
      verify,
      this._row({ glyph: 'ti-edit', label: ts('edit'), action: 'ssh-edit', run: () => this._hostDialog(h) }),
      this._row({
        glyph: 'ti-trash', kind: 'danger', label: i18n.t('common.delete'), action: 'ssh-delete',
        run: () => this._deleteHost(h.alias),
      }),
    ]));
    return nodes;
  }

  /* Le rotte SSH rispondono con un errore gia' scritto per l'utente: va
     mostrato com'e', non sostituito da un codice. */
  async _generateKey(alias, hasKey) {
    if (hasKey && !await confirmDialog(ts('ssh.regenerateConfirm', { alias }))) return;
    try {
      await api.generateSshKey(alias, { replace: hasKey });
      showToast(ts('ssh.statusKeyReady'));
      this._loadSsh();
    } catch (e) { showToast(e.message, 'error'); }
  }

  /* Legge l'impronta e la mette davanti all'utente: fin qui `known_hosts` non
     e' toccato. La guardia sulla pagina non e' cosmetica — «Accetta» scrive
     davvero, e la domanda non deve comparire sopra un'altra stanza. */
  async _verify(alias, row) {
    const here = () => this._open && this.view === 'sshHost' && this._host === alias;
    if (row) row.disabled = true;
    showToast(ts('ssh.verifying'));
    let probe;
    try {
      probe = (await api.probeSshHostKey(alias)).probe;
    } catch (e) {
      if (here()) showToast(e.message, 'error');
      return;
    } finally {
      if (row) row.disabled = false;
    }
    if (!here()) return;
    if (probe.already_accepted) {
      showToast(ts('ssh.alreadyAccepted'));
      this._loadSsh();
      return;
    }
    const accepted = probe.changed
      ? await this._confirmChangedKey(alias, probe)
      : await this._confirmNewKey(alias, probe);
    if (!here()) return;
    if (!accepted) {
      showToast(ts('ssh.verifyCancelled'), 'info');
      return;
    }
    try {
      await api.acceptSshHostKey(alias, probe.fingerprint, { replace: probe.changed });
      showToast(ts('ssh.accepted'));
      this._loadSsh();
    } catch (e) { showToast(e.message, 'error'); }
  }

  /* Con la password l'impronta conta di piu': una chiave la si presenta a un
     impostore senza dargli niente, una password gliela si consegna intera. */
  _passwordWarning(alias) {
    const host = (this.ssh?.hosts || []).find((h) => h.alias === alias);
    if (host?.auth !== 'password') return '';
    return `<p class="home-workshop-dialog-note">${escapeHtml(ts('ssh.fingerprintPasswordWarning'))}</p>`;
  }

  _print(text) {
    return `<code class="home-workshop-code">${escapeHtml(text || '—')}</code>`;
  }

  _confirmNewKey(alias, probe) {
    return detailDialog({
      title: ts('ssh.fingerprintTitle'),
      bodyHtml: `<p>${escapeHtml(ts('ssh.fingerprintIntro', { alias }))}</p>
        ${this._print(probe.fingerprint)}
        <p class="home-workshop-dialog-note">${escapeHtml(ts('ssh.fingerprintServerHint'))}</p>
        ${this._passwordWarning(alias)}`,
      actions: [
        { id: 'cancel', label: i18n.t('common.cancel') },
        { id: 'accept', label: ts('ssh.accept'), variant: 'primary' },
      ],
    }).then((choice) => choice === 'accept');
  }

  /* Un'impronta diversa da quella accettata puo' essere qualcuno in mezzo: le
     due stanno una sotto l'altra, e sostituire chiede una seconda conferma. */
  async _confirmChangedKey(alias, probe) {
    const choice = await detailDialog({
      title: ts('ssh.changedTitle'),
      bodyHtml: `<p>${escapeHtml(ts('ssh.changedWarning', { alias }))}</p>
        <p class="home-workshop-dialog-note">${escapeHtml(ts('ssh.changedOld'))}</p>
        ${this._print(probe.pinned_fingerprint)}
        <p class="home-workshop-dialog-note">${escapeHtml(ts('ssh.changedNew'))}</p>
        ${this._print(probe.fingerprint)}
        ${this._passwordWarning(alias)}`,
      actions: [
        { id: 'cancel', label: i18n.t('common.cancel') },
        { id: 'accept', label: ts('ssh.replace'), variant: 'primary' },
      ],
    });
    if (choice !== 'accept') return false;
    return confirmDialog(ts('ssh.replaceConfirm', { alias }));
  }

  async _deleteHost(alias) {
    if (!await confirmDialog(ts('ssh.deleteConfirm', { alias }))) return;
    try {
      await api.deleteSshHost(alias);
      showToast(ts('ssh.deleted'));
      if (this.view === 'sshHost' && this._host === alias) this.view = 'ssh';
      this._loadSsh();
    } catch (e) { showToast(e.message, 'error'); }
  }

  /* L'alias non si cambia: e' il nome del file di chiave e l'unica cosa che il
     modello passa agli strumenti SSH. La password non arriva mai in lettura
     (solo `has_password`): vuota, in modifica, vuol dire «tieni quella». */
  _hostDialog(existing = null) {
    const isEdit = Boolean(existing);
    const auth = existing?.auth === 'password' ? 'password' : 'key';
    const value = (field, fallback = '') => escapeHtml(String(existing?.[field] ?? fallback));
    const field = (id, label, input, hint = '') => `<div class="settings-field"${id === 'password' ? ` id="dlg-ssh-password-field" style="${auth === 'password' ? '' : 'display:none'}"` : ''}>
        <label class="settings-label" for="dlg-ssh-${id}">${escapeHtml(label)}</label>${input}
        ${hint ? `<span class="settings-field-hint">${escapeHtml(hint)}</span>` : ''}</div>`;
    const text = (id, placeholder = '', extra = '') => `<input type="text" class="settings-input" id="dlg-ssh-${id}"
      placeholder="${escapeHtml(placeholder)}" value="${value(id)}" autocomplete="off" autocapitalize="none" spellcheck="false" ${extra} />`;
    formDialog({
      id: 'ssh-host-dialog',
      title: ts(isEdit ? 'ssh.editHost' : 'ssh.addHost'),
      okText: i18n.t('common.save'),
      cancelText: i18n.t('common.cancel'),
      bodyHtml: [
        field('alias', ts('ssh.alias'), text('alias', ts('ssh.aliasPlaceholder'), isEdit ? 'readonly' : ''), ts('ssh.aliasHint')),
        field('host', ts('ssh.host'), text('host', ts('ssh.hostPlaceholder'))),
        field('port', ts('ssh.port'),
          `<input type="number" class="settings-input" id="dlg-ssh-port" value="${value('port', '22')}" />`),
        field('username', ts('ssh.username'), text('username', ts('ssh.usernamePlaceholder'))),
        field('description', ts('ssh.description'), text('description', ts('ssh.descriptionPlaceholder'))),
        field('auth', ts('ssh.auth'), `<select class="settings-select" id="dlg-ssh-auth">
            <option value="key" ${auth === 'key' ? 'selected' : ''}>${escapeHtml(ts('ssh.authKey'))}</option>
            <option value="password" ${auth === 'password' ? 'selected' : ''}>${escapeHtml(ts('ssh.authPassword'))}</option>
          </select>`, ts('ssh.authHint')),
        field('password', ts('ssh.password'), `<input type="password" class="settings-input" id="dlg-ssh-password"
            placeholder="${escapeHtml(ts('ssh.passwordPlaceholder'))}" autocomplete="off" data-lpignore="true" value="" />`,
        ts(existing?.has_password ? 'ssh.passwordKeepBlank' : 'ssh.passwordHint')),
      ].join(''),
      setup: (dialog) => {
        const authEl = dialog.querySelector('#dlg-ssh-auth');
        const passwordField = dialog.querySelector('#dlg-ssh-password-field');
        const passwordEl = dialog.querySelector('#dlg-ssh-password');
        /* Tornando a «chiave» il campo si svuota, non solo si nasconde. */
        authEl.addEventListener('change', () => {
          const byPassword = authEl.value === 'password';
          passwordField.style.display = byPassword ? '' : 'none';
          if (!byPassword) passwordEl.value = '';
        });
      },
      onOk: async (dialog) => {
        const read = (id) => dialog.querySelector(`#dlg-ssh-${id}`);
        const params = {
          alias: read('alias').value.trim(),
          host: read('host').value.trim(),
          port: read('port').value.trim() || '22',
          username: read('username').value.trim(),
          description: read('description').value.trim(),
          auth: read('auth').value,
        };
        if (!params.alias || !params.host || !params.username) {
          showToast(ts('ssh.fieldsRequired'), 'error');
          return undefined;
        }
        if (params.auth === 'password') {
          /* Niente `trim()`: gli spazi in una password sono contenuto. */
          const typed = read('password').value;
          if (!typed && !existing?.has_password) {
            showToast(ts('ssh.passwordRequired'), 'error');
            return undefined;
          }
          if (typed) params.password = typed;
        }
        try {
          await rpc.saveSshHost(params);
        } catch (e) {
          showToast(e.message, 'error');
          return undefined;
        }
        showToast(ts('saved'));
        this._loadSsh();
        return true;
      },
    });
  }

  /* ── Rete di casa ────────────────────────────────────────────────────── */

  _network() {
    const entries = this.data?.home_network?.entries || [];
    const rows = entries.map((e) => {
      const row = el('div', 'home-row');
      const text = el('span', 'home-row-label');
      text.appendChild(document.createTextNode(e.name || e.address));
      const sub = [e.name ? e.address : '', e.single ? '' : ts('homeNet.range')].filter(Boolean).join(' · ');
      if (sub) text.appendChild(el('span', 'home-peers-sub', sub));
      if (e.phone) text.appendChild(el('span', 'home-peers-sub', ts('homeNet.phoneClosed')));
      const remove = button('home-workshop-remove', null, () => this._net('remove', { entry: e.entry }));
      remove.dataset.netRemove = e.entry;
      remove.setAttribute('aria-label', ts('homeNet.remove', { name: e.name || e.address }));
      remove.appendChild(icon('ti-trash'));
      row.append(this._tile('ti-device-desktop'), text, remove);
      return row;
    });
    const form = el('div', 'home-card home-peers-form home-workshop-form');
    const input = (id, label, placeholder, numeric = false) => {
      const wrap = el('label', 'home-peers-field');
      wrap.appendChild(el('span', 'home-peers-field-label', label));
      const node = el('input', 'home-rules home-peers-input');
      node.type = 'text';
      node.id = id;
      node.placeholder = placeholder;
      node.autocomplete = 'off';
      node.autocapitalize = 'none';
      node.spellcheck = false;
      if (numeric) node.inputMode = 'decimal';
      else node.maxLength = 40;
      wrap.appendChild(node);
      return wrap;
    };
    form.append(
      input('home-workshop-net-name', ts('homeNet.name'), ts('homeNet.namePlaceholder')),
      input('home-workshop-net-address', ts('homeNet.address'), '192.168.1.20', true),
    );
    const add = button('home-peers-big home-workshop-add', ts('homeNet.add'), () => {
      const address = form.querySelector('#home-workshop-net-address').value.trim();
      const name = form.querySelector('#home-workshop-net-name').value;
      if (address) this._net('add', { address, name });
    });
    return [
      this._note(ts('homeNet.hint', { name: this.botName() })),
      rows.length ? this._menu(rows) : this._note(ts('homeNet.empty')),
      this._sec(t('network.add')),
      form,
      add,
    ];
  }

  async _net(method, params) {
    try {
      const res = await rpc.network(method, params);
      if (this.data) this.data.home_network = res.home_network;
      showToast(ts(method === 'add' ? 'homeNet.added' : 'homeNet.removed'));
      if (this.view === 'network') this.render();
    } catch (e) {
      const why = NET_ERRORS.includes(e?.message) ? e.message : null;
      showToast(ts(why ? `homeNet.error.${why}` : 'saveError'), 'error');
    }
  }

  /* ── Attivita' in background ─────────────────────────────────────────── */

  _background() {
    const power = this.data?.power || {};
    const current = power.keep_awake || 'turns';
    const modes = power.modes || KEEP_AWAKE_MODES;
    const nodes = [];
    /* L'esenzione dice ad Android di non strozzare Jenny. Fuori dal guscio
       Android non c'e' niente da chiedere, e la scheda non compare. */
    if (batteryExemptionSupported()) {
      const card = el('div', 'home-card home-workshop-panel is-battery');
      nodes.push(card);
      this._widget = new BatteryExemptionCard(card, { tone: 'notice', grantedKey: 'settings.battery.granted' });
      queueMicrotask(() => this._widget?.render?.());
    }
    /* Il costo della scelta sta sotto e segue la selezione: e' quel che si
       sta valutando, e nel nome breve del tasto non ci sta. */
    nodes.push(this._sec(ts('battery.keepAwakeTitle')));
    const seg = el('div', 'home-seg home-workshop-seg');
    seg.setAttribute('role', 'radiogroup');
    seg.setAttribute('aria-label', ts('battery.keepAwakeTitle'));
    const cost = this._note(i18n.tOr(`settings.battery.keepAwakeCost.${current}`, ''));
    let saved = current;
    const show = (mode) => {
      cost.textContent = i18n.tOr(`settings.battery.keepAwakeCost.${mode}`, '');
      for (const b of seg.children) {
        const its = b.dataset.keepAwake === mode;
        b.classList.toggle('is-on', its);
        b.setAttribute('aria-checked', its ? 'true' : 'false');
      }
    };
    for (const id of modes) {
      const b = button('home-seg-btn', ts(`battery.keepAwakeShort.${id}`), async () => {
        if (id === saved) return;
        show(id);
        try {
          await api.updatePower({ keep_awake: id });
          saved = id;
          if (this.data) this.data.power = { ...(this.data.power || {}), keep_awake: id };
          showToast(ts('battery.keepAwakeSaved'));
        } catch {
          show(saved);
          showToast(ts('saveError'), 'error');
        }
      });
      b.dataset.keepAwake = id;
      b.setAttribute('role', 'radio');
      b.title = ts(`battery.keepAwake.${id}`);
      seg.appendChild(b);
    }
    show(current);
    nodes.push(seg, cost, this._note(ts('battery.keepAwakeRestart')));
    const diag = el('div', 'home-workshop-diag');
    nodes.push(diag);
    this._loadDiagnostics(diag);
    return nodes;
  }

  /* «Sta girando o no?»: un gateway ucciso dal gestore energetico non lascia
     niente dietro di se', solo promemoria che smettono di arrivare. Chiamata a
     parte: interroga Android, e va riletta al ritorno da una schermata di sistema. */
  async _loadDiagnostics(box) {
    let diag = null;
    try {
      diag = await api.getPowerDiagnostics();
    } catch {
      if (box.isConnected) box.replaceChildren(this._note(ts('battery.diagUnavailable')));
      return;
    }
    if (!box.isConnected) return;
    /* Fuori da Android i tre valori non significano niente. */
    if (!diag?.android) {
      box.replaceChildren();
      return;
    }
    const native = window.JennyNative;
    const yesNo = (ok) => ts(ok ? 'battery.diagYes' : 'battery.diagNo');
    const state = (key, ok) => this._row({
      glyph: ok ? 'ti-check' : 'ti-x', kind: ok ? 'plain' : 'danger', label: ts(`battery.${key}`), value: yesNo(ok),
    });
    const nodes = [
      this._sec(ts('battery.diagTitle')),
      this._menu([
        state('diagExempt', diag.battery_exempt),
        state('diagExactAlarms', diag.exact_alarms),
        state('diagWakelock', diag.wakelock_held),
      ]),
    ];
    /* Le sveglie precise Android non le concede da se': senza, cron e
       promemoria arrivano con minuti di ritardo. Solo quando mancano. */
    if (diag.exact_alarms === false && typeof native?.requestExactAlarmPermission === 'function') {
      nodes.push(this._warn('ti-alarm', ts('battery.exactAlarmsHint'), ts('battery.exactAlarmsRestart'),
        ts('battery.exactAlarmsButton'), async () => {
          let opened = false;
          try { opened = !!(await native.requestExactAlarmPermission()); } catch { opened = false; }
          if (!opened) showToast(ts('battery.exactAlarmsFailed'), 'error');
        }));
    }
    const gaps = Array.isArray(diag.gaps) ? diag.gaps : [];
    nodes.push(this._sec(ts('battery.gapsTitle')));
    nodes.push(gaps.length
      ? this._menu(gaps.map((g) => this._row({
        glyph: 'ti-moon', label: gapDuration(g.duration_ms), value: this._gapWhen(g.start_ms),
      })))
      : this._note(ts('battery.gapsEmpty')));
    nodes.push(this._note(ts('battery.gapsHint', { minutes: diag.gap_warning_min })));
    /* L'unica cosa che solo l'utente puo' fare, e solo con un buco davvero
       registrato: senza prove sarebbe un avviso che si impara a ignorare. */
    if (gaps.length) nodes.push(this._oem(native));
    box.replaceChildren(...nodes);
  }

  _gapWhen(startMs) {
    const at = new Date(Number(startMs) || 0);
    const near = dayAndTime(at);
    if (near) return near;
    return ts('battery.gapOn', {
      date: at.toLocaleDateString(i18n.locale, { day: 'numeric', month: 'short' }),
      time: at.toLocaleTimeString(i18n.locale, { hour: '2-digit', minute: '2-digit' }),
    });
  }

  _oem(native) {
    let brand = '';
    try { brand = String(native?.deviceManufacturer?.() || ''); } catch { brand = ''; }
    /* Lo slug di dontkillmyapp.com: `Build.MANUFACTURER` e' testo libero. */
    const slug = brand.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
    const card = this._warn('ti-alert-triangle', ts('battery.oemHint'), '',
      typeof native?.openBatterySettings === 'function' ? ts('battery.oemButton') : null, async () => {
        let opened = false;
        try { opened = !!(await native.openBatterySettings()); } catch { opened = false; }
        if (!opened) showToast(ts('battery.oemOpenFailed'), 'error');
      });
    /* Un link vero: la WebView porta fuori le navigazioni esterne. */
    const link = el('a', 'home-workshop-link', ts('battery.oemLink', { brand: brand || ts('battery.oemUnknownBrand') }));
    link.href = `https://dontkillmyapp.com/${slug ? encodeURIComponent(slug) : ''}`;
    link.target = '_blank';
    link.rel = 'noopener';
    card.querySelector('.home-peers-warn-text').appendChild(link);
    return card;
  }
}
