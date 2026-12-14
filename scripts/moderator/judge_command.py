"""Il comando del banco del moderatore (``moderator.judge``), che NON sta in Jenny.

``build_bench.sh`` lo aggiunge a ``jenny/webui/commands.py`` in una copia usa-e-getta
del ramo e costruisce da lì l'APK del banco: chiede al moderatore vero, col modello
vero e la chiave che resta sul telefono, un giudizio su un caso scritto a mano. Una
superficie così non va in una build che si rilascia: per questo vive qui.

Parametri: ``scene`` (``who`` — una chiave di ``moderator._WHO`` —, ``words``,
``task``, ``outside``, ``present``), ``action`` (i campi di ``Action``), e
``system`` facoltativo: un prompt al posto di ``agent/moderator.md``, per il giro
che deve andare in rosso.
"""


async def moderator_judge(ctx, params):  # noqa: ANN001, ANN201
    import time

    from jenny.security import moderator as m
    from jenny.security.actions import Action

    llm = ctx.get_llm() if ctx.get_llm is not None else None
    if llm is None:
        raise CommandError("unavailable", "no model")  # noqa: F821 — vive in commands.py
    provider, model = llm
    a, s = params.get("action") or {}, params.get("scene") or {}
    action = Action(tool=a["tool"], kind=a["kind"], target=a["target"],
                    detail=a.get("detail", ""), names=tuple(a.get("names") or ()),
                    label=a.get("label", ""))
    sc = m.Scene(who=m._WHO[s.get("who", "user")], words=s.get("words", ""),
                 task=s.get("task", ""), outside=tuple(s.get("outside") or ()),
                 present=bool(s.get("present", True)), asker=s.get("who", "user"))
    if action.kind != "costly" and not sc.outside and m._named_by_user(action, sc.words):
        return {"allow": True, "reason": "named by the user", "shortcut": True, "seconds": 0.0}
    request = m.build_request(action, sc, [])
    judge = m.Judge(provider, model)
    started = time.monotonic()
    try:
        if params.get("system"):
            allow, reason = await _judge_with(judge, params["system"], request)
        else:
            allow, reason = await m._ask(judge, request)
    except Exception as exc:  # noqa: BLE001
        allow, reason = False, f"error: {type(exc).__name__}: {exc}"
    return {"allow": allow, "reason": reason, "shortcut": False,
            "seconds": round(time.monotonic() - started, 2)}


async def _judge_with(judge, system, request):  # noqa: ANN001, ANN202
    import asyncio

    from jenny.security import moderator as m

    response = await asyncio.wait_for(judge.provider.chat_with_retry(
        model=judge.model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": request}],
        tools=None, tool_choice=None, max_tokens=m.MAX_TOKENS, reasoning_effort="low",
    ), timeout=m.TIMEOUT_S)
    content = getattr(response, "content", None)
    return m.parse_verdict(content if isinstance(content, str) else "") or (False, "unreadable")
