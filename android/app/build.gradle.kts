import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// ── Release signing credentials ───────────────────────────────────────────────
// Never stored in the repo. Read from the environment (CI) or, failing that,
// from a gitignored `android/keystore.properties` (local release builds):
//
//   storeFile=/absolute/path/to/jenny-release.jks
//   storePassword=...
//   keyAlias=jenny
//   keyPassword=...
//
// If neither source provides a full set, the release build is left UNSIGNED
// rather than failing: `assembleRelease` must keep working for anyone who only
// wants to reproduce and inspect the artifact.
val keystorePropsFile = rootProject.file("keystore.properties")
val keystoreProps = Properties().apply {
    if (keystorePropsFile.exists()) {
        keystorePropsFile.inputStream().use { load(it) }
    }
}

fun signingCredential(envName: String, propName: String): String? =
    (System.getenv(envName) ?: keystoreProps.getProperty(propName))?.takeIf { it.isNotBlank() }

val releaseStoreFile = signingCredential("JENNY_KEYSTORE_PATH", "storeFile")
val releaseStorePassword = signingCredential("JENNY_KEYSTORE_PASSWORD", "storePassword")
val releaseKeyAlias = signingCredential("JENNY_KEY_ALIAS", "keyAlias")
val releaseKeyPassword = signingCredential("JENNY_KEY_PASSWORD", "keyPassword")

val hasReleaseSigning = releaseStoreFile != null &&
    releaseStorePassword != null &&
    releaseKeyAlias != null &&
    releaseKeyPassword != null &&
    file(releaseStoreFile!!).exists()

android {
    namespace = "com.flagdizero.jenny"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.flagdizero.jenny"
        minSdk = 26
        targetSdk = 36
        // versionCode must increase monotonically on every published build.
        // versionName tracks the Python package version in pyproject.toml —
        // keep the two in sync when releasing.
        //
        // Il 12 e' saltato di proposito: non e' mai stato pubblicato, ma tre APK
        // diversi lo portano gia' (vedi l'avviso sull'albero sporco piu' sotto) e
        // uno di quelli e' installato. Pubblicare a 12 avrebbe significato non
        // poter provare l'aggiornamento proprio sul dispositivo che lo riceve:
        // l'updater pretende un codice STRETTAMENTE maggiore di quello installato.
        versionCode = 23
        versionName = "3.1.0"

        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64", "x86")
        }
    }

    signingConfigs {
        if (hasReleaseSigning) {
            create("release") {
                storeFile = file(releaseStoreFile!!)
                storePassword = releaseStorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
                // Schemi di firma dichiarati esplicitamente invece di lasciare i
                // default di AGP, che dipendono dal minSdk e cambiano fra versioni.
                // v1 (JAR signing) serve solo sotto API 24: il minSdk è 26, quindi
                // è peso morto nell'APK. v2 copre tutto il parco supportato. v3 è
                // additivo (i dispositivi 28+ lo usano, 26-27 ricadono su v2) e
                // porta il supporto alla rotazione della chiave di firma.
                enableV1Signing = false
                enableV2Signing = true
                enableV3Signing = true
            }
        }
    }

    // Due build dallo stesso codice. `foss` (GitHub, F-Droid) è Jenny senza
    // nessuna libreria Google; `play` (Play Store) aggiunge le estensioni —
    // oggi la copia su Google Drive. Il codice di un'estensione sta fuori dal
    // core: Kotlin in `src/play/`, Python in `jenny_extensions/` (v. il blocco
    // `chaquopy` più sotto e `jenny/extensions.py`). La `foss` quindi non ne
    // contiene nemmeno il codice, e `scripts/check_foss_apk.py` lo verifica.
    // Stesso `applicationId`: è la stessa app, distribuita in due posti.
    flavorDimensions += "store"
    productFlavors {
        // Il nome del flavor come risorsa (`R.string.jenny_build_variant`): l'updater
        // lo legge per scegliere, nel manifest, l'APK della sua stessa build
        // (`update_check._build_variant`). Senza, un telefono `play` che si aggiorna
        // dall'app riceverebbe l'APK `foss` e perderebbe il codice che solo `play` ha.
        configureEach { resValue("string", "jenny_build_variant", name) }
        create("foss") { dimension = "store" }
        create("play") { dimension = "store" }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            // null when no credentials were supplied → unsigned APK (see the
            // comment on the credential block above).
            signingConfig = signingConfigs.findByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_11
        targetCompatibility = JavaVersion.VERSION_11
    }

    packaging {
        resources {
            // jsch e bcprov sono entrambi multi-release jar e spediscono lo
            // stesso metadata OSGi sotto piu cartelle di versione (9, 15, …):
            // due input con lo stesso path fanno FALLIRE
            // mergeReleaseJavaResource. Serve il glob e non il path esatto,
            // altrimenti il build fallisce di nuovo alla cartella successiva.
            // Sono metadata per l'OSGi runtime, che su Android non esiste:
            // escluderli non toglie nulla (le classi dei multi-release jar non
            // passano da qui, le dexa D8).
            excludes += "/META-INF/versions/**/OSGI-INF/**"
        }
    }

    kotlinOptions {
        jvmTarget = "11"
    }

    sourceSets {
        getByName("main") {
            // `builtBy` dichiara i produttori sulla FileCollection e serve a
            // Gradle 8.9, che altrimenti fa FALLIRE `assembleRelease`:
            // `generateReleaseLintVitalReportModel` legge questa cartella senza
            // dipendere da chi la scrive (lintVital gira solo sul release, ed è
            // il motivo per cui `assembleDebug` non mostra il problema).
            // ATTENZIONE: da solo NON basta. AGP legge `assets.srcDirs` come
            // semplici percorsi e la dipendenza dichiarata qui va perduta, così
            // i due Copy non entrano nel grafo e l'APK imbarca in silenzio
            // l'ultimo contenuto rimasto in build/ — o niente affatto su un
            // clone pulito. Il gancio che li fa girare davvero è su `preBuild`,
            // più sotto: non toccare l'uno senza l'altro.
            assets.srcDirs(
                files("$buildDir/generated/assets")
                    .builtBy("copyScriptAssets", "copyPackageSourceAssets")
            )
        }
        // Il protocollo con l'orologio, scritto una volta e compilato anche dal
        // modulo `:wear` (v. `android/wear-protocol/.../WearProtocol.kt`). Solo
        // nella `play`: è lì che vive il Data Layer che lo parla.
        getByName("play") {
            java.srcDir("../wear-protocol")
        }
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            install("-r", "../../requirements-android.lock.txt")
        }
    }
    sourceSets {
        maybeCreate("main").apply {
            srcDir("../../")
            include("jenny/**")
        }
        // Le estensioni Python, solo nel flavor che le vuole.
        maybeCreate("play").apply {
            srcDir("../../")
            include("jenny_extensions/**")
        }
    }
}

// Lo stato del working tree, per l'avviso qui sotto. Stringa vuota = pulito;
// null = non lo sappiamo (fuori da un repo, o `git` non c'è), che è un caso
// diverso e non va raccontato come "pulito".
val workingTreeDirt: String? = try {
    val proc = ProcessBuilder("git", "status", "--porcelain")
        .directory(rootDir.parentFile)
        .redirectErrorStream(true)
        .start()
    val output = proc.inputStream.bufferedReader().readText()
    if (proc.waitFor() == 0) output.trim() else null
} catch (_: Exception) {
    null
}

// Warn about an unsigned release only when a release build was actually
// requested — a configuration-time warning would fire on every debug build too.
gradle.taskGraph.whenReady {
    val buildingRelease = allTasks.any { it.name.contains("Release") }
    if (buildingRelease && !hasReleaseSigning) {
        logger.warn(
            "\n[jenny] WARNING: release signing credentials not found — the APK " +
                "will be UNSIGNED and cannot be installed on a device.\n" +
                "[jenny] Set JENNY_KEYSTORE_PATH / JENNY_KEYSTORE_PASSWORD / " +
                "JENNY_KEY_ALIAS / JENNY_KEY_PASSWORD, or create " +
                "android/keystore.properties (see app/build.gradle.kts).\n"
        )
    }
    // Chaquopy impacchetta il **working tree**, non HEAD: `srcDir("../../")` qui
    // sopra e `copyPackageSourceAssets` leggono i file da disco. Su un albero
    // sporco l'APK corrisponde quindi a **nessun commit**, mentre chi guarda il
    // telefono attribuisce il comportamento a commit precisi — e `versionName`
    // non può distinguere due build dallo stesso albero modificato.
    //
    // La pratica decisa è buildare da un worktree staccato su uno SHA. Ma era una
    // cosa da ricordarsi, e il 25/08 sono uscite tre release diverse tutte
    // `0.9.0 / versionCode 12` proprio perché nessuno la ricordava. Un avviso la
    // rende meccanica, come già è per la firma.
    //
    // Avviso e non errore, di proposito: buildare da un albero sporco è il modo
    // giusto di **verificare una modifica** prima di committarla, ed è quel che si
    // fa tutto il giorno. Quel che non deve succedere è farlo *senza saperlo*.
    if (buildingRelease && !workingTreeDirt.isNullOrEmpty()) {
        val files = workingTreeDirt.lines().size
        logger.warn(
            "\n[jenny] WARNING: release build from a DIRTY working tree " +
                "($files file(s) modified or untracked).\n" +
                "[jenny] Chaquopy packages the working tree, not HEAD, so this APK " +
                "corresponds to no commit and cannot be reproduced from git.\n" +
                "[jenny] Fine for verifying a change; for anything you install and " +
                "keep, commit first and build from a detached worktree at that SHA.\n"
        )
    }
}

// Copy skill scripts as raw Android assets (Chaquopy compiles .py files
// into .imy, making them unreadable via importlib.resources. By also
// mirroring them as assets, scripts remain extractable at runtime.)
val copyScriptAssets by tasks.registering(Sync::class) {
    from("../../jenny/skills") {
        include("**/scripts/*.py")
    }
    into("$buildDir/generated/assets/skills")
}

// Mirror the whole jenny package as plain .py assets so the agent can
// read its own source on-device (extracted at gateway startup by
// jenny.utils.android_assets.extract_jenny_source).
val copyPackageSourceAssets by tasks.registering(Sync::class) {
    from("../../jenny") {
        include("**/*.py")
        exclude("**/__pycache__/**")
    }
    into("$buildDir/generated/assets/jenny_src/jenny")
}

// I due Copy sopra devono girare prima di QUALUNQUE consumatore della cartella
// generata: `mergeAssets`, ma anche `generate*LintVitalReportModel`. Agganciarli
// per nome uno per uno è fragile (AGP ne aggiunge di nuovi tra le versioni);
// `preBuild` è l'ancora che precede l'intera pipeline della variante, quindi li
// copre tutti, presenti e futuri. Senza questo blocco il build riesce comunque,
// ma silenziosamente con gli asset vecchi: è già capitato.
tasks.named("preBuild") {
    dependsOn(copyScriptAssets, copyPackageSourceAssets)
}

dependencies {
    implementation("androidx.core:core-ktx:1.12.0")
    implementation("androidx.appcompat:appcompat:1.6.1")
    implementation("androidx.constraintlayout:constraintlayout:2.1.4")
    // Chrome Custom Tabs: apre i link esterni della chat in un browser
    // in-app (con pulsante di chiusura) invece di dirottare la WebView SPA.
    implementation("androidx.browser:browser:1.7.0")

    // Multi-profile WebView (ProfileStore): la sessione di navigazione dei tool
    // browser_* tiene cookie e storage separati dal barattolo globale che usa
    // web_fetch, e li butta alla chiusura. Verificato il 29/08: il Titan 2
    // (WebView 143) espone MULTI_PROFILE a runtime.
    implementation("androidx.webkit:webkit:1.14.0")

    // WorkManager: rete di sicurezza anti-doze indipendente dalle sveglie
    // (GatewayWorker). Gira sul backend JobScheduler, e i gestori batteria dei
    // produttori sono molto piu restii a interferire con un concetto di sistema
    // che con un service nudo. Ferma alla 2.9.x finché compileSdk era 34 (dalla
    // 2.10 WorkManager vuole il 35): ora si può alzare, con una prova sua
    // dell'anti-doze sul telefono, non insieme al cambio di targetSdk.
    implementation("androidx.work:work-runtime-ktx:2.9.1")

    // Client SSH nativo (SshBridge.kt). jsch e puro Java e client-only.
    // BouncyCastle NON e opzionale su Android: X25519 e entrato in Conscrypt
    // solo con Android 14 e qui il minSdk e 26, quindi senza BC lo scambio di
    // chiavi curve25519-sha256 (quello che ogni server moderno negozia) e
    // Ed25519 non sono disponibili. Vedi SshBridge.kt e proguard-rules.pro.
    implementation("com.github.mwiede:jsch:2.28.6")
    implementation("org.bouncycastle:bcprov-jdk18on:1.85")

    // Markdown nelle bolle della finestra flottante (FloatingOverlayController).
    // Le bolle sono TextView e mostravano il sorgente — `1. Scegli **una** cosa`
    // — mentre la WebUI renderizza (marked 15, `gfm: true`, `breaks: true`):
    // la stessa risposta si leggeva in due modi a seconda di dove la guardavi.
    //
    // A mano si fa solo l'enfasi inline; il resto — annidamento delle liste,
    // escape, tabelle — e' un parser, e un parser scritto con le regex sbaglia
    // in silenzio sulle parole di qualcun altro. Markwon e' CommonMark
    // (commonmark-java) reso in Spanned, cioe' esattamente cio' che una
    // TextView sa disegnare.
    //
    // Gli `ext-*` sono il pezzo GFM che CommonMark non ha, ed e' quello che il
    // modello emette davvero. Fuori di proposito: syntax-highlight (Prism4j
    // vuole un annotation processor), ext-latex (JLatexMath, un paio di MB) e
    // le immagini (servirebbe un image loader e una fetch di rete da un
    // overlay). Per quelle tre c'e' il tasto «Continua su app».
    implementation("io.noties.markwon:core:4.6.2")
    implementation("io.noties.markwon:ext-strikethrough:4.6.2")
    implementation("io.noties.markwon:ext-tables:4.6.2")
    implementation("io.noties.markwon:ext-tasklist:4.6.2")
    implementation("io.noties.markwon:linkify:4.6.2")
    implementation("io.noties.markwon:html:4.6.2")

    // Il lettore del QR d'abbinamento fra due Jenny (QrScanActivity): CameraX
    // per l'anteprima e i fotogrammi, ZXing per leggere il QR (Android non ha un
    // lettore suo). Nessuna delle due tocca Google Play Services: vanno anche
    // nella `foss`. CameraX ferma alla 1.5.x finché il plugin Kotlin è il 2.0:
    // la 1.6 porta kotlin-stdlib 2.1 e la 1.7 la 2.2, che il compilatore 2.0
    // non legge.
    implementation("androidx.camera:camera-camera2:1.5.3")
    implementation("androidx.camera:camera-lifecycle:1.5.3")
    implementation("androidx.camera:camera-view:1.5.3")
    implementation("com.google.zxing:core:3.5.4")

    // Test JVM delle regole native senza Android (`./gradlew testFossDebugUnitTest`).
    // La CI non costruisce l'APK, quindi non li gira: si lanciano a mano prima
    // di un install. Il primo è `ImeBindingPolicyTest`.
    testImplementation("junit:junit:4.13.2")

    // Solo nel flavor `play`: il consenso a Google Drive e il token per la
    // copia notturna (`src/play/.../DriveBridge.kt`). La `foss` non ha
    // nessuna libreria Google.
    "playImplementation"("com.google.android.gms:play-services-auth:21.2.0")

    // Solo nel flavor `play`: il Data Layer con l'orologio
    // (`src/play/.../WearListener.kt`, `WearBridge.kt`). Stessa ragione della
    // riga sopra: la `foss` non ha nessuna libreria Google, e senza questa
    // libreria Jenny sull'orologio semplicemente non c'è.
    "playImplementation"("com.google.android.gms:play-services-wearable:19.0.0")
}
