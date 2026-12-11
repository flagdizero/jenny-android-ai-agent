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
    config = Config()
    config.tools.phone.trusted_apps = ["com.whatsapp", "link:maps.example.org"]
    save_config(config, path)
    monkeypatch.setattr(get_runtime_context(), "config_path", path)
    store.reset_config_store_state()

    async def state() -> str:
        return "off"

    async def label(package: str) -> str:
        return {"com.whatsapp": "WhatsApp"}.get(package, package)

    monkeypatch.setattr(phone_api.runtime, "phone_state", state)
    monkeypatch.setattr(phone_api.runtime, "app_label", label)
    return path


async def test_the_section_says_mode_service_and_trusted_apps_by_name(config_file) -> None:
    section = await phone_api.phone_section(load_config(config_file))
    assert section == {
        "available": True, "mode": "confirm", "service": "off",
        "trusted": [{"target": "com.whatsapp", "label": "WhatsApp"},
                    {"target": "link:maps.example.org", "label": "maps.example.org"}],
    }


async def test_off_android_the_section_is_not_available(config_file, monkeypatch) -> None:
    async def nowhere() -> str:
        return "unavailable"

    monkeypatch.setattr(phone_api.runtime, "phone_state", nowhere)
    assert (await phone_api.phone_section(load_config(config_file)))["available"] is False


async def test_the_switch_turns_off_and_on_and_keeps_the_apps(config_file) -> None:
    section = await phone_api.update_phone(mode="off")
    assert section["mode"] == "off"
    assert load_config(config_file).tools.phone.mode == "off"
    section = await phone_api.update_phone(mode="confirm")
    assert section["mode"] == "confirm"
    # Riaccendere non tocca le app accese.
    assert load_config(config_file).tools.phone.trusted_apps == [
        "com.whatsapp", "link:maps.example.org"]


async def test_forget_removes_one_trusted_app(config_file) -> None:
    section = await phone_api.update_phone(forget=["com.whatsapp"])
    assert [t["target"] for t in section["trusted"]] == ["link:maps.example.org"]
    assert load_config(config_file).tools.phone.trusted_apps == ["link:maps.example.org"]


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


async def test_entries_that_no_longer_count_are_not_shown(config_file) -> None:
    """Una finestra di sistema o un link non web su «Sempre», messi prima che
    valesse solo per app e siti, non contano più e non si mostrano."""
    config = load_config(config_file)
    config.tools.phone.trusted_apps += ["android", "link:details", "link:market:"]
    section = await phone_api.phone_section(config)
    assert [t["target"] for t in section["trusted"]] == ["com.whatsapp", "link:maps.example.org"]


async def test_trust_turns_apps_on_in_one_write(config_file) -> None:
    section = await phone_api.update_phone(trust=["org.telegram.messenger", "com.whatsapp"])
    assert [t["target"] for t in section["trusted"]] == [
        "com.whatsapp", "link:maps.example.org", "org.telegram.messenger"]


async def test_none_turns_every_app_and_site_off_but_leaves_the_switch(config_file) -> None:
    section = await phone_api.update_phone(forget_all=True)
    assert section["trusted"] == [] and section["mode"] == "confirm"
    assert load_config(config_file).tools.phone.trusted_apps == []


async def test_the_command_takes_packages_lists_and_forget_all(config_file) -> None:
    from jenny.webui.phone_commands import phone_update

    out = await phone_update(None, {"trust": ["org.telegram.messenger"]})  # type: ignore[arg-type]
    assert "org.telegram.messenger" in [t["target"] for t in out["phone"]["trusted"]]
    out = await phone_update(None, {"forget": "com.whatsapp"})  # type: ignore[arg-type]
    assert "com.whatsapp" not in [t["target"] for t in out["phone"]["trusted"]]
    out = await phone_update(None, {"forgetAll": True})  # type: ignore[arg-type]
    assert out["phone"]["trusted"] == []


@pytest.mark.parametrize("params", [
    {"trust": "link:evil.example.org"},   # un sito entra solo da una domanda
    {"trust": ["android "]},
    {"trust": [1]},
    {"forget": {"a": 1}},
    {"forgetAll": "yes"},
])
async def test_the_command_refuses_bad_targets_and_writes_nothing(config_file, params) -> None:
    from jenny.webui.commands import CommandError
    from jenny.webui.phone_commands import phone_update

    with pytest.raises(CommandError):
        await phone_update(None, params)  # type: ignore[arg-type]
    assert load_config(config_file).tools.phone.trusted_apps == [
        "com.whatsapp", "link:maps.example.org"]


async def test_old_doesnt_ask_becomes_every_installed_app_on(config_file, monkeypatch) -> None:
    """Il vecchio «Non chiede» era «tutte accese»: alla prima apertura della
    pagina diventa l'interruttore acceso con ogni app installata accesa."""
    config = load_config(config_file)
    config.tools.phone.mode = "free"
    save_config(config, config_file)
    store.reset_config_store_state()

    async def installed() -> dict:
        return {"apps": [{"packageName": "com.whatsapp"}, {"packageName": "com.android.chrome"},
                         {"packageName": "com.android.systemui"},
                         {"packageName": "com.flagdizero.jenny"}]}

    monkeypatch.setattr("jenny.webui.android_apps_api.webui_android_apps_payload", installed)
    section = await phone_api.phone_section(load_config(config_file))
    assert section["mode"] == "confirm"
    assert load_config(config_file).tools.phone.trusted_apps == [
        "com.whatsapp", "link:maps.example.org", "com.android.chrome"]


async def test_old_doesnt_ask_stays_when_the_apps_cannot_be_read(config_file, monkeypatch) -> None:
    config = load_config(config_file)
    config.tools.phone.mode = "free"
    save_config(config, config_file)
    store.reset_config_store_state()

    async def broken() -> dict:
        return {"apps": [], "error": "unavailable"}

    monkeypatch.setattr("jenny.webui.android_apps_api.webui_android_apps_payload", broken)
    section = await phone_api.phone_section(load_config(config_file))
    assert section["mode"] == "free"
    assert load_config(config_file).tools.phone.mode == "free"
