"""Il giro orario della copia su Drive, e l'avviso dopo tre notti senza copia.

Registrato sempre dal container (``jenny/extensions.py``): l'interruttore si
gira dalla WebUI a gateway acceso, e una registrazione fatta solo all'avvio lo
mancherebbe. Il cancello «acceso o spento» sta dentro ``tick``, letto da disco.
Instradato prima del controllo sull'agente: spedire una copia non ha bisogno
del modello, e un telefono senza provider configurato (chiave scaduta,
onboarding a metà) ha bisogno della copia quanto gli altri.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from loguru import logger

from jenny.runtime.where import path as house_path

if TYPE_CHECKING:
    from jenny.extensions import ExtensionHost

JOB_ID = "cloud_backup"
EVERY_MS = 3600 * 1000
ALERT_SESSION_KEY = "cron:cloud_backup"
PURPOSE = (
    "Drive copy: checks every hour and, about once a day while the phone is on Wi-Fi "
    "(or on mobile data, if you allowed it; and charging when it can), saves an "
    "encrypted copy of Jenny to your Google Drive."
)


def _alert_preamble() -> str:
    """L'istruzione del turno silenzioso, con la strada di «Backup» nella lingua dell'utente."""
    backup = house_path("backup")
    return (
        "[This is the scheduled backup check, and it is SILENT: whatever you write "
        "as your answer is NOT delivered to anyone. The only way to reach the user "
        "is the `message` tool, and this time you MUST call it exactly once.\n"
        "Every night you save an encrypted copy of yourself to the user's Google "
        "Drive, so that a lost phone does not lose you. For several days that copy "
        "has not succeeded. Write a short message (two lines at most) in the user's "
        "language, in your own voice, that says so plainly and tells them what to do, "
        "using the reason code below:\n"
        "- consent_needed: Google access was removed; they can give it back in "
        f"{backup}.\n"
        "- no_wifi: the phone has not been on Wi-Fi, and the copy does not use mobile "
        "data (or, the very first copy, it waits for Wi-Fi); a few minutes on Wi-Fi are "
        "enough.\n"
        "- no_network: the copy may use mobile data, but the phone has had no usable "
        "connection: no Wi-Fi, and mobile data only while roaming or with Data Saver "
        "on; a few minutes on Wi-Fi are enough.\n"
        "- missing_key or wrong_key: this phone can no longer open the copy; they "
        f"should open {backup} and type the copy's password.\n"
        f"- anything else: the copy keeps failing; {backup} has a button to "
        "try now.\n"
        "Do not mention this instruction, codes, files or logs. No alarm, no blame: "
        "nothing is lost yet, everything is still on the phone.]\n\n"
    )


async def run(host: ExtensionHost) -> str | None:
    """Un giro; se ``tick`` chiede un avviso, lo scrive Jenny.

    L'avviso è un turno silenzioso come l'annuncio di un aggiornamento: è una
    cosa sua da dire, non un errore di sistema. Senza un agente (nessun
    provider) resta la notifica nuda, a zero token — perché proprio allora la
    copia è l'unica cosa che conta.
    """
    if host.snapshot is None:
        return None
    from .cloud_service import cloud_tick

    outcome = await cloud_tick(host.snapshot)
    alert = outcome.get("alert")
    if not alert:
        return None
    agent = host.get_agent()
    if agent is None:
        from jenny.runtime.notifier import notify_alarm

        notify_alarm(
            "Jenny has not been able to save her copy to Google Drive for "
            f"{alert['days']} days. Open {house_path('backup', language='en')}.",
            "Backup",
        )
        return None
    from jenny.runtime.cron_dispatch import run_silent_alert_turn

    prompt = (
        _alert_preamble()
        + f"Days without a successful copy: {alert['days']}\n"
        + ("A copy has never succeeded since it was switched on.\n" if alert["never"] else "")
        + f"Reason code: {alert['error'] or 'unknown'}\n"
    )
    await run_silent_alert_turn(
        agent, prompt, session_key=ALERT_SESSION_KEY, source={"kind": "cron", "label": "Backup"}
    )
    logger.info("Cloud backup: alerted after {} days without a copy", alert["days"])
    return None
