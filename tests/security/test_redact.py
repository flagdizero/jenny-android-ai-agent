"""La ripulitura dei log: valori esatti e forme note, senza toccare il resto."""

from __future__ import annotations

import pytest

from jenny.security import redact
from jenny.security.redact import MASK, is_secret_key, secrets_in


@pytest.fixture(autouse=True)
def _clean():
    redact.set_known_secrets(())
    yield
    redact.set_known_secrets(())


@pytest.mark.parametrize(
    "text, gone",
    [
        ("key sk-ant-api03-abcdefghijklmnopqrstuv used", "abcdefghijklmnopqrstuv"),
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload", "eyJhbGciOiJIUzI1NiJ9"),
        ("GET /ws?token=abc123def456&x=1", "abc123def456"),
        ("http://127.0.0.1:18790/#bs=s3cr3t-house-token", "s3cr3t-house-token"),
        ("https://api.telegram.org/bot123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw/getMe",
         "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw"),
        ('{"apiKey": "plain-config-key-value"}', "plain-config-key-value"),
        ("password=hunter2hunter2", "hunter2hunter2"),
        ("https://maps.googleapis.com/x?key=AIzaSyA1234567890abcdefghijklmnopqrstuv",
         "AIzaSyA1234567890"),
        ("token ghp_abcdefghijklmnopqrstuvwxyz0123456789", "ghp_abcdefghij"),
    ],
)
def test_known_forms_are_removed(text, gone):
    out = redact.redact(text)
    assert gone not in out
    assert MASK in out


@pytest.mark.parametrize(
    "text",
    [
        "max_tokens=4096 context_window_tokens: 131072",
        "prompt_tokens=1234 completion_tokens=99",
        "cron job 'piante' next run 2026-12-04 10:00:00",
        "web_fetch https://example.org/page?id=42 ok",
        "keyboard shown, token count 1200",
    ],
)
def test_ordinary_lines_stay_as_they_are(text):
    assert redact.redact(text) == text


def test_exact_values_go_longest_first():
    redact.set_known_secrets({"abcdefgh", "abcdefgh-longer-one"})
    assert redact.redact("x abcdefgh-longer-one y abcdefgh z") == f"x {MASK} y {MASK} z"


def test_short_values_are_never_masked():
    redact.set_known_secrets({"short", ""})
    assert redact.redact("a short word") == "a short word"


@pytest.mark.parametrize(
    "key, secret",
    [
        ("apiKey", True), ("api_key", True), ("token", True), ("tokenIssueSecret", True),
        ("password", True), ("botToken", True), ("passphrase", True),
        ("maxTokens", False), ("max_tokens", False), ("contextWindowTokens", False),
        ("model", False), ("keyboard", False), ("keyPath", False),
    ],
)
def test_secret_keys(key, secret):
    assert is_secret_key(key) is secret


def test_secrets_in_walks_nested_config():
    data = {
        "providers": {"a": {"apiKey": "value-of-a-key"}, "b": {"apiKey": ""}},
        "tools": {"ssh": {"hosts": [{"alias": "srv", "password": "ssh-password-1"}]}},
        "agents": {"defaults": {"model": "not-a-secret-at-all"}},
    }
    assert secrets_in(data) == {"value-of-a-key", "ssh-password-1"}
