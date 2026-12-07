"""Dove stanno i dati di un'app: nell'app, o nel quaderno dove l'app vive.

Un'app **generale** (la spesa, il portafoglio) tiene tutto nella sua cartella,
``apps/<slug>/data/``. Un'app **di quaderno** (``"lives": "notebook"`` nel
manifest, un corso) ha il codice una volta sola in ``apps/<slug>/``, e i dati di
ogni quaderno **nel quaderno**: ``wikis/<nome>/apps/<slug>/data/``. Così
cancellare il quaderno porta via i suoi dati, rinominarlo se li porta dietro, e
due quaderni con la stessa app non si vedono — senza che nessuno debba
ricordarselo: è dove stanno i file.

Di un'app di quaderno resta condiviso (nella sua cartella, in sola lettura) solo
quel che arriva con l'app: una collezione che nessuna azione scrive e che c'è
già in ``apps/<slug>/data/`` (il programma di un corso, le sue parole). Le
letture (lo stato) sono sempre del quaderno.

**Un solo posto** risponde a «dove sono i dati di quest'app per questo
quaderno»: chi li legge o li scrive — le funzioni, il riassunto, la
striscia, i flussi, le immagini — chiede qui, e non costruisce il percorso da
sé.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jenny.apps.manifest import COLLECTION_RE, LoadedApp

# Le letture (lo stato che le funzioni tornano): una collezione come le altre, ma di chi legge.
READINGS = "readings"
# Il nome della cartella delle app dentro un quaderno, come nell'installazione.
APPS_DIRNAME = "apps"
# La lingua scelta da chi usa l'app (un corso): una collezione di una riga, nel
# quaderno per un'app di quaderno, nell'app per una generale.
LANGUAGE = "language"


def lives_in_notebook(app: LoadedApp | None) -> bool:
    """L'app vive in un quaderno: i suoi dati sono di ogni quaderno dove sta."""
    return bool(app is not None and app.manifest is not None
                and app.manifest.lives == "notebook")


def written_collections(app: LoadedApp) -> set[str]:
    """Le collezioni che almeno una funzione dell'app scrive."""
    if app.manifest is None:
        return set()
    out: set[str] = set()
    for fn in app.manifest.functions:
        if fn.kind == "data" and fn.changes_data and fn.collection:
            out.add(fn.collection)
        out.update(fn.writes)
    return out


def is_shared(app: LoadedApp, collection: str) -> bool:
    """La collezione sta nella cartella dell'app, uguale per tutti.

    Sempre, per un'app generale. Per un'app di quaderno solo quel che arriva con
    lei: nessuna funzione la scrive e il file c'è già nella sua cartella.
    """
    if not lives_in_notebook(app):
        return True
    if collection == READINGS or collection in written_collections(app):
        return False
    return (app.dir / "data" / f"{collection}.jsonl").is_file()


def notebook_root(workspace: Path, notebook: str) -> Path | None:
    """La cartella del quaderno *notebook*, se il nome non porta fuori dai quaderni."""
    from jenny.config.paths import get_wikis_path
    from jenny.utils.wiki_paths import notebook_dir

    if not notebook:
        return None
    root = notebook_dir(get_wikis_path(workspace), notebook)
    # Solo un quaderno che c'è: scrivere i dati di uno cancellato lo farebbe rinascere.
    return root if root is not None and root.is_dir() else None


def notebook_app_dir(workspace: Path, notebook: str, slug: str) -> Path | None:
    """La cartella dell'app *slug* dentro il quaderno: ``wikis/<nome>/apps/<slug>``.

    Ha la forma della cartella di un'app (i dati in ``data/``), così chi legge o
    scrive una collezione la usa al posto di ``app.dir`` senza cambiare altro.
    """
    root = notebook_root(workspace, notebook)
    return root / APPS_DIRNAME / slug if root is not None else None


def collection_dir(workspace: Path, app: LoadedApp, collection: str,
                   notebook: str | None) -> Path | None:
    """La cartella (a forma di app) dove sta *collection* per *notebook*.

    ``app.dir`` per un'app generale e per una collezione condivisa; la cartella
    dell'app nel quaderno per una collezione di quaderno; ``None`` quando serve un
    quaderno e non c'è (chi chiama rifiuta, o legge niente).
    """
    if is_shared(app, collection):
        return app.dir
    if not notebook:
        return None
    return notebook_app_dir(workspace, notebook, app.slug)


def readings_dir(workspace: Path, app: LoadedApp, notebook: str | None) -> Path | None:
    """Dove stanno le letture (e le righe intere) dello stato per *notebook*."""
    return collection_dir(workspace, app, READINGS, notebook)


def media_dir(workspace: Path, app: LoadedApp, notebook: str | None) -> Path | None:
    """La cartella delle foto dell'app (``data/media/``) per *notebook*.

    Quella dell'app per un'app generale; per un'app di quaderno, quella dentro il
    quaderno — una foto scaricata lì è del quaderno —, ``None`` senza quaderno.
    """
    from jenny.apps.slip_view import MEDIA_DIR

    if not lives_in_notebook(app):
        return app.dir / "data" / MEDIA_DIR
    home = notebook_app_dir(workspace, notebook, app.slug) if notebook else None
    return home / "data" / MEDIA_DIR if home is not None else None


def _language_home(workspace: Path, app: LoadedApp, notebook: str | None) -> Path | None:
    if not lives_in_notebook(app):
        return app.dir
    return notebook_app_dir(workspace, notebook, app.slug) if notebook else None


def language_of(workspace: Path, app: LoadedApp | None, notebook: str | None) -> str | None:
    """Il codice della lingua scelta per *app* in *notebook*, o ``None``.

    ``None`` (nessuna scelta, o un'app senza set) vuol dire la lingua di partenza
    (``languages.DEFAULT_LANGUAGE``): un quaderno nato prima della scelta resta com'era.
    """
    from jenny.apps.languages import languages
    from jenny.apps.storage import read_collection

    if app is None or not languages(app.dir):
        return None
    home = _language_home(workspace, app, notebook)
    if home is None:
        return None
    try:
        rows = read_collection(home, LANGUAGE)
    except (OSError, ValueError):
        return None
    for row in rows:
        if row.get("id") == LANGUAGE and isinstance(row.get("code"), str):
            return row["code"]
    return None


def user_language(workspace: Path | None, app: LoadedApp | None, notebook: str | None) -> str:
    """La lingua delle scritte che l'utente legge per *app*: nomi dei componenti e delle
    tappe, ``ctx.language``.

    Quella scelta per l'app nel quaderno. Senza scelta, un'app senza set parla come la
    casa (la lingua di Jenny); un'app **con** set legge i dati nel set di partenza
    (``languages.pick``), e le scritte vanno con loro: un quaderno nato prima della
    scelta diceva «Lesson · parole today», il titolo in inglese e il dato in italiano.
    """
    from jenny.apps.languages import languages, pick
    from jenny.runtime.user_text import current_language

    chosen = language_of(workspace, app, notebook) if workspace is not None else None
    if chosen:
        return chosen
    if app is not None and languages(app.dir):
        return pick(app.dir) or current_language() or "en"
    return current_language() or "en"


def choose_language(workspace: Path, app: LoadedApp, notebook: str | None, code: str) -> bool:
    """Scrive la lingua scelta per *app* in *notebook*; ``False`` se l'app non ha quel set.

    È il gesto dell'utente nella Bottega quando prende un corso (``store.take``),
    prima che il flusso parta: non è un turno, e non passa dal registro dell'annulla.
    """
    import json

    from jenny.apps.languages import languages
    from jenny.utils.path import atomic_write

    if code not in languages(app.dir):
        return False
    home = _language_home(workspace, app, notebook)
    if home is None:
        return False
    path = home / "data" / f"{LANGUAGE}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps({"id": LANGUAGE, "code": code}) + "\n")
    return True


def read_rows(workspace: Path, app: LoadedApp, collection: str,
              notebook: str | None) -> list[dict[str, Any]]:
    """I record di *collection* per *notebook*, senza lock. Mai un'eccezione.

    Le righe di un quaderno portano ``notebook`` col suo nome **di adesso**: un
    filtro ``{"notebook": "$notebook"}`` (il riassunto, uno stato a serie per
    quaderno) le trova anche dopo una rinomina.
    """
    from jenny.apps.storage import read_collection

    if not COLLECTION_RE.match(collection or ""):
        return []
    folder = collection_dir(workspace, app, collection, notebook)
    if folder is None:
        return []
    try:
        # Quel che arriva con l'app si legge nella lingua scelta per il quaderno.
        language = language_of(workspace, app, notebook) if folder == app.dir else None
        rows = read_collection(folder, collection, language)
    except (OSError, ValueError):
        return []
    if folder != app.dir and notebook:
        rows = [{**r, "notebook": notebook} for r in rows]
    return rows


def notebooks_with(workspace: Path, slug: str) -> list[str]:
    """I quaderni che hanno a che fare con *slug*: dove è posata, o dove ha dati."""
    from jenny.config.paths import get_wikis_path
    from jenny.utils.wiki_paths import discover_wiki_roots

    names: set[str] = set()
    try:
        from jenny.board.placements import all_placements

        names |= {p["notebook"] for p in all_placements(workspace) if p["app"] == slug}
    except Exception:  # noqa: BLE001 — una bacheca illeggibile non toglie i dati
        pass
    for name, root in discover_wiki_roots(get_wikis_path(workspace)).items():
        if (root / APPS_DIRNAME / slug).is_dir():
            names.add(name)
    return sorted(names)
