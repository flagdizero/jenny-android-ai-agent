"""I log su disco: quel che il gateway scrive, tenuto anche dopo un riavvio.

Fino a dicembre 2026 Jenny vedeva di sé solo un anello di 500 righe in memoria
(``get_recent_logs``): un riavvio lo svuotava, e un riavvio è proprio quel che
segue i guasti che contano. Qui le stesse righe vanno anche in
``<runtime_root>/logs/``, fuori dal workspace (niente snapshot, backup, Drive; un
ripristino non le tocca), in tre file a rotazione:

- ``jenny.log`` — da INFO in su, 2 MB a file, due file vecchi;
- ``errors.log`` — da WARNING in su, tenuti circa 30 giorni;
- ``verbose.log`` — tutto da DEBUG, ma **solo** per le due ore dopo che qualcuno
  l'ha chiesto (:func:`set_verbose`): scrivere sempre il DEBUG consumerebbe la
  memoria del telefono per righe che servono una volta al mese. La scadenza è un
  file (``verbose_until``), quindi un riavvio non la allunga né la perde.

Il resto (jenny + verbose, più i logcat salvati da ``runtime/exits.py``) sta in
circa 10 MB.

Ogni riga passa da :func:`jenny.security.redact.redact` prima di essere scritta:
la legge il modello, e resta settimane.

Il rotatore è scritto qui e non è quello di loguru: serve la ripulitura sul testo
finito (eccezione compresa), che il sink di file di loguru non lascia fare, e
``enqueue=True`` userebbe i semafori di ``multiprocessing``, che su Android non ci
sono.

Si installa anche il resto di quel che oggi andava solo su stderr: le eccezioni
non gestite (``sys`` e ``threading``) e i log della libreria standard
(``logging``, da WARNING in su: asyncio, websockets, httpx), che passavano da
loguru solo per caso o per niente.
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.security.redact import redact

# Senza ``\n{exception}`` in coda: loguru lo aggiunge da sé a un formato stringa.
# Scritto anche qui, ogni riga aveva una riga vuota dopo e ogni traceback compariva
# due volte (visto nei file di jenny_s22, 04/12/2026).
FORMAT = "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} - {message}"

MAIN_LOG = "jenny.log"
ERRORS_LOG = "errors.log"
VERBOSE_LOG = "verbose.log"
VERBOSE_UNTIL = "verbose_until"

MB = 1024 * 1024
MAIN_MAX_BYTES = 2 * MB
MAIN_KEEP = 2
VERBOSE_MAX_BYTES = 1 * MB
VERBOSE_KEEP = 1
ERRORS_MAX_BYTES = 1 * MB
ERRORS_KEEP = 5
#: Un ``errors.log`` si chiude dopo una settimana anche se è piccolo, e i file
#: chiusi più vecchi di 30 giorni si cancellano: così un errore resta fra 30 e 37
#: giorni, non per sempre in un file che non si riempie mai.
ERRORS_ROTATE_AFTER_S = 7 * 86400
ERRORS_MAX_AGE_S = 30 * 86400

VERBOSE_WINDOW_S = 2 * 3600

#: Le sorgenti su disco, col file che le apre.
SOURCE_FILES: dict[str, str] = {
    "jenny": MAIN_LOG,
    "errors": ERRORS_LOG,
    "verbose": VERBOSE_LOG,
}

_STAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}) \| ([A-Z]+)\s*\|")


def parse_line(line: str) -> tuple[float | None, str | None]:
    """L'ora (epoch) e il livello di una riga, o ``(None, None)`` se ne è il seguito."""
    match = _STAMP_RE.match(line)
    if match is None:
        return None, None
    try:
        stamp = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S.%f").timestamp()
    except ValueError:
        return None, match.group(2)
    return stamp, match.group(2)


class RotatingFile:
    """Un file di log che si chiude e ricomincia sopra una certa misura.

    ``name.log`` è il file aperto; i chiusi sono ``name.log.1`` (il più recente)
    … ``name.log.<keep>``. Un errore di disco non ferma chi scrive: la riga si
    perde, e si riprova un minuto dopo.
    """

    def __init__(
        self,
        path: Path,
        *,
        max_bytes: int,
        keep: int,
        rotate_after_s: float | None = None,
        max_age_s: float | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = Path(path)
        self.max_bytes = max_bytes
        self.keep = keep
        self.rotate_after_s = rotate_after_s
        self.max_age_s = max_age_s
        self._clock = clock
        self._lock = threading.Lock()
        self._handle: Any = None
        self._size = 0
        self._started = 0.0
        self._broken_until = 0.0
        self.dropped = 0

    # -- scrittura ---------------------------------------------------------

    def write(self, text: str) -> None:
        text = redact(str(text))
        if not text.endswith("\n"):
            text += "\n"
        data_len = len(text.encode("utf-8", errors="replace"))
        with self._lock:
            if time.monotonic() < self._broken_until:
                self.dropped += 1
                return
            try:
                if self._handle is None:
                    self._open()
                if self._should_rotate(data_len):
                    self._rotate()
                handle = self._handle
                if handle is None:
                    raise OSError("log file not open")
                handle.write(text)
                handle.flush()
                self._size += data_len
            except (OSError, ValueError):
                self.dropped += 1
                self._broken_until = time.monotonic() + 60.0
                self._close()

    def close(self) -> None:
        with self._lock:
            self._close()

    def _open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = open(self.path, "a", encoding="utf-8", errors="replace")  # noqa: SIM115
        try:
            self._size = self.path.stat().st_size
        except OSError:
            self._size = 0
        self._started = self._first_stamp() or self._clock()
        self._prune()

    def _first_stamp(self) -> float | None:
        if self._size == 0:
            return None
        try:
            with open(self.path, encoding="utf-8", errors="replace") as handle:
                first = handle.readline()
        except OSError:
            return None
        return parse_line(first)[0]

    def _close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass

    def _should_rotate(self, incoming: int) -> bool:
        if self._size == 0:
            return False
        if self._size + incoming > self.max_bytes:
            return True
        if self.rotate_after_s is not None:
            return self._clock() - self._started > self.rotate_after_s
        return False

    def _rotated(self, n: int) -> Path:
        return self.path.with_name(f"{self.path.name}.{n}")

    def _rotate(self) -> None:
        self._close()
        oldest = self._rotated(self.keep)
        if oldest.exists():
            oldest.unlink()
        for n in range(self.keep - 1, 0, -1):
            src = self._rotated(n)
            if src.exists():
                os.replace(src, self._rotated(n + 1))
        if self.keep > 0:
            os.replace(self.path, self._rotated(1))
        else:
            self.path.unlink(missing_ok=True)
        self._open()

    def _prune(self) -> None:
        """Toglie i file chiusi oltre il numero, e quelli troppo vecchi."""
        now = self._clock()
        for n in range(1, self.keep + 20):
            path = self._rotated(n)
            if not path.exists():
                if n > self.keep:
                    break
                continue
            if n > self.keep:
                path.unlink(missing_ok=True)
                continue
            if self.max_age_s is not None:
                try:
                    if now - path.stat().st_mtime > self.max_age_s:
                        path.unlink(missing_ok=True)
                except OSError:
                    pass


# ---------------------------------------------------------------------------
# DEBUG su disco, a tempo
# ---------------------------------------------------------------------------


class _State:
    def __init__(self) -> None:
        self.logs_dir: Path | None = None
        self.verbose_until = 0.0
        self.sink_ids: list[int] = []
        self.files: list[RotatingFile] = []
        self.hooks_installed = False
        self.bridge: logging.Handler | None = None
        self.previous_sys_hook: Any = None
        self.previous_thread_hook: Any = None


_STATE = _State()


def read_verbose_until(logs_dir: Path) -> float:
    """L'ora (epoch) fino a cui il DEBUG va su disco; 0 se è spento o illeggibile."""
    try:
        return float((Path(logs_dir) / VERBOSE_UNTIL).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0.0


def set_verbose(logs_dir: Path, on: bool, *, now: float | None = None) -> float:
    """Accende (per :data:`VERBOSE_WINDOW_S`) o spegne il DEBUG su disco.

    Restituisce la scadenza (0 se spento). Se i sink sono di questa cartella, il
    cambio vale subito.
    """
    logs_dir = Path(logs_dir)
    until = ((now if now is not None else time.time()) + VERBOSE_WINDOW_S) if on else 0.0
    logs_dir.mkdir(parents=True, exist_ok=True)
    target = logs_dir / VERBOSE_UNTIL
    if on:
        tmp = target.with_name(VERBOSE_UNTIL + ".tmp")
        tmp.write_text(f"{until:.0f}\n", encoding="utf-8")
        os.replace(tmp, target)
    else:
        target.unlink(missing_ok=True)
    if _STATE.logs_dir is not None and _STATE.logs_dir == logs_dir:
        _STATE.verbose_until = until
    return until


def _verbose_on(_record: Any) -> bool:
    return time.time() < _STATE.verbose_until


# ---------------------------------------------------------------------------
# Installazione
# ---------------------------------------------------------------------------


def install_file_sinks(logs_dir: Path) -> bool:
    """Aggiunge i tre sink su file in *logs_dir*. Idempotente; non solleva.

    Restituisce ``False`` se la cartella non si è potuta creare: il gateway parte
    lo stesso, con l'anello in memoria e lo stderr.
    """
    if _STATE.sink_ids:
        return True
    logs_dir = Path(logs_dir)
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    main = RotatingFile(logs_dir / MAIN_LOG, max_bytes=MAIN_MAX_BYTES, keep=MAIN_KEEP)
    errors = RotatingFile(
        logs_dir / ERRORS_LOG,
        max_bytes=ERRORS_MAX_BYTES,
        keep=ERRORS_KEEP,
        rotate_after_s=ERRORS_ROTATE_AFTER_S,
        max_age_s=ERRORS_MAX_AGE_S,
    )
    verbose = RotatingFile(logs_dir / VERBOSE_LOG, max_bytes=VERBOSE_MAX_BYTES, keep=VERBOSE_KEEP)
    _STATE.logs_dir = logs_dir
    _STATE.verbose_until = read_verbose_until(logs_dir)
    common: dict[str, Any] = {
        "format": FORMAT, "backtrace": False, "diagnose": False, "colorize": False,
    }
    _STATE.sink_ids = [
        logger.add(main.write, level="INFO", **common),
        logger.add(errors.write, level="WARNING", **common),
        logger.add(verbose.write, level="DEBUG", filter=_verbose_on, **common),
    ]
    _STATE.files = [main, errors, verbose]
    return True


class _ToLoguru(logging.Handler):
    """Porta in loguru un record della libreria standard, col suo nome e la sua riga."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level: str | int = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 — un messaggio che non si formatta resta grezzo
            message = str(record.msg)

        def where(entry: Any) -> None:
            entry.update(name=record.name, function=record.funcName, line=record.lineno)

        logger.patch(where).opt(exception=record.exc_info).log(level, "{}", message)


def install_stdlib_bridge() -> None:
    """I log di ``logging`` da WARNING in su passano da loguru (quindi dai file)."""
    if _STATE.bridge is not None:
        return
    handler = _ToLoguru(level=logging.WARNING)
    logging.getLogger().addHandler(handler)
    _STATE.bridge = handler


def install_exception_hooks() -> None:
    """Le eccezioni che nessuno prende finiscono nel log, a livello CRITICAL/ERROR.

    Il gestore di prima si chiama ancora, tranne quello di default, che stamperebbe
    di nuovo lo stesso traceback su stderr (lo fa già il sink di loguru).
    """
    if _STATE.hooks_installed:
        return
    previous_sys = sys.excepthook
    previous_thread = threading.excepthook

    def sys_hook(exc_type: Any, exc: Any, tb: Any) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            previous_sys(exc_type, exc, tb)
            return
        logger.opt(exception=(exc_type, exc, tb)).critical(
            "Uncaught exception: {}", exc_type.__name__
        )
        if previous_sys is not sys.__excepthook__:
            previous_sys(exc_type, exc, tb)

    def thread_hook(args: Any) -> None:
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread is not None else "?"
        logger.opt(exception=(args.exc_type, args.exc_value, args.exc_traceback)).error(
            "Uncaught exception in thread {}: {}", name, args.exc_type.__name__
        )
        if previous_thread is not threading.__excepthook__:
            previous_thread(args)

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook
    _STATE.previous_sys_hook = previous_sys
    _STATE.previous_thread_hook = previous_thread
    _STATE.hooks_installed = True


def install(logs_dir: Path) -> bool:
    """Tutto insieme, come lo vuole ``run_gateway``. Non solleva."""
    ok = install_file_sinks(logs_dir)
    try:
        install_stdlib_bridge()
        install_exception_hooks()
    except Exception:  # noqa: BLE001 — il gateway parte anche senza
        logger.opt(exception=True).warning("Could not install log hooks")
    return ok


def uninstall() -> None:
    """Toglie sink, ponte e hook (per i test e per un secondo avvio pulito)."""
    for sink_id in _STATE.sink_ids:
        try:
            logger.remove(sink_id)
        except ValueError:
            pass
    for handle in _STATE.files:
        handle.close()
    if _STATE.bridge is not None:
        logging.getLogger().removeHandler(_STATE.bridge)
    if _STATE.hooks_installed:
        sys.excepthook = _STATE.previous_sys_hook
        threading.excepthook = _STATE.previous_thread_hook
    _STATE.sink_ids = []
    _STATE.files = []
    _STATE.bridge = None
    _STATE.hooks_installed = False
    _STATE.logs_dir = None
    _STATE.verbose_until = 0.0


def installed_dir() -> Path | None:
    """La cartella dei sink installati, se ci sono."""
    return _STATE.logs_dir


# ---------------------------------------------------------------------------
# Lettura
# ---------------------------------------------------------------------------


def source_files(logs_dir: Path, source: str) -> list[Path]:
    """I file di *source*, dal più vecchio al più recente (quelli che esistono)."""
    name = SOURCE_FILES[source]
    base = Path(logs_dir) / name
    rotated: list[Path] = []
    n = 1
    while True:
        path = base.with_name(f"{name}.{n}")
        if not path.exists():
            break
        rotated.append(path)
        n += 1
    files = list(reversed(rotated))
    if base.exists():
        files.append(base)
    return files


def read_source(logs_dir: Path, source: str) -> list[str]:
    """Tutte le righe di *source*, dalla più vecchia. Un file illeggibile si salta."""
    lines: list[str] = []
    for path in source_files(logs_dir, source):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines.extend(text.splitlines())
    return lines


def source_size(logs_dir: Path, source: str) -> int:
    total = 0
    for path in source_files(logs_dir, source):
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total
