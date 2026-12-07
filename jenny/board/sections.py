"""Le sezioni che l'utente aggiunge a un cassetto: nota, mini app, foto.

Le sezioni dello scheletro (Vaso, Acqua…) le scrive Jenny dalla wiki (nel
turno, o Dream alla chiusura);
queste sono dell'utente, e ognuna ha la sua verità altrove:

- **nota** — resta sulla scheda come l'hai scritta, e diventa anche una riga di
  diario ``[said]``: Dream la legge alla chiusura come ogni altra riga. Quando
  il cursore del diario l'ha passata, la nota è «nella wiki».
- (un **promemoria** non è più una sezione: è un job dello scheduler, e il
  cassetto lo mostra nel suo calendario di cura, v. ``jenny/board/cron_link.py``.)
- **mini app** — un rimando a una Jenny App con la sua vista compatta (il blocco
  ``section`` del manifest). **L'app produce, la bacheca trattiene**: la sezione
  legge l'ultimo valore che l'app ha lasciato nei suoi dati, con la sua firma
  (ora e fonte), e non la chiama mai.
- **foto** — un file in ``raw/photos/``, perché ``raw/`` è il materiale grezzo,
  con la nota dell'utente. La nota segue le regole della nota: una riga
  ``[said]`` del diario, che finisce con ``(photo: <percorso>)``. Una foto
  senza nota non scrive nel diario: non dà a Dream niente da portare.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

PHOTOS_DIR = "raw/photos"


def _note_integrated(ref: str, cursor: Mapping[str, int]) -> bool:
    """Se la riga di diario di una nota è già stata letta da Dream.

    *ref* è ``raw/journal/AAAAMMGG.md:<riga>``, la riga fisica come la conta il
    cursore: passata quella, la nota è entrata nella wiki (o Dream l'ha
    giudicata e lasciata, che per la nota è lo stesso — non è più in attesa).
    """
    path, _, line = ref.rpartition(":")
    try:
        number = int(line)
    except ValueError:
        return False
    return cursor.get(path, 0) >= number


def _journal_cursor(project_root: Path) -> dict[str, int]:
    """Fin dove il diario è stato messo in ordine (``agent/journal_cursor.py``):
    una nota di scheda sotto il cursore è passata da Dream."""
    try:
        from jenny.agent.journal_cursor import read_cursor

        return dict(read_cursor(project_root).cursor)
    except Exception:  # noqa: BLE001 — una nota «in attesa» è il ripiego onesto
        return {}


def app_section_view(
    workspace: Path,
    slug: str,
    params: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """La vista compatta di una mini app in un cassetto.

    ``state`` dice come sta: ``ok``, ``alarm`` (il valore ha passato la soglia
    del manifest), ``stale`` (l'ultimo dato è più vecchio di quanto il manifest
    ammette), ``empty`` (nessun dato), ``missing`` (l'app non c'è più),
    ``trashed`` (è nel cestino, si può rimettere), ``broken`` (il manifest è
    rotto) o ``no_section`` (l'app non dichiara una vista compatta). ``alarm``
    e ``stale`` accendono l'angolo rosso della scheda.
    """
    from jenny.apps.manifest import find_app
    from jenny.apps.summary_view import summary_view

    app = find_app(workspace, slug)
    if app is None:
        # Nel cestino non e' sparita: il cassetto offre di rimetterla.
        from jenny.apps.trash import trashed_entry

        entry = trashed_entry(workspace, slug)
        if entry is not None:
            return {"state": "trashed", "slug": slug, "name": entry["name"],
                    "trashId": entry["id"]}
        return {"state": "missing", "slug": slug}
    if app.broken or app.manifest is None:
        return {"state": "broken", "slug": slug, "error": app.error}
    return summary_view(workspace, app, params, now=now)


def app_field_value(
    workspace: Path,
    slug: str,
    params: Mapping[str, Any],
    field_name: str,
    *,
    now: datetime | None = None,
) -> tuple[Any, bool]:
    """L'ultimo valore di *field_name* nei dati di un'app, e se è fresco.

    La collezione, i filtri e la soglia di freschezza sono quelli della vista
    compatta del manifest: un'attesa a condizione guarda gli stessi record che
    la sezione mostra. Un'app senza vista compatta, o senza dati, dà
    ``(None, False)``: una condizione che non si può valutare non scatta.
    """
    from jenny.apps.manifest import find_app
    from jenny.apps.summary_view import field_value

    app = find_app(workspace, slug)
    if app is None or app.manifest is None or app.manifest.section is None:
        return None, False
    return field_value(app, params, field_name, now=now, workspace=workspace)


def journal_event(
    project_root: Path, card_title: str, view: Mapping[str, Any], *,
    timezone_name: str | None = None,
) -> str:
    """Una riga di diario per un cambio di stato di una sezione mini app.

    La scrive il codice, ed è ``[inferred]``: è un'osservazione della macchina,
    non qualcosa che l'utente ha detto, quindi non potrà mai giustificare una
    pagina più forte di ``open``.
    """
    from jenny.agent.tools.journal import INFERRED_MARKER, append_journal_line
    from jenny.utils.clock import local_now

    stamp = local_now(timezone_name)
    value = view.get("value")
    reading = f", {view.get('label')} {value}{view.get('unit') or ''}" if value is not None else ""
    since = f", last data {view.get('at')}" if view.get("at") else ""
    text = f"{view.get('name') or view.get('slug')} on {card_title}: {view.get('state')}{reading}{since}"
    page, number = append_journal_line(project_root, stamp, f"{INFERRED_MARKER} {text[:400]}")
    return f"{page.relative_to(project_root).as_posix()}:{number}"


def section_resolver(
    workspace: Path, project_root: Path
) -> Callable[[Mapping[str, Any], Mapping[str, Any]], dict[str, Any]]:
    """Il risolutore che ``build_card_view`` chiama per ogni sezione dell'utente."""
    cursor: dict[str, int] | None = None

    def resolve(section: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any]:
        nonlocal cursor
        kind = section.get("kind")

        def journal_status() -> str:
            nonlocal cursor
            ref = section.get("journalLine")
            if not isinstance(ref, str) or not ref:
                return "pending"
            if cursor is None:
                cursor = _journal_cursor(project_root)
            return "integrated" if _note_integrated(ref, cursor) else "pending"

        if kind == "note":
            return {"status": journal_status()}
        if kind == "app":
            slug, params = str(section.get("app")), section.get("params") or {}
            # Come in bacheca (``board/view.py::_app_card``): il quaderno del cassetto.
            params = {**params, "notebook": project_root.name}
            out: dict[str, Any] = {"view": app_section_view(workspace, slug, params)}
            # La striscia intera: il cassetto disegna gli stessi blocchi della bacheca.
            if out["view"].get("state") not in ("missing", "trashed", "broken", "no_section"):
                from jenny.apps.manifest import find_app
                from jenny.apps.slip_view import slip_view

                app = find_app(workspace, slug)
                slip = slip_view(workspace, app, params) if app is not None else {}
                if slip:
                    out["slip"] = slip
            return out
        if kind == "photo":
            path = project_root / str(section.get("path"))
            # Senza nota la foto non ha una riga di diario, e quindi nessuno stato.
            status = journal_status() if section.get("caption") else "none"
            return {"exists": path.is_file(), "status": status}
        if kind == "cron":
            jobs = ctx.get("cronJobs") or {}
            results = ctx.get("cronResults") or {}
            from jenny.board.cron_link import result_of

            job_id = str(section.get("job"))
            return {"job": jobs.get(job_id), "result": result_of(results, job_id) or None}
        return {}

    return resolve


# Gli stati di una sezione che accendono l'angolo rosso della sua scheda: il
# dato in allarme o fermo, e una funzione che non va piu'.
ALERT_STATES = ("alarm", "stale", "broken", "unapproved", "quarantined")


def section_view(workspace: Path, section: Mapping[str, Any]) -> dict[str, Any] | None:
    """La vista di una sezione che produce dati (una mini app), o ``None``."""
    kind = section.get("kind")
    if kind == "app":
        return app_section_view(workspace, str(section.get("app")), section.get("params") or {})
    return None


def alert_probe(workspace: Path) -> Callable[[Mapping[str, Any]], bool]:
    """Se una sezione mini app deve accendere l'angolo rosso della sua scheda."""

    def probe(section: Mapping[str, Any]) -> bool:
        view = section_view(workspace, section)
        return bool(view) and view.get("state") in ALERT_STATES

    return probe


def journal_note(project_root: Path, text: str, *, photo: str | None = None,
                 timezone_name: str | None = None) -> str:
    """Scrive la riga ``[said]`` di una nota appena aggiunta; ne restituisce il riferimento.

    La nota resta sulla scheda come l'hai scritta; la riga è quel che Dream
    legge alla chiusura. Il riferimento (``raw/journal/AAAAMMGG.md:<riga>``)
    dice alla scheda quando la nota è entrata nella wiki.

    Con *photo* è la nota scritta su una foto, e la riga finisce con
    ``(photo: raw/photos/…)``: lo stesso in ogni lingua, perché chi la legge
    la riconosce dalla forma e non dalle parole.
    """
    from jenny.agent.tools.journal import SAID_MARKER, append_journal_line
    from jenny.utils.clock import local_now

    stamp = local_now(timezone_name)
    line = " ".join(text.split())[:500]
    if photo:
        line = f"{line} (photo: {photo})"
    page, number = append_journal_line(project_root, stamp, f"{SAID_MARKER} {line}")
    return f"{page.relative_to(project_root).as_posix()}:{number}"

