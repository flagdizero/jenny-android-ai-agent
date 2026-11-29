"""Test per ``cron_proactive_delivery_metadata`` (``jenny/cron/bound_runner.py``).

Copre la derivazione dei metadata WebUI per le consegne cron proattive:
turn id univoco su ogni canale, sorgente strutturata solo sul canale
``websocket``, un turn id residuo sostituito, e non-mutazione dell'input.
"""

from __future__ import annotations

from jenny.bus.events import WEBUI_MESSAGE_SOURCE_METADATA_KEY, WEBUI_TURN_METADATA_KEY
from jenny.cron.bound_runner import cron_proactive_delivery_metadata


def test_websocket_channel_adds_turn_id_and_source_with_label() -> None:
    out = cron_proactive_delivery_metadata(
        "websocket", {}, turn_seed="cron:job-1", source_label="spesa"
    )

    assert out[WEBUI_TURN_METADATA_KEY].startswith("cron:job-1:")
    assert out[WEBUI_MESSAGE_SOURCE_METADATA_KEY] == {"kind": "cron", "label": "spesa"}


def test_websocket_channel_without_label_omits_label_key() -> None:
    out = cron_proactive_delivery_metadata("websocket", {}, turn_seed="cron:job-1")

    assert out[WEBUI_MESSAGE_SOURCE_METADATA_KEY] == {"kind": "cron"}


def test_turn_id_is_unique_per_call() -> None:
    out1 = cron_proactive_delivery_metadata("websocket", {}, turn_seed="cron:job-1")
    out2 = cron_proactive_delivery_metadata("websocket", {}, turn_seed="cron:job-1")

    assert out1[WEBUI_TURN_METADATA_KEY] != out2[WEBUI_TURN_METADATA_KEY]


def test_non_websocket_channel_does_not_add_source() -> None:
    out = cron_proactive_delivery_metadata("internal", {}, turn_seed="cron:job-1")

    assert WEBUI_MESSAGE_SOURCE_METADATA_KEY not in out


def test_every_channel_gets_a_turn_id_of_its_own() -> None:
    """Dal 26/11/2026: l'id lega il registro dell'annulla del turno, e un
    promemoria consegnato a Telegram scrive file quanto uno consegnato alla casa."""
    out = cron_proactive_delivery_metadata("telegram", {}, turn_seed="cron:job-1")

    assert out[WEBUI_TURN_METADATA_KEY].startswith("cron:job-1:")


def test_non_websocket_channel_replaces_an_existing_turn_id() -> None:
    """Anche fuori da websocket un vecchio turn id residuo non resta: ogni giro ha il suo."""
    stale = {WEBUI_TURN_METADATA_KEY: "old-turn-id"}
    out = cron_proactive_delivery_metadata("internal", stale, turn_seed="cron:job-1")

    assert out[WEBUI_TURN_METADATA_KEY] != "old-turn-id"


def test_websocket_channel_replaces_existing_turn_id() -> None:
    stale = {WEBUI_TURN_METADATA_KEY: "old-turn-id"}
    out = cron_proactive_delivery_metadata("websocket", stale, turn_seed="cron:job-2")

    assert out[WEBUI_TURN_METADATA_KEY] != "old-turn-id"
    assert out[WEBUI_TURN_METADATA_KEY].startswith("cron:job-2:")


def test_preserves_other_metadata_keys() -> None:
    out = cron_proactive_delivery_metadata(
        "websocket", {"context_chat_id": "1"}, turn_seed="cron:job-1"
    )

    assert out["context_chat_id"] == "1"


def test_none_metadata_treated_as_empty() -> None:
    out = cron_proactive_delivery_metadata("websocket", None, turn_seed="cron:job-1")

    assert out[WEBUI_MESSAGE_SOURCE_METADATA_KEY] == {"kind": "cron"}


def test_does_not_mutate_input_metadata() -> None:
    original = {WEBUI_TURN_METADATA_KEY: "old", "keep": "me"}
    cron_proactive_delivery_metadata("websocket", original, turn_seed="cron:job-1")

    assert original == {WEBUI_TURN_METADATA_KEY: "old", "keep": "me"}
