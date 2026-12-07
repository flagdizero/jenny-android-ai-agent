"""Le app nel formato di prima: l'utente lo viene a sapere, una volta per app.

Dal formato 3 (``jenny/apps/manifest.py``) un ``app.json`` senza ``"format": 3`` è
un'app rotta, senza traduzione: chi si aggiorna da una Jenny di prima si
ritroverebbe le sue app ferme, con l'errore solo nella griglia delle app. Questo
modulo glielo dice nella chat principale, con frasi del codice
(``runtime/user_text.py``), come ``changed_notice``: senza notifica e senza
Telegram (``ChannelDeliverer.say_in_chat``).

Si distinguono due casi, perché il rimedio è diverso:

- un pezzo della bottega (registrato in ``ledger`` con origine ``bottega``) si
  aggiorna dalla Bottega, che porta la versione nuova e tiene i dati;
- un'app dell'utente (o fatta da Jenny per lui) la riscrive Jenny col tool
  ``app``: i file dei dati non cambiano.

Il segno sta in ``cron_meta`` (``state.sqlite``): le cartelle già dette. Un'app
vecchia che arriva dopo (un backup ripristinato) si dice al suo turno; una già
detta non si ripete.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loguru import logger

META_KEY = "old_apps_notice"
_MAX_NAMES = 8
_MANIFEST_MAX = 200_000


def old_apps(workspace: Path) -> list[str]:
    """Le cartelle di ``apps/`` con un ``app.json`` leggibile ma non del formato 3."""
    from jenny.apps.manifest import FORMAT

    root = Path(workspace) / "apps"
    found: list[str] = []
    try:
        folders = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return []
    for folder in folders:
        path = folder / "app.json"
        try:
            if path.stat().st_size > _MANIFEST_MAX:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("format") != FORMAT:
            found.append(folder.name)
    return found


def _told(cron: Any) -> set[str]:
    raw = cron.meta(META_KEY)
    try:
        told = json.loads(raw).get("told") if raw else []
    except (ValueError, AttributeError):
        told = []
    return {str(x) for x in told} if isinstance(told, list) else set()


def _names(folders: list[str], language: str | None) -> str:
    from jenny.runtime.user_text import say

    shown = ", ".join(f"«{f}»" for f in folders[:_MAX_NAMES])
    if len(folders) > _MAX_NAMES:
        shown += say("changed.envelope_more", language, count=len(folders) - _MAX_NAMES)
    return shown


def notice_text(own: list[str], shop: list[str], language: str | None = None) -> str:
    from jenny.runtime.user_text import say

    parts = [say("old_apps.intro", language)]
    if own:
        parts.append(say("old_apps.own", language, apps=_names(own, language)))
    if shop:
        parts.append(say("old_apps.shop", language, apps=_names(shop, language)))
    return "\n\n".join(parts)


async def announce_old_apps(agent: Any, workspace: Path, cron: Any) -> int:
    """Dice quali app sono nel formato di prima e cosa fare. Torna quante app ha nominato."""
    say_in_chat = getattr(agent, "say_in_chat", None)
    if say_in_chat is None:
        return 0
    told = _told(cron)
    new = [f for f in old_apps(workspace) if f not in told]
    if not new:
        return 0
    from jenny.session.places import main_place
    from jenny.store import ledger

    try:
        from_shop = {i.folder for i in ledger.all_items(workspace)
                     if i.kind == "app" and i.origin == "bottega"}
    except Exception:
        logger.exception("old apps: the shop register is unreadable, every app counts as yours")
        from_shop = set()
    own = [f for f in new if f not in from_shop]
    shop = [f for f in new if f in from_shop]
    await say_in_chat(main_place(workspace).chat_id, notice_text(own, shop))
    cron.set_meta(META_KEY, json.dumps({"told": sorted(told | set(new))}))
    logger.info("old apps: notice delivered for {} apps", len(new))
    return len(new)
