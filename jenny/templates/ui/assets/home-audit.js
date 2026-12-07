/** La casa — «Segnala»: dire a Jenny «questa frase qui e' sbagliata».
 *
 *  **Non e' un doppione di «Modifica»**, e la differenza e' il verbo:
 *
 *    - Modifica  = *lo aggiusto io adesso*. Un refuso, una riga storta.
 *    - Segnala   = *e' sbagliato nel merito, aggiustalo tu*.
 *
 *  Una segnalazione e' un messaggio nella chat del quaderno, con la pagina e
 *  la frase scelta: e' quello che Jenny legge e su cui lavora nel turno. Qui
 *  si sceglie la frase e si scrive il commento; in chat lo porta la casa
 *  (`onFiled`).
 *
 *  Fino al 29/11/2026 ogni segnalazione scriveva anche un file in `audit/`
 *  (comando `audit.create`), che una passata a orario rileggeva e chiudeva. La
 *  passata e' stata tolta il 27/11/2026, e da allora quei file restavano aperti
 *  senza che nessuno li leggesse: il file e il comando sono usciti, il gesto
 *  resta. I file gia' scritti in un quaderno restano dove sono.
 *
 *  **Niente gravita'.** Il formato aveva quattro livelli — info/suggest/warn/
 *  error — che chi segnalava sceglieva prima di scrivere. Sono usciti il
 *  22/09/2026: erano un campo da coda di smistamento, e qui chi segnala e chi
 *  corregge sono la stessa persona. Un menu' che chiede di dare un voto alla
 *  propria lamentela e' la cosa piu' innaturale che ci fosse in questa
 *  schermata.
 */

import { showToast } from './shared/utils.js';
import { focusWhenSettled } from './shared/sheet.js';
import { i18n } from './shared/i18n.js';
import { selectionInside, onSelectionChange } from './shared/selection.js';

/** Tetto sul commento. Nacque come limite di trasporto, quando il commento
 *  viaggiava nella query di una GET. Resta per l'altra ragione: oltre non e'
 *  piu' un riscontro su una frase, e' una pagina — e quella si scrive. */
const MAX_COMMENT = 500;

/** Dove sta il testo scelto nel **markdown sorgente** della pagina.
 *
 *  La selezione avviene nel reso, ma a Jenny la frase arriva citata, e lei la
 *  cerca nel `.md`: il sorgente e' gia' in mano (`/api/page` manda `raw`), e
 *  basta ritrovarci dentro il testo scelto.
 *
 *  **Con un controllo di unicita'.** Se quel testo compare piu' di una volta
 *  la citazione e' ambigua, e allora lo si dice invece di mandarla alla cieca:
 *  un commento attaccato al punto sbagliato e' peggio di un commento non
 *  scritto, perche' nessuno dei due lati se ne accorge.
 *
 *  @returns `{ok: true, start, end}` | `{ok: false, reason: 'empty'|'notFound'|'ambiguous'}`
 */
export function offsetsIn(raw, selected) {
  const needle = String(selected || '');
  if (!needle.trim()) return { ok: false, reason: 'empty' };
  const hay = String(raw || '');
  const first = hay.indexOf(needle);
  if (first < 0) return { ok: false, reason: 'notFound' };
  if (hay.indexOf(needle, first + 1) >= 0) return { ok: false, reason: 'ambiguous' };
  return { ok: true, start: first, end: first + needle.length };
}

/** Il messaggio che la casa manda in chat per una segnalazione.
 *
 *  Tre pezzi, e ognuno serve a una cosa sola:
 *
 *    - il **titolo**, perche' lei sappia quale pagina senza aprire il file;
 *    - la **citazione**, perche' la rivedi tu nella tua cronologia — ed e' il
 *      modo in cui un umano dice «questa frase qui»;
 *    - il **commento**, cioe' cosa c'e' che non va.
 *
 *  I segnaposto li riempie `i18n.t`, che sostituisce con una funzione: un
 *  `.replace(string, text)` interpreta `$$`, `$&` e `$'` dentro il testo, e
 *  una formula citata (`$$E = mc^2$$`) arrivava a Jenny storpiata. Una passata
 *  sola, anche: un titolo che contiene «{quote}» resta com'e'.
 */
export function reportMessage({ title, quote, comment }) {
  const head = i18n.t('home.audit.msgHead', {
    page: String(title || ''),
    quote: String(quote || '').trim(),
  });
  return `${head}\n${String(comment || '').trim()}`;
}

export class HomeAudit {
  constructor(reader) {
    this.reader = reader;
    /** Chi porta la segnalazione in chat. Sta fuori perche' questa classe non
     *  sa niente di stanze ne' di sessioni: sa solo che c'e' qualcosa da dire. */
    this.onFiled = null;
    this.barEl = document.getElementById('home-sel-bar');
    this.openBtn = document.getElementById('home-sel-report');
    this.dialog = document.getElementById('home-audit-dialog');
    this.quoteEl = document.getElementById('home-audit-quote');
    this.commentEl = document.getElementById('home-audit-comment');
    this.sendBtn = document.getElementById('home-audit-send');
    this.cancelBtn = document.getElementById('home-audit-cancel');
    this.titleEl = document.getElementById('home-audit-title');
    /** Il testo su cui si e' aperto il foglio: la selezione sparisce appena il
     *  dialogo prende il fuoco, quindi va copiata adesso. */
    this._selected = '';

    this.openBtn?.addEventListener('click', () => this.open());
    this.cancelBtn?.addEventListener('click', () => this.dialog?.close());
    this.sendBtn?.addEventListener('click', () => this.send());
    if (this.commentEl) this.commentEl.maxLength = MAX_COMMENT;
    onSelectionChange(() => this.refresh());
  }

  /** La barra compare quando c'e' del testo scelto **dentro la pagina**, e
   *  solo se non si sta gia' modificando: li' il gesto e' un altro. */
  refresh() {
    if (!this.barEl) return;
    const active = !this.reader?.editing
      && selectionInside(this.reader?.bodyEl)
      && !!this.reader?.raw;
    this.barEl.hidden = !active;
  }

  applyTranslations() {
    if (this.openBtn) this.openBtn.textContent = i18n.t('home.audit.report');
    if (this.titleEl) this.titleEl.textContent = i18n.t('home.audit.title');
    if (this.sendBtn) this.sendBtn.textContent = i18n.t('home.audit.send');
    if (this.cancelBtn) this.cancelBtn.textContent = i18n.t('common.cancel');
    if (this.commentEl) this.commentEl.placeholder = i18n.t('home.audit.placeholder');
  }

  /** Apre il foglio sul testo scelto.
   *
   *  Il testo si controlla **qui**, non solo all'invio: scelto a cavallo di
   *  un grassetto, o ripetuto nella pagina, Jenny non saprebbe ritrovarlo, e
   *  scoprirlo dopo aver scritto il commento vuol dire buttarlo via. Lo si
   *  dice subito, e il foglio non si apre. */
  open() {
    const selected = String(document.getSelection() || '');
    if (!selected.trim()) return;
    const spot = offsetsIn(this.reader?.raw, selected);
    if (!spot.ok) {
      showToast(i18n.t(`home.audit.${spot.reason}`), 'error');
      return;
    }
    this._selected = selected;
    if (this.quoteEl) this.quoteEl.textContent = selected;
    if (this.commentEl) this.commentEl.value = '';
    /* La selezione si chiude adesso: aperto il dialogo il fuoco va li' dentro e
       i manici resterebbero appesi sopra una pagina che non si tocca piu'. */
    document.getSelection()?.removeAllRanges();
    this.refresh();
    this.dialog?.showModal();
    focusWhenSettled(this.commentEl, this.dialog);
  }

  /** Chiude il foglio e passa la segnalazione alla chat. Il foglio si chiude
   *  prima: un secondo tocco su Invia non trova piu' niente da mandare. */
  send() {
    if (!this.dialog?.open) return;
    const comment = (this.commentEl?.value || '').trim();
    if (!comment) {
      showToast(i18n.t('home.audit.needComment'), 'info');
      return;
    }
    /* La pagina puo' essere cambiata sotto il foglio aperto (una rilettura
       dopo un turno di Jenny): si ricontrolla che la frase ci sia ancora. */
    const spot = offsetsIn(this.reader?.raw, this._selected);
    if (!spot.ok) {
      showToast(i18n.t(`home.audit.${spot.reason}`), 'error');
      return;
    }
    this.dialog.close();
    this.onFiled?.({
      title: this.reader.title || this.reader.path,
      quote: this._selected,
      comment,
    });
  }
}
