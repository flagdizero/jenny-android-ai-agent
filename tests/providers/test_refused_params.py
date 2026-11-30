"""Un parametro che il modello rifiuta si toglie, e per quel modello non torna.

Temperatura ed effort non hanno un elenco affidabile di chi li accetta (provato
il 30/11/2026 su OpenCode Go: le tabelle pubbliche sbagliano in tutte e due le
direzioni). Si mandano; un 400 che ne nomina uno fa riprovare senza, una volta
sola e senza consumare un retry, e ``LLMProvider`` se lo ricorda per modello.
"""

from __future__ import annotations

import pytest

from jenny.providers.base import GenerationSettings, LLMProvider, LLMResponse


class _Provider(LLMProvider):
    """Rifiuta con un 400 i parametri in ``refuses`` del modello."""

    def __init__(self, refuses: dict[str, str]) -> None:
        super().__init__()
        self.generation = GenerationSettings(temperature=0.3, reasoning_effort="medium")
        self.refuses = refuses
        self.sent: list[dict] = []

    def _answer(self, kwargs: dict) -> LLMResponse:
        self.sent.append({k: kwargs.get(k) for k in ("model", "temperature",
                                                     "reasoning_effort")})
        for param, message in self.refuses.items():
            if kwargs.get(param) is not None:
                return LLMResponse(content=f"Error calling LLM: {message}",
                                   finish_reason="error", error_status_code=400)
        return LLMResponse(content="ok")

    async def chat(self, *args, **kwargs) -> LLMResponse:
        return self._answer(kwargs)

    async def chat_stream(self, *args, **kwargs) -> LLMResponse:
        return self._answer(kwargs)

    def get_default_model(self) -> str:
        return "default-model"


_MSG = [{"role": "user", "content": "hi"}]


async def test_a_refused_temperature_is_dropped_and_remembered() -> None:
    provider = _Provider({"temperature": "Unsupported parameter: 'temperature'"})

    first = await provider.chat_with_retry(_MSG, model="m1")
    assert first.content == "ok"
    assert [s["temperature"] for s in provider.sent] == [0.3, None]
    # L'effort non era in causa: resta.
    assert provider.sent[-1]["reasoning_effort"] == "medium"

    provider.sent.clear()
    await provider.chat_with_retry(_MSG, model="m1")
    assert provider.sent == [{"model": "m1", "temperature": None,
                              "reasoning_effort": "medium"}]


async def test_a_refused_effort_is_dropped_on_the_stream_too() -> None:
    provider = _Provider({"reasoning_effort": "invalid reasoning_effort value 'medium'"})

    response = await provider.chat_stream_with_retry(_MSG, model="m1")
    assert response.content == "ok"
    assert [s["reasoning_effort"] for s in provider.sent] == ["medium", None]

    provider.sent.clear()
    await provider.chat_with_retry(_MSG, model="m1")
    assert provider.sent[0]["reasoning_effort"] is None


async def test_the_memory_is_per_model() -> None:
    provider = _Provider({"temperature": "temperature is not supported"})
    await provider.chat_with_retry(_MSG, model="m1")
    provider.refuses = {}
    provider.sent.clear()

    await provider.chat_with_retry(_MSG, model="m2")
    assert provider.sent[0]["temperature"] == 0.3
    # Senza modello vale quello di default, che e un altro.
    await provider.chat_with_retry(_MSG)
    assert provider.sent[1]["temperature"] == 0.3


async def test_both_can_be_refused_in_one_call() -> None:
    provider = _Provider({
        "temperature": "temperature: unsupported",
        "reasoning_effort": "output_config.effort: unsupported",
    })

    response = await provider.chat_with_retry(_MSG, model="m1")
    assert response.content == "ok"
    assert len(provider.sent) == 3
    assert provider.sent[-1] == {"model": "m1", "temperature": None,
                                 "reasoning_effort": None}


async def test_a_400_that_names_no_sent_parameter_is_returned_as_is() -> None:
    provider = _Provider({"reasoning_effort": "context too long"})
    response = await provider.chat_with_retry(_MSG, model="m1")
    assert response.finish_reason == "error"
    assert len(provider.sent) == 1

    # Nomina la temperatura, ma la richiesta non la portava: il 400 e un altro.
    provider = _Provider({"reasoning_effort": "temperature must be 1"})
    provider.generation = GenerationSettings(reasoning_effort="medium")
    response = await provider.chat_with_retry(_MSG, model="m1")
    assert response.finish_reason == "error"
    assert len(provider.sent) == 1


async def test_a_thinking_block_error_does_not_switch_thinking_off() -> None:
    """Un 400 sui blocchi di ragionamento della cronologia nomina «thinking»:
    non e l'effort rifiutato, e toglierlo spegnerebbe il ragionamento per sempre."""
    provider = _Provider({"reasoning_effort": "messages.1: expected thinking block"})
    response = await provider.chat_with_retry(_MSG, model="m1")
    assert response.finish_reason == "error"
    assert len(provider.sent) == 1


@pytest.mark.parametrize("status", [401, 429, 500, None])
async def test_only_a_400_or_422_teaches(status) -> None:
    provider = LLMProvider._refused_param(
        LLMResponse(content="temperature", finish_reason="error", error_status_code=status),
        {"temperature": 0.3},
    )
    assert provider is None


def test_a_422_teaches_too() -> None:
    refused = LLMProvider._refused_param(
        LLMResponse(content="unsupported value for temperature", finish_reason="error",
                    error_status_code=422),
        {"temperature": 0.3, "reasoning_effort": "low"},
    )
    assert refused == "temperature"
