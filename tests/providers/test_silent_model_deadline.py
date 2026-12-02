"""Un modello muto non tiene fermo un turno: la scadenza del silenzio, tentativi compresi.

Il 02/12/2026, su un provider instabile, un turno è rimasto senza risposta più di 30 minuti:
ogni tentativo aspettava gli header (la read di httpx) e poi il primo token, e i tentativi
erano quattro. Intanto i messaggi dell'utente restavano in coda dietro di lui.
"""

from __future__ import annotations

import asyncio

import pytest

from jenny.config import runtime_env
from jenny.providers.base import LLMProvider, LLMResponse, stream_timeout_response


class _Provider(LLMProvider):
    """Ogni tentativo fa quello che dice il copione: tacere, parlare tardi, sbagliare."""

    def __init__(self, script) -> None:
        super().__init__()
        self._script = list(script)
        self.calls = 0
        self.cancelled = 0

    async def chat(self, *args, **kwargs) -> LLMResponse:  # pragma: no cover - non usato
        raise NotImplementedError

    async def chat_stream(self, *args, **kwargs) -> LLMResponse:
        self.calls += 1
        step = self._script.pop(0) if self._script else ("silent", None)
        kind, arg = step
        try:
            if kind == "silent":
                await asyncio.sleep(3600)
            if kind == "timeout":
                # Un tentativo che aspetta e poi scade senza aver detto niente.
                await asyncio.sleep(arg)
                return stream_timeout_response(arg, saw_output=False)
            if kind == "speak_then_slow":
                await kwargs["on_content_delta"]("ciao")
                await asyncio.sleep(arg)
                return LLMResponse(content="ciao, eccomi")
            if kind == "think_then_slow":
                await kwargs["on_thinking_delta"]("sto pensando")
                await asyncio.sleep(arg)
                return LLMResponse(content="fatto")
            if kind == "slow_ok":
                await asyncio.sleep(arg)
                return LLMResponse(content="ok")
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        raise AssertionError(kind)

    def get_default_model(self) -> str:
        return "test-model"


@pytest.fixture
def short_deadline(monkeypatch):
    monkeypatch.setenv(runtime_env.SILENT_MODEL_DEADLINE_ENV, "0.3")
    # Le attese fra un tentativo e l'altro restano vere ma brevi.
    monkeypatch.setattr(LLMProvider, "_CHAT_RETRY_DELAYS", (0.05, 0.05, 0.05))
    monkeypatch.setattr(LLMProvider, "_OVERLOAD_RETRY_DELAYS", (0.05, 0.05, 0.05))


async def _ask(provider: LLMProvider, **kw) -> LLMResponse:
    return await asyncio.wait_for(
        provider.chat_stream_with_retry(
            messages=[{"role": "user", "content": "ciao"}],
            on_content_delta=kw.pop("on_content_delta", _noop),
            **kw,
        ),
        timeout=5,
    )


async def _noop(_text: str) -> None:
    return None


async def test_a_silent_model_ends_the_request_and_is_not_retried(short_deadline) -> None:
    provider = _Provider([("silent", None)])
    response = await _ask(provider)
    assert response.finish_reason == "error"
    assert response.error_kind == "timeout"
    assert response.error_should_retry is False
    assert "no output from the model" in (response.content or "")
    assert provider.calls == 1 and provider.cancelled == 1


async def test_retries_stop_when_the_silence_runs_out(short_deadline) -> None:
    # Tentativi che scadono muti: senza la scadenza sarebbero quattro, con le
    # attese in mezzo; la scadenza ferma la richiesta prima.
    provider = _Provider([("timeout", 0.12)] * 10)
    response = await _ask(provider)
    assert response.finish_reason == "error"
    assert response.error_should_retry is False
    assert provider.calls < 4


async def test_once_the_model_speaks_a_long_stream_is_not_cut(short_deadline) -> None:
    provider = _Provider([("speak_then_slow", 0.6)])
    shown: list[str] = []

    async def collect(text: str) -> None:
        shown.append(text)

    response = await _ask(provider, on_content_delta=collect)
    assert response.finish_reason == "stop"
    assert shown == ["ciao"]


async def test_reasoning_counts_as_speaking_even_when_nobody_asked_for_it(short_deadline) -> None:
    # Il chiamante non ha passato ``on_thinking_delta``: il ragionamento non gli
    # arriva, ma conta comunque come «il modello ha detto qualcosa».
    provider = _Provider([("think_then_slow", 0.6)])
    response = await _ask(provider)
    assert response.finish_reason == "stop"
    assert response.content == "fatto"


async def test_helpers_keep_their_patience(short_deadline) -> None:
    provider = _Provider([("slow_ok", 0.6)])
    response = await _ask(provider, retry_mode="background")
    assert response.finish_reason == "stop"
    assert provider.cancelled == 0


async def test_a_slow_but_honest_answer_inside_the_deadline_is_kept(short_deadline) -> None:
    provider = _Provider([("slow_ok", 0.1)])
    response = await _ask(provider)
    assert response.content == "ok"


def test_the_deadline_has_a_default_and_a_longer_one_in_loopback(monkeypatch) -> None:
    monkeypatch.delenv(runtime_env.SILENT_MODEL_DEADLINE_ENV, raising=False)
    assert runtime_env.resolve_silent_model_deadline_s() == 600.0
    assert runtime_env.resolve_silent_model_deadline_s(local=True) == 1800.0
    monkeypatch.setenv(runtime_env.SILENT_MODEL_DEADLINE_ENV, "120")
    assert runtime_env.resolve_silent_model_deadline_s() == 120.0
