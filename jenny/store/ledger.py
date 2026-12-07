"""Il registro della bottega: cosa è installato, da dove viene, e com'era.

Una riga di ``store_items`` (in ``state.sqlite``) per ogni pezzo installato:
l'id del pacchetto, il tipo, la versione, la cartella in cui sta davvero (che
può avere un suffisso, ``seduta-2``), l'hash del contenuto al momento
dell'installazione, l'origine (``bottega``, ``file``, ``jenny``) e se è nel
cestino. Sta negli snapshot come ogni tabella dello stato
(``jenny/db/shards.py``), così un ripristino riporta file e registro insieme.

«Cambiata da te» è il confronto fra l'hash di adesso
(:func:`jenny.store.kinds.content_hash`) e quello annotato qui.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from jenny.db.schema import Schema
from jenny.store.package import KINDS
from jenny.utils.clock import now_ms

ORIGINS = ("bottega", "file", "jenny")

SCHEMA = Schema(
    "store",
    (
        """
        CREATE TABLE store_items (
          id TEXT PRIMARY KEY,
          kind TEXT NOT NULL,
          folder TEXT NOT NULL,
          data TEXT NOT NULL
        );
        """,
    ),
)

_LOCK = threading.Lock()


@dataclass
class Item:
    id: str
    kind: str
    folder: str
    version: str
    origin: str
    hash: str
    installed_ms: int
    trash_id: str | None = None
    reviewed: bool = True
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _db(workspace: Path):
    from jenny import db

    return db.store_database(workspace, db.STATE, SCHEMA)


def _from_row(row: Any) -> Item | None:
    # Una riga di un tipo che questa Jenny non conosce più (un flusso preso prima
    # che il motore dei flussi sparisse) non è un pezzo installato: non ha una
    # cartella da guardare, e lo stesso id si può riprendere come app.
    if row["kind"] not in KINDS:
        return None
    try:
        data = json.loads(row["data"])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    data.update({"id": row["id"], "kind": row["kind"], "folder": row["folder"]})
    known = set(Item.__dataclass_fields__)
    try:
        return Item(**{k: v for k, v in data.items() if k in known})
    except TypeError:
        return None


def put(workspace: Path, item: Item) -> None:
    payload = {k: v for k, v in item.as_dict().items() if k not in ("id", "kind", "folder")}
    with _LOCK, _db(workspace).write() as conn:
        conn.execute(
            "INSERT INTO store_items(id, kind, folder, data) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET kind = excluded.kind, folder = excluded.folder, "
            "data = excluded.data",
            (item.id, item.kind, item.folder, json.dumps(payload, ensure_ascii=False, sort_keys=True)),
        )


def get(workspace: Path, item_id: str) -> Item | None:
    rows = _db(workspace).read("SELECT id, kind, folder, data FROM store_items WHERE id = ?", (item_id,))
    return _from_row(rows[0]) if rows else None


def by_folder(workspace: Path, kind: str, folder: str) -> Item | None:
    rows = _db(workspace).read(
        "SELECT id, kind, folder, data FROM store_items WHERE kind = ? AND folder = ?", (kind, folder))
    return _from_row(rows[0]) if rows else None


def all_items(workspace: Path) -> list[Item]:
    rows = _db(workspace).read("SELECT id, kind, folder, data FROM store_items ORDER BY kind, folder")
    return [item for row in rows if (item := _from_row(row)) is not None]


def remove(workspace: Path, item_id: str) -> None:
    with _LOCK, _db(workspace).write() as conn:
        conn.execute("DELETE FROM store_items WHERE id = ?", (item_id,))


def new_item(*, item_id: str, kind: str, folder: str, version: str, origin: str,
             content_hash: str, reviewed: bool, meta: dict[str, Any]) -> Item:
    if origin not in ORIGINS:
        raise ValueError(f"unknown origin {origin!r}")
    return Item(id=item_id, kind=kind, folder=folder, version=version, origin=origin,
                hash=content_hash, installed_ms=now_ms(), reviewed=reviewed, meta=meta)
