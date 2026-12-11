"""Le impostazioni di «Usa il telefono» (``tools.phone``) per la stanza di Jenny.

Un interruttore e un elenco, e niente che sulla pagina non faccia qualcosa:

* ``mode`` — ``off`` (Jenny non tocca le altre app) o ``confirm`` (acceso);
* le app accese, cioè ``trustedApps``: Jenny le usa senza chiedere, per le
  altre chiede prima. La pagina mostra **tutte** le app installate, ognuna col
  suo interruttore, più i siti messi su «Sempre» da una domanda;
* lo stato del servizio di accessibilità «Jenny — usa il telefono», che si
  accende solo da Android: qui lo si mostra e ci si porta l'utente.

Fino al 10/12/2026 c'erano tre modi (``off``/``confirm``/``free``) e sotto
l'elenco delle app su «Sempre», mostrato uguale con tutti e tre anche dove non
contava: l'utente lo leggeva come «le app che Jenny può usare in questo modo»
(Titan, 10/12/2026). ``free`` vuol dire «tutte accese»: la prima volta che la
pagina si apre (:func:`_settle_free`) diventa ``confirm`` con ogni app
installata accesa. Finché nessuno la apre, ``consent.py`` continua a leggere
``free`` com'era, quindi il comportamento non cambia nel frattempo.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from loguru import logger

from jenny.channels.ws_remote import on_remote_listener
from jenny.config import store
from jenny.config.loader import load_config
from jenny.config.schema import Config
from jenny.runtime import phone as runtime

#: Le modalità che la pagina scrive. ``free`` si legge ancora (vedi sopra), ma
#: non si scrive più.
MODES = ("off", "confirm")

#: Jenny stessa non è un'app da usare con le mani (la pagina non la mostra).
_SELF_PACKAGE = "com.flagdizero.jenny"


async def _installed_packages() -> list[str] | None:
    """I pacchetti delle app installate, o ``None`` se non si sa (niente
    Android, ponte guasto)."""
    from jenny.webui.android_apps_api import webui_android_apps_payload

    payload = await webui_android_apps_payload()
    apps = payload.get("apps") or []
    if payload.get("error") or not apps:
        return None
    return [str(a["packageName"]) for a in apps
            if a.get("packageName") and a["packageName"] != _SELF_PACKAGE]


async def _settle_free(config: Config) -> Config:
    """Il vecchio «Non chiede» diventa acceso con tutte le app installate.

    Se l'elenco delle app non si legge, resta ``free``: meglio una pagina che
    lo dice al prossimo giro che un utente che si ritrova con tutto spento.
    """
    packages = await _installed_packages()
    if packages is None:
        return config
    from jenny.phone.consent import can_be_trusted

    def _apply(c: Config) -> bool:
        phone = c.tools.phone
        if phone.mode != "free":
            return False
        phone.mode = "confirm"  # type: ignore[assignment]
        for package in packages:
            if can_be_trusted(package) and package not in phone.trusted_apps:
                phone.trusted_apps.append(package)
        return True

    logger.info("phone: «Doesn't ask» turned into every installed app on ({})", len(packages))
    return await store.mutate(_apply)


async def phone_section(config: Config | None = None) -> dict[str, Any]:
    """La sezione ``phone`` del payload delle impostazioni."""
    config = config or load_config()
    if config.tools.phone.mode == "free":
        config = await _settle_free(config)
    phone = config.tools.phone
    service = await runtime.phone_state()
    from jenny.phone.consent import can_be_trusted

    trusted = []
    for target in phone.trusted_apps:
        # Una voce messa prima che «Sempre» valesse solo per app e siti (una
        # finestra di sistema, un link ``market://``) non conta più: non si
        # mostra, e il primo «Nessuna» la toglie con le altre.
        if not can_be_trusted(target):
            continue
        label = target[5:] if target.startswith("link:") else await runtime.app_label(target)
        trusted.append({"target": target, "label": label})
    return {
        # Fuori da Android non c'è un telefono da usare, e da lontano non lo
        # si accende: la sezione non compare.
        "available": service != "unavailable" and not on_remote_listener(),
        "mode": phone.mode,
        # «on», «off» (servizio spento in Accessibilità) o «unsupported».
        "service": service,
        "trusted": trusted,
    }


async def update_phone(
    *,
    mode: str | None = None,
    trust: Iterable[str] = (),
    forget: Iterable[str] = (),
    forget_all: bool = False,
) -> dict[str, Any]:
    """Cambia ``mode``, accende (*trust*) e spegne (*forget*) app, o le spegne
    tutte (*forget_all*); torna la sezione nuova.

    Chi chiama ha già controllato i valori (``phone_commands.phone_update``).
    """
    trust, forget = list(trust), list(forget)

    def _apply(config: Config) -> bool:
        phone = config.tools.phone
        before = (phone.mode, list(phone.trusted_apps))
        if mode is not None and phone.mode != mode:
            # Riaccendere non tocca l'elenco: le app accese restano quelle.
            phone.mode = mode  # type: ignore[assignment]
        if forget_all:
            phone.trusted_apps.clear()
        for target in forget:
            if target in phone.trusted_apps:
                phone.trusted_apps.remove(target)
        for target in trust:
            if target not in phone.trusted_apps:
                phone.trusted_apps.append(target)
        return (phone.mode, list(phone.trusted_apps)) != before

    config = await store.mutate(_apply)
    return await phone_section(config)
