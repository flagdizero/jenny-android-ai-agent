"""Due pezzi da prova, fatti in memoria: una skill gratis e un'app generale.

I pezzi di ``tests/store/pieces`` sono tutti di quaderno (il Viaggio e il corso), ma i
test della bottega hanno bisogno anche di una skill generale e di un'app che si installa
fuori da un quaderno. Non stanno in ``tests/store/pieces`` perche' non sono pezzi veri.
"""

from __future__ import annotations

import json

from jenny.store.package import Package, read_files, write_zip

SKILL_ID = "jenny.prova-skill"
APP_ID = "jenny.prova-app"

_COVER = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 9">'
          b'<rect width="16" height="9" fill="#3b2f80"/></svg>')
# L'icona quadrata dell'app (``listing/icon.svg``): la skill non ne ha una.
ICON = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
        b'<rect width="16" height="16" fill="#f5a700"/></svg>')


def _meta(pkg_id: str, kind: str, title: str, summary: str) -> bytes:
    return json.dumps({
        "id": pkg_id, "kind": kind, "version": "1.0",
        "title": {"it": title, "en": title},
        "summary": {"it": summary, "en": summary},
    }).encode("utf-8")


def _skill() -> Package:
    return read_files({
        "package.json": _meta(SKILL_ID, "skill", "Practice interview",
                              "Jenny plays a recruiter, then says how it went."),
        "payload/SKILL.md": (b"---\nname: prova-skill\n"
                             b"description: Mock job interview for tests.\n---\n\n"
                             b"# Mock interview\n\nAsk one question at a time.\n"),
        "listing/cover.svg": _COVER,
    })


def _app() -> Package:
    return read_files({
        "package.json": _meta(APP_ID, "app", "Expense list",
                              "Note who paid for what."),
        "payload/app.json": json.dumps({
            "format": 3, "name": "Expense list", "description": "Notes expenses.",
            "icon": "ti-receipt",
        }).encode("utf-8"),
        "payload/app/index.html": b"<!DOCTYPE html><html><body><main></main></body></html>\n",
        "listing/cover.svg": _COVER,
        "listing/icon.svg": ICON,
    })


def samples() -> tuple[Package, ...]:
    return (_skill(), _app())


def sample_zips() -> list[bytes]:
    return [write_zip(p) for p in samples()]
