"""Ingresso del testo dell'utente dalle superfici native di Android.

Tre superfici, oggi: la **tendina** delle notifiche — la risposta rapida
(``RemoteInput``) che si scrive senza aprire l'app, rovescio di
``jenny/runtime/notifier.py`` —, la **mascotte flottante**, la finestra che sta
sopra le altre app e apre un campo al tocco, e l'**orologio**, che manda la
domanda detta al polso via Data Layer. Tutte scrivono testo dell'utente da fuori
dalla WebUI, e tutte entrano da qui.

**Il testo non prende una strada nuova.** Diventa un ``InboundMessage`` su un
canale utente come gli altri, e da lì in poi tutto il resto esiste già: la
risoluzione della session key manda ogni canale sulla conversazione unica
(:func:`jenny.session.keys.session_key_for_channel`), il coordinatore della
vista WebUI fa l'eco del messaggio in chat, e il dispatcher proietta la risposta
sul transcript. Quello che si scrive dalla tendina e la risposta che ne segue
finiscono quindi nella stessa conversazione di tutto il resto, e la memoria di
Dream copre anche quei turni.

**L'eccezione è la nota rapida dal polso** (``SOURCE_WEAR_NOTE``): non è una
domanda, e non diventa un turno. La scrive il codice nell'app Note
(``jenny/runtime/wear_note.py``), e solo se quel giro manca o cade la frase
entra come una domanda dal polso.

**Come entra Kotlin.** Con la stessa grammatica di ``power.on_wake_tick``: da un
thread di lavoro JNI (mai dal main — l'attraversamento Chaquopy può restare
bloccato quanto il GIL resta preso da un turno in corso) chiama
``on_native_text(text, source)``. Da lì l'unica cosa lecita è
``loop.call_soon_threadsafe``: la pubblicazione è una coroutine e deve girare
sul loop del gateway, non sul thread chiamante. Toccare la coda direttamente da
quel thread sembrerebbe funzionare e perderebbe messaggi, perché non passerebbe
dal selector su cui il loop è bloccato.

**Una superficie, un canale.** La mappa ``_CHANNEL_BY_SOURCE`` è l'unico punto
in cui una sorgente nativa diventa un nome di canale, ed è chiusa: una sorgente
che non è là dentro viene rifiutata invece di fabbricare un canale che il
dispatcher non conosce. Il motivo è lo stesso per cui
``session_key_for_channel`` tiene un elenco chiuso di forme riconosciute — qui
il chiamante è codice nostro, ma la regola che vale è che un nome di canale non
si accetta da fuori.

**Non solo testo: i pulsanti dell'altra Jenny.** «Consenti»/«No» su una
conferma e «Annulla» su una richiesta conclusa (le notifiche di
``notifier.post_peer_confirm``/``post_peer_done``) entrano da
:func:`on_native_peer_action`, con la stessa grammatica — thread JNI, mai
solleva, solo ``call_soon_threadsafe`` — ma non diventano un messaggio: vanno
al gestore registrato con :func:`set_peer_action_handler`.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from loguru import logger

from jenny.bus.events import (
    FLOATING_CHANNEL,
    NOTIFICATION_CHANNEL,
    WEAR_CHANNEL,
    WEBUI_TURN_METADATA_KEY,
    InboundMessage,
)
from jenny.runtime.screen import SCREEN_META_KEY, parse_summary

if TYPE_CHECKING:
    from jenny.bus.queue import MessageBus

# Chiave dei metadata che dice da quale superficie è arrivato il testo. Il canale
# lo identifica già; la chiave esiste perché il canale dice *dove torna la
# risposta* e questa dice *da dove è entrata la domanda* — due domande diverse
# che finora hanno sempre la stessa risposta, ma non per forza.
NATIVE_SOURCE_KEY = "_native_source"

# Chiave dei metadata che porta il **filo** su cui è nata la domanda: il tag
# della notifica a cui l'utente ha risposto. Torna a valle in
# ``NotificationChannel.send``, che ci riporta sopra la risposta — così il
# discorso resta nella scheda in cui è cominciato invece di aprirne una seconda.
# Viaggia gratis: ``_assemble_outbound`` copia i metadata dell'inbound
# sull'outbound (``meta = dict(msg.metadata or {})``).
NATIVE_THREAD_KEY = "_native_thread"

# La sorgente "risposta dalla tendina". Stringa condivisa con Kotlin
# (``ReplyReceiver`` → ``GatewayService.deliverNativeText``): è un valore di
# protocollo, non un'etichetta.
SOURCE_NOTIFICATION = "notification"

# La sorgente "mascotte flottante": la finestra overlay sopra le altre app.
# Stringa condivisa con Kotlin (``FloatingOverlayController`` →
# ``GatewayService.deliverNativeText``), anche questa di protocollo.
SOURCE_FLOATING = "floating"

# La sorgente "orologio": una domanda detta al polso, arrivata via Data Layer
# (``WearListener`` nel flavor ``play`` → ``GatewayService``). Il *thread* qui
# non è il tag di una notifica ma l'indirizzo della risposta — il nodo
# dell'orologio e l'id della domanda, nella forma ``<nodo>/<id>`` — e Python
# non lo interpreta: lo riporta indietro così com'è, e solo Kotlin lo legge.
SOURCE_WEAR = "wear"

# La sorgente "nota rapida dal polso": la voce «Jenny · Nota» dell'orologio
# (``WearProtocol.KIND_NOTE`` → ``WearListener`` → ``GatewayService``). Il
# *thread* è l'indirizzo della risposta, come per ``SOURCE_WEAR``. Non diventa
# un turno: va al gestore registrato con :func:`set_wear_note_handler`
# (``jenny/runtime/wear_note.py``), che la scrive nell'app Note.
SOURCE_WEAR_NOTE = "wear_note"

# Sorgente → canale di consegna della risposta. Elenco chiuso: v. il docstring.
#
# Le due sorgenti sono due superfici native diverse e vogliono due canali
# diversi **perché la risposta torna in due posti diversi**: la tendina la posta
# come alert, il fumetto la disegna nella propria finestra. Mandarle sullo
# stesso canale farebbe rispondere alla finestra sbagliata — chi ha scritto
# dall'overlay vedrebbe la risposta squillare in notifica, e viceversa.
_CHANNEL_BY_SOURCE: dict[str, str] = {
    SOURCE_NOTIFICATION: NOTIFICATION_CHANNEL,
    SOURCE_FLOATING: FLOATING_CHANNEL,
    SOURCE_WEAR: WEAR_CHANNEL,
    # Il canale serve solo al ripiego: se il gestore della nota manca o cade, la
    # frase entra come una domanda dal polso, e la risposta torna all'orologio.
    SOURCE_WEAR_NOTE: WEAR_CHANNEL,
}

# ``chat_id`` dei messaggi che entrano da qui. La session key non lo guarda
# (tutto converge su ``unified:default``), quindi serve solo a leggersi nei log
# e a distinguere le impronte anti-duplicato del dispatcher.
#
# È lo stesso per tutte le superfici native, e va bene così: le impronte del
# dispatcher si distinguono già per canale, e un ``chat_id`` per superficie
# aprirebbe una seconda coordinata senza che nessuno la guardi.
NATIVE_CHAT_ID = "shade"

# Tetto duro sul testo accettato. Vale per tutte le superfici native, e la
# ragione è la stessa in tutte: è una domanda scritta col pollice in una casella
# di una riga, non un'interfaccia per saghe. Oltre il tetto è quasi sempre un
# incolla accidentale, e rifiutarlo è più onesto che troncarlo e rispondere a
# metà domanda.
MAX_TEXT_CHARS = 2000

# Loop e bus del gateway corrente. Globali di modulo e non stato di un oggetto,
# per lo stesso motivo di ``power._WAKE_LOOP``: il chiamante è Kotlin via
# Chaquopy da un thread JNI, con in mano solo il nome del modulo.
_LOOP: asyncio.AbstractEventLoop | None = None
_BUS: Any = None

# I task di pubblicazione vanno tenuti referenziati fino al completamento:
# asyncio tiene solo weakref e il GC può cancellarli a metà. Stessa rete di
# ``notifier._TASKS``.
_TASKS: set[asyncio.Task[Any]] = set()

# I tre pulsanti delle notifiche dell'altra Jenny (``notifier.post_peer_confirm``
# e ``post_peer_done``). Valori di protocollo condivisi con Kotlin
# (``PeerActionReceiver.ACTION_*``): elenco chiuso, come le sorgenti del testo.
PEER_ACTIONS = frozenset({"allow", "deny", "undo", "always", "stop"})

# L'identificativo che accompagna il tocco: il ``cid`` di una conferma o il
# ``qid`` di una richiesta, 32 cifre esadecimali minuscole (``uuid4().hex``).
_PEER_IDENT = re.compile(r"[0-9a-f]{32}")

# Chi riceve i tocchi: lo registra il lato Python delle richieste dell'altra
# Jenny con :func:`set_peer_action_handler`. Globale di modulo per la stessa
# ragione di ``_LOOP``: Kotlin arriva qui col solo nome del modulo.
_PEER_HANDLER: Callable[[str, str], None] | None = None

# Le domande delle mani di Jenny (``jenny.phone.consent``) usano la stessa
# notifica e la stessa porta: il loro gestore viene interpellato per primo e
# dice se il tocco era suo. ``always`` («Sempre per quest'app») e ``stop``
# («Ferma») sono solo suoi.
_PHONE_HANDLER: Callable[[str, str], bool] | None = None

# Chi tiene le note rapide dal polso: ``(testo, indirizzo)``, sul loop. Lo
# registra il container (``_wire_wear_note``) con :func:`set_wear_note_handler`.
_WEAR_NOTE_HANDLER: Callable[[str, str | None], Awaitable[None]] | None = None


def reset_native_input() -> None:
    """Slega loop e bus a un nuovo start del gateway.

    Simmetrico a ``power.reset_power_state`` e chiamato dallo stesso posto
    (``android_entry.run_gateway``, prima del nuovo event loop): i riferimenti
    del giro precedente puntano a un loop morto, e un ``call_soon_threadsafe``
    su quello solleverebbe — o peggio, accoderebbe per nessuno.
    """
    global _LOOP, _BUS, _PEER_HANDLER, _PHONE_HANDLER, _WEAR_NOTE_HANDLER
    _LOOP = None
    _PHONE_HANDLER = None
    _BUS = None
    # Il gestore dei tocchi sulle notifiche dell'altra Jenny è legato agli
    # oggetti del giro precedente: lo ri-registra chi costruisce il nuovo.
    _PEER_HANDLER = None
    _WEAR_NOTE_HANDLER = None
    # I task rimasti appartengono al loop morto: nessuno li completerà e
    # tenerli referenziati terrebbe in vita quel loop. Si lasciano andare.
    _TASKS.clear()


def bind_native_input(bus: "MessageBus") -> bool:
    """Aggancia il loop corrente al bus e abilita l'ingresso nativo.

    Da chiamare **dal** loop del gateway (``GatewayContainer.run``, come i push
    di power): ``get_running_loop`` è l'unico momento in cui siamo certi di
    essere dentro quel loop — Kotlin entrerà da un thread JNI, dove non esiste.
    Ritorna ``True`` se l'ingresso è davvero aperto. Senza bus non lo è, e lo
    dice invece di lasciare un log che dichiara agganciato ciò che non lo è: in
    produzione il bus esiste sempre a questo punto (lo crea ``_build``), quindi
    un ``False`` qui è un guasto d'avvio da leggere, non un caso previsto.
    """
    global _LOOP, _BUS
    if bus is None:
        logger.warning("Native input NOT bound: no message bus")
        return False
    _LOOP = asyncio.get_running_loop()
    _BUS = bus
    logger.info("Native input bound to the gateway bus")
    return True


def _clean(text: str | None) -> str:
    """Testo normalizzato, o stringa vuota se non c'è niente da consegnare."""
    return (text or "").strip()


def _accept(text: str) -> bool:
    """``True`` se *text* è pubblicabile. Validazione sincrona, senza effetti."""
    return bool(text) and len(text) <= MAX_TEXT_CHARS


def _schedule(
    bus: Any, channel: str, text: str, source: str, thread: str | None,
    screen: dict[str, Any] | None = None,
) -> None:
    """Crea il task di pubblicazione. Gira **sul** loop, non sul thread JNI.

    Il task si crea qui e non nel chiamante per una ragione precisa: costruire
    la coroutine di là e poi non riuscire ad accodarla lascerebbe un oggetto
    coroutine mai awaitato — un ``RuntimeWarning`` a carico di chi non c'entra,
    e nel percorso d'errore, cioè quello che si legge peggio.
    """
    task = asyncio.get_running_loop().create_task(
        _publish(bus, channel, text, source, thread, screen)
    )
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def _publish(
    bus: Any, channel: str, text: str, source: str, thread: str | None,
    screen: dict[str, Any] | None = None,
) -> None:
    """Costruisce l'``InboundMessage`` e lo mette sul bus.

    ``publish_inbound`` fa backpressure da solo (coda limitata): se il gateway è
    sommerso, questo task attende il proprio turno invece di scartare.
    """
    if source == SOURCE_NOTIFICATION and await _to_notebook_app(text, channel, thread):
        logger.info("Native text handed to a notebook app (thread={}, chars={})",
                    thread, len(text))
        return
    if source == SOURCE_WEAR_NOTE:
        if await _to_wear_note(text, thread):
            return
        # Il gestore non c'è più o è caduto: la frase entra come domanda dal
        # polso, perché le parole dell'utente non si perdono.
        source = SOURCE_WEAR
    # Un id di turno, come lo dà Telegram ai suoi messaggi: senza, il turno non
    # legava un registro (``agent.turn_work``) e quel che scriveva — una nota
    # presa dall'orologio — non si poteva annullare. Il finale entra nel filo
    # della casa con questo id, ed è lì che compare «Ho fatto».
    metadata: dict[str, Any] = {
        NATIVE_SOURCE_KEY: source,
        WEBUI_TURN_METADATA_KEY: str(uuid.uuid4()),
    }
    if thread:
        # Solo se c'è: una chiave a ``None`` nei metadata è una chiave che ogni
        # lettore a valle deve imparare a ignorare.
        metadata[NATIVE_THREAD_KEY] = thread
    if screen:
        metadata[SCREEN_META_KEY] = screen
    msg = InboundMessage(
        channel=channel,
        sender_id="user",
        chat_id=NATIVE_CHAT_ID,
        content=text,
        metadata=metadata,
    )
    await bus.publish_inbound(msg)
    logger.info(
        "Native text published (source={}, thread={}, chars={}, screen={})",
        source, thread, len(text), screen.get("package") if screen else None,
    )


async def _to_notebook_app(text: str, channel: str, thread: str | None) -> bool:
    """La risposta a una notifica di un quaderno che un'app conduce: va a quel quaderno.

    Il tag di una notifica consegnata in un quaderno comincia col quaderno
    (``notifier.alert_fields``). Se quel quaderno ha un'app che lo conduce, chi risponde
    sta rispondendo a lei — «fatto il check-in?», «com'è andata oggi?» — e la frase entra
    nella chat del quaderno (``apps.voice.heard``) invece che in quella personale, dove
    Jenny non avrebbe né la domanda né l'app. Senza resta tutto com'era: un quaderno è
    una sessione alla tastiera, e la tendina porta alla conversazione personale.
    """
    if not thread:
        return False
    from jenny.apps import voice
    from jenny.config.paths import get_workspace_path
    from jenny.runtime.notifier import CONVERSATION_TAG_SEPARATOR, alert_conversation
    from jenny.session.keys import project_name

    conversation = alert_conversation(thread.split(CONVERSATION_TAG_SEPARATOR, 1)[0])
    if conversation is None:
        return False
    notebook = project_name(conversation)
    try:
        return bool(await voice.heard(get_workspace_path(), notebook, text, origin=channel,
                                      thread=thread))
    except Exception as exc:  # noqa: BLE001 — le parole dell'utente non si perdono: strada di sempre
        logger.warning("Native text not handed to the notebook {}: {}", conversation, exc)
        return False


async def _to_wear_note(text: str, address: str | None) -> bool:
    """La nota rapida al suo gestore. ``False`` se non è stata tenuta."""
    handler = _WEAR_NOTE_HANDLER
    if handler is None:
        logger.warning("Watch note: no handler any more, it goes in as a question")
        return False
    try:
        await handler(text, address)
    except Exception:  # noqa: BLE001 — si ripiega sulla domanda, v. ``_publish``
        logger.opt(exception=True).error("Watch note handler failed: it goes in as a question")
        return False
    return True


def on_native_text(
    text: str,
    source: str = SOURCE_NOTIFICATION,
    thread: str | None = None,
    screen: str | None = None,
) -> bool:
    """Riceve il testo da una superficie nativa. Chiamata da Kotlin (thread JNI).

    **Mai solleva verso Kotlin** — lo stesso contratto di ``power.on_wake_tick``.
    Ritorna ``False`` quando il testo non può arrivare a destinazione: gateway
    non agganciato (ancora in avvio, loop morto, reset), sorgente sconosciuta,
    testo vuoto o oltre il tetto.

    ``True`` significa soltanto "accettato e in viaggio verso il bus": la
    risposta dell'agente arriverà dopo, sul suo tempo, e torna in superficie dal
    canale che corrisponde alla sorgente — un alert per la tendina
    (``NotificationChannel``), il fumetto per la mascotte (``FloatingChannel``).

    *thread* è il tag della notifica da cui è partita la domanda. Arriva da
    Kotlin e serve solo a tornare indietro: la risposta si posta su quel tag, e
    il discorso resta dove è cominciato. Assente o vuoto vuol dire "non lo so",
    e a valle si ricade sul filo di default. La mascotte non lo usa — la sua
    finestra è una sola e non ha fili da tenere distinti — e lo lascia a
    ``None``.

    *screen* è il riassunto JSON della lettura dello schermo presa al tocco
    sulla mascotte (``ScreenSnapshots.Snapshot.summaryJson``), o ``None``. Vale
    **solo per il fumetto**: da qualunque altra sorgente si ignora, perché lo
    schermo si legge soltanto quando l'utente chiama Jenny dalla mascotte
    (v. ``jenny/runtime/screen.py``). Un riassunto illeggibile si scarta e il
    testo passa lo stesso.

    A differenza di un tick di sveglia, un ``False`` qui **non** è un esito
    innocuo: il tick perso lo recupera il giro successivo del cron, le parole
    dell'utente no. È il chiamante Kotlin a doverci riprovare, e a dirlo se non
    ce la fa.
    """
    loop = _LOOP
    bus = _BUS
    if loop is None or bus is None or loop.is_closed():
        logger.info("Native text dropped: no gateway bound yet (source={})", source)
        return False
    channel = _CHANNEL_BY_SOURCE.get(source)
    if channel is None:
        logger.warning("Native text rejected: unknown source {!r}", source)
        return False
    if source == SOURCE_WEAR_NOTE and _WEAR_NOTE_HANDLER is None:
        # La finestra d'avvio: Kotlin riprova entro il suo budget.
        logger.info("Watch note dropped: no handler registered yet")
        return False
    clean = _clean(text)
    if not _accept(clean):
        logger.warning(
            "Native text rejected (source={}, chars={}, max={})",
            source, len(clean), MAX_TEXT_CHARS,
        )
        return False
    # Kotlin può passare ``None`` o una stringa vuota: entrambe vogliono dire
    # "nessun filo", e normalizzarle qui evita che ogni lettore a valle debba
    # distinguerle.
    thread_tag = thread.strip() if isinstance(thread, str) else None
    summary = parse_summary(screen) if source == SOURCE_FLOATING else None
    try:
        loop.call_soon_threadsafe(
            _schedule, bus, channel, clean, source, thread_tag or None, summary,
        )
    except RuntimeError:
        # Loop chiuso fra il controllo e la chiamata: nessun destinatario.
        logger.opt(exception=True).warning("Native text could not reach the event loop")
        return False
    return True


def set_peer_action_handler(fn: Callable[[str, str], None] | None) -> None:
    """Registra (o toglie, con ``None``) chi riceve i tocchi sulle notifiche
    dell'altra Jenny: «Consenti»/«No» su una conferma, «Annulla» su una
    richiesta conclusa.

    *fn* gira **sul loop del gateway**, mai sul thread JNI, con ``(action,
    ident)`` già validati. Un ``reset_native_input`` lo toglie: a un nuovo start
    del gateway lo ri-registra chi lo costruisce.
    """
    global _PEER_HANDLER
    _PEER_HANDLER = fn


def set_wear_note_handler(fn: Callable[[str, str | None], Awaitable[None]] | None) -> None:
    """Registra (o toglie, con ``None``) chi tiene le note rapide dal polso.

    *fn* è una coroutine ``(testo, indirizzo)`` che gira sul loop del gateway;
    se solleva, la frase entra come domanda dal polso. Un
    ``reset_native_input`` la toglie, e la ri-registra il container.
    """
    global _WEAR_NOTE_HANDLER
    _WEAR_NOTE_HANDLER = fn


def set_phone_action_handler(fn: Callable[[str, str], bool] | None) -> None:
    """Registra (o toglie) chi riceve i tocchi sulle domande delle mani di
    Jenny. *fn* gira sul loop del gateway e torna vero se il tocco era suo;
    altrimenti passa al gestore dell'altra Jenny."""
    global _PHONE_HANDLER
    _PHONE_HANDLER = fn


def _run_peer_action(
    fn: Callable[[str, str], None] | None, action: str, ident: str,
) -> None:
    """Esegue il gestore sul loop. Un suo guasto si logga e finisce qui: un
    callback che solleva dentro ``call_soon_threadsafe`` finirebbe solo
    nell'exception handler del loop, lontano da chi lo deve leggere."""
    try:
        phone = _PHONE_HANDLER
        if phone is not None and phone(action, ident):
            return
        if fn is not None:
            fn(action, ident)
    except Exception:  # noqa: BLE001 — v. docstring
        logger.opt(exception=True).error(
            "Peer action handler failed (action={}, ident={})", action, ident,
        )


def on_native_peer_action(action: str, ident: str) -> bool:
    """Riceve il tocco su un pulsante di una notifica dell'altra Jenny. Chiamata
    da Kotlin (``GatewayService``, thread di lavoro JNI).

    **Mai solleva verso Kotlin**, come ``on_native_text``. *action* è uno di
    ``PEER_ACTIONS`` (``allow``/``deny`` per una conferma, ``undo`` per una
    richiesta conclusa) e *ident* il ``cid`` o il ``qid`` — 32 cifre esadecimali
    minuscole; tutto il resto si scarta.

    ``True`` vuol dire "accettato e in viaggio verso il gestore", che girerà sul
    loop del gateway. ``False`` vuol dire che il tocco non è arrivato: o è
    malformato (e allora riprovare non serve — ``PeerActionReceiver`` controlla
    la stessa forma prima di partire, quindi in pratica non succede), o il
    gateway non è ancora agganciato, o nessuno ha registrato il gestore. Gli
    ultimi due sono la finestra d'avvio a freddo, ed è ciò che il retry di
    ``GatewayService`` esiste per aspettare.
    """
    try:
        if action not in PEER_ACTIONS:
            logger.warning("Peer action rejected: unknown action {!r}", action)
            return False
        if not isinstance(ident, str) or _PEER_IDENT.fullmatch(ident) is None:
            logger.warning("Peer action rejected: malformed ident (action={})", action)
            return False
        loop = _LOOP
        fn = _PEER_HANDLER
        if loop is None or loop.is_closed():
            logger.info("Peer action dropped: no gateway bound yet (action={})", action)
            return False
        if fn is None and _PHONE_HANDLER is None:
            logger.info("Peer action dropped: no handler registered (action={})", action)
            return False
        loop.call_soon_threadsafe(_run_peer_action, fn, action, ident)
    except Exception:  # noqa: BLE001 — loop chiuso fra il controllo e la chiamata, o peggio
        logger.opt(exception=True).warning("Peer action could not reach the event loop")
        return False
    logger.info("Peer action accepted (action={}, ident={})", action, ident)
    return True
