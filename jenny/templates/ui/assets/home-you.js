/** La casa — «Tu e Jenny».
 *
 *  Le impostazioni di chi la usa, non di chi la costruisce: la tavola
 *  `TuEJenny.dc.html`. Quel che serve a osservare, regolare e riparare resta
 *  in officina, e da qui ci si arriva: dalla scheda in fondo. Dal 23/09/2026
 *  e' la pagina Impostazioni.
 *
 *  **La lingua non c'e', ed e' una decisione presa con una misura.** Quella
 *  riga cambierebbe le scritte dei bottoni, non la lingua in cui Jenny
 *  risponde: quella viene da `SOUL.md`, da `USER.md` e dal modello, e
 *  `config.agents.defaults.language` la scrive l'onboarding una volta sola per
 *  tre messaggi del backend. La sceglie il sistema, che e' cio' che
 *  `i18n.detectLocale()` fa.
 */

import { i18n } from './shared/i18n.js';
import { botName } from './shared/bot-name.js';
import { THEMES, currentTheme, setTheme } from './shared/theme.js';

/** Le tre tinte di un tema, in un quadrato solo.
 *
 *  Non basta l'accento: fra `chanel` e `pietra` quello e' quasi lo stesso, ed
 *  e' lo sfondo a dire di che tema si tratta. `swatch` porta i tre colori gia'
 *  scelti (fondo, superficie, accento) e qui si mettono in fila.
 */
export function swatchGradient(swatch) {
  const [a, b, c] = swatch;
  return `linear-gradient(135deg, ${a} 0 34%, ${b} 34% 67%, ${c} 67% 100%)`;
}

/** Il nome del tema, per una pastiglia larga 56 px.
 *
 *  Sei nomi su sette cominciano per «Jenny», e in una fila di sette pastiglie
 *  quella parola non distingue niente: occupa il posto di quella che
 *  distingue. Misurato aprendo la stanza — «Jenny Ky…», «Jenny Sti…», «Jenny
 *  Fu…», tre pastiglie diverse che a schermo dicono la stessa cosa.
 *
 *  L'anno di «Synthwave '84» cade per la stessa ragione: e' la coda del nome,
 *  non il nome. Dove c'e' posto i nomi restano interi.
 */
export function shortThemeName(label) {
  return String(label || '').replace(/^Jenny\s+/, '').replace(/\s+'\d+$/, '');
}

export class HomeYou {
  /** @param onWorkshop  la porta dell'officina: la apre chi sa come si apre.
   *  @param onJenny     la riga che porta da lei.
   *  @param onModel     la riga che porta a chi risponde.
   *  @param onUpdates   la riga che porta agli aggiornamenti.
   *  @param onBackup    la riga che porta al backup. */
  constructor({ onWorkshop, onJenny, onModel, onUpdates, onBackup, onPeers, onReminders, onRules, onMemory } = {}) {
    this.el = document.getElementById('home-you');
    this.themesEl = document.getElementById('home-themes');
    /* La scheda «Aspetto»: il tema in cima, sotto i comandi di lei (quelli li
       muove `home-jenny.js`). */
    this.lookLabel = document.getElementById('home-look-label');
    this.themeLabel = document.getElementById('home-theme-label');
    this.themeValue = document.getElementById('home-theme-value');
    this.themeDesc = document.getElementById('home-theme-desc');
    this.workshopName = document.getElementById('home-workshop-name');
    this.workshopHint = document.getElementById('home-workshop-hint');
    this.jennyLabel = document.getElementById('home-jenny-label');
    this.jennyValue = document.getElementById('home-jenny-value');
    this.modelLabel = document.getElementById('home-model-label');
    this.modelValue = document.getElementById('home-model-value');
    this.updatesLabel = document.getElementById('home-updates-label');
    this.updatesValue = document.getElementById('home-updates-value');
    this.backupLabel = document.getElementById('home-backup-label');
    this.backupValue = document.getElementById('home-backup-value');
    this.peersLabel = document.getElementById('home-peers-label');
    this.peersValue = document.getElementById('home-peers-value');
    this.memoryLabel = document.getElementById('home-memory-label');
    this.memoryValue = document.getElementById('home-memory-value');
    this.rulesLabel = document.getElementById('home-always-label');
    this.rulesValue = document.getElementById('home-always-value');
    this.remindersLabel = document.getElementById('home-reminders-label');
    this.remindersValue = document.getElementById('home-reminders-value');
    this.launcherRow = document.getElementById('home-row-launcher');
    this.launcherLabel = document.getElementById('home-launcher-label');
    this.launcherValue = document.getElementById('home-launcher-value');
    this._painted = false;

    document.getElementById('home-workshop')
      ?.addEventListener('click', () => onWorkshop?.());
    document.getElementById('home-row-jenny')
      ?.addEventListener('click', () => onJenny?.());
    document.getElementById('home-row-model')
      ?.addEventListener('click', () => onModel?.());
    document.getElementById('home-row-updates')
      ?.addEventListener('click', () => onUpdates?.());
    document.getElementById('home-row-backup')
      ?.addEventListener('click', () => onBackup?.());
    document.getElementById('home-row-peers')
      ?.addEventListener('click', () => onPeers?.());
    document.getElementById('home-row-memory')
      ?.addEventListener('click', () => onMemory?.());
    document.getElementById('home-row-rules')
      ?.addEventListener('click', () => onRules?.());
    document.getElementById('home-row-reminders')
      ?.addEventListener('click', () => onReminders?.());
    this.launcherRow?.addEventListener('click', () => this.chooseHome());
    /* La scelta si fa fuori dalla WebView, in un dialog o in una pagina di
       sistema: l'esito torna come evento (`MainActivity`), o rientrando. */
    const again = () => this._sayHome();
    window.addEventListener('jenny-home-role', again);
    document.addEventListener('visibilitychange', again);
    this.themesEl?.addEventListener('click', (e) => {
      const card = e.target.closest('[data-theme]');
      if (card) this.pickTheme(card.dataset.theme);
    });
  }

  /** La stanza si apre. Quel che sa il server arriva dopo, e da fuori. */
  open() {
    this._paintThemes();
    this._sayHome();
  }

  /** Il tocco sulla riga «Schermata Home»: la domanda di Android, o la sua
   *  pagina dell'app Home se Jenny lo e' gia'. Decide il guscio. */
  chooseHome() {
    const native = window.JennyNative;
    if (typeof native?.chooseHome !== 'function') return;
    try { native.chooseHome(); } catch { /* niente da aprire: la riga resta com'e' */ }
  }

  /** La versione, sulla riga che porta agli aggiornamenti.
   *
   *  Stava su una riga muta in fondo alla pagina, e un numero e basta non e'
   *  un'impostazione: e' un'etichetta. Adesso e' il valore di una riga che si
   *  apre, come il tema e come lei. Una versione che non si sa resta una
   *  stringa vuota: non e' un guasto di cui valga la pena parlare a chi sta
   *  scegliendo un tema.
   */
  sayUpdates(value) {
    if (this.updatesValue) this.updatesValue.textContent = value || '';
  }

  /** Quando l'hai esportato l'ultima volta, sulla riga che porta al backup.
   *  Con *warn* la riga e' gialla, col pallino: il file e' vecchio, o la
   *  copia automatica non va. */
  sayBackup(value, warn = false) {
    if (!this.backupValue) return;
    this.backupValue.textContent = value || '';
    this.backupValue.classList?.toggle('is-warn', !!warn);
  }

  /** Come sta lei, sulla riga che porta da lei: «piccola · flottante». */
  sayJenny(value) {
    if (this.jennyValue) this.jennyValue.textContent = value || '';
  }

  /** Cosa sa di te, sulla sua riga: quante cose. */
  sayMemory(value) {
    if (this.memoryValue) this.memoryValue.textContent = value || '';
  }

  /** Le regole «sempre permesso», sulla loro riga: «3 regole», «nessuna». */
  sayRules(value) {
    if (this.rulesValue) this.rulesValue.textContent = value || '';
  }

  /** I promemoria accesi, sulla loro riga: «5 attivi», «nessuno». */
  sayReminders(value) {
    if (this.remindersValue) this.remindersValue.textContent = value || '';
  }

  /** Le altre Jenny collegate, sulla loro riga: i nomi, o che non ce n'e'. */
  sayPeers(value) {
    if (this.peersValue) this.peersValue.textContent = value || '';
  }

  /** Chi risponde, sulla riga che porta a sceglierlo: la marca. */
  sayModel(value) {
    if (this.modelValue) this.modelValue.textContent = value || '';
  }

  applyTranslations() {
    if (this.lookLabel) this.lookLabel.textContent = i18n.t('home.look.title');
    if (this.themeLabel) this.themeLabel.textContent = i18n.t('settings.themeLabel');
    if (this.workshopName) this.workshopName.textContent = i18n.t('home.workshop');
    if (this.workshopHint) this.workshopHint.textContent = i18n.t('home.you.workshopHint');
    /* La riga della sua stanza porta il suo nome, non quello dell'app. */
    if (this.jennyLabel) this.jennyLabel.textContent = i18n.t('home.jenny.title', { name: botName.get() });
    if (this.modelLabel) this.modelLabel.textContent = i18n.t('home.model.title');
    if (this.updatesLabel) this.updatesLabel.textContent = i18n.t('home.updates.title');
    if (this.backupLabel) this.backupLabel.textContent = i18n.t('home.backup.title');
    if (this.peersLabel) this.peersLabel.textContent = i18n.t('home.peers.title');
    if (this.memoryLabel) this.memoryLabel.textContent = i18n.t('home.memory.title');
    if (this.rulesLabel) this.rulesLabel.textContent = i18n.t('home.rules.title');
    if (this.remindersLabel) this.remindersLabel.textContent = i18n.t('home.reminders.title');
    if (this.launcherLabel) this.launcherLabel.textContent = i18n.t('home.homeScreen.title');
    this._sayHome();
    /* Il nome del tema non si traduce — «Jenny Kyoto» e' un nome — ma la frase
       che lo racconta si', e cambia con la lingua. */
    this._sayTheme();
  }

  /** Cambia tema, subito. Nessuna conferma: si vede, ed e' la conferma. */
  pickTheme(id) {
    const theme = setTheme(id);
    this._markTheme();
    this._sayTheme();
    return theme;
  }

  /* Le pastiglie si disegnano una volta: i sette temi non cambiano mentre
     guardi, e ridisegnarle a ogni tocco butterebbe via lo scorrimento di lato
     — il tema scelto potrebbe essere il settimo. */
  _paintThemes() {
    if (this._painted || !this.themesEl) {
      this._markTheme();
      this._sayTheme();
      return;
    }
    const frag = document.createDocumentFragment();
    for (const theme of THEMES) frag.appendChild(this._themeCard(theme));
    this.themesEl.appendChild(frag);
    this._painted = true;
    this._markTheme();
    this._sayTheme();
  }

  _themeCard(theme) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'home-theme';
    el.dataset.theme = theme.id;
    el.setAttribute('role', 'radio');

    const swatch = document.createElement('span');
    swatch.className = 'home-theme-swatch';
    swatch.style.background = swatchGradient(theme.swatch);
    el.appendChild(swatch);

    const name = document.createElement('span');
    name.className = 'home-theme-name';
    name.textContent = shortThemeName(theme.label);
    el.appendChild(name);
    return el;
  }

  /* Quale e' acceso. `aria-checked` accanto alla classe, perche' l'anello lo
     vede solo chi guarda. */
  _markTheme() {
    if (!this.themesEl) return;
    const now = currentTheme().id;
    for (const card of this.themesEl.children) {
      const on = card.dataset.theme === now;
      card.classList.toggle('is-on', on);
      card.setAttribute('aria-checked', String(on));
    }
  }

  /* Chi e' la Home del telefono, sulla riga che porta a sceglierla: il suo
     nome, o «un'altra app». Fuori dal guscio Android — o con un APK piu'
     vecchio della pagina — non c'e' niente da scegliere, e la riga non c'e'. */
  _sayHome() {
    if (!this.launcherRow) return;
    const native = window.JennyNative;
    const can = typeof native?.isDefaultHome === 'function' && typeof native?.chooseHome === 'function';
    this.launcherRow.hidden = !can;
    if (!can || !this.launcherValue) return;
    let held = false;
    try { held = !!native.isDefaultHome(); } catch { held = false; }
    this.launcherValue.textContent = held ? botName.get() : i18n.t('home.homeScreen.other');
  }

  /* Il nome del tema acceso, e la frase che lo racconta. */
  _sayTheme() {
    const theme = currentTheme();
    if (this.themeValue) this.themeValue.textContent = theme.label;
    if (this.themeDesc) this.themeDesc.textContent = i18n.t(`themes.${theme.id}.desc`);
  }

}
