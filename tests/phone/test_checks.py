"""Cosa toccano le mani di Jenny (``jenny/phone/checks.py``): le app, i tasti che
costano, i campi password, e se il telefono si può usare adesso."""

from __future__ import annotations

from typing import Any

import pytest

from jenny.phone import checks


@pytest.fixture
def phone(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {
        "foreground": "com.android.launcher",
        "snapshot": {"package": "com.whatsapp"},
        "refs": {"3": ("button", "Invia"), "4": ("button", "Paga ora"),
                 "7": ("password", "Password")},
        "points": {(10.0, 20.0): "Elimina chat", (30.0, 40.0): None},
        "service": "on", "locked": False, "on": True,
    }
    rt = checks.runtime

    async def resolve_app(name: str) -> str | None:
        return {"whatsapp": "com.whatsapp", "banca": "it.banca"}.get(name.lower())

    async def foreground() -> str:
        return state["foreground"]

    async def app_label(package: str) -> str:
        return {"com.whatsapp": "WhatsApp", "it.banca": "Banca"}.get(package, package)

    async def name_at(x: float, y: float) -> str | None:
        return state["points"].get((x, y))

    async def phone_state() -> str:
        return state["service"]

    async def screen_state() -> dict[str, Any]:
        return {"deviceLocked": state["locked"]}

    monkeypatch.setattr(rt, "resolve_app", resolve_app)
    monkeypatch.setattr(rt, "foreground", foreground)
    monkeypatch.setattr(rt, "app_label", app_label)
    monkeypatch.setattr(rt, "name_at", name_at)
    monkeypatch.setattr(rt, "phone_state", phone_state)
    monkeypatch.setattr(rt, "screen_state", screen_state)
    monkeypatch.setattr(rt, "last_snapshot", lambda: state["snapshot"])
    monkeypatch.setattr(rt, "ref_name", lambda ref: state["refs"].get(ref))
    monkeypatch.setattr(checks, "phone_on", lambda: state["on"])
    return state


async def test_an_opened_app_is_one_action_named_as_the_user_says_it(phone) -> None:
    actions = await checks.actions(
        [{"action": "open_app", "app": "WhatsApp"}, {"action": "tap", "ref": "3"}],
        "scrivo a Marco")
    assert [(a.kind, a.target, a.label) for a in actions] == [
        ("app", "com.whatsapp", "WhatsApp")]
    assert "WhatsApp" in actions[0].names and "scrivo a Marco" in actions[0].detail


async def test_a_costly_tap_is_its_own_action_every_time(phone) -> None:
    actions = await checks.actions([{"action": "tap", "ref": "4"}], "")
    assert [(a.kind, a.label) for a in actions] == [("app", "WhatsApp"), ("costly", "Paga ora")]


async def test_a_tap_on_a_point_is_read_by_its_name(phone) -> None:
    named = await checks.actions([{"action": "tap", "x": 10, "y": 20}], "")
    assert [a.label for a in named if a.kind == "costly"] == ["Elimina chat"]
    nameless = await checks.actions([{"action": "tap", "x": 30, "y": 40}], "")
    assert [a.kind for a in nameless] == ["app"]


async def test_a_link_counts_for_its_site(phone) -> None:
    actions = await checks.actions([{"action": "open_link", "url": "https://shop.example/x"}], "")
    assert [(a.kind, a.target) for a in actions] == [("app", "link:shop.example")]


def test_a_password_field_is_never_typed_into(phone) -> None:
    assert checks.types_password([{"action": "type", "ref": "7", "text": "x"}])
    assert not checks.types_password([{"action": "type", "ref": "3", "text": "x"}])


async def test_availability_says_why_not(phone) -> None:
    assert await checks.availability() is None
    phone["locked"] = True
    assert await checks.availability() == checks.LOCKED
    phone["service"] = "off"
    assert "Accessibility" in (await checks.availability() or "")
    phone["on"] = False
    assert "turned off" in (await checks.availability() or "")


def test_the_cron_mark_matches_the_scheduler() -> None:
    from jenny.cron.bound_runner import CRON_TRIGGER_META

    assert checks._CRON_TRIGGER_META == CRON_TRIGGER_META
