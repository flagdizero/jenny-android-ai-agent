package com.flagdizero.jenny

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.PorterDuff
import android.graphics.PorterDuffColorFilter
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.LayerDrawable
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.text.Editable
import android.text.TextWatcher
import android.text.util.Linkify
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.VelocityTracker
import android.view.View
import android.view.ViewTreeObserver
import android.view.WindowInsets
import android.window.OnBackInvokedCallback
import android.window.OnBackInvokedDispatcher
import android.view.WindowManager
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.view.animation.OvershootInterpolator
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import io.noties.markwon.AbstractMarkwonPlugin
import io.noties.markwon.Markwon
import io.noties.markwon.MarkwonConfiguration
import io.noties.markwon.SoftBreakAddsNewLinePlugin
import io.noties.markwon.core.MarkwonTheme
import io.noties.markwon.ext.strikethrough.StrikethroughPlugin
import io.noties.markwon.ext.tables.TablePlugin
import io.noties.markwon.ext.tables.TableTheme
import io.noties.markwon.ext.tasklist.TaskListPlugin
import io.noties.markwon.html.HtmlPlugin
import io.noties.markwon.linkify.LinkifyPlugin
import org.json.JSONObject
import java.io.File
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max

/**
 * La mascotte flottante: Jenny sopra le altre app, un tap e le parli.
 *
 * ## Tre finestre, una sola che cambia taglia
 *
 * Il nodo di qualunque overlay è che **una finestra prende tutti i tocchi dentro
 * i suoi limiti**: a schermo intero renderebbe il telefono inutilizzabile,
 * piccola non basta a contenere un campo di testo e una conversazione. Qui le
 * finestre sono tre, montate in quest'ordine (quindi una sopra l'altra):
 *
 * * **il palco** — schermo intero, a `(0,0)`, per sempre ([stageParams]).
 *   Cambia solo *cosa accetta*: da fermo `NOT_TOUCHABLE` ([STAGE_ASLEEP]), in
 *   volo toccabile ([STAGE_TOUCHABLE]), in chat anche focusable
 *   ([STAGE_CHAT]). Porta lo scrim, la colonna della chat e l'arte del volo;
 * * **lei** — grande quanto lo sprite, e si ridimensiona solo quando cambia la
 *   taglia ([applyMascotSize]): dove sta a schermo è la sua `x/y`
 *   ([buildMascotWindow]). Da parcheggiata **non si tocca**: un tocco su di
 *   lei va all'app sotto ([herParams]);
 * * **la maniglia** — trasparente, sopra di lei: è lei a prendere i tocchi
 *   ([buildGrip]). Da parcheggiata è una striscia al bordo alta quanto lei, in
 *   chat è il suo quadrato ([gripRect]); al `DOWN` diventa l'arena a schermo
 *   intero, così il dito non ne esce durante il gesto, e alla fine del gesto
 *   torna com'era ([openArena], [restGrip]).
 *
 * Parcheggiata, con la tastiera di un'altra app alzata, sta in piedi sul
 * bordo della tastiera invece che sopra i tasti: lo dice una quarta finestra,
 * invisibile, che riceve gli insets della tastiera ([ImeSensor],
 * [onKeyboardTop]).
 *
 * Le posizioni si contano in px schermo (per le due finestre piccole, con la
 * correzione della status bar scritta in [parkTop]). Nessun passaggio fra
 * stati ridimensiona una finestra che si vede: cresce e cala solo la maniglia,
 * che non disegna niente.
 *
 * ## Chi possiede cosa
 *
 * Qui dentro c'è **solo la finestra**. Il testo che l'utente scrive esce da
 * `GatewayService.deliverFloatingText` ed entra nella conversazione come
 * qualunque altro canale; la risposta rientra da `FloatingBridge.showReply`,
 * chiamato da Python — e ci rientra **solo se la finestra è aperta**: questa
 * non si riapre da sola. Questo file non sa cosa sia una sessione, non parla con
 * l'agente e non contiene una sola stringa mostrata all'utente — stanno tutte
 * in `res/values`.
 *
 * ## Gli sprite
 *
 * Si leggono dalla copia della WebUI estratta in `workspace/ui/assets/`, non da
 * `res/drawable`. Copiarli nelle risorse avrebbe voluto dire tenerne due
 * versioni allineate a mano: quella cartella la riscrive l'estrazione a ogni
 * aggiornamento dell'APK, quindi la mascotte flottante e quella in chat non
 * possono divergere. Se un file manca, la faccia semplicemente non si disegna:
 * una mascotte senza espressione è brutta, una che non parte è rotta.
 */
object FloatingOverlayController {

    private const val TAG = "FloatingOverlay"

    /**
     * Lato dello sprite finché la SPA non ha detto la sua, in dp.
     *
     * È la `sm` della WebUI — 120 px CSS — perché su questa WebView un px CSS
     * vale un dp, e questa è la taglia con cui la mascotte in chat nasce. Non
     * è un valore scelto qui: è il default di `MASCOT_SIZES` in
     * `shared/mascot.js`, e serve solo al primo avvio, prima che
     * `setMascotSize` porti la misura vera.
     */
    private const val MASCOT_FALLBACK_DP = 120

    /** Tetti di sicurezza sulla taglia spinta dalla SPA, in px. */
    private const val MASCOT_MIN_PX = 48
    private const val MASCOT_MAX_PX = 600

    /**
     * L'ancoraggio orizzontale a riposo, in frazione del lato dello sprite.
     *
     * Copiato da `mobile-style.css` (`.jenny-duo`), dove la mascotte in chat
     * vive con lo stesso numero: a riposo poco meno di metà quadrato resta
     * fuori schermo. È una frazione e non pixel per la stessa ragione scritta
     * là: la stessa camminata deve finire esattamente sul bordo a ogni taglia.
     * L'altro ancoraggio, a chat aperta, è il cap della pillola ([parkX]).
     */
    private const val DOCKED_OUT_RATIO = 0.469f

    /** Quanto dura lo scivolamento fra i due ancoraggi. `.jenny-duo` usa
     *  0,3 s con questa curva, ed è la stessa transizione. */
    private const val ANCHOR_SLIDE_MS = 300L

    /** Quanto è larga la pillola, in frazione dello schermo. Su 574 dp fa 356. */
    private const val PILL_WIDTH_RATIO = 0.62f

    /**
     * Il lato della pallina d'invio, dentro la pillola.
     *
     * Più piccola del cap della pillola di proposito: a 38 in 46 erano due
     * cerchi a 4 dp l'uno dall'altro, quasi concentrici, e si leggeva come il
     * pomello di un interruttore, non come un tasto.
     */
    private const val SEND_DP = 30

    /** L'aria fra la pallina e il bordo della pillola. */
    private const val BAR_PAD_DP = 7

    /**
     * La pillola del composer, in dp: [SEND_DP] più [BAR_PAD_DP] sopra e sotto.
     *
     * Non è più una fascia a tutto schermo ma una pillola **corta e
     * centrata**, larga [PILL_WIDTH_RATIO] dello schermo — la proporzione
     * della barra di Claude o di Spotlight sul loro schermo — e lei la usa
     * come pavimento: sta in piedi sul cap del suo lato (v. [parkX] e
     * [parkTop]). A una riga: 30 + 7 + 7 = 44.
     */
    private const val PILL_DP = SEND_DP + 2 * BAR_PAD_DP

    /** Metà di [PILL_DP]: a una riga la pillola è esatta, e in multiriga gli
     *  angoli restano a 22 (rettangolo arrotondato, come `.compose-pill`). */
    private const val BAR_RADIUS_DP = 22

    /** Il padding del testo dal cap sinistro. */
    private const val BAR_TEXT_PAD_DP = 16

    /**
     * Dove stanno i suoi piedi e il suo asse nello sprite, in frazioni del lato.
     *
     * Misurati sui pixel opachi di `jenny-body-front-idle` (768 px): i piedi
     * finiscono alla riga 668 e il corpo occupa le colonne 229–572, quindi il
     * suo asse sta a 0,52 del quadrato — non a metà — con l'arte che guarda a
     * sinistra, cioè com'è sul bordo destro, l'unico. Servono
     * a metterla **in piedi sul cap** della pillola invece che al centro del
     * suo quadrato trasparente.
     *
     * [HEAD_RATIO] è l'altra estremità: serve a sapere quanto è alta la sua
     * parte *visibile*, che è lo spazio da lasciarle fra la pillola e la
     * conversazione — v. [standHeight]. Fra i due c'è il 72% del quadrato, il
     * resto è margine trasparente.
     *
     * **0,15 e non 0,33.** Il primo giro leggeva la cima dal *ciuffo*, a
     * occhio su uno screenshot, e si perdeva l'antenna dei capelli — che è
     * sottile e antialiasata, ma c'è. Misurato sul canale alfa dei tre
     * accoppiamenti corpo×faccia che questa finestra usa (riga 114 di 768 in
     * tutti e tre), l'antenna finiva sotto la bolla più bassa: 22 dp di
     * sovrapposizione che sul telefono si vedono.
     */
    private const val FEET_RATIO = 0.87f
    private const val HEAD_RATIO = 0.15f
    private const val AXIS_RATIO = 0.52f

    /** L'aria fra i suoi piedi e il bordo alto della pillola. */
    private const val FEET_GAP_DP = 2

    /** I due padding verticali della banda attorno alla pillola. Sopra poco,
     *  perché sopra c'è lei; sotto i 12 di sempre, più la tastiera quando c'è. */
    private const val COMPOSER_PAD_TOP_DP = 4
    private const val COMPOSER_PAD_BOTTOM_DP = 12

    /**
     * L'ombra sotto la pillola.
     *
     * È quel che la stacca dal wallpaper: fondo e bordo vengono dallo stesso
     * tema e sono due colori vicini su un terzo, e senza un'ombra la forma
     * sembra incollata sopra l'app di sotto. Il row lascia spazio attorno
     * (`clipToPadding = false`) perché l'ombra ha dove cadere.
     */
    private const val PILL_ELEVATION_DP = 8

    /**
     * Quanti scambi resta a schermo la conversazione.
     *
     * Quattro, poi i più vecchi cadono. Non c'è un «carica altro» e non è una
     * mancanza: oltre questi non esiste niente da caricare qui dentro. La
     * conversazione intera è quella dell'app, e il chip in cima alla lista è
     * il modo di arrivarci.
     */
    private const val HISTORY_MAX_TURNS = 4

    /**
     * Quanto respiro lasciare fra la cima della lista e il bordo alto dello
     * schermo. **È l'unico limite che ha**: per il resto la conversazione
     * prende tutto lo spazio che resta sopra di lei.
     *
     * C'era un tetto fisso da 300 dp, e teneva la lista a metà schermo con
     * mezzo telefono vuoto sopra. La conversazione è la cosa che si legge:
     * sale fin quasi in cima, e sotto resta solo lei e la pillola.
     */
    private const val LIST_TOP_MARGIN_DP = 24

    /**
     * Il margine laterale della lista, molto più stretto di quello della
     * pillola.
     *
     * Le bolle stavano larghe quanto la pillola — 62% dello schermo — e a una
     * conversazione servono i bordi: con questo una bolla corta arriva a
     * [LIST_EDGE_DP] più il padding della lista dal bordo dello schermo. La
     * pillola invece resta al 62%, che è la sua proporzione giusta.
     */
    private const val LIST_EDGE_DP = 10

    /** Il padding della lista: lo spazio in cui cadono le ombre delle bolle. */
    private const val LIST_PAD_DP = 6

    /** La sfumatura del bordo alto della lista: dice «c'è dell'altro sopra»
     *  senza disegnare niente, ed è quella di Android (`fadingEdge`). */
    private const val LIST_FADE_DP = 36

    /** L'aria fra i suoi piedi e la lista, sopra la sua testa. */
    private const val STAND_GAP_DP = 8

    /**
     * Quanto sta il chip sopra la pillola **a conversazione vuota**.
     *
     * Lì non c'è niente da cui stare lontani e lei è di lato, sul cap: il chip
     * è largo ~150 dp al centro e la sua parte visibile comincia una
     * quarantina di dp più in là, quindi può scendere fin qui senza toccarla.
     */
    private const val CHIP_GAP_DP = 10

    /** Il testo delle bolle: corpo e interlinea di `.home-block` nella chat
     *  dell'app (14,5 px, 1,45; la tua 1,4). */
    private const val BUBBLE_TEXT_SP = 14.5f
    private const val BUBBLE_LINE_EM = 1.45f
    private const val BUBBLE_MINE_LINE_EM = 1.4f

    /** Larghezza massima di una bolla, in frazione della lista: anche la più
     *  lunga lascia vedere da che parte sta chi l'ha scritta. */
    private const val BUBBLE_MAX_RATIO = 0.78f

    private const val BUBBLE_GAP_DP = 8

    /** Più leggera di [PILL_ELEVATION_DP]: la pillola resta il piano davanti. */
    private const val BUBBLE_ELEVATION_DP = 4

    /**
     * Gli schemi che un link di una bolla può aprire.
     *
     * Il testo delle bolle lo scrive il modello, e il modello legge pagine web
     * (`android_web`): una pagina può indurlo a scrivere
     * `[guarda qui](unapp://qualcosa)`, e un `ACTION_VIEW` senza filtro lo
     * consegnerebbe a qualunque app dichiari quello schema, con i parametri
     * scelti dalla pagina. La WebUI quel link non lo mostra nemmeno —
     * DOMPurify scarta gli schemi che non conosce — e le due viste dello
     * stesso testo non possono avere due soglie diverse.
     *
     * `mailto` c'è perché [LinkifyPlugin] con `EMAIL_ADDRESSES` produce
     * proprio quello: toglierlo romperebbe gli indirizzi email.
     */
    private val LINK_SCHEMES = setOf("http", "https", "mailto")

    /** Il lato nominale delle due icone disegnate (freccia d'invio e chip). */
    private const val SEND_ICON_DP = 14
    private const val CHIP_ICON_DP = 13

    /** Quanto dura la fioritura del tasto. È la `sendEnable` di
     *  `mobile-style.css`, che fa la stessa cosa nel composer della chat. */
    private const val SEND_BLOOM_MS = 400L

    /** Quanto sono opache le superfici di questa finestra. Galleggiano sopra
     *  l'app di qualcun altro: un filo di velo dice che non sono sue. */
    private const val SURFACE_ALPHA = 0xF0

    /** Ripiego per l'altezza della barra di navigazione, se il sistema non la
     *  dice: una finestra `FLAG_NOT_FOCUSABLE` può non ricevere insets. */
    private const val NAV_FALLBACK_DP = 24

    /** Ripiego per l'altezza della status bar, se il sistema non la dice. */
    private const val STATUS_FALLBACK_DP = 24

    /** Oltre questo spostamento il gesto è un trascinamento e non un tap. */
    private const val DRAG_SLOP_DP = 8

    /**
     * La striscia al bordo che, da parcheggiata, è **l'unica cosa che prende i
     * tocchi** ([FloatingEdge.strip]).
     *
     * Fino al 12/12/2026 li prendeva tutto il suo quadrato, aria trasparente
     * compresa, e da ferma sta in basso a destra: proprio dove le app tengono
     * «invia», e con la tastiera aperta sopra cancella e invio. Detto
     * dall'utente quel giorno: copriva i tasti. Ora un tocco su di lei passa
     * all'app sotto, e lei si chiama da qui, con uno swipe verso l'interno.
     *
     * **4 dp, e il tap non apre.** Prima 16 e poi 12 dp: tutte e due finivano
     * sopra qualcosa — i bottoni che le app tengono a 16 dp dal bordo (invio
     * di Messaggi arriva a 1058 px su 1080 di `jenny_s22`) e la parte destra
     * di lei, faccia e capelli. Un tocco lì apriva Jenny invece di arrivare
     * all'app, e l'utente lo leggeva come «il click a volte passa e a volte
     * no». Deciso con l'utente il 12/12/2026: lei non prende mai un tocco, e
     * resta un filo all'estremo bordo da cui parte lo swipe, come il gesto
     * Indietro di Android.
     */
    private const val EDGE_STRIP_DP = 4

    /** Quanto deve uscire con lo swipe perché la chat si apra al rilascio. */
    private const val PULL_OPEN_DP = 40

    /** ...o quanto veloce deve andare il dito verso l'interno, in dp/s. */
    private const val PULL_FLING_DPS = 600

    /**
     * L'opacità di lei parcheggiata.
     *
     * È il prezzo dei tocchi che le passano attraverso: Android consegna
     * all'app sotto un tocco che attraversa un overlay di un'altra app solo se
     * quell'overlay non è più opaco di 0,8 (la protezione contro il
     * tapjacking), e a una finestra `FLAG_NOT_TOUCHABLE` lo impone comunque.
     * In chat torna piena: lì i tocchi su di lei sono suoi.
     */
    private const val PARKED_ALPHA = 0.8f

    /** Quanto si aspetta la risposta prima di dire che non arriva. Era uguale
     *  al `REPLY_TIMEOUT_MS` della minichat della WebUI (tolta il 05/10/2026,
     *  ora la WebUI apre la chat vera): stesso agente, stessi tempi. */
    private const val REPLY_TIMEOUT_MS = 90_000L

    /** Ripiego se Python non ha ancora spinto la config. */
    private const val DEFAULT_REPLY_HOLD_S = 20

    /** Il palco che dorme: si vede, non si tocca, non prende il fuoco. */
    private const val STAGE_ASLEEP = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
        WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
        WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS

    /** ...e in volo: prende i tocchi ma non il fuoco. Toccabile per non essere
     *  tappato a 0,8 di opacità (v. `buildViews`); i tocchi li prende comunque
     *  la maniglia, che in volo gli sta sopra a schermo intero. Il «solo
     *  fumetto» per cui era nato non esiste più. */
    private const val STAGE_TOUCHABLE = WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
        WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS

    /** ...e in chat: tocchi e fuoco, per il campo di testo. */
    private const val STAGE_CHAT = WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS

    /**
     * Quanto è sfocata l'app sotto la chat, in dp.
     *
     * Sopra una pagina fitta la conversazione non si leggeva: le bolle sono
     * quasi opache, ma tutto intorno — il chip, lo spazio fra una bolla e
     * l'altra — era testo di qualcun altro (detto dall'utente il 25/10/2026).
     * Abbastanza da spegnere le lettere, non abbastanza da far sparire la
     * pagina: si capisce ancora dov'eri.
     */
    private const val CHAT_BLUR_DP = 24

    private const val PREFS = "jenny_floating"

    // Fra le preferenze non c'e' il bordo: e' sempre il destro (24/09/2026).
    //
    // **E nemmeno l'altezza.** E' la riga sopra la barra di input, in ogni
    // stato — l'invariante che `.jenny-duo` dichiara nel CSS («Non deve mai
    // cambiare in Y») — ed e' anche il pavimento del volo, come `fs.y0` in JS.
    // Per un giro (17/09) si e' provato a farla cadere fino in fondo e restare
    // dove atterrava: finiva sempre in un angolo, mezza fuori, sotto le icone
    // del dock di chiunque. La UI ha una riga sola, e questa e' quella.

    /** La taglia spinta dalla SPA, in px. */
    private const val PREF_SIZE = "mascot_px"
    private const val PREF_COSTUME = "mascot_costume"
    private const val DEFAULT_COSTUME = "jenny"
    /** Il nome di un costume: una cartella sotto `ui/assets/costumes/`, mai un percorso. */
    private val COSTUME_ID = Regex("[a-z0-9-]{1,32}")

    /** ...e i colori del tema, nella stessa forma: sei interi separati da
     *  virgola, nell'ordine di [Palette]. */
    private const val PREF_PALETTE = "palette"

    /** ...e la bolla dell'utente, nel JSON che la WebUI ha mandato. */
    private const val PREF_BUBBLE = "bubble"

    /** Una riga della conversazione. `mine` = l'ha scritta l'utente. */
    private data class Line(val mine: Boolean, val text: String)

    /**
     * Una `ScrollView` con un tetto d'altezza, che `ScrollView` non ha.
     *
     * Serve perché la colonna è ancorata in basso e cresce verso l'alto: senza
     * tetto, quattro scambi lunghi la farebbero uscire dallo schermo dalla
     * parte opposta alla pillola. Il tetto non è una costante — con la tastiera
     * alzata lo spazio è molto meno — quindi è una `var` che [syncListCap]
     * rimette a ogni cambio di geometria.
     *
     * La sfumatura in cima **non** è la sua: v. [historyVeil]. Il
     * `fadingEdge` di Android qui non serve, e non basterebbe — rende
     * trasparenti i pixel della bolla, e quello che affiora sotto è l'app di
     * sotto.
     */
    private class CappedScrollView(ctx: Context) : ScrollView(ctx) {
        /** `-1` = non ancora calcolato. **Zero è un tetto valido**: è il caso
         *  in cui non c'è spazio, e confonderlo con «nessun tetto» faceva
         *  crescere la lista fuori dal bordo alto proprio lì. */
        var maxHeight = -1

        override fun onMeasure(widthSpec: Int, heightSpec: Int) {
            val spec = if (maxHeight >= 0) {
                MeasureSpec.makeMeasureSpec(maxHeight, MeasureSpec.AT_MOST)
            } else {
                heightSpec
            }
            super.onMeasure(widthSpec, spec)
        }
    }

    /**
     * I colori della finestra flottante, presi dal tema scelto nell'app.
     *
     * Erano sette costanti esadecimali scritte qui dentro, ed erano la palette
     * `chanel`: chi sceglieva Synthwave si ritrovava la barra avorio sopra la
     * propria app rosa. Adesso arrivano dalla WebUI, che legge i token
     * *calcolati* del tema attivo — la stessa lettura che `shared/theme.js` fa
     * già per le barre di sistema e per le mini-app.
     *
     * Sei valori, non sette: [surface] veste sia la barra che il fumetto, ed è
     * la stessa coppia `--surface`/`--text` su cui si regge ogni superficie
     * della SPA. Il contrasto viene dal tema, non da una scelta fatta qui.
     */
    private data class Palette(
        val surface: Int,
        val border: Int,
        val text: Int,
        val hint: Int,
        val accent: Int,
        val onAccent: Int,
    )

    /**
     * Il ripiego: `synthwave`, cioè il tema di default della WebUI
     * (`DEFAULT_THEME` in `shared/theme.js`).
     *
     * Non sono i colori «di prima» ritoccati a mano — sono esattamente i token
     * che la SPA spingerebbe con quel tema (`mobile-style.css`, blocco
     * `[data-theme="synthwave"]`), quindi non esiste un montaggio in cui la
     * finestra si veda diversa da come si vedrà un istante dopo.
     */
    private val DEFAULT_PALETTE = Palette(
        surface = 0xFF1A181D.toInt(),   // --surface
        border = 0xFF3A3641.toInt(),    // --border-strong
        text = 0xFFF2ECFF.toInt(),      // --text
        hint = 0xFF6E6875.toInt(),      // --text-faint
        accent = 0xFFF92AAD.toInt(),    // --accent
        onAccent = 0xFF0A090B.toInt(),  // --on-accent
    )

    /** Un'ombra della bolla, in dp: `blur` zero è l'ombra piena e sfalsata di
     *  Sticker e Fumetto, più di zero l'alone di Synthwave e Y2K. */
    private data class Shadow(val dx: Float, val dy: Float, val blur: Float, val color: Int)

    private data class Stroke(val width: Float, val color: Int)

    /**
     * La bolla dell'utente com'è nella chat dell'app: i token
     * `--bubble-user-*` e `--radius-bubble` del tema attivo, spinti dalla WebUI
     * (`bubbleStyle` in `shared/theme.js`).
     *
     * Era `--accent` con `--on-accent` sopra, e in cinque temi su sette la bolla
     * dell'app è un'altra cosa: in Synthwave un rosa più scuro col testo bianco e
     * un alone, in Kyoto una bolla trasparente col bordo, in Sticker un bordo
     * bianco e un'ombra sfalsata. [fill] ha un colore, o i due capi di una
     * sfumatura dall'alto in basso (Y2K); [radii] i quattro angoli in dp,
     * nell'ordine di `border-radius`.
     */
    private data class BubbleStyle(
        val fill: List<Int>,
        val text: Int,
        val stroke: Stroke?,
        val shadow: Shadow?,
        val radii: List<Float>,
    )

    /** Il ripiego, con lo stesso criterio di [DEFAULT_PALETTE]: i token
     *  `synthwave` di `mobile-style.css`. */
    private val DEFAULT_BUBBLE = BubbleStyle(
        fill = listOf(0xFFD61A8F.toInt()),                      // --bubble-user-bg
        text = 0xFFFFFFFF.toInt(),                              // --bubble-user-text
        stroke = null,                                          // --bubble-user-border
        shadow = Shadow(0f, 0f, 16f, 0x80D61A8F.toInt()),       // --bubble-user-shadow
        radii = listOf(14f, 14f, 4f, 14f),                      // --radius-bubble
    )

    private val main = Handler(Looper.getMainLooper())

    /** Stato voluto da Python (`config.floating.enabled`). Separato dal fatto
     *  che la finestra sia a schermo: con l'app in primo piano la mascotte si
     *  nasconde pur restando accesa. */
    @Volatile
    private var enabled = false

    @Volatile
    private var replyHoldMs = DEFAULT_REPLY_HOLD_S * 1000L

    /**
     * La finestra è aperta? — e non c'è più un secondo flag accanto.
     *
     * Ce n'erano due, questo e `isChatOpen`, perché una risposta poteva aprire
     * la finestra **senza** il campo: si leggeva e basta, e il fuoco restava
     * all'app sotto. Da quando la risposta non riapre più niente da sé (v.
     * [showReply]) quella seconda apertura non ha più chiamanti, e i due flag
     * cambiavano comunque sempre insieme: tenerli separati voleva dire due
     * nomi per lo stesso stato e una dozzina di rami che nessun test poteva
     * raggiungere.
     */
    @Volatile
    private var expanded = false

    /** Fra il tocco e l'apertura della chat, mentre si legge lo schermo. */
    private var opening = false

    private var appContext: Context? = null
    private var windowManager: WindowManager? = null

    /** Il **palco**: quello che si vede. Schermo intero, immobile. */
    private var root: FrameLayout? = null
    private var params: WindowManager.LayoutParams? = null

    /** Android sfoca le finestre adesso? Lo dice il listener di [watchBlur]:
     *  può cambiare a chat aperta (risparmio energetico, opzioni sviluppatore). */
    private var blurOn = false
    private var blurListener: java.util.function.Consumer<Boolean>? = null

    /**
     * La finestra **di lei**: grande quanto lo sprite, toccabile (quindi mai
     * tappata in opacità), e **non si ridimensiona mai** — si sposta e basta.
     */
    private var mascotWin: FrameLayout? = null
    private var mascotWinParams: WindowManager.LayoutParams? = null

    /** La **maniglia**: quello che si tocca. Trasparente e vuota, ed è l'unica
     *  che cambia taglia — a schermo intero è l'arena del volo. */
    private var grip: View? = null
    private var gripParams: WindowManager.LayoutParams? = null

    /** L'arte del volo, nel palco: l'unica cosa che ci si disegna. */
    private var flightArt: ImageView? = null
    private var mascotBody: ImageView? = null
    private var mascotFace: ImageView? = null
    private var scrim: View? = null
    private var inputRow: View? = null
    /** La barra tonda: il bordo è suo, non del campo. */
    private var inputBar: LinearLayout? = null

    /** La conversazione a schermo, e le tre view che la disegnano. */
    private val history = ArrayList<Line>()
    private var historyScroll: CappedScrollView? = null
    private var historyList: LinearLayout? = null

    /** Il riquadro vuoto in cui lei sta in piedi, fra lista e pillola. */
    private var stand: View? = null

    /** Il passaggio all'app: primo figlio della lista, sempre presente. */
    private var openChip: TextView? = null

    /**
     * Il renderer markdown, costruito **dalla palette**, quindi buttato quando
     * la palette cambia: i colori del codice, delle citazioni e dei link sono
     * cotti dentro l'istanza, e riusarla dopo un cambio tema lascerebbe quelli
     * di prima in mezzo a una bolla vestita di nuovo. `null` = da ricostruire.
     */
    private var markdown: Markwon? = null

    /**
     * La fascia nera in cima alla lista: **sopra** le bolle, non dietro.
     *
     * Il `fadingEdge` di Android rende trasparenti i pixel della bolla più
     * vecchia, e sopra l'app di qualcun altro quello che affiora è l'app: la
     * frase si scioglieva in mezzo alle icone del launcher invece di
     * dissolversi. Dietro non si può rimediare — la sfumatura si applica
     * *dopo* `onDraw`, quindi cancellerebbe anche il nero — e allora il nero
     * sta davanti, e la sua opacità segue lo scorrimento.
     */
    private var historyVeil: View? = null

    /** L'altezza **misurata** della pillola, in px; `0` finché non ha fatto un
     *  layout. È quel che fa salire lei quando il testo va a capo: v. [parkTop]. */
    private var pillHeightPx = 0

    /** Dov'era il bordo alto della pillola, in px schermo, l'ultima volta che
     *  lei ci si è messa sopra; `-1` = da rimisurare (v. [followPill]). */
    private var lastPillTopPx = -1

    /** Quanto la tastiera (o la barra di sistema) alza il composer, in px. Vale
     *  solo a chat aperta, che è l'unico momento in cui arrivano gli insets. */
    private var chatBottomInsetPx = 0
    private var input: EditText? = null
    private var sendButton: ImageView? = null

    /** Il tasto è acceso? Serve solo a far fiorire la molla una volta sola. */
    private var sendLit = false

    /** I colori in vigore. Si ricordano come la taglia, e per la stessa
     *  ragione: la finestra vive nel processo del service e può comparire
     *  prima che la SPA abbia caricato. */
    @Volatile
    private var palette = DEFAULT_PALETTE

    /** La bolla dell'utente in vigore: v. [BubbleStyle]. */
    @Volatile
    private var userBubble = DEFAULT_BUBBLE
    /** Il riquadro della mascotte (corpo + faccia). Si chiama così da quando
     *  il fumetto ha smesso di stargli sopra in colonna. */
    private var column: FrameLayout? = null

    private val sprites = HashMap<String, Bitmap?>()

    /**
     * Lato dello sprite in px, così com'è nella WebUI. `0` = non lo so ancora.
     *
     * Lo scrive la SPA (`shared/mascot.js` → `JennyNative.setMascotSize`) con
     * la taglia scelta in Impostazioni → Personalizzazione, già moltiplicata
     * per il `devicePixelRatio` della WebView: così qui non si stima niente e
     * le due mascotte sono grandi uguali per costruzione, non per taratura.
     * Si memorizza perché la finestra vive nel processo del service e può
     * comparire prima che la SPA abbia caricato.
     */
    private var mascotPx = 0

    /**
     * Il costume addosso (`shared/mascot.js` → `JennyNative.setMascotCostume`),
     * `null` finché non si sa: allora è Jenny com'è sempre stata. Un costume
     * cambia solo i corpi — le facce restano di Jenny — e una posa che il
     * costume non ha si prende da Jenny, v. [sprite].
     */
    @Volatile
    private var costume: String? = null

    private var waitingForReply = false

    /** Il respiro in corso (bob o wobble), o `null` se sta ferma. */
    private var breath: ValueAnimator? = null

    /** Sta scivolando verso un ancoraggio? Finché è vero il respiro aspetta:
     *  animano la stessa `translationY`, e insieme la fanno tremare. */
    private var sliding = false

    /** Lo scivolamento fra i due ancoraggi: muove la **finestra**. */
    private var slide: ValueAnimator? = null

    /** Il volo in corso, o `null` se sta ferma. */
    private var flight: FloatingFlight? = null

    /** La taglia è cambiata durante un volo: la applica l'atterraggio (v.
     *  [applyMascotSize], [endFlight]). */
    private var sizePendingAfterFlight = false

    /** Dove sta lei da ferma; la maniglia ne segue (v. `placeColumn`,
     *  [gripRect]). */
    private var gripX = 0
    private var gripY = 0

    /**
     * Il bordo alto della tastiera alzata, in px schermo, o `null` se non
     * c'è. Lo scrive solo [onKeyboardTop], dal [ImeSensor]. Con la chat
     * aperta è la tastiera di Jenny e non si usa: lei segue la pillola.
     */
    private var keyboardTop: Int? = null

    private val imeSensor = ImeSensor { top -> onKeyboardTop(top) }

    /** Dove il dito ha toccato per ultimo, in coordinate schermo. */
    private var downFingerX = 0f
    private var downFingerY = 0f

    private val timeoutRunnable = Runnable { onReplyTimeout() }
    private val holdRunnable = Runnable { collapse() }

    // ------------------------------------------------------------------ //
    // Superficie chiamata da Python (via FloatingBridge) e dal service      //
    // ------------------------------------------------------------------ //

    /**
     * Accende o spegne la mascotte. Idempotente; solo dal main thread.
     *
     * Ritorna se la mascotte è **davvero** accesa, ed è il valore che
     * l'interruttore nelle impostazioni mostra all'utente. Da qui la risposta
     * non è «la finestra è a schermo adesso»: nel momento esatto in cui si
     * tocca quell'interruttore l'app è per forza in primo piano, quindi la
     * finestra è per forza nascosta ([`applyVisibility`]) — e rispondere di no
     * vorrebbe dire dire «non ci riesco» a qualcosa che funziona benissimo.
     *
     * La domanda vera è l'altra: **Android la lascerebbe aprire?** Misurato sul
     * Titan 2 il 17/09/2026, ed è il difetto che questa riga chiude: prima si
     * ritornava il risultato di `applyVisibility`, che con l'app davanti esce
     * dal ramo «nascondi» senza nemmeno guardare il permesso. L'interruttore
     * rispondeva «accesa» e trenta secondi dopo, passando in background, il log
     * diceva `SYSTEM_ALERT_WINDOW is not granted`. Cioè la cosa che questo
     * valore esiste per raccontare era esattamente quella che non raccontava.
     */
    fun setEnabled(context: Context, on: Boolean): Boolean {
        val ctx = context.applicationContext
        appContext = ctx
        enabled = on
        applyVisibility()
        return on && canDrawOverlays(ctx)
    }

    /**
     * Aggiunge *text* alla conversazione. `false` se non c'è niente a cui
     * aggiungerlo.
     *
     * **Non si riapre da sola**, ed è una scelta e non una mancanza: se nel
     * frattempo l'utente ha chiuso la finestra, l'ha chiusa apposta — far
     * saltare su un pannello sopra l'app che sta usando è esattamente ciò che
     * una mascotte non deve fare. La risposta non si perde: il canale è la
     * conversazione dell'app, e lì c'è già (v. `channels/floating.py`).
     *
     * Il `false` che torna qui non è un errore per nessuno: il canale lo
     * annota e tira dritto.
     *
     * **L'attesa però finisce lo stesso**, e questo va fatto *prima* del
     * `return`: la risposta è arrivata, che ci sia o no un posto dove
     * disegnarla. Tenendolo dopo, un volo preso mentre aspettava (che allora
     * annullava il timeout ma non lo stato; oggi spegne anche quello, v.
     * [startFlight]) lasciava [waitingForReply] acceso per sempre — faccia che
     * pensa a ogni riapertura, e [armHold] che non arma più niente perché il
     * suo primo guardiano è proprio quello.
     */
    fun showReply(text: String): Boolean {
        cancelTimeout()
        waitingForReply = false
        if (!expanded || historyList == null) {
            // Non si disegna, ma la posa sì: non sta più aspettando.
            syncFace()
            return false
        }
        appendLine(mine = false, text = text)
        syncFace()
        startBreathing()
        armHold()
        return true
    }

    /**
     * La mascotte è accesa **e** Android la lascia esistere?
     *
     * Domanda distinta da «la finestra è a schermo adesso»: con l'app davanti
     * è nascosta di proposito, e quello non è un rifiuto. Serve al pannello
     * impostazioni, che deve poter mostrare la riga sul permesso ogni volta che
     * è vera — non solo nel secondo successivo al tocco dell'interruttore.
     */
    fun isActive(): Boolean {
        val ctx = appContext ?: return false
        return enabled && canDrawOverlays(ctx)
    }

    /**
     * Smonta le finestre. Chiamata da `GatewayService.onDestroy`.
     *
     * **Smonta, e non dimentica.** Metteva anche `enabled = false`, e l'unico
     * che lo rimette a `true` è Python (`apply_floating_config`), che gira
     * all'avvio del gateway o a un cambio d'impostazione. Ma il service può
     * morire e rinascere con il thread del gateway ancora vivo — `startGateway`
     * allora non rilancia niente, e Python non ripassa mai di lì: la mascotte
     * spariva fino al prossimo riavvio dell'app, con l'interruttore che diceva
     * «accesa». Ora il voler-la-vedere resta a Python, e a tenerla giù mentre il
     * service non c'è è [applyVisibility], che guarda `GatewayService.isRunning`;
     * a rimetterla su, [onServiceStarted].
     */
    fun teardown() {
        main.post { detach() }
    }

    /**
     * Il service è (ri)nato: la mascotte torna se Python la vuole. Chiamata da
     * `GatewayService.onCreate`, dopo `startGateway`. Se il processo è nuovo
     * [enabled] è ancora `false` e non succede niente: sarà Python, all'avvio
     * del gateway, a dire la sua.
     */
    fun onServiceStarted() {
        main.post { applyVisibility() }
    }

    /**
     * L'app è passata in primo piano (o ne è uscita).
     *
     * Jenny è la home del telefono: senza questo, sulla schermata iniziale ci
     * sarebbero **due** mascotte, una dentro la SPA e una sopra. Si nasconde e
     * non si smonta — rimontare una finestra a ogni passaggio in foreground
     * costerebbe più che tenerla ferma.
     */
    fun onAppForegroundChanged() {
        main.post { applyVisibility() }
    }

    /**
     * La tastiera si è alzata (con il suo bordo alto, in px schermo), spostata
     * o abbassata (`null`): parcheggiata, lei ci sale in piedi sopra o torna
     * alla sua riga. Dal [ImeSensor], sul main.
     *
     * **Subito, senza aspettare.** Fino al 12/12/2026 il bordo veniva
     * dall'accessibilità, che riporta anche i riquadri di passaggio, e lei
     * aspettava 450 ms che si calmassero: la ricerca Google della home mostra
     * la tastiera intera al primo fotogramma, e lei restava un secondo sopra
     * cancella e cerca. Il sensore riceve un valore solo, quello finale, nello
     * stesso istante in cui la tastiera comincia a entrare; e la tastiera sta
     * sopra di lei ([ImeSensor]), quindi mentre lei sale non copre niente.
     *
     * Ci sale anche se sotto c'è il tasto invio dell'app: da parcheggiata un
     * tocco su di lei passa all'app sotto ([herParams]).
     */
    private fun onKeyboardTop(top: Int?) {
        if (top == keyboardTop) return
        keyboardTop = top
        Log.i(TAG, "Keyboard ${if (top == null) "down" else "up, top=$top"}")
        // In chat la tastiera è la sua: la segue la pillola. In volo, o con
        // un dito giù, ci pensa la fine del gesto, che rilegge [parkTop].
        if (expanded || opening) return
        val ctx = appContext ?: return
        if (root == null || flight != null || arenaOpen()) return
        slideTo(ctx, parkX(ctx), parkTop(ctx), bounce = false, ms = KEYBOARD_SLIDE_MS)
    }

    /** Quanto ci mette a seguire la tastiera: poco meno della tastiera
     *  stessa, che le scorre sopra. */
    private const val KEYBOARD_SLIDE_MS = 200L

    /** La maniglia è a schermo intero: c'è un dito giù, o lei vola. */
    private fun arenaOpen(): Boolean = gripParams?.width == WindowManager.LayoutParams.MATCH_PARENT

    /**
     * La taglia della mascotte, in px, spinta dalla **WebUI**.
     *
     * Non è un'impostazione a sé: è *la* taglia, quella scelta in Impostazioni
     * → Personalizzazione (`sm`/`md`/`lg` → 120/140/160 px CSS in
     * `shared/mascot.js`), già moltiplicata per il `devicePixelRatio` della
     * WebView da chi chiama. Due mascotte della stessa persona non possono
     * essere grandi in due modi, e l'unico modo perché non lo siano è che il
     * numero venga da un posto solo.
     *
     * Si può chiamare da qualunque thread e in qualunque momento, anche a
     * finestra non montata: il valore si ricorda e vale al prossimo montaggio.
     */
    fun setMascotSize(px: Int) {
        val wanted = px.coerceIn(MASCOT_MIN_PX, MASCOT_MAX_PX)
        main.post {
            if (wanted == mascotPx) return@post
            mascotPx = wanted
            appContext?.let { ctx ->
                prefs(ctx)
                    .edit().putInt(PREF_SIZE, wanted).apply()
                applyMascotSize(ctx)
            }
            Log.i(TAG, "Mascot size set to ${wanted}px")
        }
    }

    /**
     * Il costume scelto nella stanza «Jenny» della casa. Come la taglia: si
     * ricorda anche a finestra spenta, e a finestra accesa lei si riveste
     * subito. Un nome che non è un costume valido torna Jenny.
     */
    fun setMascotCostume(id: String?) {
        val wanted = id?.takeIf { COSTUME_ID.matches(it) && it != DEFAULT_COSTUME }
        main.post {
            if (wanted == costume) return@post
            costume = wanted
            sprites.clear()
            appContext?.let { ctx ->
                prefs(ctx).edit().putString(PREF_COSTUME, wanted).apply()
            }
            if (flight == null) syncFace()
            Log.i(TAG, "Mascot costume set to ${wanted ?: DEFAULT_COSTUME}")
        }
    }

    /**
     * I colori del tema attivo, spinti dalla **WebUI**.
     *
     * Sei valori in `#AARRGGBB`. La conversione dalla forma funzionale la fa il
     * JavaScript, dove il valore è già risolto, e non è pignoleria: tre temi su
     * sette scrivono i bordi come `rgba(244, 241, 234, 0.28)`, e
     * `Color.parseColor` quella forma non la legge — solleva e basta.
     *
     * Un valore illeggibile non porta giù gli altri cinque: al suo posto resta
     * quello di [DEFAULT_PALETTE], che è anche il ripiego dell'intera palette.
     *
     * Si può chiamare da qualunque thread e a finestra non montata: il valore
     * si ricorda e vale al prossimo montaggio.
     */
    fun setPalette(
        surface: String,
        border: String,
        text: String,
        hint: String,
        accent: String,
        onAccent: String,
    ) {
        val wanted = Palette(
            surface = color(surface, DEFAULT_PALETTE.surface),
            border = color(border, DEFAULT_PALETTE.border),
            text = color(text, DEFAULT_PALETTE.text),
            hint = color(hint, DEFAULT_PALETTE.hint),
            accent = color(accent, DEFAULT_PALETTE.accent),
            onAccent = color(onAccent, DEFAULT_PALETTE.onAccent),
        )
        main.post {
            if (wanted == palette) return@post
            palette = wanted
            appContext?.let { ctx ->
                prefs(ctx)
                    .edit().putString(PREF_PALETTE, wanted.store()).apply()
            }
            applyPalette()
            Log.i(TAG, "Floating palette updated")
        }
    }

    private fun color(value: String, fallback: Int): Int = try {
        Color.parseColor(value.trim())
    } catch (e: IllegalArgumentException) {
        Log.w(TAG, "Floating palette: cannot read '$value', keeping the default")
        fallback
    }

    private fun Palette.store(): String =
        listOf(surface, border, text, hint, accent, onAccent).joinToString(",")

    private fun storedPalette(raw: String?): Palette? {
        val parts = raw?.split(',')?.map { it.trim().toIntOrNull() } ?: return null
        if (parts.size != 6 || parts.any { it == null }) return null
        return Palette(parts[0]!!, parts[1]!!, parts[2]!!, parts[3]!!, parts[4]!!, parts[5]!!)
    }

    /**
     * La bolla dell'utente del tema attivo, spinta dalla **WebUI** in JSON (v.
     * [BubbleStyle]). Come [setPalette]: da qualunque thread, a finestra
     * montata o no. Un JSON che non si legge lascia la bolla di prima, intera.
     */
    fun setBubbleStyle(json: String) {
        val wanted = parseBubble(json) ?: run {
            Log.w(TAG, "Floating bubble: cannot read the style, keeping the current one")
            return
        }
        main.post {
            if (wanted == userBubble) return@post
            userBubble = wanted
            appContext?.let { ctx ->
                prefs(ctx)
                    .edit().putString(PREF_BUBBLE, json).apply()
            }
            renderHistory()
            Log.i(TAG, "Floating bubble updated")
        }
    }

    private fun parseBubble(json: String?): BubbleStyle? = try {
        val o = JSONObject(json ?: return null)
        val fill = o.getJSONArray("fill").let { a -> List(a.length()) { Color.parseColor(a.getString(it)) } }
        val radii = o.getJSONArray("radii").let { a -> List(a.length()) { a.getDouble(it).toFloat() } }
        val stroke = o.optJSONObject("stroke")?.let {
            Stroke(it.getDouble("width").toFloat(), Color.parseColor(it.getString("color")))
        }
        val shadow = o.optJSONObject("shadow")?.let {
            Shadow(
                it.getDouble("dx").toFloat(), it.getDouble("dy").toFloat(),
                it.getDouble("blur").toFloat(), Color.parseColor(it.getString("color")),
            )
        }
        if (fill.size !in 1..2 || radii.size != 4) null
        else BubbleStyle(fill, Color.parseColor(o.getString("text")), stroke, shadow, radii)
    } catch (e: Exception) {
        // JSONException o IllegalArgumentException di `parseColor`: è lo stesso
        // «non si legge», e la risposta è la stessa.
        null
    }

    /**
     * Ridipinge quello che è già a schermo.
     *
     * Il tema si cambia in Impostazioni → Personalizzazione, cioè con la
     * mascotte accesa e magari con il fumetto aperto: senza questo, i colori
     * nuovi arriverebbero solo al montaggio dopo.
     */
    private fun applyPalette() {
        val ctx = appContext ?: return
        // Prima di ridisegnare: l'istanza porta i colori vecchi cotti dentro.
        markdown = null
        applyPill(ctx)
        input?.let {
            it.setTextColor(palette.text)
            it.setHintTextColor(palette.hint)
        }
        syncSend(bloom = false)
        // Le bolle portano la superficie, il bordo e i colori del markdown
        // della palette: senza, restavano del tema di prima fino al messaggio
        // successivo.
        renderHistory()
    }

    /**
     * Rimisura il riquadro e tutto ciò che ne dipende.
     *
     * In volo non si tocca niente: la fisica è stata costruita con il lato di
     * partenza, e cambiarlo a metà caduta la farebbe saltare. La taglia nuova
     * è già memorizzata e si segna come in sospeso: la applica [endFlight]
     * all'atterraggio — riquadro, finestra e maniglia insieme. Prima non la
     * applicava nessuno: la finestra restava della taglia vecchia, e la
     * maniglia, che si misura su quella nuova, non combaciava più con lei.
     */
    private fun applyMascotSize(ctx: Context) {
        if (flight != null) {
            sizePendingAfterFlight = true
            return
        }
        sizePendingAfterFlight = false
        if (column == null) return
        val size = mascotSize(ctx)
        for (layer in listOfNotNull(mascotBody, mascotFace, flightArt)) {
            layer.layoutParams = layer.layoutParams?.also {
                it.width = size
                it.height = size
            }
        }
        mascotWinParams?.let { lp ->
            lp.width = size
            lp.height = size
            mascotWin?.let {
                try {
                    windowManager?.updateViewLayout(it, lp)
                } catch (e: Exception) {
                    Log.i(TAG, "Could not resize her: ${e.javaClass.simpleName}")
                }
            }
        }
        placeColumn(ctx, parkX(ctx, out = expanded), parkTop(ctx))
        setGrip(ctx, arena = false)
        if (expanded) startBreathing()
    }

    /** Millisecondi di permanenza del fumetto, spinti da Python con la config. */
    fun setReplyHoldSeconds(seconds: Int) {
        replyHoldMs = seconds.coerceIn(5, 120) * 1000L
    }

    // ------------------------------------------------------------------ //
    // Montaggio e smontaggio                                              //
    // ------------------------------------------------------------------ //

    private fun applyVisibility() {
        val ctx = appContext ?: return
        // Il service è la condizione che teardown() toglieva spegnendo
        // [enabled]: senza di lui la finestra raccoglierebbe domande per un
        // gateway che il sistema sta smontando. Tenerla qui invece che nel
        // flag è ciò che permette di ricordarsi che Python la vuole.
        val wanted = enabled && GatewayService.isRunning && !MainActivity.isInForeground
        if (!wanted) {
            if (root != null) detach()
            return
        }
        if (root != null) return
        if (!canDrawOverlays(ctx)) {
            Log.i(TAG, "Overlay requested but SYSTEM_ALERT_WINDOW is not granted")
            return
        }
        attach(ctx)
    }

    private fun canDrawOverlays(ctx: Context): Boolean = Settings.canDrawOverlays(ctx)

    @SuppressLint("ClickableViewAccessibility")
    private fun attach(ctx: Context): Boolean {
        val wm = ctx.getSystemService(WindowManager::class.java) ?: return false
        return try {
            loadStoredLook(ctx)
            expanded = false
            val container = buildViews(ctx)
            val lp = stageParams()
            // Nasce fermo, quindi nascosto: v. [applyStage].
            container.visibility = View.GONE
            wm.addView(container, lp)
            windowManager = wm
            root = container
            params = lp
            watchBlur(ctx, wm)
            // Il bordo della tastiera di prima è vecchio: il sensore, appena
            // montato, riceve quello di adesso e la sposta.
            keyboardTop = null
            imeSensor.attach(ctx, wm)
            // Ordine di inserimento = ordine di sovrapposizione: palco in
            // fondo, lei in mezzo, maniglia sopra. I tocchi li prende sempre
            // la maniglia, che è l'unica a poter crescere fino a coprire lo
            // schermo senza che si veda.
            val box = buildMascotWindow(ctx)
            val blp = parkedSquareParams(ctx)
            // Nasce parcheggiata: i tocchi le passano attraverso (v. [herParams]).
            herParams(blp, chat = false)
            wm.addView(box, blp)
            mascotWin = box
            mascotWinParams = blp
            val handle = buildGrip(ctx)
            val glp = parkedSquareParams(ctx)
            wm.addView(handle, glp)
            grip = handle
            gripParams = glp
            // **Dopo** `buildMascotWindow`: è lì che nascono i due livelli
            // dell'arte, e un `syncFace` prima di loro non disegna niente —
            // cioè una mascotte accesa e invisibile.
            syncFace()
            placeColumn(ctx, parkX(ctx), parkTop(ctx))
            // Montata durante una guida: nasce già nascosta.
            applyDrivingVisibility()
            Log.i(TAG, "Floating mascot attached (x=${glp.x} y=${glp.y})")
            true
        } catch (e: Exception) {
            Log.e(TAG, "Failed to attach the floating mascot", e)
            detach()
            false
        }
    }

    private fun detach() {
        cancelTimeout()
        main.removeCallbacks(holdRunnable)
        expanded = false
        lastPillTopPx = -1
        // Una lettura ancora in corso finisce su `openChat`, che a finestra
        // smontata non fa niente (`root == null`).
        opening = false
        waitingForReply = false
        // Un volo lasciato aperto qui tornerebbe a mordere al prossimo
        // montaggio: `startFlight` nasconde la mascotte ferma con un `post`
        // che guarda `flight != null`, e la spegnerebbe appena riaccesa.
        flight?.cancel()
        flight = null
        sizePendingAfterFlight = false  // il montaggio dopo nasce già alla taglia giusta
        // Gli animator prima delle viste. Il respiro è `INFINITE` e resta
        // registrato presso l'AnimationHandler del main anche con la vista
        // staccata, e il suo listener tiene la colonna: senza `cancel` chiede un
        // fotogramma a ogni vsync per sempre. `sliding` si
        // spegne prima: il `cancel` dello scivolamento chiama `onAnimationEnd`,
        // che altrimenti ricollocherebbe la colonna e farebbe ripartire il
        // respiro su viste che stanno per sparire.
        sliding = false
        slide?.cancel()
        slide = null
        breath?.cancel()
        breath = null
        column?.animate()?.cancel()
        sendButton?.animate()?.cancel()
        val wm = windowManager
        if (wm != null) {
            unwatchBlur(wm)
            imeSensor.detach(wm)
            for (v in listOfNotNull(grip, mascotWin, root)) {
                try {
                    wm.removeView(v)
                } catch (e: Exception) {
                    Log.i(TAG, "Floating mascot already detached: ${e.javaClass.simpleName}")
                }
            }
        }
        grip = null
        gripParams = null
        mascotWin = null
        mascotWinParams = null
        root = null
        params = null
        windowManager = null
        flightArt = null
        mascotBody = null
        mascotFace = null
        scrim = null
        inputRow = null
        input = null
        inputBar = null
        sendButton = null
        column = null
        historyScroll = null
        historyList = null
        historyVeil = null
        stand = null
        openChip = null
        markdown = null
        history.clear()
    }

    // ------------------------------------------------------------------ //
    // Le due taglie della finestra                                        //
    // ------------------------------------------------------------------ //

    private fun overlayType(): Int = WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY

    /**
     * Il palco: **schermo intero, a (0,0), per sempre**.
     *
     * È la riga che chiude il difetto misurato il 17/09 fotogramma per
     * fotogramma. Prima la finestra visibile cambiava taglia a ogni apertura e
     * chiusura, e le due cose che decidono dove sta la mascotte — la `x/y`
     * della finestra e il margine del riquadro dentro di essa — non atterrano
     * nello stesso fotogramma: il margine è layout locale e arriva subito, il
     * ridimensionamento passa dal WindowManager e arriva dopo. Nel mezzo si
     * vedeva un fotogramma con il riquadro a `(0,0)` di una finestra ancora
     * intera, cioè la mascotte **nell'angolo in alto a sinistra**, e da lì
     * partiva la discesa: misurata a `t=16,807 s`, riquadro all'angolo, e 290
     * ms di scivolata fino al bordo.
     *
     * Con il palco immobile quel fotogramma non esiste: il margine del riquadro
     * **è** la sua posizione sullo schermo, sempre, in ogni stato.
     *
     * Non è toccabile di suo — a schermo intero si mangerebbe ogni tocco del
     * telefono. Il tocco ce l'ha [gripParams], che è trasparente.
     */
    private fun stageParams(): WindowManager.LayoutParams {
        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.MATCH_PARENT,
            overlayType(),
            STAGE_ASLEEP,
            PixelFormat.TRANSLUCENT
        )
        lp.gravity = Gravity.TOP or Gravity.START
        lp.x = 0
        lp.y = 0
        // Il raggio si scrive una volta: conta solo quando [applyStage] accende
        // `FLAG_BLUR_BEHIND`, cioè in chat.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            lp.blurBehindRadius = appContext?.let { dp(it, CHAT_BLUR_DP) } ?: 0
        }
        return lp
    }

    /**
     * Un quadrato grande quanto lo sprite, parcheggiato al bordo: così partono
     * la finestra di lei (toccabile di proposito, v. [buildMascotWindow]) e la
     * maniglia, un riquadro trasparente sopra di lei che porta il
     * `setOnTouchListener`.
     *
     * Si chiama due volte e l'oggetto non si condivide, perché la maniglia è
     * l'unica finestra che cambia taglia — piccola da parcheggiata, intera
     * durante il volo (l'arena) — e siccome non disegna niente, cambiarla non
     * si vede. Tutta la classe di difetti «la mascotte salta quando la
     * finestra cambia» muore qui.
     */
    private fun parkedSquareParams(ctx: Context): WindowManager.LayoutParams {
        val size = mascotSize(ctx)
        val lp = WindowManager.LayoutParams(
            size,
            size,
            overlayType(),
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
            PixelFormat.TRANSLUCENT
        )
        lp.gravity = Gravity.TOP or Gravity.START
        lp.x = parkX(ctx)
        lp.y = parkTop(ctx)
        return lp
    }

    /**
     * La finestra di lei: **non toccabile e a [PARKED_ALPHA] da parcheggiata**,
     * toccabile e piena in chat. `true` se è cambiato qualcosa.
     *
     * Da parcheggiata un tocco su di lei va all'app sotto: la chiama la
     * striscia al bordo ([gripRect]). In chat la tocca la maniglia, che le
     * sta sopra grande quanto lei, e la finestra torna toccabile solo per non
     * pagare l'opacità che Android impone alle `FLAG_NOT_TOUCHABLE`.
     */
    private fun herParams(lp: WindowManager.LayoutParams, chat: Boolean): Boolean {
        val untouchable = WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
        val flags = if (chat) lp.flags and untouchable.inv() else lp.flags or untouchable
        val alpha = if (chat) 1f else PARKED_ALPHA
        if (lp.flags == flags && lp.alpha == alpha) return false
        lp.flags = flags
        lp.alpha = alpha
        return true
    }

    /** [herParams] sulla finestra montata. */
    private fun applyHerParams(chat: Boolean) {
        val lp = mascotWinParams ?: return
        if (!herParams(lp, chat)) return
        val view = mascotWin ?: return
        try {
            windowManager?.updateViewLayout(view, lp)
        } catch (e: Exception) {
            Log.i(TAG, "Could not change her touch: ${e.javaClass.simpleName}")
        }
    }

    /**
     * Dove sta la maniglia a riposo, con lei a *(left, top)*: `[x, y, w, h]`.
     *
     * In chat è il quadrato di lei (un tap su di lei richiude). Parcheggiata è
     * la striscia al bordo, alta quanto la parte visibile di lei
     * ([EDGE_STRIP_DP], [FloatingEdge.strip]).
     */
    private fun gripRect(ctx: Context, left: Int, top: Int): IntArray {
        val size = mascotSize(ctx)
        if (expanded) return intArrayOf(left, top, size, size)
        return FloatingEdge.strip(
            screenWidth(ctx), top, size, dp(ctx, EDGE_STRIP_DP), HEAD_RATIO, FEET_RATIO,
        )
    }

    /** Il palco riceve tocchi e fuoco solo quando c'è qualcosa da toccare. */
    private fun applyStage(flags: Int, softInput: Int) {
        val wm = windowManager ?: return
        val view = root ?: return
        val lp = params ?: return
        // **Da fermo il palco non c'è**, non solo non si tocca. Era una finestra
        // a schermo intero, vuota e trasparente, sopra ogni app: ogni tocco del
        // telefono la attraversava, e Android lo segnalava all'app sotto come
        // «schermata coperta» (`FLAG_WINDOW_IS_OBSCURED`). Le app normali lo
        // ignorano; le schermate che si difendono dal tapjacking
        // (`filterTouchesWhenObscured`: «Accedi con Google», le conferme) lo
        // scartano — e non si poteva toccare niente finché c'era la mascotte.
        // Visto il 15/10/2026: Claude rispondeva, Accedi con Google no; su
        // jenny_s22 `dumpsys window` dava il palco `fillxfill`, `isVisible=true`
        // con Jenny parcheggiata. Da fermo non disegna niente (velo, arte del
        // volo e campo sono tutti GONE), quindi toglierlo non toglie niente; una
        // vista radice GONE rende invisibile la finestra, che smette di coprire.
        val asleep = flags == STAGE_ASLEEP
        val visibility = if (asleep) View.GONE else View.VISIBLE
        if (view.visibility != visibility) view.visibility = visibility
        // In chat il palco sfoca quel che ha sotto: v. [CHAT_BLUR_DP]. Il flag
        // si mette anche a sfocatura spenta — Android allora non disegna
        // niente, e il velo più scuro di [scrimFor] fa da solo.
        val wanted = if (flags == STAGE_CHAT) flags or blurFlag() else flags
        if (lp.flags == wanted && lp.softInputMode == softInput) return
        lp.flags = wanted
        lp.softInputMode = softInput
        try {
            wm.updateViewLayout(view, lp)
        } catch (e: Exception) {
            Log.i(TAG, "Could not change the stage: ${e.javaClass.simpleName}")
        }
    }

    /** `FLAG_BLUR_BEHIND` dove la sfocatura fra finestre esiste (dal 12);
     *  prima di allora il flag non sfocava niente, e non si chiede. */
    private fun blurFlag(): Int =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            WindowManager.LayoutParams.FLAG_BLUR_BEHIND
        } else {
            0
        }

    /**
     * Si mette in ascolto della sfocatura fra finestre, e veste il velo per
     * com'è adesso.
     *
     * Android la può spegnere in qualunque momento — risparmio energetico,
     * un video in tunneling, le opzioni sviluppatore, e su un emulatore senza
     * GPU non c'è mai — e senza di lei l'unica cosa che separa la chat dalla
     * pagina sotto è il velo: quindi il velo cambia con lei, anche a chat
     * aperta.
     */
    private fun watchBlur(ctx: Context, wm: WindowManager) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) {
            setBlurOn(false)
            return
        }
        setBlurOn(wm.isCrossWindowBlurEnabled)
        val listener = java.util.function.Consumer<Boolean> { on -> setBlurOn(on) }
        try {
            wm.addCrossWindowBlurEnabledListener(ctx.mainExecutor, listener)
            blurListener = listener
        } catch (e: Exception) {
            Log.i(TAG, "Cannot watch window blur: ${e.javaClass.simpleName}")
        }
    }

    private fun unwatchBlur(wm: WindowManager) {
        val listener = blurListener ?: return
        blurListener = null
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return
        try {
            wm.removeCrossWindowBlurEnabledListener(listener)
        } catch (e: Exception) {
            Log.i(TAG, "Window blur listener already gone: ${e.javaClass.simpleName}")
        }
    }

    private fun setBlurOn(on: Boolean) {
        val changed = on != blurOn
        blurOn = on
        scrim?.background = scrimFor(on)
        if (changed) Log.i(TAG, "Cross-window blur ${if (on) "on" else "off"}")
    }

    /**
     * Il velo dietro la chat: trasparente in alto e sempre più scuro verso il
     * campo, che è dove deve andare l'occhio.
     *
     * **Con la sfocatura** basta un filo: la pagina sotto è già senza lettere,
     * e il velo serve solo a dare profondità. **Senza**, il velo è quasi una
     * superficie: misurato su jenny_s22 sopra una pagina di Wikipedia, al 55%
     * in cima i titoli della pagina si leggevano ancora e uno finiva dentro il
     * chip. All'85% resta l'ombra della pagina, non le sue lettere.
     */
    private fun scrimFor(blur: Boolean): Drawable = GradientDrawable(
        GradientDrawable.Orientation.TOP_BOTTOM,
        if (blur) {
            intArrayOf(0x1A000000, 0x40000000, 0xB3000000.toInt())
        } else {
            intArrayOf(0xD9000000.toInt(), 0xE6000000.toInt(), 0xF2000000.toInt())
        },
    )

    /**
     * Esegue [action] dopo il prossimo fotogramma disegnato dal palco.
     *
     * Se il palco non disegna mai (il sistema nasconde gli overlay, v. le
     * Impostazioni) l'azione non parte: lei resta accesa sopra l'arte del volo,
     * cioè due Jenny sovrapposte per un istante — mai nessuna.
     */
    private fun afterStageDrawn(action: () -> Unit) {
        val view = root ?: run { main.post(action); return }
        var done = false
        val listener = object : ViewTreeObserver.OnDrawListener {
            override fun onDraw() {
                if (done) return
                done = true
                // Toglierlo dentro `onDraw` non è permesso: al giro dopo,
                // insieme all'azione.
                main.post {
                    if (view.viewTreeObserver.isAlive) view.viewTreeObserver.removeOnDrawListener(this)
                    action()
                }
            }
        }
        view.viewTreeObserver.addOnDrawListener(listener)
        view.invalidate()
    }

    /**
     * Sposta/ridimensiona la maniglia. *arena* la porta a schermo intero per
     * il volo; *touchable* la spegne quando è il palco a prendere i tocchi.
     */
    private fun setGrip(ctx: Context, arena: Boolean) {
        val wm = windowManager ?: return
        val view = grip ?: return
        val lp = gripParams ?: return
        val full = WindowManager.LayoutParams.MATCH_PARENT
        val (x, y, w, h) = if (arena) intArrayOf(0, 0, full, full) else gripRect(ctx, gripX, gripY)
        if (lp.width == w && lp.height == h && lp.x == x && lp.y == y) return
        lp.width = w
        lp.height = h
        lp.x = x
        lp.y = y
        try {
            wm.updateViewLayout(view, lp)
        } catch (e: Exception) {
            Log.i(TAG, "Could not resize the grip: ${e.javaClass.simpleName}")
        }
    }

    /**
     * Allarga la finestra a schermo intero.
     *
     * Prende anche il **fuoco**. Tre cose lo rendono vero, e
     * tutte e tre sono state pagate sul telefono il 17/09:
     *
     * **`FLAG_LAYOUT_NO_LIMITS` non si toglie mai.** Il primo giro lo toglieva
     * in CHAT, per far mordere `ADJUST_RESIZE`, e con quello si portava via
     * l'unica cosa che qui conta davvero: senza il flag la finestra viene
     * insettata dalle barre di sistema, quindi la sua origine **non è più**
     * l'angolo dello schermo. Tutte le posizioni di questo file sono in px
     * schermo; una cornice che si sposta di una status bar fra uno stato e
     * l'altro è esattamente la mascotte che schizza e torna a ogni tocco. Il
     * flag resta su in tutti gli stati, e origine finestra = origine schermo
     * per definizione.
     *
     * **La tastiera si schiva con gli insets, non col ridimensionamento.** È
     * `SOFT_INPUT_ADJUST_NOTHING`: la finestra non si muove di un pixel, e il
     * listener in `buildViews` trasforma l'inset dell'IME nel padding basso
     * della riga di input. Meno flag, e nessuno che sposti la mascotte.
     *
     * **Il fuoco si chiede dopo il relayout, non nello stesso giro.** Togliere
     * `FLAG_NOT_FOCUSABLE` non dà il fuoco all'istante: il sistema deve
     * rifare il layout e riassegnarlo. Chiedendolo subito si misurava
     * `mCurrentFocus=null` a finestra già `fillxfill` e focusable, l'`EditText`
     * senza input connection e `mImeWindowVis=0` — cioè la tastiera non si
     * apriva mai, che è tutto il punto della funzione. Ora lo chiede
     * `onWindowFocusChanged` del contenitore, che scatta quando il fuoco
     * c'è davvero.
     *
     */
    private fun expand() {
        val ctx = appContext ?: return
        if (expanded || opening) return
        // Prima si legge lo schermo, poi si apre la chat: **in quest'ordine, e
        // non in parallelo**. Il palco in CHAT è una finestra toccabile a
        // schermo intero, e Android toglie dall'elenco delle finestre
        // accessibili quelle che una finestra così copre per intero: con la
        // chat aperta Chrome per il servizio non esiste, e quando torna
        // ricostruisce l'albero un pezzo alla volta. Misurato su `jenny_s22`
        // il 13/10/2026: lette in parallelo all'apertura, una pagina da 24k
        // caratteri ne dava 880, e alla seconda prova zero. La lettura dura
        // ~0,3 s e ha un tetto (v. [ScreenSnapshots.capture]); a servizio
        // spento la chat si apre subito.
        opening = true
        ScreenSnapshots.capture(ctx) {
            opening = false
            openChat()
        }
    }

    /** La seconda metà di [expand], quando lo schermo è stato letto. */
    private fun openChat() {
        val ctx = appContext ?: return
        if (expanded || root == null) return

        // Il palco non si muove e non cambia taglia: cambia solo *cosa
        // accetta*. La maniglia resta toccabile e resta dov'è — è piccola e
        // copre solo lei, quindi il velo e il campo li raggiungi lo stesso, e
        // un tocco su di lei è comunque un tocco su di lei.
        applyStage(
            STAGE_CHAT,
            WindowManager.LayoutParams.SOFT_INPUT_ADJUST_NOTHING or
                WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE,
        )
        expanded = true
        applyHerParams(chat = true)
        scrim?.visibility = View.VISIBLE
        // La pillola si sistema **ora**, prima di comparire: se lo schermo è
        // cambiato dal montaggio (rotazione), la larghezza va ricalcolata, e
        // l'utente non deve vedere per un frame quella vecchia.
        applyPill(ctx)
        inputRow?.visibility = View.VISIBLE
        // Dal bordo va a mettersi **in piedi sul cap della pillola** dal suo
        // lato: v. `parkX`.
        syncFace()
        slideTo(ctx, parkX(ctx, out = true), parkTop(ctx))
        input?.let { it.post { focusTheField(ctx) } }
        armHold()
        Log.i(TAG, "Floating mascot expanded")
    }

    /**
     * Mette il fuoco sul campo e alza la tastiera.
     *
     * Chiamata due volte di proposito — subito dopo il relayout e di nuovo da
     * `onWindowFocusChanged` — perché quale delle due arriva buona dipende da
     * quanto ci mette il sistema a riassegnare il fuoco, e non è una cosa su
     * cui valga la pena scommettere. Idempotente: a fuoco già preso
     * `requestFocus` è un no-op e `showSoftInput` su una tastiera già alzata
     * pure.
     */
    private fun focusTheField(ctx: Context) {
        val field = input ?: return
        if (!expanded) return
        field.isFocusableInTouchMode = true
        field.requestFocus()
        val imm = ctx.getSystemService(InputMethodManager::class.java) ?: return
        if (!imm.showSoftInput(field, InputMethodManager.SHOW_IMPLICIT)) {
            // Il primo tentativo può cadere se la finestra non ha ancora il
            // fuoco: si riprova al giro successivo del Looper invece di
            // lasciare un campo che lampeggia il cursore e non scrive.
            field.postDelayed({
                if (expanded) imm.showSoftInput(field, InputMethodManager.SHOW_IMPLICIT)
            }, 120)
        }
    }

    /** Chiude la chat flottante da fuori: Jenny sta per usare l'app che c'è
     *  sotto, e con la chat aperta quell'app per il servizio di accessibilità
     *  non esiste (v. [expand]). `false` se era già chiusa. Sul main thread. */
    fun collapseForDriving(): Boolean {
        if (!expanded) return false
        collapse()
        return true
    }

    /**
     * Nasconde la mascotte parcheggiata mentre Jenny usa il telefono, e la
     * rimette dopo. Sta sopra l'app: finisce nella foto dello schermo e si
     * prende i tocchi destinati a quello che copre. Sul Titan, il 23/11/2026,
     * copriva la freccia «vai in fondo» di Telegram X e il modello provava a
     * trascinarla via. Non smonta niente: le finestre restano, non si vedono e
     * non ricevono tocchi. Sul main thread.
     */
    fun hideForDriving(hidden: Boolean) {
        hiddenForDriving = hidden
        applyDrivingVisibility()
    }

    /**
     * Nascosta per la guida: uno stato, non un gesto sulle finestre di quel
     * momento. Quando la richiesta parte dalla chat dell'app la mascotte è
     * smontata (Jenny è davanti), il «nascondi» non trovava niente, e appena
     * Jenny apriva l'altra app la mascotte si rimontava visibile — sopra la
     * freccia «vai in fondo» di Telegram X (Titan, 23/11/2026). [attach] lo
     * rilegge.
     */
    private var hiddenForDriving = false

    private fun applyDrivingVisibility() {
        val visibility = if (hiddenForDriving) View.GONE else View.VISIBLE
        mascotWin?.visibility = visibility
        grip?.visibility = visibility
    }

    /**
     * Ritorno a parcheggiata: via il fuoco, via lo scrim, via il fumetto.
     *
     * Quello che **non** si butta è il testo già scritto nel campo. Una frase a
     * metà è lavoro dell'utente, e ritrovarla al tocco dopo costa meno che
     * riscriverla; il timer di inattività, del resto, non scatta nemmeno
     * finché c'è del testo lì dentro (v. `armHold`).
     */
    private fun collapse() {
        val ctx = appContext ?: return
        main.removeCallbacks(holdRunnable)
        if (!expanded) return
        hideKeyboard(ctx)
        expanded = false
        applyHerParams(chat = false)
        // La tastiera alzata adesso è la sua, che sta per scendere: non è
        // una ragione per restare in alto. Se dopo se ne alza un'altra, lo
        // dice [onKeyboardTop].
        keyboardTop = null
        lastPillTopPx = -1
        scrim?.visibility = View.GONE
        inputRow?.visibility = View.GONE
        // Chiudere è un gesto, e vale come «ho finito»: la conversazione se ne
        // va con la finestra, e la prossima apertura riparte da zero.
        clearHistory()
        cancelTimeout()
        waitingForReply = false
        stopBreathing()
        syncFace()

        applyStage(STAGE_ASLEEP, WindowManager.LayoutParams.SOFT_INPUT_STATE_UNSPECIFIED)
        // Torna al bordo **scivolando**, com'è uscita: stessa curva e stessa
        // durata dell'uscita, dentro lo stesso palco fermo. La maniglia la
        // raggiunge a fine corsa (`slideTo` → `placeColumn` → `syncGrip`).
        slideTo(ctx, parkX(ctx), parkTop(ctx))
        Log.i(TAG, "Floating mascot collapsed")
    }

    // ------------------------------------------------------------------ //
    // Le view                                                             //
    // ------------------------------------------------------------------ //

    @SuppressLint("ClickableViewAccessibility", "SetTextI18n")
    private fun buildViews(ctx: Context): FrameLayout {
        val container = object : FrameLayout(ctx) {
            /** Indietro chiude la chat invece di cadere nel vuoto. Arriva qui
             *  solo quando la finestra ha il fuoco, cioè esattamente quando c'è
             *  qualcosa da chiudere. */
            override fun dispatchKeyEvent(event: KeyEvent): Boolean {
                if (event.keyCode == KeyEvent.KEYCODE_BACK &&
                    event.action == KeyEvent.ACTION_UP && expanded
                ) {
                    collapse()
                    return true
                }
                return super.dispatchKeyEvent(event)
            }

            /** Lo stesso Indietro, per i sistemi che non mandano più il tasto.
             *
             *  Con `targetSdk` 36, da Android 16 il gesto indietro non arriva
             *  come `KEYCODE_BACK`: chi vuole sentirlo registra una callback
             *  sul dispatcher della finestra. Registrata finché la view è
             *  attaccata: senza chat aperta la finestra non ha il fuoco, e
             *  l'Indietro non passa di qui. */
            private var backCallback: Any? = null

            override fun onAttachedToWindow() {
                super.onAttachedToWindow()
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    val callback = OnBackInvokedCallback { if (expanded) collapse() }
                    findOnBackInvokedDispatcher()?.registerOnBackInvokedCallback(
                        OnBackInvokedDispatcher.PRIORITY_DEFAULT, callback
                    )
                    backCallback = callback
                }
            }

            override fun onDetachedFromWindow() {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    (backCallback as? OnBackInvokedCallback)?.let {
                        findOnBackInvokedDispatcher()?.unregisterOnBackInvokedCallback(it)
                    }
                }
                backCallback = null
                super.onDetachedFromWindow()
            }

            /** Il momento in cui il fuoco c'è **davvero**.
             *
             *  Togliere `FLAG_NOT_FOCUSABLE` non lo consegna all'istante, e
             *  chiederlo prima di qui lasciava la tastiera chiusa con il
             *  cursore che lampeggiava (misurato: `mCurrentFocus=null` a
             *  finestra già focusable). */
            override fun onWindowFocusChanged(hasWindowFocus: Boolean) {
                super.onWindowFocusChanged(hasWindowFocus)
                if (hasWindowFocus && expanded) focusTheField(ctx)
            }
        }

        // Un velo, non un blackout: v. [scrimFor], che lo veste anche per la
        // sfocatura che Android dà o non dà.
        val dim = View(ctx).apply {
            background = scrimFor(blurOn)
            visibility = View.GONE
            setOnClickListener { collapse() }
        }
        container.addView(dim, FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT
        ))
        scrim = dim

        // La conversazione non vive più qui: sta dentro il composer, che è una
        // colonna sola (lista, lo spazio in cui lei sta, pillola) ancorata in
        // basso — v. [buildInputRow]. Tenerla qui, ancorata alla sua testa,
        // voleva dire due contabilità della stessa `y`: quella del fumetto e
        // quella di lei.
        val side = mascotSize(ctx)

        // Nel palco ci sta **solo l'arte del volo**, e solo mentre vola.
        //
        // La mascotte ferma vive nella sua finestra ([buildMascotWindow]), non
        // qui, per una ragione di sistema: un overlay non fidato con
        // `FLAG_NOT_TOUCHABLE` viene tappato da Android a 0,8 di opacità (protezione anti-tapjacking, si legge in
        // `dumpsys` come `alpha=0.8`), e il palco da fermo *deve* essere
        // `NOT_TOUCHABLE` o si mangerebbe ogni tocco del telefono. Disegnarla
        // là vorrebbe dire una Jenny semitrasparente, sempre.
        //
        // In volo il problema non c'è: l'arena è la maniglia, il palco può
        // essere toccabile (nessuno lo raggiunge, la maniglia gli sta sopra) e
        // quindi opaco. E a schermo intero l'oscillazione non viene ritagliata.
        // `flightArt`, non `flight`: la proprietà [flight] è il *volo*, e una
        // locale con quel nome la ombreggiava dentro il listener degli insets
        // — dove `flight == null` diventava «sempre falso» (una ImageView non
        // è mai null) e la mascotte non seguiva più la tastiera. Trovato dal
        // compilatore, non da un occhio.
        val art = ImageView(ctx).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            visibility = View.GONE
        }
        container.addView(art, FrameLayout.LayoutParams(side, side).apply {
            gravity = Gravity.TOP or Gravity.START
        })
        flightArt = art

        container.addView(buildInputRow(ctx), FrameLayout.LayoutParams(
            FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT
        ).apply { gravity = Gravity.BOTTOM })

        // La tastiera sopra il campo, invece che sotto.
        //
        // `SOFT_INPUT_ADJUST_RESIZE` da solo non basta più: è deprecato da API
        // 30 e su Android recenti una finestra overlay può non essere
        // ridimensionata affatto: il campo resterebbe **dietro** la tastiera,
        // cioè invisibile proprio mentre ci si scrive. Qui si legge l'inset
        // dell'IME e lo si trasforma in padding del campo, che è la strada che
        // non dipende da quel flag.
        //
        // Gli insets arrivano solo mentre la finestra ha il fuoco (cioè in
        // CHAT), ed è esattamente quando servono: parcheggiata non c'è nessuna
        // tastiera da schivare. Il ramo pre-R non tenta ripieghi — là
        // `ADJUST_RESIZE` è ancora onorato.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            container.setOnApplyWindowInsetsListener { _, insets ->
                val ime = insets.getInsets(WindowInsets.Type.ime()).bottom
                val bars = insets.getInsets(WindowInsets.Type.systemBars()).bottom
                val bottom = max(ime, bars)
                inputRow?.let {
                    // **Solo il fondo.** Gli altri tre lati sono geometria
                    // della pillola, e questo listener scatta nell'istante in
                    // cui la finestra prende il fuoco — cioè subito dopo
                    // `applyPill`. Riscrivendo tutti e quattro (com'era) la
                    // cancellava un frame dopo che era stata calcolata.
                    it.setPadding(
                        it.paddingLeft,
                        it.paddingTop,
                        it.paddingRight,
                        dp(ctx, COMPOSER_PAD_BOTTOM_DP) + bottom,
                    )
                }
                syncListCap(ctx)
                if (bottom != chatBottomInsetPx) {
                    // La pillola è salita sopra la tastiera: lei ci sta in
                    // piedi sopra, quindi sale con lei — o resterebbe dietro
                    // la tastiera. `post`, perché `parkTop` legge dove la
                    // pillola *è*, e il padding nuovo si vede solo dopo il
                    // layout che questo stesso passaggio sta per fare.
                    chatBottomInsetPx = bottom
                    inputRow?.post {
                        if (expanded && flight == null) {
                            slideTo(ctx, parkX(ctx, out = true), parkTop(ctx))
                        }
                    }
                }
                insets
            }
        }

        syncFace()
        return container
    }

    /**
     * La maniglia: il riquadro che si tocca. **Lei non ci vive**: sta nella
     * finestra sotto ([buildMascotWindow]), e questa è una `View` vuota e
     * trasparente sopra di lei: da parcheggiata la striscia al bordo, in chat
     * grande quanto lo sprite ([gripRect]).
     *
     * Esiste per poter cambiare taglia senza che si veda: al `DOWN` diventa
     * l'arena a schermo intero ([openArena]), a fine gesto torna piccola
     * ([restGrip]). Ridimensionare la finestra di lei, invece, si vedrebbe.
     */
    @SuppressLint("ClickableViewAccessibility")
    private fun buildGrip(ctx: Context): View {
        val handle = View(ctx)
        bindTouch(ctx, handle)
        // **Fuori dalla zona del gesto «indietro».** Parcheggiata sporge dal
        // bordo per poco meno di metà quadrato: quel che resta visibile sta
        // tutto nella fascia in cui Android legge uno swipe come *back*, e
        // senza esclusione il sistema si prende il gesto al primo movimento.
        //
        // Sulla maniglia, non sulla finestra di lei, dove stava fino al
        // 26/09/2026 senza effetto: `DisplayContent.calculateSystemGestureExclusion`
        // (AOSP) scorre le finestre dall'alto e a ciascuna conta l'esclusione
        // solo dentro la sua area toccabile **non ancora coperta** da quelle
        // sopra. La maniglia le sta sopra, toccabile e grande uguale: all'altra
        // non restava niente. In arena (schermo intero, durante il volo) non
        // si esclude nulla: coprirebbe tutto il bordo. Da parcheggiata la
        // maniglia è la striscia ([gripRect]), ed è proprio lì che lo swipe
        // verso l'interno è suo e non «indietro».
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            handle.addOnLayoutChangeListener { v, _, _, _, _, _, _, _, _ ->
                val arena = gripParams?.width == WindowManager.LayoutParams.MATCH_PARENT
                v.systemGestureExclusionRects =
                    if (arena) emptyList() else listOf(android.graphics.Rect(0, 0, v.width, v.height))
            }
        }
        return handle
    }

    /**
     * La finestra di lei: i due livelli dell'arte, e niente altro.
     *
     * **Non si ridimensiona mai per un gesto o un cambio di stato** — solo
     * quando cambia la taglia in Impostazioni ([applyMascotSize], mai in
     * volo). È la regola che tiene in piedi tutto il resto: dove sta a schermo è la `x/y` di questa finestra, punto, quindi
     * non esiste un fotogramma in cui due contabilità divergono. Il volo non
     * la fa crescere — per quello c'è la maniglia, che è trasparente — e la
     * scivolata fra gli ancoraggi muove lei, non un figlio dentro di lei.
     *
     * In chat è **toccabile** anche se non riceve i tocchi (glieli prende la
     * maniglia, che le sta sopra): un overlay non fidato con
     * `FLAG_NOT_TOUCHABLE` lo paga in opacità — Android lo tappa a 0,8 contro
     * il tapjacking. Da parcheggiata quel prezzo si paga apposta, dal
     * 12/12/2026: è ciò che lascia passare all'app sotto i tocchi che cadono su
     * di lei ([herParams], [PARKED_ALPHA]).
     */
    private fun buildMascotWindow(ctx: Context): FrameLayout {
        val side = mascotSize(ctx)
        val box = FrameLayout(ctx)
        val body = ImageView(ctx).apply { scaleType = ImageView.ScaleType.FIT_CENTER }
        val face = ImageView(ctx).apply { scaleType = ImageView.ScaleType.FIT_CENTER }
        box.addView(body, FrameLayout.LayoutParams(side, side))
        box.addView(face, FrameLayout.LayoutParams(side, side))
        mascotBody = body
        mascotFace = face
        column = box
        // L'esclusione dal gesto «indietro» non sta qui: v. [buildGrip].
        return box
    }

    /** La maniglia si muove: **la finestra**, non il contenuto. Dentro è grande
     *  quanto lei, quindi una traslazione del riquadro verrebbe ritagliata. */
    private fun moveGrip(left: Int, top: Int) {
        val wm = windowManager ?: return
        // Lei e la maniglia sono la stessa cosa in due strati: si spostano
        // insieme, o il dito finisce per cercarla dove non è più.
        mascotWinParams?.let { lp ->
            if (lp.x != left || lp.y != top) {
                lp.x = left
                lp.y = top
                mascotWin?.let {
                    try {
                        wm.updateViewLayout(it, lp)
                    } catch (e: Exception) {
                        Log.i(TAG, "Could not move her: ${e.javaClass.simpleName}")
                    }
                }
            }
        }
        val view = grip ?: return
        val lp = gripParams ?: return
        if (lp.width == WindowManager.LayoutParams.MATCH_PARENT) return  // in arena non la segue
        val ctx = appContext ?: return
        val (x, y, w, h) = gripRect(ctx, left, top)
        if (lp.x == x && lp.y == y && lp.width == w && lp.height == h) return
        lp.x = x
        lp.y = y
        lp.width = w
        lp.height = h
        try {
            wm.updateViewLayout(view, lp)
        } catch (e: Exception) {
            Log.i(TAG, "Could not move the grip: ${e.javaClass.simpleName}")
        }
    }

    /**
     * Il composer: **una pillola corta, centrata, su cui lei sta in piedi.**
     *
     * La prima versione era un `EditText` nudo su una banda scura, e sul
     * telefono si leggeva come una cosa rotta. La seconda aveva bordo e
     * bottone, ma il bottone stava **fuori**. La terza l'aveva messo dentro,
     * ma la barra era rimasta edge-to-edge — 12:1, si leggeva come un toast di
     * sistema — e la quarta ci aveva attaccato un beccuccio da 20 dp su un
     * bordo da 1300 px, che il clamp spingeva via da sotto di lei: un glitch,
     * non un fumetto.
     *
     * Ora è una pillola larga [PILL_WIDTH_RATIO] dello schermo e centrata,
     * come la barra di Claude o di Spotlight; il legame con lei non è un
     * triangolo ma la posizione: [parkX] la mette **in piedi sul cap** dal
     * suo lato e [parkTop] le tiene i piedi a [FEET_GAP_DP] dal bordo alto,
     * anche quando il testo va a capo e la pillola cresce. Tre piani invece di
     * tre viola uguali: l'ombra sotto, il bordo che vira all'accento appena
     * c'è testo, la pallina che si accende dello stesso accento.
     */
    private fun buildInputRow(ctx: Context): View {
        val row = LinearLayout(ctx).apply {
            // **Verticale**: lista, lo spazio in cui lei sta, pillola. Ancorata
            // in basso, quindi la conversazione cresce verso l'alto e la
            // pillola non si muove di un pixel quando arriva un messaggio.
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL or Gravity.BOTTOM
            setPadding(0, dp(ctx, COMPOSER_PAD_TOP_DP), 0, dp(ctx, COMPOSER_PAD_BOTTOM_DP))
            // L'ombra della pillola cade nel padding, e questo glielo permette.
            //
            // **`clipChildren = false` no**, per quanto sembri la coppia
            // naturale: toglie il ritaglio a *tutta* la discendenza, e la
            // lista è una `ScrollView` — che senza ritaglio disegna le bolle
            // fuori dal suo riquadro, addosso a lei e sopra la pillola.
            // Misurato sul Titan 2 il 18/09: l'ultima bolla finiva 180 px
            // sotto il fondo della lista.
            clipToPadding = false
            visibility = View.GONE
        }
        // La barra: il bordo tondo è suo, non del campo. È tutta la differenza
        // fra «un campo e un bottone» e «una cosa in cui si scrive e si manda».
        val bar = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            // Fino a quattro righe il campo cresce verso l'alto e il tasto
            // resta in fondo, dove il pollice l'ha lasciato.
            gravity = Gravity.BOTTOM
            // ...**e questa riga è quella che glielo permette.** Una
            // `LinearLayout` orizzontale allinea i figli per la linea di base
            // del testo, non per il bordo, e lo fa di default: la freccia
            // finiva incollata alla *prima* riga del campo, cioè in cima, mezza
            // tagliata fuori dalla barra. Con tre righe scritte si vede subito;
            // con una riga sola le due regole danno lo stesso risultato, ed è
            // il motivo per cui un difetto così si scopre tardi.
            isBaselineAligned = false
            val pad = dp(ctx, BAR_PAD_DP)
            setPadding(dp(ctx, BAR_TEXT_PAD_DP), pad, pad, pad)
            background = barBackground(ctx)
            elevation = dp(ctx, PILL_ELEVATION_DP).toFloat()
            // Lei sta in piedi sulla pillola, quindi la segue: v. [followPill].
            viewTreeObserver.addOnGlobalLayoutListener { followPill(ctx) }
        }
        val field = EditText(ctx).apply {
            hint = ctx.getString(R.string.floating_input_hint)
            // Il fondo ce l'ha la barra: due sfondi tondi uno dentro l'altro si
            // vedono, e male.
            background = null
            setTextColor(palette.text)
            setHintTextColor(palette.hint)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            gravity = Gravity.CENTER_VERTICAL
            // Alto quanto il tasto: a una riga sola i due si allineano da sé,
            // senza padding calcolati a mano che sbagliano di un dp.
            minHeight = dp(ctx, SEND_DP)
            setPadding(0, 0, dp(ctx, 8), 0)
            maxLines = 4
            setSingleLine(false)
            imeOptions = EditorInfo.IME_ACTION_SEND
            isFocusableInTouchMode = true
            setOnEditorActionListener { _, actionId, _ ->
                if (actionId == EditorInfo.IME_ACTION_SEND) {
                    send()
                    true
                } else {
                    false
                }
            }
            // Chi sta scrivendo non è un utente assente: il timer di chiusura
            // si riarma a ogni carattere. Un collapse a metà frase è la peggior
            // cosa che questa finestra possa fare.
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) = Unit
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) = Unit
                override fun afterTextChanged(s: Editable?) {
                    armHold()
                    syncSend()
                }
            })
        }
        bar.addView(field, LinearLayout.LayoutParams(
            0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f
        ))

        val button = ImageView(ctx).apply {
            setImageDrawable(arrowIcon(ctx))
            scaleType = ImageView.ScaleType.FIT_CENTER
            contentDescription = ctx.getString(R.string.floating_send)
            setOnClickListener { send() }
        }
        val side = dp(ctx, SEND_DP)
        bar.addView(button, LinearLayout.LayoutParams(side, side))

        // La lista delle bolle. Il padding è dove cadono le loro ombre: la
        // `ScrollView` ritaglia (le deve ritagliare, o la sfumatura del bordo
        // alto non avrebbe senso), quindi lo spazio glielo si dà dentro.
        val list = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            val pad = dp(ctx, LIST_PAD_DP)
            setPadding(pad, pad, pad, pad)
            // Le ombre delle bolle cadono qui dentro: il padding è lo spazio,
            // questa riga è il permesso di disegnarci.
            clipToPadding = false
        }
        val fade = dp(ctx, LIST_FADE_DP)
        val scroll = CappedScrollView(ctx).apply {
            addView(list, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
            ))
            isVerticalScrollBarEnabled = false
            overScrollMode = View.OVER_SCROLL_IF_CONTENT_SCROLLS
        }
        // Il velo: una `View` sorella, disegnata dopo, quindi davanti. Un
        // taglio netto sopra l'app di qualcun altro sembra un difetto di
        // rendering; questo dice «c'è dell'altro sopra» e basta.
        val veil = View(ctx).apply {
            background = GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                intArrayOf(Color.BLACK, Color.TRANSPARENT),
            )
            alpha = 0f
        }
        val frame = FrameLayout(ctx).apply {
            addView(scroll, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
            ))
            addView(veil, FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, fade
            ).apply { gravity = Gravity.TOP })
        }
        scroll.setOnScrollChangeListener { _, _, y, _, _ -> syncVeil(y) }
        row.addView(frame, LinearLayout.LayoutParams(
            listWidth(ctx), LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        // Il riquadro vuoto in cui lei sta in piedi. Vuoto davvero: lei è in
        // un'altra finestra, e questo serve solo a non farle scrivere addosso.
        val standView = View(ctx)
        row.addView(standView, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, dp(ctx, CHIP_GAP_DP)
        ))

        row.addView(bar, LinearLayout.LayoutParams(
            pillWidth(ctx), LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        input = field
        sendButton = button
        inputBar = bar
        inputRow = row
        historyScroll = scroll
        historyList = list
        historyVeil = veil
        stand = standView
        openChip = buildChip(ctx)
        renderHistory()
        // Il testo sopravvive a un collapse (v. `collapse`): il tasto può
        // nascere già acceso, e deve nascere come lo si è lasciato.
        syncSend(bloom = false)
        return row
    }

    /**
     * Il tasto si accende quando c'è qualcosa da mandare.
     *
     * La pallina c'è sempre: da spenta è del colore dei bordi (`--border-strong`)
     * al 60%, appena visibile — dice «questo è il tasto» senza gridarlo. Alla
     * prima lettera fiorisce in `--accent` con la stessa molla (`sendEnable`)
     * del composer in chat, e *solo* alla prima: [sendLit] tiene il conto, o la
     * freccia rimbalzerebbe a ogni carattere. Con lei si accende anche il
     * bordo della pillola (v. [strokeColor]).
     *
     * La prima versione lasciava la freccia nuda quando la barra era vuota:
     * senza cerchio, letta come un simbolo abbandonato in mezzo alla riga.
     */
    private fun syncSend(bloom: Boolean = true) {
        val button = sendButton ?: return
        val lit = !(input?.text?.toString()?.trim()).isNullOrEmpty()
        val changed = lit != sendLit
        sendLit = lit
        button.isEnabled = lit
        // `SRC_IN`, non il tint: la freccia è un Drawable disegnato a mano, e
        // il filtro colora i suoi pixel tenendone l'antialias.
        button.setColorFilter(
            if (lit) palette.onAccent else faded(palette.text, 0.55f),
            PorterDuff.Mode.SRC_IN,
        )
        button.background = GradientDrawable().apply {
            setColor(if (lit) palette.accent else faded(palette.border, 0.6f))
            shape = GradientDrawable.OVAL
        }
        appContext?.let { ctx ->
            (inputBar?.background as? GradientDrawable)?.setStroke(dp(ctx, 1), strokeColor())
        }
        if (lit && changed && bloom) {
            button.scaleX = 0.85f
            button.scaleY = 0.85f
            button.animate()
                .scaleX(1f).scaleY(1f)
                .setDuration(SEND_BLOOM_MS)
                .setInterpolator(OvershootInterpolator(1.6f))
                .start()
        }
    }

    /**
     * Il fondo della pillola: `--surface` dietro, il bordo attorno.
     *
     * La stessa pillola di `.compose-pill`, con in più il velo che tutte le
     * superfici di questa finestra portano: galleggiano sopra l'app di
     * qualcun altro, e un filo di trasparenza dice che non sono sue.
     */
    private fun barBackground(ctx: Context): GradientDrawable = GradientDrawable().apply {
        setColor(veiled(palette.surface))
        cornerRadius = dp(ctx, BAR_RADIUS_DP).toFloat()
        setStroke(dp(ctx, 1), strokeColor())
    }

    /**
     * Il bordo della pillola: `--border-strong` a vuoto, e appena c'è testo
     * vira per metà verso `--accent`.
     *
     * È il `focus-within` di `.compose-pill`, ma legato al testo e non al
     * fuoco: qui il fuoco c'è sempre, finché la chat è aperta, e un bordo
     * sempre acceso non direbbe niente.
     */
    private fun strokeColor(): Int =
        if (sendLit) blend(palette.accent, palette.border, 0.55f) else palette.border

    /**
     * Un'icona **disegnata**: un tratto tondo dentro una griglia di 14 unità,
     * centrata nei bounds.
     *
     * Le due che servono qui — la freccia d'invio e il quadrato del chip — non
     * esistono come risorsa e non vale la pena importare una libreria per due
     * path. Prima erano glifi di testo (`↑`): sottili, con la punta da
     * carattere, e seduti sulla linea di base invece che al centro del disco.
     * Un'icona fatta con un carattere si vede sempre.
     *
     * Il colore lo dà `setColorFilter` da fuori (v. [syncSend]): qui la
     * vernice è bianca piena, così il filtro ha una forma opaca da colorare.
     */
    private fun strokeIcon(
        ctx: Context,
        sizeDp: Int,
        strokeDp: Float,
        build: (Path, Float) -> Unit,
    ): Drawable {
        val stroke = dpf(ctx, strokeDp)
        val unit = dp(ctx, sizeDp) / 14f
        return object : Drawable() {
            private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.WHITE
                style = Paint.Style.STROKE
                strokeWidth = stroke
                strokeCap = Paint.Cap.ROUND
                strokeJoin = Paint.Join.ROUND
            }
            override fun draw(canvas: Canvas) {
                val b = bounds
                if (b.isEmpty) return
                val path = Path().also { build(it, unit) }
                canvas.save()
                canvas.translate(
                    b.exactCenterX() - 7f * unit,
                    b.exactCenterY() - 7f * unit,
                )
                canvas.drawPath(path, paint)
                canvas.restore()
            }
            override fun setAlpha(a: Int) { paint.alpha = a }
            override fun setColorFilter(c: ColorFilter?) { paint.colorFilter = c }
            @Deprecated("Deprecated in Java")
            override fun getOpacity() = PixelFormat.TRANSLUCENT
        }
    }

    /** La freccia d'invio: un'asta e due bracci, tratto 2 dp. */
    private fun arrowIcon(ctx: Context): Drawable =
        strokeIcon(ctx, SEND_ICON_DP, 2f) { path, u ->
            path.moveTo(7f * u, 13f * u)
            path.lineTo(7f * u, 1f * u)
            path.moveTo(1.5f * u, 6.5f * u)
            path.lineTo(7f * u, 1f * u)
            path.lineTo(12.5f * u, 6.5f * u)
        }

    /** Il quadrato con la freccia che esce: «questo porta fuori di qui». */
    private fun openIcon(ctx: Context): Drawable =
        strokeIcon(ctx, CHIP_ICON_DP, 1.5f) { path, u ->
            // Il riquadro aperto nell'angolo da cui esce la freccia.
            path.moveTo(7f * u, 2f * u)
            path.lineTo(2f * u, 2f * u)
            path.lineTo(2f * u, 12f * u)
            path.lineTo(12f * u, 12f * u)
            path.lineTo(12f * u, 7f * u)
            // ...e la freccia, in diagonale.
            path.moveTo(8.5f * u, 1.5f * u)
            path.lineTo(12.5f * u, 1.5f * u)
            path.lineTo(12.5f * u, 5.5f * u)
            path.moveTo(12.5f * u, 1.5f * u)
            path.lineTo(7f * u, 7f * u)
        }

    /** Quanto è larga la pillola, in px: [PILL_WIDTH_RATIO] dello schermo. */
    private fun pillWidth(ctx: Context): Int = (screenWidth(ctx) * PILL_WIDTH_RATIO).toInt()

    /** ...e quanto è larga la lista: quasi tutto lo schermo. Le due misure
     *  sono diverse di proposito — v. [LIST_EDGE_DP]. */
    private fun listWidth(ctx: Context): Int = screenWidth(ctx) - 2 * dp(ctx, LIST_EDGE_DP)

    /**
     * Sistema la pillola: larga [pillWidth] e centrata dal row, col fondo del
     * tema corrente e il bordo nello stato giusto.
     *
     * Va chiamata **prima** di far comparire il row, così l'utente non vede
     * per un frame la geometria vecchia; e di nuovo quando la palette cambia
     * — v. [applyPalette].
     */
    private fun applyPill(ctx: Context) {
        val bar = inputBar ?: return
        (bar.layoutParams as? LinearLayout.LayoutParams)?.let {
            val w = pillWidth(ctx)
            if (it.width != w) {
                it.width = w
                bar.layoutParams = it
            }
        }
        (historyScroll?.parent as? View)?.let { frame ->
            (frame.layoutParams as? LinearLayout.LayoutParams)?.let {
                val w = listWidth(ctx)
                if (it.width != w) {
                    it.width = w
                    frame.layoutParams = it
                }
            }
        }
        bar.background = barBackground(ctx)
        syncSend(bloom = false)
        renderHistory()
    }

    // ------------------------------------------------------------------ //
    // La conversazione                                                    //
    // ------------------------------------------------------------------ //

    /**
     * Aggiunge una riga e ridisegna.
     *
     * La potatura tiene le ultime [HISTORY_MAX_TURNS] coppie: due bolle per
     * scambio. Cadono dalla testa, che è il posto giusto — quello che si vuole
     * vedere è sempre il fondo.
     */
    private fun appendLine(mine: Boolean, text: String) {
        // **A finestra chiusa non entra niente**, e vale per tutti e tre i
        // chiamanti. I due percorsi d'errore arrivano da una callback che
        // nessuno annulla: consegna fallita mentre la si lancia via, e la
        // riga finiva in una conversazione appena azzerata — per ricomparire
        // alla prossima apertura, che invece deve essere vuota.
        if (!expanded) return
        val clean = text.trim()
        if (clean.isEmpty()) return
        history.add(Line(mine, clean))
        while (history.size > HISTORY_MAX_TURNS * 2) history.removeAt(0)
        renderHistory()
        // Dopo il layout, non durante: prima di misurare non si sa dove sia il
        // fondo.
        historyScroll?.post {
            historyScroll?.fullScroll(View.FOCUS_DOWN)
            syncVeil(historyScroll?.scrollY ?: 0)
        }
    }

    /** L'opacità del velo: piena quando sopra c'è almeno una fascia intera di
     *  conversazione, zero quando la lista è in cima e non c'è niente da dire. */
    private fun syncVeil(scrollY: Int) {
        val ctx = appContext ?: return
        val veil = historyVeil ?: return
        val fade = dp(ctx, LIST_FADE_DP).toFloat()
        veil.alpha = if (fade <= 0f) 0f else (scrollY / fade).coerceIn(0f, 1f)
    }

    /**
     * Azzera la conversazione. **La chiama solo una chiusura voluta.**
     *
     * Non c'è nessun timer che ci arriva: finché ci sono bolle, [armHold] non
     * arma niente. Chiudere è un gesto — un tocco fuori, Indietro, o lanciarla
     * via — e il gesto vale come «ho finito». Alla riapertura si riparte da
     * zero, che è la regola della finestra: la conversazione che dura è quella
     * dell'app.
     */
    private fun clearHistory() {
        if (history.isEmpty()) return
        history.clear()
        renderHistory()
    }

    /** Ricostruisce le bolle dal modello. È l'unico posto che tocca le view
     *  della lista: un cambio di tema ripassa di qui. */
    private fun renderHistory() {
        val ctx = appContext ?: return
        val list = historyList ?: return
        val chip = openChip ?: return
        list.removeAllViews()
        styleChip(ctx, chip)
        list.addView(chip, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT,
        ).apply { gravity = Gravity.CENTER_HORIZONTAL })
        for (line in history) {
            val view = bubbleView(ctx, line)
            // I lati della chat dell'app: il tuo a destra, il suo a sinistra.
            // Erano al contrario, per stare vicino a lei che è sempre a destra,
            // e le due chat si leggevano in due modi opposti.
            list.addView(view, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                gravity = if (line.mine) Gravity.END else Gravity.START
                topMargin = dp(ctx, BUBBLE_GAP_DP)
            })
        }
        syncVeil(historyScroll?.scrollY ?: 0)
        stand?.let { view ->
            val h = standHeight(ctx)
            if (view.layoutParams.height != h) {
                view.layoutParams = view.layoutParams.apply { height = h }
            }
        }
        syncListCap(ctx)
    }

    /**
     * Il renderer markdown delle sue bolle, costruito una volta per palette.
     *
     * Le bolle mostravano il **sorgente** — `1. Scegli **una** cosa` — mentre
     * la WebUI renderizza: la stessa risposta si leggeva in due modi a seconda
     * di dove la guardavi. Qui c'è lo stesso GFM che `marked` fa in chat, meno
     * le tre cose che in una bolla non esistono (colori della sintassi,
     * formule, diagrammi): per quelle c'è il tasto «Continua su app».
     */
    private fun markdownRenderer(ctx: Context): Markwon = markdown ?: Markwon.builder(ctx)
        // **Il `breaks: true` della chat.** Senza, le sue liste scritte a righe
        // singole si fondono in un paragrafo solo: è la differenza più visibile
        // fra le due viste, non un dettaglio di resa.
        .usePlugin(SoftBreakAddsNewLinePlugin.create())
        // Il pezzo GFM che CommonMark non ha, ed è quello che il modello scrive
        // davvero.
        .usePlugin(StrikethroughPlugin.create())
        .usePlugin(TaskListPlugin.create(palette.accent, palette.border, palette.onAccent))
        .usePlugin(
            TablePlugin.create(
                TableTheme.buildWithDefaults(ctx)
                    .tableBorderColor(palette.border)
                    .tableBorderWidth(dp(ctx, 1))
                    .tableCellPadding(dp(ctx, 4))
                    .tableHeaderRowBackgroundColor(faded(palette.border, 0.5f))
                    .tableOddRowBackgroundColor(faded(palette.border, 0.25f))
                    .build()
            )
        )
        // **Non `Linkify.ALL`**: quello trasforma anche numeri e indirizzi, e
        // un promemoria con un orario dentro diventerebbe un link al telefono.
        .usePlugin(LinkifyPlugin.create(Linkify.WEB_URLS or Linkify.EMAIL_ADDRESSES))
        // L'HTML grezzo che il modello a volte emette. Qui non c'è la superficie
        // XSS della WebUI — in una `TextView` non gira niente, ed è il motivo
        // per cui là serve DOMPurify e qui no: i tag che non conosce li ignora.
        .usePlugin(HtmlPlugin.create())
        .usePlugin(object : AbstractMarkwonPlugin() {
            override fun configureTheme(builder: MarkwonTheme.Builder) {
                builder
                    .codeTextColor(palette.text)
                    .codeBackgroundColor(faded(palette.border, 0.5f))
                    .codeBlockTextColor(palette.text)
                    .codeBlockBackgroundColor(faded(palette.border, 0.35f))
                    .codeBlockMargin(dp(ctx, 8))
                    .blockQuoteColor(palette.accent)
                    .blockQuoteWidth(dp(ctx, 3))
                    .bulletWidth(dp(ctx, 4))
                    .headingBreakColor(palette.border)
                    .thematicBreakColor(palette.border)
                    .linkColor(palette.accent)
            }

            override fun configureConfiguration(builder: MarkwonConfiguration.Builder) {
                builder.linkResolver { _, link -> openLink(ctx, link) }
            }
        })
        .build()
        .also { markdown = it }

    /**
     * Apre un link toccato in una bolla.
     *
     * Il `LinkResolverDef` di Markwon farebbe `startActivity` con il contesto
     * che gli si dà, e qui è quello **applicativo**: senza
     * `FLAG_ACTIVITY_NEW_TASK` l'apertura solleva. E la finestra si chiude
     * prima, come fa già [openChat]: lasciare l'overlay sopra il browser che si
     * è appena chiesto di aprire non ha senso.
     *
     * Lo schema si controlla **prima di chiudere**: un link rifiutato non deve
     * nemmeno far sparire la conversazione. V. [LINK_SCHEMES].
     */
    private fun openLink(ctx: Context, url: String) {
        val uri = Uri.parse(url)
        val scheme = uri.scheme?.lowercase()
        if (scheme !in LINK_SCHEMES) {
            Log.i(TAG, "Floating link refused (scheme=$scheme)")
            return
        }
        collapse()
        try {
            ctx.startActivity(
                Intent(Intent.ACTION_VIEW, uri)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
        } catch (e: Exception) {
            Log.i(TAG, "Could not open the link: ${e.javaClass.simpleName}")
        }
    }

    /** Una bolla: il fondo, l'angolo stretto dal lato di chi parla, il testo. */
    private fun bubbleView(ctx: Context, line: Line): TextView {
        val style = userBubble
        // L'ombra piena e sfalsata si disegna dentro la view, accanto alla
        // bolla: il padding le fa posto dal suo lato.
        val hard = style.shadow?.takeIf { line.mine && it.blur == 0f }
        val dx = hard?.let { dpf(ctx, it.dx).toInt() } ?: 0
        val dy = hard?.let { dpf(ctx, it.dy).toInt() } ?: 0
        return TextView(ctx).apply {
            setTextSize(TypedValue.COMPLEX_UNIT_SP, BUBBLE_TEXT_SP)
            setLineSpacing(0f, lineEm(if (line.mine) BUBBLE_MINE_LINE_EM else BUBBLE_LINE_EM))
            setTextColor(if (line.mine) style.text else palette.text)
            maxWidth = (listWidth(ctx) * BUBBLE_MAX_RATIO).toInt()
            setPadding(
                dp(ctx, 13) + max(-dx, 0), dp(ctx, 9) + max(-dy, 0),
                dp(ctx, 13) + max(dx, 0), dp(ctx, 9) + max(dy, 0),
            )
            background = lineBackground(ctx, line, hard, dx, dy)
            // Sopra un'altra app ogni bolla si stacca dal fondo, come la
            // pillola. L'ombra del tema prende il suo posto: quella piena è
            // già disegnata, l'alone tinge l'ombra di sistema del suo colore.
            val glow = style.shadow?.takeIf { line.mine && it.blur > 0f }
            elevation = when {
                hard != null -> 0f
                glow != null -> max(dpf(ctx, glow.blur / 2f), dp(ctx, BUBBLE_ELEVATION_DP).toFloat())
                else -> dp(ctx, BUBBLE_ELEVATION_DP).toFloat()
            }
            if (glow != null && Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                outlineSpotShadowColor = glow.color
                outlineAmbientShadowColor = glow.color
            }
            // **Il markdown è solo suo.** Quello che l'utente ha scritto si
            // mostra com'è scritto: se ha digitato `*ciao*` intendeva gli
            // asterischi. È anche quel che fa la SPA, che riempie la bolla
            // utente con `textContent` e la sua con `renderMarkdown`.
            //
            // Ultimo, dopo i colori: `setMarkdown` scrive il testo e attacca il
            // movement method dei link.
            //
            // **In un `try`.** La conversazione si ridisegna tutta a ogni
            // risposta: un testo che fa sollevare Markwon (o un plugin) non
            // romperebbe una bolla, ma ogni render da lì in poi, finché quella
            // riga resta nella storia. Il ripiego è il testo com'è scritto —
            // lo stesso che la bolla mostrava prima del markdown. `Throwable`
            // perché il parser scende per ricorsione: un annidamento profondo
            // (mille `>` di fila) è uno `StackOverflowError`, non un'eccezione.
            if (line.mine) {
                text = line.text
            } else {
                try {
                    markdownRenderer(ctx).setMarkdown(this, line.text)
                } catch (e: Throwable) {
                    Log.w(TAG, "Markdown render failed (${e.javaClass.simpleName}), plain text")
                    movementMethod = null
                    text = line.text
                }
            }
        }
    }

    /**
     * Il fondo di una bolla.
     *
     * **La tua** è quella del tema ([userBubble]): riempimento o sfumatura, bordo,
     * angoli, e l'ombra piena sotto, sfalsata di `dx, dy`. Un riempimento
     * trasparente (Kyoto) nell'app lascia vedere la pagina; qui sotto c'è
     * un'altra app, e il testo non si leggerebbe: prende la superficie velata
     * della sua, e il bordo del tema resta.
     *
     * **La sua** è la superficie velata col bordo, come la pillola; gli angoli
     * sono quelli del tema specchiati, con l'angolo stretto dal suo lato.
     */
    private fun lineBackground(ctx: Context, line: Line, hard: Shadow?, dx: Int, dy: Int): Drawable {
        val style = userBubble
        val r = style.radii.map { dpf(ctx, it) }
        // `border-radius` va in senso orario da in alto a sinistra; lo
        // specchio scambia sinistra e destra.
        val (tl, tr, br, bl) = if (line.mine) r else listOf(r[1], r[0], r[3], r[2])
        val radii = floatArrayOf(tl, tl, tr, tr, br, br, bl, bl)
        val face = GradientDrawable().apply {
            cornerRadii = radii
            val see = line.mine && style.fill.any { Color.alpha(it) > 0 }
            when {
                see && style.fill.size == 2 -> {
                    orientation = GradientDrawable.Orientation.TOP_BOTTOM
                    colors = style.fill.toIntArray()
                }
                see -> setColor(style.fill[0])
                else -> setColor(veiled(palette.surface))
            }
            if (line.mine) {
                style.stroke?.let { setStroke(max(dpf(ctx, it.width).toInt(), 1), it.color) }
            } else {
                setStroke(dp(ctx, 1), palette.border)
            }
        }
        if (hard == null) return face
        val shade = GradientDrawable().apply {
            cornerRadii = radii
            setColor(hard.color)
        }
        return LayerDrawable(arrayOf(shade, face)).apply {
            setLayerInset(0, max(dx, 0), max(dy, 0), max(-dx, 0), max(-dy, 0))
            setLayerInset(1, max(-dx, 0), max(-dy, 0), max(dx, 0), max(dy, 0))
        }
    }

    /** Il moltiplicatore di `setLineSpacing` che dà un'interlinea di `em`
     *  volte il corpo, come `line-height` nel CSS: Android moltiplica la
     *  spaziatura naturale del carattere, che è già più alta del corpo. */
    private fun TextView.lineEm(em: Float): Float = em * textSize / paint.fontSpacing

    /** Il chip che porta all'app. Costruito una volta sola: cambia etichetta,
     *  non identità. */
    @SuppressLint("SetTextI18n")
    private fun buildChip(ctx: Context): TextView = TextView(ctx).apply {
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        gravity = Gravity.CENTER_VERTICAL
        compoundDrawablePadding = dp(ctx, 6)
        setPadding(dp(ctx, 13), dp(ctx, 6), dp(ctx, 13), dp(ctx, 6))
        setOnClickListener { openChat(ctx) }
    }

    /**
     * Veste il chip per lo stato corrente.
     *
     * L'etichetta è l'unica cosa che cambia fra conversazione vuota e piena:
     * a vuoto è un invito ad aprire l'app, con delle bolle sopra è la
     * continuazione di quello che si sta leggendo.
     */
    private fun styleChip(ctx: Context, chip: TextView) {
        val tint = faded(palette.text, 0.78f)
        val icon = openIcon(ctx).apply {
            val side = dp(ctx, CHIP_ICON_DP)
            setBounds(0, 0, side, side)
            colorFilter = PorterDuffColorFilter(tint, PorterDuff.Mode.SRC_IN)
        }
        chip.setCompoundDrawablesRelative(icon, null, null, null)
        chip.text = ctx.getString(
            if (history.isEmpty()) R.string.floating_open_app else R.string.floating_continue_app
        )
        chip.setTextColor(tint)
        chip.background = GradientDrawable().apply {
            setColor(faded(veiled(palette.surface), 0.92f))
            cornerRadius = dp(ctx, 999).toFloat()
            setStroke(dp(ctx, 1), palette.border)
        }
    }

    /**
     * Lo spazio in cui lei sta in piedi, fra la conversazione e la pillola.
     *
     * È la sua parte **visibile** ([HEAD_RATIO]–[FEET_RATIO] del quadrato), non
     * il quadrato: il resto è margine trasparente, e riservarlo lascerebbe un
     * buco. A conversazione vuota scende a [CHIP_GAP_DP], perché lì sopra c'è
     * solo il chip e lei è di lato, sul cap.
     */
    private fun standHeight(ctx: Context): Int =
        if (history.isEmpty()) {
            dp(ctx, CHIP_GAP_DP)
        } else {
            (mascotSize(ctx) * (FEET_RATIO - HEAD_RATIO)).toInt() + dp(ctx, STAND_GAP_DP)
        }

    /**
     * Rimette il tetto della lista allo spazio che c'è davvero.
     *
     * Non c'è un tetto in dp: la lista arriva fin dove c'è posto, cioè a
     * [LIST_TOP_MARGIN_DP] dal bordo alto. Quel posto però **cambia** — la
     * pillola cresce, la tastiera si alza — e senza questo conto le bolle
     * uscirebbero dal bordo di sopra, dove la colonna cresce e non c'è nessuno
     * a fermarle.
     *
     * **Il posto si misura sul palco, non sullo schermo.** Il conto era «schermo
     * meno l'inset della tastiera», e alla prima apertura dopo l'avvio
     * quell'inset non arriva: il sistema rimpicciolisce la finestra invece di
     * dichiararlo (v. [followPill]). Con una risposta lunga la lista si
     * prendeva allora l'altezza di uno schermo senza tastiera e spingeva la
     * pillola fuori dalla finestra — il campo spariva, e lei finiva sopra le
     * bolle (`jenny_s22`, 13/10/2026). L'altezza del palco segue tutti e due i
     * casi: nel primo la finestra è più bassa, nel secondo l'inset sta già nel
     * padding della riga. Lo schermo resta il ripiego prima del primo layout.
     */
    private fun syncListCap(ctx: Context) {
        val scroll = historyScroll ?: return
        val row = inputRow ?: return
        val pill = max(inputBar?.height ?: 0, dp(ctx, PILL_DP))
        val host = (row.parent as? View)?.height ?: 0
        val room = if (host > 0) {
            host - row.paddingTop - row.paddingBottom
        } else {
            val bottom = max(chatBottomInsetPx, navInset(ctx))
            screenHeight(ctx) - bottom - dp(ctx, COMPOSER_PAD_BOTTOM_DP) - dp(ctx, COMPOSER_PAD_TOP_DP)
        }
        val cap = max(room - pill - standHeight(ctx) - dp(ctx, LIST_TOP_MARGIN_DP), 0)
        if (cap == scroll.maxHeight) return
        scroll.maxHeight = cap
        scroll.requestLayout()
    }

    /** `color-mix(in srgb, a k, b)`: canale per canale, alpha compresa. */
    private fun blend(a: Int, b: Int, k: Float): Int {
        fun ch(shift: Int): Int {
            val x = (a shr shift) and 0xFF
            val y = (b shr shift) and 0xFF
            return (x * k + y * (1f - k)).toInt().coerceIn(0, 255)
        }
        return (ch(24) shl 24) or (ch(16) shl 16) or (ch(8) shl 8) or ch(0)
    }

    /** Lo stesso colore con l'alpha moltiplicata per `k`. */
    private fun faded(color: Int, k: Float): Int {
        val a = (((color ushr 24) and 0xFF) * k).toInt().coerceIn(0, 255)
        return (color and 0x00FFFFFF) or (a shl 24)
    }

    /** Lo stesso `0xF0` che le due bande portavano quando i colori erano
     *  scritti a mano: il tema decide il colore, non quanto si vede attraverso. */
    private fun veiled(color: Int): Int =
        (color and 0x00FFFFFF) or (SURFACE_ALPHA shl 24)

    // ------------------------------------------------------------------ //
    // Gesti                                                               //
    // ------------------------------------------------------------------ //

    /**
     * Tap e presa sulla mascotte.
     *
     * Il tap apre la chat, ma solo dopo che il dito si è alzato. Oltre la
     * soglia il gesto diventa una **presa**, e da lì comanda il volo Pegman
     * (`FloatingFlight`): la finestra passa a schermo intero — che è l'arena
     * del volo — e lei penzola dalla mano fino al rilascio.
     *
     * La promozione della finestra a dito abbassato è sicura per una ragione
     * misurata: il gesto è tutto in coordinate **schermo** (`rawX`/`rawY`),
     * quindi ridimensionare la finestra sotto il dito non sposta di un pixel
     * la matematica.
     */
    @SuppressLint("ClickableViewAccessibility")
    private fun bindTouch(ctx: Context, view: View) {
        val slop = dp(ctx, DRAG_SLOP_DP)
        var downRawX = 0f
        var downRawY = 0f
        var grabbed = false
        // Lo swipe dalla striscia verso l'interno: lei esce seguendo il dito
        // e al rilascio, se è uscita abbastanza, si apre la chat. Solo da
        // parcheggiata; in ogni altra direzione il gesto resta la presa.
        var pulling = false
        var pulled = 0
        var tracker: VelocityTracker? = null
        view.setOnTouchListener { _, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    if (flight?.isFlying == true) return@setOnTouchListener true
                    downRawX = event.rawX
                    downRawY = event.rawY
                    grabbed = false
                    pulling = false
                    pulled = 0
                    tracker = VelocityTracker.obtain()
                    tracker?.addMovement(event)
                    // L'arena si apre **subito**, col dito ancora fermo.
                    //
                    // Non è un'ottimizzazione: la finestra parcheggiata è
                    // grande quanto lo sprite, e questa ROM **annulla il
                    // gesto** appena il dito ne esce — che è ciò che succede al
                    // primo strattone, perché la molla la fa restare indietro.
                    // Misurato il 17/09: `ACTION_CANCEL` al secondo evento, con
                    // la mascotte che cadeva da ferma. A schermo intero il dito
                    // non può uscire da nessuna parte.
                    openArena(ctx)
                    armHold()
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    tracker?.addMovement(event)
                    val dx = event.rawX - downRawX
                    if (!grabbed && !pulling) {
                        val dy = event.rawY - downRawY
                        if (abs(dx) <= slop && abs(dy) <= slop) return@setOnTouchListener true
                        if (!expanded && !opening && FloatingEdge.isPull(dx, dy)) {
                            pulling = true
                        } else {
                            grabbed = true
                            downFingerX = event.rawX
                            downFingerY = event.rawY
                            startFlight(ctx)
                        }
                    }
                    if (pulling) {
                        // Si muove **la finestra di lei**, non la maniglia: in
                        // arena la maniglia non la segue (v. [moveGrip]).
                        val size = mascotSize(ctx)
                        pulled = FloatingEdge.pullOffset(dx, (size * DOCKED_OUT_RATIO).toInt())
                        moveGrip(parkX(ctx) - pulled, gripY)
                        return@setOnTouchListener true
                    }
                    flight?.moveTo(event.rawX, event.rawY)
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (pulling) {
                        tracker?.computeCurrentVelocity(1000)
                        val opens = FloatingEdge.opens(
                            pulled,
                            tracker?.xVelocity ?: 0f,
                            dp(ctx, PULL_OPEN_DP),
                            dp(ctx, PULL_FLING_DPS).toFloat(),
                        )
                        // Aprendo parte da dov'è: `slideTo` legge la `x`
                        // attuale della sua finestra, quindi niente salto.
                        if (opens) expand() else slideTo(ctx, parkX(ctx), parkTop(ctx))
                    } else if (grabbed) {
                        tracker?.computeCurrentVelocity(1000)
                        flight?.release(tracker?.xVelocity ?: 0f, tracker?.yVelocity ?: 0f)
                    } else if (expanded) {
                        // Un tap a finestra aperta la richiude.
                        collapse()
                    } else {
                        // Un tap sul filo, da parcheggiata, non apre: il filo
                        // è largo 4 dp apposta perché solo uno swipe dal bordo
                        // ci arrivi ([EDGE_STRIP_DP]). `collapse` qui toglie
                        // solo il timer di inattività armato al `DOWN`.
                        collapse()
                    }
                    tracker?.recycle()
                    tracker = null
                    restGrip(ctx)
                    true
                }
                MotionEvent.ACTION_CANCEL -> {
                    if (pulling) {
                        slideTo(ctx, parkX(ctx), parkTop(ctx))
                    } else if (grabbed) {
                        flight?.release(0f, 0f)
                    } else if (!expanded) {
                        // Il sistema si è preso il gesto (un bordo, una
                        // notifica). L'arena era già aperta dal `DOWN` e a
                        // schermo intero **inghiotte ogni tocco**: la richiude
                        // `restGrip` qui sotto, subito. `collapse` a finestra
                        // chiusa non fa altro che togliere il timer di
                        // inattività armato al `DOWN` (esce prima del resto).
                        collapse()
                    }
                    tracker?.recycle()
                    tracker = null
                    restGrip(ctx)
                    true
                }
                else -> false
            }
        }
    }

    /**
     * Porta la **maniglia** a schermo intero senza cambiare nient'altro.
     *
     * Serve al tocco, non all'aspetto: è l'arena in cui il dito può muoversi e
     * la mascotte può volare. Resta **non focusable** — nessuna tastiera
     * rubata a chi sta sotto — e la mascotte resta esattamente dov'era, perché
     * sta in un'altra finestra, che non cambia. La maniglia non disegna niente:
     * crescere non si vede.
     */
    private fun openArena(ctx: Context) {
        // A chat aperta l'arena c'è già: è il palco, intero e toccabile.
        // Crescere qui vorrebbe dire mettere una finestra nuova sotto un dito
        // già appoggiato, e il gesto arriva a destinazione come `CANCEL`.
        if (expanded) return
        // Cresce la **maniglia**, che è trasparente: il dito non può più
        // uscirne, e non si vede niente cambiare. Il palco resta com'è.
        setGrip(ctx, arena = true)
    }

    /**
     * Fine del gesto: la maniglia torna quella che deve essere.
     *
     * Vale per ogni uscita, `UP` e `CANCEL`, perché una maniglia rimasta
     * grande è trasparente **e si mangia ogni tocco del telefono** — il guasto
     * più silenzioso che questa finestra possa produrre. In volo no: là
     * l'arena serve fino all'atterraggio.
     */
    private fun restGrip(ctx: Context) {
        if (flight != null) return
        setGrip(ctx, arena = false)
    }

    /**
     * La presa: da qui in poi disegna il volo.
     *
     * **Alla presa nessuna finestra cambia taglia.** L'arena c'è già: la
     * maniglia è cresciuta a schermo intero al `DOWN`, col dito ancora fermo
     * ([bindTouch], [openArena]). Ridimensionare una finestra sotto il dito a
     * gesto avviato è ciò che il 17/09 lo annullava — `ACTION_CANCEL` cinque
     * millisecondi dopo la presa, e la mascotte che cadeva da ferma — ed è per
     * questo che qui non succede.
     *
     * Il volo si disegna **nel palco**, che è già a schermo intero: l'arte del
     * volo ([flightArt]) si sposta per traslazione, un fotogramma alla volta,
     * mentre la finestra di lei si nasconde. Per questo l'oscillazione non
     * viene mai ritagliata, a qualunque inclinazione — non per il margine
     * trasparente dello sprite, che è poco: il personaggio ne riempie circa il
     * 73%, misurato sul telefono.
     */
    private fun startFlight(ctx: Context) {
        val mascot = column ?: return
        val art = flightArt ?: return
        val size = mascotSize(ctx)
        val metrics = ctx.resources.displayMetrics
        val startLeft = gripX.toFloat()
        val startTop = gripY.toFloat()

        stopBreathing()
        mascot.animate().cancel()
        cancelTimeout()
        main.removeCallbacks(holdRunnable)
        // Lanciarla via è una chiusura come le altre, attesa compresa (come in
        // [collapse]). Il timeout qui sopra era l'unico che l'avrebbe spenta:
        // senza questa riga, un volo preso mentre aspettava una risposta che
        // poi non arriva lasciava [waitingForReply] acceso per sempre — faccia
        // che pensa a ogni riapertura, e [armHold] che non arma più niente.
        // Se la risposta arriva dopo, [showReply] la trova chiusa e la lascia
        // alla conversazione dell'app.
        waitingForReply = false
        clearHistory()
        // Si può prenderla anche a chat aperta: allora il campo e il velo se
        // ne vanno, perché mentre vola non c'è niente a cui scrivere. La
        // finestra resta grande — è già l'arena — ma smette di prendere il
        // fuoco, così la tastiera non resta appesa a mezz'aria.
        if (expanded) hideKeyboard(ctx)
        expanded = false
        scrim?.visibility = View.GONE
        inputRow?.visibility = View.GONE
        // **In volo il palco è toccabile**, e quindi opaco: l'arena è la
        // maniglia, che gli sta sopra a schermo intero, quindi nessun tocco
        // arriva davvero qui — ma un palco `NOT_TOUCHABLE` la disegnerebbe
        // all'80%. È anche l'unico posto in cui l'oscillazione non viene
        // ritagliata dai bordi del suo riquadro.
        applyStage(STAGE_TOUCHABLE, WindowManager.LayoutParams.SOFT_INPUT_STATE_UNSPECIFIED)

        // Passaggio di consegne: prima si accende l'arte del volo esattamente
        // dov'è lei, e **solo al giro dopo** si spegne quella ferma. Un
        // fotogramma in cui si sovrappongono non si vede; uno in cui manca sì.
        art.pivotX = size * FloatingFlight.PIVOT_X
        art.pivotY = size * FloatingFlight.PIVOT_Y
        art.translationX = startLeft
        art.translationY = startTop
        art.rotation = 0f
        art.scaleX = 1f
        art.scaleY = 1f
        art.setImageBitmap(sprite("jenny-hang"))
        art.visibility = View.VISIBLE
        // Il palco era nascosto (v. [applyStage]) e il suo primo fotogramma
        // arriva dopo una relayout: spegnere lei «al giro dopo» poteva cadere
        // prima, e per un fotogramma non c'era nessuna delle due. Si aspetta che
        // il palco abbia disegnato davvero.
        afterStageDrawn { if (flight != null) mascot.visibility = View.INVISIBLE }

        val width = screenWidth(ctx)
        val dockY = parkTop(ctx).toFloat() + size * FloatingFlight.PIVOT_Y
        val rightDock = width - size + size * DOCKED_OUT_RATIO +
            size * FloatingFlight.PIVOT_X
        flight = FloatingFlight(
            sizePx = size.toFloat(),
            viewportW = width.toFloat(),
            viewportH = screenHeight(ctx).toFloat(),
            density = metrics.density,
            dockPivotY = dockY,
            dockPivotX = rightDock,
            onFrame = { left, top, rot, pose, flip, shape ->
                drawFlight(left, top, rot, pose, flip, shape, size, metrics.density)
            },
            onSettled = { endFlight(ctx) },
            // Animazioni di sistema spente: il volo resta, la deformazione no.
            squash = ValueAnimator.areAnimatorsEnabled(),
        ).also {
            it.grab(
                startLeft + size * FloatingFlight.PIVOT_X,
                startTop + size * FloatingFlight.PIVOT_Y,
                downFingerX,
            )
            it.moveTo(downFingerX, downFingerY)
        }
        Log.i(TAG, "Pegman flight started")
    }

    private fun drawFlight(
        left: Float,
        top: Float,
        rotationDeg: Float,
        pose: FloatingFlight.Pose,
        flip: Boolean,
        shape: FloatingSquash.Shape,
        size: Int,
        density: Float,
    ) {
        val art = flightArt ?: return
        // Le scale stanno sugli assi del disegno: attorno alla mano appesa e in
        // aria, attorno ai piedi a terra, così i piedi restano dove sono. La
        // rotazione c'è solo appesa, attorno alla mano, e la View applica la
        // scala prima della rotazione, come `rotate() scale()` in CSS.
        art.pivotY = size * when (pose) {
            FloatingFlight.Pose.GROUND -> FloatingSquash.FEET_GROUND
            FloatingFlight.Pose.WALK1, FloatingFlight.Pose.WALK2 -> FloatingSquash.FEET_WALK
            else -> FloatingFlight.PIVOT_Y
        }
        art.translationX = left
        art.translationY = top + shape.dy * density
        art.rotation = rotationDeg
        art.scaleX = shape.sx * (if (flip) -1f else 1f)
        art.scaleY = shape.sy
        val name = when (pose) {
            FloatingFlight.Pose.HANG -> "jenny-hang"
            FloatingFlight.Pose.FALL -> "jenny-fall"
            FloatingFlight.Pose.GROUND -> "jenny-ground"
            FloatingFlight.Pose.WALK1 -> "jenny-walk1"
            FloatingFlight.Pose.WALK2 -> "jenny-walk2"
        }
        art.setImageBitmap(sprite(name))
    }

    /** Atterrata e riagganciata alla sua riga: torna docked, con l'arte del
     *  bordo. La camminata finisce esattamente sull'ancoraggio docked, quindi
     *  il passaggio alla finestra piccola non la sposta di un pixel. */
    private fun endFlight(ctx: Context) {
        flight = null
        saveMascotSize(ctx)
        syncFace()
        // La camminata finisce esattamente sull'ancoraggio docked: la maniglia
        // ci si rimette sopra e torna piccola, e lei riappare lì dentro. Con
        // una taglia cambiata in volo, lo fa `applyMascotSize` alla misura
        // nuova (stesse due chiamate, dopo aver ridimensionato i livelli).
        if (sizePendingAfterFlight) {
            applyMascotSize(ctx)
        } else {
            placeColumn(ctx, parkX(ctx), parkTop(ctx))
            setGrip(ctx, arena = false)
        }
        column?.visibility = View.VISIBLE
        // Consegna al contrario: si spegne l'arte del volo un giro dopo, per
        // non lasciare un fotogramma senza nessuna delle due.
        main.post {
            if (flight == null) {
                flightArt?.visibility = View.GONE
                applyStage(STAGE_ASLEEP, WindowManager.LayoutParams.SOFT_INPUT_STATE_UNSPECIFIED)
            }
        }
        Log.i(TAG, "Pegman flight settled")
    }

    // ------------------------------------------------------------------ //
    // Invio e risposta                                                    //
    // ------------------------------------------------------------------ //

    private fun send() {
        val ctx = appContext ?: return
        val field = input ?: return
        val text = field.text?.toString()?.trim().orEmpty()
        if (text.isEmpty()) return
        field.setText("")
        // La domanda entra nella conversazione **subito**, senza aspettare il
        // gateway: è la sola cosa che dice «è partita».
        appendLine(mine = true, text = text)
        waitingForReply = true
        syncFace()
        startBreathing()
        main.removeCallbacks(holdRunnable)
        cancelTimeout()
        main.postDelayed(timeoutRunnable, REPLY_TIMEOUT_MS)
        GatewayService.deliverFloatingText(text) { ok ->
            if (!ok) main.post { onDeliveryFailed(ctx) }
        }
    }

    /** Il gateway non ha preso il testo: si dice subito, non fra 90 secondi. */
    private fun onDeliveryFailed(ctx: Context) {
        cancelTimeout()
        waitingForReply = false
        syncFace()
        appendLine(mine = false, text = ctx.getString(R.string.floating_not_running))
        armHold()
    }

    private fun onReplyTimeout() {
        val ctx = appContext ?: return
        waitingForReply = false
        syncFace(sad = true)
        appendLine(mine = false, text = ctx.getString(R.string.floating_no_reply))
        armHold()
    }

    private fun cancelTimeout() = main.removeCallbacks(timeoutRunnable)

    /**
     * Riarma la chiusura per inattività, o la sospende.
     *
     * Due casi in cui non si chiude affatto, e sono le due volte in cui
     * sparire sarebbe peggio di restare:
     *
     * * **si sta aspettando una risposta** — il timeout ha già la sua scadenza,
     *   e sparire a metà attesa lascerebbe l'utente senza sapere se la domanda
     *   è partita;
     * * **c'è del testo nel campo** — chi sta scrivendo non è un utente
     *   assente. Il timer si riarma a ogni carattere, ma fra un carattere e il
     *   successivo possono passare venti secondi: pensare a come finire la
     *   frase è esattamente ciò che somiglia di più all'inattività;
     * * **c'è una conversazione a schermo** — venti secondi erano la misura di
     *   un fumetto solo. Quattro scambi non si leggono in venti secondi, e
     *   sparendo si porterebbero via anche sé stessi ([clearHistory]). Da qui
     *   in poi chiude solo un gesto.
     *
     * Resta armato nell'unico caso che conta davvero: composer aperto, vuoto e
     * mai toccato. Un tocco per sbaglio non lascia un pannello sull'app.
     */
    private fun armHold() {
        main.removeCallbacks(holdRunnable)
        if (waitingForReply) return
        if (!input?.text.isNullOrBlank()) return
        if (history.isNotEmpty()) return
        main.postDelayed(holdRunnable, replyHoldMs)
    }

    // ------------------------------------------------------------------ //
    // Sprite, geometria, preferenze                                       //
    // ------------------------------------------------------------------ //

    /**
     * L'arte giusta per lo stato, con la stessa regola della mascotte in chat.
     *
     * **Al bordo non va la faccia frontale.** Docked resta fuori schermo poco
     * meno di metà quadrato, e di una faccia si vedrebbe un occhio e mezza
     * bocca: è esattamente il motivo per cui `jenny-side` — l'arte diagonale,
     * con la faccia già disegnata dentro — esiste. Quando è *out* torna la
     * pila a due livelli, corpo × faccia, che è dove le espressioni si leggono.
     *
     * Niente specchio: l'arte nasce guardando verso sinistra, cioè giusta sul
     * bordo destro, che è l'unico.
     */
    private fun syncFace(sad: Boolean = false) {
        if (!expanded) {
            mascotBody?.setImageBitmap(sprite("jenny-side"))
            mascotFace?.visibility = View.GONE
            return
        }
        mascotFace?.visibility = View.VISIBLE
        val body = if (waitingForReply) "jenny-body-front-think" else "jenny-body-front-idle"
        val face = when {
            sad -> "jenny-face-front-sad"
            waitingForReply -> "jenny-face-front-thinking"
            else -> "jenny-face-front-normal"
        }
        mascotBody?.setImageBitmap(sprite(body))
        mascotFace?.setImageBitmap(sprite(face))
    }

    private fun sprite(name: String): Bitmap? = sprites.getOrPut(name) {
        val ctx = appContext ?: return@getOrPut null
        // Prima la posa del costume, poi quella di Jenny: le facce non sono mai
        // nella cartella di un costume, e così non c'è un elenco da tenere qui.
        val worn = costume?.let { File(ctx.filesDir, "workspace/ui/assets/costumes/$it/$name.webp") }
        val file = worn?.takeIf { it.isFile } ?: File(ctx.filesDir, "workspace/ui/assets/$name.webp")
        if (!file.isFile) {
            Log.i(TAG, "Sprite not found: ${file.name}")
            return@getOrPut null
        }
        try {
            BitmapFactory.decodeFile(file.absolutePath)
        } catch (e: Exception) {
            Log.i(TAG, "Sprite could not be decoded: ${file.name}")
            null
        }
    }

    /**
     * Mette la mascotte, dentro la finestra grande, **dove stava** in quella
     * piccola: stesso pixel sullo schermo, nessun salto all'apertura.
     *
     * L'unica correzione è verso l'interno: da parcheggiata sporge oltre il
     * bordo, e a finestra intera si tira dentro del tutto — lì sta per
     * parlare, e una mascotte mezza fuori mentre risponde è solo scomoda.
     */
    private fun placeColumn(ctx: Context, left: Int, top: Int) {
        val size = mascotSize(ctx)
        // **Una sola cosa decide dove sta: la `x/y` della sua finestra.** Non
        // ci sono margini né traslazioni da tenere d'accordo, ed è per questo
        // che non esiste più un fotogramma in cui le due contabilità
        // divergono. Le trasformazioni si azzerano comunque: sono del respiro,
        // e il respiro riparte da zero.
        clearTransforms(ctx)
        gripX = left
        gripY = max(top, 0)
        if (flight == null) moveGrip(gripX, gripY)
    }

    /**
     * Scivola fino a *(left, top)* dentro la finestra grande, e **ci resta**.
     *
     * La curva e la durata sono quelle di `.jenny-duo` nel CSS —
     * 0,3 s con un rimbalzino finale — così il gesto è lo stesso che si vede
     * in chat. La differenza importante è la fine: la traslazione viene
     * *committata* nel margine e azzerata, altrimenti resta addosso al
     * riquadro e la transizione successiva la vede come uno scarto da
     * recuperare — cioè uno scatto.
     *
     * Il respiro parte solo dopo, perché anima la stessa `translationY`.
     */
    private fun slideTo(
        ctx: Context,
        left: Int,
        top: Int,
        bounce: Boolean = true,
        ms: Long = ANCHOR_SLIDE_MS,
    ) {
        // Da dov'è **adesso**, non dall'ultimo posto in cui si è fermata: se
        // uno scivolamento è in corso (la pillola è cresciuta a metà corsa) il
        // nuovo riparte dal fotogramma corrente invece di saltare indietro.
        val fromX = mascotWinParams?.x ?: gripX
        val fromY = mascotWinParams?.y ?: gripY
        clearTransforms(ctx)
        if (fromX == left && fromY == top) {
            placeColumn(ctx, left, top)
            startBreathing()
            return
        }
        sliding = true
        slide?.cancel()
        slide = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = ms
            // Il rimbalzino è dei passaggi fra i due ancoraggi. Seguendo una
            // tastiera ([onKeyboardTop]) no: oltrepassare il bordo di 30 px e
            // tornare, a ogni apertura e chiusura, si legge come un su e giù.
            interpolator = if (bounce) OvershootInterpolator(1.1f) else DecelerateInterpolator()
            addUpdateListener { a ->
                val k = a.animatedValue as Float
                moveGrip(
                    (fromX + (left - fromX) * k).toInt(),
                    (fromY + (top - fromY) * k).toInt(),
                )
            }
            addListener(object : android.animation.AnimatorListenerAdapter() {
                override fun onAnimationEnd(animation: android.animation.Animator) {
                    if (!sliding) return
                    sliding = false
                    placeColumn(ctx, left, top)
                    startBreathing()
                }
            })
            start()
        }
    }

    /** Ferma ogni animazione sul riquadro e lo rimette dritto e non traslato.
     *  I due pivot tornano al centro: il dondolio dell'attesa
     *  ([startBreathing]) li porta ai piedi, e una rotazione attorno a quel
     *  punto sposta anche lei. */
    private fun clearTransforms(ctx: Context) {
        val mascot = column ?: return
        sliding = false
        slide?.cancel()
        slide = null
        mascot.animate().cancel()
        breath?.cancel()
        breath = null
        val half = mascotSize(ctx) / 2f
        mascot.pivotX = half
        mascot.pivotY = half
        mascot.translationX = 0f
        mascot.translationY = 0f
        mascot.rotation = 0f
        mascot.scaleX = 1f
        mascot.scaleY = 1f
    }

    /**
     * Il respiro: `jenny-breath` quando è fuori, `jenny-think` mentre pensa
     * (mobile-style.css), con gli stessi periodi — 3,4 s e 1,6 s per ciclo
     * intero — e la stessa origine, dove l'arte poggia (88% del quadrato).
     *
     * Sono scale e rotazioni, non pixel, quindi valgono a ogni taglia. Le curve
     * sono le sinusoidi che passano per i fotogrammi del CSS: il respiro si
     * allunga fino a 0,985 × 1,03 a metà ciclo; il pensa ondeggia di ±2° e si
     * allunga (0,99 × 1,016) a ogni passaggio al centro.
     *
     * Fino al 05/10/2026 era `jenny-bob` (4 px su e giù) e `jenny-wobble`, e il
     * respiro durava il doppio del CSS: un `REVERSE` di 3,4 s fa un ciclo di 6,8.
     *
     * Con le animazioni di sistema spente sta ferma: un animatore infinito a
     * durata zero si fermerebbe sul suo ultimo fotogramma, cioè inclinata.
     */
    private fun startBreathing() {
        val mascot = column ?: return
        if (sliding || flight != null || !expanded) return
        stopBreathing()
        if (!ValueAnimator.areAnimatorsEnabled()) return
        mascot.pivotX = mascot.width / 2f
        mascot.pivotY = mascot.height * 0.88f
        val thinking = waitingForReply
        breath = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = if (thinking) 1_600 else 3_400
            repeatCount = ValueAnimator.INFINITE
            interpolator = LinearInterpolator()
            addUpdateListener { a ->
                val t = (a.animatedValue as Float).toDouble()
                if (thinking) {
                    val c2 = cos(4 * PI * t).toFloat()
                    mascot.rotation = (-2 * cos(2 * PI * t)).toFloat()
                    mascot.scaleX = 1.001f + 0.011f * c2
                    mascot.scaleY = 1.002f - 0.014f * c2
                } else {
                    val k = ((1 - cos(2 * PI * t)) / 2).toFloat()
                    mascot.scaleX = 1f - 0.015f * k
                    mascot.scaleY = 1f + 0.03f * k
                }
            }
            start()
        }
    }

    /** Ferma il respiro e rimette la posa a zero. Docked e in mano sta ferma. */
    private fun stopBreathing() {
        breath?.cancel()
        breath = null
        column?.let {
            it.translationY = 0f
            it.rotation = 0f
            it.scaleX = 1f
            it.scaleY = 1f
        }
    }


    /** Il lato dello sprite: quello della WebUI, o il suo default. */
    private fun mascotSize(ctx: Context): Int =
        if (mascotPx > 0) mascotPx else dp(ctx, MASCOT_FALLBACK_DP)

    /**
     * L'ascissa del suo riquadro.
     *
     * Parcheggiata sta al bordo, per [DOCKED_OUT_RATIO] fuori schermo. «Out»
     * con la chat aperta sta **in piedi sul cap della pillola** dal suo lato:
     * l'asse del corpo ([AXIS_RATIO]) cade sul centro del cap — la pallina
     * d'invio, a destra.
     *
     * «Out» senza chat non ha un posto suo: il fumetto di risposta da solo non
     * esiste più (la conversazione sta nella colonna del composer), e ogni
     * chiamante con `out = true` ha già la chat aperta. A chat chiusa, `out`
     * o no, sta al bordo.
     */
    private fun parkX(ctx: Context, out: Boolean = false): Int {
        val size = mascotSize(ctx)
        val width = screenWidth(ctx)
        if (out && expanded) {
            val pillW = pillWidth(ctx)
            val pillLeft = (width - pillW) / 2
            val cap = dp(ctx, BAR_PAD_DP) + dp(ctx, SEND_DP) / 2
            return pillLeft + pillW - cap - (size * AXIS_RATIO).toInt()
        }
        val hidden = (size * DOCKED_OUT_RATIO).toInt()
        return width - size + hidden
    }

    /**
     * Le misure dello schermo, **sempre da qui**.
     *
     * `displayMetrics` di un contesto applicativo può riportare la finestra
     * dell'ultima Activity invece del display, e una geometria che sbaglia di
     * qualche decina di pixel si vede come una mascotte che si ferma prima del
     * bordo. `currentWindowMetrics.bounds` è il display, insets compresi — la
     * stessa cornice in cui vive una finestra `FLAG_LAYOUT_NO_LIMITS`.
     */
    private fun screenWidth(ctx: Context): Int = screenBounds(ctx).first

    private fun screenHeight(ctx: Context): Int = screenBounds(ctx).second

    private fun screenBounds(ctx: Context): Pair<Int, Int> {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bounds = ctx.getSystemService(WindowManager::class.java)
                ?.currentWindowMetrics?.bounds
            if (bounds != null && bounds.width() > 0 && bounds.height() > 0) {
                return bounds.width() to bounds.height()
            }
        }
        val metrics = ctx.resources.displayMetrics
        return metrics.widthPixels to metrics.heightPixels
    }

    /**
     * L'ordinata, **derivata e mai memorizzata**: quella con cui i suoi piedi
     * poggiano [FEET_GAP_DP] sopra il bordo alto della pillola.
     *
     * È l'invariante di `.jenny-duo` («Non deve mai cambiare in Y»), è dove
     * *risiede*, è il pavimento del volo e la riga a cui la camminata torna.
     * Si calcola anche a composer nascosto — la pillola esiste come misura
     * pure quando non è a schermo — con l'altezza a una riga. A chat aperta
     * segue invece l'altezza **misurata** della pillola ([pillHeightPx]) e la
     * tastiera ([chatBottomInsetPx]): quando il testo va a capo lei sale con
     * la pillola, invece di finirci dietro.
     */
    private fun parkTop(ctx: Context): Int {
        val size = mascotSize(ctx)
        val pillTop = measuredPillTop() ?: keyboardTop?.takeIf { !expanded } ?: run {
            // Parcheggiata con la tastiera di un'altra app alzata, il suo
            // pavimento è il bordo della tastiera (riga sopra): ci sta in
            // piedi sopra invece di coprirla (v. [onKeyboardTop]).
            //
            // La pillola non è a schermo (o non ha ancora fatto un layout):
            // si stima dove *comparirà*, a una riga.
            val pill = if (expanded && pillHeightPx > 0) pillHeightPx else dp(ctx, PILL_DP)
            val bottom = if (expanded) max(chatBottomInsetPx, navInset(ctx)) else navInset(ctx)
            screenHeight(ctx) - bottom - dp(ctx, COMPOSER_PAD_BOTTOM_DP) - pill
        }
        val feet = (size * FEET_RATIO).toInt()
        // **Meno la status bar.** La `y` di una finestra overlay — anche con
        // `LAYOUT_NO_LIMITS` — è relativa al frame padre, che qui comincia
        // sotto la status bar (`parent=[0,60]…` nel dumpsys), mentre tutto il
        // conto sopra è in coordinate schermo. Senza questa riga lei atterra
        // 60 px più in basso di dove la si è messa: misurato sul Titan 2, con
        // i piedi 24 dp *dentro* la pillola. Era così anche prima, solo che
        // con la banda a tutto schermo l'errore si leggeva come «aria a caso».
        return max(pillTop - dp(ctx, FEET_GAP_DP) - feet - statusInset(ctx), dp(ctx, 8))
    }

    /**
     * Lei segue la pillola: dopo **ogni** layout della finestra, se la pillola
     * sta altrove sullo schermo o è cresciuta, lei ci torna sopra.
     *
     * Non basta ascoltare gli insets della tastiera, né l'altezza della pillola.
     * Alla prima apertura dopo l'avvio il sistema non consegna l'inset dell'IME
     * a questa finestra (`ime=0` per tutta l'apertura, con la tastiera su) e la
     * **ridimensiona** invece: la pillola sale sopra la tastiera senza cambiare
     * né padding né altezza, e lei restava dov'era — dietro la tastiera
     * (`jenny_s22`, 13/10/2026). Guardando dove la pillola è *disegnata*, ogni
     * causa — inset, finestra ridimensionata, testo che va a capo — porta allo
     * stesso conto.
     */
    private fun followPill(ctx: Context) {
        if (!expanded || flight != null) return
        // Prima il tetto della lista: se la finestra si è ristretta, è lui che
        // rimette la pillola dentro (v. [syncListCap]), e solo dopo la pillola
        // sta dove lei deve andare.
        syncListCap(ctx)
        val top = measuredPillTop() ?: return
        val h = inputBar?.height ?: return
        if (top == lastPillTopPx && h == pillHeightPx) return
        lastPillTopPx = top
        pillHeightPx = h
        slideTo(ctx, parkX(ctx, out = true), parkTop(ctx))
    }

    /**
     * Dov'è **davvero** il bordo alto della pillola, in coordinate schermo — o
     * `null` se la pillola non è a schermo.
     *
     * Misurato dalla view, non ricostruito dagli insets: il frame del palco
     * in chat viene ristretto dal sistema di una quindicina di px in fondo
     * che nessun inset dichiara (`navigationBars` dice 0 su questo telefono,
     * eppure `frame=[0,60][1436,1425]`), e la stima cadeva 6 dp più in basso
     * del vero. I piedi di lei devono stare sulla pillola *disegnata*, non su
     * quella calcolata.
     */
    private fun measuredPillTop(): Int? {
        val bar = inputBar ?: return null
        if (!expanded || bar.height <= 0 || inputRow?.visibility != View.VISIBLE) return null
        val loc = IntArray(2)
        bar.getLocationOnScreen(loc)
        return loc[1]
    }

    /** L'altezza della status bar, letta come [navInset]: dalle metriche della
     *  finestra, non dagli insets consegnati. */
    private fun statusInset(ctx: Context): Int {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val insets = ctx.getSystemService(WindowManager::class.java)
                ?.currentWindowMetrics?.windowInsets
                ?.getInsets(WindowInsets.Type.statusBars())
            if (insets != null) return insets.top
        }
        return dp(ctx, STATUS_FALLBACK_DP)
    }

    /**
     * L'altezza della barra di navigazione.
     *
     * Letta dalle metriche della finestra e non dagli insets consegnati: una
     * finestra `FLAG_NOT_FOCUSABLE` può non riceverne affatto, e una geometria
     * che dipende da qualcosa che può non arrivare mai è il modo in cui una
     * mascotte finisce sotto la barra.
     */
    private fun navInset(ctx: Context): Int {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val insets = ctx.getSystemService(WindowManager::class.java)
                ?.currentWindowMetrics?.windowInsets
                ?.getInsets(WindowInsets.Type.navigationBars())
            // Uno zero qui è una risposta, non un silenzio: su questo telefono
            // la navigazione è a gesti e la barra non c'è. Il primo giro lo
            // trattava come «non lo so» e regalava 24 dp a una barra che non
            // esiste. Il ripiego resta per il solo ramo pre-R.
            if (insets != null) return insets.bottom
        }
        return dp(ctx, NAV_FALLBACK_DP)
    }

    /** Le preferenze della mascotte flottante (`jenny_floating`). */
    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    /** Taglia, colori e bolla salvati, per una mascotte appena montata. */
    private fun loadStoredLook(ctx: Context) {
        val prefs = prefs(ctx)
        if (mascotPx <= 0) mascotPx = prefs.getInt(PREF_SIZE, 0)
        if (costume == null) {
            costume = prefs.getString(PREF_COSTUME, null)?.takeIf { COSTUME_ID.matches(it) }
        }
        storedPalette(prefs.getString(PREF_PALETTE, null))?.let { palette = it }
        parseBubble(prefs.getString(PREF_BUBBLE, null))?.let { userBubble = it }
    }

    private fun saveMascotSize(ctx: Context) {
        prefs(ctx)
            .edit()
            // La taglia può essere arrivata dalla SPA prima che ci fosse un
            // contesto con cui scriverla: qui c'è di sicuro.
            .apply { if (mascotPx > 0) putInt(PREF_SIZE, mascotPx) }
            .apply()
    }

    private fun openChat(ctx: Context) {
        collapse()
        try {
            ctx.startActivity(MainActivity.openChatIntent(ctx))
        } catch (e: Exception) {
            Log.i(TAG, "Could not open the chat: ${e.javaClass.simpleName}")
        }
    }

    private fun hideKeyboard(ctx: Context) {
        val field = input ?: return
        val imm = ctx.getSystemService(InputMethodManager::class.java) ?: return
        imm.hideSoftInputFromWindow(field.windowToken, 0)
        field.clearFocus()
    }

    private fun dp(ctx: Context, value: Int): Int =
        (value * ctx.resources.displayMetrics.density).toInt()

    /** Come [dp] ma in virgola mobile: i tratti delle icone non sono interi,
     *  e arrotondarli a 1 o a 2 px si vede. */
    private fun dpf(ctx: Context, value: Float): Float =
        value * ctx.resources.displayMetrics.density
}

// Nota deliberata, perché la tentazione di aggiungerla è forte: gli alert di
// sistema **non** vengono soppressi mentre la chat della mascotte è aperta.
//
// Sembrerebbe simmetrico al gate `MainActivity.isInForeground` di
// `NotifierBridge.postAlert`, e sarebbe sbagliato per due ragioni che si
// sommano. La prima è che il doppio squillo che quel gate evita qui non esiste
// già: la risposta a una domanda fatta dal fumetto viaggia sul canale
// `floating`, e il mirror sulla vista WebUI la marca con `origin_channel` —
// `ws_sender` non squilla sui messaggi con origin. La seconda è che gli alert
// che arriverebbero in quel momento sono **proattivi** (cron, monitor,
// aggiornamenti), cioè parole che la mascotte non mostra: sopprimerli
// significherebbe farli sparire del tutto, non evitare di ripeterli.
