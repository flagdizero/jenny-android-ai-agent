"""La lingua di chi usa un'app: un set di traduzioni accanto ai dati di partenza.

Un'app che insegna o spiega qualcosa (un corso di lingua) porta i suoi dati di
partenza in ``data/<collezione>.jsonl`` **senza la lingua di chi la usa**, e una
cartella per lingua con il resto: ``data/lang/<codice>/<collezione>.jsonl``, le
stesse righe per ``id``, solo i campi da tradurre. Così il materiale si scrive una
volta, e una lingua in più è un set di file, non una copia dell'app.

Il set si unisce alla riga **solo quando si legge** (le query delle azioni, chi
legge una collezione senza azione): una riscrittura non lo vede mai, e non finisce
dentro il file dei dati. Un'app senza ``data/lang/`` non cambia in niente.

L'unione: un dizionario si fonde campo per campo, una lista posizione per
posizione (le battute di un dialogo, le domande di una lettura), il resto lo
sostituisce il set.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from jenny.utils.path import iter_jsonl

LANG_DIRNAME = "lang"
# Senza una scelta: la lingua con cui il corso è nato, se c'è.
DEFAULT_LANGUAGE = "it"


def languages(app_dir: Path) -> list[str]:
    """I codici dei set che l'app porta, in ordine."""
    root = app_dir / "data" / LANG_DIRNAME
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))


def pick(app_dir: Path, wanted: str | None = None) -> str | None:
    """Il set da usare: *wanted* se c'è, se no quello di partenza, se no il primo."""
    have = languages(app_dir)
    if not have:
        return None
    for code in (wanted, DEFAULT_LANGUAGE):
        if code and code in have:
            return code
    return have[0]


def merge(base: Any, over: Any) -> Any:
    """*over* sopra *base*: dizionari per campo, liste per posizione."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for key, value in over.items():
            out[key] = merge(base[key], value) if key in base else value
        return out
    if isinstance(base, list) and isinstance(over, list):
        out_list = [merge(b, o) for b, o in zip(base, over)]
        return out_list + base[len(over):] + over[len(base):]
    return over


def _read_set(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    bad: list[str] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        rows = {r["id"]: r for r in iter_jsonl(f, on_bad=bad.append)
                if isinstance(r, dict) and isinstance(r.get("id"), str)}
    if bad:
        logger.warning("Skipped {} corrupt line(s) in {}", len(bad), path)
    return rows


def with_language(app_dir: Path, collection: str, rows: list[dict],
                  wanted: str | None = None) -> list[dict]:
    """*rows* di *collection* con il set della lingua scelta unito, riga per ``id``.

    Le righe senza un corrispondente nel set restano come sono (quelle scritte
    dall'utente, o un set a cui manca qualcosa).
    """
    code = pick(app_dir, wanted)
    if code is None:
        return rows
    texts = _read_set(app_dir / "data" / LANG_DIRNAME / code / f"{collection}.jsonl")
    if not texts:
        return rows
    return [merge(r, texts[r["id"]]) if isinstance(r.get("id"), str) and r["id"] in texts else r
            for r in rows]
