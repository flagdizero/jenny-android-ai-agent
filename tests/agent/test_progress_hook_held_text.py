"""Il testo accanto a certi tool non è per l'utente: il gancio del turno lo trattiene.

Nella chat di un quaderno con un flusso il modello scrive, prima di salvare, una
nota a se stesso («Saving that, one sec.»). Dove ``hold_text_for`` nomina un tool
il testo di un messaggio esce solo a messaggio finito, e non esce affatto se il
messaggio chiama quel tool.
"""

from __future__ import annotations

from jenny.agent.hook import AgentHookContext
from jenny.agent.progress_hook import AgentProgressHook
from jenny.providers.base import LLMResponse, ToolCallRequest

HOLD = frozenset({"flow"})


class _Wire:
    """Quel che arriva al canale: i pezzi di testo, le fini di segmento, i progressi."""

    def __init__(self) -> None:
        self.events: list[tuple[str, object]] = []

    async def stream(self, delta: str) -> None:
        self.events.append(("delta", delta))

    async def stream_end(self, *, resuming: bool = False) -> None:
        self.events.append(("end", resuming))

    async def progress(self, content: str, **kwargs: object) -> None:
        if kwargs.get("tool_hint"):
            self.events.append(("hint", content))
        elif content:
            self.events.append(("thought", content))


def _call(name: str) -> ToolCallRequest:
    return ToolCallRequest(id="c1", name=name, arguments={"action": "write"})


def _ctx(*calls: ToolCallRequest, content: str | None = None) -> AgentHookContext:
    ctx = AgentHookContext(iteration=0, messages=[])
    ctx.tool_calls = list(calls)
    if content is not None:
        ctx.response = LLMResponse(content=content, tool_calls=list(calls))
    return ctx


def _hook(wire: _Wire, *, hold: frozenset[str] = HOLD, streaming: bool = True) -> AgentProgressHook:
    return AgentProgressHook(
        on_progress=wire.progress,
        on_stream=wire.stream if streaming else None,
        on_stream_end=wire.stream_end if streaming else None,
        hold_text_for=hold,
    )


async def test_text_next_to_a_held_tool_never_reaches_the_user() -> None:
    wire = _Wire()
    hook = _hook(wire)
    ctx = _ctx()
    await hook.on_stream(ctx, "Saving that, ")
    await hook.on_stream(ctx, "one sec.")
    assert wire.events == [], "finché il messaggio non è finito non esce niente"
    ctx.tool_calls = [_call("flow")]
    await hook.on_stream_end(ctx, resuming=True)
    assert wire.events == [("end", True)]


async def test_an_answer_comes_out_whole_at_its_end() -> None:
    wire = _Wire()
    hook = _hook(wire)
    ctx = _ctx()
    await hook.on_stream(ctx, "segnato! ")
    await hook.on_stream(ctx, "quanti siete?")
    await hook.on_stream_end(ctx, resuming=False)
    assert wire.events == [("delta", "segnato! quanti siete?"), ("end", False)]


async def test_text_next_to_another_tool_still_comes_out() -> None:
    wire = _Wire()
    hook = _hook(wire)
    ctx = _ctx()
    await hook.on_stream(ctx, "cerco gli orari")
    ctx.tool_calls = [_call("web_search")]
    await hook.on_stream_end(ctx, resuming=True)
    assert wire.events == [("delta", "cerco gli orari"), ("end", True)]


async def test_nothing_held_leaks_into_the_next_message() -> None:
    wire = _Wire()
    hook = _hook(wire)
    ctx = _ctx()
    await hook.on_stream(ctx, "Saving that.")
    ctx.tool_calls = [_call("flow")]
    await hook.on_stream_end(ctx, resuming=True)
    after = _ctx()
    await hook.on_stream(after, "fatto")
    await hook.on_stream_end(after, resuming=False)
    assert wire.events == [("end", True), ("delta", "fatto"), ("end", False)]


async def test_without_a_held_tool_text_streams_piece_by_piece() -> None:
    wire = _Wire()
    hook = _hook(wire, hold=frozenset())
    ctx = _ctx()
    await hook.on_stream(ctx, "uno ")
    await hook.on_stream(ctx, "due")
    assert [kind for kind, _ in wire.events] == ["delta", "delta"]
    assert "".join(str(text) for _, text in wire.events) == "uno due"


async def test_a_turn_that_does_not_stream_drops_the_note_too() -> None:
    """Un turno aperto dal codice non va a pezzi: il testo accanto al tool usciva come progresso."""
    wire = _Wire()
    hook = _hook(wire, streaming=False)
    await hook.before_execute_tools(_ctx(_call("flow"), content="Internal step: creating the list."))
    assert [kind for kind, _ in wire.events] == ["hint"]

    other = _Wire()
    hook = _hook(other, streaming=False)
    await hook.before_execute_tools(_ctx(_call("web_search"), content="cerco gli orari"))
    assert other.events[0] == ("thought", "cerco gli orari")
