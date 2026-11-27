"""Il tool ``store``: Jenny cerca nella bottega e propone un pezzo, mai lo installa.

Due azioni. ``search`` legge il catalogo di serie e dice per ogni pezzo cosa
fa, di che tipo è, se c'è già. ``suggest`` restituisce il ``chatLink`` del
pezzo: scritto da solo su una riga, la chat lo disegna come la scheda dello
scaffale, con «Installa» e «Guarda» (``shared/store-card.js``). Il tocco su
«Installa» è dell'utente: le RPC ``store.*`` non le raggiunge nessun tool.

Il tool è sempre nella lista, in ogni chat: la lista dei tool non cambia da un
turno all'altro, perché la cache del provider comincia da lì.
"""

from __future__ import annotations

import json
from typing import Any

from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.schema import StringSchema, tool_parameters_schema

SCHEME = "jenny://store/"
_HOWTO = (
    "To show a piece to the user, copy its chatLink exactly, alone on its own line: the chat "
    "turns it into a card with Install and Look. Only the user installs: never say a piece is "
    "installed because you suggested it."
)


@tool_parameters(
    tool_parameters_schema(
        action=StringSchema(
            "search: list the pieces of the shop (optionally matching words); "
            "suggest: get the chatLink of one piece by id.",
            enum=["search", "suggest"],
        ),
        query=StringSchema("For search: words to match (optional).", max_length=120),
        id=StringSchema("For suggest: the piece id, as search returned it.", max_length=80),
        required=["action"],
    )
)
class StoreTool(Tool):
    """Search the shop of ready apps, skills and flows, and suggest one to the user."""

    _scopes = {"core", "orchestrator"}

    name = "store"
    description = (
        "The shop of ready pieces for Jenny: apps (they open), skills (you learn them) and "
        "flows (a notebook that goes through phases). Search it when the user wants to do "
        "something a ready piece already does, and suggest that piece instead of building "
        "one. " + _HOWTO
    )

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(workspace=ctx.workspace)

    def __init__(self, workspace: Any = None):
        self.workspace = workspace

    @property
    def read_only(self) -> bool:
        return True

    def _state(self, package: Any) -> str:
        if isinstance(package.meta.get("builtin"), str):
            return "comes with Jenny"
        if self.workspace is None:
            return "not installed"
        from pathlib import Path

        from jenny.store import ledger

        item = ledger.get(Path(self.workspace), package.id)
        if item is None:
            return "not installed"
        return "in the trash" if item.trash_id else f"installed as {item.folder!r}"

    async def execute(self, action: str = "", query: str = "", id: str = "", **kwargs: Any) -> str:  # noqa: A002
        from jenny.store.catalog import catalog, find

        if action == "suggest":
            package = find(str(id or "").strip())
            if package is None:
                return json.dumps({"error": "No such piece. Use action=search first."})
            title = package.text("title", "en").replace("[", "(").replace("]", ")")
            return json.dumps({
                "id": package.id, "state": self._state(package),
                "chatLink": f"[{title}]({SCHEME}{package.id})",
                "howto": _HOWTO,
            }, ensure_ascii=False)
        words = [w for w in str(query or "").lower().split() if w]
        out = []
        for package in catalog():
            text = " ".join(
                package.text(k, lang) for k in ("title", "summary", "description") for lang in ("en", "it")
            ).lower()
            if words and not any(w in text for w in words):
                continue
            out.append({
                "id": package.id, "kind": package.kind, "title": package.text("title", "en"),
                "summary": package.text("summary", "en"), "price": package.meta.get("price") or "free",
                "state": self._state(package),
            })
        if not out:
            return json.dumps({"pieces": [], "note": "Nothing in the shop matches. You can build it instead."})
        return json.dumps({"pieces": out, "howto": "Use action=suggest with an id to show it."},
                          ensure_ascii=False)


TOOLS = [StoreTool]
