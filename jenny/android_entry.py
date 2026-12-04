"""Gateway entry point for jenny."""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.config.bootstrap import ensure_minimal_config

# Re-exported for backward compatibility; canonical definition lives in
# ``jenny.runtime.context`` (leaf module, no dependency on this entry-point).
from jenny.runtime.context import get_android_context as get_android_context

MAX_RETRIES = 3
RETRY_DELAY_S = 5


_STDERR_SINK_ID: int | None = None


class _CurrentStderr:
    """Scrive sul ``sys.stderr`` *di adesso*, non su quello dell'import.

    Chaquopy ridirige ``sys.stderr`` su logcat; un sink che tenesse l'oggetto
    visto al momento dell'``add`` scriverebbe su uno stream sostituito (e sotto
    pytest su una cattura già chiusa).
    """

    def write(self, text: str) -> None:
        # Lo stderr finisce nel logcat, che Jenny legge (``debug``): senza
        # segreti anche lì (``jenny.security.redact``).
        from jenny.security.redact import redact

        sys.stderr.write(redact(str(text)))

    def flush(self) -> None:
        sys.stderr.flush()


def configure_log_sinks() -> None:
    """Sostituisce il sink di default di loguru con uno senza ``diagnose``.

    Il default ha ``backtrace=True, diagnose=True``: ogni traceback porta i
    valori delle variabili locali dei suoi frame, e un'eccezione in una route
    autenticata ci mette dentro il segreto del gateway, una chiave API o una
    password SSH passate in query. Stesso livello e stesso formato del
    default, solo senza quelle due opzioni. Idempotente: il ciclo di retry e
    un secondo avvio nello stesso processo non aggiungono sink.
    """
    global _STDERR_SINK_ID
    if _STDERR_SINK_ID is not None:
        return
    try:
        logger.remove(0)  # il sink di default, aggiunto da loguru all'import
    except ValueError:
        pass  # già tolto da chi ci ha preceduto
    _STDERR_SINK_ID = logger.add(
        _CurrentStderr(), level="DEBUG", backtrace=False, diagnose=False
    )


def _install_log_files(workspace_path: Path) -> None:
    """Log su disco, ripulitura dai segreti conosciuti e la riga di avvio. Non solleva."""
    try:
        from jenny import __version__
        from jenny.diagnostics.logfiles import install
        from jenny.security.redact import watch_sources
        from jenny.utils.locations import logs_dir_for, runtime_root_for

        watch_sources(workspace_path / "config.json", runtime_root_for(workspace_path) / "peers")
        if not install(logs_dir_for(workspace_path)):
            logger.warning("Log files unavailable: logging to memory and stderr only")
        # Un dato in più, non una diagnosi: su Android il processo lo chiude quasi
        # sempre il sistema, quindi un avvio senza uno «stop» prima è normale.
        logger.info(
            "BOOT jenny {} pid {} python {}",
            __version__, os.getpid(), sys.version.split()[0],
        )
    except Exception:
        logger.opt(exception=True).warning("Could not install log files")


def set_android_context(context: Any) -> None:
    """Store the Android Context passed from Kotlin/Chaquopy.

    This is used by Android-only tools (e.g. the WebView-backed web tools)
    to instantiate native Android objects such as a hidden WebView. Lo stato
    vive nel ``RuntimeContext`` (unica fonte di verità).
    """
    from jenny.runtime.context import get_runtime_context

    get_runtime_context().android_context = context


def _reset_loop_bound_state() -> None:
    """Rimette a nuovo lo stato di modulo legato a un event loop.

    Va chiamata prima di **ogni** ``asyncio.run`` del gateway, non una volta
    sola: un tentativo che muore lascia lock, bridge e loop del suo giro nelle
    globali, e il tentativo successivo li erediterebbe (``RuntimeError: ...
    bound to a different event loop`` alla prima contesa).
    """
    # Reset Android-only bridge state so a fresh gateway start cannot inherit
    # a stale bridge or locked asyncio state from a previous crashed loop.
    # Tutti i bridge (web-search + installed-apps + notifier + location + power
    # + ssh + updater) vengono resettati qui, simmetricamente, insieme alle
    # altre primitive asyncio tenute in globali di modulo (config store, lock
    # del controllo aggiornamenti, registro dei job SSH).
    try:
        from jenny.agent.tools.android_web import reset_android_web_state
        from jenny.agent.tools.browser import reset_browser_state
        from jenny.agent.tools.ssh_jobs import reset_job_store
        from jenny.agent.tools.ssh_transport import reset_ssh_backend
        from jenny.apps.storage import reset_storage_locks
        from jenny.config.store import reset_config_store_state
        from jenny.runtime.exits import reset_exits_state
        from jenny.runtime.floating import reset_floating_state
        from jenny.runtime.location import reset_location_state
        from jenny.runtime.native_input import reset_native_input
        from jenny.runtime.notifier import reset_notifier_state
        from jenny.runtime.phone import reset_phone_state
        from jenny.runtime.power import reset_power_state
        from jenny.runtime.screen import reset_screen_state
        from jenny.runtime.timezone_follow import reset_timezone_follow
        from jenny.runtime.update_install import reset_install_state
        from jenny.runtime.wear import reset_wear_state
        from jenny.webui.android_apps_api import reset_installed_apps_state
        from jenny.webui.settings_api import reset_update_check_state

        reset_android_web_state()
        reset_browser_state()
        reset_installed_apps_state()
        reset_notifier_state()
        reset_native_input()
        reset_timezone_follow()
        # Gemello di reset_notifier_state: il FloatingBridge cachato punta al
        # contesto del giro precedente, e il lock dentro BridgeCache è legato a
        # un loop morto.
        reset_floating_state()
        # Stesso motivo, per il WearBridge dell'orologio.
        reset_wear_state()
        reset_screen_state()
        reset_phone_state()
        reset_exits_state()
        reset_location_state()
        # L'updater tiene una fase *sticky* e un ``UpdateBridge`` in cache: senza
        # questo reset un gateway che riparte nello stesso processo mostrerebbe
        # la fase del run precedente (e rifiuterebbe di installare, credendo di
        # aver già committato) parlando per giunta a un context ormai morto.
        reset_install_state()
        # Il power manager tiene refcount e wakelock: ereditare la contabilità
        # di un loop morto farebbe credere di tenere un lock che non c'è più.
        reset_power_state()
        # Il backend SSH tiene il pool di sessioni: ereditarlo da un loop morto
        # lascerebbe connessioni legate a un event loop che non esiste più.
        reset_ssh_backend()
        # Il registro dei job SSH è un singleton di modulo il cui lock resta
        # preso *durante* l'exec remoto: due poll concorrenti si accodano
        # davvero, e questo lega il lock al loop. Senza reset, dopo un restart
        # in-process ogni operazione sui job SSH morirebbe con "bound to a
        # different event loop"; lo stato vero sta su file, qui si scorda solo
        # la cache.
        reset_job_store()
        # Il lock delle scritture di config.json vive in una globale di modulo
        # e tutte le ~16 scritture ci passano: se resta legato al loop
        # precedente, config.json diventa di sola lettura per il resto della
        # vita del processo.
        reset_config_store_state()
        # Il controllo aggiornamenti tiene il suo lock attraverso la rete: se
        # il loop muore lì in mezzo, la guardia ``locked()`` risponde ``busy``
        # per sempre e il bottone resta morto.
        reset_update_check_state()
        # I lock per collezione delle Jenny App: stessa sorte del lock di
        # config.json, legati al loop del tentativo che li ha creati.
        reset_storage_locks()
    except Exception:
        # Non-fatale: al peggio si eredita un bridge stale (verrà ricreato).
        logger.opt(exception=True).debug("Could not reset Android bridge state")


def run_gateway(
    data_dir: str,
    android_context: Any = None,
    *,
    host: str = "127.0.0.1",
    port: int = 18790,
) -> None:
    """Start the jenny gateway.

    This is the single entry point for the Android runtime (called from
    Java/Kotlin via Chaquopy). The same function can be invoked manually for
    local testing, but the execution path is identical to the Android runtime.
    The WebSocket and HTTP surfaces share the same port so the WebView can
    reach both from one origin.

    Args:
        data_dir: Runtime data directory. The workspace is created at
            ``<data_dir>/workspace``.
        android_context: Optional Android Context object passed from Kotlin.
            When provided, Android-only tools can use native Android APIs.

    Raises:
        Exception: If the gateway fails to start after all retries.
    """
    # Per primo: prima di qualunque riga di log che possa portare un traceback.
    configure_log_sinks()

    if android_context is not None:
        set_android_context(android_context)

    # Rileva la timezone del device (best-effort) prima di ogni load_config:
    # il loader la usa come default quando la config non ne fissa una.
    try:
        from jenny.runtime.context import get_runtime_context
        from jenny.utils.device_timezone import detect_device_timezone
        from jenny.utils.helpers import tzdata_available

        device_tz = detect_device_timezone()
        get_runtime_context().device_timezone = device_tz
        logger.info(
            "Device timezone: {} (tzdata available: {})",
            device_tz or "unknown",
            tzdata_available(),
        )
    except Exception:
        logger.opt(exception=True).debug("Could not detect device timezone")

    # L'anello in memoria (sorgente ``memory`` del tool ``debug``): il DEBUG di
    # quest'avvio, senza adb né logcat.
    try:
        from jenny.agent.tools.diagnostics import install_log_buffer

        install_log_buffer()
    except Exception:
        # Non-fatale: la cattura log in-memory è best-effort (il tool
        # ``debug`` perde la sorgente memory). Logghiamo invece di ingoiare muto.
        logger.opt(exception=True).debug("Could not install in-memory log buffer")

    data_path = Path(data_dir)
    workspace_path = data_path / "workspace"
    workspace_dir = str(workspace_path)

    # I log su disco, prima del ripristino e di tutto il resto: è proprio un
    # avvio che va male che deve restare scritto (``jenny.diagnostics.logfiles``).
    _install_log_files(workspace_path)

    # Applica un eventuale ripristino pendente (backup/snapshot) PRIMA che
    # qualunque componente tocchi il workspace: lo swap atomico deve avvenire
    # a workspace freddo. Mai solleva; nel dubbio lascia il workspace attuale.
    from jenny.snapshot.restore_marker import apply_pending_restore

    apply_pending_restore(data_path)

    # Ensure workspace directory exists
    try:
        workspace_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("Cannot create workspace directory {}: {}", workspace_dir, exc)
        raise

    from jenny.config.paths import set_workspace_dir
    from jenny.gateway_runtime import _run_gateway
    from jenny.utils.helpers import sync_workspace_templates

    # Set global workspace dir for path resolution
    set_workspace_dir(workspace_dir)

    # Sync templates, skills, UI assets from package to writable storage.
    #
    # Il percorso si riprende da ``get_workspace_path()`` e non dalla variabile
    # locale qui sopra, che è la stessa cartella scritta in un altro modo: su
    # Android la cartella dati risponde a due nomi, Java passa
    # ``/data/user/0/<pkg>`` e ``set_workspace_dir`` lo risolve — apposta — in
    # ``/data/data/<pkg>`` (v. il commento lì, 26/08). Usando la locale, questa
    # sync e quella di ``runtime/container`` scrivono nello stesso posto
    # **dicendo due nomi diversi**, e nel log del boot le due passate sembrano
    # due destinazioni invece che una ripetizione. È così che la ripetizione è
    # rimasta invisibile fino al 20/09/2026.
    from jenny.config.paths import get_workspace_path

    try:
        sync_workspace_templates(get_workspace_path())
    except Exception:
        logger.opt(exception=True).warning(
            "Failed to extract package assets to {} — gateway may lack WebUI or prompts",
            workspace_dir,
        )
        # Continue anyway — API-based interactions still work

    # Extract jenny's readable .py sources (bundled as APK assets) so the
    # agent can inspect its own code via file tools / get_source on-device.
    if android_context is not None:
        try:
            from jenny.utils.android_assets import extract_jenny_source

            extract_jenny_source(data_path / "jenny_src")
        except Exception:
            logger.opt(exception=True).debug("Could not extract jenny source assets")

    # Ensure a minimal config exists (idempotent)
    try:
        ensure_minimal_config(workspace_path)
    except Exception:
        logger.opt(exception=True).warning(
            "Could not ensure default config — relying on existing config or defaults"
        )

    # Run the gateway with retry loop
    for attempt in range(1, MAX_RETRIES + 1):
        _reset_loop_bound_state()
        try:
            asyncio.run(
                _run_gateway(
                    config=None,
                    host=host,
                    port=port,
                    ws_port=port,
                )
            )
            return  # clean exit
        except KeyboardInterrupt:
            # Unico caso non ritentabile: è un'interruzione voluta. Su Android
            # non viene mai generata (l'interrupt di python_exec usa la sua
            # PythonExecInterrupted via PyThreadState_SetAsyncExc, mai
            # KeyboardInterrupt, e GatewayContainer.run la assorbe già per lo
            # shutdown pulito); qui resta solo il Ctrl-C dell'esecuzione
            # manuale, che non va combattuto con tre restart.
            logger.info("Gateway interrupted, not restarting")
            raise
        except BaseException as exc:
            # BaseException e non Exception: SystemExit — sollevata dal codice
            # dell'agente dentro python_exec — non è una Exception, quindi con
            # `except Exception` i retry venivano saltati e run_gateway tornava
            # a Kotlin lasciando il servizio senza agente dietro (vedi B1/B2).
            logger.opt(exception=True).error(
                "Gateway crashed (attempt {}/{}): {}: {}",
                attempt,
                MAX_RETRIES,
                type(exc).__name__,
                exc,
            )
            # Android non lo vede come un crash (il processo resta vivo): lo
            # scriviamo noi fra le uscite, perché ``debug action=exits`` e la riga
            # in chat lo trovino (``runtime/exits.py``).
            from jenny.diagnostics.logfiles import installed_dir
            from jenny.runtime.exits import note_python_crash

            logs_dir = installed_dir()
            if logs_dir is not None:
                note_python_crash(logs_dir, exc, gave_up=attempt >= MAX_RETRIES)
            if attempt < MAX_RETRIES:
                logger.info("Restarting in {} seconds...", RETRY_DELAY_S)
                time.sleep(RETRY_DELAY_S)
            else:
                logger.error("Gateway failed after {} attempts, giving up", MAX_RETRIES)
                raise
