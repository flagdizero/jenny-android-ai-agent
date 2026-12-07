"""La bottega in rete: scaricare l'indice e i pezzi dal server, e fidarsi solo della firma.

La vetrina è la cartella ``site/v1/`` del repo pubblico della bottega
(``github.com/flagdizero/jenny-store``), servita da GitHub Pages: tre cose, tutte con GET
e senza niente che dica chi sei: l'indice (``index.json`` più la sua firma), i pacchetti
(``p/<id>/<versione>.jenny``) e le copertine (``c/<sha256>.<ext>``). Il contratto sta in
quel repo, ``docs/api.md``. Su Pages non va mai messo un dominio suo: GitHub
reindirizzerebbe lì, e qui i redirect non si seguono (:func:`_client`).

**Si crede all'indice firmato, non al server.** L'indice si accetta solo se:

- la firma torna con una chiave scritta in Jenny (:mod:`jenny.store.signing`);
- il suo ``format`` è uno che questa Jenny legge;
- il ``serial`` non scende sotto l'ultimo visto: chi serve i file non può
  rimettere in vetrina un indice vecchio, con un pezzo ritirato dentro.

Un indice che non passa **non tocca** la copia buona. Un pacchetto si accetta
solo se dimensione e sha256 sono quelli dell'indice, **prima** di aprirlo; poi
:func:`jenny.store.catalog.package` controlla che dica di sé le stesse cose.

**Quando si va in rete**: solo per un gesto (aprire la bottega, installare,
aggiornare) o per il controllo giornaliero di chi ha preso almeno un pezzo
(:func:`daily_check`). Con la bottega spenta (``config.shop.enabled``) nessuna
richiesta, di nessun tipo: ogni funzione qui guarda :func:`enabled` prima di
aprire una connessione. Il tool ``store`` di Jenny non arriva mai qui.

La copia sta in ``<runtime_root>/shop-cache/``, fuori dal workspace: è un
derivato, si riscarica, e non va negli snapshot né nel Drive.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from loguru import logger

from jenny.store import signing

DEFAULT_SHOP_URL = "https://flagdizero.github.io/jenny-store/v1/"
INDEX_FORMAT = 1
MAX_INDEX_BYTES = 4 * 1024 * 1024
MAX_SIG_BYTES = 512
MAX_PACKAGE_BYTES = 2 * 1024 * 1024
MAX_COVER_BYTES = 200 * 1024
CACHE_CAP_BYTES = 30 * 1024 * 1024
FRESH_FOR_S = 3600
_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
_COVER_RE = re.compile(r"\Ac/([0-9a-f]{64})\.(svg|png|webp|jpg)\Z")


class ShopError(Exception):
    """Un no della bottega, con un codice che la casa sa dire.

    ``shop_off`` (spenta), ``offline`` (il server non risponde), ``needs_newer`` (il pezzo
    vuole una Jenny più nuova), ``not_found``, ``bad_package`` (byte che non tornano
    con l'indice).
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ── dove, e se ───────────────────────────────────────────────────────────


def cache_dir(workspace: Path) -> Path:
    from jenny.utils.locations import runtime_root_for

    return runtime_root_for(workspace) / "shop-cache"


def _config() -> Any:
    from jenny.config.loader import load_config

    return load_config()


def enabled() -> bool:
    try:
        return bool(_config().shop.enabled)
    except Exception:  # noqa: BLE001 — una config che non si legge non apre la rete
        return False


def base_url() -> str:
    try:
        url = (_config().shop.url or "").strip()
    except Exception:  # noqa: BLE001
        url = ""
    url = url or DEFAULT_SHOP_URL
    return url if url.endswith("/") else url + "/"


def host() -> str:
    return httpx.URL(base_url()).host


# ── la copia ─────────────────────────────────────────────────────────────


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def state(workspace: Path) -> dict[str, Any]:
    """``{serial, etag, fetched_ms, checked_ms, status}`` dell'ultima volta."""
    return _read_json(cache_dir(workspace) / "state.json")


def _save_state(workspace: Path, **changes: Any) -> dict[str, Any]:
    current = state(workspace)
    current.update(changes)
    _atomic_write(cache_dir(workspace) / "state.json",
                  json.dumps(current, sort_keys=True).encode("utf-8"))
    return current


@dataclass
class _Memo:
    mtime_ns: int = -1
    index: dict[str, Any] | None = None


_MEMO: dict[Path, _Memo] = {}


def check_index(body: bytes, signature: bytes, *, min_serial: int = 0) -> dict[str, Any]:
    """L'indice letto e verificato, o ``ValueError`` col motivo. Niente rete, niente disco."""
    try:
        index = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("the index is not JSON") from exc
    if not isinstance(index, dict):
        raise ValueError("the index is not an object")
    key = index.get("key")
    if not isinstance(key, str) or not signing.verify(key, body, signature):
        raise ValueError(f"the signature does not verify (key {key!r})")
    if index.get("format") != INDEX_FORMAT:
        raise ValueError(f"index format {index.get('format')!r} is not {INDEX_FORMAT}")
    serial = index.get("serial")
    if not isinstance(serial, int) or isinstance(serial, bool) or serial < 1:
        raise ValueError("bad serial")
    if serial < min_serial:
        raise ValueError(f"serial {serial} is below {min_serial}, already seen")
    if not isinstance(index.get("packages"), list):
        raise ValueError("packages must be a list")
    return index


def cached_index(workspace: Path) -> dict[str, Any] | None:
    """L'ultimo indice buono, riverificato dal disco (una volta per versione del file)."""
    folder = cache_dir(workspace)
    path = folder / "index.json"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return None
    memo = _MEMO.setdefault(folder, _Memo())
    if memo.mtime_ns == mtime:
        return memo.index
    try:
        index = check_index(path.read_bytes(), (folder / "index.json.sig").read_bytes())
    except (OSError, ValueError) as exc:
        logger.warning("shop: the cached index is not valid any more: {}", exc)
        index = None
    memo.mtime_ns, memo.index = mtime, index
    return index


def cover_path(workspace: Path, name: str) -> Path | None:
    """La copertina ``<sha256>.<ext>`` dalla copia, se c'è."""
    if not re.fullmatch(r"[0-9a-f]{64}\.(svg|png|webp|jpg)", name):
        return None
    path = cache_dir(workspace) / "covers" / name
    return path if path.is_file() else None


def _trim_covers(workspace: Path, keep: set[str]) -> None:
    """Via le copertine che l'indice non cita più; sopra il tetto, anche le più vecchie."""
    folder = cache_dir(workspace) / "covers"
    if not folder.is_dir():
        return
    for path in list(folder.iterdir()):
        if path.name not in keep:
            path.unlink(missing_ok=True)
    files = sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    for path in files:
        if total <= CACHE_CAP_BYTES:
            break
        total -= path.stat().st_size
        path.unlink(missing_ok=True)


# ── la rete ──────────────────────────────────────────────────────────────


def _validate(url: str) -> tuple[bool, str | None]:
    from jenny.security.network import validate_url_target

    return validate_url_target(url)


def _client() -> httpx.AsyncClient:
    from jenny.security.fetch import JENNY_USER_AGENT

    return httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False,
                             headers={"User-Agent": JENNY_USER_AGENT})


async def _get(client: httpx.AsyncClient, url: str, *, cap: int,
               headers: dict[str, str] | None = None,
               accept: frozenset[int] = frozenset({200})) -> tuple[int, bytes, httpx.Headers]:
    from jenny.security.fetch import open_validated_stream, read_capped

    # https sempre, tranne quando chi prova ha messo apposta un indirizzo http in
    # ``config.shop.url``: allora vale per tutta la catena.
    https_only = base_url().startswith("https://")
    async with open_validated_stream(client, url, validate=_validate, headers=headers,
                                     https_only=https_only, accept=accept) as (response, _):
        body = await read_capped(response, cap, "too large") if response.status_code == 200 else (
            await read_capped(response, 64 * 1024, "too large"))
        return response.status_code, body, response.headers


def _now_ms() -> int:
    return int(time.time() * 1000)


async def refresh(workspace: Path, *, force: bool = False, past_cache: bool = False,
                  client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Aggiorna la copia dell'indice, se serve. Torna lo stato per la casa.

    ``status``: ``off`` (spenta: nessuna richiesta), ``fresh`` (la copia ha meno di
    un'ora), ``unchanged`` (304), ``updated``, ``offline`` (il server non risponde),
    ``rejected`` (risposta che non si verifica: la copia buona resta).

    ``past_cache`` (l'«Aggiorna» a mano della casa) aggiunge ``?v=<secondi>`` a indice
    e firma: la cache davanti al server (Cloudflare, ore) non risponde con la copia
    vecchia, e indice e firma arrivano dallo stesso momento. Il giro giornaliero non
    lo usa: lì qualche ora di ritardo non conta, e la cache resta utile.
    """
    if not enabled():
        return {"status": "off"}
    before = state(workspace)
    now = _now_ms()
    if (not force and cached_index(workspace) is not None
            and now - int(before.get("fetched_ms") or 0) < FRESH_FOR_S * 1000):
        return {"status": "fresh", **_public(before)}
    own = client is None
    client = client or _client()
    base = base_url()
    try:
        headers = {}
        etag = before.get("etag")
        if isinstance(etag, str) and cached_index(workspace) is not None:
            headers["If-None-Match"] = etag
        bust = f"?v={now // 1000}" if past_cache else ""
        status, body, resp_headers = await _get(client, base + "index.json" + bust,
                                                cap=MAX_INDEX_BYTES, headers=headers,
                                                accept=frozenset({200, 304}))
        if status == 304:
            saved = _save_state(workspace, fetched_ms=now, checked_ms=now, status="unchanged")
            return {"status": "unchanged", **_public(saved)}
        _status, signature, _ = await _get(client, base + "index.json.sig" + bust,
                                           cap=MAX_SIG_BYTES)
        try:
            index = check_index(body, signature, min_serial=int(before.get("serial") or 0))
        except ValueError as exc:
            logger.warning("shop: index refused: {}", exc)
            saved = _save_state(workspace, checked_ms=now, status="rejected")
            return {"status": "rejected", **_public(saved)}
        folder = cache_dir(workspace)
        _atomic_write(folder / "index.json.sig", signature)
        _atomic_write(folder / "index.json", body)
        saved = _save_state(workspace, serial=index["serial"], etag=resp_headers.get("etag"),
                            fetched_ms=now, checked_ms=now, status="updated")
        await _fetch_covers(workspace, client, index)
        return {"status": "updated", **_public(saved)}
    except (httpx.HTTPError, ValueError, OSError) as exc:
        logger.info("shop: the server did not answer: {}", exc)
        saved = _save_state(workspace, checked_ms=now, status="offline")
        return {"status": "offline", **_public(saved)}
    finally:
        if own:
            await client.aclose()


def _public(saved: dict[str, Any]) -> dict[str, Any]:
    return {"fetched_ms": saved.get("fetched_ms"), "serial": saved.get("serial")}


async def _fetch_covers(workspace: Path, client: httpx.AsyncClient, index: dict[str, Any]) -> None:
    """Le immagini che mancano alla copia (copertina e icona), verificate per hash.

    Una che non arriva si salta: la casa mostra la copertina, o il glifo del tipo.
    """
    keep: set[str] = set()
    for entry in index.get("packages") or []:
        if not isinstance(entry, dict):
            continue
        for ref in (entry.get("cover"), entry.get("icon")):
            if not isinstance(ref, dict):
                continue
            m = _COVER_RE.match(str(ref.get("url") or ""))
            if not m or m.group(1) != ref.get("sha256"):
                continue
            name = f"{m.group(1)}.{m.group(2)}"
            keep.add(name)
            if cover_path(workspace, name) is not None:
                continue
            try:
                _s, data, _h = await _get(client, base_url() + ref["url"], cap=MAX_COVER_BYTES)
            except (httpx.HTTPError, ValueError) as exc:
                logger.info("shop: image {} not fetched: {}", name, exc)
                continue
            if hashlib.sha256(data).hexdigest() == m.group(1):
                _atomic_write(cache_dir(workspace) / "covers" / name, data)
    _trim_covers(workspace, keep)


def _version_code() -> int | None:
    from jenny.runtime.update_check import _android_version_code

    return _android_version_code()


def too_new(entry: dict[str, Any]) -> bool:
    """Il pezzo vuole una Jenny più nuova di questa (``minJenny`` è il ``versionCode``)."""
    need = entry.get("minJenny")
    if not isinstance(need, int) or need <= 0:
        return False
    have = _version_code()
    return have is not None and have < need


_SOURCE_REPO_RE = re.compile(r"\Ahttps://github\.com/[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}\Z")
_SOURCE_COMMIT_RE = re.compile(r"\A[0-9a-f]{40}\Z")
_SOURCE_PATH_RE = re.compile(r"\A[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*\Z")


def source_link(entry: dict[str, Any] | None, pkg_id: str) -> dict[str, str] | None:
    """Dove sta il codice del pezzo: ``{url, commit}`` (il commit in breve), o ``None``.

    Dall'indice 18 ogni voce dice da quale codice viene (``source``: il repo pubblico,
    il commit, la cartella), e la CI della bottega ricostruisce il pezzo da lì prima di
    pubblicarlo. La voce sta in un indice firmato, ma il link si apre fuori da Jenny:
    passa solo un repo https su github.com, un commit intero e una cartella che finisce
    col nome del pezzo; qualunque altra cosa non dà link. Un indice di prima non ha
    ``source``, e la scheda non dice niente.
    """
    source = (entry or {}).get("source")
    if not isinstance(source, dict):
        return None
    repo, commit, path = source.get("repo"), source.get("commit"), source.get("path")
    if not (isinstance(repo, str) and _SOURCE_REPO_RE.match(repo)
            and isinstance(commit, str) and _SOURCE_COMMIT_RE.match(commit)
            and isinstance(path, str) and _SOURCE_PATH_RE.match(path)):
        return None
    parts = path.split("/")
    if ".." in parts or "." in parts or parts[-1] != pkg_id:
        return None
    return {"url": f"{repo}/tree/{commit}/{path}", "commit": commit[:7]}


async def fetch_package(workspace: Path, entry: dict[str, Any], *,
                        client: httpx.AsyncClient | None = None) -> bytes:
    """I byte di un pacchetto, verificati contro la sua voce dell'indice."""
    if not enabled():
        raise ShopError("shop_off", "the shop is switched off")
    if too_new(entry):
        raise ShopError("needs_newer", f"{entry.get('id')} needs a newer Jenny")
    url = str(entry.get("url") or "")
    expected = (entry.get("id"), entry.get("version"))
    if url != f"p/{expected[0]}/{expected[1]}.jenny":
        raise ShopError("bad_package", f"bad url {url!r}")
    own = client is None
    client = client or _client()
    try:
        status, data, _h = await _get(client, base_url() + url, cap=MAX_PACKAGE_BYTES,
                                      accept=frozenset({200, 404}))
    except (httpx.HTTPError, ValueError) as exc:
        raise ShopError("offline", f"the shop did not answer: {exc}") from exc
    finally:
        if own:
            await client.aclose()
    if status == 404:
        raise ShopError("not_found", f"{expected[0]} {expected[1]} is not on the server")
    if len(data) != entry.get("size") or hashlib.sha256(data).hexdigest() != entry.get("sha256"):
        raise ShopError("bad_package", f"{expected[0]} {expected[1]}: the bytes do not match")
    return data


# ── il controllo giornaliero ─────────────────────────────────────────────


def wants_daily_check(workspace: Path) -> bool:
    """Solo chi ha preso almeno un pezzo dalla bottega, e con la bottega accesa."""
    if not enabled():
        return False
    from jenny.store import ledger

    return any(item.origin == "bottega" and item.trash_id is None
               for item in ledger.all_items(workspace))


async def daily_check(workspace: Path) -> dict[str, Any]:
    """Il giro del job di sistema: aggiorna la copia per il pallino «Aggiorna», niente altro."""
    if not wants_daily_check(workspace):
        return {"status": "skipped"}
    return await refresh(workspace, force=True)
