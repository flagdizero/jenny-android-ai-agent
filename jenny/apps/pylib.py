"""``lib/``: gli altri file Python di un'app, importabili da ``run.py``.

``run.py`` dichiara le funzioni; quel che serve loro — anche migliaia di righe —
sta in ``apps/<slug>/lib/``, e si importa come ``lib``::

    from lib import orari          # lib/orari.py
    from lib.geo import distanza   # lib/geo.py, o lib/geo/__init__.py

Dentro ``lib`` i file si importano fra loro allo stesso modo, o con gli import
relativi (``from . import orari``).

**Perché non basta mettere la cartella dell'app su ``sys.path``** (come fa
``python_exec`` per gli script di una skill): ``sys.modules`` è di tutto il
processo, e ogni app ha un pacchetto che si chiama ``lib``. Due app che girano
insieme — una funzione lunga di una, il giro dell'orologio dell'altra — si
prenderebbero il codice l'una dell'altra. Qui ogni app ha il suo pacchetto con un
nome che è solo suo (la cartella e l'ultima modifica dei file), e ``lib`` è il
nome con cui lo vede il suo codice: lo traduce l'``__import__`` che i globali di
``run.py`` e dei moduli di ``lib`` ricevono.

I moduli restano caricati finché i file non cambiano: una libreria grande si
compila una volta, non a ogni chiamata. Stanno in ``sys.modules`` col nome unico
(``dataclasses`` e ``typing`` vanno a cercarli lì). Girano con gli stessi builtin
di ``run.py``: gli stessi moduli permessi, lo stesso ``open`` chiuso nel workspace.
"""

from __future__ import annotations

import hashlib
import sys
import threading
import types
from pathlib import Path
from typing import Any, Callable

NAME = "lib"
_PREFIX = "_jenny_app_lib_"
MAX_FILE_BYTES = 512 * 1024
_lock = threading.RLock()


def has_lib(app_dir: Path) -> bool:
    return (Path(app_dir) / NAME).is_dir()


def _signature(lib: Path) -> tuple[str, str]:
    """Il nome di base del pacchetto (la cartella) e la firma dei suoi file."""
    home = hashlib.sha1(str(lib.resolve(strict=False)).encode()).hexdigest()[:12]
    stamp = hashlib.sha1()
    for path in sorted(lib.rglob("*.py")):
        try:
            st = path.stat()
        except OSError:
            continue
        stamp.update(f"{path.relative_to(lib)}:{st.st_mtime_ns}:{st.st_size};".encode())
    return home, stamp.hexdigest()[:12]


def _package(lib: Path) -> str:
    """Il nome unico del pacchetto di *lib* com'è adesso; scarica le versioni di prima."""
    home, stamp = _signature(lib)
    base = f"{_PREFIX}{home}_"
    name = base + stamp
    with _lock:
        if name not in sys.modules:
            for old in [m for m in sys.modules if m.startswith(base)]:
                sys.modules.pop(old, None)
    return name


class LibImporter:
    """L'``__import__`` dei globali di un'app: ``lib`` è il suo pacchetto, il resto
    passa da *fallback* (l'import guardato di ``python_exec``)."""

    def __init__(self, app_dir: Path, builtins: dict[str, Any],
                 fallback: Callable[..., Any]) -> None:
        self._lib = Path(app_dir) / NAME
        self._pkg = _package(self._lib)
        self._fallback = fallback
        self._builtins = dict(builtins)
        self._builtins["__import__"] = self

    @property
    def builtins(self) -> dict[str, Any]:
        """I builtin da dare a ``run.py``: quelli ricevuti, con questo import."""
        return self._builtins

    def __call__(self, name: str, globals: Any = None, locals: Any = None,  # noqa: A002
                 fromlist: Any = (), level: int = 0) -> Any:
        if level > 0:
            package = (globals or {}).get("__package__") or ""
            if not package.startswith(self._pkg):
                return self._fallback(name, globals, locals, fromlist, level)
            parts = package.split(".")
            if level - 1 >= len(parts):
                raise ImportError("attempted relative import beyond lib")
            base = ".".join(parts[: len(parts) - (level - 1)])
            dotted = f"{base}.{name}" if name else base
        elif name == NAME or name.startswith(NAME + "."):
            dotted = self._pkg + name[len(NAME):]
        else:
            return self._fallback(name, globals, locals, fromlist, level)
        module = self._load(dotted)
        if fromlist:
            for item in fromlist:
                if item != "*" and not hasattr(module, item) and hasattr(module, "__path__"):
                    try:
                        self._load(f"{dotted}.{item}")
                    except ModuleNotFoundError:
                        pass
            return module
        # ``import lib.geo`` lega ``lib``: la testa del percorso, come fa Python.
        if level > 0:
            return module
        return self._load(self._pkg)

    def _file(self, dotted: str) -> tuple[Path, bool]:
        rel = dotted[len(self._pkg):].strip(".")
        folder = self._lib.joinpath(*rel.split(".")) if rel else self._lib
        if folder.is_dir():
            return folder / "__init__.py", True
        return folder.with_suffix(".py"), False

    def _load(self, dotted: str) -> Any:
        with _lock:
            module = sys.modules.get(dotted)
            if module is not None:
                return module
            path, is_package = self._file(dotted)
            shown = NAME + dotted[len(self._pkg):]
            if not is_package and not path.is_file():
                raise ModuleNotFoundError(f"No module named '{shown}' (looked for "
                                          f"{path.name} in the app's lib/)")
            parent = dotted.rpartition(".")[0]
            if dotted != self._pkg:
                self._load(parent)
            module = types.ModuleType(dotted)
            module.__file__ = str(path)
            module.__package__ = dotted if is_package else parent
            if is_package:
                module.__path__ = [str(path.parent)]
            module.__dict__["__builtins__"] = self._builtins
            sys.modules[dotted] = module
            try:
                if path.is_file():
                    if path.stat().st_size > MAX_FILE_BYTES:
                        raise ImportError(f"{shown}: the file is over "
                                          f"{MAX_FILE_BYTES // 1024} KB")
                    source = path.read_text(encoding="utf-8")
                    code = compile(source, f"lib/{path.relative_to(self._lib)}", "exec",
                                   dont_inherit=True)
                    exec(code, module.__dict__)  # noqa: S102 — è il codice dell'app
            except BaseException:
                sys.modules.pop(dotted, None)
                raise
            if dotted != self._pkg:
                setattr(sys.modules[parent], dotted.rpartition(".")[2], module)
            return module
