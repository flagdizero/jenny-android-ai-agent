/** Il tasto del composer: un tasto solo, che apre il foglio dei modi.
 *
 *  Nel campo c'erano due tasti (Piano e ⇄) e ne servivano altri due, la sola
 *  lettura e i comandi: quattro icone mute di fila tolgono il posto al testo e
 *  non dicono quale e' accesa. Qui ce n'e' uno. A riposo ha l'icona delle
 *  opzioni; con un modo acceso prende l'icona e il colore di quel modo, e la
 *  riga sopra il campo lo dice in parole.
 *
 *  **Un modo alla volta.** Piano, sola lettura e la linea passata a un'altra
 *  Jenny cambiano tutti e tre cosa fa il prossimo messaggio, e due insieme non
 *  hanno un significato: accenderne uno spegne l'altro.
 *
 *  Piano e la linea restano di chi li ha (`home-plan.js`, `home-line.js`): qui
 *  si chiede il loro stato e li si gira. La sola lettura e' di qui: una
 *  preferenza per conversazione, in memoria — la conversazione aperta non
 *  sopravvive a un riavvio, e una preferenza che sopravvive non avrebbe piu' un
 *  soggetto. Sul filo viaggia in ogni messaggio (`AppState.readonlyTurn` →
 *  `ws-manager.js::sendToChat`), e il gateway non se la ricorda.
 */

import { api } from './shared/api-client.js';
import { button, el, icon } from './shared/dom.js';
import { i18n } from './shared/i18n.js';
import { closeActionSheet, openActionSheet, sheetHead, sheetRow } from './shared/sheet.js';
import { AppState } from './shared/state.js';
import { peerGlyph } from './home-line.js';

const t = (key, params) => i18n.t(`home.compose.${key}`, params);

/** Fuori dall'elenco: «ferma» e' gia' il tasto di invio mentre lei risponde, e
 *  il modello si sceglie in Impostazioni. */
const HIDDEN_COMMANDS = new Set(['/stop', '/model']);

/** I comandi che il foglio mostra, dall'elenco del gateway. */
export function shownCommands(commands) {
  return (Array.isArray(commands) ? commands : [])
    .filter((spec) => spec && typeof spec.command === 'string' && !HIDDEN_COMMANDS.has(spec.command));
}

export class HomeComposeMenu {
  /**
   * @param composer   `{root, field, input, send}` del composer della casa.
   * @param sheet      il `<dialog>` del foglio.
   * @param plan       `HomePlan`: `canToggle()`, `isOn()`, `isBusy()`, `toggle()`.
   * @param line       `HomeLine`: `available()`, `isOpenHere()`, `openSheet()`.
   * @param currentKey `() => chiave` della conversazione a schermo.
   * @param sendCommand `(testo)`: manda un comando come messaggio.
   * @param onChange   chiamata quando cambia la sola lettura (segnaposto).
   */
  constructor({ composer = {}, sheet, plan, line, currentKey, sendCommand, onChange } = {}) {
    this.composer = composer;
    this.sheet = sheet;
    this.plan = plan || null;
    this.line = line || null;
    this.currentKey = currentKey || (() => '');
    this.sendCommand = sendCommand || (() => {});
    this.onChange = onChange || (() => {});
    /** La sola lettura, per conversazione. */
    this._readonlyByKey = new Map();
    this._commands = null;
    this._commandsKey = null;
    this._build();
    this.paint();
  }

  /* ── Costruzione ─────────────────────────────────────────────────────── */

  _build() {
    const { field, input, root } = this.composer;
    if (field) {
      this.key = button('home-compose-key', null, () => this.open());
      this.key.setAttribute('aria-haspopup', 'dialog');
      this.key.appendChild(icon('ti-adjustments-horizontal'));
      field.insertBefore(this.key, field.firstChild);
    }
    /* La riga della sola lettura: la forma di quella del piano, sopra il campo.
       Una classe sua: chi cerca «la riga del piano» deve trovarne una sola. */
    this.hint = el('div', 'home-compose-hint');
    this.hint.hidden = true;
    root?.parentNode?.insertBefore(this.hint, root);
    /* «/» come primo e unico carattere apre i comandi: chi li scrive a mano
       li trova dove li cerca. */
    input?.addEventListener('input', () => {
      if (input.value === '/' && !this.line?.isOpenHere()) this.openCommands();
    });
  }

  /* ── Sola lettura ────────────────────────────────────────────────────── */

  /** Il prossimo messaggio di questa conversazione e' in sola lettura. */
  get readonly() {
    return this._readonlyByKey.get(this.currentKey()) === true;
  }

  setReadonly(on) {
    const next = Boolean(on);
    /* Un modo alla volta: la sola lettura spegne Piano (e annulla una
       pianificazione in corso, come farebbe la sua riga). */
    if (next && this.plan?.isOn()) this.plan.toggle();
    this._readonlyByKey.set(this.currentKey(), next);
    this._publish();
    this.onChange();
    this.paint();
  }

  /** La conversazione a schermo e' cambiata: vale la preferenza di quella. */
  onConversationChanged() {
    this._commands = null;
    this._publish();
    this.paint();
  }

  /** Su `AppState`, da dove la legge chi manda il messaggio. */
  _publish() {
    const on = this.readonly;
    if (AppState.readonlyTurn !== on) AppState.set('readonlyTurn', on);
  }

  /** Il segnaposto del campo in sola lettura, o `null`. */
  placeholder() {
    return this._mode() === 'readonly' ? t('placeholderReadonly') : null;
  }

  /* ── Il tasto e la riga ──────────────────────────────────────────────── */

  /** Il modo a schermo: `line`, `plan`, `readonly`, o `null`. */
  _mode() {
    if (this.line?.isOpenHere()) return 'line';
    if (this.plan?.isOn()) return 'plan';
    if (this.readonly) return 'readonly';
    return null;
  }

  /** Mette a schermo quel che lo stato dice. La chiama anche la casa, quando
   *  Piano o la linea cambiano. */
  paint() {
    /* Piano acceso da un'altra via (la proposta sotto un turno lungo, una
       pianificazione ritrovata al rientro): la sola lettura gli lascia il posto. */
    if (this.plan?.isOn() && this.readonly) {
      this._readonlyByKey.set(this.currentKey(), false);
      this._publish();
    }
    const mode = this._mode();
    const { field, input, send } = this.composer;
    const readonly = mode === 'readonly';
    field?.classList.toggle('is-readonly', readonly);
    send?.classList.toggle('is-readonly', readonly);
    if (this.key) {
      let glyph = 'ti-adjustments-horizontal';
      let label = t('key');
      if (mode === 'line') {
        glyph = peerGlyph(this.line.line);
        label = i18n.t('home.line.toggleOn', { name: this.line.line.name });
      } else if (mode === 'plan') {
        glyph = 'ti-list-check';
        label = this.plan.toggleLabel();
      } else if (readonly) {
        glyph = 'ti-lock';
        label = t('keyReadonly');
      }
      this.key.querySelector('.ti').className = `ti ${glyph}`;
      this.key.dataset.mode = mode || '';
      this.key.setAttribute('aria-label', label);
      /* Mentre un piano corre il campo e' spento, e il tasto con lui. */
      this.key.disabled = Boolean(input?.disabled) && mode !== 'line';
    }
    if (this.hint) {
      this.hint.replaceChildren();
      if (readonly) {
        this.hint.append(icon('ti-lock'), el('span', 'home-plan-hint-text', t('hintReadonly')));
        const exit = button('home-plan-hint-cancel', t('exit'), () => this.setReadonly(false));
        exit.dataset.composeAction = 'exit-readonly';
        this.hint.appendChild(exit);
      }
      this.hint.hidden = !readonly;
    }
  }

  applyTranslations() {
    this.paint();
  }

  /* ── Il foglio ───────────────────────────────────────────────────────── */

  /** Il tasto toccato. A linea aperta porta dritto a «Con chi parli»: li' in
   *  cima c'e' il ritorno a Jenny, ed e' l'unica cosa che serve. */
  open() {
    if (this.key?.disabled) return;
    if (this.line?.isOpenHere()) {
      this.line.openSheet();
      return;
    }
    this._renderMenu();
  }

  close() {
    closeActionSheet(this.sheet);
  }

  _show(children, cls) {
    openActionSheet(this.sheet, {
      children,
      closeLabel: t('close'),
      onClose: () => this.close(),
      cls: `home-compose-sheet ${cls}`,
    });
  }

  /** Una riga con l'interruttore: e' la riga a essere il bottone, e
   *  l'interruttore e' il suo disegno (un bottone dentro un bottone non si puo'). */
  _switchRow(glyph, label, sub, on, run, action) {
    const row = sheetRow(glyph, label, sub, 'home-compose-row', run, { composeAction: action });
    row.setAttribute('role', 'switch');
    row.setAttribute('aria-checked', String(Boolean(on)));
    const sw = el('span', `home-switch${on ? ' is-on' : ''}`);
    sw.setAttribute('aria-hidden', 'true');
    sw.appendChild(el('span', 'home-switch-knob'));
    row.appendChild(sw);
    return row;
  }

  _goRow(glyph, label, sub, run, action) {
    const row = sheetRow(glyph, label, sub, 'home-compose-row', run, { composeAction: action });
    row.appendChild(icon('ti-chevron-right', 'home-compose-go'));
    return row;
  }

  _renderMenu() {
    const rows = [el('p', 'home-compose-eyebrow', t('next'))];
    if (this.plan?.canToggle()) {
      const row = this._switchRow('ti-list-check', i18n.t('home.plan.toggle'), t('planSub'),
        this.plan.isOn(), () => {
          this.close();
          const turningOn = !this.plan.isOn();
          /* Un modo alla volta: Piano spegne la sola lettura. */
          if (turningOn && this.readonly) this.setReadonly(false);
          this.plan.toggle();
          this.paint();
        }, 'plan');
      row.disabled = this.plan.isBusy();
      rows.push(row);
    }
    rows.push(this._switchRow('ti-lock', t('readonly'), t('readonlySub'), this.readonly, () => {
      this.close();
      this.setReadonly(!this.readonly);
      this.composer.input?.focus?.({ preventScroll: true });
    }, 'readonly'));
    rows.push(el('div', 'home-compose-sep'));
    if (this.line?.available()) {
      rows.push(this._goRow('ti-arrows-exchange', t('line'), this.line.peerNames().join(' · '), () => {
        this.close();
        this.line.openSheet();
      }, 'line'));
    }
    rows.push(this._goRow('ti-slash', t('commands'), t('commandsSub'), () => this.openCommands(), 'commands'));
    this._show(rows, 'is-menu');
  }

  /* ── I comandi ───────────────────────────────────────────────────────── */

  /** L'elenco e' del gateway, e dipende da dove si scrive: il filtro lo fa
   *  lui (`/api/webui/commands?key=`). Si chiede una volta per conversazione. */
  async openCommands() {
    const key = this.currentKey();
    if (this._commands === null || this._commandsKey !== key) {
      this._renderCommands(null);
      try {
        const data = await api.getCommands(key);
        this._commands = shownCommands(data?.commands);
        this._commandsKey = key;
      } catch (err) {
        console.warn('home.compose: commands list failed', err);
        this._commands = null;
        if (this.sheet?.open) this._renderCommands([], { failed: true });
        return;
      }
      /* Chiuso nel frattempo: l'elenco resta in mano per la prossima volta. */
      if (!this.sheet?.open) return;
    }
    this._renderCommands(this._commands);
  }

  _commandTitle(spec) {
    return i18n.tOr(`commands.${spec.command.replace('/', '')}.title`, spec.title || spec.command);
  }

  _renderCommands(commands, { failed = false } = {}) {
    const nodes = [...sheetHead(t('commandsTitle'))];
    if (commands === null) {
      nodes.push(el('p', 'home-plan-sheet-note', i18n.t('commands.loading')));
    } else if (failed) {
      nodes.push(el('p', 'home-plan-sheet-note', i18n.t('commands.loadFailed')));
    } else if (!commands.length) {
      nodes.push(el('p', 'home-plan-sheet-note', i18n.t('commands.empty')));
    } else {
      for (const spec of commands) {
        const row = sheetRow(`ti-${spec.icon || 'command'}`, this._commandTitle(spec), '',
          'home-compose-row', () => this._pick(spec), { composeCommand: spec.command });
        row.appendChild(el('span', 'home-compose-cmd',
          spec.arg_hint ? `${spec.command} ${spec.arg_hint}` : spec.command));
        nodes.push(row);
      }
      nodes.push(el('p', 'home-plan-sheet-note', t('commandsNote')));
    }
    this._show(nodes, 'is-commands');
  }

  /** Un comando toccato parte; uno che vuole un argomento va nel campo, da
   *  finire a mano. Un argomento fra quadre (`[n]`) e' facoltativo: parte. */
  _pick(spec) {
    this.close();
    const input = this.composer.input;
    if (spec.arg_hint && !spec.arg_hint.startsWith('[')) {
      if (input) {
        input.value = `${spec.command} `;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus?.({ preventScroll: true });
      }
      return;
    }
    /* Lo «/» che ha aperto il foglio ha fatto il suo. */
    if (input && input.value === '/') {
      input.value = '';
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }
    this.sendCommand(spec.command);
  }
}
