/** La casa — «Jenny»: chi e' e cosa puo' fare.
 *
 *  La stanza tiene il nome, le regole che le hai dato e quel che le concedi:
 *  stare sopra le altre app, leggere lo schermo (qui), usare il telefono e
 *  sapere dove sei (`home-phone.js`, `home-location.js`). Com'e' fatta — se si
 *  vede, quanto e' grande, il costume — sta dal 14/12/2026 in Impostazioni →
 *  Aspetto, accanto al tema; quei comandi li muove ancora questa classe, con gli
 *  stessi id, e la casa li dipinge aprendo Impostazioni (`paintLook`). La taglia
 *  e la visibilita' vivono in `shared/mascot.js` (localStorage), la finestra
 *  flottante vive nel config, perche' a montarla e' il `GatewayService`
 *  all'avvio e un service non ha una WebView da cui leggere il `localStorage`.
 *
 *  **`enabled` e `active` non sono la stessa cosa**, ed e' l'unica cosa
 *  delicata di questa stanza. `enabled` e' quel che hai chiesto; `active` e'
 *  quel che Android ha concesso — la finestra vuole `SYSTEM_ALERT_WINDOW`, che
 *  si da' da una schermata di sistema. A permesso negato la config resta
 *  accesa e il payload lo dice: l'interruttore **non** rimbalza su spento, si
 *  accende e spiega. Un interruttore che torna indietro da solo, senza dire
 *  perche', e' peggio di un interruttore che manca.
 *
 *  Il nome della stanza e' «Jenny» e non «Mascotte» di proposito: qui dentro
 *  c'e' chi e', e `SOUL.md` decide come parla dappertutto — in chat, nel
 *  fumetto, nella tendina, su Telegram. Sotto un'etichetta che dice «mascotte»
 *  quel testo sembrerebbe una preferenza di disegno.
 */

import { api } from './shared/api-client.js';
import { i18n } from './shared/i18n.js';
import { botName } from './shared/bot-name.js';
import { rpc } from './shared/rpc-client.js';
import { showToast } from './shared/utils.js';
import {
  MASCOT_SIZES, mascotHidden, mascotSize, setMascotHidden, setMascotSize,
} from './shared/mascot.js';
import { HomeCostume } from './home-costume.js';

/* Dove stanno le parole dell'utente. La stessa costante di
   `jenny/agent/soul_rules.py`, e l'unico posto da cui la casa le legge: la
   scrittura passa da un comando, perche' salvarle vuol dire anche rifare la
   copia dentro `SOUL.md`. */
export const RULES_PATH = '.jenny/soul_rules.md';

/* Le tre taglie, nell'ordine in cui crescono. Dal 25/11/2026 la grande e' la media di prima, e la
   media sta in mezzo (v. `MASCOT_SIZES`). */
export const SIZES = ['sm', 'md', 'lg'];
export const SIZE_KEYS = {
  sm: 'settings.mascotSizeSmall',
  md: 'settings.mascotSizeMedium',
  lg: 'settings.mascotSizeLarge',
};

/** La riga che si legge senza entrare: cosa le hai concesso, «flottante ·
 *  telefono · posizione».
 *
 *  Dal 14/12/2026 la riga di Impostazioni porta alla stanza di chi e' e cosa
 *  puo' fare: com'e' fatta si vede gia' nella scheda Aspetto, sopra. Ognuno dei
 *  tre e' `true`, `false` o `null` — non si sa, o qui non esiste (la finestra e
 *  il telefono fuori da Android). Niente di noto: la riga resta vuota, che e'
 *  meglio di un «solo la chat» detto prima di aver letto il server.
 */
export function jennyValue({ floating = null, phone = null, location = null } = {}) {
  const known = [floating, phone, location].some((v) => v === true || v === false);
  if (!known) return '';
  const parts = [];
  if (floating) parts.push(i18n.t('home.jenny.floatingShort'));
  if (phone) parts.push(i18n.t('home.jenny.phoneShort'));
  if (location) parts.push(i18n.t('home.jenny.locationShort'));
  return parts.length ? parts.join(' · ').toLowerCase() : i18n.t('home.jenny.nothingOn');
}

export class HomeJenny {
  /** @param onChange  la riga di «Tu e Jenny» si riscrive da se'.
   *  @param onFloating  com'e' finita la finestra flottante dopo un tocco: la
   *    casa ne tiene una copia (v. `HomeApp._keepFloating`).
   *  @param onName  il nome appena salvato: la casa lo scrive nella fila e nei
   *    Quaderni, e nella sua copia delle impostazioni (v. `HomeApp._keepName`).
   *  @param onSettingsBack  si torna da una pagina di sistema aperta da qui
   *    (Accessibilita', o il permesso «sopra altre app»): la casa rilegge le
   *    impostazioni, perche' l'interruttore e' di Android. */
  constructor({ onChange, onFloating, onName, onSettingsBack } = {}) {
    this.el = document.getElementById('home-jenny-room');
    this.visibleBtn = document.getElementById('home-jenny-visible');
    this.visibleLabel = document.getElementById('home-jenny-visible-label');
    this.visibleNote = document.getElementById('home-jenny-visible-note');
    this.sizeEl = document.getElementById('home-jenny-size');
    this.sizeLabel = document.getElementById('home-jenny-size-label');
    this.floatingRow = document.getElementById('home-jenny-floating-row');
    this.floatingBtn = document.getElementById('home-jenny-floating');
    this.floatingLabel = document.getElementById('home-jenny-floating-label');
    this.floatingNote = document.getElementById('home-jenny-floating-note');
    this.floatingAllow = document.getElementById('home-jenny-floating-allow');
    this.screenRow = document.getElementById('home-jenny-screen-row');
    this.screenBtn = document.getElementById('home-jenny-screen');
    this.screenLabel = document.getElementById('home-jenny-screen-label');
    this.screenNote = document.getElementById('home-jenny-screen-note');
    this.nameEl = document.getElementById('home-name');
    this.nameLabel = document.getElementById('home-name-label');
    this.nameNote = document.getElementById('home-name-note');
    this.nameSave = document.getElementById('home-name-save');
    this.rulesEl = document.getElementById('home-rules');
    this.rulesLabel = document.getElementById('home-rules-label');
    this.rulesNote = document.getElementById('home-rules-note');
    this.rulesSave = document.getElementById('home-rules-save');
    /* Le due intestazioni: «Jenny» dentro la scheda Aspetto (il nome di lei)
       e «Cosa puo' fare» qui nella stanza. */
    this.lookLabel = document.getElementById('home-look-jenny-label');
    this.powersLabel = document.getElementById('home-jenny-powers-label');

    this._onChange = onChange;
    this._onFloating = onFloating;
    this._onName = onName;
    this._onSettingsBack = onSettingsBack;
    /* La riga «Costume» e il suo cassetto (`home-costume.js`). */
    this.costume = new HomeCostume({ onChange: () => this._onChange?.() });
    /* Si e' andati in una pagina di sistema da qui: al ritorno si rilegge. */
    this._away = false;
    /* Quel che il server dice della finestra: `null` finche' non l'ha detto. */
    this.floating = null;
    this._painted = false;

    this.visibleBtn?.addEventListener('click', () => this.toggleVisible());
    this.floatingBtn?.addEventListener('click', () => this.toggleFloating());
    this.screenBtn?.addEventListener('click', () => this.openScreenSettings());
    this.floatingAllow?.addEventListener('click', () => this.openFloatingPermission());
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden' || !this._away) return;
      this._away = false;
      this._onSettingsBack?.();
    });
    this.sizeEl?.addEventListener('click', (e) => {
      const card = e.target.closest('[data-size]');
      if (card) this.pickSize(card.dataset.size);
    });
    /* Come si chiama secondo il server. `null` finche' non l'ha detto. */
    this._savedName = null;
    this.nameEl?.addEventListener('input', () => this._markName());
    this.nameSave?.addEventListener('click', () => this.saveName());

    /* Quel che c'e' su disco, per sapere se c'e' qualcosa da salvare. `null`
       finche' non si e' letto: diverso da «letto, ed era vuoto». */
    this._rulesOnDisk = null;
    this.rulesEl?.addEventListener('input', () => this._markRules());
    this.rulesSave?.addEventListener('click', () => this.saveRules());
  }

  open() {
    this.paintLook();
    /* Il «Salva» del nome parte nascosto anche nel markup, ma affidare a un
       attributo HTML l'unica garanzia che non compaia prima di sapere come si
       chiama vuol dire perderla al primo ritocco della pagina. */
    this._markName();
    this._loadRules();
  }

  /** I comandi del suo aspetto, nella scheda Aspetto di Impostazioni: la casa
   *  li dipinge ogni volta che apre la pagina, la stanza ogni volta che si apre
   *  (`_mark` porta anche la finestra flottante). */
  paintLook() {
    this._paintSizes();
    this.costume.paintRow();
    this._mark();
  }

  /** Come si chiama, secondo il server.
   *
   *  Arriva col payload di «Tu e Jenny», come lo stato della finestra: una
   *  sola lettura per entrambi. Un campo che l'utente sta scrivendo non si
   *  sovrascrive — stesso patto delle regole qui sotto.
   *
   *  `null` e' «non lo so» — la lettura non e' riuscita — e non vuol dire
   *  «vuoto»: «Salva» resta nascosto, perche' non c'e' niente con cui
   *  confrontare quel che scrivi.
   */
  setName(name) {
    this._savedName = typeof name === 'string' ? name : null;
    if (this.nameEl && !this.nameEl.value && this._savedName !== null) {
      this.nameEl.value = this._savedName;
    }
    this._markName();
  }

  /** «Salva» c'e' solo quando c'e' qualcosa da salvare, e un nome vuoto non
   *  e' qualcosa: il server ripiegherebbe su «Jenny» senza dirlo. */
  _markName() {
    if (!this.nameSave || !this.nameEl) return;
    const written = this.nameEl.value.trim();
    this.nameSave.hidden = this._savedName === null
      || !written
      || written === this._savedName;
  }

  /** Salva il nome. Stessa chiamata con cui la casa salva il modello. */
  async saveName() {
    if (!this.nameEl) return;
    const name = this.nameEl.value.trim();
    if (!name) return;
    try {
      await api.updateSettings({ bot_name: name });
    } catch (err) {
      console.warn('home.jenny: name not saved', err);
      showToast(i18n.t('home.jenny.nameFailed'), 'error');
      return;
    }
    this._savedName = name;
    this._markName();
    this._onName?.(name);
    showToast(i18n.t('home.jenny.rulesSaved'), 'success');
  }

  /** Quel che il server dice della finestra flottante. `null` = non si sa. */
  setFloating(section) {
    this.floating = section || null;
    this._mark();
  }

  applyTranslations() {
    if (this.lookLabel) this.lookLabel.textContent = botName.get();
    if (this.powersLabel) this.powersLabel.textContent = i18n.t('home.jenny.powers');
    if (this.visibleLabel) this.visibleLabel.textContent = i18n.t('settings.mascotVisible');
    if (this.visibleNote) this.visibleNote.textContent = i18n.t('home.jenny.hiddenHint');
    if (this.sizeLabel) this.sizeLabel.textContent = i18n.t('settings.mascotSize');
    this.costume?.applyTranslations();
    if (this.floatingLabel) this.floatingLabel.textContent = i18n.t('settings.floatingEnabled');
    if (this.screenLabel) this.screenLabel.textContent = i18n.t('settings.screenEnabled');
    if (this.floatingAllow) this.floatingAllow.textContent = i18n.t('settings.floatingAllow');
    if (this.nameLabel) this.nameLabel.textContent = i18n.t('home.jenny.name');
    if (this.nameNote) this.nameNote.textContent = i18n.t('home.jenny.nameHint');
    if (this.nameSave) this.nameSave.textContent = i18n.t('common.save');
    if (this.rulesLabel) this.rulesLabel.textContent = i18n.t('home.jenny.rules');
    if (this.rulesNote) this.rulesNote.textContent = i18n.t('home.jenny.rulesHint');
    if (this.rulesSave) this.rulesSave.textContent = i18n.t('common.save');
    if (this.rulesEl) this.rulesEl.placeholder = i18n.t('home.jenny.rulesPlaceholder');
    if (this._painted) {
      for (const btn of this.sizeEl.children) {
        btn.textContent = i18n.t(SIZE_KEYS[btn.dataset.size]);
      }
    }
    this._sayFloating();
    this._sayScreen();
  }

  /** Il valore da scrivere sulla riga di «Tu e Jenny». Il telefono e la
   *  posizione li sa la casa (`home-phone.js`, `home-location.js`): li passa
   *  lei, `null` dove non si sa. */
  value({ phone = null, location = null } = {}) {
    const floating = this.floating?.available ? !!this.floating.enabled : null;
    return jennyValue({ floating, phone, location });
  }

  /** Mostra o nasconde Jenny in casa. La chiave della chat in testa la
   *  accende la casa, che ascolta `mascotchange`. */
  toggleVisible() {
    setMascotHidden(!mascotHidden());
    this._mark();
    this._onChange?.();
  }

  pickSize(size) {
    setMascotSize(size);
    this._mark();
    this._onChange?.();
  }

  /** Accende o spegne la finestra flottante, e racconta cosa e' successo. */
  async toggleFloating() {
    if (!this.floating) return;
    const enabled = !this.floating.enabled;
    /* Ottimista e poi corretta dal server: il giro passa da `store.mutate` e
       da un ponte verso Kotlin, e un interruttore che aspetta mezzo secondo
       prima di muoversi sembra rotto. */
    this.floating = { ...this.floating, enabled };
    this._mark();
    this._onChange?.();
    try {
      const payload = await api.updateFloating({ enabled });
      if (payload?.floating) this.floating = payload.floating;
    } catch (err) {
      console.warn('home.jenny: floating window not updated', err);
      this.floating = { ...this.floating, enabled: !enabled };
    }
    this._mark();
    this._onChange?.();
    this._onFloating?.(this.floating);
  }

  /** Porta l'utente in Accessibilita': il servizio lo accende (o lo spegne)
   *  solo lui, da li'. Lo stato si rilegge al ritorno (`onSettingsBack`). */
  async openScreenSettings() {
    await this._goTo(() => api.openScreenSettings(), 'accessibility settings');
  }

  /** Porta l'utente sull'interruttore «Mostra sopra altre app» di Jenny: il
   *  permesso lo concede solo lui. Al ritorno si rilegge, e la riga rossa se
   *  ne va da se' se l'ha concesso. */
  async openFloatingPermission() {
    await this._goTo(() => api.openFloatingPermission(), 'overlay permission');
  }

  /* Apre una pagina di sistema e si ricorda di esserci andata: il ritorno
     (`visibilitychange`) rilegge solo se la pagina si e' aperta davvero. */
  async _goTo(open, what) {
    this._away = true;
    try {
      const reply = await open();
      if (!reply?.opened) this._away = false;
    } catch (err) {
      this._away = false;
      console.warn(`home.jenny: ${what} not opened`, err);
    }
  }

  /* Quel che ha scritto, una volta per apertura della stanza. Un campo che
     l'utente sta scrivendo non si sovrascrive mai con quel che c'era: sarebbe
     lo stesso guasto della bozza della chat, un attimo piu' tardi. */
  async _loadRules() {
    if (this._rulesAsked || !this.rulesEl) return;
    this._rulesAsked = true;
    let text = '';
    try {
      const file = await api.readWorkspaceFile(RULES_PATH);
      text = (file?.content || '').trim();
    } catch (err) {
      /* 404 = non ne ha ancora scritte, ed e' lo stato normale del primo
         giorno. Qualunque altro errore lascia il campo vuoto e non lo dice:
         quel che c'e' su disco resta `null`, quindi «Salva» non compare e uno
         spazio battuto per sbaglio non puo' cancellare niente. */
      if (err?.status !== 404) {
        console.warn('home.jenny: rules not read', err);
        /* E si richiedono alla prossima apertura: col segno alzato il campo
           restava vuoto fino al riavvio della casa. */
        this._rulesAsked = false;
        return;
      }
    }
    this._rulesOnDisk = text;
    if (!this.rulesEl.value) this.rulesEl.value = text;
    this._markRules();
  }

  /** «Salva» c'e' solo quando c'e' qualcosa da salvare. */
  _markRules() {
    if (!this.rulesSave || !this.rulesEl) return;
    const changed = this._rulesOnDisk !== null
      && this.rulesEl.value.trim() !== this._rulesOnDisk;
    this.rulesSave.hidden = !changed;
  }

  /** Salva le regole. Il comando scrive la verita' **e** rifa' la copia. */
  async saveRules() {
    if (!this.rulesEl) return;
    const text = this.rulesEl.value.trim();
    try {
      await rpc.writeSoulRules(text);
    } catch (err) {
      console.warn('home.jenny: rules not saved', err);
      showToast(i18n.t('home.jenny.rulesFailed'), 'error');
      return;
    }
    this._rulesOnDisk = text;
    this._markRules();
    showToast(i18n.t('home.jenny.rulesSaved'), 'success');
  }

  /* Le tre taglie si disegnano una volta: non cambiano mentre guardi. */
  _paintSizes() {
    if (this._painted || !this.sizeEl) return;
    for (const size of SIZES) {
      if (!(size in MASCOT_SIZES)) continue;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'home-seg-btn';
      btn.dataset.size = size;
      btn.setAttribute('role', 'radio');
      btn.textContent = i18n.t(SIZE_KEYS[size]);
      this.sizeEl.appendChild(btn);
    }
    this._painted = true;
  }

  /* Lo stato di tutti i comandi, in un posto solo: si muovono insieme
     perche' descrivono la stessa persona. */
  _mark() {
    const hidden = mascotHidden();
    this._switch(this.visibleBtn, !hidden);
    if (this.visibleNote) this.visibleNote.hidden = !hidden;
    const size = mascotSize();
    if (this.sizeEl) {
      for (const btn of this.sizeEl.children) {
        const on = btn.dataset.size === size;
        btn.classList.toggle('is-on', on);
        btn.setAttribute('aria-checked', String(on));
      }
    }
    /* La riga della finestra non c'e' dove la finestra non puo' esistere:
       fuori da Android `available` e' falso, e un interruttore che non fa
       niente e' peggio di una riga che manca. */
    const available = !!this.floating?.available;
    if (this.floatingRow) this.floatingRow.hidden = !available;
    this._switch(this.floatingBtn, !!this.floating?.enabled);
    /* La lettura dello schermo vive della mascotte: si vede solo con la
       finestra accesa, e solo dove Android la permette (dal 14). */
    const screen = this.floating?.screen;
    const screenShown = available && !!this.floating?.enabled
      && (screen === 'on' || screen === 'off');
    if (this.screenRow) this.screenRow.hidden = !screenShown;
    this._switch(this.screenBtn, screen === 'on');
    this._sayFloating();
    this._sayScreen();
  }

  _switch(el, on) {
    if (!el) return;
    el.classList.toggle('is-on', on);
    el.setAttribute('aria-checked', String(on));
  }

  /* Cosa c'e' da sapere della finestra: cos'e', oppure perche' non si apre. */
  _sayFloating() {
    if (!this.floatingNote) return;
    const available = !!this.floating?.available;
    const blocked = !!this.floating?.enabled && this.floating?.active === false;
    this.floatingNote.hidden = !available;
    this.floatingNote.classList.toggle('is-warn', blocked);
    /* La frase dice cosa fare; il bottone porta dove si fa. */
    if (this.floatingAllow) this.floatingAllow.hidden = !(available && blocked);
    if (!available) return;
    this.floatingNote.textContent = i18n.t(
      blocked ? 'settings.floatingBlocked' : 'settings.floatingHint',
      { name: botName.get() },
    );
  }

  /* Cosa fa la lettura dello schermo, oppure dove si accende. */
  _sayScreen() {
    if (!this.screenNote) return;
    const shown = !!this.screenRow && !this.screenRow.hidden;
    this.screenNote.hidden = !shown;
    if (!shown) return;
    const on = this.floating?.screen === 'on';
    this.screenNote.textContent = i18n.t(on ? 'settings.screenHint' : 'settings.screenOff',
      { name: botName.get() });
  }

}
