"""La copia su Drive nel rapporto di salute (``debug action=report``)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from jenny.diagnostics.health import Finding
from jenny.runtime.where import path as house_path

if TYPE_CHECKING:
    from jenny.extensions import ExtensionHost

#: Come ``cloud_service.ALERT_AFTER_MS``: oltre, la copia è indietro davvero.
LATE_AFTER_S = 72 * 3600


def _when(ms: float) -> str:
    return time.strftime("%d/%m %H:%M", time.localtime(ms / 1000))


async def check(host: ExtensionHost) -> list[Any]:
    if host.snapshot is None:
        return []
    from .cloud_service import PROVIDER_DRIVE, cloud_service_for

    status = cloud_service_for(host.snapshot).status()
    if status.get("provider") != PROVIDER_DRIVE:
        return [Finding("ok", "the copy on Google Drive is off")]
    last_ok = float(status.get("last_success_ms") or 0)
    error = str(status.get("last_error") or "")
    since = last_ok or float(status.get("enabled_at_ms") or 0)
    where = f"{house_path('backup')}; debug action=grep pattern=cloud"
    if since and time.time() - since / 1000 > LATE_AFTER_S:
        what = f"last copy {_when(last_ok)}" if last_ok else "no copy has succeeded yet"
        return [Finding("fault", f"Drive copy is behind: {what}"
                                 + (f" (last error: {error})" if error else ""), where)]
    if error and float(status.get("last_failure_ms") or 0) > last_ok:
        return [Finding("attention", f"the last Drive copy failed: {error}", where)]
    if not status.get("password_set_ms"):
        return [Finding("attention", "the Drive copy has no password: a new phone could not "
                                     "open it", house_path("backup"))]
    return [Finding("ok", f"last Drive copy {_when(last_ok)}" if last_ok
                    else "Drive copy on, first copy not made yet")]
