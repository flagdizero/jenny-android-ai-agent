"""I log su disco: rotazione, tetti, ripulitura, DEBUG a tempo, eccezioni.

Ogni test installa e toglie i propri sink: loguru è stato di processo.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from loguru import logger

from jenny.diagnostics import logfiles
from jenny.diagnostics.logfiles import RotatingFile
from jenny.security import redact


@pytest.fixture(autouse=True)
def _clean():
    logfiles.uninstall()
    redact.set_known_secrets(())
    yield
    logfiles.uninstall()
    redact.set_known_secrets(())
    redact.watch_sources(None, None)


# ---------------------------------------------------------------------------
# Il rotatore
# ---------------------------------------------------------------------------


def test_rotation_keeps_at_most_keep_files_and_the_size_cap(tmp_path):
    rf = RotatingFile(tmp_path / "jenny.log", max_bytes=1000, keep=3)  # il numero è del test
    for i in range(400):
        rf.write(f"line {i:04d} " + "x" * 40)
    rf.close()
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["jenny.log", "jenny.log.1", "jenny.log.2", "jenny.log.3"]
    for path in tmp_path.iterdir():
        assert path.stat().st_size <= 1000
    # Il più recente è nel file aperto, i più vecchi sono andati via.
    assert "line 0399" in (tmp_path / "jenny.log").read_text()
    lines = logfiles.read_source(tmp_path, "jenny")
    assert lines[-1].startswith("line 0399")
    assert [int(line.split()[1]) for line in lines] == sorted(int(line.split()[1]) for line in lines)


def test_total_size_stays_within_the_budget(tmp_path):
    """jenny + verbose + logcat salvati ≈ 10 MB: i numeri del piano, per esteso."""
    from jenny.runtime import exits

    jenny = logfiles.MAIN_MAX_BYTES * (1 + logfiles.MAIN_KEEP)
    verbose = logfiles.VERBOSE_MAX_BYTES * (1 + logfiles.VERBOSE_KEEP)
    logcat = exits.LOGCAT_MAX_BYTES * exits.LOGCAT_KEEP
    assert jenny + verbose + logcat <= 10 * logfiles.MB


def test_errors_file_closes_after_a_week_and_old_ones_go(tmp_path):
    now = [1_000_000.0]
    rf = RotatingFile(
        tmp_path / "errors.log", max_bytes=10**6, keep=5,
        rotate_after_s=7 * 86400, max_age_s=30 * 86400, clock=lambda: now[0],
    )
    rf.write("first")
    now[0] += 8 * 86400
    rf.write("second")
    rf.close()
    assert (tmp_path / "errors.log.1").read_text().strip() == "first"
    assert (tmp_path / "errors.log").read_text().strip() == "second"
    # Un file chiuso più vecchio di 30 giorni sparisce alla prossima apertura.
    old = tmp_path / "errors.log.1"
    os.utime(old, (now[0] - 31 * 86400, now[0] - 31 * 86400))
    rf = RotatingFile(
        tmp_path / "errors.log", max_bytes=10**6, keep=5,
        max_age_s=30 * 86400, clock=lambda: now[0],
    )
    rf.write("third")
    rf.close()
    assert not old.exists()


def test_a_disk_error_drops_the_line_and_does_not_raise(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    rf = RotatingFile(blocker / "jenny.log", max_bytes=1000, keep=1)
    rf.write("lost")
    rf.write("lost too")
    assert rf.dropped == 2


# ---------------------------------------------------------------------------
# I sink installati
# ---------------------------------------------------------------------------


def _flush() -> None:
    logger.complete()


def test_levels_go_to_the_right_files(tmp_path):
    assert logfiles.install(tmp_path)
    logger.debug("debug-line-token")
    logger.info("info-line-token")
    logger.warning("warning-line-token")
    _flush()
    jenny = (tmp_path / "jenny.log").read_text()
    errors = (tmp_path / "errors.log").read_text()
    assert "info-line-token" in jenny and "warning-line-token" in jenny
    assert "debug-line-token" not in jenny
    assert "warning-line-token" in errors and "info-line-token" not in errors
    assert not (tmp_path / "verbose.log").exists()


def test_install_is_idempotent(tmp_path):
    logfiles.install(tmp_path)
    ids = list(logfiles._STATE.sink_ids)
    logfiles.install(tmp_path)
    assert logfiles._STATE.sink_ids == ids


def test_verbose_writes_debug_only_inside_its_window(tmp_path):
    logfiles.install(tmp_path)
    logfiles.set_verbose(tmp_path, True)
    logger.debug("inside-window-token")
    logfiles.set_verbose(tmp_path, False)
    logger.debug("outside-window-token")
    text = (tmp_path / "verbose.log").read_text()
    assert "inside-window-token" in text
    assert "outside-window-token" not in text


def test_verbose_survives_a_restart_and_expires(tmp_path):
    logfiles.set_verbose(tmp_path, True, now=time.time())
    logfiles.install(tmp_path)
    assert logfiles._STATE.verbose_until > time.time()
    logfiles.uninstall()
    logfiles.set_verbose(tmp_path, True, now=time.time() - 3 * 3600)
    logfiles.install(tmp_path)
    logger.debug("expired-window-token")
    assert not (tmp_path / "verbose.log").exists()


def test_files_are_redacted(tmp_path):
    redact.set_known_secrets({"zz-provider-key-4815162342"})
    logfiles.install(tmp_path)
    logger.warning("key zz-provider-key-4815162342 refused, Bearer abcdefghijkl")
    _flush()
    for name in ("jenny.log", "errors.log"):
        text = (tmp_path / name).read_text()
        assert "4815162342" not in text
        assert "abcdefghijkl" not in text
        assert "REDACTED" in text


def test_a_secret_inside_an_exception_is_redacted(tmp_path):
    redact.set_known_secrets({"zz-secret-in-exception-99"})
    logfiles.install(tmp_path)
    try:
        raise RuntimeError("auth failed for zz-secret-in-exception-99")
    except RuntimeError:
        logger.exception("request failed")
    text = (tmp_path / "errors.log").read_text()
    assert "RuntimeError" in text
    assert "zz-secret-in-exception-99" not in text


def test_known_secrets_are_read_from_config_and_peers(tmp_path):
    config = tmp_path / "workspace" / "config.json"
    config.parent.mkdir()
    config.write_text(
        '{"providers": {"x": {"apiKey": "zz-config-key-123456"}},'
        ' "channels": {"websocket": {"tokenIssueSecret": "zz-issue-secret-7890"}},'
        ' "agents": {"defaults": {"maxTokens": 4096, "model": "some-model-name"}}}'
    )
    peers = tmp_path / "peers"
    peers.mkdir()
    (peers / ("a" * 32 + ".key")).write_bytes(bytes(range(32)))
    redact.watch_sources(config, peers)
    text = redact.redact(
        "zz-config-key-123456 zz-issue-secret-7890 some-model-name " + bytes(range(32)).hex()
    )
    assert "zz-config-key-123456" not in text
    assert "zz-issue-secret-7890" not in text
    assert bytes(range(32)).hex() not in text
    assert "some-model-name" in text


# ---------------------------------------------------------------------------
# Quel che prima andava solo su stderr
# ---------------------------------------------------------------------------


def test_stdlib_warnings_reach_the_files(tmp_path):
    logfiles.install(tmp_path)
    logging.getLogger("asyncio").error("Task exception was never retrieved token-xyz")
    logging.getLogger("httpx").info("chatty info token-quiet")
    text = (tmp_path / "jenny.log").read_text()
    assert "token-xyz" in text and "| asyncio:" in text
    assert "token-quiet" not in text


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_uncaught_thread_exception_is_logged(tmp_path):
    logfiles.install(tmp_path)

    def boom() -> None:
        raise ValueError("thread-boom-token")

    thread = threading.Thread(target=boom, name="worker-x")
    thread.start()
    thread.join()
    text = (tmp_path / "errors.log").read_text()
    assert "Uncaught exception in thread worker-x" in text
    assert "thread-boom-token" in text


def test_uncaught_exception_is_logged(tmp_path):
    logfiles.install(tmp_path)
    try:
        raise KeyError("sys-boom-token")
    except KeyError:
        sys.excepthook(*sys.exc_info())
    text = (tmp_path / "errors.log").read_text()
    assert "CRITICAL" in text and "sys-boom-token" in text


def test_uninstall_puts_the_hooks_back(tmp_path):
    before_sys, before_thread = sys.excepthook, threading.excepthook
    root_handlers = list(logging.getLogger().handlers)
    logfiles.install(tmp_path)
    logfiles.uninstall()
    assert sys.excepthook is before_sys
    assert threading.excepthook is before_thread
    assert logging.getLogger().handlers == root_handlers


def test_install_survives_a_dir_it_cannot_create(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert logfiles.install(Path(blocker) / "logs") is False


def test_a_line_is_one_line_and_a_traceback_appears_once(tmp_path):
    """Loguru aggiunge da sé ``\\n{exception}``: niente righe vuote, niente tracce doppie."""
    from loguru import logger

    logfiles.install(tmp_path)
    try:
        logger.info("first")
        try:
            raise ZeroDivisionError("zero")
        except ZeroDivisionError:
            logger.exception("boom")
        logger.info("last")
    finally:
        logfiles.uninstall()
    text = (tmp_path / "jenny.log").read_text()
    assert "\n\n" not in text
    assert text.count("ZeroDivisionError: zero") == 1
    assert text.splitlines()[-1].endswith(" - last")
