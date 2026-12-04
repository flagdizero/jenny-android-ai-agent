"""Le scelte dell'utente per gli aiutanti, per la WebUI: leggerle e scriverle.

«Per tutti» e per mestiere: modello, finestra di contesto, passi, e — solo per
un mestiere — il ragionamento. Stanno in ``agents.defaults.helpers``; chi le
applica a un lavoro è ``agent_types.helper_choices``, che le rilegge dal disco a
ogni aiutante: per questo la rotta non chiede un riavvio e non ricostruisce il
provider.
"""

from __future__ import annotations

from typing import Any

from jenny.agent.agent_types import AGENT_TYPES, helper_choices
from jenny.channels.http_utils import QueryParams, query_first
from jenny.config import store
from jenny.config.schema import Config, HelperChoicesConfig, HelpersConfig

_FIELDS = ("model", "reasoning_effort", "context_window_tokens", "max_iterations")


class HelperSettingsError(ValueError):
    """Una scelta che la rotta rifiuta; il messaggio va al client."""


def _row(choices: HelperChoicesConfig | None) -> dict[str, Any]:
    return {field: getattr(choices, field, None) for field in _FIELDS}


def helpers_payload(helpers: HelpersConfig) -> dict[str, Any]:
    """«Per tutti», e per ogni mestiere la sua scelta e quel che ne risulta.

    ``chosen`` è quel che l'utente ha scritto per quel mestiere (vuoto = «come
    tutti»); ``effective`` quel che varrà per il prossimo lavoro. ``cap`` e
    ``default_iterations`` sono del tipo, scritti nel codice: la schermata offre
    i passi fino al tetto, non oltre.
    """
    types = []
    for name, agent_type in AGENT_TYPES.items():
        effective = helper_choices(agent_type, helpers)
        types.append({
            "name": name,
            "chosen": _row(helpers.types.get(name)),
            "effective": {field: getattr(effective, field) for field in _FIELDS},
            "cap": agent_type.max_iterations,
            "default_iterations": agent_type.default_iterations,
        })
    return {"all": _row(helpers), "types": types}


def forget_helper_models(config: Config) -> list[str]:
    """Toglie i modelli scelti per gli aiutanti; ritorna a chi li ha tolti.

    Un aiutante parla col provider di Jenny, e il nome di un modello vale per
    quello: cambiata la marca che risponde, un modello scelto prima è un nome
    che la marca nuova non conosce, e ogni aiutante di quel mestiere fallirebbe
    finché l'utente non torna nella stanza degli aiutanti a toglierlo. Tolto,
    l'aiutante usa il modello di Jenny, che è quello appena scelto. Finestra,
    passi e ragionamento restano: non dipendono dalla marca.

    Gira dentro ``store.mutate``, accanto al cambio che lo rende necessario.
    """
    helpers = config.agents.defaults.helpers
    forgotten: list[str] = []
    for label, choices in (("all", helpers), *helpers.types.items()):
        if choices.model:
            choices.model = None
            forgotten.append(label)
    return forgotten


def _parse_int(raw: str, field: str) -> int | None:
    if not raw.strip():
        return None
    try:
        value = int(raw.strip())
    except ValueError:
        raise HelperSettingsError(f"{field} must be an integer") from None
    if value < 1:
        raise HelperSettingsError(f"{field} must be at least 1")
    return value


def apply_helper_settings(
    config: Config, query: QueryParams, *,
    window_options: tuple[int, ...], effort_values: frozenset[str],
) -> bool:
    """Scrive in *config* le scelte portate da *query*; ``True`` se è cambiato qualcosa.

    ``type`` assente o vuoto vuol dire «per tutti». Un campo assente non si
    tocca; un campo vuoto si toglie (torna «come tutti», o al comportamento di
    sempre). Gira dentro ``store.mutate``: nessuna rete, nessun disco.
    """
    helpers = config.agents.defaults.helpers
    name = (query_first(query, "type") or "").strip()
    if name and name not in AGENT_TYPES:
        raise HelperSettingsError(
            "unknown helper type; valid types are " + ", ".join(AGENT_TYPES)
        )
    target: HelperChoicesConfig = helpers
    if name:
        target = helpers.types.get(name) or HelperChoicesConfig()

    changes: dict[str, Any] = {}
    model = query_first(query, "model")
    if model is not None:
        changes["model"] = model.strip() or None

    effort = query_first(query, "reasoning_effort", "reasoningEffort")
    if effort is not None:
        if not name:
            # Il ragionamento di tutti gli aiutanti è ``reasoning_effort`` dei
            # default, e ha già la sua rotta: due posti per la stessa scelta
            # sarebbero due valori che divergono.
            raise HelperSettingsError("reasoning_effort needs a helper type")
        effort = effort.strip().lower()
        if effort and effort not in effort_values:
            raise HelperSettingsError(
                "reasoning_effort must be one of: " + ", ".join(sorted(effort_values))
            )
        changes["reasoning_effort"] = effort or None

    window = query_first(query, "context_window_tokens", "contextWindowTokens")
    if window is not None:
        parsed = _parse_int(window, "context_window_tokens")
        if parsed is not None and parsed not in window_options:
            allowed = " or ".join(str(v) for v in window_options)
            raise HelperSettingsError(f"context_window_tokens must be {allowed}")
        changes["context_window_tokens"] = parsed

    steps = query_first(query, "max_iterations", "maxIterations")
    if steps is not None:
        parsed = _parse_int(steps, "max_iterations")
        cap = AGENT_TYPES[name].max_iterations if name else None
        if parsed is not None and cap is not None and parsed > cap:
            raise HelperSettingsError(f"max_iterations for {name} is at most {cap}")
        changes["max_iterations"] = parsed

    changed = False
    for field, value in changes.items():
        if getattr(target, field) != value:
            setattr(target, field, value)
            changed = True
    if name and changed:
        # La riga resta anche quando torna tutta vuota («come tutti»): la
        # scrittura della config riporta dal file le chiavi di una mappa che il
        # dump non ha più (``loader._merge_unknown``), quindi una riga tolta
        # qui tornerebbe com'era al salvataggio.
        helpers.types[name] = target
    return changed


async def update_helper_settings(query: QueryParams) -> dict[str, Any]:
    """La rotta: applica dentro il funnel della config e rimanda il payload."""
    # Import ritardato: ``settings_api`` importa questo modulo per il payload.
    from jenny.webui import settings_api

    def _apply(config: Config) -> bool:
        try:
            return apply_helper_settings(
                config, query,
                window_options=settings_api._CONTEXT_WINDOW_TOKEN_OPTIONS,
                effort_values=settings_api._REASONING_EFFORT_VALUES,
            )
        except HelperSettingsError as exc:
            raise settings_api.WebUISettingsError(str(exc)) from None

    await store.mutate(_apply)
    return settings_api.settings_payload()
