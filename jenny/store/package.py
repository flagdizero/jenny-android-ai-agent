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
- un'app può portare i suoi **dati di partenza** (``data/<collezione>.jsonl``,
  :func:`is_seed`): si copiano alla prima installazione, poi sono dell'utente;
  e un set per lingua (``data/lang/<codice>/<collezione>.jsonl``), che resta
  dell'app;
- ``listing/`` porta la copertina (un'immagine larga, al massimo 200 KB),
  l'icona (``icon.*``, quadrata, stesso tetto: la casa la usa dove il pezzo è
  piccolo; senza, ritaglia la copertina) e l'anteprima in tre battute;
- ``bench/`` non si installa e non si legge qui.

Tre chiavi legano i pezzi fra loro (:func:`_links`):

- ``includes``: gli id dei pezzi che si installano insieme a questo (il corso
  porta la sua app e la skill di conversazione);
- ``part_of``: l'id del pezzo dentro cui questo si mostra (l'app del corso non
  ha una sua tessera in vetrina);
- ``notebook``: ``{lingua: nome}``, il nome del quaderno nuovo che il pezzo
  crea quando lo si avvia (un flusso).

Un'app che conduce può anche dire ``"private": true``: il quaderno che crea
nasce privato
(``private: true`` nella frontmatter del suo ``AGENTS.md``), e quel che si dice lì
non diventa mai un fatto di ``USER.md``.

Un corso dice anche in che lingue si segue: ``languages``, una lista di ``{code, name}``
(il nome della lingua in quella lingua) nell'ordine in cui si propongono, la prima quella
di partenza. È una lista e non una mappa perché il pacchetto si scrive con le chiavi in
ordine alfabetico, e una mappa perderebbe la prima. Chi lo prende ne sceglie una
(``store.take``).

E una dice dove il pezzo vive (:attr:`Package.lives`): ``lives`` è ``general``
(una cosa di tutta Jenny) o ``notebook`` (una cosa di un quaderno, che va via con
lui). La regola non elenca i tipi: un flusso vive sempre in un quaderno, un'app
lo dice il suo ``app.json`` (e il pacchetto non può dire altro), il resto lo dice
il pacchetto.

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

# Un tipo che questa Jenny non conosce resta possibile in un catalogo più nuovo.
KINDS = ("app", "skill")


MAX_PACKAGE_BYTES = 2 * 1024 * 1024
MAX_COVER_BYTES = 200 * 1024
# 400 dal 01/12/2026: la biblioteca di «Come sto» è una skill con ~300 pagine. Una Jenny
# più vecchia rifiuta un pacchetto più grande: il pezzo dichiara ``minJenny`` con il
# ``versionCode`` della prima release che porta questo tetto.
MAX_FILES = 400
# Una riga di descrizione entra nel prompt di ogni turno (le skill): corta.
MAX_SUMMARY_CHARS = 160
MAX_PREVIEW_LINES = 6

ID_RE = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\.[a-z0-9]+(?:-[a-z0-9]+)*\Z")
# Il formato del pacchetto stesso (non la versione del pezzo): un ``.jenny`` uscito
# da un telefono deve potersi leggere per sempre, e questo numero dice a una Jenny
# futura come. Un pacchetto senza ``format`` è del formato 1, l'unico che esisteva
# quando il campo è nato; uno di un formato più nuovo si rifiuta, non si indovina.
# 2 dal 03/12/2026: un'app porta ``lib/`` (i moduli Python di ``run.py``) e il suo
# ``app.json`` è del formato 3 (``jenny/apps/manifest.py``). Una Jenny di prima
# rifiuta il pacchetto invece di installare un'app che non sa leggere.
FORMAT = 2
VERSION_RE = re.compile(r"\A\d{1,4}(?:\.\d{1,4}){0,2}\Z")
HOST_RE = re.compile(r"\A[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\Z")
_LANG_RE = re.compile(r"\A[a-z]{2}\Z")

COVER_NAMES = ("cover.svg", "cover.png", "cover.webp", "cover.jpg")
ICON_NAMES = ("icon.svg", "icon.png", "icon.webp", "icon.jpg")
# Le copertine di un quaderno pronto, su misura per le tessere della pagina Quaderni:
# verticale (la tessera alta) e orizzontale (le altre). Stesso tetto della copertina.
TILE_V_NAMES = ("tile-v.svg", "tile-v.png", "tile-v.webp", "tile-v.jpg")
TILE_H_NAMES = ("tile-h.svg", "tile-h.png", "tile-h.webp", "tile-h.jpg")
IMAGE_NAMES = COVER_NAMES + ICON_NAMES + TILE_V_NAMES + TILE_H_NAMES
_INK_RE = re.compile(r"\A#[0-9a-fA-F]{6}\Z")

# I nomi ammessi nel payload, per tipo: un nome esatto, o una cartella
# (``prefix/``) sotto cui tutto è ammesso.
PAYLOAD_RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "app": (("app.json", "run.py", "AGENT.md"), ("app/", "lib/")),
    "skill": (("SKILL.md",), ("references/", "scripts/")),
}
# I dati di partenza di un'app: una collezione per file, direttamente sotto ``data/``.
# Mai quelle che scrivono le funzioni dell'app (letture, ultima riga, stato dei giri): quelle nascono sul telefono.
_SEED_RE = re.compile(r"\Adata/([a-z0-9]+(?:-[a-z0-9]+)*)\.jsonl\Z")
_SEED_RESERVED = frozenset({"readings", "latest", "state"})
# Un set di traduzioni dei dati di partenza (``jenny/apps/languages.py``): fa parte
# dell'app come il codice, non è dell'utente, e un aggiornamento lo sostituisce.
_LANG_SET_RE = re.compile(r"\Adata/lang/[a-z]{2}/[a-z0-9]+(?:-[a-z0-9]+)*\.jsonl\Z")
# Il minimo perché un pacchetto sia del suo tipo.
REQUIRED: dict[str, tuple[str, ...]] = {"app": ("app.json",), "skill": ("SKILL.md",)}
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
    # Un pezzo visto dalla vetrina, non scaricato (:func:`from_outline`): il payload
    # è solo il suo profilo, e non si installa mai. ``remote`` è la sua voce
    # dell'indice della bottega (url, hash, prezzo, copertina).
    partial: bool = False
    remote: dict[str, Any] | None = None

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
        if self.partial:
            return bool((self.remote or {}).get("hasCode"))
        return any(rel.endswith(CODE_SUFFIXES) for rel in self.payload)

    @property
    def cover(self) -> tuple[str, bytes] | None:
        return self._image(COVER_NAMES)

    @property
    def icon_image(self) -> tuple[str, bytes] | None:
        """L'icona quadrata, se il pezzo ne porta una (``listing/icon.*``)."""
        return self._image(ICON_NAMES)

    @property
    def tiles(self) -> dict[str, tuple[str, bytes]]:
        """Le copertine su misura del quaderno: ``{"v": …, "h": …}``, quelle che ci sono."""
        out = {}
        for key, names in (("v", TILE_V_NAMES), ("h", TILE_H_NAMES)):
            image = self._image(names)
            if image is not None:
                out[key] = image
        return out

    @property
    def tile_ink(self) -> str | None:
        """Il colore del nome sulle copertine (``tileInk``, ``#rrggbb``), se il pezzo lo dice."""
        ink = self.meta.get("tileInk")
        return ink if isinstance(ink, str) and _INK_RE.match(ink) else None

    def _image(self, names: tuple[str, ...]) -> tuple[str, bytes] | None:
        for name in names:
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

    @property
    def lives(self) -> str:
        """``general`` o ``notebook``: dove vive il pezzo (v. la docstring del modulo)."""
        if self.kind == "app":
            return _app_lives(self.payload.get("app.json"))
        declared = self.meta.get("lives")
        return declared if declared in LIVES else "general"

    @property
    def conducts(self) -> bool:
        """Un'app che conduce il quaderno dove è posata (``"conducts": true``)."""
        if self.kind != "app" or "app.json" not in self.payload:
            return False
        try:
            return json.loads(self.payload["app.json"].decode("utf-8")).get("conducts") is True
        except (UnicodeDecodeError, ValueError, AttributeError):
            return False

    @property
    def outdated(self) -> bool:
        """Un'app scritta in un formato che questa Jenny non carica più (un pezzo
        pubblicato prima di un cambio di formato): la Bottega lo dice sulla scheda,
        prima di chiedere lingua o quaderno, invece di fallire dopo."""
        if self.kind != "app" or "app.json" not in self.payload:
            return False
        try:
            from jenny.apps.manifest import _parse_manifest

            _parse_manifest(json.loads(self.payload["app.json"].decode("utf-8")), strict=False)
        except (UnicodeDecodeError, ValueError):
            return True
        return False

    @property
    def ready_notebook(self) -> bool:
        """Un quaderno pronto: il pezzo dice come funziona il quaderno (un'app che lo
        conduce), e per questo nasce sempre in un quaderno nuovo."""
        return self.conducts


def _clean_rel(raw: str) -> str:
    """Un percorso relativo pulito, o ``PackageError``."""
    if not raw or "\\" in raw or raw.startswith("/") or "\x00" in raw:
        raise PackageError("bad_path", f"bad path in package: {raw!r}")
    path = PurePosixPath(raw)
    # Le parti si guardano sul testo: ``PurePosixPath`` toglie da sola i ``.``.
    if path.is_absolute() or any(part in ("", ".", "..") for part in raw.split("/")):
        raise PackageError("bad_path", f"bad path in package: {raw!r}")
    return path.as_posix()


def is_seed(kind: str, rel: str) -> bool:
    """Un file di dati di partenza di un'app (``data/<collezione>.jsonl``)."""
    m = _SEED_RE.match(rel) if kind == "app" else None
    return m is not None and m.group(1) not in _SEED_RESERVED


def payload_allowed(kind: str, rel: str) -> bool:
    if is_seed(kind, rel):
        return True
    if kind == "app" and _LANG_SET_RE.match(rel):
        return True
    if kind == "app" and rel.startswith("lib/"):
        # Solo moduli Python: ``lib/`` è codice che ``run.py`` importa, non un deposito.
        return rel.endswith(".py")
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


MAX_INCLUDES = 8
LIVES = ("general", "notebook")


def _app_lives(raw: bytes | None) -> str:
    """Dove vive un'app, dal campo ``lives`` del suo ``app.json`` (``general`` se non c'è).

    Il campo e basta, come per ``conducts``: un manifest che questa Jenny non carica (un
    pezzo pubblicato in un formato di prima) resta un'app di quaderno, si prende in un
    quaderno e lì si vede rotta con il suo errore. Letto con tutto il manifest diventava
    «generale», e la Bottega rifiutava di metterlo in un quaderno.
    """
    if raw is None:
        return "general"
    try:
        lives = json.loads(raw.decode("utf-8")).get("lives")
    except (UnicodeDecodeError, ValueError, AttributeError):
        return "general"
    return lives if lives in LIVES else "general"


def _links(meta: dict[str, Any], pkg_id: str, out: dict[str, Any]) -> None:
    """``includes``, ``part_of`` e ``notebook``: la forma giusta, o ``PackageError``."""
    from jenny.session.keys import is_valid_project_name

    includes = meta.get("includes")
    if includes is not None:
        if (not isinstance(includes, list) or len(includes) > MAX_INCLUDES
                or not all(isinstance(i, str) and ID_RE.match(i) for i in includes)
                or pkg_id in includes or len(set(includes)) != len(includes)):
            raise PackageError("bad_manifest", "includes must be a list of other piece ids")
        out["includes"] = list(includes)
    part_of = meta.get("part_of")
    if part_of is not None:
        if not isinstance(part_of, str) or not ID_RE.match(part_of) or part_of == pkg_id:
            raise PackageError("bad_manifest", "part_of must be the id of another piece")
    lives = meta.get("lives")
    if lives is not None and lives not in LIVES:
        raise PackageError("bad_manifest", f"lives must be one of {', '.join(LIVES)}")
    notebook = meta.get("notebook")
    if notebook is not None:
        if (not isinstance(notebook, dict) or not notebook
                or not all(isinstance(k, str) and _LANG_RE.match(k) for k in notebook)
                or not all(isinstance(v, str) and is_valid_project_name(v)
                           for v in notebook.values())):
            raise PackageError("bad_manifest", "notebook must be {lang: notebook name}")
    private = meta.get("private")
    if private is not None and (not isinstance(private, bool)
                                or meta.get("kind") != "app"):
        raise PackageError("bad_manifest",
                           "private is true or false, and only on a piece that opens a notebook")
    languages = meta.get("languages")
    if languages is not None and (
            not isinstance(languages, list) or not languages
            or not all(isinstance(e, dict) and set(e) == {"code", "name"}
                       and isinstance(e["code"], str) and _LANG_RE.match(e["code"])
                       and isinstance(e["name"], str) and 0 < len(e["name"].strip()) <= 40
                       for e in languages)
            or len({e["code"] for e in languages}) != len(languages)):
        raise PackageError("bad_manifest", "languages must be a list of {code, name}")


def parse_meta(raw: bytes) -> dict[str, Any]:
    """``package.json`` letto e controllato, con i campi normalizzati."""
    try:
        meta = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PackageError("bad_manifest", "package.json is not valid JSON") from exc
    if not isinstance(meta, dict):
        raise PackageError("bad_manifest", "package.json must be an object")
    fmt = meta.get("format", 1)
    if isinstance(fmt, bool) or not isinstance(fmt, int) or fmt < 1:
        raise PackageError("bad_manifest", "format must be a positive integer")
    if fmt > FORMAT:
        raise PackageError("newer_format", f"package format {fmt} is newer than {FORMAT}")
    pkg_id = meta.get("id")
    if not isinstance(pkg_id, str) or not ID_RE.match(pkg_id):
        raise PackageError("bad_manifest", "id must be author.name, lowercase")
    kind = meta.get("kind")
    if not isinstance(kind, str):
        raise PackageError("bad_manifest", "kind missing")
    if kind not in KINDS:
        raise UnknownKindError("unknown_kind", f"unknown kind {kind!r}")
    version = meta.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise PackageError("bad_manifest", "version must look like 1.2.3")
    hosts = meta.get("hosts") or []
    if not isinstance(hosts, list) or not all(isinstance(h, str) and HOST_RE.match(h) for h in hosts):
        raise PackageError("bad_manifest", "hosts must be a list of host names")
    ink = meta.get("tileInk")
    if ink is not None and not (isinstance(ink, str) and _INK_RE.match(ink)):
        raise PackageError("bad_manifest", "tileInk must be a colour like #1c1c22")
    preview = meta.get("preview") or []
    if not isinstance(preview, list) or len(preview) > MAX_PREVIEW_LINES:
        raise PackageError("bad_manifest", f"preview: at most {MAX_PREVIEW_LINES} lines")
    for line in preview:
        if (not isinstance(line, dict) or line.get("who") not in ("user", "jenny")
                or not isinstance(line.get("text"), (str, dict))):
            raise PackageError("bad_manifest", "preview lines are {who: user|jenny, text}")
    out = dict(meta)
    # Ogni pezzo della bottega è gratis: il prezzo di un pacchetto vecchio non si porta.
    out.pop("price", None)
    out["format"] = FORMAT
    out["title"] = _texts(meta.get("title"), "title", limit=60)
    out["summary"] = _texts(meta.get("summary"), "summary", limit=MAX_SUMMARY_CHARS)
    if meta.get("description") is not None:
        out["description"] = _texts(meta.get("description"), "description", limit=800)
    out["hosts"] = sorted({h.lower() for h in hosts})
    _links(meta, pkg_id, out)
    return out


def _check(meta: dict[str, Any], payload: dict[str, bytes], listing: dict[str, bytes]) -> Package:
    kind = meta["kind"]
    for rel in payload:
        if not payload_allowed(kind, rel):
            raise PackageError("bad_file", f"{rel!r} is not allowed in a {kind} package")
    for rel in REQUIRED[kind]:
        if rel not in payload:
            raise PackageError("bad_file", f"a {kind} package needs {rel}")
    declared = meta.get("lives")
    if declared is not None:
        actual = (Package(id=meta["id"], kind=kind, version=meta["version"], meta={},
                          payload=payload).lives if kind == "app" else declared)
        if declared != actual:
            raise PackageError("bad_manifest",
                               f"lives says {declared} but this {kind} lives in {actual}")
    for rel, data in listing.items():
        if rel in COVER_NAMES and len(data) > MAX_COVER_BYTES:
            raise PackageError("too_big", "the cover is larger than 200 KB")
        if rel in IMAGE_NAMES[len(COVER_NAMES):] and len(data) > MAX_COVER_BYTES:
            raise PackageError("too_big", f"{rel} is larger than 200 KB")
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


# ── il profilo: quel che la vetrina vede di un pezzo senza scaricarlo ──────


def outline(package: Package) -> dict[str, Any]:
    """Quel poco del payload che la vetrina deve vedere senza scaricare il pezzo.

    L'indice della bottega lo porta accanto a ``package.json``, così la vetrina, la
    scheda e il tool ``store`` si disegnano anche per un pezzo che non è ancora
    scaricato: dove vive (un'app lo dice nel suo ``app.json``), se contiene codice,
    Lo scrive la CLI della bottega con
    questa funzione, e lo rilegge :func:`from_outline`: una regola sola.
    """
    out: dict[str, Any] = {"lives": package.lives, "hasCode": package.has_code}
    if package.kind == "app" and "app.json" in package.payload:
        out["app"] = json.loads(package.payload["app.json"].decode("utf-8"))
    return out


def from_outline(entry: dict[str, Any]) -> Package:
    """Il pezzo come lo vede la vetrina, da una voce dell'indice: ``partial``, senza payload vero.

    ``package.json`` (``meta``) ripassa da :func:`parse_meta`, come quello di un pacchetto
    vero: l'indice è firmato, ma le regole del formato valgono comunque.
    """
    meta_raw = entry.get("meta")
    if not isinstance(meta_raw, dict):
        raise PackageError("bad_manifest", "the index entry has no meta")
    meta = parse_meta(json.dumps(meta_raw).encode("utf-8"))
    if meta["id"] != entry.get("id") or meta["version"] != entry.get("version"):
        raise PackageError("bad_manifest", "the index entry and its meta disagree")
    raw_shape = entry.get("outline")
    shape: dict[str, Any] = raw_shape if isinstance(raw_shape, dict) else {}
    payload: dict[str, bytes] = {}
    if meta["kind"] == "app" and isinstance(shape.get("app"), dict):
        payload["app.json"] = json.dumps(shape["app"]).encode("utf-8")
    remote = {k: v for k, v in entry.items() if k not in ("meta", "outline")}
    remote["hasCode"] = bool(shape.get("hasCode", entry.get("hasCode")))
    return Package(id=meta["id"], kind=meta["kind"], version=meta["version"], meta=meta,
                   payload=payload, partial=True, remote=remote)
