/** «File», nella stanza dell'officina: la cartella di Jenny, da guardare e,
 *  per un testo, da correggere a mano.
 *
 *  Due pagine di `home-workshop.js`: l'elenco di una cartella e un file aperto.
 *  Le rotte sono `/api/workspace/*` e gli RPC `workspace.*`. Non c'e' un
 *  editor coi colori: un testo si apre in lettura, e «Modifica» lo mette in un
 *  campo semplice con Annulla e Salva.
 *
 *  I gesti stanno tutti nell'elenco: il «⋮» di una riga apre un foglio con
 *  Rinomina ed Elimina, e «Nuova cartella» e' l'ultima riga delle cartelle. Non
 *  c'e' «duplica», ne' «sposta», ne' una scelta di piu' file. Una cartella che
 *  e' un quaderno, o che ne contiene (`held`), da qui non si tocca: la sua chat
 *  vive altrove, e il foglio lo dice.
 *
 *  I file di servizio (`internal`, fra cui la configurazione) non si elencano.
 *  Un'immagine o un file che non e' testo va all'app
 *  di sistema, dal ponte nativo.
 */

import { api } from './shared/api-client.js';
import { confirmDialog, formDialog } from './shared/dialog.js';
import { button, el, icon } from './shared/dom.js';
import { i18n } from './shared/i18n.js';
import { copyWithToast } from './shared/reply.js';
import { rpc } from './shared/rpc-client.js';
import { closeActionSheet, openActionSheet, sheetHead, sheetRow } from './shared/sheet.js';
import { escapeHtml, getFileExtension, showToast, sizeText } from './shared/utils.js';
import { dayAndTime } from './shared/when.js';

const t = (key, params) => i18n.t(`home.workshopRoom.files.${key}`, params);

/* Quel che non e' testo: non si prova nemmeno a leggerlo. */
const NOT_TEXT = new Set([
  'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'ico', 'heic', 'heif', 'avif',
  'mp3', 'ogg', 'wav', 'm4a', 'flac', 'opus', 'aac',
  'mp4', 'mkv', 'webm', 'avi', 'mov', '3gp',
  'pdf', 'zip', 'gz', 'tar', 'bz2', 'xz', '7z', 'rar', 'jar',
  'apk', 'so', 'db', 'sqlite', 'sqlite3',
  'woff', 'woff2', 'ttf', 'otf', 'eot',
  'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'odt', 'ods', 'odp',
  'jbk',
]);
const PICTURES = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'ico', 'heic', 'heif', 'avif']);

function glyphFor(item) {
  if (item.type === 'directory') return 'ti-folder';
  const ext = getFileExtension(item.name);
  if (PICTURES.has(ext)) return 'ti-photo';
  return NOT_TEXT.has(ext) ? 'ti-file' : 'ti-file-text';
}

/** La cartella sopra; `null` dalla radice. */
export function parentOf(path) {
  if (!path) return null;
  const cut = path.lastIndexOf('/');
  return cut < 0 ? '' : path.slice(0, cut);
}

/** Cartelle sopra, file sotto, ognuno in ordine di nome; via i file di servizio. */
export function shownItems(items) {
  const list = (items || []).filter((i) => !i.internal);
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' });
  return [
    ...list.filter((i) => i.type === 'directory').sort(byName),
    ...list.filter((i) => i.type !== 'directory').sort(byName),
  ];
}

export class WorkshopFiles {
  /** @param room  la stanza: `render()`, `showFiles()`, `showFile()`, `_note()`. */
  constructor(room) {
    this.room = room;
    this.path = '';
    this.items = null;
    this.failed = false;
    /** Il file aperto: `{ path, name, content }`. `content` e' anche la base
     *  del prossimo salvataggio: quel che c'era sul disco quando l'hai letto. */
    this.file = null;
    this.editing = false;
    this.draft = '';
    this._gen = 0;
  }

  get dirty() {
    return this.editing && this.file && this.draft !== this.file.content;
  }

  /** Dalla radice, come ogni volta che si entra. */
  enter() {
    this.file = null;
    this.editing = false;
    return this.go('');
  }

  async go(path) {
    const gen = ++this._gen;
    this.path = path;
    this.items = null;
    this.failed = false;
    this.room.showFiles();
    try {
      const data = await api.listWorkspace(path);
      if (gen !== this._gen) return;
      this.items = shownItems(data.items);
    } catch {
      if (gen !== this._gen) return;
      this.items = [];
      this.failed = true;
    }
    if (this.room.view === 'files') this.room.render();
  }

  /** Un passo indietro dentro i file; falso dalla radice. */
  up() {
    const parent = parentOf(this.path);
    if (parent === null) return false;
    this.go(parent);
    return true;
  }

  /** Lascia il file aperto: con un testo modificato e non salvato, prima
   *  chiede. Falso se l'utente resta. Ogni strada che porta via dal file passa
   *  di qui — Indietro, le briciole, la radice del percorso, un'altra stanza:
   *  una guardia per strada e' una guardia che la strada dopo non avra'. */
  async leave() {
    if (this.dirty && !(await confirmDialog(i18n.t('workspace.discardConfirm')))) return false;
    this.file = null;
    this.editing = false;
    return true;
  }

  /** Chiude il file e torna alla sua cartella. */
  async closeFile() {
    if (await this.leave()) this.room.showFiles();
  }

  async open(item) {
    const path = this.path ? `${this.path}/${item.name}` : item.name;
    if (item.type === 'directory') {
      this.go(path);
      return;
    }
    if (NOT_TEXT.has(getFileExtension(item.name))) {
      this._outside(path);
      return;
    }
    const gen = ++this._gen;
    let data;
    try {
      data = await api.readWorkspaceFile(path);
    } catch (err) {
      if (gen !== this._gen) return;
      /* 415: il server l'ha guardato dentro e non e' testo. */
      if (err.status === 415) this._outside(path);
      else showToast(t('readFailed'), 'error');
      return;
    }
    if (gen !== this._gen) return;
    this.file = { path, name: item.name, content: String(data.content ?? '') };
    this.editing = false;
    this.room.showFile();
  }

  async _native(method, path) {
    const bridge = window.JennyNative;
    if (!bridge || typeof bridge[method] !== 'function') return false;
    try {
      return !!(await bridge[method](path));
    } catch {
      return false;
    }
  }

  async _outside(path) {
    if (!(await this._native('openFile', path))) showToast(t('cantOpen'), 'error');
  }

  async share() {
    if (!this.file) return;
    if (!(await this._native('shareFile', this.file.path))) showToast(i18n.t('workspace.actionFailed'), 'error');
  }

  edit() {
    if (!this.file) return;
    this.editing = true;
    this.draft = this.file.content;
    this.room.render();
  }

  async cancelEdit() {
    if (this.dirty && !(await confirmDialog(i18n.t('workspace.discardConfirm')))) return;
    this.editing = false;
    this.room.render();
  }

  async save(saveBtn) {
    const file = this.file;
    if (!file || !this.dirty) return;
    const content = this.draft;
    if (saveBtn) saveBtn.disabled = true;
    try {
      /* `base` e' il testo letto: se nel frattempo l'ha cambiato lei, il
         server risponde `conflict` e non scrive niente. */
      const result = await rpc.writeWorkspaceFile(file.path, content, file.content);
      if (this.file !== file) return;
      file.content = typeof result?.content === 'string' ? result.content : content;
      /* Quel che hai scritto mentre salvava non e' salvato: resta aperto. */
      if (this.draft !== content) {
        if (saveBtn) saveBtn.disabled = false;
        return;
      }
      this.editing = false;
      showToast(t('saved'), 'success');
      this.room.render();
    } catch (err) {
      if (saveBtn) saveBtn.disabled = false;
      const key = { conflict: 'workspace.changedOnDisk', plan_running: 'workspace.planRunning' }[err?.code];
      showToast(key ? i18n.t(key) : t('saveFailed'), 'error');
    }
  }

  /* ── Disegno ─────────────────────────────────────────────────────────── */

  /** Le briciole: dove sei, e ogni cartella sopra e' un tasto che ci torna. */
  _crumbs(fileName = '') {
    const bar = el('div', 'home-workshop-crumbs');
    bar.appendChild(icon('ti-folder'));
    const parts = this.path ? this.path.split('/') : [];
    const crumb = (label, path, here) => {
      if (here) return el('b', null, label);
      const b = button('home-workshop-crumb', label, async () => {
        if (await this.leave()) this.go(path);
      });
      b.dataset.filesCrumb = path;
      return b;
    };
    bar.appendChild(crumb(t('root'), '', !parts.length && !fileName));
    parts.forEach((name, i) => {
      bar.append(el('span', 'home-workshop-crumb-sep', '›'),
        crumb(name, parts.slice(0, i + 1).join('/'), i === parts.length - 1 && !fileName));
    });
    if (fileName) bar.append(el('span', 'home-workshop-crumb-sep', '›'), el('b', null, fileName));
    return bar;
  }

  _sub(item) {
    const when = item.modified ? dayAndTime(item.modified * 1000) : '';
    if (item.type === 'directory') return when;
    return [sizeText(item.size, i18n.locale), when].filter(Boolean).join(' · ');
  }

  /** Una riga: il tasto che apre, e accanto il «⋮» dei gesti. Due tasti
   *  fratelli, non uno dentro l'altro. */
  _row(item) {
    const line = el('div', 'home-workshop-file-line');
    const row = button('home-row home-workshop-file', null, () => this.open(item));
    row.dataset.filesItem = item.name;
    const tile = el('span', 'home-peers-tile is-plain');
    tile.appendChild(icon(glyphFor(item)));
    const text = el('span', 'home-row-label');
    text.appendChild(document.createTextNode(item.name));
    const sub = this._sub(item);
    if (sub) text.appendChild(el('span', 'home-peers-sub', sub));
    row.append(tile, text);
    const more = button('home-workshop-file-more', null, () => this._more(item));
    more.dataset.filesMore = item.name;
    more.setAttribute('aria-label', t('more', { name: item.name }));
    more.appendChild(icon('ti-dots-vertical'));
    line.append(row, more);
    return line;
  }

  _newFolderRow() {
    const row = button('home-row home-workshop-file home-workshop-file-new', null, () => this.newFolder());
    row.dataset.files = 'new-folder';
    const tile = el('span', 'home-peers-tile is-plain');
    tile.appendChild(icon('ti-folder-plus'));
    row.append(tile, el('span', 'home-row-label', t('newFolder')));
    return row;
  }

  _childPath(name) {
    return this.path ? `${this.path}/${name}` : name;
  }

  /** Il nome scritto dall'utente, o perche' non va: vuoto, con una barra (qui
   *  si rinomina, non si sposta), o gia' di un altro in questa cartella. */
  _nameProblem(name, except = '') {
    if (!name || name === '.' || name === '..') return t('nameEmpty');
    if (name.includes('/') || name.includes('\\')) return t('nameSlash');
    const lower = name.toLowerCase();
    const taken = (this.items || []).some((i) => i.name !== except && i.name.toLowerCase() === lower);
    return taken ? t('nameTaken') : '';
  }

  /** Il foglio con un campo solo: lo stesso per «Rinomina» e «Nuova cartella».
   *  `run(name)` fa il lavoro; un suo errore con `name_taken` si dice sotto il
   *  campo, come quelli trovati qui. */
  _askName({ title, hint = '', value = '', okText, except = '', run }) {
    return formDialog({
      id: 'home-files-name-dialog',
      title,
      okText,
      cancelText: i18n.t('common.cancel'),
      bodyHtml: `${hint ? `<p class="oc-dialog-hint">${escapeHtml(hint)}</p>` : ''}
        <input type="text" class="settings-input" id="home-files-name" value="${escapeHtml(value)}"
          aria-label="${escapeHtml(title)}" autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" />
        <p class="oc-dialog-error" id="home-files-name-error" role="alert" hidden></p>`,
      setup: (dialog) => {
        const input = dialog.querySelector('#home-files-name');
        input.addEventListener('input', () => { dialog.querySelector('#home-files-name-error').hidden = true; });
        input.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') dialog.querySelector('[data-form-ok]').click();
        });
      },
      onOk: async (dialog) => {
        const input = dialog.querySelector('#home-files-name');
        const error = dialog.querySelector('#home-files-name-error');
        const say = (text) => {
          error.textContent = text;
          error.hidden = false;
          input.focus();
          return undefined;
        };
        const name = input.value.trim();
        if (except && name === except) return true;
        const problem = this._nameProblem(name, except);
        if (problem) return say(problem);
        try {
          await run(name);
          return true;
        } catch (err) {
          if (err?.code === 'name_taken') return say(t('nameTaken'));
          showToast(t('gestureFailed'), 'error');
          return undefined;
        }
      },
    });
  }

  /** Il foglio di una riga. Per un quaderno, o una cartella che ne contiene,
   *  una frase al posto dei due tasti: il server li rifiuterebbe. */
  _more(item) {
    const sheet = document.getElementById('home-workshop-sheet');
    if (!sheet) return;
    const close = () => closeActionSheet(sheet);
    const rows = item.held
      ? [el('p', 'home-plan-sheet-sub home-workshop-file-held', t('held'))]
      : [
        sheetRow('ti-pencil', t('rename'), '', '', () => { close(); this.rename(item); }, { filesDo: 'rename' }),
        sheetRow('ti-trash', t('delete'), '', 'is-danger', () => { close(); this.remove(item); }, { filesDo: 'delete' }),
      ];
    openActionSheet(sheet, {
      children: [...sheetHead(item.name, this._sub(item)), ...rows],
      closeLabel: i18n.t('common.close'), onClose: close,
    });
  }

  /** Cambia il nome, nella stessa cartella. */
  async rename(item) {
    const done = await this._askName({
      title: t('rename'), value: item.name, okText: t('rename'), except: item.name,
      run: (name) => rpc.renameWorkspace(this._childPath(item.name), this._childPath(name)),
    });
    if (done) await this.go(this.path);
  }

  /** Elimina, sempre dopo aver chiesto. Di una cartella la domanda dice quante
   *  cose ha dentro: e' il momento in cui serve saperlo. Da qui non si annulla. */
  async remove(item) {
    const path = this._childPath(item.name);
    let message = t('deleteFile', { name: item.name });
    if (item.type === 'directory') {
      let count = null;
      try {
        count = shownItems((await api.listWorkspace(path)).items).length;
      } catch { /* la domanda resta, senza il conto */ }
      message = count === 0 ? t('deleteEmptyFolder', { name: item.name })
        : count === null ? t('deleteFolder', { name: item.name })
          : t('deleteFullFolder', { name: item.name, count });
    }
    if (!(await confirmDialog(message, t('delete'), undefined, { danger: true }))) return;
    try {
      await rpc.deleteWorkspace(path);
    } catch (err) {
      showToast(t(err?.code === 'forbidden' ? 'deleteRefused' : 'gestureFailed'), 'error');
      return;
    }
    await this.go(this.path);
  }

  async newFolder() {
    const done = await this._askName({
      title: t('newFolder'), okText: t('create'),
      hint: t('newFolderIn', { path: [t('root'), ...this.path.split('/').filter(Boolean)].join(' › ') }),
      run: (name) => api.createWorkspaceFolder(this._childPath(name)),
    });
    if (done) await this.go(this.path);
  }

  listPage() {
    const nodes = [this._crumbs()];
    if (this.items === null) {
      nodes.push(this.room._note(i18n.t('common.loading')));
      return nodes;
    }
    if (this.failed) {
      nodes.push(this.room._note(t('listFailed')));
      return nodes;
    }
    if (!this.items.length) nodes.push(this.room._note(t('empty')));
    const dirs = this.items.filter((i) => i.type === 'directory');
    const files = this.items.filter((i) => i.type !== 'directory');
    /* «Nuova cartella» chiude il gruppo delle cartelle, e c'e' anche quando
       non ce n'e' nessuna: una cartella vuota e' dove serve di piu'. */
    for (const group of [[...dirs.map((item) => this._row(item)), this._newFolderRow()],
      files.map((item) => this._row(item))]) {
      if (!group.length) continue;
      const menu = el('div', 'home-rows home-peers-menu home-workshop-menu');
      menu.append(...group);
      nodes.push(menu);
    }
    if (!this.path) nodes.push(this.room._note(t('rootNote')));
    return nodes;
  }

  filePage() {
    const file = this.file;
    if (!file) return this.listPage();
    /* I tasti stanno sopra il testo, piccoli, e il testo prende il resto dello
       schermo. Sotto finirebbero dietro Jenny, che si prende i tocchi. */
    const nodes = [this._crumbs(file.name)];
    const btns = el('div', 'home-workshop-keys');
    const key = (name, label, run, main = false) => {
      const b = button(`home-key-btn home-workshop-file-key${main ? ' is-main' : ''}`, label, run);
      b.dataset.files = name;
      return b;
    };
    if (this.editing) {
      const area = el('textarea', 'home-workshop-edit');
      area.value = this.draft;
      area.spellcheck = false;
      area.setAttribute('autocapitalize', 'none');
      area.setAttribute('autocorrect', 'off');
      area.setAttribute('aria-label', file.name);
      const save = key('save', i18n.t('common.save'), () => this.save(save), true);
      save.disabled = !this.dirty;
      area.addEventListener('input', () => {
        this.draft = area.value;
        save.disabled = !this.dirty;
      });
      btns.append(save, key('cancel', i18n.t('common.cancel'), () => this.cancelEdit()));
      nodes.push(btns, area);
      return nodes;
    }
    /* Scorre l'involucro, non la scheda: un file corto resta alto quanto il
       suo testo, e di uno lungo le ultime righe salgono sopra Jenny. */
    const reader = el('div', 'home-workshop-reader');
    const view = el('pre', 'home-workshop-view');
    view.textContent = file.content;
    reader.appendChild(view);
    btns.append(
      key('edit', t('edit'), () => this.edit(), true),
      key('copy', t('copy'), () => copyWithToast(file.content)),
      key('share', i18n.t('workspace.share'), () => this.share()),
    );
    nodes.push(btns, reader);
    return nodes;
  }
}
