"""Le impostazioni di «Usa il telefono» (``jenny/webui/phone_api.py``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.config import store
from jenny.config.loader import load_config, save_config
from jenny.config.schema import Config
from jenny.runtime.context import get_runtime_context
from jenny.webui import phone_api


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config.json"
    save_config(Config(), path)
    monkeypatch.setattr(get_runtime_context(), "config_path", path)
    store.reset_config_store_state()

    async def state() -> str:
        return "off"

    monkeypatch.setattr(phone_api.runtime, "phone_state", state)
    return path


async def test_off_android_the_section_is_not_available(config_file, monkeypatch) -> None:
    async def nowhere() -> str:
        return "unavailable"

    monkeypatch.setattr(phone_api.runtime, "phone_state", nowhere)
    assert (await phone_api.phone_section(load_config(config_file)))["available"] is False


async def test_the_command_refuses_an_unknown_mode_and_writes_nothing(config_file) -> None:
    from jenny.webui.commands import CommandError
    from jenny.webui.phone_commands import phone_update

    with pytest.raises(CommandError):
        await phone_update(None, {"mode": "yolo"})  # type: ignore[arg-type]
    # Il vecchio terzo modo non si scrive più: «tutte accese» è l'elenco pieno.
    with pytest.raises(CommandError):
        await phone_update(None, {"mode": "free"})  # type: ignore[arg-type]
    assert load_config(config_file).tools.phone.mode == "confirm"
    out = await phone_update(None, {"mode": "off"})  # type: ignore[arg-type]
    assert out["ok"] is True and out["phone"]["mode"] == "off"


async def test_the_command_is_refused_from_a_remote_connection(config_file, monkeypatch) -> None:
    from jenny.webui.commands import CommandError
    from jenny.webui.phone_commands import phone_update

    monkeypatch.setattr("jenny.channels.ws_remote.on_remote_listener", lambda: True)
    with pytest.raises(CommandError):
        await phone_update(None, {"mode": "off"})  # type: ignore[arg-type]
    assert load_config(config_file).tools.phone.mode == "confirm"


async def test_the_section_says_the_switch_and_the_service(config_file) -> None:
    section = await phone_api.phone_section(load_config(config_file))
    assert section == {"available": True, "mode": "confirm", "service": "off"}


async def test_the_switch_turns_off_and_on(config_file) -> None:
    assert (await phone_api.update_phone(mode="off"))["mode"] == "off"
    assert load_config(config_file).tools.phone.mode == "off"
    assert (await phone_api.update_phone(mode="confirm"))["mode"] == "confirm"


async def test_the_old_doesnt_ask_reads_as_on(config_file) -> None:
    """``free``, il terzo modo di prima, vale «acceso» come ``confirm``."""
    config = load_config(config_file)
    config.tools.phone.mode = "free"  # type: ignore[assignment]
    assert (await phone_api.phone_section(config))["mode"] == "confirm"


def test_the_retired_lists_are_read_and_dropped_quietly(tmp_path: Path) -> None:
    """``trustedApps`` e ``askTimeoutS`` di un file di prima: non si leggono e non
    fanno suonare l'avviso delle chiavi sconosciute."""
    import json

    from jenny.config.loader import _unknown_key_paths, load_config_with_raw

    path = tmp_path / "config.json"
    path.write_text(json.dumps({"tools": {"phone": {
        "mode": "confirm", "trustedApps": ["com.whatsapp"], "askTimeoutS": 600}}}))
    config, raw = load_config_with_raw(path)
    assert config.tools.phone.mode == "confirm"
    assert not hasattr(config.tools.phone, "trusted_apps")
    dumped = config.model_dump(mode="json", by_alias=True)
    assert _unknown_key_paths(raw, dumped) == []

