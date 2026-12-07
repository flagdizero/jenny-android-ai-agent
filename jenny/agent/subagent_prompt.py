"""Il prompt di sistema di un aiutante e il suo tetto di iterazioni.

Cosa si dice a un aiutante prima che cominci, e per quanti giri può andare.

Un pezzo di :class:`jenny.agent.subagent.SubagentManager` (mixin): il testo dei
metodi è quello di prima, spostato qui per responsabilità.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from loguru import logger

from jenny.agent.agent_types import AgentType, HelperChoices, helper_choices
from jenny.security.workspace_access import WorkspaceScope, current_workspace_scope
from jenny.utils.prompt_templates import render_template

if TYPE_CHECKING:
    from typing import Any


class PromptMixin:
    """Cosa si dice a un aiutante prima che cominci, e per quanti giri può andare.

    Mixin di ``SubagentManager``.
    """

    if TYPE_CHECKING:
        # Contratto host↔mixin (solo per il type-checker; nessun effetto a
        # runtime): gli attributi di ``SubagentManager`` e i metodi degli
        # altri pezzi che questi metodi usano.
        disabled_skills: Any
        max_iterations: Any
        _helper_settings_provider: Any
        workspace: Path


    def _helper_choices(self, agent_type: AgentType) -> HelperChoices:
        """Le scelte dell'utente per *agent_type*, lette adesso.

        Dal provider iniettato e non da una copia presa all'avvio, come la
        config dei tool (``_live_tools_config``): una scelta fatta nelle
        impostazioni vale dal prossimo aiutante, senza riavvio. Config
        illeggibile: nessuna scelta, cioè il comportamento di sempre.
        """
        helpers = None
        provider = getattr(self, "_helper_settings_provider", None)
        if provider is not None:
            try:
                helpers = provider()
            except Exception as exc:
                logger.warning("Could not read the helper settings, using none: {}", exc)
        return helper_choices(agent_type, helpers)

    def _type_max_iterations(
        self, agent_type: AgentType, choices: HelperChoices | None = None,
    ) -> int:
        """Tetto di iterazioni effettivo per un tipo.

        Il valore del tipo puo solo STRINGERE quello configurato, mai allargarlo.
        Quello configurato e la scelta dell'utente per gli aiutanti (il mestiere,
        o «per tutti»); finche non ne fa una resta ``max_tool_iterations``, il
        tetto di Jenny, come prima che le due cose fossero separate.
        """
        choices = choices if choices is not None else self._helper_choices(agent_type)
        configured = choices.max_iterations or self.max_iterations
        if agent_type.max_iterations is None:
            return configured
        return min(agent_type.max_iterations, configured)

    def _run_max_iterations(
        self, agent_type: AgentType, steps: int | None,
        choices: HelperChoices | None = None,
    ) -> int:
        """I passi di un lavoro: quelli chiesti allo spawn, la scelta dell'utente,
        o il default del tipo.

        Mai oltre il tetto (:meth:`_type_max_iterations`): ``steps`` stringe, non
        allarga.
        """
        choices = choices if choices is not None else self._helper_choices(agent_type)
        ceiling = self._type_max_iterations(agent_type, choices)
        wanted = steps or choices.max_iterations or agent_type.default_iterations
        return min(wanted, ceiling) if wanted else ceiling

    def _build_subagent_prompt(
        self,
        workspace: Path | None = None,
        agent_type: AgentType | None = None,
        *,
        workspace_scope: WorkspaceScope | None = None,
        tool_names: list[str] | None = None,
        max_iterations: int | None = None,
    ) -> str:
        """Build a focused system prompt for the subagent.

        *tool_names* sono gli strumenti del subagent: i template dicono solo
        cio' che vale per chi li ha (``has``), come nel prompt principale.

        Il prompt di ruolo del tipo viene *composto* dentro il template base, non
        duplicato: la parte condivisa (contenuto non fidato, workspace, skills)
        resta in un solo file.

        ``workspace_scope`` e' lo scope della **spec**, cioe' quello che il run
        legherà davvero (v. ``_run_subagent``). Va passato, non dedotto
        dall'ambiente: questo metodo viene chiamato FUORI dal blocco
        ``enter_workspace_scope``, e su ``restart`` / ``send`` /
        ``_resume_lineage`` l'ambiente e' il turno del chiamante, non la spec —
        cosi' rilanciare una spec scrivibile da dentro un turno in sola lettura
        dava un prompt che diceva "non puoi scrivere" a un subagent che poteva.
        """
        from jenny.agent.context import ContextBuilder
        from jenny.agent.skills import SkillsLoader
        from jenny.config.paths import get_output_path

        time_ctx = ContextBuilder._build_runtime_context(None, None)
        root = workspace or self.workspace
        # Lo scope che il run legherà. Vedi la docstring per il perche' il
        # fallback all'ambiente e' corretto e non un ripiego.
        bound_scope = (
            workspace_scope if workspace_scope is not None else current_workspace_scope()
        )
        # Le skill stanno nell'installazione, non nella cartella del posto: con
        # ``root`` un aiutante lanciato in un quaderno cercava ``<quaderno>/skills``,
        # che non esiste, e riceveva un elenco vuoto. (Lo stesso errore, per
        # Jenny, è corretto in ``ContextBuilder``.)
        builder = ContextBuilder(self.workspace)
        place = builder._turn_place(root, None)
        notebook = place if place is not None and place.is_notebook else None
        # Lanciato da un quaderno, l'aiutante vede anche le capacità di quel quaderno.
        skills_summary = SkillsLoader(
            self.workspace,
            disabled_skills=self.disabled_skills,
            place_root=notebook.root if notebook is not None else None,
        ).build_skills_summary()
        has = ContextBuilder._tool_predicate(tool_names)
        # Le app, come le vede Jenny da quel posto: un aiutante che ha ``use_app``
        # (``subagent_toolbox._add_app_tools``) deve sapere quali ci sono e che i
        # loro dati passano solo da lì, o ne apre i file a mano (02/12/2026).
        apps_section = ""
        if tool_names and "use_app" in tool_names:
            from jenny.apps.summary import build_apps_summary

            summary = build_apps_summary(
                self.workspace, notebook_root=notebook.root if notebook is not None else None)
            if summary:
                apps_section = render_template("agent/apps_section.md", strip=True,
                                               apps_summary=summary, has=has)
        return render_template(
            "agent/subagent_system.md",
            has=has,
            apps_section=apps_section,
            time_ctx=time_ctx,
            workspace=str(root),
            # Assoluto come ``workspace`` qui accanto: il subagent scrive con
            # ``write_file``, e un path relativo lo lascerebbe a indovinare
            # rispetto a cosa — la radice che il prompt gli vieta di sporcare.
            # ``create=False``: qui il prompt la nomina soltanto, la directory
            # la crea ``sync_workspace_templates`` una volta per avvio.
            output_dir=str(get_output_path(root)),
            # Un aiutante lanciato su un quaderno riceve la cartella del quaderno,
            # e le regole del workspace (``output/``, i documenti alla radice) lì
            # sono false: è così che il 21/08 un file di prova è finito in
            # ``wikis/<nome>/output/``. Il posto si riconosce dalla cartella,
            # perché qui la chiave di sessione non arriva; ``agent/place.md`` è lo
            # stesso file che legge l'agente principale, incluso e non ricopiato.
            #
            # Fuori da un quaderno un aiutante resta con le regole del workspace:
            # lavora per la chat principale, ma non ha una conversazione da cui
            # tenere note né una bacheca da guardare.
            project=notebook is not None,
            # Tenere quel che l'utente dice non è cosa sua: non ha un utente, e
            # quel che scopre va in ``raw/research/`` e in una pagina.
            capture=False,
            # Il paragrafo sulla ricerca durante un piano è per chi lancia
            # aiutanti: un aiutante non ne lancia (``has('spawn')`` è falso).
            # Falso, e dichiarato: il test «ogni variabile è alimentata» lo pretende.
            plan_running=False,
            # Le variabili del blocco del posto, dagli stessi lettori del prompt
            # principale e non da una copia (``ContextBuilder._place_block_vars``).
            # Senza una conversazione non c'è niente da tenere fermo: si legge
            # dal disco.
            **(builder._place_block_vars(notebook) if notebook is not None else {}),
            # **L'esecuzione eredita lo scope, la conoscenza no.** Visto sul
            # telefono il 22/08: in sola lettura l'agente principale sapeva di
            # non poter scrivere, ha delegato, e il subagent ha pianificato e
            # scritto sei file — tutti rifiutati dal cancello. Il confine ha
            # tenuto, il lavoro e' stato buttato. Lo stesso file che legge
            # l'agente principale, incluso e non ricopiato.
            #
            # Lo scope della spec vince sull'ambiente perche' e' quello che il
            # run lega (``enter_workspace_scope(spec.workspace_scope)``). Il
            # fallback all'ambiente non e' un ripiego: con ``workspace_scope``
            # a ``None`` quel ``with`` e' un no-op, quindi lo scope legato *e'*
            # l'ambiente — e allora e' l'ambiente a dover parlare.
            readonly=not (bound_scope is None or bound_scope.writable),
            # Il budget di chiamate del tipo, quello che il run usera davvero: un
            # aiutante che non sa di averne uno si ferma a meta di una lettura.
            max_iterations=max_iterations or (
                self._run_max_iterations(agent_type, None)
                if agent_type is not None else self.max_iterations
            ),
            skills_summary=skills_summary or "",
            role_section=self._render_role_section(agent_type, install_path=self.workspace),
        )

    @staticmethod
    def _render_role_section(agent_type: AgentType | None, *,
                             install_path: Path | None = None) -> str:
        """Rende il prompt di ruolo del tipo, o stringa vuota se non c'e.

        Un template mancante non deve uccidere il subagent: un workspace
        sincronizzato da una versione precedente puo non avere ancora il file, e
        girare senza la sezione di ruolo e infinitamente meglio che non girare.
        """
        if agent_type is None:
            return ""
        try:
            # ``install_path``: la radice dell'installazione, perche' un subagent
            # in un quaderno lavora nella cartella del progetto e un percorso
            # relativo (``skills/…``) non ci arriva.
            return render_template(agent_type.prompt_template, strip=True,
                                   install_path=str(install_path or ""))
        except Exception as e:  # noqa: BLE001 — vedi docstring
            logger.warning(
                "Agent type prompt {} unavailable ({}); running without role section",
                agent_type.prompt_template, e,
            )
            return ""
