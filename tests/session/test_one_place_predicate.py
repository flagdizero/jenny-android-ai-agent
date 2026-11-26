"""«Dove sono» ha una risposta sola: ``session/places.py``.

Prima c'erano due predicati che non coincidevano — la cartella
(``is_wiki_root`` sul recinto del turno) e la chiave (``is_project_session_key``)
— e ogni pezzo sceglieva il suo: da lì una Jenny «dentro» diversa da quella
«fuori». Questo test tiene l'elenco di chi li chiama ancora.

Due elenchi per predicato:

- ``KEEPS``: chi fa una domanda diversa da «in che posto è questo turno» — se
  una cartella nominata è un quaderno, di che tipo è una chiave letta da un
  disco o da un client. Restano.
- ``PENDING``: chi decide ancora il comportamento dal predicato, con la tappa in
  cui passa a ``Place``. **Si accorcia soltanto**: un file che non chiama più il
  predicato va tolto da qui, e uno nuovo non ci entra.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "jenny"

FOLDER = "is_wiki_root"
KEY = "is_project_session_key"
PERSONAL_KEY = "is_personal_session_key"
TURN_ROOT = "current_notebook_root"

KEEPS: dict[str, set[str]] = {
    FOLDER: {
        "session/places.py",          # Place.exists
        "utils/wiki_paths.py",        # la definizione e la scoperta dei quaderni
        "webui/commands.py",          # una cartella nominata da un client
        "webui/project_create.py",
        "webui/project_delete.py",
        "webui/project_rename.py",
        "webui/board_commands.py",
        "webui/file_preview.py",
    },
    KEY: {
        "session/places.py",
        "security/workspace_access.py",  # dalla chiave allo scope, che porta il posto
        "plan/place.py",
        "runtime/container.py",       # rinomina di un quaderno: due chiavi
        "runtime/delivery.py",        # l'etichetta di una consegna
        "runtime/notifier.py",
        "webui/workspaces.py",
        "webui/ws_http.py",
    },
    PERSONAL_KEY: set(),
    TURN_ROOT: set(),
}

PENDING: dict[str, dict[str, int]] = {
    FOLDER: {
        "agent/tools/journal.py": 2,
        "agent/loop.py": 2,
        "agent/subagent_prompt.py": 3,
        "agent/context.py": 3,
        "agent/gardener.py": 4,
        "apps/storage.py": 2,
        "board/cron_link.py": 2,
        "security/workspace_access.py": 2,   # current_notebook_root
    },
    KEY: {
        "agent/tools/app_tool.py": 2,
        "agent/tools/board.py": 2,
        "agent/tools/cron.py": 2,
        "agent/tools/notebook.py": 2,
        "agent/tools/python_exec.py": 2,
        "agent/tools/spawn.py": 2,
        "agent/loop.py": 2,
        "agent/loop_plan.py": 2,
        "apps/storage.py": 2,
        "command/builtin.py": 2,
        "command/scope.py": 2,
        "plan/driver.py": 2,
        "agent/context.py": 3,
        "agent/memory.py": 4,
        "agent/autocompact.py": 4,
        "agent/consolidator.py": 4,
    },
    PERSONAL_KEY: {
        "agent/tools/app_tool.py": 2,
        "agent/tools/peer.py": 2,
        "agent/tools/spawn.py": 2,
        "agent/loop.py": 2,
        "agent/context.py": 3,
        "agent/memory.py": 4,
    },
    TURN_ROOT: {
        "agent/tools/app_tool.py": 2,
        "agent/tools/board.py": 2,
        "agent/tools/cron.py": 2,
        "agent/tools/journal.py": 2,
        "agent/tools/notebook.py": 2,
        "apps/permissions.py": 2,
    },
}


def _callers(name: str) -> set[str]:
    found: set[str] = set()
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(("skills/", "templates/")):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if called == name:
                found.add(rel)
                break
    return found


@pytest.mark.parametrize("name", sorted(KEEPS))
def test_nobody_new_decides_where_it_is_by_itself(name: str) -> None:
    known = KEEPS[name] | set(PENDING[name])
    strangers = _callers(name) - known

    assert not strangers, (
        f"{sorted(strangers)} call {name}(): to know where a turn is, ask "
        "security.workspace_access.current_place() or session.places.place_of_session(); "
        "if the question is a different one, add the file to KEEPS with the reason"
    )


@pytest.mark.parametrize("name", sorted(PENDING))
def test_the_pending_list_only_shrinks(name: str) -> None:
    done = set(PENDING[name]) - _callers(name)

    assert not done, f"{sorted(done)} no longer call {name}(): remove them from PENDING"


@pytest.mark.parametrize("name", sorted(KEEPS))
def test_the_keeps_list_names_real_callers(name: str) -> None:
    gone = KEEPS[name] - _callers(name)

    assert not gone, f"{sorted(gone)} no longer call {name}(): remove them from KEEPS"
