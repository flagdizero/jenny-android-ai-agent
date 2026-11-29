"""Il posto di un turno o di un lavoro: la chat principale, o un quaderno.

**Una sola risposta a «dove sono».** Fino al 26/11/2026 la domanda aveva due
risposte che non coincidevano: la cartella (``utils.wiki_paths.is_wiki_root`` sul
recinto di scrittura del turno: prompt, aiutanti, diario) e la chiave di sessione
(``session.keys.is_project_session_key``: memoria, strumenti, cron, app). Il turno
di un cron di quaderno aveva la cartella ma non la chiave, e ogni pezzo sceglieva
il predicato che gli stava più vicino: da lì la Jenny «dentro» diversa da quella
«fuori». Chi deve sapere dove si trova lo chiede a un :class:`Place`.

Ogni posto è un quaderno, la chat principale compresa: una cartella con le sue
pagine (``wiki/``), le sue istruzioni, la sua bacheca. Cambia solo **dove sta**:

- un quaderno è ``<workspace>/wikis/<nome>/``, e lì lavorano anche gli strumenti
  dei file (``root`` e ``work_root`` coincidono);
- il **principale** tiene le sue pagine in ``<workspace>/memory/wiki/`` e lavora
  sulla radice del workspace, dove la chat personale lavora da sempre
  (``output/``, ``apps/``, ``skills/``, ``downloads/``).

Le pagine del principale non stanno in ``<workspace>/wiki/`` di proposito: quella
cartella renderebbe vero ``is_wiki_root(workspace)``, e ogni punto che ancora lo
chiede — in questa versione o in una precedente rimessa sopra gli stessi dati —
tratterebbe la chat personale come un quaderno, in silenzio.

Foglia: importa solo le chiavi di sessione, i percorsi delle wiki e il nome della
cartella dei quaderni. Gli id (``personal``, ``nb:<nome>``) sono quelli dei piani
a passi (``plan/place.py``), che stanno già scritti nelle loro righe.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from jenny.bus.events import WEBUI_DEFAULT_CHAT_ID
from jenny.config.paths import DEFAULT_WIKIS_DIR
from jenny.session.keys import (
    DREAM_SESSION_PREFIX,
    UNIFIED_SESSION_KEY,
    is_project_session_key,
    notebook_of_cron_session,
    project_name,
    project_session_key,
)
from jenny.utils.wiki_paths import is_wiki_root, notebook_dir

__all__ = [
    "MAIN_ID",
    "MAIN_PAGES_HOME",
    "MAIN_REF",
    "NOTEBOOK_ID_PREFIX",
    "Place",
    "main_place",
    "notebook_place",
    "place_for_ref",
    "place_from_id",
    "place_of_path",
    "place_of_session",
]

PlaceKind = Literal["main", "notebook"]

MAIN_ID = "personal"
NOTEBOOK_ID_PREFIX = "nb:"

# La cartella da quaderno del principale, relativa al workspace.
MAIN_PAGES_HOME = "memory"

# Come un client nomina il principale dove altrimenti passerebbe il nome di un
# quaderno (``/api/page?wiki=``). Non può essere un quaderno: un nome valido
# comincia con una lettera o una cifra (``session.keys._PROJECT_NAME_RE``).
MAIN_REF = "_main"

PAGES_DIRNAME = "wiki"
BOARD_DIRNAME = "board"
INSTRUCTIONS_FILENAME = "AGENTS.md"


@dataclass(frozen=True)
class Place:
    """Dove si svolge un turno, o per chi lavora un aiutante."""

    kind: PlaceKind
    # ``""`` per il principale, il nome della cartella per un quaderno.
    name: str
    # La radice dell'installazione.
    workspace: Path
    # La cartella a forma di quaderno: ``wiki/``, ``board/``, ``raw/journal/``.
    root: Path
    # Dove scrivono gli strumenti dei file.
    work_root: Path

    @property
    def is_main(self) -> bool:
        return self.kind == "main"

    @property
    def is_notebook(self) -> bool:
        return self.kind == "notebook"

    @property
    def id(self) -> str:
        return MAIN_ID if self.is_main else f"{NOTEBOOK_ID_PREFIX}{self.name}"

    @property
    def ref(self) -> str:
        """Il nome con cui un client lo indirizza (v. :data:`MAIN_REF`)."""
        return MAIN_REF if self.is_main else self.name

    @property
    def session_key(self) -> str:
        return UNIFIED_SESSION_KEY if self.is_main else project_session_key(self.name)

    @property
    def chat_id(self) -> str:
        """La chat della WebUI di questo posto.

        Un quaderno è la sua chiave (``project:<nome>``); il principale è
        ``default`` e non ``unified:default``, che è la sessione: un turno mandato
        alla seconda finisce in una trascrizione che la casa non mostra.
        """
        return WEBUI_DEFAULT_CHAT_ID if self.is_main else self.session_key

    @property
    def pages_dir(self) -> Path:
        return self.root / PAGES_DIRNAME

    @property
    def board_dir(self) -> Path:
        return self.root / BOARD_DIRNAME

    @property
    def instructions(self) -> Path:
        """Le istruzioni del posto. Per il principale è l'``AGENTS.md`` della radice."""
        return self.work_root / INSTRUCTIONS_FILENAME

    @property
    def label(self) -> str:
        """Il nome detto a una persona: quello del quaderno, vuoto per il principale."""
        return self.name

    @property
    def exists(self) -> bool:
        """Se la cartella c'è. Un quaderno è tale solo con le sue pagine."""
        return self.work_root.is_dir() if self.is_main else is_wiki_root(self.root)

    def owns(self, path: str | Path) -> bool:
        """Se *path* è un file di questo posto.

        Per un quaderno: sta nella sua cartella. Per il principale: sta nel
        workspace e **non** nella cartella dei quaderni, che appartiene a loro.
        """
        target = Path(path).resolve(strict=False)
        if self.is_notebook:
            return _within(target, self.root)
        if not _within(target, self.workspace):
            return False
        return not _within(target, _wikis_root(self.workspace), strict=True)


def _within(target: Path, root: Path, *, strict: bool = False) -> bool:
    if target == root:
        return not strict
    return root in target.parents


def _wikis_root(workspace: Path, wikis_dir: str = DEFAULT_WIKIS_DIR) -> Path:
    return (workspace / wikis_dir).resolve(strict=False)


def main_place(workspace: str | Path) -> Place:
    ws = Path(workspace).resolve(strict=False)
    return Place(kind="main", name="", workspace=ws, root=ws / MAIN_PAGES_HOME, work_root=ws)


def notebook_place(
    workspace: str | Path, name: str, *, wikis_dir: str = DEFAULT_WIKIS_DIR
) -> Place | None:
    """Il posto del quaderno *name*, o ``None`` se il nome porta fuori dai quaderni.

    Non chiede che la cartella esista (v. :attr:`Place.exists`): una sessione il
    cui quaderno è sparito ha comunque un posto, ed è lì che le scritture
    falliscono, invece di ricadere nel principale. Né che il nome possa diventare
    una chiave di sessione (``is_valid_project_name``): quello si controlla dove
    il nome entra, e una cartella dal nome insolito resta un quaderno.
    """
    ws = Path(workspace).resolve(strict=False)
    if not name:
        return None
    root = notebook_dir(_wikis_root(ws, wikis_dir), name)
    if root is None:
        return None
    return Place(kind="notebook", name=name, workspace=ws, root=root, work_root=root)


def place_of_session(
    workspace: str | Path, session_key: str | None, *, wikis_dir: str = DEFAULT_WIKIS_DIR
) -> Place | None:
    """Il posto di una sessione, o ``None`` se la sessione non ne ha uno.

    Hanno un posto la conversazione unica, la chat di un quaderno, il turno di un
    cron di quaderno e un passaggio di Dream su un posto
    (``dream:<id del posto>:<timbro>``). Il resto del lavoro interno no.
    """
    # Una chiave che non è una stringa non è di nessun posto: arriva così da chi
    # costruisce un turno a mano, e qui non deve diventare un errore.
    if not session_key or not isinstance(session_key, str):
        return None
    if session_key == UNIFIED_SESSION_KEY:
        return main_place(workspace)
    if is_project_session_key(session_key):
        return notebook_place(workspace, project_name(session_key), wikis_dir=wikis_dir)
    notebook = notebook_of_cron_session(session_key)
    if notebook is not None:
        return notebook_place(workspace, notebook, wikis_dir=wikis_dir)
    if session_key.startswith(DREAM_SESSION_PREFIX):
        return _place_of_dream_session(workspace, session_key, wikis_dir)
    return None


def _place_of_dream_session(workspace: str | Path, key: str, wikis_dir: str) -> Place | None:
    rest = key[len(DREAM_SESSION_PREFIX):]
    if rest.startswith(MAIN_ID + ":"):
        return main_place(workspace)
    if rest.startswith(NOTEBOOK_ID_PREFIX):
        name = rest[len(NOTEBOOK_ID_PREFIX):].partition(":")[0]
        return notebook_place(workspace, name, wikis_dir=wikis_dir)
    return None


def place_from_id(
    workspace: str | Path, place_id: str | None, *, wikis_dir: str = DEFAULT_WIKIS_DIR
) -> Place | None:
    if not place_id:
        return None
    if place_id == MAIN_ID:
        return main_place(workspace)
    if place_id.startswith(NOTEBOOK_ID_PREFIX):
        return notebook_place(
            workspace, place_id[len(NOTEBOOK_ID_PREFIX):], wikis_dir=wikis_dir
        )
    return None


def place_for_ref(
    workspace: str | Path, ref: str | None, *, wikis_dir: str = DEFAULT_WIKIS_DIR
) -> Place | None:
    """Il posto nominato da un client: :data:`MAIN_REF`, o il nome di un quaderno."""
    if not ref:
        return None
    if ref == MAIN_REF:
        return main_place(workspace)
    return notebook_place(workspace, ref, wikis_dir=wikis_dir)


def place_of_path(
    workspace: str | Path, path: str | Path, *, wikis_dir: str = DEFAULT_WIKIS_DIR
) -> Place | None:
    """Il posto a cui appartiene *path*, o ``None`` se sta fuori dal workspace.

    Un file dentro ``wikis/<nome>/`` è di quel quaderno; ``wikis/`` stessa e ciò
    che sta direttamente dentro non sono di nessuno; il resto del workspace è del
    principale.
    """
    ws = Path(workspace).resolve(strict=False)
    target = Path(path).resolve(strict=False)
    if not _within(target, ws):
        return None
    wikis = _wikis_root(ws, wikis_dir)
    if _within(target, wikis):
        try:
            head = target.relative_to(wikis).parts[0]
        except (ValueError, IndexError):
            return None
        return notebook_place(ws, head, wikis_dir=wikis_dir)
    return main_place(ws)
