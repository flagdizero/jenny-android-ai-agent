"""I comandi ``inbox.*``: i quaderni che hanno scritto mentre non c'eri.

``inbox.list`` dà le righe del registro (``webui.notebook_inbox``), solo dei
quaderni che ci sono ancora; ``inbox.seen`` le toglie per il quaderno la cui
chat è arrivata a schermo. Li chiama solo la casa: nessun tool del modello li
raggiunge, e non c'è niente da raggiungere — è lo stato di un segno sullo
schermo, non un contenuto.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from jenny.webui.commands import CommandContext, CommandError, required_str

# Il frame che dice alle altre finestre aperte (la casa da un altro dispositivo
# del tailnet) di rileggere: chi segna «letto» da qui lo vede già.
CHANGED_EVENT = {"_notebook_inbox_changed": True}


def _exists(ctx: CommandContext):
    from jenny.config.paths import get_wikis_path
    from jenny.utils.wiki_paths import is_wiki_root

    wikis = get_wikis_path(ctx.get_workspace_root())
    return lambda name: is_wiki_root(wikis / name)


async def inbox_list(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """I quaderni con risposte non lette, dall'ultimo che ha scritto."""
    from jenny.webui import notebook_inbox

    items = await asyncio.to_thread(notebook_inbox.entries, exists=_exists(ctx))
    return {"ok": True, "inbox": items}


async def inbox_seen(ctx: CommandContext, params: Mapping[str, Any]) -> dict[str, Any]:
    """La chat del quaderno ``name`` è a schermo: le sue risposte sono lette."""
    from jenny.runtime import ui_events
    from jenny.session.keys import is_valid_project_name
    from jenny.webui import notebook_inbox

    name = required_str(params, "name").strip()
    if not is_valid_project_name(name):
        raise CommandError("bad_request", "not a notebook name")
    removed = await asyncio.to_thread(notebook_inbox.seen, name)
    if removed:
        await ui_events.emit(CHANGED_EVENT)
    return {"ok": True, "removed": removed}


INBOX_COMMANDS = {
    "inbox.list": inbox_list,
    "inbox.seen": inbox_seen,
}
