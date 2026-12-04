/** La casa — «Guarda»: i passi di una mini-me, uno per riga, mentre lavora.
 *
 *  La bolla di lavoro (`home-work.js`) dice chi lavora e cosa fa in una parola.
 *  Questo e' il cassetto che si apre dal suo tasto: che strumento ha usato e su
 *  cosa, quanto ha trovato, quanto ci ha messo; l'ultima riga e' quel che sta
 *  facendo adesso. Fino al 04/12/2026 lo mostrava l'officina, in una finestra.
 *
 *  **Si vede cosa fa, non cosa legge.** Le righe le scrive il telefono
 *  (`agent/subagent_activity.py`), in inglese e senza mai il contenuto di un
 *  file, di una pagina o del codice: qui si mostrano come arrivano.
 *
 *  **Da dove vengono.** Il gateway spinge i frame `subagent_activity` solo a chi
 *  guarda: aprendo si manda `subagent_watch`, chiudendo `subagent_unwatch`, e a
 *  cassetto chiuso il costo sul server e' zero. L'accumulo, l'unione per `seq`
 *  e le righe (inizio e fine di uno strumento in una riga sola, un ragionamento
 *  che si aggiorna sul posto) sono di `shared/subagent-policy.js`. Un buco
 *  dichiarato dal server si rilegge una volta da `/api/subagents/{id}/activity`;
 *  dopo una caduta del filo si riparte dall'ultimo passo ricevuto.
 */

import { button, el, icon } from './shared/dom.js';
import { i18n } from './shared/i18n.js';
import { closeActionSheet, openActionSheet, sheetHead } from './shared/sheet.js';
import {
  saActivityFrame, saActivityIngest, saActivityInit, saActivityRows,
} from './shared/subagent-policy.js';
import { familyOf } from './home-activity.js';

const t = (key, params) => i18n.t(`home.work.watch.${key}`, params);

/* Le icone per famiglia di strumento: le stesse famiglie della riga «Legge»,
   «Cerca», «Scrive» sotto la chat. */
const GLYPH = {
  think: 'ti-brain', read: 'ti-file-text', search: 'ti-search', write: 'ti-pencil',
  out: 'ti-world', run: 'ti-terminal-2', delegate: 'ti-users', busy: 'ti-point',
};
const KIND_GLYPH = {
  thinking: 'ti-brain', error: 'ti-alert-circle', result: 'ti-check', message_in: 'ti-message-2',
};
/* Rumore: un giro del modello e un cambio di fase non sono un passo. */
const HIDDEN_KINDS = new Set(['iteration', 'phase']);

/** «0.4 s», «12 s», «2 min 5 s»: quanto e' durato un passo. Sotto il ventesimo
 *  di secondo niente: «0.0 s» accanto a un file letto e' rumore. */
export function stepTime(ms) {
  if (!Number.isFinite(ms) || ms === null || ms < 50) return '';
  if (ms < 10_000) return `${(ms / 1000).toFixed(1)} s`;
  if (ms < 60_000) return `${Math.round(ms / 1000)} s`;
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`;
}

export class WorkWatch {
  /**
   * @param deps
   *   sheet            il `<dialog>` del cassetto
   *   helpers()        le mini-me al lavoro adesso (lo snapshot della bolla)
   *   watch(id, since) / unwatch(id)   i due messaggi sul filo; falso a filo chiuso
   *   fetchActivity(id, since)         la rilettura di un buco
   *   onStop(id)       apre «Fermala»
   */
  constructor(deps = {}) {
    this.deps = deps;
    this.sheet = deps.sheet || null;
    this.taskId = null;
    this.label = '';
    this.state = null;
    this.stale = false;
    this._resync = 0;
    this.sheet?.addEventListener('close', () => this._left());
  }

  get isOpen() {
    return Boolean(this.taskId && this.sheet?.open);
  }

  /** Apre il cassetto su una mini-me; `null` o sconosciuta = la prima al lavoro. */
  open(taskId = null) {
    const helpers = this._helpers();
    const entry = helpers.find((e) => e.task_id === taskId) || helpers[0];
    if (!entry || !this.sheet) return false;
    this._watch(entry);
    this._draw();
    return true;
  }

  close() {
    closeActionSheet(this.sheet);
  }

  /** Lo snapshot delle mini-me e' cambiato: la testa e i nomi si ridisegnano. */
  helpersChanged() {
    if (this.isOpen) this._draw();
  }

  /** Un frame dal filo: i passi, o l'avviso che il gateway non ci manda piu' niente. */
  handleFrame(msg) {
    if (!this.taskId || String(msg?.task_id || '') !== this.taskId) return;
    if (msg.event === 'subagent_unwatched') {
      if (msg.reason === 'watch_limit') {
        this.stale = true;
        this._draw();
      }
      return;
    }
    if (msg.event !== 'subagent_activity') return;
    const out = saActivityFrame(this.state, msg);
    if (!out.applied) return;
    this.state = out.state;
    if (out.resyncFrom !== null) this._fill(out.resyncFrom);
    this._draw();
  }

  /** Il filo e' tornato: il gateway ha dimenticato chi guardava. */
  wireOpened() {
    if (this.isOpen) this.deps.watch?.(this.taskId, this.state?.cursor || 0);
  }

  _helpers() {
    const list = this.deps.helpers?.();
    return Array.isArray(list) ? list : [];
  }

  _watch(entry) {
    if (this.taskId && this.taskId !== entry.task_id) this.deps.unwatch?.(this.taskId);
    this.taskId = String(entry.task_id);
    this.label = String(entry.label || '').trim();
    this.state = saActivityInit(this.taskId);
    this.stale = false;
    this._resync += 1;
    this.deps.watch?.(this.taskId, 0);
  }

  _left() {
    if (!this.taskId) return;
    this.deps.unwatch?.(this.taskId);
    this.taskId = null;
    this.state = null;
    this._resync += 1;
  }

  /* Il server ha detto che manca qualcosa: si rilegge da prima del buco, una
     volta. Se intanto si e' passati a un'altra mini-me la risposta si butta. */
  async _fill(since) {
    if (!this.deps.fetchActivity) return;
    const token = this._resync;
    const taskId = this.taskId;
    let payload;
    try {
      payload = await this.deps.fetchActivity(taskId, since);
    } catch {
      return;
    }
    if (token !== this._resync || taskId !== this.taskId) return;
    this.state = saActivityIngest(this.state, payload).state;
    this._draw();
  }

  /* `working` falso = lei ha finito: un passo rimasto senza la sua fine non e'
     piu' «ora», e non si accende. */
  _row(row, working) {
    const bad = !row.pending && row.status && row.status !== 'ok';
    const now = row.pending && working;
    const line = el('li', `home-watch-step${now ? ' is-now' : ''}${bad ? ' is-bad' : ''}`);
    const glyph = KIND_GLYPH[row.kind] || GLYPH[familyOf(row.name || '')] || GLYPH.busy;
    const text = el('span', 'home-watch-what');
    text.appendChild(document.createTextNode(row.summary || row.name || row.kind));
    if (row.outcome) text.appendChild(el('span', 'home-watch-found', row.outcome));
    line.append(icon(glyph), text,
      el('span', 'home-watch-time', now && row.kind !== 'thinking' ? t('now') : stepTime(row.durationMs)));
    return line;
  }

  _draw() {
    if (!this.taskId || !this.sheet) return;
    const helpers = this._helpers();
    const entry = helpers.find((e) => e.task_id === this.taskId);
    if (entry) this.label = String(entry.label || '').trim() || this.label;
    const view = saActivityRows(this.state);
    const rows = view.rows.filter((row) => !HIDDEN_KINDS.has(row.kind));

    const old = this.sheet.querySelector('.home-watch-steps');
    const oldTop = old ? old.scrollTop : 0;
    const pinned = !old || old.scrollHeight - oldTop - old.clientHeight < 24;

    const list = el('ol', 'home-watch-steps');
    if (view.headMissing > 0 || view.trimmed) list.appendChild(el('li', 'home-watch-gap', t('missing')));
    if (!rows.length) list.appendChild(el('li', 'home-watch-empty', t(entry ? 'waiting' : 'nothing')));
    for (const row of rows) list.appendChild(this._row(row, Boolean(entry)));

    const children = [...sheetHead(this.label || i18n.t('home.work.title.helperUnnamed'),
      t(entry ? 'running' : 'ended'))];
    if (helpers.length > 1) {
      const names = el('div', 'home-watch-names');
      for (const other of helpers) {
        const on = other.task_id === this.taskId;
        const name = button(`home-key-btn${on ? ' is-on' : ''}`,
          String(other.label || '').trim() || i18n.t('home.work.title.helperUnnamed'),
          () => { if (!on) this.open(other.task_id); });
        name.dataset.watchWho = other.task_id;
        name.setAttribute('aria-pressed', on ? 'true' : 'false');
        names.appendChild(name);
      }
      children.push(names);
    }
    children.push(list);
    if (this.stale) children.push(el('p', 'home-plan-sheet-note', t('stale')));
    const foot = el('div', 'home-watch-foot');
    foot.appendChild(el('span', 'home-watch-note', t('note')));
    if (entry && this.deps.onStop) {
      const taskId = this.taskId;
      const stop = button('home-key-btn', i18n.t('home.work.helperStop'), () => this.deps.onStop(taskId));
      stop.dataset.watch = 'stop';
      foot.appendChild(stop);
    }
    children.push(foot);
    openActionSheet(this.sheet, {
      children, closeLabel: i18n.t('common.close'), onClose: () => this.close(),
    });
    /* Chi stava in fondo resta in fondo: l'ultimo passo e' quel che conta. Chi
       e' risalito a leggere non viene riportato giu' a ogni frame. */
    const now = this.sheet.querySelector('.home-watch-steps');
    if (now && pinned) now.scrollTop = now.scrollHeight;
    else if (now) now.scrollTop = oldTop;
  }
}
