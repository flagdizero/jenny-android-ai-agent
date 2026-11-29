"""Mettere un pacchetto al suo posto, toglierlo, rimetterlo, aggiornarlo.

Ogni tipo ha la sua radice nel workspace (:data:`ROOTS`): ``apps/<nome>/``,
``skills/<nome>/``, ``flows/<nome>/``. Il nome di cartella è la parte dopo il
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
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from jenny.store import ledger
from jenny.store.package import Package, PackageError, payload_allowed, read_files
from jenny.store.trash import NAME_RE, purge_folder, restore_folder, trash_folder

ROOTS = {"app": "apps", "skill": "skills", "flow": "flows"}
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
    if kind == "flow":
        try:
            from jenny.flow.driver import BUNDLED
        except ImportError:
            return frozenset()
        return frozenset(t.rsplit(".", 1)[0] for t in BUNDLED)
    return frozenset()


def choose_folder(workspace: Path, kind: str, wanted: str) -> str:
    """*wanted*, o *wanted*-2, -3… : il primo nome che non tocca niente."""
    if not NAME_RE.match(wanted):
        raise StoreError("bad_name", f"bad name {wanted!r}")
    root = root_of(workspace, kind)
    reserved = _reserved(kind)
    taken = {item.folder for item in ledger.all_items(workspace) if item.kind == kind}
    for n in range(1, _MAX_SUFFIX + 1):
        name = wanted if n == 1 else f"{wanted}-{n}"
        if name in reserved or name in taken or (root / name).exists():
            continue
        return name
    raise StoreError("name_taken", f"no free name for {wanted!r}")


# ── contenuto ───────────────────────────────────────────────────────────


def _strip_disabled(text: str) -> str:
    """``SKILL.md`` senza la riga ``disabled:`` del frontmatter.

    Spegnere una skill dall'officina scrive ``disabled: true`` nel suo file:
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
        if payload_allowed(kind, rel):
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
    elif kind == "skill":
        from jenny.agent.skills import _parse_skill_metadata

        meta = _parse_skill_metadata((staged / "SKILL.md").read_text(encoding="utf-8"))
        if not meta or not isinstance(meta.get("description"), str) or not meta["description"].strip():
            raise StoreError("bad_skill", "SKILL.md needs a frontmatter with a description")
    elif kind == "flow":
        try:
            from jenny.flow import model
        except ImportError as exc:
            raise StoreError("unsupported", "this Jenny has no flows") from exc
        for path in sorted(staged.glob("flow.*.json")):
            try:
                flow = model.normalize_flow(json.loads(path.read_text(encoding="utf-8")))
            except ValueError as exc:
                raise StoreError("bad_flow", f"{path.name}: {exc}") from exc
            problems = model.validate(flow)
            if problems:
                raise StoreError("bad_flow", f"{path.name}: {problems[0]}")


def _write_staged(root: Path, files: dict[str, bytes]) -> Path:
    staged = root / f".incoming-{uuid.uuid4().hex[:12]}"
    for rel, data in files.items():
        target = staged / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return staged


def _place(workspace: Path, package: Package, folder: str, *, keep_data_from: Path | None = None) -> None:
    root = root_of(workspace, package.kind)
    root.mkdir(parents=True, exist_ok=True)
    staged = _write_staged(root, package.payload)
    try:
        _validate_staged(package.kind, staged)
        if keep_data_from is not None and (keep_data_from / "data").is_dir():
            os.replace(keep_data_from / "data", staged / "data")
        target = root / folder
        if target.exists():
            raise StoreError("name_taken", f"'{folder}' appeared while installing")
        os.replace(staged, target)
    finally:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)


def _listing_meta(package: Package) -> dict[str, Any]:
    keys = ("title", "summary", "description", "preview", "price", "group", "hosts")
    meta = {k: package.meta[k] for k in keys if k in package.meta}
    meta["has_code"] = package.has_code
    return meta


# ── i gesti ─────────────────────────────────────────────────────────────


def install(workspace: Path, package: Package, *, origin: str, reviewed: bool) -> ledger.Item:
    """Installa *package*; ``StoreError("installed")`` se c'è già (si aggiorna, non si reinstalla)."""
    current = ledger.get(workspace, package.id)
    if current is not None and current.trash_id is None:
        raise StoreError("installed", f"{package.id} is already installed")
    if current is not None:
        # Nel cestino: una reinstallazione dimentica quella voce (resta nel cestino).
        ledger.remove(workspace, package.id)
    folder = choose_folder(workspace, package.kind, package.name)
    _place(workspace, package, folder)
    item = ledger.new_item(
        item_id=package.id, kind=package.kind, folder=folder, version=package.version,
        origin=origin, content_hash=folder_hash(workspace, package.kind, folder),
        reviewed=reviewed, meta=_listing_meta(package))
    ledger.put(workspace, item)
    return item


def _trash(workspace: Path, kind: str, folder: str) -> str:
    if kind == "app":
        from jenny.apps.trash import _trash_with_draft

        return _trash_with_draft(workspace, folder)
    return trash_folder(root_of(workspace, kind), folder)


def remove(workspace: Path, item_id: str) -> ledger.Item:
    """Toglie un pezzo installato: nel cestino, con la voce annotata per rimetterlo."""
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
    """Rimette dal cestino un pezzo tolto con :func:`remove`."""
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
    item.version = package.version
    item.hash = folder_hash(workspace, item.kind, item.folder)
    item.meta = _listing_meta(package)
    item.meta["previous_trash_id"] = trash_id
    ledger.put(workspace, item)
    return item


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


def flow_templates(workspace: Path) -> Iterable[tuple[str, Path]]:
    """I modelli di flusso installati: ``(id del modello, file)``, uno per lingua."""
    root = root_of(workspace, "flow")
    if not root.is_dir():
        return []
    out: list[tuple[str, Path]] = []
    for folder in sorted(root.iterdir()):
        if folder.name.startswith(".") or not folder.is_dir() or not NAME_RE.match(folder.name):
            continue
        for path in sorted(folder.glob("flow.*.json")):
            lang = path.name.split(".")[1]
            out.append((f"installed/{folder.name}.{lang}", path))
    return out
