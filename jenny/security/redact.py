"""Toglie i segreti da una riga di log prima che arrivi su disco o al modello.

I log di Jenny li legge il modello (il tool ``debug``) e restano sul telefono per
settimane (``jenny.diagnostics.logfiles``): una chiave API scritta per sbaglio in
una riga, o dentro il testo di un'eccezione, non deve sopravvivere fino a lì.

Due strati, perché nessuno dei due basta da solo:

- **i valori esatti** che Jenny conosce: ogni stringa della config sotto una chiave
  che dice segreto (chiavi dei provider, token di Telegram, il segreto del gateway,
  password SSH) e i segreti di abbinamento delle altre Jenny. Un valore esatto non
  sbaglia mai, ma conosce solo quel che c'è in config;
- **le forme note**: ``sk-…``, ``Bearer …``, ``token=``/``key=`` nelle URL e nei
  ``chiave=valore``, i token di Telegram, le chiavi Google e GitHub. Prendono anche
  un segreto che non è in config (una chiave incollata in chat e finita in un URL).

I valori esatti si rileggono da soli quando la config o la cartella delle altre
Jenny cambiano (al massimo ogni :data:`REFRESH_EVERY_S`): chi aggiunge una chiave
dalle impostazioni non deve riavviare perché sparisca dai log.
"""

from __future__ import annotations

import base64
import json
import re
import threading
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

#: Il segnaposto. Una parola sola, che ``grep`` trova.
MASK = "REDACTED"

#: Sotto questa lunghezza un «segreto» della config è più probabilmente un valore
#: vuoto o di prova, e toglierlo ovunque cancellerebbe parole normali.
MIN_SECRET_LEN = 8

#: Ogni quanto, al più, si guarda se config o altre Jenny sono cambiate.
REFRESH_EVERY_S = 30.0

# Le parole che fanno di una chiave della config un segreto. Stesso criterio del
# tool ``my`` (``SelfTool._SENSITIVE_NAMES``), più ``passphrase`` e ``key`` da
# sola: ``apiKey`` → ``api`` + ``key``.
_SENSITIVE_PARTS = frozenset({
    "secret", "password", "passphrase", "token", "credential", "auth", "key", "apikey",
})
# Chiavi che contengono una di quelle parole ma non portano segreti.
_NOT_SECRET_KEYS = frozenset({
    "max_tokens", "maxtokens", "context_window_tokens", "contextwindowtokens",
    "key_path", "keypath", "keyfile", "key_file", "authmode", "auth_mode",
})

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Chiavi in forma nota.
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), f"sk-{MASK}"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), MASK),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"), MASK),
    (re.compile(r"\bxox[abpr]-[A-Za-z0-9\-]{10,}"), MASK),
    # Il token di un bot Telegram, anche dentro ``api.telegram.org/bot<token>/``.
    (re.compile(r"(?:(?<=bot)|(?<![\w]))\d{6,12}:[A-Za-z0-9_\-]{30,}"), MASK),
    # ``Authorization: Bearer …``.
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=\-]{8,}"), rf"\g<1>{MASK}"),
    # ``?token=…``, ``&api_key=…``, ``#bs=…`` (il segreto della casa nell'URL).
    (
        re.compile(
            r"(?i)([?&#;](?:[\w\-]*?(?:token|api[_\-]?key|apikey|secret|password|"
            r"passphrase|auth|sig|signature)|key|bs)=)[^&#\s\"'<>]+"
        ),
        rf"\g<1>{MASK}",
    ),
    # ``api_key: …``, ``"token": "…"``, ``password=…`` in testo e JSON.
    (
        re.compile(
            r"(?i)\b([\w\-]*?(?:api[_\-]?key|apikey|token|secret|password|passphrase|"
            r"credential))([\"']?\s*[:=]\s*[\"']?)([^\s\"',;&}\]]{6,})"
        ),
        rf"\g<1>\g<2>{MASK}",
    ),
)


def _key_parts(key: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
    return [p for p in re.split(r"[_\-.\s]+", spaced.lower()) if p]


def is_secret_key(key: str) -> bool:
    """La chiave *key* della config porta un segreto?"""
    lowered = key.lower()
    if lowered in _NOT_SECRET_KEYS:
        return False
    parts = _key_parts(key)
    if "tokens" in parts:
        return False
    return lowered in _SENSITIVE_PARTS or any(p in _SENSITIVE_PARTS for p in parts)


def secrets_in(data: Any) -> set[str]:
    """Ogni stringa sotto una chiave segreta, a qualunque profondità di *data*."""
    found: set[str] = set()

    def walk(node: Any, secret: bool) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                walk(value, secret or (isinstance(key, str) and is_secret_key(key)))
        elif isinstance(node, list | tuple):
            for value in node:
                walk(value, secret)
        elif secret and isinstance(node, str):
            value = node.strip()
            if len(value) >= MIN_SECRET_LEN:
                found.add(value)

    walk(data, False)
    return found


def _peer_secrets(peers_dir: Path) -> set[str]:
    """I segreti di abbinamento nelle loro forme di testo (sono 32 byte grezzi)."""
    found: set[str] = set()
    try:
        files = sorted(peers_dir.glob("*.key"))
    except OSError:
        return found
    for path in files:
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        found.add(raw.hex())
        found.add(base64.b64encode(raw).decode().rstrip("="))
        found.add(base64.urlsafe_b64encode(raw).decode().rstrip("="))
    return found


class _Known:
    """I valori esatti, con le sorgenti da cui si rileggono."""

    def __init__(self) -> None:
        self.values: frozenset[str] = frozenset()
        self.regex: re.Pattern[str] | None = None
        self.config_path: Path | None = None
        self.peers_dir: Path | None = None
        self.stamp: tuple[float, float] | None = None
        self.checked_at = 0.0
        self.lock = threading.Lock()
        self.busy = threading.local()

    def set(self, values: Iterable[str]) -> None:
        kept = frozenset(v for v in values if isinstance(v, str) and len(v) >= MIN_SECRET_LEN)
        regex = None
        if kept:
            ordered = sorted(kept, key=len, reverse=True)
            regex = re.compile("|".join(re.escape(v) for v in ordered))
        self.values, self.regex = kept, regex


_KNOWN = _Known()


def set_known_secrets(values: Iterable[str]) -> None:
    """Sostituisce i valori esatti da togliere (per i test e per chi li sa già)."""
    _KNOWN.set(values)


def watch_sources(config_path: Path | None, peers_dir: Path | None) -> None:
    """Da dove rileggere i valori esatti; li legge subito."""
    _KNOWN.config_path = Path(config_path) if config_path else None
    _KNOWN.peers_dir = Path(peers_dir) if peers_dir else None
    _KNOWN.stamp = None
    _KNOWN.checked_at = 0.0
    refresh(force=True)


def _mtime(path: Path | None) -> float:
    if path is None:
        return 0.0
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def refresh(*, force: bool = False) -> None:
    """Rilegge i valori esatti se le sorgenti sono cambiate. Non solleva mai.

    La chiamano le righe di log stesse (:func:`redact`): un'eventuale riga scritta
    mentre rilegge non deve rientrare qui (``busy``), e due thread non rileggono
    insieme.
    """
    known = _KNOWN
    if known.config_path is None and known.peers_dir is None:
        return
    now = time.monotonic()
    if not force and now - known.checked_at < REFRESH_EVERY_S:
        return
    if getattr(known.busy, "on", False):
        return
    if not known.lock.acquire(blocking=False):
        return
    known.busy.on = True
    try:
        known.checked_at = now
        stamp = (_mtime(known.config_path), _mtime(known.peers_dir))
        if not force and stamp == known.stamp:
            return
        found: set[str] = set()
        if known.config_path is not None:
            try:
                found |= secrets_in(json.loads(known.config_path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        if known.peers_dir is not None:
            found |= _peer_secrets(known.peers_dir)
        known.set(found)
        known.stamp = stamp
    except Exception:  # noqa: BLE001 — chi toglie i segreti non deve far cadere un log
        pass
    finally:
        known.busy.on = False
        known.lock.release()


def redact(text: str) -> str:
    """*text* senza i segreti che Jenny conosce né quelli che hanno una forma nota."""
    if not text:
        return text
    refresh()
    regex = _KNOWN.regex
    if regex is not None:
        text = regex.sub(MASK, text)
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text
