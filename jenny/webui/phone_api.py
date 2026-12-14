"""Le impostazioni di «Usa il telefono» (``tools.phone``) per la stanza di Jenny.

Un interruttore, e niente che sulla pagina non faccia qualcosa:

* ``mode`` — ``off`` (Jenny non tocca le altre app) o ``confirm`` (acceso: il
  nome è quello di prima, e resta perché è scritto in ``config.json``);
* lo stato del servizio di accessibilità «Jenny — usa il telefono», che si
  accende solo da Android: qui lo si mostra e ci si porta l'utente.

Acceso, Jenny usa ogni app, e prima di toccarne una o di premere un tasto che
costa guarda il moderatore (``security/moderator.py``). Fino al 14/12/2026 qui
c'era anche l'elenco delle app accese una per una (``trustedApps``): ora non si
legge più (``config/loader.py::PARKED_KEY_PATHS``). ``free``, il modo di prima
del 10/12/2026, vale «acceso» come ``confirm``.
"""

from __future__ import annotations

from typing import Any

from jenny.channels.ws_remote import on_remote_listener
from jenny.config import store
from jenny.config.loader import load_config
from jenny.config.schema import Config
from jenny.runtime import phone as runtime

#: Le modalità che la pagina scrive.
MODES = ("off", "confirm")


def phone_is_on(mode: str) -> bool:
    return str(mode) != "off"


async def phone_section(config: Config | None = None) -> dict[str, Any]:
    """La sezione ``phone`` del payload delle impostazioni."""
    config = config or load_config()
    service = await runtime.phone_state()
    return {
        # Fuori da Android non c'è un telefono da usare, e da lontano non lo
        # si accende: la sezione non compare.
        "available": service != "unavailable" and not on_remote_listener(),
        "mode": "confirm" if phone_is_on(config.tools.phone.mode) else "off",
        # «on», «off» (servizio spento in Accessibilità) o «unsupported».
        "service": service,
    }


async def update_phone(*, mode: str | None = None) -> dict[str, Any]:
    """Accende o spegne; torna la sezione nuova. *mode* già controllato da chi chiama."""

    def _apply(config: Config) -> bool:
        phone = config.tools.phone
        if mode is None or phone.mode == mode:
            return False
        phone.mode = mode  # type: ignore[assignment]
        return True

    config = await store.mutate(_apply)
    return await phone_section(config)
