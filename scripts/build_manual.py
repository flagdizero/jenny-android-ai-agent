#!/usr/bin/env python3
"""Genera il manuale che Jenny legge su se stessa (``jenny/manual/guide/``) da ``docs/``.

Le pagine sono le stesse del sito (``docs/start``, ``using``, ``reference``,
``internals``; ``contribute`` no: è per chi scrive codice, non per chi deve
capire un guasto), riscritte per essere lette da un modello col tool ``debug``:

- in testa un frontmatter con ``title`` e ``source``;
- un link a un'altra pagina del manuale diventa ``(page sezione/nome#ancora)``, col
  nome con cui ``debug action=manual`` la apre (non ``[[...]]``: le pagine della wiki
  lo usano già, e gli esempi delle pagine lo mostrano); uno a un file fuori dal manuale
  resta come testo con il percorso fra apici inversi; le immagini restano col
  loro testo alternativo;
- una riga che nomina il pacchetto delle estensioni salta: il manuale è dentro
  ``jenny/``, e la build senza estensioni non deve nominarle
  (``tests/test_extensions.py``).

Più ``jenny/manual/index.md``, una riga per pagina, che è anche l'elenco che il
tool legge (sul telefono una cartella del pacchetto non si elenca).

Il risultato **si committa**; ``tests/manual/test_manual_in_sync.py`` fallisce
quando è vecchio rispetto a ``docs/``. Si rigenera con::

    python3 scripts/build_manual.py
"""

from __future__ import annotations

import posixpath
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SECTIONS = ("start", "using", "reference", "internals")
OUT = ROOT / "jenny" / "manual"
GUIDE = "guide"
MAPS = "maps"
#: Le righe che nominano questo saltano (vedi la docstring).
SKIP_LINES_NAMING = ("jenny_extensions",)

_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_FENCE = re.compile(r"^\s*(```|~~~)")

INDEX_HEAD = """\
# Jenny's manual

Everything about how Jenny works, for Jenny to read when something did not work or
when the user asks how something works. Open a page with
`debug action=manual pattern=<page>` (for example `using/scheduling`); search every
page with `debug action=manual pattern=<words>`.

Start from the failure maps when something broke: each says where the state of one
part of Jenny lives, which lines to look for in the logs, and what to tell the user.
The guide pages are the user documentation and the internals.
"""


def page_name(section: str, path: Path) -> str:
    return f"{section}/{path.stem}"


def _title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def _rewrite_link(match: re.Match[str], here: str) -> str:
    label, target = match.group(1), match.group(2)
    if re.match(r"^[a-z]+:", target) or target.startswith("#"):
        if target.startswith("#"):
            return f"{label} (page {here}{target})"
        return match.group(0)
    path, _sep, anchor = target.partition("#")
    resolved = posixpath.normpath(posixpath.join("docs", here.split("/")[0], path))
    parts = resolved.split("/")
    if (
        len(parts) == 3 and parts[0] == "docs" and parts[1] in SECTIONS
        and parts[2].endswith(".md")
    ):
        name = f"{parts[1]}/{parts[2][:-3]}"
        return f"{label} (page {name}{'#' + anchor if anchor else ''})"
    shown = resolved[len("docs/"):] if resolved.startswith("docs/") else resolved
    while shown.startswith("../"):
        shown = shown[3:]
    return f"{label} (`{shown}`)"


def convert(text: str, section: str, path: Path) -> str:
    here = page_name(section, path)
    out: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if any(word in line for word in SKIP_LINES_NAMING):
            continue
        if not in_fence:
            line = _IMAGE.sub(lambda m: f"[image: {m.group(1)}]" if m.group(1) else "", line)
            line = _LINK.sub(lambda m: _rewrite_link(m, here), line)
        out.append(line)
    title = _title(text, path.stem)
    head = f"---\ntitle: {title}\nsource: docs/{section}/{path.name}\n---\n\n"
    return head + "\n".join(out).rstrip() + "\n"


def build() -> dict[str, str]:
    """``percorso sotto jenny/manual`` → contenuto, per tutto quel che è generato."""
    files: dict[str, str] = {}
    index_rows: dict[str, list[str]] = {}
    for section in SECTIONS:
        rows = index_rows.setdefault(section, [])
        for path in sorted((DOCS / section).glob("*.md")):
            text = path.read_text(encoding="utf-8")
            files[f"{GUIDE}/{section}/{path.name}"] = convert(text, section, path)
            rows.append(f"- {page_name(section, path)} — {_title(text, path.stem)}")
    maps = sorted((OUT / MAPS).glob("*.md"))
    lines = [INDEX_HEAD, "## Failure maps", ""]
    for path in maps:
        text = path.read_text(encoding="utf-8")
        lines.append(f"- {MAPS}/{path.stem} — {_title(text, path.stem)}")
    for section in SECTIONS:
        lines += ["", f"## {section.capitalize()}", "", *index_rows[section]]
    files["index.md"] = "\n".join(lines).rstrip() + "\n"
    return files


def write(files: dict[str, str]) -> list[str]:
    """Scrive i file generati e toglie quelli che non lo sono più. Torna i cambiati."""
    changed: list[str] = []
    guide = OUT / GUIDE
    keep = {OUT / rel for rel in files}
    for old in sorted(guide.rglob("*.md")) if guide.exists() else []:
        if old not in keep:
            old.unlink()
            changed.append(str(old.relative_to(OUT)))
    for rel, text in files.items():
        target = OUT / rel
        if target.exists() and target.read_text(encoding="utf-8") == text:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        changed.append(rel)
    return changed


def main() -> int:
    changed = write(build())
    for rel in changed:
        print(f"updated jenny/manual/{rel}")
    if not changed:
        print("jenny/manual is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
