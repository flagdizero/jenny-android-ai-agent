/** Quel che si **fa** con una voce del cassetto: aprirla, e la sua scheda.
 *
 *  I dati stanno in `shared/apps-source.js`; queste sono le azioni.
 *
 *  **Il codice e' quello di prima, spostato e non riscritto.** Le uniche
 *  differenze sono dichiarate e sono tre: i dati si chiedono alla sorgente
 *  invece di tenerli qui; non c'e' piu' nessuna schermata da ridisegnare, e
 *  chi guarda lo scopre dall'avviso della sorgente; e le due cose che sono
 *  state tolte per intero — le **skill**, che nel cassetto non erano mai
 *  entrate perche' non si lanciano, e **«nascondi»**, che se n'e' andato con
 *  la schermata che lo ospitava ed e' tornato il 12/12/2026 nella scheda di
 *  un'app Android.
 *
 *  `shell` e' l'unico appiglio al guscio, e ne serve uno solo: mandare un
 *  messaggio in chat. «Modifica una Jenny App» non apre nessun editor — scrive
 *  una richiesta a Jenny.
 */

import { api } from './api-client.js';
import { escapeHtml, showToast, showUndo } from './utils.js';
import { rpc } from './rpc-client.js';
import { confirmDialog, promptDialog } from './dialog.js';
import { i18n } from './i18n.js';
import { currentTheme, themeTokens } from './theme.js';
import { keepSheetHeight } from './sheet.js';

/** L'`<iframe>` di una Jenny App, senza decidere dove va a finire.
 *
 *  Estratta da `openApp` il 22/09/2026: la casa monta la stessa cornice
 *  **dentro una pagina** invece che in un velo a tutto schermo (tavola
 *  `PaginaApp`), e le due non devono divergere — l'indirizzo porta il token e
 *  i colori del tema, e sbagliarne uno vuol dire un'app che si apre bianca o
 *  che non parla col gateway.
 *
 *  `sandbox="allow-scripts"` e basta: origine opaca apposta, cosi' l'app non
 *  raggiunge il DOM ne' il `localStorage` della SPA. Il tema poi arriva a caldo
 *  via `jenny:theme` (v. sopra), quindi cambiare tema **non** obbliga a
 *  ricostruirla.
 *
 *  **Il token e' quello dell'app, non il segreto del gateway.** Fino a Sett
 *  2026 qui viaggiava `api.getSecret()`, che apre ogni route `/api/` e la
 *  WebSocket: il sandbox teneva l'app fuori dal DOM della SPA, non fuori dal
 *  gateway. `token` e' `await api.appToken(slug)`, che il gateway accetta solo
 *  sui file e sulle azioni di quell'app (`jenny/apps/token.py`).
 *
 *  Chi chiama deve gia' averlo: qui e' passato e non atteso, perche' un
 *  `await` in mezzo alla costruzione di un nodo e' il modo in cui una cornice
 *  finisce attaccata a una pagina che non c'e' piu'.
 *
 *  `overlay` dice all'app che sta nel velo a tutto schermo e non in una
 *  pagina della casa: li' nessuno ascolta lo scorrimento laterale, e il kit
 *  non deve prenderselo (con `exclusive` l'app perderebbe il dito a ogni
 *  gesto di lato, per niente). Il default e' la pagina, cosi' la casa non
 *  deve dire niente.
 */
export function frameForApp(slug, { overlay = false, token, notebook = '', page = '' } = {}) {
  const t = currentTheme();
  const lang = document.documentElement.lang || 'it';
  const src = `/apps/${encodeURIComponent(slug)}/index.html`
    + `?token=${encodeURIComponent(token || '')}`
    + `&theme=${encodeURIComponent(t.scheme)}&lang=${encodeURIComponent(lang)}`
    + `&accent=${encodeURIComponent(t.accent)}&onAccent=${encodeURIComponent(t.onAccent)}`
    + `&tokens=${encodeURIComponent(themeTokens())}`
    /* Quale tema è: il kit ne prende carattere dei titoli e forma dei bordi. */
    + `&house=${encodeURIComponent(t.id)}`
    + (overlay ? '&overlay=1' : '')
    /* Il quaderno da cui l'app è aperta: l'SDK lo manda con le azioni (un'app che tiene i
       dati per quaderno li legge di quello) — `jenny/apps/executor.py`. */
    + (notebook ? `&notebook=${encodeURIComponent(notebook)}` : '')
    /* La pagina da cui partire (una schedina della bacheca): `jenny.page` nell'SDK, e
       l'ancora per l'app che legge solo `location.hash`. Una che la ignora si apre
       sulla sua home. */
    + (page ? `&page=${encodeURIComponent(page)}#${encodeURIComponent(page)}` : '');
  const iframe = document.createElement('iframe');
  iframe.setAttribute('sandbox', 'allow-scripts');
  iframe.src = src;
  return iframe;
}

export class AppsActions {
  /** @param source {import('./apps-source.js').AppsSource}
   *  @param shell  `{ sendChatPrompt(text) }` */
  constructor(source, shell) {
    this.source = source;
    this.shell = shell;
    /** La mini-app aperta sopra tutto, o `null`. */
    this._openApp = null;
    this._appHtmlWaiters = new Map();
    this._appHtmlSeq = 0;
    window.addEventListener('message', (e) => this._onAppMessage(e));
    /* Un iframe che non carica non dice niente al JS che lo contiene
       (cross-origin: `onerror` non scatta, `contentDocument` e' inaccessibile).
       L'unico che lo vede e' il WebViewClient del guscio, che ce lo rigira qui
       — v. `MainActivity.reportSubframeError`. Senza, una app che non carica e'
       un riquadro bianco e nient'altro, per qualunque causa.

       **Ed e' esattamente com'e' stato per un mese.** Questo ascolto stava nel
       costruttore della scheda «App» e se n'e' andato con lei: il guscio ha
       continuato a mandare l'evento, e di qua non c'era piu' nessuno. Il
       messaggio sul cleartext — la causa piu' frequente, e la meno indovinabile
       — e' tornato visibile solo in logcat. Stesso incidente del tema qui
       sotto, che invece qualcuno aveva notato. */
    window.addEventListener('jenny-subframe-error', (e) => this._onSubframeError(e));
    /* Il tema cambia **mentre** una mini-app e' aperta: dentro l'iframe non
       c'e' il nostro CSS, quindi la palette gli va spinta. Stava nel
       costruttore della scheda «App» e per un momento, cancellandola, e' andata
       persa con lei — la mini-app sarebbe restata coi colori di prima finche'
       non la riaprivi. */
    new MutationObserver(() => {
      const t = currentTheme();
      this._openApp?.iframe.contentWindow?.postMessage(
        { type: 'jenny:theme', theme: t.scheme, accent: t.accent, onAccent: t.onAccent,
          tokens: themeTokens(), house: t.id }, '*');
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    /* I dati della mini-app aperta sono cambiati da fuori — Jenny ha girato
       una sua azione in chat — e la mini-app se ne accorge solo se glielo si
       dice: `jenny:data-changed` e' cio' che `jenny-sdk.js` ascolta per
       rileggersi. Stesso incidente del tema qui sopra, e dell'errore di
       caricamento: stava nella scheda «App» ed e' andato via con lei. */
    source.onAppDataChanged((slug) => {
      const open = this._openApp;
      if (open?.slug !== slug) return;
      open.iframe.contentWindow?.postMessage({ type: 'jenny:data-changed', slug }, '*');
    });
  }

  /** «Annulla» sui due fogli.
   *
   *  Vive qui per la stessa ragione della passata del cassetto: la casa non ha
   *  nessun giro generico sui `data-i18n-*`, e il markup di questi fogli porta
   *  le sue parole scritte. Si scrive **all'apertura** e mai al caricamento:
   *  `i18n.load()` e' asincrona, e chiamarla presto stampa la chiave grezza
   *  (gia' successo il 20/09/2026 sul campo di ricerca).
   */
  _translateSheet(sheet) {
    const b = sheet?.querySelector('[id$="cancel"]');
    if (b) b.textContent = i18n.t('common.cancel');
  }

  /** Apre la *scheda* di una voce del cassetto: il foglio informativo, non la
   *  cosa. È ⇧⏎ dal cassetto, ed è la pressione lunga dalla cella della
   *  griglia — cioè la stessa strada già battuta, per la stessa ragione di
   *  `activateEntry`: due copie della scelta divergerebbero al primo caso
   *  particolare.
   *
   *  Le tre schede sono `<dialog>` aperte con `showModal()`, quindi vivono nel
   *  livello `dialog`, che sta **sopra** `launcher`: si sovrappongono al foglio
   *  e Indietro chiude prima loro, esattamente come la scheda di una skill
   *  locked aperta col tocco (3.7).
   */
  detailEntry(entry) {
    if (!entry) return;
    if (entry.kind === 'android') this.showAndroidAppSheet(entry.id);
    else if (entry.kind === 'jenny') this.showJennyAppSheet(entry.id);
  }
  /** Avvia una voce del cassetto.
   *
   *  Sta qui e non nel foglio perché "aprire" significa tre cose diverse nei tre
   *  spazi di nomi, e sono già decise: sono le stesse azioni del tap sulla cella
   *  spazi di nomi, e la scelta era gia' presa dalla scheda che non c'e' piu'.
   *  Due copie di questa scelta divergerebbero
   *  al primo caso particolare — una skill locked, una Jenny App rotta — ed è
   *  esattamente dove la divergenza si nota di meno e costa di più. */
  activateEntry(entry) {
    if (!entry) return;
    if (entry.kind === 'android') {
      /* **Ritornata**, non lasciata cadere: è l'unica delle tre attivazioni che
         può fallire in modo osservabile, e il cassetto ci decide sopra se
         chiudersi (6.3). Le altre due aprono qualcosa *sopra* il foglio e non
         hanno un esito da aspettare. */
      return this.launchAndroidApp(entry.id);
    }
    if (entry.kind === 'jenny') {
      // Rotta compresa: `openApp` chiede conferma e propone la riparazione in
      // chat, che dalla riga del cassetto è la strada giusta come dalla cella.
      this.openApp(entry.id);
    }
  }
  /** Avvia una app Android. Ritorna **se ci è riuscita** (6.3).
   *
   *  Prima qui c'era un `catch` vuoto commentato "best effort", e un avvio
   *  fallito non diceva niente: nessun toast, nessun messaggio — il difetto che
   *  `docs/using/app-launcher.md` elencava. L'informazione c'era già e la si
   *  buttava: l'endpoint risponde 404 quando il pacchetto non c'è più o Android
   *  rifiuta di avviarlo, e `api.launchAndroidApp` lo alza.
   *
   *  Il caso vero non è esotico: una app disinstallata (o disabilitata) fra il
   *  caricamento della lista e il tocco lascia una riga stantia, e toccarla non
   *  faceva assolutamente niente — indistinguibile da un tocco non registrato.
   *
   *  L'etichetta si cerca nella lista in memoria: se il pacchetto è già sparito
   *  di lì, il nome del pacchetto è comunque meglio di una frase senza soggetto.
   */
  async launchAndroidApp(packageName) {
    try {
      await api.launchAndroidApp(packageName);
      return true;
    } catch {
      const name = this.source.androidApps.find(a => a.packageName === packageName)?.label
        || packageName;
      showToast(i18n.t('apps.launchFailed', { name }), 'error');
      return false;
    }
  }
  /** Apre lo schermo di *slug*. *notebook*: il quaderno dalla cui bacheca lo si apre — «parla
   *  con Jenny» porta nella sua chat, e un'app che tiene i dati per quaderno legge i suoi.
   *  *page*: la pagina dell'app su cui aprirla (quella di una schedina). */
  async openApp(slug, { notebook = '', page = '' } = {}) {
    const app = this.source.jennyApps.find(a => a.slug === slug);
    if (!app) return;
    if (app.broken) {
      const ok = await confirmDialog(
        i18n.t('apps.brokenConfirm', { name: app.name || slug, error: app.error || i18n.t('apps.invalidManifest') })
      );
      if (ok) {
        this.shell.sendChatPrompt(i18n.t('apps.brokenPrompt', { slug, error: app.error || i18n.t('apps.invalidManifest') }), { notebook });
      }
      return;
    }

    /* Senza schermo non c'e' niente da aprire (una pagina che non esiste):
       il tocco mostra il suo foglio, da cui si mette su una bacheca. */
    if (app.has_screen === false) {
      this.showJennyAppSheet(slug);
      return;
    }

    if (!api.getSecret()) {
      try { await api.bootstrap(); } catch { return; }
    }

    /* Un'app che tiene i dati per quaderno, aperta da fuori (la pagina App, la Bottega):
       il quaderno è quello dove è posata, o lo si chiede se sono più d'uno. Posata in
       nessuno, si apre lo stesso: lo schermo dice che serve un quaderno. */
    if (!notebook && app.per_notebook) {
      /* Dove è posata cambia senza che l'elenco delle app si rilegga (posare non è un
         cambio delle app): lo si rilegge adesso, prima di scegliere. */
      await this.source.loadJennyApps?.();
      const fresh = this.source.jennyApps.find(a => a.slug === slug) || app;
      const places = fresh.notebooks || [];
      /* Posata in nessuno ma parte di un pezzo della Bottega (l'app di un corso):
         lo schermo vuoto non serve a niente, il corso si', da avviare. Solo dove il
         guscio lo sa fare; altrimenti si apre lo schermo. */
      if (!places.length && fresh.part_of && this.shell?.startStorePiece) {
        this.shell.startStorePiece(fresh.part_of);
        return;
      }
      if (places.length === 1) notebook = places[0];
      else if (places.length > 1) {
        /* Caricato solo qui: è l'unico posto che lo usa, e chi prova le app con un
           `dialog.js` ridotto non deve saperne niente. */
        const { detailDialog } = await import('./dialog.js');
        notebook = await detailDialog({
          title: i18n.t('apps.pickNotebook', { name: app.name || slug }),
          actions: places.map((name) => ({ id: name, label: name })),
          stacked: true,
        });
        if (!notebook) return;
      }
    }

    if (app.view_kind === 'external') {
      await this._openExternalView(slug, app);
      return;
    }

    let token;
    try {
      token = await api.appToken(slug);
    } catch (e) {
      showToast(String(e.message || e), 'error');
      return;
    }
    this._mountVeil(slug, app, frameForApp(slug, { overlay: true, token, notebook, page }),
      { notebook });
  }

  /* Il velo sopra tutto con la testata e la *iframe* dentro: è lo stesso per
     l'app del gateway e per la vista esterna, che differiscono solo nella
     cornice (sandbox e origine, v. `_openExternalView`) e nel proxy da
     chiudere, che `closeApp` riconosce da *external*. */
  _mountVeil(slug, app, iframe, { external = false, notebook = '' } = {}) {
    this.closeApp();
    const overlay = document.createElement('div');
    overlay.className = 'app-frame-overlay';
    overlay.innerHTML = `
      <div class="app-frame-header">
        <span class="app-frame-title">${escapeHtml(app.name || slug)}</span>
        <button class="app-frame-close" title="${i18n.t('common.close')}"><i class="ti ti-x"></i></button>
      </div>
    `;
    overlay.appendChild(iframe);
    overlay.querySelector('.app-frame-close').addEventListener('click', () => this.closeApp());

    document.body.appendChild(overlay);
    requestAnimationFrame(() => overlay.classList.add('visible'));
    this._openApp = { slug, overlay, iframe, depth: 1, notebook };
    if (external) this._openApp.external = true;
    /* Chi sta sotto sa che adesso c'e' un'app sopra (la casa: la chat non e'
       piu' a schermo, gli avvisi tornano a squillare). */
    this.shell?.onAppOpened?.(slug);
  }
  async _openExternalView(slug, app) {
    /* Da un altro dispositivo una vista esterna non si apre: passa dal proxy
       del telefono su 127.0.0.1, che dal Mac e' il Mac stesso. Lo si dice,
       invece di montare una cornice vuota (e il server la rifiuta comunque,
       `phone_only`). */
    if (await api.isRemote()) {
      showToast(i18n.t('apps.viewPhoneOnly', { name: app?.name || slug }));
      return;
    }
    let url;
    try {
      const { ok, status, body } = await api.getAppView(slug);
      if (body.error === 'phone_only') {
        showToast(i18n.t('apps.viewPhoneOnly', { name: app?.name || slug }));
        return;
      }
      if (!ok || !body.url) throw new Error(body.error || `HTTP ${status}`);
      url = body.url;
    } catch (e) {
      showToast(i18n.t('apps.viewProxyFailed', { error: String(e.message || e) }), 'error');
      return;
    }

    const iframe = document.createElement('iframe');
    /* Sandbox più largo che per una app normale, e la differenza è l'ORIGINE,
       non la fiducia.

       Una app normale è servita DALL'ORIGINE DEL GATEWAY: lasciarle la sua
       origine naturale (`allow-same-origin`) le darebbe il DOM e il
       localStorage della SPA e l'API del gateway col token. Per quello lì il
       sandbox è `allow-scripts` e basta.

       Una vista esterna sta su `http://127.0.0.1:<porta effimera>`: porta
       diversa → **origine diversa** dal gateway. `allow-same-origin` le
       restituisce la sua origine, che è quella del proxy e di nessun altro, e
       la same-origin policy del browser la tiene comunque fuori dalla SPA.

       Senza `allow-same-origin` invece l'origine è opaca e la pagina remota è
       di fatto morta: cookie bloccati, `localStorage` che solleva, e i suoi
       stessi `fetch` con `Origin: null`. È anche il motivo per cui questa vista
       NON può essere un iframe annidato dentro l'app-frame sandboxata: i flag
       di sandbox si ereditano nei frame figli. */
    iframe.setAttribute(
      'sandbox',
      'allow-scripts allow-same-origin allow-forms allow-popups allow-modals'
    );
    iframe.src = url;
    this._mountVeil(slug, app, iframe, { external: true });
  }
  /** C'e' una mini-app aperta sopra tutto? Lo chiede il guscio della casa,
   *  che prima leggeva `_openApp` da fuori. */
  isAppOpen() {
    return Boolean(this._openApp);
  }
  closeApp() {
    const open = this._openApp;
    if (!open) return;
    this._openApp = null;
    /* Chi sta sotto (la bacheca, con la polaroid dell'app) si rilegge: quel
       che hai scritto nell'app deve vedersi appena la chiudi. */
    this.shell?.onAppClosed?.(open.slug);
    open.overlay.classList.remove('visible');
    setTimeout(() => open.overlay.remove(), 200);
    /* Il listener del proxy vive quanto la vista: chiuderlo qui è la via
       normale. Se questo fetch non arriva (processo ucciso, rete interna giù)
       ci pensa l'idle timeout lato Python — non resta aperto per sempre. */
    if (open.external) {
      api.closeAppView(open.slug).catch(() => {});
    }
  }
  handleBack() {
    const open = this._openApp;
    if (!open) return false;
    /* `depth` è ciò che l'app dichiara via `jenny:nav-state`: schermate interne
       più <dialog> aperti. I dialog contano perché l'iframe ha origine opaca e
       il livello `dialog` della catena, che interroga solo il documento del
       parent, non li vede: senza questo ramo Indietro chiudeva tutta l'app
       portandosi via il form a metà. */
    if (open.depth > 1) {
      open.iframe.contentWindow?.postMessage({ type: 'jenny:go-back' }, '*');
      return true;
    }
    /* All'ultimo livello l'app si chiude, e sotto c'e' gia' da dove e' stata
       aperta: il cassetto, o una pagina della casa. */
    this.closeApp();
    return true;
  }
  _onSubframeError(event) {
    const open = this._openApp;
    if (!open) return;
    const d = event?.detail;
    if (!d || typeof d !== 'object') return;

    /* `ERR_CLEARTEXT_NOT_PERMITTED` merita il suo messaggio: la causa non è
       nell'app né nella rete, è la network security config dell'APK, che
       permette il cleartext solo verso il gateway. Detto come errore generico
       manda a cercare il guasto dove non è — che è esattamente quello che è
       successo. */
    const cleartext = String(d.description || '').includes('ERR_CLEARTEXT_NOT_PERMITTED');
    const host = String(d.host || d.url || '');
    const message = cleartext
      ? i18n.t('apps.frameCleartextBlocked', { host })
      : i18n.t('apps.frameLoadFailed', {
          host, reason: String(d.description || d.errorCode || ''),
        });

    let banner = open.overlay.querySelector('.app-frame-error');
    if (!banner) {
      banner = document.createElement('div');
      banner.className = 'app-frame-error';
      open.overlay.querySelector('.app-frame-header')?.insertAdjacentElement('afterend', banner);
    }
    banner.innerHTML = `<i class="ti ti-alert-triangle"></i><span>${escapeHtml(message)}</span>`;
  }
  _onAppMessage(event) {
    const open = this._openApp;
    if (!open || event.source !== open.iframe.contentWindow) return;
    const msg = event.data;
    if (!msg || typeof msg !== 'object') return;
    if (msg.type === 'jenny:nav-state') {
      // Il valore arriva da codice dell'app: si accetta solo un intero in un
      // intervallo sensato, altrimenti un NaN (o un numero enorme) renderebbe
      // Indietro inutile fino alla ✕.
      const depth = Math.floor(Number(msg.depth));
      open.depth = Number.isFinite(depth) ? Math.min(99, Math.max(1, depth)) : 1;
      return;
    }
    if (msg.type === 'jenny:secret') {
      this._onAppSecret(open, msg);
      return;
    }
    if (msg.type === 'jenny:discuss') {
      const app = this.source.jennyApps.find(a => a.slug === open.slug);
      const name = app?.name || open.slug;
      const text = String(msg.text || '').trim().slice(0, 4000);
      /* La casa apre la chat **sopra** l'app (il velo): si parla di quel che si
         sta guardando, e richiusa la chat l'app e' ancora li'. Un guscio che
         mostrasse la chat al posto dell'app dovrebbe chiuderla. */
      if (!this.shell.keepsAppUnderChat) this.closeApp();
      /* Nel quaderno da cui l'app è aperta: lì Jenny ha il suo filo e le sue note. Aperta
         dalla pagina App, nella chat personale. */
      /* Senza testo (`jenny.discuss()`) la chat si apre e basta, il campo vuoto: le parole
         sono dell'utente. Una frase pronta in un quaderno arrivava dopo che Jenny aveva già
         cominciato da sola, e chiedeva di fare quel che era già fatto (s22, 30/11). */
      this.shell.sendChatPrompt(text ? i18n.t('apps.chatAboutApp', { name, text }) : '',
        { notebook: open.notebook || '' });
      return;
    }
    if (msg.type === 'jenny:store-open') {
      /* `jenny.openStore(id)`: l'app chiede la scheda di un pezzo della Bottega (il
         corso che la porta). Solo un id ben fatto; installare resta un tocco
         dell'utente sulla scheda. */
      const id = String(msg.id || '');
      if (/^[a-z0-9]+(?:-[a-z0-9]+)*\.[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id)) this.shell?.openStorePiece?.(id);
      return;
    }
    if (msg.type === 'jenny:ui-result') {
      // Risposta al round-trip di requestAppHtml: risolve il waiter del nonce.
      const waiter = this._appHtmlWaiters.get(msg.nonce);
      if (waiter) {
        this._appHtmlWaiters.delete(msg.nonce);
        clearTimeout(waiter.timer);
        waiter.resolve(String(msg.html || ''));
      }
    }
  }
  requestAppHtml(timeoutMs = 2000) {
    const open = this._openApp;
    if (!open || !open.iframe.contentWindow) return Promise.resolve(null);
    const nonce = 'app-html-' + (++this._appHtmlSeq);
    return new Promise(resolve => {
      const timer = setTimeout(() => {
        this._appHtmlWaiters.delete(nonce);
        resolve(null);
      }, timeoutMs);
      this._appHtmlWaiters.set(nonce, { resolve, timer });
      open.iframe.contentWindow.postMessage({ type: 'jenny:ui-query', nonce }, '*');
    });
  }
  showAndroidAppSheet(packageName) {
    const app = this.source.androidApps.find(a => a.packageName === packageName);
    if (!app) return;

    const sheet = document.getElementById('android-app-sheet');
    if (!sheet) return;

    const icon = app.icon
      ? `<img src="${escapeHtml(app.icon)}" alt="">`
      : '<i class="ti ti-apps"></i>';
    document.getElementById('android-app-title').innerHTML =
      `<div class="app-sheet-head">
        <div class="app-sheet-icon">${icon}</div>
        <div class="app-sheet-name">${escapeHtml(app.label)}</div>
      </div>`;

    const actions = [
      { icon: 'ti-player-play', label: i18n.t('apps.open'), action: 'launch' },
      { icon: 'ti-info-circle', label: i18n.t('apps.appInfo'), action: 'info' },
      this.source.hiddenApps.has(packageName)
        ? { icon: 'ti-eye', label: i18n.t('apps.unhide'), action: 'unhide' }
        : { icon: 'ti-eye-off', label: i18n.t('apps.hide'), action: 'hide' },
    ];
    if (!app.system) {
      actions.push({ icon: 'ti-trash', label: i18n.t('apps.uninstall'), action: 'uninstall', danger: true });
    }
    const actionsEl = document.getElementById('android-app-actions');
    actionsEl.innerHTML = actions.map(a =>
      `<button class="oc-sheet-action${a.danger ? ' danger' : ''}" data-action="${a.action}">
        <i class="ti ${a.icon}"></i>${a.label}
      </button>`
    ).join('');

    const close = () => sheet.close();

    actionsEl.querySelectorAll('.oc-sheet-action').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        sheet.close();
        await this._handleAndroidSheetAction(btn.dataset.action, app);
      });
    });

    const cancelBtn = document.getElementById('android-app-cancel');
    cancelBtn.onclick = close;
    // Ignore the synthetic tap that follows a touch long-press for a moment,
    // so it doesn't immediately close the freshly-opened sheet via the backdrop.
    const openedAt = Date.now();
    sheet.onclick = (e) => { if (e.target === sheet && Date.now() - openedAt > 400) close(); };

    this._translateSheet(sheet);
    sheet.showModal();
  }
  async _handleAndroidSheetAction(action, app) {
    const pkg = app.packageName;
    if (action === 'launch') {
      this.launchAndroidApp(pkg);
    } else if (action === 'info') {
      try { await api.openAndroidAppInfo(pkg); } catch {}
      // Da "Info app" si può disinstallare: al rientro la lista va riallineata.
      this.source.reloadOnReturn();
    } else if (action === 'hide') {
      // Nessuna conferma: si vede, e per qualche secondo si annulla.
      if (await this.source.setHidden(pkg, true)) {
        showUndo(i18n.t('apps.hidden', { name: app.label }),
          () => this.source.setHidden(pkg, false), { label: i18n.t('apps.undo') });
      }
    } else if (action === 'unhide') {
      if (await this.source.setHidden(pkg, false)) {
        showToast(i18n.t('apps.unhidden', { name: app.label }), 'success');
      }
    } else if (action === 'uninstall') {
      // Nessuna conferma nostra: quella di Android arriva comunque e non è
      // aggirabile, quindi la nostra era solo un tap in più prima della
      // domanda vera. Stesso comportamento dei launcher di sistema.
      try { await api.uninstallAndroidApp(pkg); } catch {}
      this.source.reloadOnReturn();
    }
  }
  showJennyAppSheet(slug) {
    const app = this.source.jennyApps.find(a => a.slug === slug);
    if (!app) return;

    const sheet = document.getElementById('jenny-app-sheet');
    if (!sheet) return;

    const icon = app.broken ? 'ti-alert-triangle' : (app.icon || 'ti-apps');
    document.getElementById('jenny-app-sheet-title').innerHTML =
      `<div class="app-sheet-head">
        <div class="app-sheet-icon"><i class="ti ${escapeHtml(icon)}"></i></div>
        <div class="app-sheet-name">${escapeHtml(app.name || app.slug)}</div>
      </div>`;

    /* Le quattro righe della casa, nello stesso ordine della scheda di un
       quaderno: Apri · Metti come pagina · Modifica · Elimina. La seconda c'e'
       solo se il guscio le passa la porta delle pagine. */
    const homePages = this.shell?.homePages?.() || null;
    /* Un'app senza schermo (solo un lettore) non ha niente da aprire ne' da
       mettere come pagina: vive sulla sua polaroid. */
    const screen = app.has_screen !== false;
    const actions = [
      ...(screen ? [{ icon: 'ti-player-play', label: i18n.t('apps.open'), action: 'open' }] : []),
      ...(homePages && screen ? [pageRow(homePages.state('app', slug), app)] : []),
      ...(app.section
        ? [{ icon: 'ti-layout-board', label: i18n.t('apps.place'), action: 'place' }] : []),
      /* Le chiavi che l'app chiede per il suo server (`secrets` nel manifest): le
         scrive l'utente, qui, e da nessun'altra parte. */
      ...(app.secrets?.some(k => !k.mail)
        ? [{ icon: 'ti-key', label: i18n.t('apps.keys'), action: 'keys' }] : []),
      { icon: 'ti-edit', label: i18n.t('apps.edit'), action: 'edit' },
      { icon: 'ti-trash', label: i18n.t('common.delete'), action: 'delete', danger: true },
    ];

    const actionsEl = document.getElementById('jenny-app-sheet-actions');
    actionsEl.innerHTML = actions.map(drawRow).join('');

    const close = () => sheet.close();

    actionsEl.querySelectorAll('.oc-sheet-action').forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        sheet.close();
        await this._handleJennySheetAction(btn.dataset.action, app);
      });
    });

    document.getElementById('jenny-app-sheet-cancel').onclick = close;
    // Ignore the synthetic tap that follows a touch long-press for a moment,
    // so it doesn't immediately close the freshly-opened sheet via the backdrop.
    const openedAt = Date.now();
    sheet.onclick = (e) => { if (e.target === sheet && Date.now() - openedAt > 400) close(); };

    this._translateSheet(sheet);
    sheet.showModal();
  }
  async _handleJennySheetAction(action, app) {
    const slug = app.slug;
    if (action === 'place') {
      this.showPlaceSheet(slug);
    } else if (action === 'open') {
      this.openApp(slug);
    } else if (action === 'pin') {
      await this.shell?.homePages?.()?.append('app', slug);
    } else if (action === 'unpin') {
      if (await this.shell?.homePages?.()?.detach('app', slug)) {
        showToast(i18n.t('apps.unpinned'), 'success');
      }
    } else if (action === 'keys') {
      await this._editKeys(app);
    } else if (action === 'edit') {
      this._startAppModification(app);
    } else if (action === 'delete') {
      /* Niente domanda prima: l'app va nel cestino (dati compresi) e per
         qualche secondo c'e' «Annulla». Dal 06/10/2026: prima era una domanda
         e poi un `rmtree`, senza ritorno. Dal cestino, in fondo alla griglia,
         si rimette anche dopo. */
      let trashed = null;
      try {
        trashed = (await rpc.apps('delete', { slug }))?.trashed || null;
        await this.source.loadJennyApps();
        /* Il gateway ha tolto anche la sua pagina, se ne aveva una (v.
           `apps_commands.apps_delete`): qui la casa lo deve sapere, o resterebbe un
           pagina verso un'app che non c'e' piu'. */
        await this.shell?.homePages?.()?.reload();
      } catch {
        showToast(i18n.t('apps.deleteFailed'), 'error');
        return;
      }
      showUndo(i18n.t('apps.trashed', { name: app.name || slug }), async () => {
        try {
          await rpc.apps('restore', { id: trashed });
          await this.source.loadJennyApps();
        } catch {
          showToast(i18n.t('apps.restoreFailed'), 'error');
        }
      }, { label: i18n.t('apps.undo') });
    }
  }

  /** Un'app aperta consegna, elenca o toglie un suo segreto (`jenny.secrets`
   *  nell'SDK). Lo slug è quello dell'app aperta, mai uno scritto nel messaggio, e
   *  la risposta torna solo a quel frame: un'app non tocca i segreti di un'altra.
   *  La risposta porta lo stato (`apps.secret.*`), mai un valore. Niente
   *  interfaccia qui: la domanda all'utente la fa la schermata dell'app. */
  async _onAppSecret(open, msg) {
    const reply = (payload) => open.iframe.contentWindow?.postMessage(
      { type: 'jenny:secret-result', req: String(msg.req || ''), ...payload }, '*');
    /* Una vista esterna è una pagina di un altro sito dietro il proxy: non è la
       schermata dell'app, e ai segreti dell'app non arriva. */
    if (open.external) {
      reply({ ok: false, code: 'forbidden', error: 'secrets: not from an external view' });
      return;
    }
    const name = typeof msg.name === 'string' ? msg.name : '';
    try {
      let res;
      if (msg.op === 'list') {
        res = await rpc.apps('secret.status', { slug: open.slug });
      } else if (msg.op === 'set') {
        const f = msg.fields && typeof msg.fields === 'object' ? msg.fields : {};
        const box = {};
        for (const k of ['address', 'host', 'port', 'user', 'label']) {
          if (typeof f[k] === 'string' || typeof f[k] === 'number') box[k] = f[k];
        }
        res = await rpc.apps('secret.set', {
          ...box, slug: open.slug, name, value: typeof msg.value === 'string' ? msg.value : '',
        });
      } else if (msg.op === 'remove') {
        res = await rpc.apps('secret.clear', {
          slug: open.slug, name, id: typeof msg.id === 'string' ? msg.id : '',
        });
      } else {
        reply({ ok: false, code: 'bad_request', error: 'unknown operation' });
        return;
      }
      reply({ ok: true, secrets: res?.secrets || [] });
      /* Il foglio «Chiavi» e la lista delle app leggono lo stato da qui. */
      if (msg.op !== 'list') this.source.loadJennyApps?.();
    } catch (err) {
      reply({ ok: false, code: String(err?.code || ''), error: String(err?.message || err || '') });
    }
  }

  /** «Chiavi»: una domanda per ogni chiave che l'app chiede. Il valore va al
   *  portachiavi del gateway (`apps.secret.set`) e non torna più indietro: né
   *  qui né a Jenny. Un campo lasciato vuoto non cambia la chiave che c'è. */
  async _editKeys(app) {
    let saved = 0;
    /* Solo le chiavi HTTP: le caselle di posta le chiede la schermata dell'app,
       che sa chiedere indirizzo e server insieme alla password. */
    for (const key of (app.secrets || []).filter(k => !k.mail)) {
      const value = await promptDialog(
        i18n.t('apps.keyPrompt', { name: key.label || key.name, host: key.host }),
        { hint: i18n.t(key.set ? 'apps.keyHintSet' : 'apps.keyHintUnset', { host: key.host }) });
      if (value === null) break;
      if (!value.trim()) continue;
      try {
        await rpc.apps('secret.set', { slug: app.slug, name: key.name, value: value.trim() });
        saved += 1;
      } catch {
        showToast(i18n.t('apps.keyFailed'), 'error');
        return;
      }
    }
    if (saved) {
      showToast(i18n.t('apps.keySaved'), 'success');
      await this.source.loadJennyApps();
    }
  }

  /** «Metti in un quaderno…»: quale quaderno, poi da sola o accanto a una
   *  scheda che c'e' (legata da un filo), poi (se l'app li chiede) i
   *  parametri. Tre domande al piu', una alla volta, nello stesso foglio.
   *  L'app diventa sempre una polaroid sua: non entra nel cassetto di
   *  un'altra scheda. Posarla e' anche darle il permesso: la chat di quel
   *  quaderno potra' usarla. */
  async showPlaceSheet(slug) {
    const app = this.source.jennyApps.find(a => a.slug === slug);
    const sheet = document.getElementById('jenny-app-sheet');
    if (!app || !sheet) return;
    const title = document.getElementById('jenny-app-sheet-title');
    const body = document.getElementById('jenny-app-sheet-actions');
    const head = (text) => {
      title.innerHTML = `<div class="app-sheet-head"><div class="app-sheet-name">${escapeHtml(text)}</div></div>`;
    };
    // Tre domande nello stesso foglio aperto: fra l'una e l'altra l'altezza
    // scivola (`keepSheetHeight`) invece di saltare.
    const rows = (items) => keepSheetHeight(sheet, () => {
      body.innerHTML = '';
      for (const it of items) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'oc-sheet-action';
        b.innerHTML = `<i class="ti ${it.icon}" aria-hidden="true"></i>${escapeHtml(it.label)}`;
        b.addEventListener('click', it.go);
        body.appendChild(b);
      }
    });
    const params = Object.keys(app.section?.params || {});
    const finish = async (notebook, card) => {
      const ask = async (values) => {
        try {
          await rpc.board('card.add', notebook, {
            app: { slug, params: values }, ...(card ? { link: card.id } : {}),
          });
        } catch (err) {
          showToast(i18n.t(err?.code === 'conflict' ? 'board.card.full' : 'apps.placeFailed'), 'error');
          return;
        }
        sheet.close();
        showToast(i18n.t('apps.placed', { name: app.name || slug, notebook }), 'success');
      };
      if (!params.length) return ask({});
      head(i18n.t('apps.placeParams'));
      body.innerHTML = '';
      const inputs = {};
      for (const name of params) {
        const label = document.createElement('label');
        label.className = 'app-place-field';
        label.textContent = i18n.t('apps.placeParam', { name });
        const input = document.createElement('input');
        input.type = 'text';
        label.appendChild(input);
        body.appendChild(label);
        inputs[name] = input;
      }
      const go = document.createElement('button');
      go.type = 'button';
      go.className = 'app-place-btn';
      go.textContent = i18n.t('apps.placeGo');
      go.addEventListener('click', () => ask(Object.fromEntries(Object.entries(inputs)
        .map(([k, el]) => [k, el.value.trim()]).filter(([, v]) => v))));
      body.appendChild(go);
    };
    const chooseCard = async (notebook) => {
      let cards = [];
      try { cards = (await api.getBoard(notebook))?.cards || []; } catch { cards = []; }
      head(i18n.t('apps.placeHow', { notebook }));
      rows([
        { icon: 'ti-square-plus', label: i18n.t('apps.placeAsCard'), go: () => finish(notebook, null) },
        ...cards.map((c) => ({
          icon: 'ti-link', label: i18n.t('apps.placeNextTo', { card: c.title }),
          go: () => finish(notebook, c),
        })),
      ]);
    };
    let notebooks = [];
    try {
      notebooks = ((await api.listProjects())?.projects || [])
        .sort((a, b) => String(b.modified || '').localeCompare(String(a.modified || '')));
    } catch { notebooks = []; }
    head(i18n.t('apps.placeWhere', { name: app.name || slug }));
    if (!notebooks.length) {
      body.innerHTML = `<p class="app-place-note">${escapeHtml(i18n.t('apps.placeNoNotebooks'))}</p>`;
    } else {
      rows(notebooks.map((nb) => ({ icon: 'ti-notebook', label: nb.name, go: () => chooseCard(nb.name) })));
    }
    document.getElementById('jenny-app-sheet-cancel').onclick = () => sheet.close();
    this._translateSheet(sheet);
    if (!sheet.open) sheet.showModal();
  }

  _startAppModification(app) {
    this.shell.sendChatPrompt(i18n.t('apps.editAppPrompt', { name: app.name || app.slug, slug: app.slug }));
  }
}

/** La riga «Metti come pagina», o perche' non si puo'.
 *
 *  **Spenta, non assente**, quando l'app non puo' stare in una pagina: una
 *  riga che manca fa chiedere «perche' Todo si' e RainCheck no?», una spenta
 *  lo dice. Un'app *esterna* apre un indirizzo che il guscio non controlla;
 *  una *rotta* resterebbe li' a non funzionare tutti i giorni.
 */
function pageRow(state, app) {
  const why = app.broken
    ? 'apps.pageBroken'
    : app.view_kind === 'external'
      ? 'apps.pageExternal'
      : state === 'full' ? 'apps.pageFull' : null;
  if (state === 'pending') {
    return { icon: 'ti-pinned-off', label: i18n.t('apps.unpinPage'), action: 'unpin' };
  }
  return {
    icon: 'ti-pin',
    label: i18n.t('apps.pinAsPage'),
    action: 'pin',
    ...(why ? { disabled: true, reason: i18n.t(why) } : {}),
  };
}

/** Una riga di scheda, come testo. Esportata perche' la scheda di un quaderno
 *  in casa e' **la stessa cosa a vedersi**: stesso markup, stesse classi, e una
 *  seconda copia divergerebbe al primo ritocco. */
export function drawRow(a) {
  const classes = `oc-sheet-action${a.danger ? ' danger' : ''}`;
  const off = a.disabled ? ' disabled aria-disabled="true"' : '';
  /* Il testo nudo, se non c'e' un perche'. */
  const text = a.reason
    ? `<span class="oc-sheet-label">${a.label}<span class="oc-sheet-reason">${escapeHtml(a.reason)}</span></span>`
    : a.label;
  return `<button class="${classes}" data-action="${a.action}"${off}>
        <i class="ti ${a.icon}"></i>${text}
      </button>`;
}
