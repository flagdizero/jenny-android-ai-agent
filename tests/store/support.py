"""Pacchetti di prova per i test della bottega."""

from __future__ import annotations

import io
import json
import stat
import zipfile
from typing import Any

SKILL_MD = (
    "---\nname: interview\ndescription: Runs a mock job interview, then says how it went.\n---\n\n"
    "# Interview\n\nAsk one question at a time.\n"
)
APP_JSON = {
    "format": 3,
    "name": "Trip expenses",
    "description": "Who paid what, and who owes whom.",
    "icon": "ti-wallet",
    "data": {"expenses": {"fields": {"amount": {"type": "number"}}, "ops": ["add", "query"]}},
}


def meta(kind: str, pkg_id: str = "jenny.interview", version: str = "1.0", **extra: Any) -> dict:
    out = {
        "id": pkg_id, "kind": kind, "version": version,
        "title": {"it": "Colloquio", "en": "Interview"},
        "summary": {"it": "Ti intervista.", "en": "It interviews you."},
    }
    out.update(extra)
    return out


def zip_of(files: dict[str, bytes | str], *, symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data if isinstance(data, bytes) else data.encode("utf-8"))
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, "/etc/passwd")
    return buffer.getvalue()


# L'icona quadrata di un'app di prova (``listing/icon.svg``).
ICON_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><rect width="512" height="512"/></svg>'


def skill_zip(**extra: Any) -> bytes:
    files: dict[str, bytes | str] = {
        "package.json": json.dumps(meta("skill", **extra)),
        "payload/SKILL.md": SKILL_MD,
        "listing/cover.svg": '<svg xmlns="http://www.w3.org/2000/svg"/>',
        "bench/patient.md": "an invented patient",
    }
    return zip_of(files)


def app_zip(pkg_id: str = "jenny.expenses", version: str = "1.0", index: str = "<h1>v1</h1>") -> bytes:
    return zip_of({
        "package.json": json.dumps(meta("app", pkg_id=pkg_id, version=version)),
        "payload/app.json": json.dumps(APP_JSON),
        "payload/AGENT.md": "Read the expenses before answering.",
        "payload/app/index.html": index,
        "listing/icon.svg": ICON_SVG,
    })
