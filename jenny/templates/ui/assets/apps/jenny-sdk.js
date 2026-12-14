/* ── Jenny SDK — bridge between a Jenny App iframe and the gateway/SPA ──
   The iframe is sandboxed without allow-same-origin (opaque origin), so:
   - auth travels as the ?token= query param (an Authorization header would
     require a CORS preflight the gateway's GET-only HTTP layer cannot answer);
   - jenny.action() always issues a simple GET — never add custom headers;
   - theme/lang arrive via the iframe src query string and are stamped here. */
(function () {
  'use strict';

  const qs = new URLSearchParams(location.search);
  const token = qs.get('token') || '';
  /* Il quaderno dalla cui bacheca l'app è aperta (vuoto dalla pagina App). Va con ogni
     azione: un'app che tiene i dati per quaderno legge e scrive quelli di questo. */
  const notebook = qs.get('notebook') || '';
  /* La pagina da cui partire: una schedina toccata sulla bacheca apre l'app lì (anche in
     location.hash, per un'app che legge solo quello). Vuota: la home. */
  const page = qs.get('page') || decodeURIComponent((location.hash || '').slice(1));
  const theme = qs.get('theme') === 'light' ? 'light' : 'dark';
  const lang = qs.get('lang') || 'it';
  const slug = (location.pathname.match(/^\/apps\/([^/]+)/) || [])[1] || '';

  // Accent colors cross an origin boundary via the query string: validate
  // strictly as hex before injecting into styles.
  const HEX = /^#[0-9a-f]{3,8}$/i;

  /** `"r, g, b"` da un colore esadecimale, o null se non lo è. */
  function rgbOf(color) {
    if (!HEX.test(color || '')) return null;
    const full = color.length === 4
      ? '#' + [...color.slice(1)].map(c => c + c).join('')
      : color.slice(0, 7);
    const rgb = [1, 3, 5].map(i => parseInt(full.slice(i, i + 2), 16));
    return rgb.every(Number.isFinite) ? rgb.join(', ') : null;
  }

  function applyAccent(accent, onAccent) {
    if (!HEX.test(accent || '')) return;
    const root = document.documentElement.style;
    root.setProperty('--accent', accent);
    if (HEX.test(onAccent || '')) root.setProperty('--on-accent', onAccent);
    const rgb = rgbOf(accent);
    if (rgb) {
      root.setProperty('--accent-rgb', rgb);
      root.setProperty('--accent-subtle', `rgba(${rgb}, 0.15)`);
      // Il velo di sfondo del <body> è una tinta dell'accent, non un indaco
      // fisso: la forma del gradiente resta quella del kit, cambia la tinta.
      root.setProperty(
        '--bg-pattern',
        `linear-gradient(135deg, rgba(${rgb}, 0.04) 0%, transparent 50%, rgba(${rgb}, 0.03) 100%)`
      );
    }
    window.jenny.accent = accent;
  }

  /* ── Palette del tema ──────────────────────────────────────────────────────
     Le custom property non attraversano l'origine opaca dell'iframe: il resto
     dei token del tema arriva serializzato dal parent (query string al primo
     paint, `jenny:theme` a ogni cambio) — v. `APP_TOKEN_MAP` in shared/theme.js.

     Nomi e valori sono comunque ripassati qui dentro: da dentro il frame non si
     può verificare chi ha scritto nella query string o chi ha mandato il
     messaggio. Il whitelist dei nomi impedisce di scrivere proprietà che il kit
     non prevede, e il formato dei valori ammette solo colori — in particolare
     tiene fuori `url(`, che sarebbe una richiesta di rete pilotabile da fuori. */
  const KIT_TOKENS = new Set([
    'bg-solid', 'bg', 'bg2', 'bg3', 'border', 'border2', 'glass-border',
    'glass', 'glass-strong', 'hover-bg', 'text', 'text2', 'text3', 'heading',
    'accent-hover', 'error', 'warning',
  ]);
  const COLOR = /^#[0-9a-f]{3,8}$|^rgba?\([\d.,\s%/]+\)$/i;

  function applyTokens(spec) {
    if (typeof spec !== 'string' || !spec) return;
    const root = document.documentElement.style;
    const applied = {};
    for (const pair of spec.split(';')) {
      const sep = pair.indexOf(':');
      if (sep < 1) continue;
      const name = pair.slice(0, sep).trim();
      const value = pair.slice(sep + 1).trim();
      if (!KIT_TOKENS.has(name) || !COLOR.test(value)) continue;
      root.setProperty('--' + name, value);
      applied[name] = value;
    }
    // I fondi delle pillole di stato seguono il colore che accompagnano: senza
    // questo `.badge-err` avrebbe il testo del tema su un alone rosso fisso.
    for (const tone of ['error', 'warning']) {
      const rgb = rgbOf(applied[tone]);
      if (rgb) root.setProperty(`--${tone}-bg`, `rgba(${rgb}, 0.10)`);
    }
  }

  /* Quale tema della casa è (`synthwave`, `kyoto`…): da qui il kit prende il carattere
     dei titoli e la forma dei bordi, che un colore non dice. Finisce in un attributo,
     quindi passa solo un nome fatto di lettere e cifre. */
  const HOUSE = /^[a-z0-9]{1,24}$/;
  function applyHouse(id) {
    if (typeof id !== 'string' || !HOUSE.test(id)) return;
    document.documentElement.setAttribute('data-house', id);
    window.jenny.house = id;
  }

  document.documentElement.setAttribute('data-theme', theme);
  document.documentElement.lang = lang;

  /* Chiama una funzione dell'app: una sui dati (`todos.add`, torna `{record}`,
     `{records, count}`…) o una Python di run.py (torna quel che la funzione
     restituisce). Un rifiuto o un errore è un'eccezione col suo testo. */
  async function call(name, params = {}) {
    const data = await action(name, params);
    return data && typeof data.result === 'object' && data.result !== null ? data.result : data;
  }

  async function action(name, params = {}) {
    const url = '/api/apps/' + encodeURIComponent(slug)
      + '/actions/' + encodeURIComponent(name)
      + '?params=' + encodeURIComponent(JSON.stringify(params))
      + '&token=' + encodeURIComponent(token)
      + (notebook ? '&notebook=' + encodeURIComponent(notebook) : '');
    const res = await fetch(url);
    let data = null;
    try { data = await res.json(); } catch { /* non-JSON error body */ }
    if (!res.ok || (data && data.ok === false)) {
      throw new Error((data && data.error) || name + ': HTTP ' + res.status);
    }
    return data;
  }

  function discuss(text) {
    window.parent.postMessage(
      { type: 'jenny:discuss', slug, text: String(text || '') },
      '*'
    );
  }

  /* La scheda di un pezzo della Bottega (`<autore>.<nome>`, come `jenny.corso-tedesco`):
     un'app che vive dentro un corso la apre dal suo stato vuoto. La casa la mostra;
     installare o avviare resta un tocco dell'utente sulla scheda. */
  function openStore(id) {
    window.parent.postMessage({ type: 'jenny:store-open', slug, id: String(id || '') }, '*');
  }

  /* ── Navigazione interna ──────────────────────────────────────────────────
     L'SDK non tocca la history del browser, di proposito.

     Verificato empiricamente in Blink: un `pushState` da un iframe
     `sandbox="allow-scripts"` a origine opaca *riesce* (hash, query, path
     relativo). Il problema non è che fallisca: è che le entry finiscono nella
     joint session history del WebView, condivisa col main frame e non potabile
     dal parent. Due pushState del figlio portano `history.length` da 2 a 4, e
     dopo `iframe.remove()` resta 4: `closeApp()` smonta l'overlay ma le entry
     restano, quindi dopo la ✕ l'utente si trovava una o più pressioni di
     Indietro completamente morte (nessun popstate, nessun cambio di URL).

     Qui la profondità è quindi solo contabile: la joint history resta proprietà
     esclusiva di `pushNav`/`replaceNav` della SPA, e `back()` risintetizza un
     evento `popstate` per l'app — che non deve cambiare una riga. */

  // Pila degli stati logici dell'app: l'indice 0 è la schermata iniziale.
  const navStack = [null];
  // Numero di <dialog> aperti: il parent non può vederli (origine opaca).
  let dialogsOpen = 0;

  function postNavState() {
    /* `depth` somma schermate e dialog aperti: per la SPA sono livelli
       equivalenti, ed è il ramo `depth > 1` di AppsController.handleBack() a
       instradare la pressione qui dentro invece di chiudere tutta l'app. */
    window.parent.postMessage(
      {
        type: 'jenny:nav-state',
        slug,
        // Solo `depth`: il parent non legge altro. `screens`/`dialogs` erano
        // nati come dettaglio diagnostico ed erano già campi morti alla
        // nascita, per la stessa ragione per cui il flag booleano che stava
        // qui prima è stato tolto.
        depth: navStack.length + dialogsOpen,
      },
      '*'
    );
  }

  /* `url` resta nella firma per le app già scritte, ma non viene scritto da
     nessuna parte: vale come etichetta leggibile della schermata. Cambiare
     davvero l'URL significherebbe tornare a sporcare la joint history. Chi
     vuole portarsi dietro dei dati usi `state`, che torna indietro
     nell'evento `popstate` sintetico. */
  function navigate(url, state = null) {
    navStack.push(state);
    postNavState();
  }

  function back() {
    if (navStack.length <= 1) return;
    navStack.pop();
    // Le app esistenti reagiscono a `popstate`: l'evento sintetico le lascia
    // intatte pur avendo tolto di mezzo la history vera.
    window.dispatchEvent(
      new PopStateEvent('popstate', { state: navStack[navStack.length - 1] })
    );
    postNavState();
  }

  /* Chiude il <dialog> più in alto con la semantica di Esc: evento `cancel`
     annullabile, `close()` solo se nessuno l'ha rifiutato. Ritorna true anche
     quando la chiusura è stata rifiutata: la pressione è comunque stata
     consumata dall'app, non deve proseguire e chiudere l'app intera. */
  function closeTopDialog() {
    const open = document.querySelectorAll('dialog[open]');
    if (!open.length) return false;
    const top = open[open.length - 1];
    if (top.dispatchEvent(new Event('cancel', { cancelable: true }))) top.close();
    syncDialogs();
    return true;
  }

  function syncDialogs() {
    const count = document.querySelectorAll('dialog[open]').length;
    // L'observer vede ogni render dell'app: si parla solo quando cambia.
    if (count === dialogsOpen) return;
    dialogsOpen = count;
    postNavState();
  }

  /* Un dialog si apre togliendo/mettendo l'attributo `open`, ma può anche
     essere inserito nel DOM già aperto: si osservano entrambe le cose. */
  new MutationObserver(syncDialogs).observe(document.documentElement, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['open'],
  });
  document.addEventListener('DOMContentLoaded', syncDialogs);

  window.addEventListener('message', (event) => {
    /* Solo dal guscio che ci ospita. Senza il
       controllo, qualunque frame annidato nell'app — una mappa, un video, una
       pagina esterna — poteva mandare `jenny:ui-query` e ricevere
       `outerHTML` dell'app intera, o cambiarle tema e navigazione. */
    if (event.source !== window.parent) return;
    const msg = event.data;
    if (!msg || typeof msg !== 'object') return;
    if (msg.type === 'jenny:data-changed') {
      window.dispatchEvent(
        new CustomEvent('jenny:data-changed', { detail: { slug: msg.slug } })
      );
    } else if (msg.type === 'jenny:theme') {
      const next = msg.theme === 'light' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      window.jenny.theme = next;
      applyTokens(msg.tokens);
      applyAccent(msg.accent, msg.onAccent);
      applyHouse(msg.house);
    } else if (msg.type === 'jenny:go-back') {
      // Prima il dialog più in alto, poi la schermata: l'ordine è quello della
      // catena dei livelli della SPA, che qui dentro non arriva a guardare.
      if (!closeTopDialog()) back();
    } else if (msg.type === 'jenny:secret-result') {
      settleSecret(msg);
    } else if (msg.type === 'jenny:ui-query') {
      // Jenny chiede cosa mostra questa app: l'app ha pieno accesso al proprio
      // DOM e lo rimanda al parent (che lo pota). Nonce per correlare.
      window.parent.postMessage(
        { type: 'jenny:ui-result', nonce: msg.nonce,
          html: document.documentElement.outerHTML },
        '*'
      );
    }
  });

  /* ── Lo scorrimento fra le pagine della casa ─────────────────────────────
     La pagina di una casa e' **tutta** l'app, intestazione compresa: il dito
     che la tocca non arriva mai al guscio, e cambiare pagina con lo
     scorrimento — che ovunque altro nella casa funziona — qui dentro non
     esisteva. Misurato sul telefono il 22/09/2026: in nessuna delle due
     direzioni, non solo in una.

     **Perche' il riconoscimento sta qui e non di la'.** Solo da dentro si
     vede il DOM dell'app, quindi solo da qui si puo' dire «questo gesto e' di
     una tabella larga, non del guscio». Cosa farne lo decide il guscio, che
     e' l'unico a sapere se una pagina di fianco c'e': di qua si racconta
     soltanto cos'ha fatto il dito.

     **E perche' e' importato invece che ricopiato.** E' lo stesso modulo che
     usa la casa, soglie comprese: una seconda copia imparerebbe
     le cose una volta sola. L'import e' dinamico perche' questo file e' un
     classico — le app lo caricano con un `<script src>`, e farne un modulo le
     romperebbe tutte. Gli asset del kit escono con `Access-Control-Allow-Origin`
     proprio per attraversare l'origine opaca di questo frame.

     **E l'indirizzo va calcolato intero, non scritto come percorso.** Questo
     file arriva da un'altra origine e senza `crossorigin`, quindi per Chromium
     e' uno «script CORS-cross-origin»: la sua base per `import()` diventa
     `about:blank`, e un `/qualcosa.js` non si risolve affatto — `Failed to
     resolve module specifier`. Misurato il 22/09/2026 su Chrome del telefono,
     che e' lo stesso motore della WebView: col percorso l'import non parte
     nemmeno, con l'indirizzo intero passa. `location.href` qui e' quello della
     app, quindi `new URL` ricostruisce l'origine giusta.

     Se l'import non riesce — un guscio piu' vecchio del kit — l'app resta
     esattamente com'era: niente scorrimento, nessun errore in faccia. */
  async function armScroll() {
    let swipe;
    try {
      const where = new URL('/html-mobile/assets/shared/horizontal-swipe.js',
                           location.href);
      swipe = await import(where.href);
    } catch {
      return;
    }
    const send = (detail) =>
      window.parent.postMessage({ type: 'jenny:swipe', slug, ...detail }, '*');
    /* Sulla finestra e non sulla radice: si ascolta in risalita, e dev'essere
       **l'ultimo** a sentire il dito — anche dopo chi nell'app ascolta sul
       `document` — perche' e' da quel che l'app ha fatto (un `preventDefault`
       mentre si trascina) che si capisce se il gesto era suo. `exclusive`:
       quando invece e' della pagina, l'app riceve l'annullo e si ferma. */
    swipe.watchHorizontalSwipe(window, {
      exclusive: true,
      onHorizontal: () => send({ phase: 'start' }),
      onDrag: (dx) => send({ phase: 'move', dx }),
      onEnd: ({ direction, confirm }) => send({ phase: 'end', direction, confirm }),
      onCancel: () => send({ phase: 'cancel' }),
    });
  }
  /* Solo in una pagina della casa. Nel velo a tutto schermo (`overlay=1`,
     v. `frameForApp`) lo scorrimento laterale non lo ascolta nessuno, e
     prenderselo in esclusiva toglieva il dito all'app a ogni gesto di lato. */
  if (qs.get('overlay') !== '1') armScroll();

  /* L'indirizzo di una foto dell'app (``data/media/<name>``). Lo schermo parla
     solo col gateway, quindi una foto presa dal web si salva li'
     (``download_file`` con ``app``) e si mostra da qui. */
  function media(name) {
    return '/apps/' + encodeURIComponent(slug) + '/_media/' + encodeURIComponent(String(name || ''))
      + '?token=' + encodeURIComponent(token)
      + (notebook ? '&notebook=' + encodeURIComponent(notebook) : '');
  }

  /* ── I segreti dell'app ─────────────────────────────────────────────────
     Il `.env` dell'app, tenuto da Jenny (`jenny/apps/keyring.py`). La schermata
     chiede un segreto all'utente e lo **consegna**; da lì in poi lo usa il gateway
     per conto dell'app (`ctx.http`, `ctx.mail`) e qui non torna più: `list` dice
     quali ci sono e, per la posta, le caselle senza password.

     Il segreto non viaggia su `/api/…`: quell'HTTP è solo GET, e un valore
     finirebbe nell'indirizzo. Va alla casa con un messaggio, e la casa lo gira sul
     WebSocket con lo slug **dell'app aperta**, non con uno scritto qui. Il
     messaggio parte solo verso l'origine del gateway: un'app incorniciata da
     qualcun altro non gli consegna niente. */
  const gateway = new URL(location.href).origin;
  const pendingSecrets = new Map();
  let secretSeq = 0;

  function askSecrets(op, fields) {
    return new Promise((resolve, reject) => {
      const req = 's' + (++secretSeq) + '.' + Math.random().toString(36).slice(2, 10);
      const timer = setTimeout(() => {
        pendingSecrets.delete(req);
        reject(new Error('secrets: Jenny did not answer'));
      }, 60000);
      pendingSecrets.set(req, { resolve, reject, timer });
      window.parent.postMessage({ type: 'jenny:secret', op, req, ...fields }, gateway);
    });
  }

  function settleSecret(msg) {
    const wait = pendingSecrets.get(msg.req);
    if (!wait) return;
    pendingSecrets.delete(msg.req);
    clearTimeout(wait.timer);
    if (msg.ok) wait.resolve(Array.isArray(msg.secrets) ? msg.secrets : []);
    else {
      const err = new Error(String(msg.error || 'secrets: refused'));
      err.code = String(msg.code || '');
      wait.reject(err);
    }
  }

  const secrets = {
    /** I segreti che l'app chiede e se ci sono: `[{name, label, mail, set, items?}]`. */
    list: () => askSecrets('list', {}),
    /** Consegna un segreto. Per un segreto di posta, *fields* è la casella:
     *  `{address, host, port?, user?, label?}`; il gateway prova a entrare prima di
     *  salvarla. Torna la lista aggiornata. */
    set: (name, value, fields) => askSecrets('set', {
      name: String(name || ''),
      value: String(value == null ? '' : value),
      fields: fields && typeof fields === 'object' ? { ...fields } : {},
    }),
    /** Toglie un segreto; con *id*, una sola casella di un segreto di posta. */
    remove: (name, id) => askSecrets('remove', { name: String(name || ''), id: id ? String(id) : '' }),
  };

  window.jenny = { slug, notebook, page, theme, lang, accent: null, house: null, call, action, discuss, openStore, navigate, back, media, secrets };
  applyTokens(qs.get('tokens'));
  applyAccent(qs.get('accent'), qs.get('onAccent'));
  applyHouse(qs.get('house'));
})();
