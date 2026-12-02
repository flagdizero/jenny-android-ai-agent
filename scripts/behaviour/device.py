"""L'app installata sull'emulatore, vista dal Mac: file, turni, impostazioni.

Tutto passa da ``adb`` (``run-as``, quindi solo una build debug) e dal gateway
dell'app su ``127.0.0.1:18790`` attraverso ``adb forward``. La chiave del
provider resta sul dispositivo: da ``config.json`` si legge il segreto della
WebUI, lo stesso che la WebUI usa per parlare al gateway, e si scrive una chiave
sola, ``agents.defaults.dream.enabled`` (:meth:`Device.set_dream`), ad app ferma
e dentro la fotografia che la rimette com'era.
"""

from __future__ import annotations

import asyncio
import io
import json
import sqlite3
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PACKAGE = "com.flagdizero.jenny"
WORKSPACE = "files/workspace"
GATEWAY = "http://127.0.0.1:18790"
PERSONAL_CHAT = "default"
# L'unico emulatore su cui si prova (AGENTS.md). Il seriale non lo dice:
# ``emulator-5554`` è il primo emulatore partito, anche di un altro progetto.
AVD = "jenny_s22"

#: Quel che uno scenario puo' cambiare, fotografato a inizio suite e rimesso a
#: fine suite. Le sessioni si rimettono a app ferma: il gateway le tiene in
#: memoria e un file riscritto sotto i suoi piedi verrebbe sovrascritto.
SNAPSHOT_PATHS = ("memory", "USER.md", "SOUL.md", "AGENTS.md", "skills",
                  "wikis", ".jenny/staged", "config.json")
SNAPSHOT_FILE = "files/behaviour_snapshot.tar"
#: Lo stato in SQLite (i job del cron, ``jenny/cron/store.py``): accanto al
#: workspace, fotografato e rimesso col resto, sempre ad app ferma.
STATE_DB = "files/db/state.sqlite"
STATE_SNAPSHOT_FILE = "files/behaviour_state.sqlite"


class DeviceError(RuntimeError):
    pass


@dataclass
class TurnResult:
    """Un turno visto dal canale: il testo che l'utente avrebbe letto, e i tempi."""

    reply: str
    frames: list[dict[str, Any]] = field(default_factory=list)
    seconds: float = 0.0
    timed_out: bool = False
    # Le frasi scritte prima di uno strumento («un attimo che guardo»): la casa le mostra
    # solo finché arriva il seguito, e non restano nella risposta (``home-chat.js``,
    # ``_markPassing``). Il banco le tiene a parte, invece di incollarle alla risposta.
    passing: list[str] = field(default_factory=list)


class Device:
    def __init__(self, serial: str = "emulator-5554") -> None:
        self.serial = serial
        self._secret: str | None = None
        self._avd_checked = False

    # -- adb ------------------------------------------------------------------

    def check_avd(self) -> None:
        """Rifiuta un seriale che non sia l'AVD :data:`AVD`, prima di ogni comando.

        Lo stesso controllo di ``scripts/jenny_state.py::_check_device``: lo script
        scrive nell'app (impostazioni, semi, foto dello stato), e su un emulatore
        di un altro progetto scriverebbe lì. Si fa una volta per istanza.
        """
        if self._avd_checked:
            return
        proc = subprocess.run(["adb", "-s", self.serial, "emu", "avd", "name"],
                              capture_output=True, check=False)
        lines = proc.stdout.decode("utf-8", errors="replace").splitlines()
        name = lines[0].strip() if lines else ""
        if proc.returncode != 0 or name != AVD:
            detail = name or proc.stderr.decode(errors="replace").strip() or "nessuna risposta"
            raise DeviceError(
                f"{self.serial} non è l'emulatore {AVD} ({detail}): le prove girano solo lì. "
                f"Avvialo e passa il suo seriale con --serial."
            )
        self._avd_checked = True

    def adb(self, *args: str, input_bytes: bytes | None = None, check: bool = True) -> str:
        self.check_avd()
        proc = subprocess.run(["adb", "-s", self.serial, *args], input=input_bytes,
                              capture_output=True, check=False)
        if check and proc.returncode != 0:
            raise DeviceError(f"adb {' '.join(args)}: {proc.stderr.decode(errors='replace')}")
        return proc.stdout.decode("utf-8", errors="replace")

    def sh(self, command: str, *, input_bytes: bytes | None = None, check: bool = True) -> str:
        """Un comando come l'utente dell'app, con la cartella ``files/`` come base."""
        quoted = command.replace("'", "'\\''")
        return self.adb("shell", f"run-as {PACKAGE} sh -c '{quoted}'",
                        input_bytes=input_bytes, check=check)

    def read(self, rel: str) -> str | None:
        """Un file del workspace, o ``None`` se non c'e'."""
        path = f"{WORKSPACE}/{rel}"
        out = self.sh(f"if [ -f {path} ]; then cat {path}; else printf __MISSING__; fi",
                      check=False)
        return None if out == "__MISSING__" else out

    def write(self, rel: str, text: str) -> None:
        directory = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if directory:
            self.sh(f"mkdir -p {WORKSPACE}/{directory}")
        self.sh(f"cat > {WORKSPACE}/{rel}", input_bytes=text.encode("utf-8"))

    def remove(self, rel: str) -> None:
        self.sh(f"rm -rf {WORKSPACE}/{rel}", check=False)

    def write_many(self, files: dict[str, str]) -> None:
        """Molti file in un colpo solo: un tar sullo stdin di ``run-as``.

        Un ``write`` per file costa un ``adb shell``; i ~450 file d'archivio di
        uno scenario di recupero, uno alla volta, erano minuti per giro.
        """
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for rel, text in files.items():
                data = text.encode("utf-8")
                info = tarfile.TarInfo(rel)
                info.size = len(data)
                info.mode = 0o600
                info.mtime = int(time.time())
                tar.addfile(info, io.BytesIO(data))
        self.sh(f"cd {WORKSPACE} && tar -xf -", input_bytes=buf.getvalue())

    def remove_many(self, rels: list[str], *, chunk: int = 100) -> None:
        for i in range(0, len(rels), chunk):
            paths = " ".join(f"{WORKSPACE}/{rel}" for rel in rels[i:i + chunk])
            self.sh(f"rm -rf {paths}", check=False)

    def listdir(self, rel: str) -> list[str]:
        out = self.sh(f"ls -1 {WORKSPACE}/{rel} 2>/dev/null", check=False)
        return [line for line in out.splitlines() if line]

    # -- app ------------------------------------------------------------------

    def forward(self) -> None:
        self.adb("forward", "tcp:18790", "tcp:18790")

    def unforward(self) -> None:
        self.adb("forward", "--remove", "tcp:18790", check=False)

    def restart_app(self, *, wait: float = 90.0) -> None:
        self.adb("shell", "am", "force-stop", PACKAGE)
        self.adb("shell", "monkey", "-p", PACKAGE, "-c", "android.intent.category.LAUNCHER",
                 "1", check=False)
        self.forward()
        self._secret = None
        self.wait_ready(wait)

    def wait_ready(self, timeout: float = 90.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self.http_get("/webui/bootstrap")
                return
            except (urllib.error.URLError, OSError, DeviceError, json.JSONDecodeError):
                time.sleep(2)
        raise DeviceError("the gateway did not come up")

    def secret(self) -> str:
        if self._secret is None:
            cfg = json.loads(self.read("config.json") or "{}")
            found = _find_key(cfg, ("tokenIssueSecret", "token_issue_secret"))
            if not found:
                raise DeviceError("no WebUI secret in config.json")
            self._secret = found
        return self._secret

    # -- snapshot -------------------------------------------------------------

    def snapshot(self) -> None:
        """Fotografa workspace e stato. Va fatta ad app ferma: lo stato è un
        database aperto, e una copia a metà scrittura non si riaprirebbe."""
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "state.sqlite"
            self.pull_state(local)
            self.sh(f"cat > {STATE_SNAPSHOT_FILE}", input_bytes=local.read_bytes())
        present = [p for p in SNAPSHOT_PATHS
                   if self.sh(f"test -e {WORKSPACE}/{p} && echo y", check=False).strip() == "y"]
        self.sh(f"cd {WORKSPACE} && tar cf ../../{SNAPSHOT_FILE} {' '.join(present)}")
        listing = self.sh(f"tar tf {SNAPSHOT_FILE} | head -1", check=False)
        if not listing.strip():
            raise DeviceError("the snapshot is empty")

    def set_dream(self, enabled: bool) -> None:
        """Accende o spegne Dream alla chiusura. Ad app ferma, dopo la fotografia.

        Dal 27/11/2026 Dream passa da solo quando una conversazione tace, e a
        ogni ``/new`` su quel che non ha ancora letto: durante il banco
        scriverebbe pagine e note fra un giro e l'altro, e ogni ``/new`` dei
        giri costerebbe un passaggio. Il banco lo spegne; gli scenari su Dream
        usano ``/dream``, che funziona anche a Dream spento. La fotografia
        contiene ``config.json``, quindi ``restore`` lo rimette com'era.
        """
        raw = self.read("config.json")
        if raw is None:
            raise DeviceError("no config.json")
        cfg = json.loads(raw)
        dream = cfg.setdefault("agents", {}).setdefault("defaults", {}).setdefault("dream", {})
        dream["enabled"] = bool(enabled)
        self.write("config.json", json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")

    def has_snapshot(self) -> bool:
        return self.sh(f"test -s {SNAPSHOT_FILE} && echo y", check=False).strip() == "y"

    def restore(self) -> None:
        """Rimette la fotografia ad app ferma, poi la riavvia."""
        if not self.has_snapshot():
            raise DeviceError("no snapshot to restore")
        self.adb("shell", "am", "force-stop", PACKAGE)
        paths = " ".join(SNAPSHOT_PATHS)
        self.sh(f"cd {WORKSPACE} && rm -rf {paths} && tar xf ../../{SNAPSHOT_FILE}")
        self.sh(f"rm -f {STATE_DB}-wal {STATE_DB}-shm && cp {STATE_SNAPSHOT_FILE} {STATE_DB}")
        self.sh(f"rm -f {SNAPSHOT_FILE} {STATE_SNAPSHOT_FILE}")
        self.restart_app()

    # -- job di sistema --------------------------------------------------------

    def pull_state(self, dest: Path) -> None:
        """Una copia di ``state.sqlite`` in *dest*, col suo ``-wal`` dentro."""
        self.check_avd()
        for suffix in ("", "-wal"):
            command = f"cat {STATE_DB}{suffix} 2>/dev/null"
            proc = subprocess.run(
                ["adb", "-s", self.serial, "exec-out", f"run-as {PACKAGE} sh -c '{command}'"],
                capture_output=True, check=False)
            target = Path(f"{dest}{suffix}")
            target.unlink(missing_ok=True)
            if proc.stdout or not suffix:
                target.write_bytes(proc.stdout)
        conn = sqlite3.connect(dest)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("PRAGMA journal_mode=DELETE")
        finally:
            conn.close()

    def push_state(self, source: Path) -> None:
        """Rimette *source* al posto di ``state.sqlite``. Solo ad app ferma."""
        self.sh(f"rm -f {STATE_DB}-wal {STATE_DB}-shm && cat > {STATE_DB}",
                input_bytes=source.read_bytes())

    def cron_rows(self) -> list[dict[str, Any]]:
        """I job come li ha salvati lo scheduler."""
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "state.sqlite"
            self.pull_state(local)
            conn = sqlite3.connect(local)
            try:
                rows = conn.execute("SELECT data FROM cron_jobs ORDER BY pos").fetchall()
            except sqlite3.OperationalError:
                rows = []
            finally:
                conn.close()
        return [json.loads(r[0]) for r in rows]

    def _state_query(self, fn):
        """*fn(conn)* su una copia di ``state.sqlite``, presa ad app accesa (sola lettura)."""
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "state.sqlite"
            self.pull_state(local)
            conn = sqlite3.connect(local)
            conn.row_factory = sqlite3.Row
            try:
                return fn(conn)
            except sqlite3.OperationalError:
                return None
            finally:
                conn.close()

    def read_session(self, key: str) -> str:
        """La sessione *key* nella forma JSONL di prima (metadati, poi un messaggio
        per riga), o ``""``: gli scenari la leggono così."""
        def query(conn):  # type: ignore[no-untyped-def]
            head = conn.execute("SELECT * FROM sessions WHERE key = ?", (key,)).fetchone()
            if head is None:
                return ""
            meta = {"_type": "metadata", "key": key, "created_at": head["created_at"],
                    "updated_at": head["updated_at"], "metadata": json.loads(head["metadata"]),
                    "last_consolidated": head["last_consolidated"]}
            rows = conn.execute("SELECT data FROM session_messages WHERE key = ? ORDER BY seq",
                                (key,)).fetchall()
            return "\n".join([json.dumps(meta, ensure_ascii=False), *[r[0] for r in rows]]) + "\n"

        return self._state_query(query) or ""

    def session_stamp(self, key: str) -> tuple:
        """``(versione, messaggi)`` della sessione: cambia a ogni salvataggio."""
        rows = self._state_query(lambda conn: conn.execute(
            "SELECT version, count FROM sessions WHERE key = ?", (key,)).fetchall())
        return tuple(rows[0]) if rows else ()

    def session_keys(self, prefix: str = "") -> list[str]:
        rows = self._state_query(lambda conn: conn.execute(
            "SELECT key FROM sessions WHERE substr(key, 1, ?) = ?", (len(prefix), prefix)
        ).fetchall())
        return [r[0] for r in rows or []]

    def write_session(self, key: str, text: str) -> None:
        """Mette la sessione *key* (in forma JSONL) nel database, ad app ferma, e la riapre."""
        lines = [json.loads(line) for line in text.splitlines() if line.strip()]
        meta = next((r for r in lines if r.get("_type") == "metadata"), {})
        messages = [r for r in lines if r.get("_type") != "metadata"]
        self.adb("shell", "am", "force-stop", PACKAGE)
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "state.sqlite"
            self.pull_state(local)
            conn = sqlite3.connect(local)
            try:
                conn.execute("DELETE FROM session_messages WHERE key = ?", (key,))
                conn.execute(
                    "INSERT INTO sessions(key, created_at, updated_at, metadata, last_consolidated,"
                    " version, count, bytes) VALUES (?, ?, ?, ?, ?, 1, ?, 0) ON CONFLICT(key) DO "
                    "UPDATE SET created_at = excluded.created_at, updated_at = excluded.updated_at,"
                    " metadata = excluded.metadata, last_consolidated = excluded.last_consolidated,"
                    " version = sessions.version + 1, count = excluded.count",
                    (key, meta.get("created_at"), meta.get("updated_at"),
                     json.dumps(meta.get("metadata") or {}, ensure_ascii=False),
                     int(meta.get("last_consolidated") or 0), len(messages)))
                conn.executemany(
                    "INSERT INTO session_messages(key, seq, data) VALUES (?, ?, ?)",
                    [(key, i, json.dumps(m, ensure_ascii=False)) for i, m in enumerate(messages)])
                conn.commit()
            finally:
                conn.close()
            self.push_state(local)
        self.restart_app()

    def shift_system_jobs(self, *, delay_ms: int | None = None,
                          only: tuple[str, ...] = ()) -> dict[str, int]:
        """Sposta la prossima esecuzione dei job di sistema (``payload.kind == system_event``).

        Non c'e' un «metti in pausa» per loro (la route risponde 409 ``protected``),
        quindi si usa la leva dello store: ``state.nextRunAtMs``. Con *delay_ms*
        ``None`` si porta al passato (esecuzione al prossimo risveglio del
        servizio, fino a 5 minuti). Va fatto ad app ferma: il servizio tiene lo
        store in memoria e lo riscrive. Ritorna l'ultimo ``lastRunAtMs`` di
        ciascuno, per riconoscere il giro dopo.
        """
        now = int(time.time() * 1000)
        last: dict[str, int] = {}
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "state.sqlite"
            self.pull_state(local)
            conn = sqlite3.connect(local)
            try:
                for job_id, data in conn.execute("SELECT id, data FROM cron_jobs").fetchall():
                    job = json.loads(data)
                    if (job.get("payload") or {}).get("kind") != "system_event":
                        continue
                    if only and job_id not in only:
                        continue
                    state = job.setdefault("state", {})
                    last[str(job_id)] = int(state.get("lastRunAtMs") or 0)
                    state["nextRunAtMs"] = now - 1000 if delay_ms is None else now + delay_ms
                    conn.execute("UPDATE cron_jobs SET data = ? WHERE id = ?",
                                 (json.dumps(job, ensure_ascii=False, sort_keys=True), job_id))
                conn.commit()
            finally:
                conn.close()
            self.push_state(local)
        return last

    # -- gateway --------------------------------------------------------------

    def http_get(self, path: str, *, method: str = "GET") -> Any:
        req = urllib.request.Request(GATEWAY + path, method=method,
                                     headers={"Authorization": f"Bearer {self.secret()}"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
        return json.loads(body) if body else {}

    def set_model(self, model: str) -> None:
        out = self.http_get(f"/api/settings/update?model={model}")
        if out.get("model") != model and out.get("agent", {}).get("model") != model:
            raise DeviceError(f"model not set: {str(out)[:200]}")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.http_get("/webui/bootstrap").get("model_name") == model:
                return
            time.sleep(1)
        raise DeviceError(f"the agent did not switch to {model}")

    def remove_cron_job(self, job_id: str) -> None:
        # Le azioni del gateway sono GET su un path d'azione, come le chiama la WebUI.
        self.http_get(f"/api/webui/cron/{job_id}/remove")

    def cancel_subagents(self) -> None:
        try:
            snap = self.http_get("/api/subagents")
        except (OSError, DeviceError, json.JSONDecodeError):
            return
        for item in _running_subagents(snap):
            try:
                self.http_get(f"/api/subagents/{item}/cancel")
            except (OSError, json.JSONDecodeError):
                continue

    def turn(self, content: str, *, chat_id: str = PERSONAL_CHAT,
             timeout: float = 420.0) -> TurnResult:
        return asyncio.run(self._turn(content, chat_id, timeout))

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return asyncio.run(self._rpc(method, params or {}))

    def _url(self) -> str:
        return f"ws://127.0.0.1:18790/?client_id=bh-{uuid.uuid4().hex[:6]}&token={self.secret()}"

    async def _turn(self, content: str, chat_id: str, timeout: float) -> TurnResult:
        import websockets

        start = time.monotonic()
        frames: list[dict[str, Any]] = []
        reading = _Reading()
        async with websockets.connect(self._url(), max_size=None) as ws:
            await ws.send(json.dumps({"type": "message", "content": content,
                                      "chat_id": chat_id, "webui": True}))
            deadline = start + timeout
            while time.monotonic() < deadline:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=deadline - time.monotonic())
                except asyncio.TimeoutError:
                    break
                frame = json.loads(raw)
                event = frame.get("event")
                if event in ("delta", "reasoning_delta"):
                    if event == "delta":
                        reading.delta(str(frame.get("text") or frame.get("delta") or ""))
                    continue
                frames.append(frame)
                reading.frame(frame)
                if event == "turn_end":
                    return reading.result(frames, time.monotonic() - start)
        return reading.result(frames, time.monotonic() - start, timed_out=True)

    async def _rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        import websockets

        async with websockets.connect(self._url(), max_size=None) as ws:
            rid = uuid.uuid4().hex[:8]
            await ws.send(json.dumps({"type": "rpc", "id": rid, "method": method,
                                      "params": params}))
            while True:
                frame = json.loads(await asyncio.wait_for(ws.recv(), 120))
                if frame.get("event") == "rpc_result" and frame.get("id") == rid:
                    if frame.get("error"):
                        raise DeviceError(f"{method}: {frame['error']}")
                    return frame.get("result") or {}


class _Reading:
    """Il testo di un turno come lo lascia la casa: i segmenti seguiti da uno strumento
    sono di passaggio, il resto è la risposta."""

    def __init__(self) -> None:
        self.segments: list[list[Any]] = []  # [testo, di passaggio]
        self.open: list[str] = []

    def delta(self, text: str) -> None:
        self.open.append(text)

    def _close(self, full: str | None = None) -> None:
        text = full if full else "".join(self.open)
        self.open = []
        if text.strip():
            self.segments.append([text.strip(), False])

    def frame(self, frame: dict[str, Any]) -> None:
        event = frame.get("event")
        if event == "stream_end":
            self._close(frame.get("text"))
        elif event == "message":
            step = frame.get("kind") in ("progress", "tool_hint")
            if step and (frame.get("tool_events") or frame.get("text")):
                self._close()
                if self.segments:
                    self.segments[-1][1] = True
            if frame.get("kind") == "tool_hint":
                return
            if frame.get("text"):
                self._close()
                self.segments.append([str(frame["text"]).strip(), step])

    def result(self, frames: list[dict[str, Any]], seconds: float, *,
               timed_out: bool = False) -> TurnResult:
        self._close()
        reply = "\n\n".join(t for t, passing in self.segments if not passing)
        passing = [t for t, p in self.segments if p]
        return TurnResult(reply, frames, seconds, timed_out, passing)


def _find_key(obj: Any, names: tuple[str, ...]) -> str | None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in names and isinstance(value, str):
                return value
            found = _find_key(value, names)
            if found:
                return found
    return None


def _running_subagents(snapshot: Any) -> list[str]:
    items = snapshot.get("running") if isinstance(snapshot, dict) else None
    if items is None and isinstance(snapshot, dict):
        items = snapshot.get("subagents") or snapshot.get("items") or []
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        state = item.get("state") or item.get("status")
        if state not in ("completed", "done", "failed", "cancelled", "error"):
            ident = item.get("task_id") or item.get("id")
            if ident:
                out.append(str(ident))
    return out
