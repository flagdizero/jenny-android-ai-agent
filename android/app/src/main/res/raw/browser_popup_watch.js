// Le finestre che la pagina prova ad aprire, annotate per il modello.
//
// La WebView della sessione non apre finestre dagli script
// (`javaScriptCanOpenWindowsAutomatically = false`, e i click dell'agente non
// sono gesti dell'utente), e non lo dice a nessuno. Su Trainline (01/12/2026)
// la casella «sconto sugli alloggi» fa fare al bottone Cerca un
// `form.submit()` su un modulo con `target="_blank"`: bloccato, la ricerca non
// partiva, e il modello vedeva una pagina rimasta uguale senza sapere perché.
//
// Kotlin la registra con WebViewCompat.addDocumentStartJavaScript, prima degli
// script della pagina. Non apre niente: annota in `window.__jennyPopups`
// l'indirizzo di ogni finestra nuova chiesta dal frame principale — con
// `window.open` (solo se torna `null`, cioè se non si è aperta), con l'invio di
// un modulo o con un link che puntano a un'altra finestra — e lo snapshot di
// `browser_agent.js` lo ritira. L'elenco vive nel documento: se la WebView
// invece apre l'indirizzo al posto della pagina, il documento cambia e
// l'annotazione se ne va con lui.
//
// Solo nel frame principale: le finestre tentate da un iframe sono quasi
// sempre pubblicità. L'elenco sta nella pagina, e la pagina può scriverci: è
// contenuto non fidato come il resto dello snapshot, e lo snapshot lo presenta
// come tale.
(function () {
  'use strict';
  if (window.top !== window || window.__jennyPopups) return;

  var seen = [];
  Object.defineProperty(window, '__jennyPopups', { value: seen });

  function note(url) {
    var href = '';
    if (url != null && String(url) !== '') {
      try {
        href = new URL(String(url), location.href).href;
      } catch (e) {
        href = String(url);
      }
    }
    href = href.slice(0, 300);
    if (seen.length < 5 && seen.indexOf(href) < 0) seen.push(href);
  }

  // Un nome di finestra che non è un frame della pagina apre una finestra nuova.
  function elsewhere(target) {
    var t = String(target || '').trim().toLowerCase();
    if (t === '_blank') return true;
    if (!t || t.charAt(0) === '_') return false;
    var frames = document.getElementsByTagName('iframe');
    for (var i = 0; i < frames.length; i++) {
      if (String(frames[i].getAttribute('name') || '').toLowerCase() === t) return false;
    }
    return true;
  }

  // Dal modulo gli attributi, non le proprietà: un campo chiamato «target» o
  // «action» le copre (form.target diventa quel campo).
  function formTarget(form, submitter) {
    var t = submitter && submitter.getAttribute && submitter.getAttribute('formtarget');
    return t != null ? t : form.getAttribute('target');
  }

  function formAction(form, submitter) {
    var a = submitter && submitter.getAttribute && submitter.getAttribute('formaction');
    if (a == null) a = form.getAttribute('action');
    return a == null || a === '' ? location.href : a;
  }

  var open = window.open;
  if (typeof open === 'function') {
    window.open = function (url) {
      var w = open.apply(this, arguments);
      if (!w) note(url);
      return w;
    };
  }

  // `form.submit()` non manda l'evento `submit`: lo si vede solo qui.
  var proto = window.HTMLFormElement && window.HTMLFormElement.prototype;
  var submit = proto && proto.submit;
  if (typeof submit === 'function') {
    proto.submit = function () {
      if (elsewhere(formTarget(this))) note(formAction(this));
      return submit.apply(this, arguments);
    };
  }

  // Invio con l'evento (requestSubmit, Invio, click sul bottone) e link: sulla
  // finestra e in risalita, cioè dopo i gestori della pagina, per sapere se
  // l'hanno fermato.
  window.addEventListener('submit', function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form || !form.getAttribute) return;
    if (elsewhere(formTarget(form, e.submitter))) note(formAction(form, e.submitter));
  });

  window.addEventListener('click', function (e) {
    if (e.defaultPrevented || !e.target || !e.target.closest) return;
    var a = e.target.closest('a[href], area[href]');
    if (a && elsewhere(a.getAttribute('target'))) note(a.href);
  });
})();
