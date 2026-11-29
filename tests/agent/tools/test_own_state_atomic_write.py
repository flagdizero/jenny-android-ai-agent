"""I tre file di Jenny si riscrivono in modo atomico, anche dagli strumenti di file.

Il percorso per voci (``MemoryEntryTool._commit``) passa da ``atomic_write``;
``edit_file`` e ``apply_patch`` di loro scrivono con un troncamento seguito da una
write, e chi li monta per riscrivere MEMORY.md / SOUL.md / USER.md deve avere la
stessa garanzia. Su Android il processo muore quando vuole, e quel che resta è un
file *visibile* mezzo scritto — che si legge come integro.

Il discriminante è ``extra_write_allowed_files``: un tool costruito con una
allowlist di file esatti esiste solo per riscrivere stato di Jenny. I file
dell'utente restano scritti in posto, ed è deliberato: rimpiazzare l'inode
cambierebbe permessi e hardlink.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.agent.memory import MemoryStore
from jenny.agent.tools.apply_patch import ApplyPatchTool
from jenny.agent.tools.file_state import FileStates
from jenny.agent.tools.filesystem import EditFileTool, WriteFileTool
from jenny.agent.tools.registry import ToolRegistry


@pytest.fixture()
def atomic_spy(monkeypatch):
    """Registra i path passati ad ``atomic_write``, lasciando avvenire la scrittura."""
    import jenny.agent.tools.filesystem as fs_module
    from jenny.utils.path import atomic_write as real_atomic_write

    seen: list[Path] = []

    def spy(path, content, **kwargs):
        seen.append(Path(path))
        return real_atomic_write(path, content, **kwargs)

    # Il punto di patch è il binding del modulo che scrive, non
    # ``jenny.utils.path``: ``filesystem.py`` importa il nome a import-time, e
    # ``apply_patch`` scrive tramite ``_FsTool._commit_write``, cioè lo stesso
    # binding. È anche la convenzione del resto della suite
    # (``jenny.agent.skills.atomic_write``, ``jenny.webui.wiki.atomic_write``).
    monkeypatch.setattr(fs_module, "atomic_write", spy)
    return seen


@pytest.fixture()
def own(tmp_path):
    """I tool di file montati per riscrivere lo stato di Jenny: ``skills/`` come
    cartella, e i tre file come allowlist di file esatti."""
    store = MemoryStore(tmp_path)
    for target in (store.memory_file, store.soul_file, store.user_file):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("- fatto vecchio\n", encoding="utf-8")
    # Radice e allowlist nella stessa forma risolta: il guard anti-symlink
    # confronta il percorso logico con quello risolto.
    workspace = tmp_path.resolve()
    skills_dir = workspace / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    tools = ToolRegistry()
    file_states = FileStates()
    for tool in (EditFileTool, ApplyPatchTool):
        tools.register(tool(
            workspace=workspace,
            allowed_dir=skills_dir,
            extra_write_allowed_files=[
                store.memory_file.resolve(), store.soul_file.resolve(), store.user_file.resolve(),
            ],
            file_states=file_states,
        ))
    return store, tools


def _own_files(store: MemoryStore) -> list[Path]:
    return [store.memory_file, store.soul_file, store.user_file]


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["memory_file", "soul_file", "user_file"])
async def test_edit_file_writes_jennys_own_files_atomically(own, atomic_spy, which):
    store, tools = own
    target = getattr(store, which)

    result = await tools.get("edit_file").execute(
        path=str(target), old_text="fatto vecchio", new_text="fatto nuovo",
    )

    assert "Successfully edited" in result, result
    assert target.read_text(encoding="utf-8") == "- fatto nuovo\n"
    assert target.resolve() in [p.resolve() for p in atomic_spy]


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["memory_file", "soul_file", "user_file"])
async def test_apply_patch_writes_jennys_own_files_atomically(own, atomic_spy, which):
    store, tools = own
    target = getattr(store, which)

    result = await tools.get("apply_patch").execute(
        edits=[{
            "path": str(target),
            "action": "replace",
            "old_text": "fatto vecchio",
            "new_text": "fatto nuovo",
        }],
    )

    assert "Patch applied" in result, result
    assert target.read_text(encoding="utf-8") == "- fatto nuovo\n"
    assert target.resolve() in [p.resolve() for p in atomic_spy]


@pytest.mark.asyncio
async def test_apply_patch_covers_all_three_in_one_call(own, atomic_spy):
    """Una patch multi-file non deve lasciarne fuori nessuno."""
    store, tools = own

    result = await tools.get("apply_patch").execute(
        edits=[
            {
                "path": str(target),
                "action": "replace",
                "old_text": "fatto vecchio",
                "new_text": "fatto nuovo",
            }
            for target in _own_files(store)
        ],
    )

    assert "Patch applied" in result, result
    written = {p.resolve() for p in atomic_spy}
    assert {p.resolve() for p in _own_files(store)} <= written


class TestUserFilesStayInPlace:
    """L'eccezione voluta: i file dell'utente non diventano atomici."""

    @pytest.mark.asyncio
    async def test_write_file_on_a_user_file_is_not_atomic(self, tmp_path, atomic_spy):
        tool = WriteFileTool(workspace=tmp_path, allowed_dir=tmp_path)
        target = tmp_path / "note.txt"

        result = await tool.execute(path=str(target), content="ciao")

        assert "Successfully wrote" in result, result
        assert target.read_text(encoding="utf-8") == "ciao"
        assert atomic_spy == []

    @pytest.mark.asyncio
    async def test_edit_file_on_a_user_file_keeps_the_inode(self, tmp_path, atomic_spy):
        tool = EditFileTool(workspace=tmp_path, allowed_dir=tmp_path)
        target = tmp_path / "note.txt"
        target.write_text("prima\n", encoding="utf-8")
        inode = target.stat().st_ino

        result = await tool.execute(path=str(target), old_text="prima", new_text="dopo")

        assert "Successfully edited" in result, result
        assert target.read_text(encoding="utf-8") == "dopo\n"
        assert target.stat().st_ino == inode
        assert atomic_spy == []

    @pytest.mark.asyncio
    async def test_apply_patch_on_a_user_file_keeps_the_inode(self, tmp_path, atomic_spy):
        tool = ApplyPatchTool(workspace=tmp_path, allowed_dir=tmp_path)
        target = tmp_path / "note.txt"
        target.write_text("prima\n", encoding="utf-8")
        inode = target.stat().st_ino

        result = await tool.execute(edits=[{
            "path": str(target),
            "action": "replace",
            "old_text": "prima",
            "new_text": "dopo",
        }])

        assert "Patch applied" in result, result
        assert target.read_text(encoding="utf-8") == "dopo\n"
        assert target.stat().st_ino == inode
        assert atomic_spy == []

    @pytest.mark.asyncio
    async def test_a_user_file_next_to_the_allowlist_stays_in_place(
        self, own, atomic_spy, tmp_path
    ):
        """Solo i file *esatti* della allowlist, non i loro vicini.

        Lo stesso tool scrive anche sotto ``skills/``: quelle sono skill dell'utente
        e non devono cambiare inode solo perché il tool ha una allowlist.
        """
        _store, tools = own
        skill = tmp_path / "skills" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text("prima\n", encoding="utf-8")
        inode = skill.stat().st_ino

        result = await tools.get("edit_file").execute(
            path=str(skill), old_text="prima", new_text="dopo",
        )

        assert "Successfully edited" in result, result
        assert skill.stat().st_ino == inode
        assert atomic_spy == []
