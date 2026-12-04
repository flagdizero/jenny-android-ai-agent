"""Il lavoro non salvato non sparisce senza che l'utente lo sappia.

Tre difetti con la stessa forma — qualcosa che l'utente ha scritto viene buttato
via da un percorso che non sa di doverlo chiedere — e tre cinture diverse:

* **Editor del workspace.** Lo smontava chiunque: ``handleBack``, il ramo
  ``ws-back`` dell'header, i crumb del breadcrumb (visibili anche mentre si
  modifica un file) e il listener ``advancedmodechange`` del costruttore, che
  chiamava ``navigateTo`` — la quale forza ``viewMode = 'explorer'``
  incondizionatamente. **Il quarto non esiste piu'**: la modalita' sviluppatore
  se n'e' andata il 21/09/2026 e con lei quel listener, quindi le strade
  rimaste sono tre. La regola non cambia — chi smonta l'editor guarda il
  buffer — cambia solo da quanti posti la si puo' violare.
  Nessuna delle strade guardava se il buffer era sporco: il
  segnale esisteva solo come classe CSS ``dirty`` sul pulsante Salva, e ``grep
  dirty`` sul file non trovava altro. Il testo modificato restava in un viewer
  nascosto irraggiungibile, e riaprire il file rifaceva la fetch
  sovrascrivendolo.

* **Dialog della passphrase** (``shared/backup-flow.js``). Risolveva la propria
  Promise solo su ``cancel`` o sul bottone: qualunque altra chiusura la lasciava
  appesa per sempre, e con lei ``_busy`` a true — export, import e restore
  morivano in silenzio **per tutta la vita della pagina**.

* **Salvataggio di un provider** (``mobile-settings.js``). ``_saveProvider`` non
  attendeva e non marcava il dialog: un Indietro durante la richiesta
  dispatchava un ``cancel`` che nessuno preveniva, il listener ``close`` faceva
  ``remove()``, e la chiave API appena digitata se ne andava col DOM lasciando
  solo un toast.

Asserzioni sul sorgente, come il resto di ``tests/webui/``: la WebUI non ha un
runner JS con DOM.
"""

from __future__ import annotations

from support.js_harness import ASSETS

BACKUP_JS = ASSETS / "shared" / "backup-flow.js"
DIALOG_JS = ASSETS / "shared" / "dialog.js"


# ── 1b. Dialog della passphrase ─────────────────────────────────────────────


def test_the_passphrase_dialog_always_settles_its_promise() -> None:
    """Una Promise appesa qui non è un dialog che resta aperto: è ``_busy`` che
    non torna mai false, cioè backup, import e restore morti in silenzio fino al
    reload. La cintura è la stessa di
    ``confirmDialog``/``detailDialog``/``promptDialog``: risolvere sull'evento
    ``close``, che copre ogni via d'uscita, non solo ``cancel``."""
    source = BACKUP_JS.read_text(encoding="utf-8")
    prompt = source[source.index("export function promptPassphrase"):source.index("export function showRestartDialog")]
    assert "return formDialog({" in prompt, "la passphrase non passa piu' da formDialog"

    form = DIALOG_JS.read_text(encoding="utf-8")
    form = form[form.index("export function formDialog"):form.index("export function dismissTopDialog")]
    assert "dialog.addEventListener('close', () => done(null));" in form
    assert "if (settled) return;" in form, (
        "senza il guard la doppia risoluzione richiuderebbe/rimuoverebbe un dialog già smontato"
    )
    assert "_busy = false" in source, "sparita la mutua esclusione: questa cintura andrebbe ripensata"
