"""Mettere un pacchetto al suo posto, toglierlo, rimetterlo, aggiornarlo.

Ogni tipo ha la sua radice nel workspace (:data:`ROOTS`): ``apps/<nome>/``,
``skills/<nome>/``. Il nome di cartella è la parte dopo il
punto dell'id; se è preso (da una cosa tua, da una skill di serie, da un
modello pronto, da una voce del registro) prende un suffisso, ``seduta-2``:
**installare non sovrascrive mai niente**.

I file si scrivono prima in una cartella nascosta accanto e si controllano lì
(un'app deve avere un ``app.json`` valido, una skill un frontmatter, un flusso
un modello che passa i controlli dei flussi); solo dopo la cartella prende il
suo nome, in un colpo. Un'installazione a metà non lascia niente di visibile.

Togliere sposta nel cestino del tipo e lascia la riga del registro con l'id
della voce, così «Già tue» sa rimetterla. Aggiornare mette nel cestino la
versione di prima e tiene ``data/`` dell'app.

Un pezzo che ne include altri (``includes``, il corso con la sua app) si
installa con :func:`install_with_parts`: tutti o nessuno. Un'app inclusa prende
il suo nome **esatto** (il flusso la legge per nome), o niente si installa
(``folder_taken``); un pezzo che c'è già resta com'è. Togliere il pezzo toglie
anche quelli che sono ``part_of`` lui e che nessun altro include, e Annulla li
rimette tutti.

Un pezzo che vive in un quaderno (``Package.lives``) e porta qualcosa che si
scrive — oggi una skill — non si «installa»: si **copia nel quaderno**
(:func:`put_in_notebook`, ``wikis/<nome>/skills/<cartella>/``) con accanto
``.piece.json`` (id, versione, hash), così aggiornare e «cambiata da te»
funzionano copia per copia, e cancellare il quaderno la porta via.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from jenny.apps.languages import LANG_DIRNAME
from jenny.store import ledger
from jenny.store.package import Package, PackageError, is_seed, payload_allowed, read_files
from jenny.store.trash import NAME_RE, purge_folder, restore_folder, trash_folder

ROOTS = {"app": "apps", "skill": "skills"}
_MAX_SUFFIX = 50


class StoreError(Exception):
    """Un gesto della bottega che non si può fare: ``code`` per l'interfaccia."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def root_of(workspace: Path, kind: str) -> Path:
    return Path(workspace) / ROOTS[kind]


# ── nomi ────────────────────────────────────────────────────────────────


def _reserved(kind: str) -> frozenset[str]:
    """I nomi che il tipo non può prendere anche se la cartella non c'è."""
    if kind == "skill":
        from jenny.utils.android_assets import bundled_skill_names

        return bundled_skill_names()
    return frozenset()


def _taken(workspace: Path, kind: str) -> Callable[[str], bool]:
    root = root_of(workspace, kind)
    reserved = _reserved(kind)
    taken = {item.folder for item in ledger.all_items(workspace) if item.kind == kind}
    return lambda name: name in reserved or name in taken or (root / name).exists()


def choose_folder(workspace: Path, kind: str, wanted: str) -> str:
    """*wanted*, o *wanted*-2, -3… : il primo nome che non tocca niente."""
    if not NAME_RE.match(wanted):
        raise StoreError("bad_name", f"bad name {wanted!r}")
    taken = _taken(workspace, kind)
    for n in range(1, _MAX_SUFFIX + 1):
        name = wanted if n == 1 else f"{wanted}-{n}"
        if not taken(name):
            return name
    raise StoreError("name_taken", f"no free name for {wanted!r}")


def exact_folder(workspace: Path, kind: str, wanted: str) -> str:
    """*wanted* e basta: un pezzo letto per nome da un altro non prende suffissi."""
    if not NAME_RE.match(wanted):
        raise StoreError("bad_name", f"bad name {wanted!r}")
    if _taken(workspace, kind)(wanted):
        raise StoreError("folder_taken", f"{ROOTS[kind]}/{wanted} is already taken")
    return wanted


# ── contenuto ───────────────────────────────────────────────────────────


def _strip_disabled(text: str) -> str:
    """``SKILL.md`` senza la riga ``disabled:`` del frontmatter.

    Spegnere una skill dalla bottega scrive ``disabled: true`` nel suo file:
    non è una modifica del contenuto, e non deve far dire «cambiata da te».
    """
    if not text.startswith("---"):
        return text
    end = text.find("\n---", 3)
    if end < 0:
        return text
    head = "\n".join(line for line in text[:end].split("\n")
                     if not line.strip().startswith("disabled:"))
    return head + text[end:]


def installed_files(folder: Path, kind: str) -> dict[str, bytes]:
    """I file della cartella che il tipo ammette: la macchina, mai i dati."""
    out: dict[str, bytes] = {}
    if not folder.is_dir():
        return out
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        rel = path.relative_to(folder).as_posix()
        if "__pycache__" in rel.split("/") or any(p.startswith(".") for p in rel.split("/")):
            continue
        # I dati di partenza, una volta installati, sono dell'utente: studiare non è
        # «cambiare l'app», ed esportarla non porta via i suoi dati.
        if payload_allowed(kind, rel) and not is_seed(kind, rel):
            out[rel] = path.read_bytes()
    return out


def content_hash(files: dict[str, bytes], kind: str) -> str:
    digest = hashlib.sha256()
    for rel in sorted(files):
        data = files[rel]
        if kind == "skill" and rel == "SKILL.md":
            data = _strip_disabled(data.decode("utf-8", "replace")).encode("utf-8")
        digest.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def folder_hash(workspace: Path, kind: str, folder: str) -> str:
    return content_hash(installed_files(root_of(workspace, kind) / folder, kind), kind)


# ── controlli prima di dare il nome ────────────────────────────────────


def _validate_staged(kind: str, staged: Path) -> None:
    if kind == "app":
        from jenny.apps.manifest import _parse_manifest

        try:
            _parse_manifest(json.loads((staged / "app.json").read_text(encoding="utf-8")), strict=True)
        except (OSError, ValueError) as exc:
            raise StoreError("bad_app", str(exc)) from exc
        for path in sorted([*(staged / "data").glob("*.jsonl"),
                            *(staged / "data" / LANG_DIRNAME).glob("*/*.jsonl")]):
            # Una riga per record, ogni riga un oggetto: come le scrive lo storage.
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
                if not all(isinstance(json.loads(line), dict) for line in lines if line.strip()):
                    raise ValueError("a record is not an object")
            except (OSError, ValueError) as exc:
                raise StoreError("bad_app", f"{path.name}: {exc}") from exc
    elif kind == "skill":
        from jenny.agent.skills import _parse_skill_metadata

        meta = _parse_skill_metadata((staged / "SKILL.md").read_text(encoding="utf-8"))
        if not meta or not isinstance(meta.get("description"), str) or not meta["description"].strip():
            raise StoreError("bad_skill", "SKILL.md needs a frontmatter with a description")


def _write_staged(root: Path, files: dict[str, bytes]) -> Path:
    staged = root / f".incoming-{uuid.uuid4().hex[:12]}"
    for rel, data in files.items():
        target = staged / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return staged


def _lives_in_notebook(staged: Path) -> bool:
    try:
        manifest = json.loads((staged / "app.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(manifest, dict) and manifest.get("lives") == "notebook"


def _whole(package: Package) -> None:
    """Un pezzo visto solo dalla vetrina (``partial``) non si installa: va scaricato prima."""
    if package.partial:
        raise StoreError("not_downloaded", f"{package.id} was not downloaded")


def _place(workspace: Path, package: Package, folder: str, *, keep_data_from: Path | None = None) -> None:
    _whole(package)
    root = root_of(workspace, package.kind)
    root.mkdir(parents=True, exist_ok=True)
    staged = _write_staged(root, package.payload)
    try:
        _validate_staged(package.kind, staged)
        if package.kind == "app":
            # L'icona della vetrina va con l'app: il cassetto e la bacheca la mostrano
            # anche quando la copia dell'indice non c'è più (``store/covers.py``).
            from jenny.store.covers import put_app_icon

            put_app_icon(staged, package)
        if keep_data_from is not None and (keep_data_from / "data").is_dir():
            # Un aggiornamento: i dati restano quelli dell'utente. Dei dati di partenza
            # nuovi entra solo una collezione che l'utente non ha ancora — salvo per
            # un'app di quaderno, dove quel che arriva con l'app è condiviso, in sola
            # lettura, e i dati dell'utente stanno nei quaderni: arriva sempre nuovo.
            shared = _lives_in_notebook(staged)
            seed = staged / "data"
            parked = staged / ".seed"
            if seed.is_dir():
                os.replace(seed, parked)
            os.replace(keep_data_from / "data", seed)
            if parked.is_dir():
                for path in sorted(parked.iterdir()):
                    dest = seed / path.name
                    # I set delle lingue sono dell'app, non dell'utente: arrivano sempre nuovi.
                    if shared or path.name == LANG_DIRNAME or not dest.exists():
                        if dest.is_dir():
                            shutil.rmtree(dest)
                        os.replace(path, dest)
                shutil.rmtree(parked, ignore_errors=True)
        target = root / folder
        if target.exists():
            raise StoreError("name_taken", f"'{folder}' appeared while installing")
        os.replace(staged, target)
    finally:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)


def _listing_meta(package: Package) -> dict[str, Any]:
    keys = ("title", "summary", "description", "preview", "group", "hosts",
            "includes", "part_of", "notebook", "languages")
    meta = {k: package.meta[k] for k in keys if k in package.meta}
    meta["has_code"] = package.has_code
    meta["lives"] = package.lives
    return meta


# ── le copie nei quaderni ───────────────────────────────────────────────

PIECE_FILE = ".piece.json"


def copied_to_notebook(package: Package) -> bool:
    """Un pezzo che non si installa ma si copia in ogni quaderno che lo prende."""
    return package.kind == "skill" and package.lives == "notebook"


def _read_piece(folder: Path) -> dict[str, Any] | None:
    try:
        data = json.loads((folder / PIECE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def notebook_copy(notebook_root: Path, piece_id: str) -> Path | None:
    """La cartella della copia di *piece_id* nel quaderno, se c'è."""
    root = Path(notebook_root) / ROOTS["skill"]
    if not root.is_dir():
        return None
    for folder in sorted(root.iterdir()):
        if folder.is_dir() and (_read_piece(folder) or {}).get("id") == piece_id:
            return folder
    return None


def _notebook_folder(workspace: Path, notebook_root: Path, wanted: str) -> str:
    """Un nome libero nel quaderno che non è neanche di una skill generale o di serie."""
    if not NAME_RE.match(wanted):
        raise StoreError("bad_name", f"bad name {wanted!r}")
    general = _taken(workspace, "skill")
    local = Path(notebook_root) / ROOTS["skill"]
    for n in range(1, _MAX_SUFFIX + 1):
        name = wanted if n == 1 else f"{wanted}-{n}"
        if not general(name) and not (local / name).exists():
            return name
    raise StoreError("name_taken", f"no free name for {wanted!r}")


def put_in_notebook(workspace: Path, package: Package, notebook_root: Path, *,
                    files: dict[str, bytes] | None = None,
                    version: str | None = None) -> Path:
    """Copia *package* nel quaderno; la cartella. Una copia che c'è già resta com'è,
    salvo una versione nuova su una copia che nessuno ha cambiato.

    *files* e *version* servono a chi sposta una copia già fatta (la migrazione):
    entrano quei file, con quella versione, e l'hash è il loro.
    """
    if files is None:
        _whole(package)
    if not copied_to_notebook(package):
        raise StoreError("bad_kind", f"{package.id} is not copied into notebooks")
    root = Path(notebook_root) / ROOTS[package.kind]
    current = notebook_copy(notebook_root, package.id)
    payload = files if files is not None else package.payload
    if current is not None:
        piece = _read_piece(current) or {}
        same = folder_hash_at(current, package.kind) == piece.get("hash")
        newer = _version_tuple(package.version) > _version_tuple(str(piece.get("version") or ""))
        if not (same and newer and files is None):
            return current
        folder = current.name
    else:
        folder = _notebook_folder(workspace, notebook_root, package.name)
    root.mkdir(parents=True, exist_ok=True)
    staged = _write_staged(root, payload)
    try:
        _validate_staged(package.kind, staged)
        (staged / PIECE_FILE).write_text(json.dumps({
            "id": package.id, "version": version or package.version,
            "hash": content_hash(installed_files(staged, package.kind), package.kind),
        }), encoding="utf-8")
        target = root / folder
        if current is not None:
            shutil.rmtree(target)
        elif target.exists():
            raise StoreError("name_taken", f"'{folder}' appeared while copying")
        os.replace(staged, target)
    finally:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)
    return target


def folder_hash_at(folder: Path, kind: str) -> str:
    return content_hash(installed_files(folder, kind), kind)


def _version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split(".") if part.isdigit())


def put_parts_in_notebook(workspace: Path, package: Package, notebook_root: Path, *,
                          find: Callable[[str], Package | None]) -> list[str]:
    """Le parti di *package* che si copiano in un quaderno, copiate in *notebook_root*."""
    done: list[str] = []
    for part_id in package.meta.get("includes") or []:
        part = find(part_id)
        if part is not None and copied_to_notebook(part):
            put_in_notebook(workspace, part, notebook_root)
            done.append(part_id)
    return done


# ── i gesti ─────────────────────────────────────────────────────────────


def install(workspace: Path, package: Package, *, origin: str, reviewed: bool,
            exact: bool = False) -> ledger.Item:
    """Installa *package*; ``StoreError("installed")`` se c'è già (si aggiorna, non si reinstalla)."""
    if copied_to_notebook(package):
        raise StoreError("notebook_piece",
                         f"{package.id} lives in a notebook: it is taken into one, not installed")
    current = ledger.get(workspace, package.id)
    if current is not None and current.trash_id is None:
        raise StoreError("installed", f"{package.id} is already installed")
    if current is not None:
        # Nel cestino: una reinstallazione dimentica quella voce (resta nel cestino).
        ledger.remove(workspace, package.id)
    folder = (exact_folder if exact else choose_folder)(workspace, package.kind, package.name)
    _place(workspace, package, folder)
    item = ledger.new_item(
        item_id=package.id, kind=package.kind, folder=folder, version=package.version,
        origin=origin, content_hash=folder_hash(workspace, package.kind, folder),
        reviewed=reviewed, meta=_listing_meta(package))
    ledger.put(workspace, item)
    return item


Finder = Callable[[str], Package | None]


def install_with_parts(workspace: Path, package: Package, *, origin: str, reviewed: bool,
                       find: Finder, exist_ok: bool = False) -> list[ledger.Item]:
    """*package* e i pezzi che include, tutti o nessuno: le voci messe adesso.

    Un pezzo incluso già installato resta com'è; uno nel cestino torna (coi
    suoi dati); uno che manca si installa, un'app col suo nome esatto. Con
    *exist_ok* un *package* già installato non è un errore: si completano solo
    i pezzi che gli mancano (avviare un corso di cui era stata tolta l'app).
    """
    done: list[tuple[str, ledger.Item]] = []
    try:
        for part_id in package.meta.get("includes") or []:
            part = find(part_id)
            if part is None:
                raise StoreError("not_found", f"{part_id} is not in the store")
            if copied_to_notebook(part):
                # Si copia nel quaderno quando lo si prende (:func:`put_parts_in_notebook`).
                continue
            current = ledger.get(workspace, part_id)
            if current is not None and current.trash_id is None:
                _mark_part(workspace, current, part, package.id)
                continue
            if current is not None:
                try:
                    item = _restore_one(workspace, part_id)
                except StoreError as exc:
                    if exc.code != "not_found":
                        raise StoreError("folder_taken", str(exc)) from exc
                else:
                    done.append(("restored", item))
                    _mark_part(workspace, item, part, package.id)
                    continue
            done.append(("installed", install(workspace, part, origin=origin, reviewed=reviewed,
                                              exact=part.kind == "app")))
        current = ledger.get(workspace, package.id)
        if not (exist_ok and current is not None and current.trash_id is None):
            done.append(("installed", install(workspace, package, origin=origin,
                                              reviewed=reviewed)))
    except BaseException:
        for how, item in reversed(done):
            try:
                _remove_one(workspace, item.id)
                if how == "installed":
                    purge(workspace, item.id)
            except (StoreError, OSError):
                pass
        raise
    return [item for _, item in done]


def _mark_part(workspace: Path, item: ledger.Item, part: Package, parent_id: str) -> None:
    """Una voce installata prima che il catalogo la dicesse ``part_of`` lo impara adesso."""
    if part.meta.get("part_of") == parent_id and item.meta.get("part_of") != parent_id:
        item.meta["part_of"] = parent_id
        ledger.put(workspace, item)


def _trash(workspace: Path, kind: str, folder: str) -> str:
    if kind == "app":
        from jenny.apps.trash import _trash_with_draft

        return _trash_with_draft(workspace, folder)
    return trash_folder(root_of(workspace, kind), folder)


def remove(workspace: Path, item_id: str) -> ledger.Item:
    """Toglie un pezzo installato, e i pezzi che sono ``part_of`` lui.

    Un pezzo incluso resta se un altro pezzo installato lo include ancora. La
    voce del pezzo ricorda chi è uscito con lui (``removed_with``), così
    :func:`restore` li rimette tutti con un Annulla.
    """
    item = _remove_one(workspace, item_id)
    gone: list[str] = []
    others = [o for o in ledger.all_items(workspace) if o.id != item_id and o.trash_id is None]
    for part_id in item.meta.get("includes") or []:
        part = ledger.get(workspace, part_id)
        if part is None or part.trash_id is not None or part.meta.get("part_of") != item_id:
            continue
        if any(part_id in (o.meta.get("includes") or []) for o in others):
            continue
        try:
            _remove_one(workspace, part_id)
        except StoreError:
            continue
        gone.append(part_id)
    item.meta.pop("removed_with", None)
    if gone:
        item.meta["removed_with"] = gone
    ledger.put(workspace, item)
    return item


def remove_alone(workspace: Path, item_id: str) -> ledger.Item:
    """Toglie un pezzo e basta, senza le parti che include (``jenny/store/homes.py``)."""
    return _remove_one(workspace, item_id)


def _remove_one(workspace: Path, item_id: str) -> ledger.Item:
    item = ledger.get(workspace, item_id)
    if item is None or item.trash_id is not None:
        raise StoreError("not_found", f"{item_id} is not installed")
    try:
        item.trash_id = _trash(workspace, item.kind, item.folder)
    except FileNotFoundError:
        # La cartella non c'è più (tolta a mano): il registro si allinea.
        ledger.remove(workspace, item_id)
        raise StoreError("not_found", f"{item.folder} is gone") from None
    ledger.put(workspace, item)
    return item


def restore(workspace: Path, item_id: str) -> ledger.Item:
    """Rimette dal cestino un pezzo tolto con :func:`remove`, e chi era uscito con lui."""
    item = _restore_one(workspace, item_id)
    for part_id in item.meta.pop("removed_with", None) or []:
        part = ledger.get(workspace, part_id)
        if part is not None and part.trash_id is not None:
            try:
                _restore_one(workspace, part_id)
            except StoreError:
                continue
    ledger.put(workspace, item)
    return item


def _restore_one(workspace: Path, item_id: str) -> ledger.Item:
    item = ledger.get(workspace, item_id)
    if item is None or item.trash_id is None:
        raise StoreError("not_found", f"{item_id} is not in the trash")
    try:
        if item.kind == "app":
            from jenny.apps.trash import restore_app

            restore_app(workspace, item.trash_id)
        else:
            restore_folder(root_of(workspace, item.kind), item.trash_id)
    except FileExistsError as exc:
        raise StoreError("name_taken", str(exc)) from exc
    except FileNotFoundError as exc:
        ledger.remove(workspace, item_id)
        raise StoreError("not_found", str(exc)) from exc
    item.trash_id = None
    ledger.put(workspace, item)
    return item


def update(workspace: Path, package: Package) -> ledger.Item:
    """La versione nuova al posto della vecchia: la vecchia nel cestino, i dati restano."""
    item = ledger.get(workspace, package.id)
    if item is None or item.trash_id is not None:
        raise StoreError("not_found", f"{package.id} is not installed")
    if package.kind != item.kind:
        raise StoreError("bad_kind", "a new version cannot change kind")
    trash_id = _trash(workspace, item.kind, item.folder)
    old = _trashed_path(workspace, item.kind, trash_id)
    try:
        _place(workspace, package, item.folder, keep_data_from=old if item.kind == "app" else None)
    except Exception:
        # La versione di prima torna al suo posto, dati compresi.
        if item.kind == "app":
            from jenny.apps.trash import restore_app

            restore_app(workspace, trash_id)
        else:
            restore_folder(root_of(workspace, item.kind), trash_id)
        raise
    if item.kind == "app":
        _rename_cards(workspace, item.folder, _app_name(old / "app.json"),
                      _app_name(root_of(workspace, "app") / item.folder / "app.json"))
    item.version = package.version
    item.hash = folder_hash(workspace, item.kind, item.folder)
    item.meta = _listing_meta(package)
    item.meta["previous_trash_id"] = trash_id
    ledger.put(workspace, item)
    return item


def _app_name(manifest: Path) -> str:
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    name = data.get("name") if isinstance(data, dict) else None
    return name.strip() if isinstance(name, str) else ""


def _rename_cards(workspace: Path, slug: str, old: str, new: str) -> None:
    """Un'app che cambia nome lo porta sulle sue schede che nessuno ha rinominato.

    L'aggiornamento è già fatto: una bacheca che non si lascia scrivere non lo disfa.
    """
    from jenny.board.place import rename_app_cards
    from jenny.store.homes import notebook_roots

    try:
        rename_app_cards(notebook_roots(workspace).values(), slug, old, new)
    except Exception:  # noqa: BLE001
        logger.exception("store: could not rename the cards of {}", slug)


def _stale_copies(workspace: Path, package: Package) -> list[Path]:
    """I quaderni con una copia di *package* più vecchia, che nessuno ha cambiato."""
    from jenny.store.homes import notebook_roots

    out = []
    for root in notebook_roots(workspace).values():
        copy = notebook_copy(root, package.id)
        if copy is None:
            continue
        piece = _read_piece(copy) or {}
        if folder_hash_at(copy, package.kind) != piece.get("hash"):
            continue  # cambiata da te: resta com'è (:func:`put_in_notebook`)
        if _version_tuple(package.version) > _version_tuple(str(piece.get("version") or "")):
            out.append(root)
    return out


def _stale(workspace: Path, package: Package) -> bool:
    """*package* ha nel catalogo una versione più nuova di quella che c'è."""
    if copied_to_notebook(package):
        return bool(_stale_copies(workspace, package))
    item = ledger.get(workspace, package.id)
    return (item is not None and item.trash_id is None
            and _version_tuple(package.version) > _version_tuple(item.version))


def stale_parts(workspace: Path, package: Package, *, find: Finder) -> list[Package]:
    """Le parti di *package* che hanno una versione nuova.

    L'utente vede il corso, non i suoi pezzi: una parte vecchia fa dire
    «Aggiorna» al corso (``store_commands._state``).
    """
    out = []
    for part_id in package.meta.get("includes") or []:
        part = find(part_id)
        if part is not None and _stale(workspace, part):
            out.append(part)
    return out


def update_with_parts(workspace: Path, package: Package, *, find: Finder) -> list[str]:
    """*package* e le sue parti alla versione del catalogo: gli id aggiornati.

    Ogni pezzo si aggiorna da sé (:func:`update`: la versione vecchia nel cestino,
    i dati restano); una parte che si copia nei quaderni entra nelle copie che
    nessuno ha cambiato. *package* stesso si aggiorna se è vecchio, o se non lo è
    nessuna parte (come prima: chi chiede di aggiornare un pezzo lo riceve).
    """
    parts = stale_parts(workspace, package, find=find)
    done: list[str] = []
    if copied_to_notebook(package):
        for root in _stale_copies(workspace, package):
            put_in_notebook(workspace, package, root)
        done.append(package.id)
    elif _stale(workspace, package) or not parts:
        update(workspace, package)
        done.append(package.id)
    for part in parts:
        if copied_to_notebook(part):
            for root in _stale_copies(workspace, part):
                put_in_notebook(workspace, part, root)
        else:
            update(workspace, part)
        done.append(part.id)
    return done


def _trashed_path(workspace: Path, kind: str, trash_id: str) -> Path:
    if kind == "app":
        from jenny.apps.trash import trash_dir

        return trash_dir(workspace) / trash_id
    return root_of(workspace, kind) / ".trash" / trash_id


def purge(workspace: Path, item_id: str) -> None:
    """Butta per sempre un pezzo che è nel cestino."""
    item = ledger.get(workspace, item_id)
    if item is None or item.trash_id is None:
        raise StoreError("not_found", f"{item_id} is not in the trash")
    if item.kind == "app":
        from jenny.apps.trash import purge_app

        purge_app(workspace, item.trash_id)
    else:
        purge_folder(root_of(workspace, item.kind), item.trash_id)
    ledger.remove(workspace, item_id)


def changed_by_you(workspace: Path, item: ledger.Item) -> bool:
    if item.trash_id is not None:
        return False
    return folder_hash(workspace, item.kind, item.folder) != item.hash


def export(workspace: Path, kind: str, folder: str, *, author: str = "local",
           extra_meta: dict[str, Any] | None = None) -> Package:
    """Un pezzo installato (o fatto da Jenny) come pacchetto: la macchina, mai i dati.

    Entrano solo i file che il tipo ammette (:func:`installed_files`): per
    un'app ``data/`` resta fuori per costruzione, non per un filtro da
    ricordare.
    """
    if kind not in ROOTS or not NAME_RE.match(folder):
        raise StoreError("bad_name", f"bad {kind} {folder!r}")
    files = installed_files(root_of(workspace, kind) / folder, kind)
    if not files:
        raise StoreError("not_found", f"{kind} {folder!r} not found")
    item = ledger.by_folder(workspace, kind, folder)
    meta: dict[str, Any] = {
        "id": item.id if item is not None else f"{author}.{folder}",
        "kind": kind,
        "version": item.version if item is not None else "1.0",
        "title": (item.meta.get("title") if item is not None else None) or {"en": _title(files, kind, folder)},
        "summary": (item.meta.get("summary") if item is not None else None)
        or {"en": _summary(files, kind) or folder},
    }
    if extra_meta:
        meta.update(extra_meta)
    data = {"package.json": json.dumps(meta).encode("utf-8")}
    data.update({f"payload/{rel}": body for rel, body in files.items()})
    try:
        return read_files(data)
    except PackageError as exc:
        raise StoreError(exc.code, str(exc)) from exc


def _title(files: dict[str, bytes], kind: str, folder: str) -> str:
    if kind == "app" and "app.json" in files:
        try:
            name = json.loads(files["app.json"]).get("name")
        except ValueError:
            name = None
        if isinstance(name, str) and name.strip():
            return name.strip()[:60]
    return folder.replace("-", " ").capitalize()[:60]


def _summary(files: dict[str, bytes], kind: str) -> str:
    if kind == "app" and "app.json" in files:
        try:
            text = json.loads(files["app.json"]).get("description")
        except ValueError:
            text = None
        return (text or "").strip()[:160]
    if kind == "skill" and "SKILL.md" in files:
        from jenny.agent.skills import _parse_skill_metadata

        meta = _parse_skill_metadata(files["SKILL.md"].decode("utf-8", "replace")) or {}
        return str(meta.get("description") or "").strip()[:160]
    return ""
