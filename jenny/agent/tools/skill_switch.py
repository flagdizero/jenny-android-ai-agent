"""Tool ``skill``: Jenny spegne e riaccende una skill quando l'utente lo chiede.

Il difetto che chiude. Senza uno strumento, a «spegni questa skill» il modello
rispondeva «spenta» dopo aver scritto una regola nel posto («non usarla più»):
la skill restava accesa, nell'elenco di ``/skill`` e nel prompt di ogni altra
conversazione. Misurato il 04/12/2026 con una skill di prova.

Due posti, perché le skill sono di due specie:

* una skill dell'utente (scritta da lui o installata) si spegne **nel suo
  file**, con ``disabled: true`` nel frontmatter — lo stesso segno che scrive
  ``webui.skills_api.update_workspace_skill``, così chi la mostra con un
  interruttore la trova nello stato giusto. La scrittura passa dal registro
  dell'annulla;
* una skill che viene con l'app è ri-estratta a ogni avvio, e un segno nel suo
  file sparirebbe senza dirlo: va in ``agents.defaults.disabledSkills`` di
  ``config.json``, e nell'insieme vivo del loader, che altrimenti lo leggerebbe
  solo al prossimo avvio. La configurazione non è nel registro: lo strumento lo
  dichiara (``outside_undo``).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from jenny.agent.skills import SkillFrontmatterError, SkillsLoader
from jenny.agent.tools.base import Tool, tool_parameters
from jenny.agent.tools.schema import BooleanSchema, StringSchema, tool_parameters_schema
from jenny.config import store as config_store
from jenny.security.actions import Action
from jenny.security.subagent_policy import journal_touch
from jenny.security.workspace_access import READONLY_TOOL_REFUSAL, current_turn_is_readonly
from jenny.utils.android_assets import bundled_skill_names


@tool_parameters(
    tool_parameters_schema(
        name=StringSchema(
            "The skill's name, exactly as it appears in the skills list (its folder name)."
        ),
        on=BooleanSchema(
            description="false turns the skill off, true turns it back on.",
        ),
        required=["name", "on"],
    )
)
class SkillSwitchTool(Tool):
    """Spegne o riaccende una skill, per tutte le conversazioni."""

    _scopes = {"core", "orchestrator"}

    def __init__(
        self,
        workspace: str | Path,
        live: SkillsLoader | None = None,
        subagent_manager: Any | None = None,
    ) -> None:
        self._workspace = Path(workspace)
        self._live = live
        self._subagents = subagent_manager

    @classmethod
    def create(cls, ctx: Any) -> Tool:
        return cls(ctx.workspace, live=ctx.skills, subagent_manager=ctx.subagent_manager)

    @property
    def name(self) -> str:
        return "skill"

    @property
    def description(self) -> str:
        return (
            "Turn a skill off or back on, when the user asks. A skill that is off leaves "
            "the skills list of every conversation and of the helpers, and stays on the "
            "phone: nothing is deleted. This is the only way to turn a skill off — a note "
            "or a rule saying «do not use it» does not do it."
        )

    def outside_undo(self, params: dict[str, Any]) -> dict[str, str] | None:
        """Una skill dell'app si spegne nella configurazione, che non è nel registro."""
        name = params.get("name")
        if isinstance(name, str) and name.strip() in bundled_skill_names():
            return {"what": "settings", "label": f"skill {name.strip()}"}
        return None

    async def to_moderate(self, params: dict[str, Any]) -> list[Action]:
        found = self.outside_undo(params)
        if not found:
            return []
        state = "on" if params.get("on") else "off"
        return [Action(tool=self.name, kind="settings", target=str(found["label"]),
                       detail=f"{found['label']} {state}", label=str(found["label"]))]

    async def execute(self, name: Any = None, on: Any = None, **_kwargs: Any) -> str:
        if current_turn_is_readonly():
            return READONLY_TOOL_REFUSAL
        if not isinstance(name, str) or not name.strip():
            return "Error: name is required: the skill's name as the skills list shows it."
        if not isinstance(on, bool):
            return "Error: on must be true or false."
        name = name.strip()
        path = self._workspace / "skills" / name / "SKILL.md"
        # Il nome diventa un percorso: solo una cartella di ``skills/``, scritta
        # com'è sul disco (dove il disco non distingue le maiuscole, «Orto» non
        # è ``orto``: è un nome che l'elenco delle skill non ha).
        if not self._is_skill_folder(name) or not path.is_file():
            known = sorted(
                entry["name"]
                for entry in SkillsLoader(self._workspace).list_skills(
                    filter_unavailable=False, include_disabled=True
                )
            )
            return f"Error: there is no skill named '{name}'. Skills: {', '.join(known) or 'none'}."

        if name in bundled_skill_names():
            await self._switch_bundled(name, on)
        else:
            journal_touch(path)
            try:
                await asyncio.to_thread(
                    SkillsLoader(self._workspace).update_skill, name, disabled=not on
                )
            except SkillFrontmatterError:
                return (
                    f"Error: the frontmatter of skills/{name}/SKILL.md cannot be read as "
                    "YAML, so the switch cannot be written and the file was left as it is. "
                    "Fix the frontmatter first (a value that contains ': ' needs quotes), "
                    "then call this again."
                )
        if on:
            return f"The skill '{name}' is on again."
        return f"The skill '{name}' is off. It stays on the phone; it can be turned back on."

    def _is_skill_folder(self, name: str) -> bool:
        try:
            return any(entry.name == name for entry in (self._workspace / "skills").iterdir())
        except OSError:
            return False

    async def _switch_bundled(self, name: str, on: bool) -> None:
        def apply(config: Any) -> bool | None:
            listed = config.agents.defaults.disabled_skills
            if on and name in listed:
                listed.remove(name)
            elif not on and name not in listed:
                listed.append(name)
            else:
                return False
            return None

        await config_store.mutate(apply)
        # Gli insiemi vivi: quello del prompt di Jenny e quello degli aiutanti.
        targets = [
            getattr(self._live, "disabled_skills", None),
            getattr(self._subagents, "disabled_skills", None),
        ]
        for target in targets:
            if isinstance(target, set):
                target.discard(name) if on else target.add(name)


# Registrazione esplicita: il ToolLoader legge questa lista. Il modulo va anche
# aggiunto a ``_HARDCODED_TOOL_MODULES`` in ``loader.py``.
TOOLS = [SkillSwitchTool]
