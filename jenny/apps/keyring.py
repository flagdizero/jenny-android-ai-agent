"""Il portachiavi di un'app: i segreti che l'utente le dà, e che l'app usa senza leggerli.

È il ``.env`` di un'app, tenuto da Jenny. L'app dichiara nel manifest quali segreti
le servono e come si usano (``secrets``), in uno di due modi:

- **in una richiesta HTTPS** (``header`` o ``query``, verso un host di ``net``): lo
  aggiunge ``ctx.http`` (``board.micro.MicroHttp``) dopo che il codice ha finito
  di comporla;
- **come password di una casella di posta** (``mail``): la usa ``ctx.mail``
  (``jenny/apps/mail.py``) per entrare nel server che l'utente ha scritto insieme a
  lei. Un segreto così tiene più caselle (:class:`Mailbox`), fino a
  ``MAX_MAILBOXES``.

Il valore lo scrive **l'utente**: dalla schermata dell'app, che lo consegna e non
lo rilegge (``jenny.secrets`` nell'SDK → la casa → ``apps.secret.set``), o dal
foglio «Chiavi» della casa. Da lì in poi:

- **il Python dell'app non lo riceve**: lo usa il nocciolo (chi spedisce la
  richiesta, chi entra nel server di posta); dalle risposte e dagli errori il
  valore si toglie prima di restituirli. Non è un muro: il codice dell'app gira
  nello stesso processo, e uno scritto apposta per cercarlo in memoria potrebbe
  trovarlo (``docs/internals/security-model.md``);
- **la schermata dell'app lo vede mentre l'utente lo scrive**, e mai dopo: per
  ``jenny.secrets`` un segreto si scrive o si toglie, non si rilegge;
- **il modello non lo vede**: nessun tool lo legge; gli RPC ``apps.secret.*`` lo
  scrivono e dicono solo se c'è;
- **non finisce in nessuna copia**: sta in ``<runtime_root>/app-secrets/<slug>.json``
  (``chmod 600``), fuori dal workspace, quindi fuori da snapshot, backup e Drive,
  come la chiave della bottega. Chi ripristina su un telefono nuovo la rimette.

Una chiave parte solo in HTTPS e solo verso l'host che il manifest le dichiara:
cambiare host nel manifest non porta dietro una chiave data per un altro (il
valore è salvato con l'host per cui è stato dato). Una password di posta va solo
al server scritto insieme a lei: una casella si salva intera, e cambiare server
vuol dire riscrivere anche la password. Il codice dell'app sceglie una casella per
id, mai un server a cui collegarsi.
"""

from __future__ import annotations

import json
import os
import re
import secrets as _random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jenny.apps.manifest import MAX_MAILBOXES, SLUG_RE, AppManifest, AppSecret

MAX_SECRET_CHARS = 4096
_DIR = "app-secrets"

IMAPS_PORT = 993
#: La porta su cui la connessione nasce in chiaro e passa a TLS (``STARTTLS``)
#: prima di qualunque altra cosa; su tutte le altre TLS parte subito.
STARTTLS_PORT = 143
MAX_PASSWORD_CHARS = 1024
MAX_LABEL_CHARS = 40
_HOST_RE = re.compile(r"\A[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?\Z")
_ADDRESS_RE = re.compile(r"\A[^\s@<>\"]{1,64}@[a-z0-9.-]{1,253}\Z", re.IGNORECASE)
_ID_RE = re.compile(r"\A[0-9a-f]{8}\Z")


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
    write_private_json(path, data)


def write_private_json(path: Path, data: Any) -> None:
    """Scrive *data* in *path* intero o per niente, leggibile solo dall'app (``600``)."""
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


def clear_secret(workspace: Path, slug: str, name: str, item_id: str = "") -> bool:
    """Toglie il segreto *name*; per un segreto ``mail`` con *item_id*, quella casella sola."""
    data = _read(workspace, slug)
    if name not in data:
        return False
    if item_id:
        entry = data[name]
        rows = entry.get("items") if isinstance(entry, dict) else None
        if not isinstance(rows, list):
            return False
        kept = [row for row in rows if not (isinstance(row, dict) and row.get("id") == item_id)]
        if len(kept) == len(rows):
            return False
        if kept:
            data[name] = {"items": kept}
        else:
            del data[name]
    else:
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
    """I segreti che l'app chiede e se ci sono. Mai il valore.

    Un segreto ``mail`` porta anche le sue caselle (``items``), senza password.
    """
    data = _read(workspace, slug)
    out: list[dict[str, Any]] = []
    for s in manifest.secrets.values():
        if s.mail:
            boxes = [box.public() for box in _boxes(data, s)]
            out.append({"name": s.name, "host": "", "label": s.label, "mail": True,
                        "set": bool(boxes), "items": boxes})
        else:
            out.append({"name": s.name, "host": s.host, "label": s.label, "mail": False,
                        "set": bool(_value(data, s))})
    return out


def values_for(workspace: Path, slug: str,
               manifest: AppManifest) -> list[tuple[AppSecret, str]]:
    """Le chiavi HTTP di *slug* col loro valore (vuoto se manca): per chi spedisce
    le richieste, e per nessun altro. Le password di posta non ci sono mai."""
    data = _read(workspace, slug)
    return [(s, _value(data, s)) for s in manifest.secrets.values() if not s.mail]


# ── le caselle di posta: un segreto ``mail`` ────────────────────────────────


@dataclass(frozen=True)
class Mailbox:
    """Una casella, con la password: per chi si collega, e per nessun altro."""

    id: str
    label: str
    address: str
    host: str
    port: int
    user: str
    password: str

    def public(self) -> dict[str, Any]:
        """La casella come la vedono la schermata, Jenny e il codice dell'app."""
        return {"id": self.id, "label": self.label, "address": self.address,
                "host": self.host, "port": self.port, "user": self.user}


def _line(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _box(raw: Any) -> Mailbox | None:
    """Una riga del file, o ``None`` se non è una casella intera."""
    if not isinstance(raw, dict):
        return None
    box_id, host, port = raw.get("id"), raw.get("host"), raw.get("port")
    address, password = raw.get("address"), raw.get("value")
    if not (isinstance(box_id, str) and _ID_RE.match(box_id)):
        return None
    if not (isinstance(host, str) and _HOST_RE.match(host)):
        return None
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        return None
    if not (isinstance(address, str) and _ADDRESS_RE.match(address)):
        return None
    if not isinstance(password, str) or not password:
        return None
    return Mailbox(id=box_id, label=_line(raw.get("label")) or address, address=address,
                   host=host, port=port, user=_line(raw.get("user")) or address,
                   password=password)


def _boxes(data: dict[str, Any], secret: AppSecret) -> list[Mailbox]:
    entry = data.get(secret.name)
    rows = entry.get("items") if isinstance(entry, dict) else None
    boxes = [_box(row) for row in rows] if isinstance(rows, list) else []
    return [box for box in boxes if box is not None]


def mail_for_run(workspace: Path, slug: str, manifest: AppManifest) -> list[Mailbox]:
    """Le caselle di *slug* con la password: per ``ctx.mail`` e per nessun altro."""
    secret = manifest.mail_secret
    return _boxes(_read(workspace, slug), secret) if secret is not None else []


def clean_mailbox(*, address: Any, host: Any, password: Any, port: Any = None,
                  user: Any = None, label: Any = None) -> Mailbox:
    """Una casella da quel che l'utente ha scritto, senza id; ``ValueError`` col motivo.

    Non tocca il disco né la rete: chi la aggiunge la prova prima (``apps.secret.set``)
    e poi la salva con :func:`set_mailbox`.
    """
    address = _line(address)
    if not _ADDRESS_RE.match(address):
        raise ValueError("the address must look like name@example.com")
    host = _line(host).lower().rstrip(".")
    if not _HOST_RE.match(host):
        raise ValueError("the server is a host name, like imaps.example.com")
    if port in (None, ""):
        port = IMAPS_PORT
    if isinstance(port, str) and port.strip().isdigit():
        port = int(port.strip())
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        raise ValueError("the port is a number, usually 993")
    if not isinstance(password, str) or not password or len(password) > MAX_PASSWORD_CHARS \
            or "\n" in password or "\r" in password:
        raise ValueError("the password must be one line of text")
    return Mailbox(id="", label=_line(label)[:MAX_LABEL_CHARS] or address, address=address,
                   host=host, port=port, user=_line(user) or address, password=password)


def set_mailbox(workspace: Path, slug: str, secret: AppSecret, box: Mailbox) -> dict[str, Any]:
    """Salva *box* fra le caselle del segreto *secret* e la torna come la vede la schermata.

    Un indirizzo che c'è già si **sostituisce** (stesso id): è così che si cambia la
    password, o il server — che vuole la password di nuovo, perché la casella arriva
    intera.
    """
    if not secret.mail:
        raise ValueError(f"{secret.name} is not a mail secret")
    data = _read(workspace, slug)
    boxes = _boxes(data, secret)
    same = next((b for b in boxes if b.address.lower() == box.address.lower()), None)
    if same is None and len(boxes) >= MAX_MAILBOXES:
        raise ValueError(f"at most {MAX_MAILBOXES} mailboxes per app")
    saved = Mailbox(id=same.id if same else _random.token_hex(4), label=box.label,
                    address=box.address, host=box.host, port=box.port, user=box.user,
                    password=box.password)
    if same is None:
        boxes.append(saved)
    else:
        boxes[boxes.index(same)] = saved
    data[secret.name] = {"items": [{**b.public(), "value": b.password} for b in boxes]}
    _write(workspace, slug, data)
    return saved.public()
