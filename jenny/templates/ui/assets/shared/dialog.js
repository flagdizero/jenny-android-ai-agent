/** Confirm Dialog — reusable modal with backdrop. */

import { i18n } from './i18n.js';
import { focusWhenSettled } from './sheet.js';

/** Chiude *dialog* e risolve **quando il suo evento `close` e' stato consegnato**.
 *
 * I tre modali di questo file condividono un solo elemento `<dialog>` ciascuno,
 * e `close()` non consegna il proprio evento `close` all'istante: su alcuni
 * motori — la WebView di Android fra questi — arriva come task separato.
 * Risolvere prima che quel task sia stato eseguito lascia che il chiamante apra
 * la *domanda successiva*; a quel punto l'evento e' sentito dai listener del
 * nuovo prompt, che lo leggono come «chiuso dall'utente» e lo annullano.
 *
 * Visto sul telefono il 22/08, e non era un caso di bordo: creare un progetto
 * fa due domande di seguito sullo stesso elemento (nome, poi riga di scope), e
 * la seconda si chiudeva da se' prima di comparire. Dalla UI **non si poteva
 * creare nessun progetto** — sempre e solo il toast «serve una riga».
 *
 * Qui c'era un `setTimeout(…, 0)`, che quell'evento lo consumava a vuoto *se*
 * il task del `close` veniva eseguito prima del timer. Ma sono due task source
 * diverse (DOM manipulation e timers) e l'ordine fra due source HTML non lo
 * fissa: dove il timer vince, il chiamante riapre il dialogo e l'evento
 * arretrato finisce nei listener nuovi, cioe' esattamente il guasto di sopra.
 * Non era una cintura, era una scommessa che su Chromium si vince sempre.
 *
 * Risolvere **dall'evento stesso** toglie la scommessa: il chiamante riprende
 * quando il `close` e' gia' passato, e passa mentre nessuno e' iscritto —
 * `cleanup` ha appena rimosso i propri listener e nessun altro prompt e' aperto.
 */
function closeThenResolve(dialog, resolve, value) {
  // Gia' chiuso: ci siamo arrivati dal suo stesso `close` (`close()` azzera
  // `open` di sincrono e accoda l'evento). Un altro non ne arrivera', e
  // aspettarlo vorrebbe dire non risolvere mai — cioe' il chiamante appeso, che
  // e' peggio del guasto che stiamo togliendo.
  if (!dialog.open) {
    resolve(value);
    return;
  }
  dialog.addEventListener('close', () => resolve(value), { once: true });
  dialog.close();
}

/** Il markup dei tre modali.
 *
 *  **Sta qui e non nel documento**: chi importa questo modulo ha le finestre,
 *  senza doverne tenere una copia nel proprio markup.
 *
 *  Gli `id` restano quelli: sono l'interfaccia che le tre funzioni qui sotto
 *  cercano, e un modulo che monta il proprio markup e poi lo ritrova per `id`
 *  non è più involuto di uno che se lo tiene in una variabile — è però
 *  compatibile con chi quegli `id` li conosce già (il pannello subagent, i
 *  fogli di stile, i banchi).
 *
 *  Il montaggio è **all'import** e non alla prima apertura: i nodi ci sono
 *  già quando qualcuno li cerca.
 */
const MARKUP = `
<dialog class="oc-dialog" id="oc-confirm-dialog" aria-labelledby="oc-confirm-title">
  <div class="oc-dialog-inner">
    <i class="oc-dialog-grab" aria-hidden="true"></i>
    <p class="oc-dialog-kicker" id="oc-confirm-kicker" hidden><i class="ti ti-alert-triangle" aria-hidden="true"></i><span data-i18n="dialog.irreversible">Can't be undone</span></p>
    <h2 class="oc-dialog-question" id="oc-confirm-title"></h2>
    <p class="oc-dialog-message" id="oc-confirm-message"></p>
    <div class="oc-dialog-buttons">
      <button class="oc-btn oc-btn-confirm" id="oc-confirm-ok" data-i18n="dialog.confirm">Confirm</button>
      <button class="oc-btn oc-btn-cancel" id="oc-confirm-cancel" data-i18n="common.cancel">Cancel</button>
    </div>
  </div>
</dialog>

<dialog class="oc-dialog" id="oc-prompt-dialog" aria-labelledby="oc-prompt-message">
  <div class="oc-dialog-inner">
    <i class="oc-dialog-grab" aria-hidden="true"></i>
    <h2 class="oc-dialog-question" id="oc-prompt-message"></h2>
    <input type="text" class="oc-dialog-input" id="oc-prompt-input" />
    <p class="oc-dialog-hint" id="oc-prompt-hint" hidden></p>
    <p class="oc-dialog-error" id="oc-prompt-error" role="alert" hidden></p>
    <div class="oc-dialog-buttons">
      <button class="oc-btn oc-btn-confirm" id="oc-prompt-ok" data-i18n="dialog.confirm">Confirm</button>
      <button class="oc-btn oc-btn-cancel" id="oc-prompt-cancel" data-i18n="common.cancel">Cancel</button>
    </div>
  </div>
</dialog>

<dialog class="oc-sheet oc-detail" id="oc-detail-dialog">
  <div class="oc-sheet-inner oc-detail-inner">
    <div class="oc-detail-head">
      <h2 class="oc-detail-title" id="oc-detail-title"></h2>
      <button class="oc-detail-close" id="oc-detail-close" type="button" aria-label="Close" data-i18n-aria="common.close"><i class="ti ti-x"></i></button>
    </div>
    <div class="oc-detail-body" id="oc-detail-body"></div>
    <div class="oc-dialog-buttons oc-detail-actions" id="oc-detail-actions"></div>
  </div>
</dialog>`;

/* Una volta sola, e solo se non c'è già: un secondo import non deve duplicare
   nulla, e un documento che se li porta da sé (ce ne fosse uno) vince. */
function mountDialogs() {
  if (typeof document === 'undefined' || !document.body) return;
  if (document.getElementById('oc-confirm-dialog')) return;
  const host = document.createElement('div');
  host.innerHTML = MARKUP;
  while (host.firstElementChild) document.body.appendChild(host.firstElementChild);
}

mountDialogs();

/** La domanda in grande, il resto sotto: `{ title, body }`.
 *
 *  I messaggi delle conferme sono frasi intere, scritte prima che il foglio
 *  avesse un titolo («Esci senza salvare? Le modifiche a questa pagina si
 *  perdono.»), e chi chiama resta com'e' (proposta A, 01/12/2026). Il titolo e'
 *  la **prima frase che finisce con `?`**, ovunque stia: «Jenny ha cambiato
 *  questa pagina… La ricarico? Quel che hai scritto si perde.» ha per titolo
 *  «La ricarico?», e il resto, nell'ordine, fa da spiegazione.
 *
 *  Senza una domanda: un messaggio corto e' tutto titolo («Nuovo nome:»), uno
 *  lungo tutto spiegazione — una frase di tre righe nel carattere dei titoli
 *  e' un muro. Una domanda lunga resta spiegazione per la stessa ragione. */
const TITLE_MAX = 90;

function splitQuestion(message) {
  const text = String(message ?? '').trim();
  // Una frase finisce col punto (o ? ! …), anche dentro una virgoletta che si
  // chiude: «Togliere «pane»?» sì, «il quaderno «cucina» per sempre» no.
  const sentences = text.split(/(?<=[.!?…][»"')\]]*)\s+/);
  const at = sentences.findIndex((s) => /\?[»"')\]]*$/.test(s));
  if (at >= 0 && sentences[at].length <= TITLE_MAX) {
    const rest = sentences.filter((_, i) => i !== at).join(' ');
    return { title: sentences[at], body: rest };
  }
  if (text.length <= TITLE_MAX && sentences.length === 1) return { title: text, body: '' };
  return { title: '', body: text };
}

/** Apre una domanda **sotto Jenny**, e restituisce chi la rimette a posto.
 *
 *  `showModal()` mette il `<dialog>` nel top layer, sopra ogni `z-index`: anche
 *  sopra Jenny, che nella casa sta sopra a tutto (19/09/2026). Il foglio dal
 *  basso lascia lo spazio a destra apposta per lei, quindi qui si apre con
 *  `show()` e il velo e' il `<dialog>` stesso, a un livello sotto il suo
 *  (`.oc-dialog` in mobile-style.css). Quel che `showModal()` dava gratis si
 *  rifà a mano: il resto della pagina diventa `inert` (niente tocchi, niente
 *  fuoco, TalkBack non ci entra; Jenny si vede e non si tocca) ed Esc manda il
 *  `cancel` annullabile, come Indietro con `dismissTopDialog`.
 *
 *  **Sopra un altro modale si torna a `showModal()`**: quello rende inerte tutto
 *  il resto del documento, e una domanda fuori dal top layer resterebbe sotto
 *  il suo velo, intoccabile. Lì Jenny e' già coperta dal foglio di sotto.
 *
 *  Si riappende in coda al `body` prima di aprirsi: «più in alto» per
 *  `dismissTopDialog` è l'ultimo nell'ordine del documento, e una conferma
 *  chiesta da un modulo costruito al volo veniva prima di lui — Indietro
 *  chiudeva il modulo e lasciava la domanda.
 *
 *  Il ritorno e' idempotente e gira anche dal `close` del dialog: chi lo
 *  smonta senza aspettare l'evento (`formDialog`) lo chiama da sé, perché una
 *  pagina lasciata `inert` è una casa morta. */
function openQuestion(dialog) {
  document.body.appendChild(dialog);
  /* Il dialog deve poter tenere il fuoco mentre il foglio sale: `show()` lo da'
     al primo campo, e su un telefono la tastiera si apriva a meta' salita,
     rimpicciolendo la finestra di colpo. `focusWhenSettled` lo tiene qui e lo
     passa al campo quando il foglio e' arrivato. */
  dialog.tabIndex = -1;
  let modalOpen = false;
  try { modalOpen = Boolean(document.querySelector('dialog:modal')); } catch { /* :modal ignoto */ }
  if (modalOpen) {
    dialog.showModal();
    return () => {};
  }
  dialog.show();
  const asleep = [];
  for (const el of Array.from(document.body.children)) {
    if (el === dialog || el.inert || el.localName === 'script' || el.localName === 'style') continue;
    el.inert = true;
    asleep.push(el);
  }
  const onKey = (e) => {
    if (e.key !== 'Escape' || !dialog.open) return;
    e.preventDefault();
    if (dialog.dispatchEvent(new Event('cancel', { cancelable: true }))) dialog.close();
  };
  document.addEventListener('keydown', onKey, true);
  let done = false;
  const release = () => {
    if (done) return;
    done = true;
    for (const el of asleep) el.inert = false;
    document.removeEventListener('keydown', onKey, true);
    dialog.removeEventListener('close', release);
  };
  dialog.addEventListener('close', release);
  return release;
}

/** *danger*: il si' fa qualcosa che non si annulla (eliminare per sempre). Il
 *  bottone e' rosso, non dell'accento: lo stesso colore della conferma di
 *  tutti i giorni diceva che era una domanda come le altre (giro UX del
 *  10/10/2026). Sopra il titolo lo dice anche una riga rossa, «Non si può
 *  annullare». */
export function confirmDialog(message, okText, cancelText, { danger = false } = {}) {
  okText = okText || i18n.t('dialog.confirm');
  cancelText = cancelText || i18n.t('common.cancel');
  const dialog = document.getElementById('oc-confirm-dialog');
  if (!dialog) return Promise.resolve(false);
  // Dialog condiviso: una seconda apertura (doppio tap) mentre è già aperto
  // ripartirebbe sui listener della prima; si tratta come "annullato".
  if (dialog.open) return Promise.resolve(false);

  const msgEl = document.getElementById('oc-confirm-message');
  const titleEl = document.getElementById('oc-confirm-title');
  const kickerEl = document.getElementById('oc-confirm-kicker');
  const okBtn = document.getElementById('oc-confirm-ok');
  const cancelBtn = document.getElementById('oc-confirm-cancel');

  if (!msgEl || !okBtn || !cancelBtn) return Promise.resolve(false);

  const { title, body } = titleEl ? splitQuestion(message) : { title: '', body: message };
  if (titleEl) {
    titleEl.textContent = title;
    titleEl.hidden = !title;
  }
  msgEl.textContent = body;
  msgEl.hidden = !body;
  if (kickerEl) {
    kickerEl.hidden = !danger;
    // Dal dizionario a ogni apertura: la casa non ripassa i `data-i18n`.
    const words = kickerEl.querySelector('span');
    if (words) words.textContent = i18n.t('dialog.irreversible');
  }
  okBtn.textContent = okText;
  cancelBtn.textContent = cancelText;
  okBtn.classList.toggle('oc-btn-danger', danger);

  return new Promise((resolve) => {
    let settled = false;
    let release = () => {};
    const cleanup = (value) => {
      if (settled) return;
      settled = true;
      // Prima di risolvere: chi aspetta può aprire subito un'altra domanda,
      // e la troverebbe con la pagina sotto ancora addormentata da questa.
      release();
      okBtn.removeEventListener('click', onOk);
      cancelBtn.removeEventListener('click', onCancel);
      dialog.removeEventListener('click', onVeil);
      dialog.removeEventListener('close', onClose);
      dialog.removeEventListener('cancel', onCancel);
      closeThenResolve(dialog, resolve, value);
    };

    const onOk = () => cleanup(true);
    const onCancel = () => cleanup(false);
    const onClose = () => cleanup(false);
    // Il tocco sul velo: e' un no. Una conferma chiede il permesso di fare,
    // e chi tocca fuori non l'ha dato. (Il prompt no: perderebbe il testo.)
    const onVeil = (e) => { if (e.target === dialog) cleanup(false); };

    okBtn.addEventListener('click', onOk);
    cancelBtn.addEventListener('click', onCancel);
    dialog.addEventListener('click', onVeil);
    dialog.addEventListener('close', onClose);
    dialog.addEventListener('cancel', onCancel);

    release = openQuestion(dialog);
  });
}

/** Modale di dettaglio: titolo, corpo scorrevole, azioni in fondo.
 *
 * Risolve con l'`id` dell'azione premuta, o `null` per qualunque forma di
 * chiusura. Chiudersi *sempre* alla scelta è deliberato: su telefono una modale
 * che resta aperta dopo un tap su "Ferma" nasconde proprio il pannello dove
 * l'effetto si vede, e il toast è già la conferma.
 *
 * `bodyHtml` è markup: chi chiama ha già escapato il contenuto (è il pattern del
 * resto della UI, che costruisce le righe come stringhe).
 *
 * Vie d'uscita: bottone X, tap sul backdrop, Esc e gesto Indietro di Android.
 * Le ultime due arrivano gratis dall'evento `cancel` di <dialog> + showModal();
 * il backdrop no — un click sull'elemento dialog che non passa da .oc-dialog-inner
 * è per definizione fuori dal riquadro.
 */
export function detailDialog({ title = '', bodyHtml = '', actions = [], stacked = false } = {}) {
  const dialog = document.getElementById('oc-detail-dialog');
  if (!dialog) return Promise.resolve(null);
  if (dialog.open) return Promise.resolve(null);

  const titleEl = document.getElementById('oc-detail-title');
  const bodyEl = document.getElementById('oc-detail-body');
  const actionsEl = document.getElementById('oc-detail-actions');
  const closeBtn = document.getElementById('oc-detail-close');
  if (!titleEl || !bodyEl || !actionsEl || !closeBtn) return Promise.resolve(null);

  titleEl.textContent = title;
  bodyEl.innerHTML = bodyHtml;
  bodyEl.scrollTop = 0;
  actionsEl.innerHTML = '';
  /* `stacked`: i tasti uno sotto l'altro a tutta larghezza — un menu di gesti, non
     la coppia Annulla/Conferma. */
  actionsEl.classList.toggle('is-stacked', Boolean(stacked));
  for (const action of actions) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'oc-btn ' + (action.variant === 'primary' ? 'oc-btn-confirm' : 'oc-btn-cancel');
    btn.dataset.actionId = action.id;
    // textContent, non innerHTML: le etichette vengono da i18n, ma il canale
    // resta un canale — nessun markup entra da qui.
    btn.textContent = action.label || action.id;
    actionsEl.appendChild(btn);
  }

  return new Promise((resolve) => {
    let settled = false;
    const cleanup = (value) => {
      if (settled) return;
      settled = true;
      actionsEl.removeEventListener('click', onAction);
      closeBtn.removeEventListener('click', onCancel);
      dialog.removeEventListener('click', onBackdrop);
      dialog.removeEventListener('close', onClose);
      dialog.removeEventListener('cancel', onCancel);
      closeThenResolve(dialog, resolve, value);
    };
    const onAction = (e) => {
      const btn = e.target.closest('[data-action-id]');
      if (btn) cleanup(btn.dataset.actionId);
    };
    const onCancel = () => cleanup(null);
    const onClose = () => cleanup(null);
    const onBackdrop = (e) => { if (e.target === dialog) cleanup(null); };

    actionsEl.addEventListener('click', onAction);
    closeBtn.addEventListener('click', onCancel);
    dialog.addEventListener('click', onBackdrop);
    dialog.addEventListener('close', onClose);
    dialog.addEventListener('cancel', onCancel);

    dialog.showModal();
  });
}

/** Prompt con input testuale. Risolve con la stringa inserita, o null se annullato.
 *
 *  `hint` e' una riga sotto il campo, per dire la regola **prima** che la si
 *  sbagli. `validate(value)` torna `null` se il valore va bene, altrimenti il
 *  testo dell'errore: il dialog allora resta aperto, col testo scritto e
 *  l'errore sotto, e Conferma riprova. Senza, un nome sbagliato chiudeva tutto
 *  con un toast e quel che avevi scritto era perso (collaudo del 27/09/2026).
 *  Chi non passa `validate` ha il comportamento di sempre. */
export function promptDialog(message, {
  placeholder = '', initial = '', okText, cancelText, hint = '', validate = null,
} = {}) {
  okText = okText || i18n.t('dialog.confirm');
  cancelText = cancelText || i18n.t('common.cancel');
  const dialog = document.getElementById('oc-prompt-dialog');
  if (!dialog) return Promise.resolve(null);
  if (dialog.open) return Promise.resolve(null);

  const msgEl = document.getElementById('oc-prompt-message');
  const inputEl = document.getElementById('oc-prompt-input');
  const okBtn = document.getElementById('oc-prompt-ok');
  const cancelBtn = document.getElementById('oc-prompt-cancel');
  if (!msgEl || !inputEl || !okBtn || !cancelBtn) return Promise.resolve(null);

  const hintEl = document.getElementById('oc-prompt-hint');
  const errorEl = document.getElementById('oc-prompt-error');

  msgEl.textContent = message;
  inputEl.placeholder = placeholder;
  inputEl.value = initial;
  okBtn.textContent = okText;
  cancelBtn.textContent = cancelText;
  if (hintEl) {
    hintEl.textContent = hint;
    hintEl.hidden = !hint;
  }
  const showError = (text) => {
    if (!errorEl) return;
    errorEl.textContent = text || '';
    errorEl.hidden = !text;
    inputEl.setAttribute('aria-invalid', text ? 'true' : 'false');
  };
  showError('');

  return new Promise((resolve) => {
    let settled = false;
    let release = () => {};
    const cleanup = (val) => {
      if (settled) return;
      settled = true;
      release();
      okBtn.removeEventListener('click', onOk);
      cancelBtn.removeEventListener('click', onCancel);
      inputEl.removeEventListener('keydown', onKey);
      inputEl.removeEventListener('input', onInput);
      dialog.removeEventListener('close', onClose);
      dialog.removeEventListener('cancel', onCancel);
      closeThenResolve(dialog, resolve, val);
    };
    const onOk = () => {
      const problem = typeof validate === 'function' ? validate(inputEl.value) : null;
      if (problem) {
        showError(problem);
        inputEl.focus();
        return;
      }
      cleanup(inputEl.value);
    };
    const onCancel = () => cleanup(null);
    const onClose = () => cleanup(null);
    const onKey = (e) => { if (e.key === 'Enter') { e.preventDefault(); onOk(); } };
    // L'errore e' di quel che c'era scritto: correggendo, sparisce.
    const onInput = () => showError('');

    okBtn.addEventListener('click', onOk);
    cancelBtn.addEventListener('click', onCancel);
    inputEl.addEventListener('keydown', onKey);
    inputEl.addEventListener('input', onInput);
    dialog.addEventListener('close', onClose);
    dialog.addEventListener('cancel', onCancel);

    release = openQuestion(dialog);
    // Il fuoco quando il foglio e' arrivato (v. `focusWhenSettled`): prima
    // lo faceva saltare.
    focusWhenSettled(inputEl, dialog.querySelector('.oc-dialog-inner'));
  });
}

/** Un modulo in una finestra: titolo, campi, Annulla e un bottone pieno.
 *
 *  Erano cinque finestre costruite a mano — l'host SSH e il provider,
 *  la passphrase e il riavvio del backup, la password del Drive —
 *  con lo stesso titolo a stile in linea e tre modi diversi di non farsi
 *  chiudere a metà; quella dell'host SSH nessuno: Indietro durante il
 *  salvataggio la smontava sotto la richiesta, e un secondo tocco su Salva
 *  ne mandava una seconda.
 *
 *  - `bodyHtml` è markup già escapato da chi chiama; titolo ed etichette
 *    entrano come testo.
 *  - `setup(dialog)` gira montata la finestra e prima di aprirla: i
 *    listener dei campi.
 *  - `onOk(dialog)` può essere asincrona. Quel che restituisce chiude la
 *    finestra e risolve la Promise; `undefined` la lascia aperta (un campo da
 *    correggere: l'errore lo dice chi chiama). Mentre gira la finestra è
 *    **occupata**: bottoni spenti, Annulla, Indietro ed Esc rifiutati, un
 *    secondo tocco ignorato; `busyText` è l'etichetta del bottone intanto.
 *  - `cancelText: null`: niente Annulla e niente congedo (il riavvio dopo un
 *    ripristino, che consuma Indietro restando dov'è).
 *
 *  Risolve con il valore di `onOk`, o `null` per ogni altra chiusura — anche
 *  una che non passa da `cancel` (un `close()` diretto, una rimozione): una
 *  Promise appesa lascerebbe chi aspetta occupato per sempre. Chiudendosi
 *  svuota i campi password, che così non restano nel DOM. */
export function formDialog({
  id, title = '', bodyHtml = '', okText, cancelText, busyText = '', setup, onOk,
} = {}) {
  const cancellable = cancelText !== null;
  const dialog = document.createElement('dialog');
  dialog.className = 'oc-dialog oc-dialog-form';
  if (id) dialog.id = id;
  dialog.innerHTML = `
    <div class="oc-dialog-inner">
      <i class="oc-dialog-grab" aria-hidden="true"></i>
      <h3 class="oc-dialog-title"></h3>
      ${bodyHtml}
      <div class="oc-dialog-buttons">
        <button class="oc-btn oc-btn-confirm" type="button" data-form-ok></button>
        ${cancellable ? '<button class="oc-btn oc-btn-cancel" type="button" data-form-cancel></button>' : ''}
      </div>
    </div>`;
  dialog.querySelector('.oc-dialog-title').textContent = title;
  const okBtn = dialog.querySelector('[data-form-ok]');
  const cancelBtn = dialog.querySelector('[data-form-cancel]');
  okBtn.textContent = okText || i18n.t('dialog.confirm');
  if (cancelBtn) cancelBtn.textContent = cancelText || i18n.t('common.cancel');
  document.body.appendChild(dialog);

  return new Promise((resolve) => {
    let settled = false;
    let release = () => {};
    const done = (value) => {
      if (settled) return;
      settled = true;
      // Qui il dialog si smonta subito dopo: il suo `close` potrebbe non
      // arrivare a nessuno, e la pagina sotto resterebbe addormentata.
      release();
      dialog.querySelectorAll('input[type="password"]').forEach((input) => { input.value = ''; });
      if (dialog.open) dialog.close();
      dialog.remove();
      resolve(value);
    };
    const setBusy = (busy) => {
      if (busy) dialog.dataset.busy = '1';
      else delete dialog.dataset.busy;
      dialog.querySelectorAll('.oc-btn').forEach((b) => { b.disabled = busy; });
    };
    const ok = async () => {
      if (dialog.dataset.busy || !onOk) return;
      const label = okBtn.textContent;
      setBusy(true);
      if (busyText) okBtn.textContent = busyText;
      let value;
      try {
        value = await onOk(dialog);
      } catch (err) {
        console.error('form dialog:', err);
      } finally {
        setBusy(false);
        okBtn.textContent = label;
      }
      if (value !== undefined) done(value);
    };
    okBtn.addEventListener('click', ok);
    cancelBtn?.addEventListener('click', () => { if (!dialog.dataset.busy) done(null); });
    dialog.addEventListener('cancel', (e) => {
      e.preventDefault();
      if (cancellable && !dialog.dataset.busy) done(null);
    });
    dialog.addEventListener('close', () => done(null));
    setup?.(dialog);
    release = openQuestion(dialog);
    // Il primo campo, a foglio arrivato (v. `openQuestion`).
    focusWhenSettled(dialog.querySelector('input, select, textarea'),
      dialog.querySelector('.oc-dialog-inner'));
  });
}

/** Congeda il `<dialog>` aperto più in alto, con la semantica di Esc. Vero se
 *  ce n'era uno, anche quando ha rifiutato di chiudersi.
 *
 *  **Uno per tutti e due i gusci, guardando `dialog[open]`**, invece di elenchi
 *  di id scritti a mano: la casa ne teneva cinque, e il foglio «Fermala»
 *  (`home-work-sheet`), che in nessuno c'era, Indietro lo saltava e chiudeva la
 *  chat sotto (02/11/2026). Fogli, dialoghi, la foto a tutto schermo, le
 *  finestre delle estensioni: sono tutti `<dialog>`, con `showModal()` o — le
 *  domande, che restano sotto Jenny — con `show()` (`openQuestion`).
 *
 *  «Più in alto» è l'ultimo nell'ordine del documento: i fogli fissi stanno
 *  nell'HTML, e chi si apre sopra di loro si appende in coda al `body` quando si
 *  apre — le domande (`openQuestion`), la foto della galleria — cioè sopra il
 *  foglio da cui è partito.
 *
 *  L'evento `cancel`, annullabile, e `close()` solo se nessuno l'ha rifiutato:
 *  chi aspettava una risposta riceve un no, e chi non vuole chiudersi (il
 *  riavvio dopo un ripristino) consuma la pressione restando dov'è. */
export function dismissTopDialog() {
  const open = document.querySelectorAll('dialog[open]');
  if (!open.length) return false;
  const top = open[open.length - 1];
  if (top.dispatchEvent(new Event('cancel', { cancelable: true }))) top.close();
  return true;
}

/** Una domanda, non un foglio: i tre modali di questo file e chi ne prende la
 *  forma (`.oc-dialog`: la passphrase e il riavvio del backup, la password del
 *  Drive). Chi chiude «i fogli di un momento» le lascia aperte: qualcuno
 *  aspetta la risposta. */
export function isQuestionDialog(dialog) {
  return Boolean(dialog?.matches?.('.oc-dialog, .oc-detail'));
}
