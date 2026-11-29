/** Il wizard del primo avvio, in quattro passi.
 *
 *  Vive in un documento suo, `onboarding.html`, ospitato da `onboarding-app.js`:
 *  non appartiene ne' alla casa ne' all'officina. Era un «modo» dell'officina, e
 *  quando la casa e' diventata il documento di partenza nessuno ci arrivava piu',
 *  perche' il controllo del primo avvio stava solo nell'officina. Dall'host
 *  vuole soltanto `window.mobileApp.whenShellReady`. */

import { api } from './shared/api-client.js';
import { escapeHtml, showToast } from './shared/utils.js';
import { i18n } from './shared/i18n.js';
import { runImportFlow } from './shared/backup-flow.js';
import { TelegramPairingWidget } from './shared/telegram-pairing.js';
import { BatteryExemptionCard } from './shared/battery-exemption.js';
import { getProviderBrand } from './shared/provider-brand.js';
// Con l'autocorrezione accesa «http://» diventava «Http:/» e partiva cosi'.
import { DEFAULT_API_BASE, NO_AUTOCORRECT, normalizeApiBase } from './shared/api-base.js';
import { MOTIONS, MotionChannels } from './shared/mascot-motion.js';
import { DEFAULT_BOT_NAME } from './shared/bot-name.js';
import { CATALOG_NOTE_KEYS, PROBE_KINDS, PROBE_SAVE_ANYWAY } from './shared/model-catalog.js';

/* `PROBE_SAVE_ANYWAY` e `PROBE_KINDS` stanno in `shared/model-catalog.js`: la
   stessa regola vale per un provider aggiunto dalla casa. */

/* ── Mini Jenny sul footer ──
   Decorativa, fuori da #onboarding-content (che viene ri-renderizzato a ogni
   step): cade dall'alto allungandosi, si schiaccia all'impatto, resta
   stordita, si rialza caricando le gambe, poi saluta. I gesti sono quelli
   della mascotte (shared/mascot-motion.js) e il saluto e' lo stesso, con gli
   stessi due fotogrammi; l'arte di riposo qui e' quella cotta, faccia
   compresa, in una img sola. */
const JENNY_POSES = {
  fall: '/html-mobile/assets/jenny-fall.webp',
  ground: '/html-mobile/assets/jenny-ground.webp',
  hello1: '/html-mobile/assets/jenny-hello1.webp',
  hello2: '/html-mobile/assets/jenny-hello2.webp',
  idle: '/html-mobile/assets/jenny-idle.webp',
};
const GROUND_HOLD_MS = 800; // stordita a terra prima di rialzarsi
const REWAVE_EVERY_MS = 5000; // ogni tanto risaluta
/* Nella rialzata la posa a terra lascia il posto a quella in piedi quando le
   gambe sono cariche: il 35% del gesto, dove il keyframe `jenny-getup` passa
   dallo schiacciamento all'allungo. */
const GETUP_SWAP_MS = Math.round(MOTIONS.squash.getup * 0.35);

/* Il suffisso delle chiavi i18n dei segnaposto dello step 1, per formato: il
   nome e la chiave d'esempio erano quelli di Claude anche scegliendo OpenAI. */
const PLACEHOLDER_SUFFIX = {
  'openai_compat': 'Openai',
  'anthropic': 'Anthropic',
};


export class OnboardingController {
  constructor() {
    this.contentEl = document.getElementById('onboarding-content');
    /* I ganci delle estensioni sul primo passo (v. `addWelcomeExtension`). */
    this._welcomeHooks = [];
    this.step = 0;
    this.format = null;
    this.providerName = '';
    this.apiKey = '';
    this.apiBase = '';
    this.model = '';
    this.botName = DEFAULT_BOT_NAME;
    this.models = [];
    // Formato, chiave e indirizzo con cui e' stata chiesta la lista dello step
    // 2: se al ritorno sono cambiati, il modello scelto era di un altro
    // provider e non vale piu'.
    this._modelsFor = null;
    this._showCustomModel = false;
    // Lo stato del server quando la lista dei modelli è vuota (`rejected`,
    // `not_configured`, ...): dice quale frase mostrare.
    this._modelsStatus = '';
    // Il tipo dell'ultima domanda di prova fallita (`onboarding.probe.<tipo>`),
    // o null: niente è stato salvato e lo step 2 mostra l'avviso.
    this._probeFailure = null;
    this.saving = false;
    // Token della fetch modelli: la risposta che torna dopo un cambio di step
    // scriverebbe nel form nuovo (o riaprirebbe il campo custom su uno step che
    // non ce l'ha). Monotono, si invalida uscendo dallo step 2.
    this._modelsToken = 0;
    this.jennyEl = null;
    this.jennyImg = null;
    this._jennyMotions = null;
    this._jennyTimers = [];
  }

  activate() {
    this.render();
    // La caduta deve partire a loading nativo sparito: se scatta durante il
    // boot (WebView ancora nascosto), scorre invisibile e se ne vede solo la
    // coda. whenShellReady la posticipa al momento giusto (o subito nel browser).
    window.mobileApp.whenShellReady(() => this._startJenny());
  }

  /* Tasto Indietro hardware: risale di uno step, esattamente come il pulsante
     "Indietro" del wizard. Consuma *sempre* la pressione — dall'onboarding non
     si esce col back (step 0 non ha un prima, e dallo step 3 la config è già
     salvata: tornare indietro riaprirebbe un form che non ha più effetto).

     C'era un'eccezione — il wizard riaperto da Impostazioni, che allo step 0
     doveva poter *uscire* — e se n'è andata il 21/09/2026 col resto di quella
     strada: «Riesegui configurazione» era uscito il 20/09 per una ragione
     misurata (`save_onboarding` **sostituisce** l'elenco dei provider invece di
     aggiungere, quindi rifare il giro cancellava le marche già messe), ma la
     porta per rientrarci era rimasta lì senza maniglia da nessuno dei due lati.
     Adesso l'unico modo di essere qui è il primo avvio, e dal primo avvio non
     si esce. */
  handleBack() {
    // Salvataggio in volo: la config sta già partendo verso il gateway e lo
    // step successivo è deciso. Rimettere a schermo il form precedente
    // mostrerebbe campi che non hanno più effetto, e la continuazione di
    // `_save()` ci scriverebbe sopra lo step 3 un istante dopo. La pressione si
    // consuma e non produce niente: è l'unico caso in cui va bene, perché a
    // schermo c'è già l'overlay di caricamento.
    if (this.saving) return true;
    if (this.step === 1) this._goToStep0();
    else if (this.step === 2) this._goBackToStep1();
    return true;
  }

  deactivate() {
    // Una fetch modelli in volo non deve più scrivere niente: al rientro il
    // wizard riparte dallo step in cui era, e il form è stato ri-renderizzato.
    this._modelsToken++;
    this._stopJenny();
    if (this._tgWidget) {
      this._tgWidget.destroy();
      this._tgWidget = null;
    }
  }

  render() {
    if (!this.contentEl) return;
    switch (this.step) {
      case 0: this._renderStep0(); break;
      case 1: this._renderStep1(); break;
      case 2: this._renderStep2(); break;
      case 3: this._renderStep3(); break;
    }
    this._dockJenny();
    this._announceStep();
  }

  /* La mini Jenny sta in fondo al contenuto, nello stesso contenitore che
     scorre: un passo piu' alto dello schermo (il Drive nella build play) la
     spinge sotto invece di finirle sotto. Il ridisegno di un passo riscrive
     `contentEl`, quindi va rimessa ogni volta; e' lo stesso elemento, e i suoi
     gesti continuano. */
  _dockJenny() {
    if (this.jennyEl && this.contentEl && this.contentEl.lastElementChild !== this.jennyEl) {
      this.contentEl.appendChild(this.jennyEl);
    }
  }

  /* Un passo nuovo si dice: il fuoco va al suo titolo, cosi' un lettore di
     schermo legge dove sei invece di restare su un bottone che non c'e' piu'.
     Solo quando il passo cambia: un ridisegno dello stesso passo (la lista dei
     modelli che arriva) non deve strappare il fuoco dal campo in cui scrivi. */
  _announceStep() {
    if (this._announcedStep === this.step) return;
    this._announcedStep = this.step;
    const heading = this.contentEl?.querySelector('.onboarding-heading');
    if (!heading) return;
    heading.setAttribute('tabindex', '-1');
    heading.focus?.({ preventScroll: true });
  }

  _progress() {
    const dots = [];
    for (let i = 0; i < 4; i++) {
      const cls = i < this.step ? 'onboarding-dot done' : i === this.step ? 'onboarding-dot active' : 'onboarding-dot';
      dots.push(`<div class="${cls}" aria-hidden="true"></div>`);
    }
    /* I pallini non si leggono: una barra di avanzamento si'. */
    const label = escapeHtml(i18n.t('onboarding.stepOf', { n: this.step + 1, of: 4 }));
    return `<div class="onboarding-progress" role="progressbar" aria-valuemin="1" aria-valuemax="4" aria-valuenow="${this.step + 1}" aria-label="${label}">${dots.join('')}</div>`;
  }

  // ── Step 0: Format ──────────────────────────────────────────────────

  _renderStep0() {
    this.contentEl.innerHTML = `
      <div class="onboarding-step onboarding-center">
        <h2 class="onboarding-heading">${i18n.t('onboarding.selectFormat')}</h2>
        <p class="onboarding-desc">${i18n.t('onboarding.selectFormatDesc')}</p>
        ${this._progress()}
        <div class="format-cards">
          <button class="format-card${this.format === 'openai_compat' ? ' selected' : ''}" data-format="openai_compat" aria-pressed="${this.format === 'openai_compat'}">
            <i class="ti ti-brand-openai" aria-hidden="true"></i>
            <span class="format-label">${i18n.t('settings.openaiCompat')}</span>
            <span class="format-hint">${i18n.t('onboarding.openaiCompatHint')}</span>
          </button>
          <button class="format-card${this.format === 'anthropic' ? ' selected' : ''}" data-format="anthropic" aria-pressed="${this.format === 'anthropic'}">
            ${getProviderBrand('anthropic').logo}
            <span class="format-label">${i18n.t('onboarding.anthropicCompat')}</span>
            <span class="format-hint">${i18n.t('onboarding.anthropicCompatHint')}</span>
          </button>
        </div>
        <div class="onboarding-nav onboarding-nav-center">
          <button id="btn-next-0" class="onboarding-btn onboarding-btn-primary onboarding-btn-lg" ${this.format ? '' : 'disabled'}>${i18n.t('onboarding.next')}</button>
        </div>
        <div class="onboarding-ext-welcome" id="onboarding-ext-welcome"></div>
        <button id="btn-restore-backup" class="onboarding-btn" style="margin-top:18px;opacity:.85">
          <i class="ti ti-file-import" aria-hidden="true"></i> ${i18n.t('onboarding.restoreFromBackup')}
        </button>
        <p class="onboarding-desc" id="onboarding-restore-hint" style="font-size:11px;margin-top:6px">${i18n.t('onboarding.restoreFromBackupHint')}</p>
      </div>`;

    this.contentEl.querySelectorAll('.format-card').forEach(card => {
      card.addEventListener('click', () => this._selectFormat(card.dataset.format));
    });
    this.contentEl.querySelector('#btn-next-0').addEventListener('click', () => this._goToStep1());
    // Ripristino da backup: al riavvio post-restore la config importata ha già
    // i provider, quindi first_run è false e il guscio nativo riparte dalla
    // casa (`?mode=chat`). Qui non c'è niente da ripulire: nessun marcatore,
    // nessun dock da riaccendere — il riavvio lo fa `runImportFlow`.
    this.contentEl.querySelector('#btn-restore-backup').addEventListener('click', () => {
      runImportFlow();
    });
    const slot = this.contentEl.querySelector('#onboarding-ext-welcome');
    for (const hook of this._welcomeHooks) {
      try {
        hook(slot, {
          fileButton: this.contentEl.querySelector('#btn-restore-backup'),
          fileHint: this.contentEl.querySelector('#onboarding-restore-hint'),
        });
      } catch (err) {
        console.error('Onboarding extension failed:', err);
      }
    }
  }

  /** Il gancio di un'estensione sul primo passo (`shared/extensions.js`):
   *  `hook(slot, {fileButton, fileHint})` a ogni disegno del passo, con lo
   *  spazio sopra il ripristino da file e i due pezzi di quel ripristino. */
  addWelcomeExtension(hook) {
    this._welcomeHooks.push(hook);
    if (this.step === 0 && this.contentEl?.querySelector('#onboarding-ext-welcome')) {
      this._renderStep0();
    }
  }

  _selectFormat(format) {
    if (format !== this.format) this.model = '';
    this.format = format;
    this.contentEl.querySelectorAll('.format-card').forEach((c) => {
      c.classList.remove('selected');
      c.setAttribute('aria-pressed', 'false');
    });
    const picked = this.contentEl.querySelector(`[data-format="${format}"]`);
    picked.classList.add('selected');
    picked.setAttribute('aria-pressed', 'true');
    this.contentEl.querySelector('#btn-next-0').disabled = false;
  }

  _goToStep1() {
    if (!this.format) return;
    this.step = 1;
    this.render();
  }

  // ── Step 1: Credentials ─────────────────────────────────────────────

  _renderStep1() {
    const defaults = DEFAULT_API_BASE;
    const suffix = PLACEHOLDER_SUFFIX[this.format] || 'Openai';
    // Nasce acceso se nome e chiave ci sono gia' (ritorno da Indietro): prima
    // era spento fisso, e si riaccendeva solo scrivendo in un campo.
    const canContinue = this.providerName && this.apiKey;

    this.contentEl.innerHTML = `
      <div class="onboarding-step onboarding-center">
        <h2 class="onboarding-heading">${i18n.t('onboarding.connectProvider')}</h2>
        ${this._progress()}
        <div class="onboarding-field">
          <label class="onboarding-label" for="provider-name">${i18n.t('onboarding.providerName')}</label>
          <input type="text" class="onboarding-input" id="provider-name" ${NO_AUTOCORRECT}
                 placeholder="${i18n.t(`onboarding.providerNamePlaceholder${suffix}`)}" value="${escapeHtml(this.providerName)}">
          <span class="onboarding-hint">${i18n.t('onboarding.providerNameHint')}</span>
        </div>
        <div class="onboarding-field">
          <label class="onboarding-label" for="api-key">${i18n.t('settings.apiKey')}</label>
          <input type="password" class="onboarding-input" id="api-key" ${NO_AUTOCORRECT} data-lpignore="true"
                 placeholder="${i18n.t(`onboarding.apiKeyPlaceholder${suffix}`)}" value="${escapeHtml(this.apiKey)}">
        </div>
        <div class="onboarding-field">
          <label class="onboarding-label" for="api-base">${i18n.t('settings.baseUrl')}</label>
          <input type="url" inputmode="url" class="onboarding-input" id="api-base" ${NO_AUTOCORRECT}
                 placeholder="${escapeHtml(defaults[this.format] || '')}" value="${escapeHtml(this.apiBase)}">
          <span class="onboarding-hint">${i18n.t('onboarding.baseUrlHint')}</span>
        </div>
        <div class="onboarding-nav">
          <button class="onboarding-btn onboarding-btn-secondary" id="btn-back-1">${i18n.t('header.back')}</button>
          <button class="onboarding-btn onboarding-btn-primary" id="btn-next-1" ${canContinue ? '' : 'disabled'}>${i18n.t('onboarding.next')}</button>
        </div>
      </div>`;

    ['provider-name', 'api-key', 'api-base'].forEach(id => {
      const el = this.contentEl.querySelector(`#${id}`);
      if (el) el.addEventListener('input', () => this._validateStep1());
    });
    this.contentEl.querySelector('#btn-back-1').addEventListener('click', () => this._goToStep0());
    this.contentEl.querySelector('#btn-next-1').addEventListener('click', () => this._goToStep2());
  }

  _validateStep1() {
    const name = this.contentEl.querySelector('#provider-name').value.trim();
    const key = this.contentEl.querySelector('#api-key').value.trim();
    this.contentEl.querySelector('#btn-next-1').disabled = !(name.length > 0 && key.length > 0);
  }

  /** Travasa i campi dello step 1 nello stato prima che il DOM che li contiene
   *  venga rimpiazzato. `_renderStep1` li ridisegna dai valori dello stato,
   *  quindi ciò che non è catturato qui è semplicemente perso. */
  _captureStep1() {
    const name = this.contentEl?.querySelector('#provider-name');
    const key = this.contentEl?.querySelector('#api-key');
    const base = this.contentEl?.querySelector('#api-base');
    if (name) this.providerName = name.value.trim();
    if (key) this.apiKey = key.value.trim();
    if (base) this.apiBase = base.value.trim();
  }

  /** L'impronta del provider per cui si chiede la lista dei modelli. */
  _modelsFingerprint() {
    return `${this.format}|${this.apiKey}|${this.apiBase}`;
  }

  /* Cattura i campi come fa il gemello `_goBackToStep1`. Prima non li
     catturava: tornare allo step 0 — col pulsante "Indietro" o col tasto
     hardware — cancellava nome provider, chiave API e base URL appena
     digitati, e la chiave è la cosa più scomoda da riscrivere. */
  _goToStep0() {
    this._captureStep1();
    this._modelsToken++;
    this.step = 0;
    this.render();
  }

  _goToStep2() {
    this._captureStep1();
    // L'indirizzo storpiato si dice qui, prima di chiedere i modelli a un
    // indirizzo che non esiste; «Http://» si corregge da solo.
    const base = normalizeApiBase(this.apiBase);
    if (base.error) {
      showToast(i18n.t('settings.baseUrlInvalid'), 'error');
      this.contentEl?.querySelector('#api-base')?.focus();
      return;
    }
    this.apiBase = base.value;
    // Il modello scelto prima vale solo per lo stesso provider: cambiati
    // formato, chiave o indirizzo, Launch partiva col modello dell'altro.
    const fingerprint = this._modelsFingerprint();
    if (this._modelsFor !== null && this._modelsFor !== fingerprint) this.model = '';
    this._modelsFor = fingerprint;
    this.step = 2;
    this._loadModels();
  }

  // ── Step 2: Model + Launch ──────────────────────────────────────────

  async _loadModels() {
    // La fetch dura secondi: nel frattempo l'utente può essere tornato allo
    // step 1 (o allo 0, o uscito dalla sezione). Senza token la risposta in
    // ritardo scriveva nel DOM dello step nuovo — o, dal ramo d'errore,
    // riapriva il campo "modello personalizzato" su un form che non ce l'ha.
    const token = ++this._modelsToken;
    // Il fallback custom si rivaluta a ogni fetch: se la lista arriva, sparisce.
    this._showCustomModel = false;
    this._renderStep2();
    const listEl = this.contentEl.querySelector('#model-list');
    listEl.innerHTML = `<div class="onboarding-hint" style="padding:12px">${i18n.t('onboarding.loadingModels')}</div>`;

    try {
      const apiBase = this.apiBase || DEFAULT_API_BASE[this.format] || '';
      const { rpc } = await import('./shared/rpc-client.js');
      const resp = await rpc.providerModels({
        provider: this.providerName || this.format, apiKey: this.apiKey, apiBase, format: this.format,
      });
      if (token !== this._modelsToken) return;
      this.models = (resp.models || []).map(m => m.id || m);
      // Il backend risponde 200 anche quando la lista è vuota (credenziale
      // rifiutata, errore di rete, base URL mancante, ...) e dice il perché in
      // `status`. Si dice con la frase della casa e dell'officina, non col
      // `message` del server, che è inglese.
      this._modelsStatus = this.models.length ? '' : (resp.status || '');
      this._renderModelList();
    } catch (e) {
      if (token !== this._modelsToken) return;
      listEl.innerHTML = `<div class="onboarding-hint" style="padding:12px">${i18n.t('onboarding.couldNotFetch')}</div>`;
      this._showCustomModelField();
    }
  }

  /** Perché la lista è vuota, nella lingua dell'utente. */
  _modelsNote() {
    const keys = {
      ...CATALOG_NOTE_KEYS,
      missing_api_base: 'onboarding.modelsNeedBase',
      error: 'onboarding.couldNotFetch',
    };
    return i18n.t(keys[this._modelsStatus] || 'onboarding.noModels');
  }

  _renderStep2() {
    const modelListId = 'model-list-' + Date.now();
    this.contentEl.innerHTML = `
      <div class="onboarding-step onboarding-center">
        <h2 class="onboarding-heading">${i18n.t('onboarding.selectModel')}</h2>
        ${this._progress()}
        <div class="onboarding-field">
          <label class="onboarding-label" for="model-search">${i18n.t('onboarding.searchModels')}</label>
          <input type="text" class="onboarding-input" id="model-search" placeholder="${i18n.t('onboarding.searchModelsPlaceholder')}"
                 autocomplete="off">
        </div>
        <div class="onboarding-model-list" id="model-list">
          <div class="onboarding-hint" style="padding:12px">${i18n.t('onboarding.loadingModels')}</div>
        </div>
        <div class="onboarding-selected-model" id="selected-model-display" style="${this.model ? '' : 'display:none'}">
          <span class="onboarding-selected-label">${i18n.t('onboarding.selected')}:</span>
          <strong>${escapeHtml(this.model || '')}</strong>
        </div>
        <div class="onboarding-field" id="custom-model-field" style="${this._showCustomModel ? '' : 'display:none'}">
          <label class="onboarding-label" for="custom-model">${i18n.t('onboarding.orCustomModel')}</label>
          <input type="text" class="onboarding-input" id="custom-model" placeholder="${i18n.t('onboarding.customModelPlaceholder')}"
                 value="${escapeHtml(this.model)}">
        </div>
        <div class="onboarding-field">
          <label class="onboarding-label" for="bot-name">${i18n.t('onboarding.botName')}</label>
          <input type="text" class="onboarding-input" id="bot-name" value="${escapeHtml(this.botName)}">
        </div>
        <div class="onboarding-summary" id="summary-display" style="display:none"></div>
        <div class="onboarding-probe" id="probe-notice" role="alert" hidden></div>
        <div class="onboarding-nav">
          <button class="onboarding-btn onboarding-btn-secondary" id="btn-back-2">${i18n.t('header.back')}</button>
          <button class="onboarding-btn onboarding-btn-primary" id="btn-launch" ${this.model ? '' : 'disabled'}>${i18n.t('onboarding.launch')}</button>
        </div>
      </div>`;

    const searchInput = this.contentEl.querySelector('#model-search');
    const listEl = this.contentEl.querySelector('#model-list');
    const customInput = this.contentEl.querySelector('#custom-model');
    const nameInput = this.contentEl.querySelector('#bot-name');

    if (searchInput) {
      searchInput.addEventListener('input', () => this._filterModels());
    }
    if (customInput) {
      customInput.addEventListener('input', () => {
        this.model = customInput.value.trim();
        this._clearProbeFailure();
        this.contentEl.querySelectorAll('.onboarding-model-item').forEach(el => el.classList.remove('selected'));
        this._updateSelectedDisplay();
        this._validateLaunch();
      });
    }
    if (nameInput) {
      nameInput.addEventListener('input', () => { this.botName = nameInput.value; });
    }
    this.contentEl.querySelector('#btn-back-2').addEventListener('click', () => this._goBackToStep1());
    this.contentEl.querySelector('#btn-launch').addEventListener('click', () => this._save());
    // Un ridisegno dello step (la lista dei modelli che arriva) non perde
    // l'avviso della prova: resta finché non si riprova o si cambia qualcosa.
    if (this._probeFailure) this._showProbeFailure(this._probeFailure);
  }

  /** La domanda di prova non è andata: cosa dire e cosa si può fare.
   *  Niente è stato salvato; i bottoni portano dove si ripara. */
  _showProbeFailure(kind) {
    this._probeFailure = kind;
    const box = this.contentEl?.querySelector('#probe-notice');
    if (!box) return;
    const fixesModel = kind === 'model';
    const actions = [
      fixesModel
        ? `<button class="onboarding-btn onboarding-btn-secondary" type="button" data-probe-action="model">${i18n.t('onboarding.probe.changeModel')}</button>`
        : `<button class="onboarding-btn onboarding-btn-secondary" type="button" data-probe-action="key">${i18n.t('onboarding.probe.changeKey')}</button>`,
      `<button class="onboarding-btn onboarding-btn-secondary" type="button" data-probe-action="retry">${i18n.t('onboarding.probe.retry')}</button>`,
    ];
    const anyway = PROBE_SAVE_ANYWAY.has(kind);
    if (anyway) {
      actions.push(`<button class="onboarding-btn onboarding-btn-primary" type="button" data-probe-action="anyway">${i18n.t('onboarding.probe.saveAnyway')}</button>`);
    }
    box.innerHTML = `
      <p class="onboarding-probe-text">${escapeHtml(i18n.t(`onboarding.probe.${kind}`))}</p>
      ${anyway ? `<p class="onboarding-hint">${escapeHtml(i18n.t('onboarding.probe.mayBeRight'))}</p>` : ''}
      <div class="onboarding-probe-actions">${actions.join('')}</div>`;
    box.hidden = false;
    box.querySelector('[data-probe-action="key"]')?.addEventListener('click', () => {
      this._goBackToStep1();
      const key = this.contentEl?.querySelector('#api-key');
      if (key) { key.focus(); key.select?.(); }
    });
    box.querySelector('[data-probe-action="model"]')?.addEventListener('click', () => {
      this._clearProbeFailure();
      this._showCustomModelField();
      this.contentEl?.querySelector('#custom-model')?.focus();
    });
    box.querySelector('[data-probe-action="retry"]')?.addEventListener('click', () => this._save());
    box.querySelector('[data-probe-action="anyway"]')?.addEventListener(
      'click', () => this._save({ skipProbe: true }),
    );
    box.scrollIntoView?.({ block: 'nearest' });
  }

  _clearProbeFailure() {
    this._probeFailure = null;
    const box = this.contentEl?.querySelector('#probe-notice');
    if (box) { box.hidden = true; box.innerHTML = ''; }
  }

  _renderModelList() {
    const listEl = this.contentEl.querySelector('#model-list');
    if (!listEl) return;
    if (!this.models.length) {
      listEl.innerHTML = `<div class="onboarding-hint" style="padding:12px">${escapeHtml(this._modelsNote())}</div>`;
      this._showCustomModelField();
      return;
    }
    listEl.innerHTML = this.models.map(m => `
      <div class="onboarding-model-item${this.model === m ? ' selected' : ''}" data-model="${escapeHtml(m)}" role="button" tabindex="0" aria-pressed="${this.model === m}">
        ${escapeHtml(m)}
      </div>
    `).join('');

    listEl.querySelectorAll('.onboarding-model-item').forEach(item => {
      /* Un div che fa da bottone: per un lettore di schermo e per una
         tastiera lo e' davvero (ruolo, fuoco, Invio e Spazio). */
      item.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          item.click();
        }
      });
      item.addEventListener('click', () => {
        this.model = item.dataset.model;
        this._clearProbeFailure();
        this.contentEl.querySelector('#custom-model').value = '';
        listEl.querySelectorAll('.onboarding-model-item').forEach((el) => {
          el.classList.remove('selected');
          el.setAttribute('aria-pressed', 'false');
        });
        item.classList.add('selected');
        item.setAttribute('aria-pressed', 'true');
        this._updateSelectedDisplay();
        this._validateLaunch();
      });
    });

    // Watchdog: su viewport bassi (Titan 2) il flex può collassare la lista a
    // ~2px pur avendola renderizzata — nessun errore JS, modelli invisibili.
    // Se succede ancora, auto-ripara inline e segnala al gateway.
    requestAnimationFrame(() => {
      if (!this.models.length || !listEl.isConnected) return;
      const h = listEl.getBoundingClientRect().height;
      if (h >= 24) return;
      listEl.style.flexShrink = '0';
      listEl.style.minHeight = '120px';
      api.clientLog(
        'warning',
        'onboarding-model-list',
        `list collapsed to ${Math.round(h)}px with ${this.models.length} models `
          + `(viewport ${window.innerWidth}x${window.innerHeight}); self-healed inline`,
      );
    });
  }

  _filterModels() {
    const query = this.contentEl.querySelector('#model-search').value.toLowerCase();
    this.contentEl.querySelectorAll('.onboarding-model-item').forEach(el => {
      el.style.display = el.dataset.model.toLowerCase().includes(query) ? '' : 'none';
    });
  }

  _updateSelectedDisplay() {
    const display = this.contentEl.querySelector('#selected-model-display');
    if (!display) return;
    if (this.model) {
      display.style.display = '';
      display.querySelector('strong').textContent = this.model;
    } else {
      display.style.display = 'none';
    }
  }

  _validateLaunch() {
    const btn = this.contentEl.querySelector('#btn-launch');
    if (btn) btn.disabled = !this.model;
  }

  /* Il campo custom è il fallback: appare solo se la lista modelli non
     arriva (endpoint /models assente o fetch fallito). */
  _showCustomModelField() {
    this._showCustomModel = true;
    const field = this.contentEl.querySelector('#custom-model-field');
    if (field) field.style.display = '';
  }

  _goBackToStep1() {
    // Si torna a cambiare la chiave o l'indirizzo: l'esito della prova era
    // della chiave di prima.
    this._probeFailure = null;
    const nameEl = this.contentEl?.querySelector('#bot-name');
    if (nameEl) this.botName = nameEl.value.trim() || DEFAULT_BOT_NAME;
    this._modelsToken++;
    this.step = 1;
    this.render();
  }

  // ── Save ────────────────────────────────────────────────────────────

  /** «Avvia»: il server prova la chiave con una domanda vera e solo se il
   *  provider risponde salva. *skipProbe* è «Salva lo stesso», offerto solo
   *  dopo un guasto che non dice niente della chiave (`PROBE_SAVE_ANYWAY`). */
  async _save({ skipProbe = false } = {}) {
    if (this.saving) return;
    this.saving = true;

    this.botName = this.contentEl.querySelector('#bot-name').value.trim() || DEFAULT_BOT_NAME;
    const model = this.model;
    if (!model) {
      showToast(i18n.t('onboarding.selectOrEnterModel'), 'error');
      this.saving = false;
      return;
    }

    this._clearProbeFailure();
    this._showLoadingOverlay(skipProbe);
    try {
      const { rpc } = await import('./shared/rpc-client.js');
      const result = await rpc.saveOnboarding({
        provider_name: this.providerName,
        format: this.format,
        api_key: this.apiKey,
        api_base: this.apiBase,
        model,
        bot_name: this.botName,
        locale: i18n.locale,
        skip_probe: skipProbe,
      });
      this._hideLoadingOverlay();
      this.saving = false;
      if (result && result.ok === false) {
        // Non salvato: si resta qui, con l'avviso e i bottoni per ripararlo.
        // Un tipo che questo client non conosce si dice come un errore qualsiasi.
        this._showProbeFailure(PROBE_KINDS.has(result.probe) ? result.probe : 'generic');
        return;
      }
      // Config salvata e agente in avvio: lo step Telegram è opzionale e
      // saltabile, il completamento vero avviene in _complete().
      this.step = 3;
      this.render();
    } catch (err) {
      this._hideLoadingOverlay();
      // Un rifiuto del server (`err.code`) porta una ragione in inglese: si
      // dice la frase generica. Quelli del client (gateway spento, tempo
      // scaduto) sono già nella lingua dell'utente.
      showToast(
        (!err?.code && err?.message) || i18n.t('onboarding.failedToSave'),
        'error',
      );
      this.saving = false;
    }
  }

  // ── Step 3: Telegram (opzionale) ────────────────────────────────────

  _renderStep3() {
    this.contentEl.innerHTML = `
      <div class="onboarding-step onboarding-center">
        <h2 class="onboarding-heading">${i18n.t('onboarding.telegram.title')}</h2>
        <p class="onboarding-desc">${i18n.t('onboarding.telegram.desc')}</p>
        ${this._progress()}
        <div id="tg-pairing-widget"></div>
        <div id="battery-exempt-card" style="margin-top:18px"></div>
        <button id="btn-skip-telegram" class="onboarding-btn" style="margin-top:18px;opacity:.85">
          ${i18n.t('onboarding.telegram.skip')}
        </button>
      </div>`;

    if (this._tgWidget) this._tgWidget.destroy();
    this._tgWidget = new TelegramPairingWidget(
      this.contentEl.querySelector('#tg-pairing-widget'),
      {
        mode: 'onboarding',
        onPaired: () => {
          showToast(i18n.t('onboarding.telegram.pairedToast'), 'info');
          const skip = this.contentEl.querySelector('#btn-skip-telegram');
          if (skip) skip.textContent = i18n.t('onboarding.telegram.finish');
        },
      },
    );
    this._tgWidget.refresh();

    /* Esenzione batteria: chiesta qui e non solo dentro la card Telegram,
       perché il doze differisce cron, promemoria e controlli proattivi anche
       a chi salta questo passo. Non è uno step suo — sarebbe un quinto muro
       davanti alla chat — ma un riquadro che si disegna solo su Android e
       solo se l'esenzione manca davvero. */
    if (this._batteryCard) this._batteryCard.destroy();
    this._batteryCard = new BatteryExemptionCard(
      this.contentEl.querySelector('#battery-exempt-card'),
      { tone: 'notice' },
    );
    this._batteryCard.render();

    this.contentEl.querySelector('#btn-skip-telegram')
      .addEventListener('click', () => this._complete());
  }

  _complete() {
    if (this._tgWidget) {
      this._tgWidget.destroy();
      this._tgWidget = null;
    }
    if (this._batteryCard) {
      this._batteryCard.destroy();
      this._batteryCard = null;
    }
    // Alla casa, su Jenny, dove il saluto scritto da `onboarding.save` aspetta.
    // `replace`: Indietro dalla casa non deve riportare a un wizard concluso.
    api.navigate('/html-mobile/', { replace: true });
  }

  /** *skipProbe*: si salva senza domanda di prova, e la riga sotto il titolo
   *  non la promette. */
  _showLoadingOverlay(skipProbe = false) {
    let overlay = document.getElementById('onboarding-loading-overlay');
    if (!overlay) {
      overlay = document.createElement('div');
      overlay.id = 'onboarding-loading-overlay';
      overlay.className = 'onboarding-loading-overlay';
      /* Si annuncia: mentre la prova gira, il resto della pagina tace. */
      overlay.setAttribute('role', 'status');
      overlay.setAttribute('aria-live', 'polite');
      overlay.innerHTML = `
        <div class="onboarding-loading-content">
          <div class="onboarding-spinner"></div>
          <h2>${i18n.t('onboarding.configuring')}</h2>
          <p data-overlay-desc></p>
        </div>`;
      document.body.appendChild(overlay);
    }
    const desc = overlay.querySelector('[data-overlay-desc]');
    if (desc) {
      desc.textContent = i18n.t(skipProbe ? 'onboarding.configuringDesc' : 'onboarding.probe.trying');
    }
    overlay.style.display = 'flex';
  }

  _hideLoadingOverlay() {
    const overlay = document.getElementById('onboarding-loading-overlay');
    if (overlay) overlay.style.display = 'none';
  }

  // ── Mini Jenny ──────────────────────────────────────────────────────

  _startJenny() {
    const view = document.getElementById('view-onboarding');
    if (!view) return;
    this._stopJenny();

    if (!this.jennyEl) this._buildJenny(view);

    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      this.jennyImg.src = JENNY_POSES.idle;
      return;
    }

    // Precarica le pose: al primo swap non deve esserci un frame vuoto.
    Object.values(JENNY_POSES).forEach((src) => { new Image().src = src; });

    // Cade -> tonfo -> stordita -> si rialza -> saluta, e ogni tanto risaluta.
    const m = this._jennyMotions;
    this.jennyImg.src = JENNY_POSES.fall;
    m.play('squash', 'fall', () => {
      this.jennyImg.src = JENNY_POSES.ground;
      m.play('squash', 'impact');
      this._jennyAfter(GROUND_HOLD_MS, () => {
        m.play('squash', 'getup', () => this._jennyGreet());
        this._jennyAfter(GETUP_SWAP_MS, () => { this.jennyImg.src = JENNY_POSES.idle; });
      });
    });
  }

  /* Lo stesso stack della mascotte: il livello dei gesti, il riposo (qui una
     img sola, l'arte cotta) e i due fotogrammi del saluto nei loro
     contenitori, che il CSS accende. */
  _buildJenny(view) {
    const el = document.createElement('div');
    el.className = 'onboarding-jenny';
    el.setAttribute('aria-hidden', 'true');
    const squash = document.createElement('div');
    squash.className = 'jenny-squash';
    const stack = document.createElement('div');
    stack.className = 'jenny-art-stack';
    const rest = document.createElement('div');
    rest.className = 'jenny-rest';
    const img = document.createElement('img');
    img.alt = '';
    img.draggable = false;
    rest.appendChild(img);
    const wave = document.createElement('div');
    wave.className = 'jenny-wave';
    for (const [key, src] of [['a', JENNY_POSES.hello1], ['b', JENNY_POSES.hello2]]) {
      const frame = document.createElement('div');
      frame.className = `jenny-wave-${key}`;
      const im = document.createElement('img');
      im.src = src;
      im.alt = '';
      im.draggable = false;
      frame.appendChild(im);
      wave.appendChild(frame);
    }
    stack.append(rest, wave);
    squash.appendChild(stack);
    el.appendChild(squash);
    (this.contentEl || view).appendChild(el);
    this.jennyEl = el;
    this.jennyImg = img;
    this._jennyMotions = new MotionChannels(el);
  }

  _jennyGreet() {
    this._jennyMotions.play('squash', 'greet', () => {
      this._jennyAfter(REWAVE_EVERY_MS, () => this._jennyGreet());
    });
  }

  _stopJenny() {
    this._jennyTimers.forEach(clearTimeout);
    this._jennyTimers = [];
    this._jennyMotions?.stopAll();
  }

  _jennyAfter(ms, fn) {
    this._jennyTimers.push(setTimeout(fn, ms));
  }
}
