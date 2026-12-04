"""Riparazione/normalizzazione della cronologia messaggi (modulo "leaf").

Casa unica per la logica di riparazione della history condivisa tra runner,
session manager e memory: drop degli orfani (tool result senza tool_call),
backfill dei tool_use non soddisfatti, microcompact dei vecchi risultati tool,
e il taglio del prefisso orfano basato su ``find_legal_message_start``.

Leaf-level: dipende solo da stdlib + ``utils.helpers`` (nessun import verso
``agent.runner``/``session``), così runner/session/memory possono importarlo
senza cicli.
"""

from __future__ import annotations

import json
from typing import Any

from jenny.utils.helpers import persisted_tool_result_path

# find_legal_message_start vive in utils.helpers; qui serve solo a
# ``trim_orphan_prefix`` (uso interno), non è parte dell'API pubblica del modulo.

__all__ = [
    "drop_orphan_tool_results",
    "backfill_missing_tool_results",
    "microcompact",
    "BACKFILL_CONTENT",
    "COMPACTABLE_TOOLS",
    "SIDE_EFFECT_TOOLS",
    "MICROCOMPACT_BATCH",
    "MICROCOMPACT_KEEP_RECENT",
    "MICROCOMPACT_MIN_CHARS",
]

# Si svuota a blocchi di ``MICROCOMPACT_BATCH``, lasciandone intatti almeno
# ``MICROCOMPACT_KEEP_RECENT``: un risultato svuotato e' un messaggio cambiato a
# meta' prefisso, e da li' in poi la cache del provider si perde. Uno alla volta
# succedeva a ogni chiamata; a blocchi, una volta ogni dieci. Restano intatti fra
# 5 e 14 risultati, in media quanti ne teneva la finestra fissa da 10.
MICROCOMPACT_KEEP_RECENT = 5
MICROCOMPACT_BATCH = 10
MICROCOMPACT_MIN_CHARS = 500
# Dal 25/10/2026 anche i lettori pesanti che restavano fuori — browser, SSH,
# log, sorgenti, cronologia: un compito lungo con questi cresceva fino all'errore
# di contesto (v. ``agent/inflight_compaction.py``), perche' il microcompact non
# li svuotava. Il mascheramento delle osservazioni vecchie e' la compattazione
# piu' economica che ci sia (la «Complexity Trap», 2025: meta' del costo a parita'
# di risultati) e qui non costa niente aggiungerli.
COMPACTABLE_TOOLS = frozenset(
    {
        "read_file",
        "python_exec",
        "grep",
        "find_files",
        "web_search",
        "web_fetch",
        "list_dir",
        "list_exec_sessions",
        "browser_read",
        "browser_snapshot",
        "phone_snapshot",
        "ssh_exec",
        "debug",
        # Il nome di prima di ``debug``: le storie salvate ne hanno ancora.
        "get_recent_logs",
        "get_source",
        "recall_history",
        "recall_chat",
    }
)
# Quelli che fanno qualcosa oltre a leggere: il segnaposto non invita a
# rilanciarli, perche' rifare un comando per rivederne l'output lo rifa' davvero.
SIDE_EFFECT_TOOLS = frozenset({"python_exec", "ssh_exec"})
BACKFILL_CONTENT = "[Tool result unavailable — call was interrupted or lost]"


def drop_orphan_tool_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop tool results that have no matching assistant tool_call earlier."""
    declared: set[str] = set()
    updated: list[dict[str, Any]] | None = None
    for idx, msg in enumerate(messages):
        role = msg.get("role")
        if role == "assistant":
            for tc in msg.get("tool_calls") or []:
                if isinstance(tc, dict) and tc.get("id"):
                    declared.add(str(tc["id"]))
        if role == "tool":
            tid = msg.get("tool_call_id")
            if tid and str(tid) not in declared:
                if updated is None:
                    updated = [dict(m) for m in messages[:idx]]
                continue
        if updated is not None:
            updated.append(dict(msg))

    if updated is None:
        return messages
    return updated


def backfill_missing_tool_results(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Insert synthetic error results for orphaned tool_use blocks."""
    declared: list[tuple[int, str, str]] = []  # (assistant_idx, call_id, name)
    fulfilled: set[str] = set()
    for idx, msg in enumerate(messages):
        role = msg.get("role")
        if role == "assistant":
            for tc in msg.get("tool_calls") or []:
                if isinstance(tc, dict) and tc.get("id"):
                    name = ""
                    func = tc.get("function")
                    if isinstance(func, dict):
                        name = func.get("name", "")
                    declared.append((idx, str(tc["id"]), name))
        elif role == "tool":
            tid = msg.get("tool_call_id")
            if tid:
                fulfilled.add(str(tid))

    missing = [(ai, cid, name) for ai, cid, name in declared if cid not in fulfilled]
    if not missing:
        return messages

    updated = list(messages)
    offset = 0
    for assistant_idx, call_id, name in missing:
        insert_at = assistant_idx + 1 + offset
        while insert_at < len(updated) and updated[insert_at].get("role") == "tool":
            insert_at += 1
        updated.insert(
            insert_at,
            {
                "role": "tool",
                "tool_call_id": call_id,
                "name": name,
                "content": BACKFILL_CONTENT,
            },
        )
        offset += 1
    return updated


def microcompact(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace old compactable tool results with one-line summaries, a batch at a time."""
    compactable_indices: list[int] = []
    for idx, msg in enumerate(messages):
        if msg.get("role") == "tool" and msg.get("name") in COMPACTABLE_TOOLS:
            compactable_indices.append(idx)

    stale_count = (
        (len(compactable_indices) - MICROCOMPACT_KEEP_RECENT) // MICROCOMPACT_BATCH
    ) * MICROCOMPACT_BATCH
    if stale_count <= 0:
        return messages

    stale = compactable_indices[:stale_count]
    updated: list[dict[str, Any]] | None = None
    for idx in stale:
        msg = messages[idx]
        content = msg.get("content")
        if not isinstance(content, str) or len(content) < MICROCOMPACT_MIN_CHARS:
            continue
        if updated is None:
            updated = [dict(m) for m in messages]
        updated[idx]["content"] = _omitted_placeholder(msg.get("name", "tool"), content)

    return updated if updated is not None else messages


def _omitted_placeholder(name: str, content: str) -> str:
    """Il segnaposto di un risultato svuotato.

    Gli argomenti non servono: la ``tool_call`` che lo precede resta intatta. Il
    path di un output salvato su file si', perche' rileggerlo costa meno che
    rifare la chiamata (un ``web_fetch``, per dire).
    """
    path = persisted_tool_result_path(content)
    if path:
        return f"[{name} result omitted from context; full output still at {path}]"
    page = _saved_page(content) if name == "web_fetch" else None
    if page is not None:
        # «call the tool again» qui era un invito: il 04/11/2026 un aiutante ha
        # riscaricato 42 volte pagine che aveva già letto.
        url, saved, size = page
        return (f"[web_fetch {url}: {size} chars, out of your context; the whole page is in "
                f"{saved}. Use your notes, or read_file the part you need — do not fetch it "
                "again]")
    if name in SIDE_EFFECT_TOOLS:
        return (f"[{name} result omitted from context; the call above shows what ran — "
                "do not run it again only to see its output]")
    return f"[{name} result omitted from context; call the tool again if you need it]"


def _saved_page(content: str) -> tuple[str, str, int] | None:
    """(URL, file, caratteri) di un risultato di ``web_fetch`` salvato su file."""
    try:
        data = json.loads(content)
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("savedTo"), str):
        return None
    size = data.get("totalChars")
    return (str(data.get("url") or ""), data["savedTo"],
            size if isinstance(size, int) else len(str(data.get("text") or "")))
