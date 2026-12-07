/** Cancellare un progetto: la domanda, la chiamata, l'esito.
 *
 * **Perché è un modulo e non un metodo del file manager.** Un progetto si crea
 * dal chip dello scope, sopra il composer, e fino alla 0.9.x si cancellava solo
 * dal file manager della tab Workspace — dopo aver saputo che i progetti vivono
 * in `wikis/`. Chi ne aveva creato uno per sbaglio non trovava la strada
 * indietro: è la seconda metà della issue #11, ed è la stessa risposta della
 * prima — l'azione va dove sta il suo oggetto. Ora i chiamanti sono due, e il
 * flusso vive in uno solo.
 *
 * Quel che segue la cancellazione
 * (uscire dallo scope, ridisegnare un elenco, tornare all'explorer) è di chi
 * chiama e cambia da chiamante a chiamante; quel che è comune, e va detto allo
 * stesso modo dovunque, è la domanda: quante conversazioni si porta via, e
 * se ci sono, le sue app con i loro progressi e quello che Jenny ha imparato lì
 * (`app_data`, `skills` di `describe_project`): un quaderno è una Jenny chiusa,
 * e quello che è suo va via con lui.
 */

import { api } from './api-client.js';
import { rpc } from './rpc-client.js';
import { showToast } from './utils.js';
import { confirmDialog } from './dialog.js';
import { i18n } from './i18n.js';

/** Le frasi del giro, come chiavi i18n: quel che si cancella è un **quaderno**.
 *  Stessa forma di `NOTEBOOK_WORDS` in
 *  `project-create.js`.
 */
export const NOTEBOOK_DELETE_WORDS = {
  confirm: 'workspace.deleteProjectConfirm',
  confirmWithChat: 'workspace.deleteProjectConfirmWithChat',
  failed: 'workspace.deleteProjectFailed',
  busy: 'workspace.deleteProjectBusy',
  ok: 'workspace.deleteProjectForever',
  alsoApps: 'workspace.deleteProjectAlsoApps',
  alsoSkills: 'workspace.deleteProjectAlsoSkills',
  alsoBoth: 'workspace.deleteProjectAlsoBoth',
};

/** La chiave della frase «con lui va via anche…» per *described*, o `null`. */
export function alsoGoesKey(described, words = NOTEBOOK_DELETE_WORDS) {
  const apps = Number(described?.app_data) > 0;
  const skills = Number(described?.skills) > 0;
  if (apps && skills) return words.alsoBoth || null;
  if (apps) return words.alsoApps || null;
  if (skills) return words.alsoSkills || null;
  return null;
}

/** Chiede conferma e cancella *name*. Ritorna `true` solo se è sparito davvero.
 *
 *  `false` copre due casi che al chiamante interessano allo stesso modo — ha
 *  detto di no, oppure il server ha rifiutato — perché in entrambi il progetto
 *  c'è ancora e non va tolto da nessun elenco. L'errore lo dice il toast, qui.
 *
 *  @param words  le chiavi i18n da usare (v. `NOTEBOOK_DELETE_WORDS`).
 */
export async function deleteProjectFlow(name, words = NOTEBOOK_DELETE_WORDS) {
  if (!name) return false;

  let described = null;
  try {
    described = await api.describeProject(name);
  } catch (err) {
    // Non sapere quante conversazioni si porta via non deve impedire di
    // cancellare: si chiede con la domanda breve. Fallire *chiuso* qui vorrebbe
    // dire che un gateway lento rende incancellabile un progetto.
    console.warn('project describe failed:', err);
  }
  const messages = described?.conversation?.messages;
  const also = alsoGoesKey(described, words);
  const question = (messages
    ? i18n.t(words.confirmWithChat, { name, count: messages })
    : i18n.t(words.confirm, { name })) + (also ? ` ${i18n.t(also)}` : '');
  /* Definitivo, e lo dice: bottone rosso «Elimina per sempre», non il
     «Conferma» di ogni domanda (scelta dell'utente, 10/10/2026). */
  const ok = words.ok ? i18n.t(words.ok) : null;
  if (!(await confirmDialog(question, ok, null, { danger: true }))) return false;

  try {
    await rpc.deleteProject(name);
  } catch (err) {
    console.warn('project.delete failed:', err?.code || '(no code)', err?.message);
    // `conflict` e' il rifiuto per chi ci sta ancora scrivendo (un turno, un
    // subagent, una passata): una condizione attesa, da dire com'e', non un
    // fallimento generico. Chi non ha la frase ricade su quella di sempre.
    const key = err?.code === 'conflict' && words.busy ? words.busy : words.failed;
    /* Un piano aperto tiene il quaderno (`plan_running`): si dice quello. */
    showToast(err?.code === 'plan_running' ? i18n.t('home.plan.lockDelete', { name })
      : i18n.t(key, { name }), 'error');
    return false;
  }
  /* La bacheca sta dentro la cartella del quaderno, e se ne va con lui: non
     c'e' niente da togliere a mano. */
  return true;
}
