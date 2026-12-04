"""Test della logica pura di ``jenny.webui.skills_api``.

La modifica di una skill del workspace su ``tmp_path``, e il rifiuto di quelle
che vengono con l'app.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from jenny.webui.skills_api import update_workspace_skill


def _write_skill(
    skills_dir: Path,
    name: str,
    *,
    description: str | None = "una descrizione",
    body: str = "Corpo della skill.\n",
    extra_frontmatter: str = "",
) -> Path:
    """Crea ``<skills_dir>/<name>/SKILL.md`` con frontmatter opzionale."""
    skill_dir = skills_dir / name
    skill_dir.mkdir(parents=True)
    skill_file = skill_dir / "SKILL.md"
    if description is None and not extra_frontmatter:
        # Nessun frontmatter: file markdown puro.
        skill_file.write_text(body, encoding="utf-8")
        return skill_file
    lines = ["---"]
    if description is not None:
        lines.append(f'description: "{description}"')
    if extra_frontmatter:
        lines.append(extra_frontmatter)
    lines.append("---")
    skill_file.write_text("\n".join(lines) + "\n" + body, encoding="utf-8")
    return skill_file


@pytest.fixture()
def skills_dir(tmp_path: Path) -> Path:
    d = tmp_path / "skills"
    d.mkdir()
    return d


# -- update_workspace_skill -----------------------------------------------------


def test_update_workspace_skill_updates_description_content_and_disabled(
    tmp_path: Path, skills_dir: Path
) -> None:
    skill_file = _write_skill(skills_dir, "editable", description="vecchia", body="vecchio corpo\n")

    payload = update_workspace_skill(
        tmp_path,
        "editable",
        description="nuova descrizione",
        content="nuovo corpo\n",
        disabled=True,
    )

    assert payload["name"] == "editable"
    assert payload["description"] == "nuova descrizione"
    assert payload["disabled"] is True
    assert payload["source"] == "workspace"

    # Verifica che la modifica sia stata persistita su disco.
    on_disk = skill_file.read_text(encoding="utf-8")
    assert "nuova descrizione" in on_disk
    assert "nuovo corpo" in on_disk


def test_update_workspace_skill_missing_skill_raises_permission_error(tmp_path: Path) -> None:
    # SkillsLoader.is_workspace_skill() usa la stessa condizione di esistenza
    # sia per il controllo "builtin" sia per quello "not found": una skill
    # inesistente risulta quindi non-workspace e solleva PermissionError,
    # non FileNotFoundError (il ramo FileNotFoundError in update_skill pare
    # perciò irraggiungibile con l'implementazione attuale).
    with pytest.raises(PermissionError):
        update_workspace_skill(tmp_path, "does-not-exist", description="x")


# -- le skill che vengono con l'app ---------------------------------------------
#
# Le integrate vivono in ``workspace/skills/`` come quelle dell'utente, e
# ``sync_workspace_templates`` le ri-estrae a ogni avvio sovrascrivendole. Un
# interruttore su di loro varrebbe fino al riavvio: il payload deve dire quali
# sono, e l'API rifiutare di toccarle.


def test_update_payload_carries_bundled_too(tmp_path: Path, skills_dir: Path) -> None:
    """Due costruttori dello stesso dizionario: il campo sta in tutti e due."""
    _write_skill(skills_dir, "mia-skill")

    payload = update_workspace_skill(tmp_path, "mia-skill", disabled=True)

    assert payload["bundled"] is False


def test_update_refuses_a_bundled_skill_without_touching_it(
    tmp_path: Path, skills_dir: Path
) -> None:
    skill_file = _write_skill(skills_dir, "cron", description="Promemoria")
    before = skill_file.read_bytes()

    with pytest.raises(PermissionError):
        update_workspace_skill(tmp_path, "cron", disabled=True)

    assert skill_file.read_bytes() == before
