"""Una cartella che non si apre si **vede**, e la riga dice perché.

`/api/projects` divide le wiki in due: `projects`, che si possono aprire come
conversazione, e `unopenable`, quelle il cui nome non può essere una chiave di
sessione. Quella divisione esiste per una ragione precisa — su un telefono non
c'è un file manager con cui rinominare una cartella, la sola strada è chiederlo
all'agente dalla chat personale, e per chiederlo l'utente deve sapere che quella
cartella esiste. Sparire dall'elenco è indistinguibile dall'essere stata
cancellata.

Il selettore delle conversazioni **ignorava** l'array. Quindi metà del lavoro era atterrata sul
server e dal lato dell'utente quella cartella era semplicemente assente, cioè
esattamente lo stato che quella decisione aveva giudicato il peggiore dei due.

Qui si verifica l'altra metà, e la forma della riga conta quanto la sua
presenza: **non è tappabile**. Una riga che si tocca e poi rifiuta è peggio di
una riga grigia che dice perché — il tocco è una promessa, e questa riga non ha
niente da mantenere. La spiegazione è una per motivo e non una per riga, e la
regola dei nomi **non viene riscritta**: è la stessa stringa che il dialogo di
creazione mostra già (`scope.invalidName`), interpolata dentro la nota. Di copie
a mano di quella regola ce n'erano già tre; una quarta, in prosa, si
desincronizzerebbe senza che nessun test la veda.

**Come sono fatti questi test.** I membri si estraggono dal sorgente e si
eseguono in **node**, come in ``test_scope_chip_load_failure_client.py``: niente
è riscritto a mano, nemmeno la mappa dei motivi né la ``t()`` di ``i18n.js`` —
così la nota che si legge nell'asserzione è la frase italiana vera, con la regola
vera dentro. I pochi test che invece guardano soltanto il testo del sorgente (una
regola CSS, la presenza di una chiave) lo dicono nel loro docstring con «Grep,
non comportamento», che è la convenzione di questa cartella.
"""

from __future__ import annotations

from support.js_harness import (
    ASSETS,
    locale,
    requires_node,
)

CSS = ASSETS / "mobile-style.css"


pytestmark = requires_node


# ── 7. Le stringhe e la regola ──────────────────────────────────────────────


def test_the_new_strings_exist_in_both_locales() -> None:
    """Grep, non comportamento: nessuna delle due lingue resta con la chiave."""
    for lang in ("it", "en"):
        scope = locale(lang)["scope"]
        for key in ("unopenableSection", "unopenableInvalidName", "unopenableOther"):
            assert key in scope, f"chiave scope.{key} mancante in {lang}.json"
            assert scope[key].strip()
        assert "{rule}" in scope["unopenableInvalidName"], (
            f"{lang}: la nota non ha il posto in cui va la regola dei nomi"
        )
        assert "{rule}" not in scope["unopenableOther"], (
            f"{lang}: un motivo sconosciuto si prende la regola dei nomi"
        )
