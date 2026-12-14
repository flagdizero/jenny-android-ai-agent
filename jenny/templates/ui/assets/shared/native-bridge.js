/* Il ponte verso il guscio Android, ricomposto in un solo `window.JennyNative`.
 *
 * **Script classico, non un modulo, e caricato in <head> subito dopo
 * bootstrap.js**: i chiamanti leggono `window.JennyNative` già mentre i moduli
 * si costruiscono (l'inset di gesture del cassetto, `onNativeReady`), quindi
 * l'oggetto deve esistere prima che il primo modulo giri.
 *
 * **Perché il nativo arriva da due porte** (v. `installNativeBridges` in
 * MainActivity.kt). Un oggetto di `addJavascriptInterface` compare in OGNI
 * frame della WebView, qualunque sia la sua origine — e questa WebView ospita
 * le cornici delle Jenny App e la vista esterna, cioè HTML che non è nostro.
 * Quando il ponte era uno solo, una di quelle pagine poteva copiare
 * `config.json`, con le chiavi dei provider, nella cartella Download.
 *
 * - `JennyNativeInfo` (addJavascriptInterface): solo letture innocue, sincrone.
 * - `JennyNativePort` (addWebMessageListener): tutto il resto. Chromium lo
 *   inietta solo nei frame dell'origine del gateway, e il Kotlin accetta in più
 *   solo il frame principale. È asincrono: un comando parte e basta, una
 *   domanda torna come Promise.
 *
 * Fuori dal guscio (browser, banco) non c'è nessuna delle due porte e
 * `window.JennyNative` resta indefinito: è così che i chiamanti sanno di non
 * essere su Android, e non va cambiato.
 *
 * I tre elenchi sono lo specchio di `JennyNativeInfo` e di
 * `NativeCommands.dispatch` nel Kotlin: un test li confronta, perché un nome
 * sbagliato da una parte sola è un metodo che non esiste, in silenzio.
 */
(function (win) {
  'use strict';

  /* Sincroni, da `JennyNativeInfo`. Letture che una qualunque cornice può fare
     senza danno: niente che scriva, apra o legga un dato dell'utente. */
  const READS = [
    'hasHardwareKeyboard',
    'isBatteryExempt',
    'hasLocationPermission',
    'systemUpdatedSinceLastRun',
    'deviceManufacturer',
    /* Se Jenny e' la Home del telefono: il valore della riga «Schermata
       Home» di Impostazioni (`home-you.js`). */
    'isDefaultHome',
  ];

  /* Comandi senza risposta: partono e basta, come prima (i chiamanti non
     leggevano il valore di ritorno). */
  const COMMANDS = [
    'setGestureExclusion',
    'setLauncherUsage',
    'setMascotSize',
    'setMascotCostume',
    'setFloatingPalette',
    'setFloatingBubble',
    'chatOpened',
    'chatClosed',
    'setEditableFocus',
    'setThemeBars',
    'exportBackup',
    'importBackup',
    'restartApp',
    'requestBatteryExemption',
    'requestLocationPermission',
    /* `chooseHome()`: la domanda di sistema per diventare la Home, o la pagina
       dell'app Home se lo e' gia' (o se Android non chiede piu'). L'esito torna
       come evento `jenny-home-role`. */
    'chooseHome',
    /* `openMap(lat, lng, etichetta, href)`: la scheda di un posto in chat
       (`shared/places.js`). App Maps, poi qualunque app di mappe, poi il
       browser. */
    'openMap',
    /* `scanPairQr()`: apre il lettore del QR d'abbinamento
       (`QrScanActivity.kt`). Il link letto torna come quello della fotocamera
       di sistema: `window.jennyPeer.onPairLink()`, poi `takePairLink()`. */
    'scanPairQr',
    /* `extensionCall(estensione, metodo, ...argomenti)`: il comando di
       un'estensione nativa (`NativeExtension.kt`). Uno solo e generico, così
       questo elenco non nomina le estensioni che una build non ha. */
    'extensionCall',
  ];

  /* Domande: tornano una Promise col valore che il metodo nativo restituiva.
     Si rifiuta se il nativo ha fallito. */
  const QUERIES = [
    'getLauncherUsage',
    'openFile',
    'shareFile',
    'saveToDownloads',
    'requestExactAlarmPermission',
    'openBatterySettings',
    /* `takePairLink()`: il link `jenny://pair` del QR d'abbinamento fra due
       Jenny, una volta sola (`shared/peer-link.js`); `""` se non c'è. */
    'takePairLink',
  ];

  const info = win.JennyNativeInfo;
  const port = win.JennyNativePort;
  if (!info && !port) return;

  const bridge = {};

  for (const name of READS) {
    if (info && typeof info[name] === 'function') {
      bridge[name] = (...args) => info[name](...args);
    }
  }

  if (port && typeof port.postMessage === 'function') {
    let seq = 0;
    const waiting = new Map();

    port.addEventListener('message', (event) => {
      let reply;
      try { reply = JSON.parse(event.data); } catch { return; }
      const pending = reply && waiting.get(reply.id);
      if (!pending) return;
      waiting.delete(reply.id);
      if (reply.ok) pending.resolve(reply.r);
      else pending.reject(new Error('native command failed'));
    });

    const send = (payload) => port.postMessage(JSON.stringify(payload));

    for (const name of COMMANDS) {
      bridge[name] = (...args) => { send({ m: name, a: args }); };
    }
    for (const name of QUERIES) {
      bridge[name] = (...args) => new Promise((resolve, reject) => {
        const id = ++seq;
        waiting.set(id, { resolve, reject });
        try {
          send({ id, m: name, a: args });
        } catch (e) {
          waiting.delete(id);
          reject(e);
        }
      });
    }
  }

  win.JennyNative = Object.freeze(bridge);
})(window);
