"""Cosa toccano le mani di Jenny: le app, i tasti che costano, i campi password.

Prima di ``phone_do`` lo strumento chiede qui due cose. **Se** può agire
(:func:`availability`: acceso nelle Impostazioni, il servizio di accessibilità,
il telefono non bloccato) e **che cosa** toccherà (:func:`actions`): le app dei
passi e i tasti che costano, che il moderatore (``security/moderator.py``) guarda
prima che partano. Un campo password non si scrive mai (:func:`types_password`):
è l'unica regola fissa, perché le credenziali le mette l'utente.

Fino al 14/12/2026 qui stava il consenso: una domanda per app (Ok, Sempre, No),
l'elenco delle app fidate, la domanda sui tocchi che costano, e le tre vie per
mostrarla (pillola, Telegram, l'altra Jenny). Ora decide il moderatore, e
nessuno risponde a pulsanti.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from loguru import logger

from jenny.bus.events import (
    FLOATING_CHANNEL,
    NOTIFICATION_CHANNEL,
    WEAR_CHANNEL,
    WEBSOCKET_CHANNEL,
)
from jenny.runtime import phone as runtime
from jenny.runtime.where import path as house_path
from jenny.security.actions import Action
from jenny.security.costly_words import COSTLY_RE
from jenny.session.keys import CRON_SESSION_PREFIX, is_peer_act_session_key

#: Il segno che ``cron/bound_runner.py`` mette sui metadata del turno di un job
#: (``CRON_TRIGGER_META``). Ripetuto qui perché importarlo chiuderebbe un cerchio
#: all'avvio; un test tiene i due valori uguali.
_CRON_TRIGGER_META = "_cron_trigger"

if TYPE_CHECKING:
    from jenny.agent.tools.context import RequestContext

#: Lo strumento che agisce.
ACT_TOOL = "phone_do"

#: Il telefono chiede PIN, sequenza o impronta: Jenny non li ha, per scelta.
LOCKED = (
    "The phone is locked with a PIN, pattern or fingerprint, and I never unlock it: I do "
    "not know those and do not keep them. The user unlocks it, or — to let me work while "
    "they are away — keeps this phone without a secure lock, or unlocked by Android in a "
    "trusted place. Say so; do not try another way."
)

PASSWORD = "That is a password field. The user enters credentials on the phone, not me."

#: Le azioni che cadono sull'app in primo piano.
# ``back`` compreso: Indietro lo riceve l'app davanti, e può chiudere una bozza.
_TOUCHING = frozenset({"tap", "long_press", "type", "scroll", "swipe", "back"})


def phone_on() -> bool:
    """L'utente ha acceso l'uso del telefono (``tools.phone.mode``), letto adesso.

    ``confirm`` e ``free``, i due valori di prima, valgono entrambi «acceso»."""
    try:
        from jenny.config.loader import load_config

        return str(load_config().tools.phone.mode) != "off"
    except Exception:  # noqa: BLE001 — una config che non si legge vale «spento»
        logger.opt(exception=True).warning("phone: config unreadable, treated as off")
        return False


def origin_of(ctx: RequestContext | None) -> str:
    """Da dove parte la richiesta: ``app``, ``floating``, ``telegram``,
    ``notification``, ``wear``, ``peer`` (un'altra Jenny), ``cron`` (nessuno
    davanti) o ``other``."""
    if ctx is None:
        return "other"
    key = ctx.session_key or ""
    if is_peer_act_session_key(key):
        return "peer"
    if key.startswith(CRON_SESSION_PREFIX) or _CRON_TRIGGER_META in (ctx.metadata or {}):
        return "cron"
    return {
        WEBSOCKET_CHANNEL: "app", FLOATING_CHANNEL: "floating",
        NOTIFICATION_CHANNEL: "notification", WEAR_CHANNEL: "wear", "telegram": "telegram",
    }.get(ctx.channel, "other")


async def availability() -> str | None:
    """Perché adesso Jenny non può usare il telefono, o ``None`` se può."""
    if not phone_on():
        return (
            f"Using the phone is turned off. The user turns it on from {house_path('phone')}. "
            "Say so; do not try another way."
        )
    state = await runtime.phone_state()
    if state == "off":
        return (
            "The accessibility service that lets me use the phone is off. The user turns "
            "it on from Android Settings → Accessibility → «Jenny — using the phone». "
            "Say so; do not try another way."
        )
    if state != "on":
        return "Using the phone is not supported on this device (it needs Android 14)."
    if (await runtime.screen_state()).get("deviceLocked"):
        return LOCKED
    return None


def _link_target(url: str) -> str:
    """Un link vale per il suo sito; uno che non è una pagina web (``market://``,
    ``tel:``) vale per il suo tipo."""
    parts = urlsplit(url if "://" in url or ":" in url.split("/")[0] else f"https://{url}")
    if parts.scheme in ("http", "https"):
        return f"link:{parts.hostname or 'a link'}"
    return f"link:{parts.scheme}:"


async def targets(steps: list[dict[str, Any]]) -> list[str]:
    """Le app che questi passi toccano, nell'ordine in cui le toccano."""
    found: list[str] = []
    opened = False
    for step in steps:
        action = str(step.get("action") or "")
        if action == "open_app":
            package = await runtime.resolve_app(str(step.get("app") or ""))
            if package:
                found.append(package)
            opened = True
        elif action == "open_link":
            found.append(_link_target(str(step.get("url") or "")))
            opened = True
        elif action in _TOUCHING and not opened:
            package = await touched_app(step)
            if package:
                found.append(package)
            opened = True
    return list(dict.fromkeys(found))


async def touched_app(step: dict[str, Any] | None = None) -> str | None:
    """L'app su cui cade un tocco. Un ``ref`` appartiene all'app dell'ultima
    lettura, non a quella che è davanti adesso."""
    if step is None or step.get("ref"):
        package = (runtime.last_snapshot() or {}).get("package")
        if package:
            return str(package)
    return await runtime.foreground()


async def label(target: str) -> str:
    if target.startswith("link:"):
        return f"a {target[5:-1]} link" if target.endswith(":") else target[5:]
    return await runtime.app_label(target)


def costly_taps(steps: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """I tasti che costano fra quelli che i passi toccano: nome e dove sta."""
    names: list[tuple[str, str]] = []
    for step in steps:
        if step.get("action") not in ("tap", "long_press"):
            continue
        ref = str(step.get("ref") or "")
        entry = runtime.ref_name(ref)
        if entry and COSTLY_RE.search(entry[1]):
            names.append((entry[1], f"ref:{ref}"))
    return names


async def point_taps(steps: list[dict[str, Any]]) -> tuple[list[tuple[str, str]], str]:
    """I tocchi a coordinate: i nomi che costano fra quelli su cui cadono, e il primo
    punto dove non c'è un nome (``pt:x,y``, vuoto se non ce n'è).

    Un punto non dice che cosa tocca. Dove l'app ha un albero lo si chiede a lei
    (``name_at``); dove non ce l'ha nessuno può sapere se lì c'è «Elimina»."""
    costly: list[tuple[str, str]] = []
    unnamed = ""
    for step in steps:
        if step.get("action") not in ("tap", "long_press") or step.get("ref"):
            continue
        if step.get("x") is None or step.get("y") is None:
            continue
        try:
            name = await runtime.name_at(float(step["x"]), float(step["y"]))
        except (TypeError, ValueError):
            name = None
        where = f"pt:{step['x']},{step['y']}"
        if not name:
            unnamed = unnamed or where
        elif COSTLY_RE.search(name):
            costly.append((name, where))
    return costly, unnamed


def types_password(steps: list[dict[str, Any]]) -> bool:
    for step in steps:
        if step.get("action") != "type":
            continue
        entry = runtime.ref_name(str(step.get("ref") or ""))
        if entry and entry[0] == "password":
            return True
    return False


async def actions(steps: list[dict[str, Any]], goal: str) -> list[Action]:
    """Quel che il moderatore guarda prima di questi passi.

    Ogni app toccata (``app``: un sì vale per quell'app per tutto il lavoro, e
    l'utente che la nomina l'ha già chiesta) e ogni tasto che costa (``costly``:
    sempre). Un tocco a coordinate su un punto senza nome è un tocco qualunque:
    l'app è già passata dal moderatore col suo scopo.
    """
    goal = " ".join(goal.split())[:300]
    out: list[Action] = []
    last = ""
    for target in await targets(steps):
        name = last = await label(target)
        out.append(Action(
            tool=ACT_TOOL, kind="app", target=target,
            detail=f"{name} — goal: {goal}" if goal else name,
            names=(name, target.removeprefix("link:")), label=name,
        ))
    point_costly, _unnamed = await point_taps(steps)
    for what, _where in [*costly_taps(steps), *point_costly]:
        app = last or await label(await touched_app() or "")
        out.append(Action(
            tool=ACT_TOOL, kind="costly", target=f"{app}:{what}",
            detail=f"«{what}» in {app}" + (f" — goal: {goal}" if goal else ""),
            label=what,
        ))
    return out
