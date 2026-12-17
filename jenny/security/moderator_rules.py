"""Le regole «Sblocca sempre»: quel che l'utente ha deciso di non farsi più chiedere.

Sotto una scheda del moderatore (``security/moderator.py``) c'è il tasto «Sblocca
e rifai», che vale una volta; accanto, quando le azioni fermate lo permettono,
«Sblocca sempre», che salva una regola. Un'azione che cade dentro una regola
passa senza chiamare il moderatore, ovunque Jenny lavori per l'utente: la chat, un
promemoria, un aiutante (anche dal thread di ``python_exec``), un passo di piano.

**L'ampiezza la decide il codice**, da quel che è stato fermato e mai da quel che
manda un client (:func:`propose`; :func:`jenny.security.moderator.unlock` salva
esattamente le regole proposte con la scheda):

- ``web``: host (con la porta, se ce n'è una), un prefisso di percorso a segmenti
  interi e il verbo (``GET``/``POST``): una regola nata da una lettura non apre una
  scrittura. Un socket aperto a mano dal codice (``host:porta``) dà una regola su
  quel server intero, e l'etichetta lo dice.
- ``ssh``: il server e la prima parola del comando, solo per un comando semplice
  (niente ``;``, ``&&``, ``|``, sostituzioni, redirezioni) che non sia un
  involucro (``sudo``, ``sh``, ``env``…): ``ls`` non deve aprire ``ls; rm -rf ~``.
- ``app``: quell'app. ``app_send``: quella funzione (``slug.fn``).

Mai una regola per ``costly``, ``page``, ``settings``, ``update``, ``app_live``: un
tocco che costa, una pagina da compilare, le impostazioni, un aggiornamento e
un'app che esce da sola si guardano ogni volta.

Le regole sono righe di ``moderator_rules`` in ``state.sqlite`` (fuori dal
workspace: nessuno strumento del modello le legge o le scrive). :func:`match` è
chiamata per ogni azione, anche dal thread di ``python_exec``: legge una copia in
memoria, rifatta a ogni scrittura, sotto un lock; mai il database. Senza un
archivio legato (i test di uno strumento da solo) non c'è nessuna regola.

**Gli snapshot.** ``state.sqlite`` viaggia negli snapshot a pezzi
(``jenny/db/shards.py``), e la tabella con lui: un ripristino riporta le regole di
quel momento. I pezzi non sono file che il modello può scrivere: entrano nel
manifest dal motore (``SnapshotEngine._state_entries``), la cartella
``.jenny-state`` del workspace è esclusa da ogni foto (``ALWAYS_EXCLUDED_DIRS``),
e lo store degli snapshot, lo staging dei backup e il database stanno accanto al
workspace, dove i suoi strumenti non arrivano.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from loguru import logger

from jenny.db.schema import Schema
from jenny.security.actions import Action

SCHEMA = Schema(
    "moderator_rules",
    ("""
    CREATE TABLE moderator_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        target TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT '',
        verb TEXT NOT NULL DEFAULT '',
        label TEXT NOT NULL DEFAULT '',
        rule TEXT NOT NULL DEFAULT '',
        made_at INTEGER NOT NULL,
        made_in TEXT NOT NULL DEFAULT '',
        used_at INTEGER,
        uses INTEGER NOT NULL DEFAULT 0,
        UNIQUE (kind, target, scope, verb)
    );
    """,),
)

#: I tipi che possono avere una regola. Gli altri si guardano ogni volta.
ELIGIBLE_KINDS = frozenset({"web", "ssh", "app", "app_send"})

#: Le prime parole che non dicono cosa fa il comando: eseguono un altro comando
#: (o un programma qualunque), quindi una regola su di loro aprirebbe tutto.
_WRAPPERS = frozenset({
    "sudo", "su", "doas", "sh", "bash", "zsh", "dash", "ksh", "fish", "busybox",
    "env", "exec", "eval", "command", "builtin", "nohup", "timeout", "nice", "ionice",
    "time", "watch", "xargs", "stdbuf", "setsid", "chroot", "ssh", "script",
    "python", "python3", "perl", "ruby", "node", "php", "lua", "awk", "find",
})
#: Quel che fa di una riga più di un comando: concatenare, sostituire, redirigere.
_SHELL_META_RE = re.compile(r"[;&|`$<>(){}\\\n\r]")
_WORD_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z")
_SOCKET_RE = re.compile(r"\A\[?[A-Za-z0-9.:_-]+\]?:\d{1,5}\Z")


@dataclass(frozen=True)
class Rule:
    """Una regola: su cosa vale (*kind*, *target*, *scope*, *verb*) e come si mostra.

    *scope* per ``web`` è il prefisso di percorso (``/`` = tutto l'host); vuoto per
    un socket e per gli altri tipi. *verb* per ``web`` è ``GET``/``POST`` (vuoto per
    un socket), per ``ssh`` la prima parola del comando.
    """

    kind: str
    target: str
    scope: str = ""
    verb: str = ""
    label: str = ""
    rule: str = ""
    id: int = 0
    made_at: int = 0
    made_in: str = ""
    used_at: int | None = None
    uses: int = 0

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.kind, self.target, self.scope, self.verb)


# ── l'ampiezza, decisa dal codice ──────────────────────────────────────────


def command_verb(command: object) -> str:
    """La prima parola di un comando semplice, o vuoto se una regola non può valere.

    Vuoto per un comando che concatena, sostituisce o redirige, e per un involucro
    che esegue un altro comando (``sudo``, ``sh -c``, ``env``…).
    """
    if not isinstance(command, str):
        return ""
    command = command.strip()
    if not command or _SHELL_META_RE.search(command):
        return ""
    first = command.split()[0]
    if not _WORD_RE.match(first) or "=" in first or first.lower() in _WRAPPERS:
        return ""
    return first


def _segments(path: str) -> list[str] | None:
    """I segmenti di un percorso, o ``None`` se uno è ambiguo (``..``, ``%2f``)."""
    out = []
    for raw in path.split("/"):
        if not raw:
            continue
        seg = unquote(raw)
        if seg in (".", "..") or "/" in seg or "\\" in seg:
            return None
        out.append(seg)
    return out


def _web_place(url: str) -> tuple[str, list[str]] | None:
    """``(host[:porta], segmenti)`` di un indirizzo http(s), o ``None``."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower().rstrip(".").removeprefix("www.")
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    segments = _segments(parts.path)
    if segments is None:
        return None
    return (f"{host}:{port}" if port else host), segments


def _is_socket(action: Action) -> bool:
    """Un socket aperto a mano da ``python_exec``: il dettaglio è ``host:porta``."""
    return (action.kind == "web" and action.tool == "python_exec" and not action.verb
            and bool(_SOCKET_RE.match(action.detail or "")))


def _socket_target(action: Action) -> str:
    host, _, port = action.detail.strip().rpartition(":")
    return f"{host.strip('[]').lower().rstrip('.').removeprefix('www.')}:{port}"


def _label(kind: str, verb: str, say: Any) -> str:
    if kind == "web":
        if not verb:
            return say("moderator.rule.socket")
        return say("moderator.rule.web_read" if verb == "GET" else "moderator.rule.web_send")
    return say(f"moderator.rule.{kind}")


def _text(kind: str, target: str, scope: str, verb: str, shown: str = "") -> str:
    if kind == "web":
        if not verb:
            return target
        tail = scope.rstrip("/")
        return f"{verb} {target}{tail}/…"
    if kind == "ssh":
        return f"{target}: {verb} …"
    return f"{shown} ({target})" if shown and shown.lower() != target else target


def propose(stops: Sequence[Action]) -> list[Rule]:
    """Le regole che «Sblocca sempre» salverebbe per queste azioni fermate.

    Solo quelle dei tipi ammessi e con un'ampiezza che il codice sa dire; le altre
    restano fuori (la scheda allora offre solo lo sblocco di una volta).
    """
    from jenny.runtime.user_text import say

    web: dict[tuple[str, str], list[list[str]]] = {}
    slots: list[Rule | tuple[str, str]] = []
    keys: set[tuple[str, str, str, str]] = set()

    def keep(rule: Rule) -> None:
        if rule.key not in keys:
            keys.add(rule.key)
            slots.append(rule)

    for action in stops:
        if action.kind not in ELIGIBLE_KINDS:
            continue
        if action.kind == "web":
            if _is_socket(action):
                target = _socket_target(action)
                keep(Rule("web", target, "", "", _label("web", "", say),
                          _text("web", target, "", "")))
                continue
            verb = (action.verb or "").upper()
            place = _web_place(action.detail) if verb in ("GET", "POST") else None
            if place is None:
                continue
            group = (place[0], verb)
            if group not in web:
                web[group] = []
                slots.append(group)
            if place[1] not in web[group]:
                web[group].append(place[1])
            continue
        target = action.target.strip().lower()
        verb = action.verb.strip() if action.kind == "ssh" else ""
        if not target or (action.kind == "ssh" and not command_verb(verb)):
            continue
        keep(Rule(action.kind, target, "", verb, _label(action.kind, verb, say),
                  _text(action.kind, target, "", verb, action.label)))
    rules: list[Rule] = []
    for slot in slots:
        if isinstance(slot, Rule):
            rules.append(slot)
            continue
        netloc, verb = slot
        scope = "/" + "/".join(_common_prefix(web[slot]))
        rules.append(Rule("web", netloc, scope, verb, _label("web", verb, say),
                          _text("web", netloc, scope, verb)))
    return rules


def _common_prefix(paths: list[list[str]]) -> list[str]:
    """Con un indirizzo solo, il suo percorso senza l'ultimo segmento (almeno uno
    resta); con più indirizzi, i segmenti che hanno in comune."""
    if len(paths) == 1:
        segs = paths[0]
        return segs[:-1] if len(segs) > 1 else list(segs)
    common: list[str] = []
    for parts in zip(*paths, strict=False):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    return common


def covers(rule: Rule, action: Action) -> bool:
    """Se *rule* vale per *action*."""
    if action.kind != rule.kind or rule.kind not in ELIGIBLE_KINDS:
        return False
    if rule.kind == "web":
        if not rule.verb:
            return _is_socket(action) and _socket_target(action) == rule.target
        if (action.verb or "").upper() != rule.verb:
            return False
        place = _web_place(action.detail or "")
        if place is None or place[0] != rule.target:
            return False
        prefix = _segments(rule.scope) or []
        # A segmenti interi: ``/api/chats`` non copre ``/api/chatsend``.
        return place[1][:len(prefix)] == prefix
    if action.target.strip().lower() != rule.target:
        return False
    if rule.kind == "ssh":
        return bool(rule.verb) and command_verb(action.verb) == rule.verb
    return True


# ── l'archivio ─────────────────────────────────────────────────────────────


class RulesStore:
    """Le regole di un'installazione, con la copia in memoria che legge :meth:`match`."""

    def __init__(self, workspace: Path) -> None:
        self._workspace = Path(workspace)
        self._lock = threading.Lock()
        self._rules: tuple[Rule, ...] = ()
        self._reload()

    def _db(self) -> Any:
        from jenny import db

        return db.store_database(self._workspace, db.STATE, SCHEMA)

    def _reload(self) -> None:
        try:
            rows = self._db().read(
                "SELECT id, kind, target, scope, verb, label, rule, made_at, made_in, "
                "used_at, uses FROM moderator_rules ORDER BY id")
        except sqlite3.Error as exc:
            # Senza regole si chiede al moderatore: il lato sicuro.
            logger.warning("moderator: rules unreadable, none apply: {}", exc)
            rows = []
        rules = tuple(
            Rule(kind=r["kind"], target=r["target"], scope=r["scope"], verb=r["verb"],
                 label=r["label"], rule=r["rule"], id=int(r["id"]),
                 made_at=int(r["made_at"]), made_in=r["made_in"],
                 used_at=int(r["used_at"]) if r["used_at"] is not None else None,
                 uses=int(r["uses"]))
            for r in rows if r["kind"] in ELIGIBLE_KINDS
        )
        with self._lock:
            self._rules = rules

    def match(self, action: Action) -> Rule | None:
        with self._lock:
            rules = self._rules
        return next((r for r in rules if covers(r, action)), None)

    def list_rules(self) -> list[Rule]:
        with self._lock:
            return list(self._rules)

    def add(self, rules: Sequence[Rule], made_in: str) -> list[Rule]:
        """Salva *rules*; una regola uguale a una che c'è già non si raddoppia."""
        now = int(time.time() * 1000)
        keys = [r.key for r in rules if r.kind in ELIGIBLE_KINDS]
        with self._db().write() as conn:
            for r in rules:
                if r.kind not in ELIGIBLE_KINDS:
                    continue
                conn.execute(
                    "INSERT OR IGNORE INTO moderator_rules(kind, target, scope, verb, label, "
                    "rule, made_at, made_in) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (r.kind, r.target, r.scope, r.verb, r.label, r.rule, now, made_in or ""),
                )
        self._reload()
        with self._lock:
            return [r for r in self._rules if r.key in keys]

    def remove(self, rule_id: int) -> bool:
        with self._db().write() as conn:
            gone = conn.execute("DELETE FROM moderator_rules WHERE id = ?", (rule_id,)).rowcount
        self._reload()
        return bool(gone)

    def touch(self, rule_id: int) -> None:
        """Un uso in più: il conto e l'ora che le Impostazioni mostrano."""
        now = int(time.time() * 1000)
        try:
            with self._db().write() as conn:
                conn.execute("UPDATE moderator_rules SET uses = uses + 1, used_at = ? "
                             "WHERE id = ?", (now, rule_id))
        except sqlite3.Error as exc:
            logger.warning("moderator: rule {} use not recorded: {}", rule_id, exc)
            return
        with self._lock:
            self._rules = tuple(
                replace(r, uses=r.uses + 1, used_at=now) if r.id == rule_id else r
                for r in self._rules
            )


_STORE: RulesStore | None = None
_BIND_LOCK = threading.Lock()


def bind(workspace: Path) -> RulesStore | None:
    """Lega l'archivio dell'installazione (il composition root, al boot)."""
    global _STORE
    try:
        store = RulesStore(workspace)
    except Exception:  # noqa: BLE001 — senza regole si chiede al moderatore
        logger.opt(exception=True).error("moderator: rules store not available")
        store = None
    with _BIND_LOCK:
        _STORE = store
    return store


def unbind() -> None:
    global _STORE
    with _BIND_LOCK:
        _STORE = None


def match(action: Action) -> Rule | None:
    store = _STORE
    return store.match(action) if store is not None else None


def list_rules() -> list[Rule]:
    store = _STORE
    return store.list_rules() if store is not None else []


def add(rules: Sequence[Rule], made_in: str) -> list[Rule]:
    store = _STORE
    if store is None:
        logger.warning("moderator: no rules store, {} rule(s) not saved", len(rules))
        return []
    return store.add(rules, made_in)


def remove(rule_id: int) -> bool:
    store = _STORE
    return store.remove(rule_id) if store is not None else False


def touch(rule_id: int) -> None:
    store = _STORE
    if store is not None:
        store.touch(rule_id)


def origin_text(made_in: str, job_name: Callable[[str], str | None] | None = None) -> str:
    """Dove è nata una regola, in una frase del codice per le Impostazioni.

    Una regola salvata dalla scheda di un promemoria è nata in ``cron:<id>``: il nome
    lo dà *job_name* (lo scheduler), finché il job c'è; dopo, «Da un promemoria».
    """
    from jenny.runtime.user_text import say
    from jenny.session.keys import CRON_SESSION_PREFIX, project_name, session_kind

    if made_in.startswith(CRON_SESSION_PREFIX):
        job_id = made_in[len(CRON_SESSION_PREFIX):]
        try:
            name = job_name(job_id) if job_name is not None and job_id else None
        except Exception:  # noqa: BLE001 — una frase delle Impostazioni non rompe l'elenco
            name = None
        if name:
            return say("moderator.rule.origin.reminder", name=name)
        return say("moderator.rule.origin.reminder_gone")
    kind = session_kind(made_in) if made_in else ""
    if kind == "personal":
        return say("moderator.rule.origin.chat")
    if kind == "project":
        return say("moderator.rule.origin.notebook", name=project_name(made_in))
    return say("moderator.rule.origin.other")


def label_of(rule: Rule) -> str:
    """L'etichetta del tipo nella lingua di adesso (quella salvata è del giorno in cui
    è nata)."""
    from jenny.runtime.user_text import say

    return _label(rule.kind, rule.verb, say)
