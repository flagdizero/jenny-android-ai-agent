/** Comandi con payload verso il gateway (RPC sul WebSocket).
 *
 *  Gemello di `api-client.js` e divisione del lavoro precisa:
 *
 *    - `api`  → letture e operazioni con parametri corti, su /api/ (HTTP GET);
 *    - `rpc`  → operazioni che portano *contenuto* (il testo di un file, una
 *               nota libera), sul WebSocket.
 *
 *  Il motivo non è stilistico. La superficie /api/ del gateway è servita
 *  dall'hook di handshake di `websockets`, che non legge mai il body di una
 *  richiesta: i parametri possono viaggiare solo nella query string o negli
 *  header, dove stanno 8192 byte per riga e solo caratteri ISO-8859-1 —
 *  `new Headers()` rifiuta un'emoji prima ancora di spedire. Salvare `SOUL.md`
 *  da lì era impossibile. Un frame WebSocket invece è framed e UTF-8.
 *
 *  Ogni metodo qui corrisponde a un comando in `jenny/webui/commands.py`.
 *
 *  Qui passano anche le operazioni **distruttive** del file manager
 *  (`workspace.delete`/`rename`/`copy`), che non portano contenuto ma cambiano
 *  il disco: fino al 26/09/2026 erano GET di /api/, superficie di sola lettura
 *  che un `<img src>` con il token nell'indirizzo poteva raggiungere.
 */

import { wsManager } from './ws-manager.js';

// Quanto aspettare che il socket si apra prima di lasciar rispondere `request`
// (che, a socket chiuso, rifiuta con «gateway offline»).
const OPEN_TIMEOUT_MS = 8000;
// Il salvataggio del primo avvio, e l'aggiunta di un provider dalla casa,
// aspettano la domanda di prova al provider: 15 s lato server, piu' la
// costruzione del provider e il viaggio. Con i 20 s di base un provider lento
// faceva scadere la richiesta a prova ancora in corso.
const ONBOARDING_SAVE_TIMEOUT_MS = 45000;
// `WebSocket.OPEN`, scritto come numero: fuori dal browser (i banchi node)
// `WebSocket` non esiste.
const WS_OPEN = 1;

/** Il socket aperto, se si puo' aprire.
 *
 *  Il WebSocket della chat lo apre chi disegna la chat: nell'onboarding
 *  nessuno l'ha ancora aperto, e senza questo ogni comando rifiuterebbe con
 *  «gateway offline» su un gateway vivo — e di qui passano anche le chiavi
 *  del provider. `connectChat` e' idempotente. Un
 *  `wsManager` senza `connectChat` (i finti dei banchi) si usa com'e'. */
function whenOpen() {
  if (typeof wsManager.connectChat !== 'function') return Promise.resolve();
  if (wsManager.chatWs?.readyState === WS_OPEN) return Promise.resolve();
  wsManager.connectChat();
  if (wsManager.chatWs?.readyState === WS_OPEN) return Promise.resolve();
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      wsManager.removeEventListener('chat:open', done);
      resolve();
    };
    const timer = setTimeout(done, OPEN_TIMEOUT_MS);
    wsManager.addEventListener('chat:open', done);
  });
}

async function send(method, params, opts) {
  await whenOpen();
  return opts ? wsManager.request(method, params, opts) : wsManager.request(method, params);
}

export const rpc = {
  /** Una scrittura della bacheca di un quaderno: i comandi `board.*`
   *  (`jenny/webui/board_commands.py`). `wiki` e' il nome del quaderno; il
   *  resto dei parametri dipende dal comando. */
  board(method, wiki, params = {}) {
    return send(`board.${method}`, { wiki, ...params });
  },

  /** Jenny dagli altri dispositivi (`remote.status`, `remote.set`,
   *  `remote.rotate`): li serve il canale stesso, in
   *  `jenny/channels/websocket.py::_handle_remote_rpc`. Sul WebSocket e non su
   *  /api/ perche' la risposta porta la chiave del link. */
  remote(method, params = {}) {
    return send(`remote.${method}`, params);
  },

  /** Le altre Jenny (`peer.status`, `peer.set`, `peer.pair.start`,
   *  `peer.pair.join`, `peer.rename`, `peer.remove`, `peer.ping`,
   *  `peer.history`): le serve il canale, in
   *  `jenny/channels/websocket.py::_handle_peer_rpc` (`jenny/peers/rpc.py`). */
  peer(method, params = {}) {
    return send(`peer.${method}`, params);
  },

  /** Il cestino delle app (`apps.trash`, `apps.restore`, `apps.purge`):
   *  `jenny/webui/apps_commands.py`. */
  apps(method, params = {}) {
    return send(`apps.${method}`, params);
  },

  /** «Usa il telefono» (`phone.update`: l'interruttore, le app da accendere o
   *  spegnere): `jenny/webui/phone_commands.py`. */
  phone(method, params = {}) {
    return send(`phone.${method}`, params);
  },

  /** I promemoria (`cron.restore`: l'«Annulla» dopo il cestino):
   *  `jenny/webui/cron_commands.py`. */
  cron(method, params = {}) {
    return send(`cron.${method}`, params);
  },

  /** La «Rete di casa» dell'officina (`network.add`, `network.remove`):
   *  `jenny/webui/network_commands.py`. */
  network(method, params = {}) {
    return send(`network.${method}`, params);
  },

  /** «Cosa ricorda di te» (`memory.list`, `.correct`, `.remove`, `.restore`):
   *  `jenny/webui/memory_commands.py`. */
  memory(method, params = {}) {
    return send(`memory.${method}`, params);
  },

  /** «Ho fatto» e il ritorno a prima di un turno (`turn.summaries`, `.work`,
   *  `.undo`, `.redo`): `jenny/webui/turn_commands.py`. */
  turn(method, params = {}) {
    return send(`turn.${method}`, params);
  },

  /** Le bozze che aspettano un tuo tocco (`staged.list`, `staged.install`,
   *  `staged.discard`): `jenny/webui/staged_commands.py`. */
  staged(method, params = {}) {
    return send(`staged.${method}`, params);
  },

  /** I quaderni che hanno scritto mentre non c'eri (`inbox.list`,
   *  `inbox.seen`): `jenny/webui/inbox_commands.py`. */
  inbox(method, params = {}) {
    return send(`inbox.${method}`, params);
  },

  /** La bottega (`store.list`, `.installed`, `.get`, `.install`, `.update`,
   *  `.remove`, `.restore`, `.toggle`, `.export`, `.inspect`, `.import`):
   *  `jenny/webui/store_commands.py`. Nessun tool del modello le raggiunge:
   *  «Installa» e' un tocco dell'utente. */
  store(method, params = {}) {
    return send(`store.${method}`, params);
  },

  /** Il piano a lista di un quaderno (`plan.get`, `plan.list`, `plan.approve`,
   *  `plan.stop`, `plan.rollback`, …): `jenny/webui/plan_commands.py`. Come le
   *  bozze, nessun tool del modello le raggiunge: Approva, Ferma e Torna
   *  indietro sono tocchi dell'utente per costruzione. */
  plan(method, params = {}) {
    return send(`plan.${method}`, params);
  },

  /** I luoghi di un quaderno (`places.list`, `places.search`, `places.set`,
   *  `places.here`): `jenny/webui/places_commands.py`. Come il piano, nessun
   *  tool del modello le raggiunge: il punto di un luogo lo sceglie l'utente. */
  places(method, params = {}) {
    return send(`places.${method}`, params);
  },

  /** Il percorso di un quaderno condotto da un'app (`path.get`, `path.go_to`):
   *  `jenny/webui/path_commands.py`. Nessun tool del modello le raggiunge: una
   *  tappa scelta a mano e' un tocco dell'utente, e decide l'app. */
  path(method, params = {}) {
    return send(`path.${method}`, params);
  },

  /** Salva un file di testo del workspace (tetto 1 MB, lato server).
   *
   *  `base`, facoltativo, e' il testo da cui l'editor e' partito: se il file su
   *  disco non e' piu' quello il server risponde `conflict` e non scrive. Per
   *  `config.json` e' obbligatorio, e la risposta porta in `content` il testo
   *  che il server ha scritto davvero — la base del salvataggio successivo. */
  writeWorkspaceFile(path, content, base) {
    return send('workspace.write', base === undefined ? { path, content } : { path, content, base });
  },

  /** Cancella un file o una cartella del workspace. Un progetto no: il server
   *  lo rifiuta e la strada e' `deleteProject`. */
  deleteWorkspace(path) {
    return send('workspace.delete', { path });
  },

  /** Rinomina (o sposta) un file o una cartella del workspace. */
  renameWorkspace(oldPath, newPath) {
    return send('workspace.rename', { old_path: oldPath, new_path: newPath });
  },

  /** Copia un file o una cartella. Senza `dest` la copia va accanto
   *  all'originale con un nome libero, scelto dal server. */
  copyWorkspace(path, dest) {
    return send('workspace.copy', dest ? { path, dest } : { path });
  },

  /** Salva le regole che l'utente ha dato a Jenny.
   *
   *  Non e' `workspace.write` su un path: la verita' va in un file che Dream
   *  non puo' riscrivere, e dentro `SOUL.md` ne resta una copia proiettata.
   *  Le due scritture sono una sola operazione, e stanno di la'
   *  (`jenny/agent/soul_rules.py`). */
  writeSoulRules(content) {
    return send('soul.rules.write', { content });
  },

  /** Crea un progetto: una wiki nuova e vuota, piu' la riga di scope che
   *  l'utente ha scritto. Passa da qui e non da `api` proprio per quella riga:
   *  e' testo libero, e la superficie /api/ non sa trasportarne. */
  createProject(name, seed, conversation) {
    return send('project.create', { name, seed, conversation });
  },

  /** Il primo messaggio di Jenny in un quaderno appena creato. Il testo arriva
   *  alla chat dal filo; la risposta dice solo se c'e' stato (`greeted`). */
  greetProject(name, lang) {
    return send('project.greet', { name, lang });
  },

  /** Salva una pagina di quaderno modificata a mano dal lettore.
   *
   *  Non e' `writeWorkspaceFile` su `wikis/<q>/wiki/<page>`: la cartella dei
   *  quaderni la decide la config (`wiki.wikis_dir`) e il client non la
   *  conosce — comporla di qua vorrebbe dire indovinarla.
   *
   *  `base` e' il markdown da cui si e' partiti. **Queste pagine le scrive
   *  anche Jenny**: se il file e' cambiato sotto, il server risponde con
   *  `conflict` e non scrive niente. */
  writePage(wiki, page, content, base) {
    return send('page.write', { wiki, page, content, base });
  },

  /** Cancella un progetto: l'albero della wiki **e** la sua conversazione.
   *
   *  Non e' `deleteWorkspace` su `wikis/<name>`, ed e' il punto di tutto:
   *  quella toglie una cartella e non sa cosa sia un progetto, quindi lasciava
   *  la chat sotto un nome ormai libero e il progetto successivo con lo stesso
   *  nome se la riprendeva (difetto del 24/08/2026). Il server rifiuta ormai
   *  quella strada; questa e' l'altra. */
  deleteProject(name) {
    return send('project.delete', { name });
  },

  /** Rinomina un quaderno: la cartella, la sua chat, le sue pagine in casa.
   *  Fra i comandi per la stessa ragione della cancellazione: cambia il disco
   *  (v. `webui/commands.py::project_rename`). */
  renameProject(name, newName) {
    return send('project.rename', { name, new_name: newName });
  },

  /** Salva le pagine della casa: l'elenco intero e l'ordine di tutte, che deve
   *  nominare ogni pagina una volta sola, o il server lo rifiuta
   *  (`bad_request`). Torna `{ok, pages, order}` com'e' stato salvato: la
   *  gemella della lettura `api.getPages` (v. `webui/commands.py::home_pages_set`). */
  saveHomePages(pages, order) {
    return send('home.pages.set', { pages, order });
  },

  /** Nasconde un'app Android dal cassetto, o la rimette (`hidden: false`).
   *  Un'app per volta; torna `{ok, hidden}` con l'elenco com'e' stato salvato
   *  (v. `webui/commands.py::home_apps_hide`). */
  hideApp(packageName, hidden = true) {
    return send('home.apps.hide', { package: packageName, hidden });
  },

  /* ── I segreti ──────────────────────────────────────────────────────────
     Chiave del provider, token Telegram, password SSH: viaggiavano nella
     query di una GET, cioe' nella riga di richiesta che log e traceback
     vedono. Qui stanno nel frame. Fino al 02/11/2026 li chiamavano dei metodi
     omonimi di `api` che non facevano che inoltrare: adesso i chiamanti
     vengono qui, e qui sta anche la pulizia dei parametri che quegli inoltri
     facevano. Il valore di un segreto non va mai loggato. */

  /** L'elenco dei modelli di un provider, anche con una chiave non salvata. */
  providerModels({ provider, apiKey, apiBase, format }) {
    return send('settings.provider.models', {
      provider, api_key: apiKey || '', api_base: apiBase || '', format: format || '',
    });
  },

  /** Crea o aggiorna un provider; `params` come la vecchia query
   *  (`name`, `format`, `api_key`, `api_base`, `ca_bundle`, `ca_bundle_clear`).
   *  I valori vuoti si scartano: la stringa vuota vuol dire «non toccare», e
   *  `ca_bundle_clear` e' il segnale a parte per svuotare. L'errore porta il
   *  messaggio del server (quale file CA non ha potuto leggere, e dove). */
  updateProvider(params) {
    const clean = {};
    for (const [k, v] of Object.entries(params || {})) {
      if (v !== null && v !== undefined && v !== '') clean[k] = String(v);
    }
    return send('settings.provider.update', clean);
  },

  /** Aggiunge un provider **nuovo** dalla casa: nome, formato, chiave,
   *  indirizzo (vuoto = quello del formato) e il modello della domanda di
   *  prova. Non sovrascrive mai: un nome gia' usato torna
   *  `{ ok: false, error: 'name_taken' }`, una prova fallita
   *  `{ ok: false, probe: <tipo> }`, come il primo avvio; `skip_probe` e'
   *  «Salva lo stesso». A salvataggio riuscito `{ ok: true, ...impostazioni }`.
   *  Chi risponde non cambia: lo cambia chi chiama, con `switchModel`. */
  addProvider(params) {
    return send('settings.provider.add', {
      name: params.name || '',
      format: params.format || '',
      api_key: params.api_key || '',
      api_base: params.api_base || '',
      model: params.model || '',
      skip_probe: params.skip_probe ? '1' : '',
    }, { timeoutMs: ONBOARDING_SAVE_TIMEOUT_MS });
  },

  /** Salva il token del bot Telegram (il server lo valida con `getMe`). */
  saveTelegramToken(token) {
    return send('telegram.save', { token }, { timeoutMs: 30000 });
  },

  /** Crea o aggiorna un host SSH. `params` accetta anche `auth` ('key' |
   *  'password') e, solo con `auth: 'password'`, la password in chiaro, che va
   *  omessa — non mandata vuota — quando l'utente non l'ha ridigitata: assente
   *  vuol dire «tieni quella salvata». La risposta non la rimanda indietro
   *  (porta `has_password`). I `null` diventano stringa vuota: un campo
   *  svuotato (la descrizione) deve arrivare vuoto, o non si cancella. */
  saveSshHost(params) {
    const clean = {};
    for (const [k, v] of Object.entries(params || {})) clean[k] = v == null ? '' : String(v);
    return send('ssh.host.save', clean);
  },

  /** Il primo avvio: provider con la sua chiave, modello, nome di Jenny. Stava
   *  nella query di `/api/onboarding/save`; a salvataggio riuscito il server
   *  sveglia l'agente e risponde col saluto (`ok: true`, `chat_id`,
   *  `welcome_message`). Prima di salvare il server fa una domanda di prova al
   *  provider (fino a 15 s, con i suoi tentativi): se non risponde, non salva e
   *  torna `{ ok: false, probe: <tipo> }`. Per questo il tempo e' piu' lungo
   *  dei 20 s di base. `skip_probe` e' «Salva lo stesso». */
  saveOnboarding(params) {
    return send('onboarding.save', {
      provider_name: params.provider_name || params.provider || '',
      format: params.format || '',
      api_key: params.api_key || '',
      api_base: params.api_base || '',
      model: params.model || '',
      bot_name: params.bot_name || '',
      bot_icon: params.bot_icon || '',
      locale: params.locale || '',
      skip_probe: params.skip_probe ? '1' : '',
    }, { timeoutMs: ONBOARDING_SAVE_TIMEOUT_MS });
  },

};
