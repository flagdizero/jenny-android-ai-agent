"""La bottega: app, skill e flussi in un pacchetto che si installa con un tocco.

Un **pacchetto** (:mod:`.package`) è un file ``.jenny`` (uno zip) con dentro
``package.json`` (chi è), ``listing/`` (cosa mostra la vetrina), ``payload/``
(cosa si installa) e ``bench/`` (gli utenti finti con cui l'autore l'ha
provato, che non si installa). I file del payload stanno in una lista chiusa
per tipo: un file in più fa rifiutare il pacchetto.

L'**installatore** (:mod:`.installer`) lo mette nella cartella del suo tipo
(``apps/``, ``skills/``, ``flows/``), sotto un nome che non tocca niente di
tuo, e lo annota nel **registro** (:mod:`.ledger`, una tabella di
``state.sqlite``) con l'hash del contenuto: da lì vengono «Già tue», «cambiata
da te» e «Aggiorna». Togliere sposta nel cestino, mai cancella.

Installare è un gesto dell'utente: lo fanno le RPC ``store.*``
(``webui/store_commands.py``), che nessun tool raggiunge. Jenny può proporre un
pezzo, non installarlo.
"""
