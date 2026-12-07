"""Il portachiavi di un'app: le chiavi che l'utente le dà per parlare col suo server.

Un'app che fa da client a un servizio (``net`` nel manifest) dichiara quali chiavi
le servono e dove vanno (``secrets``: host, header o parametro). Il valore lo
scrive **l'utente**, dalle impostazioni dell'app; da lì in poi lo aggiunge Jenny
alle richieste verso quell'host (``board.micro.MicroHttp``), e basta:

- **il Python dell'app non lo vede**: lo aggiunge chi spedisce la richiesta, dopo
  che il codice ha finito di comporla; dalle risposte e dagli errori il valore si
  toglie prima di restituirli;
- **il modello non lo vede**: nessun tool lo legge; gli RPC ``apps.secret.*`` lo
  scrivono e dicono solo se c'è;
- **non finisce in nessuna copia**: sta in ``<runtime_root>/app-secrets/<slug>.json``
  (``chmod 600``), fuori dal workspace, quindi fuori da snapshot, backup e Drive,
  come la chiave della bottega. Chi ripristina su un telefono nuovo la rimette.

Una chiave parte solo in HTTPS e solo verso l'host che il manifest le dichiara:
cambiare host nel manifest non porta dietro una chiave data per un altro (il
valore è salvato con l'host per cui è stato dato).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from jenny.apps.manifest import SLUG_RE, AppManifest, AppSecret

MAX_SECRET_CHARS = 4096
_DIR = "app-secrets"


def _path(workspace: Path, slug: str) -> Path | None:
    from jenny.utils.locations import runtime_root_for

    if not SLUG_RE.match(slug or ""):
        return None
    return runtime_root_for(Path(workspace)) / _DIR / f"{slug}.json"


def _read(workspace: Path, slug: str) -> dict[str, Any]:
    path = _path(workspace, slug)
    if path is None:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(workspace: Path, slug: str, data: dict[str, Any]) -> None:
    path = _path(workspace, slug)
    if path is None:
        raise ValueError(f"invalid app name {slug!r}")
    if not data:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def set_secret(workspace: Path, slug: str, secret: AppSecret, value: str) -> None:
    """Salva *value* per la chiave *secret* di *slug*, legata all'host dichiarato."""
    value = value.strip() if isinstance(value, str) else ""
    if not value or len(value) > MAX_SECRET_CHARS or "\n" in value or "\r" in value:
        raise ValueError("the key must be one line of text")
    data = _read(workspace, slug)
    data[secret.name] = {"host": secret.host, "value": value}
    _write(workspace, slug, data)


def clear_secret(workspace: Path, slug: str, name: str) -> bool:
    data = _read(workspace, slug)
    if name not in data:
        return False
    del data[name]
    _write(workspace, slug, data)
    return True


def forget_app(workspace: Path, slug: str) -> None:
    """L'app non c'è più: nemmeno le sue chiavi."""
    try:
        _write(workspace, slug, {})
    except (OSError, ValueError):
        pass


def _value(data: dict[str, Any], secret: AppSecret) -> str:
    entry = data.get(secret.name)
    if not isinstance(entry, dict) or entry.get("host") != secret.host:
        return ""
    value = entry.get("value")
    return value if isinstance(value, str) else ""


def status(workspace: Path, slug: str, manifest: AppManifest) -> list[dict[str, Any]]:
    """Le chiavi che l'app chiede e se ci sono. Mai il valore."""
    data = _read(workspace, slug)
    return [{"name": s.name, "host": s.host, "label": s.label,
             "set": bool(_value(data, s))} for s in manifest.secrets.values()]


def values_for(workspace: Path, slug: str,
               manifest: AppManifest) -> list[tuple[AppSecret, str]]:
    """Le chiavi di *slug* col loro valore (vuoto se manca): per chi spedisce le
    richieste, e per nessun altro."""
    data = _read(workspace, slug)
    return [(s, _value(data, s)) for s in manifest.secrets.values()]
