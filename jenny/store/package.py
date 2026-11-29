"""Il pacchetto della bottega: com'è fatto, e cosa lo fa rifiutare.

Un pacchetto si legge da uno zip (:func:`read_zip`, un ``.jenny`` arrivato da
un file) o da una cartella (:func:`read_dir`, il catalogo che viaggia con
l'app), e diventa un :class:`Package`. Le regole sono le stesse nei due casi:

- ``package.json`` dice ``id`` (``autore.nome``, minuscolo), ``kind``,
  ``version``, i titoli e le descrizioni per lingua, gli host con cui il
  codice parla e, se c'è, un prezzo;
- ``payload/`` contiene solo i nomi ammessi per il suo tipo
  (:data:`PAYLOAD_RULES`): un file in più, un percorso con ``..``, un link
  simbolico o un nome assoluto fanno rifiutare **tutto** il pacchetto;
- ``listing/`` porta la copertina (un'immagine, al massimo 200 KB) e
  l'anteprima in tre battute;
- ``bench/`` non si installa e non si legge qui.

Un ``kind`` che questa Jenny non conosce non è un errore del pacchetto: chi
legge un catalogo lo salta (:class:`UnknownKindError`).
"""

from __future__ import annotations

import io
import json
import re
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

KINDS = ("app", "skill", "flow")


def known_kinds() -> tuple[str, ...]:
    """I tipi che questa Jenny sa installare: il flusso solo dove ci sono i flussi.

    La bottega vive su rami con e senza ``jenny/flow``; un catalogo con un
    flusso, su una Jenny senza flussi, salta quella voce invece di rompersi.
    """
    import importlib.util

    # Il modulo, non la cartella: dopo un cambio di ramo resta spesso un
    # ``jenny/flow/__pycache__`` che Python prende per un pacchetto vuoto.
    try:
        has_flows = importlib.util.find_spec("jenny.flow.driver") is not None
    except ModuleNotFoundError:
        has_flows = False
    if not has_flows:
        return tuple(k for k in KINDS if k != "flow")
    return KINDS

MAX_PACKAGE_BYTES = 2 * 1024 * 1024
MAX_COVER_BYTES = 200 * 1024
MAX_FILES = 200
# Una riga di descrizione entra nel prompt di ogni turno (le skill): corta.
MAX_SUMMARY_CHARS = 160
MAX_PREVIEW_LINES = 6

ID_RE = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\.[a-z0-9]+(?:-[a-z0-9]+)*\Z")
VERSION_RE = re.compile(r"\A\d{1,4}(?:\.\d{1,4}){0,2}\Z")
HOST_RE = re.compile(r"\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\Z")
_LANG_RE = re.compile(r"\A[a-z]{2}\Z")

COVER_NAMES = ("cover.svg", "cover.png", "cover.webp", "cover.jpg")

# I nomi ammessi nel payload, per tipo: un nome esatto, o una cartella
# (``prefix/``) sotto cui tutto è ammesso. Il flusso è un modello per lingua.
PAYLOAD_RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "app": (("app.json", "run.py", "AGENT.md"), ("app/",)),
    "skill": (("SKILL.md",), ("references/", "scripts/")),
    "flow": ((), ()),
}
_FLOW_FILE_RE = re.compile(r"\Aflow\.([a-z]{2})\.json\Z")
# Il minimo perché un pacchetto sia del suo tipo.
REQUIRED: dict[str, tuple[str, ...]] = {"app": ("app.json",), "skill": ("SKILL.md",), "flow": ()}
# Ciò che è codice: la scheda dice «contiene codice».
CODE_SUFFIXES = (".py",)


class PackageError(ValueError):
    """Il pacchetto non si installa: ``code`` per l'interfaccia, ``str()`` per il log."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class UnknownKindError(PackageError):
    """Un tipo che questa Jenny non conosce: si salta, non si rompe niente."""


@dataclass
class Package:
    id: str
    kind: str
    version: str
    meta: dict[str, Any]
    payload: dict[str, bytes] = field(default_factory=dict)
    listing: dict[str, bytes] = field(default_factory=dict)

    @property
    def name(self) -> str:
        """La parte dopo il punto dell'id: il nome di cartella che si prova per primo."""
        return self.id.split(".", 1)[1]

    @property
    def author(self) -> str:
        return self.id.split(".", 1)[0]

    @property
    def hosts(self) -> list[str]:
        return list(self.meta.get("hosts") or [])

    @property
    def has_code(self) -> bool:
        return any(rel.endswith(CODE_SUFFIXES) for rel in self.payload)

    @property
    def cover(self) -> tuple[str, bytes] | None:
        for name in COVER_NAMES:
            if name in self.listing:
                return name, self.listing[name]
        return None

    def text(self, key: str, lang: str = "it") -> str:
        """Un testo della vetrina nella lingua chiesta, o nell'altra, o vuoto."""
        value = self.meta.get(key)
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            for candidate in (lang, "en", "it"):
                if isinstance(value.get(candidate), str):
                    return value[candidate]
        return ""

    def flow_languages(self) -> list[str]:
        return sorted(m.group(1) for rel in self.payload if (m := _FLOW_FILE_RE.match(rel)))


def _clean_rel(raw: str) -> str:
    """Un percorso relativo pulito, o ``PackageError``."""
    if not raw or "\\" in raw or raw.startswith("/") or "\x00" in raw:
        raise PackageError("bad_path", f"bad path in package: {raw!r}")
    path = PurePosixPath(raw)
    # Le parti si guardano sul testo: ``PurePosixPath`` toglie da sola i ``.``.
    if path.is_absolute() or any(part in ("", ".", "..") for part in raw.split("/")):
        raise PackageError("bad_path", f"bad path in package: {raw!r}")
    return path.as_posix()


def payload_allowed(kind: str, rel: str) -> bool:
    if kind == "flow":
        return _FLOW_FILE_RE.match(rel) is not None
    exact, prefixes = PAYLOAD_RULES[kind]
    return rel in exact or any(rel.startswith(prefix) and len(rel) > len(prefix)
                               for prefix in prefixes)


def _texts(value: Any, key: str, *, limit: int | None = None) -> dict[str, str]:
    if isinstance(value, str):
        value = {"en": value}
    if not isinstance(value, dict) or not value:
        raise PackageError("bad_manifest", f"{key} must be text per language")
    out: dict[str, str] = {}
    for lang, text in value.items():
        if not isinstance(lang, str) or not _LANG_RE.match(lang) or not isinstance(text, str):
            raise PackageError("bad_manifest", f"{key}: bad language entry")
        text = text.strip()
        if not text:
            raise PackageError("bad_manifest", f"{key}: empty text")
        if limit is not None and len(text) > limit:
            raise PackageError("bad_manifest", f"{key}: longer than {limit} characters")
        out[lang] = text
    return out


def parse_meta(raw: bytes) -> dict[str, Any]:
    """``package.json`` letto e controllato, con i campi normalizzati."""
    try:
        meta = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PackageError("bad_manifest", "package.json is not valid JSON") from exc
    if not isinstance(meta, dict):
        raise PackageError("bad_manifest", "package.json must be an object")
    pkg_id = meta.get("id")
    if not isinstance(pkg_id, str) or not ID_RE.match(pkg_id):
        raise PackageError("bad_manifest", "id must be author.name, lowercase")
    kind = meta.get("kind")
    if not isinstance(kind, str):
        raise PackageError("bad_manifest", "kind missing")
    if kind not in known_kinds():
        raise UnknownKindError("unknown_kind", f"unknown kind {kind!r}")
    version = meta.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise PackageError("bad_manifest", "version must look like 1.2.3")
    hosts = meta.get("hosts") or []
    if not isinstance(hosts, list) or not all(isinstance(h, str) and HOST_RE.match(h) for h in hosts):
        raise PackageError("bad_manifest", "hosts must be a list of host names")
    preview = meta.get("preview") or []
    if not isinstance(preview, list) or len(preview) > MAX_PREVIEW_LINES:
        raise PackageError("bad_manifest", f"preview: at most {MAX_PREVIEW_LINES} lines")
    for line in preview:
        if (not isinstance(line, dict) or line.get("who") not in ("user", "jenny")
                or not isinstance(line.get("text"), (str, dict))):
            raise PackageError("bad_manifest", "preview lines are {who: user|jenny, text}")
    price = meta.get("price")
    if price is not None and (not isinstance(price, str) or not price.strip()):
        raise PackageError("bad_manifest", "price must be text")
    out = dict(meta)
    out["title"] = _texts(meta.get("title"), "title", limit=60)
    out["summary"] = _texts(meta.get("summary"), "summary", limit=MAX_SUMMARY_CHARS)
    if meta.get("description") is not None:
        out["description"] = _texts(meta.get("description"), "description", limit=800)
    out["hosts"] = sorted({h.lower() for h in hosts})
    return out


def _check(meta: dict[str, Any], payload: dict[str, bytes], listing: dict[str, bytes]) -> Package:
    kind = meta["kind"]
    for rel in payload:
        if not payload_allowed(kind, rel):
            raise PackageError("bad_file", f"{rel!r} is not allowed in a {kind} package")
    for rel in REQUIRED[kind]:
        if rel not in payload:
            raise PackageError("bad_file", f"a {kind} package needs {rel}")
    if kind == "flow" and not any(_FLOW_FILE_RE.match(rel) for rel in payload):
        raise PackageError("bad_file", "a flow package needs flow.<lang>.json")
    for rel, data in listing.items():
        if rel in COVER_NAMES and len(data) > MAX_COVER_BYTES:
            raise PackageError("too_big", "the cover is larger than 200 KB")
    if sum(len(d) for d in payload.values()) + sum(len(d) for d in listing.values()) > MAX_PACKAGE_BYTES:
        raise PackageError("too_big", "the package is larger than 2 MB")
    if len(payload) + len(listing) > MAX_FILES:
        raise PackageError("too_big", f"more than {MAX_FILES} files")
    return Package(id=meta["id"], kind=kind, version=meta["version"], meta=meta,
                   payload=payload, listing=listing)


def read_zip(data: bytes) -> Package:
    """Un ``.jenny`` arrivato da un file."""
    if len(data) > MAX_PACKAGE_BYTES:
        raise PackageError("too_big", "the package is larger than 2 MB")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise PackageError("bad_zip", "not a .jenny package") from exc
    meta_raw: bytes | None = None
    payload: dict[str, bytes] = {}
    listing: dict[str, bytes] = {}
    total = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_FILES + 50:
            raise PackageError("too_big", f"more than {MAX_FILES} files")
        for info in infos:
            if info.is_dir():
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode and not stat.S_ISREG(mode):
                raise PackageError("bad_path", f"{info.filename!r} is not a plain file")
            rel = _clean_rel(info.filename)
            total += info.file_size
            if total > MAX_PACKAGE_BYTES:
                raise PackageError("too_big", "the package is larger than 2 MB")
            body = archive.read(info)
            if rel == "package.json":
                meta_raw = body
            elif rel.startswith("payload/"):
                payload[_clean_rel(rel[len("payload/"):])] = body
            elif rel.startswith("listing/"):
                listing[_clean_rel(rel[len("listing/"):])] = body
            elif rel.startswith("bench/"):
                continue
            else:
                raise PackageError("bad_file", f"{rel!r} is outside package.json, payload/, listing/, bench/")
    if meta_raw is None:
        raise PackageError("bad_manifest", "package.json missing")
    return _check(parse_meta(meta_raw), payload, listing)


def _read_tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not root.is_dir():
        return out
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise PackageError("bad_path", f"{path.name!r} is a symbolic link")
        if path.is_file():
            if path.name.startswith(".") or "__pycache__" in path.parts:
                continue
            out[_clean_rel(path.relative_to(root).as_posix())] = path.read_bytes()
    return out


def read_dir(folder: Path) -> Package:
    """Un pacchetto già aperto in una cartella (il catalogo di serie, un test)."""
    meta_path = folder / "package.json"
    if not meta_path.is_file():
        raise PackageError("bad_manifest", "package.json missing")
    return _check(parse_meta(meta_path.read_bytes()), _read_tree(folder / "payload"),
                  _read_tree(folder / "listing"))


def read_files(files: dict[str, bytes]) -> Package:
    """Un pacchetto da un elenco di file (``package.json``, ``payload/…``, ``listing/…``)."""
    meta_raw = files.get("package.json")
    if meta_raw is None:
        raise PackageError("bad_manifest", "package.json missing")
    payload = {_clean_rel(k[len("payload/"):]): v for k, v in files.items() if k.startswith("payload/")}
    listing = {_clean_rel(k[len("listing/"):]): v for k, v in files.items() if k.startswith("listing/")}
    return _check(parse_meta(meta_raw), payload, listing)


def write_zip(package: Package) -> bytes:
    """Il pacchetto come ``.jenny``, con i file in ordine e date fisse (stessi byte, stesso zip)."""
    buffer = io.BytesIO()
    stamp = (2026, 1, 1, 0, 0, 0)
    meta = {k: v for k, v in package.meta.items()}
    entries = [("package.json", json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8"))]
    entries += [(f"payload/{rel}", data) for rel, data in sorted(package.payload.items())]
    entries += [(f"listing/{rel}", data) for rel, data in sorted(package.listing.items())]
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return buffer.getvalue()
