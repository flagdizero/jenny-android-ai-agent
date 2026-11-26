"""Un pezzo di prompt che resta fermo per una conversazione.

Il prompt di sistema è il prefisso che il provider tiene in cache: un pezzo che
cambia lì ripaga tutta la conversazione. Da quando Jenny scrive nel turno —
una nota su di te, una scheda spostata — i pezzi che lei stessa cambia
(``USER.md``, la bacheca del posto, l'elenco delle pagine) cambierebbero sotto
la conversazione che li ha cambiati. Qui si tengono **com'erano all'inizio**: il
testo si salva nei metadata della sessione e si riusa finché la conversazione è
viva; si rilegge quando la cache è comunque fredda (una pausa lunga, la stessa
soglia del diario) o quando qualcuno lo chiede (dopo un riordino).

Quel che cambia nel frattempo Jenny lo sa già — l'ha scritto lei, e il risultato
dello strumento sta in cronologia — o le arriva una volta nel contesto del turno
(``agent/diary.py``, ``board/context_block.turn_lines``).

Lo stesso meccanismo del diario (``diary.DIARY_STATE_KEY``), per un testo intero
invece che per righe.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from datetime import datetime, timedelta
from typing import Any

__all__ = ["FROZEN_VIEWS_KEY", "REFREEZE_AFTER_IDLE", "frozen", "thaw"]

#: Le viste ferme, nei metadata della sessione: ``{nome: {"text": str, "seen": str}}``.
FROZEN_VIEWS_KEY = "frozen_views"

#: Oltre questa pausa la cache del provider è fredda comunque (durano da cinque
#: minuti a un'ora): è il momento di rileggere. La stessa soglia del diario.
REFREEZE_AFTER_IDLE = timedelta(hours=1)

_TS = "%Y-%m-%d %H:%M"


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value[:16], _TS)
    except ValueError:
        return None


def frozen(holder: MutableMapping[str, Any] | None, name: str, current: str, *,
           now: datetime) -> str:
    """Il testo della vista *name* per questo turno: quello fermo, o *current*.

    Senza *holder* (un aiutante, un passaggio interno, un test) non c'è una
    conversazione da tenere ferma: torna *current*. Con *holder* aggiorna
    l'istante dell'ultimo turno, da cui si misura la pausa.
    """
    if holder is None:
        return current
    views = holder.get(FROZEN_VIEWS_KEY)
    views = dict(views) if isinstance(views, dict) else {}
    entry = views.get(name)
    entry = entry if isinstance(entry, dict) else {}
    seen = _parse(entry.get("seen"))
    text = entry.get("text")
    if not isinstance(text, str) or seen is None or now - seen > REFREEZE_AFTER_IDLE:
        text = current
    views[name] = {"text": text, "seen": now.strftime(_TS)}
    holder[FROZEN_VIEWS_KEY] = views
    return text


def thaw(holder: MutableMapping[str, Any] | None, *names: str) -> None:
    """Scioglie le viste *names* (tutte, se non se ne nomina nessuna).

    Per chi ha appena cambiato molto alle spalle della conversazione — un
    riordino alla chiusura: il turno dopo le rilegge dal disco.
    """
    if holder is None:
        return
    views = holder.get(FROZEN_VIEWS_KEY)
    if not isinstance(views, dict):
        return
    if not names:
        holder.pop(FROZEN_VIEWS_KEY, None)
        return
    holder[FROZEN_VIEWS_KEY] = {k: v for k, v in views.items() if k not in names}
