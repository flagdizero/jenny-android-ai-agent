"""Chi conduce un quaderno: una sola app.

Un'app con ``"conducts": true`` dice a Jenny, a ogni turno del quaderno dove è posata,
cosa fare adesso (``guide``): è lei che tiene il filo — in che tappa si è, cosa manca,
cosa viene dopo. Due app così nello stesso quaderno darebbero a Jenny due guide che
tirano da due parti, quindi la regola è una per quaderno. Le altre app ci stanno
comunque: tengono dati, e possono dire una riga breve (``tell``).

Finché il motore dei flussi di prima c'è, vale anche per lui: un quaderno con un flusso
acceso ha già chi lo conduce.
"""

from __future__ import annotations

from pathlib import Path

from jenny.apps.manifest import LoadedApp, find_app


def conducts(app: LoadedApp | None) -> bool:
    return bool(app is not None and not app.broken and app.manifest is not None
                and app.manifest.conducts)


def conductor(workspace: Path, root: Path) -> LoadedApp | None:
    """L'app che conduce il quaderno in *root*, o ``None``."""
    from jenny.board.placements import placed_slugs

    for slug in sorted(placed_slugs(root)):
        app = find_app(Path(workspace), slug)
        if conducts(app):
            return app
    return None


def check_can_place(workspace: Path | None, root: Path, slug: str) -> None:
    """``ValueError`` se *slug* conduce e il quaderno ha già chi lo conduce."""
    if workspace is None:
        return
    app = find_app(Path(workspace), slug)
    if not conducts(app):
        return
    other = conductor(Path(workspace), root)
    if other is not None and other.slug != slug:
        assert other.manifest is not None
        raise ValueError(
            f"This notebook is already run by the app «{other.manifest.name}»: only one "
            "app runs a notebook. Use another notebook, or remove that one first.")
