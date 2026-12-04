"""Base LLM provider interface."""

import asyncio
import json
import re
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
import json_repair
from loguru import logger

from jenny.config.runtime_env import resolve_silent_model_deadline_s
from jenny.providers import retry_notice
from jenny.providers.message_repair import (
    strip_image_content,
    strip_image_content_inplace,
)
from jenny.providers.retry_policy import (
    extract_error_type_code,
    is_arrearage_response,
    is_overloaded_response,
    is_transient_response,
)
from jenny.security.redact import redact


class StreamTimeout(asyncio.TimeoutError):
    """Timeout di streaming che si porta dietro quale budget è scaduto.

    Serve a distinguere due messaggi diversi: "il modello non ha ancora detto
    niente" e "lo stream si è piantato a metà".
    """

    def __init__(self, waited_s: float, *, saw_output: bool) -> None:
        super().__init__()
        self.waited_s = waited_s
        self.saw_output = saw_output


class ProviderHTTPError(RuntimeError):
    """Errore HTTP di un provider, con addosso i metadati che lo classificano.

    Esiste perché un ``RuntimeError`` nudo li perde tutti. La catena a valle —
    ``_error_metadata`` → ``is_transient_response`` — legge lo status per
    decidere se ritentare, e senza status ripiega sul testo, dove il marker
    ``"429"`` fa passare per transitorio anche un ``insufficient_quota`` che non
    lo è: quella richiesta veniva ritentata a vuoto fino a esaurire i tentativi.
    Gli attributi hanno i nomi che le eccezioni dell'SDK OpenAI espongono
    (``status_code``, ``headers``, ``body``), così chi le legge non deve
    distinguere le due origini.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        headers: Any = None,
        body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.headers = headers
        self.body = body


@dataclass
class ToolCallRequest:
    """A tool call request from the LLM."""
    id: str
    name: str
    arguments: Any
    extra_content: dict[str, Any] | None = None
    provider_specific_fields: dict[str, Any] | None = None
    function_provider_specific_fields: dict[str, Any] | None = None

    def to_openai_tool_call(self) -> dict[str, Any]:
        """Serialize to an OpenAI-style tool_call payload."""
        arguments = (
            self.arguments
            if isinstance(self.arguments, str)
            else json.dumps(self.arguments, ensure_ascii=False)
        )
        tool_call = {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": arguments,
            },
        }
        if self.extra_content:
            tool_call["extra_content"] = self.extra_content
        if self.provider_specific_fields:
            tool_call["provider_specific_fields"] = self.provider_specific_fields
        if self.function_provider_specific_fields:
            tool_call["function"]["provider_specific_fields"] = self.function_provider_specific_fields
        return tool_call


def describe_exc(exc: BaseException) -> str:
    """Descrizione non vuota di un'eccezione, per i messaggi d'errore utente.

    ``str(exc)`` e' vuoto per un'intera famiglia di eccezioni che qui arrivano
    di continuo: tutti i timeout e gli errori di connessione di httpx
    (``ReadTimeout``, ``ConnectTimeout``, ``ConnectError``,
    ``RemoteProtocolError``) si costruiscono senza messaggio, e cosi' fa
    ``StreamTimeout`` qui sopra. Interpolato in un f-string produceva
    ``"Error calling LLM: "`` — cioe' l'utente vedeva un errore troncato ai due
    punti, e nemmeno il log permetteva di risalire alla causa. Il nome della
    classe e' l'unica informazione che resta, ed e' meglio del nulla.
    """
    return str(exc) or type(exc).__name__


def parse_tool_arguments(arguments: Any) -> Any:
    """Parse provider tool arguments without guessing executable parameters.

    Valid JSON object strings become dicts. Empty strings become no-arg calls.
    Malformed JSON and JSON array/scalar values are preserved so ToolRegistry
    can reject them before execution.
    """
    if arguments is None:
        return {}
    if not isinstance(arguments, str):
        return arguments

    stripped = arguments.strip()
    if not stripped:
        return {}

    try:
        parsed = json.loads(stripped)
    except Exception:
        return arguments
    return arguments if parsed is None else parsed


def tool_arguments_object_for_replay(arguments: Any) -> dict[str, Any]:
    """Return object-shaped arguments for provider history replay only.

    This compatibility path may repair malformed JSON because it only shapes
    existing conversation history for provider protocols. Do not use it for
    newly generated tool calls that are about to execute.
    """
    if arguments is None:
        return {}
    if isinstance(arguments, dict):
        return arguments
    if not isinstance(arguments, str):
        return {}

    stripped = arguments.strip()
    if not stripped:
        return {}

    try:
        parsed = json.loads(stripped)
    except Exception:
        try:
            parsed = json_repair.loads(stripped)
        except Exception:
            return {}
    return parsed if isinstance(parsed, dict) else {}


def tool_arguments_json_for_replay(arguments: Any) -> str:
    """Return JSON object string arguments for provider history replay only."""
    return json.dumps(tool_arguments_object_for_replay(arguments), ensure_ascii=False)



# ---------------------------------------------------------------------------
# Gli ultimi esiti, per il rapporto di salute (``debug action=report``)
# ---------------------------------------------------------------------------

#: Quante chiamate finite male si ricordano. Una chiamata è l'intero giro dei
#: tentativi: conta quel che ha visto chi ha chiesto, non i retry riusciti.
RECENT_ERRORS_KEEP = 20
_RECENT_ERRORS: deque[dict[str, Any]] = deque(maxlen=RECENT_ERRORS_KEEP)
_LAST_OK: dict[str, float] = {"at": 0.0}


def note_outcome(response: "LLMResponse", model: Any = None) -> None:
    """Annota come è finita una chiamata al modello (dopo i tentativi). Non solleva."""
    try:
        now = time.time()
        if response.finish_reason != "error":
            _LAST_OK["at"] = now
            return
        _RECENT_ERRORS.append({
            "at": now,
            "model": str(model or ""),
            "kind": response.error_kind or "",
            "text": redact((response.content or "").strip())[:300],
        })
    except Exception:  # noqa: BLE001 — il registro non rompe una risposta
        pass


def recent_errors() -> list[dict[str, Any]]:
    """Le chiamate finite male, dalla più vecchia."""
    return list(_RECENT_ERRORS)


def last_ok_at() -> float:
    """L'ora (epoch) dell'ultima chiamata riuscita in questo processo, o 0."""
    return _LAST_OK["at"]


def reset_recent_outcomes() -> None:
    _RECENT_ERRORS.clear()
    _LAST_OK["at"] = 0.0


@dataclass
class LLMResponse:
    """Response from an LLM provider."""
    content: str | None
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: dict[str, int] = field(default_factory=dict)
    retry_after: float | None = None  # Provider supplied retry wait in seconds.
    reasoning_content: str | None = None  # Kimi, DeepSeek-R1, MiMo etc.
    thinking_blocks: list[dict] | None = None  # Anthropic extended thinking
    # Text streamed to the user before a mid-stream exception aborted the
    # response (finish_reason == "error"). None/empty for every other error
    # scenario (auth/quota/non-retryable errors with no prior content, etc.).
    partial_content: str | None = None
    # Structured error metadata used by retry policy when finish_reason == "error".
    error_status_code: int | None = None
    error_kind: str | None = None  # e.g. "timeout", "connection"
    error_type: str | None = None  # Provider/type semantic, e.g. insufficient_quota.
    error_code: str | None = None  # Provider/code semantic, e.g. rate_limit_exceeded.
    error_retry_after_s: float | None = None
    error_should_retry: bool | None = None
    # True quando questa risposta viene dal retry-senza-immagini di
    # _chat_with_retry (il modello ha rifiutato il turno con immagini
    # allegate). Il product layer (loop.py) lo usa per avvisare l'utente.
    images_stripped: bool = False

    @property
    def has_tool_calls(self) -> bool:
        """Check if response contains tool calls."""
        return len(self.tool_calls) > 0

    @property
    def should_execute_tools(self) -> bool:
        """Tools execute only when has_tool_calls AND finish_reason is a tool-capable stop.
        Blocks gateway-injected calls under ``refusal`` / ``content_filter`` / ``error`` (#3220)."""
        if not self.has_tool_calls:
            return False
        return self.finish_reason in ("tool_calls", "function_call", "stop")


def stream_timeout_response(waited_s: float, saw_output: bool) -> LLMResponse:
    """L'errore di uno stream che si è fermato, uguale per ogni provider.

    La frase dice se lo stream era già partito: «nessun output entro N secondi»
    è il budget lungo del primo token (il modello sta ancora ragionando), «si è
    fermato per più di N secondi» è il silenzio dopo che qualcosa era arrivato.
    Era scritta in due copie, una per provider.
    """
    return LLMResponse(
        content=(
            f"Error calling LLM: stream stalled for more than {waited_s:g} seconds"
            if saw_output
            else f"Error calling LLM: no output from the model within {waited_s:g} seconds"
        ),
        finish_reason="error",
        error_kind="timeout",
    )


def _silent_model_response(waited_s: float) -> LLMResponse:
    """Il modello è rimasto muto per tutto il tempo della richiesta: non si ritenta."""
    return replace(stream_timeout_response(waited_s, saw_output=False), error_should_retry=False)


# Tipo d'errore arrivato *dentro* uno stream → lo status HTTP che lo stesso
# errore avrebbe avuto prima dello stream. Serve alla retry policy, che decide
# sullo status: un ``overloaded_error`` è il 529 di Anthropic, un ``api_error``
# il suo 500. I nomi OpenAI (``server_error``) stanno nella stessa tabella.
_STREAM_ERROR_STATUS = {
    "overloaded_error": 529,
    "api_error": 500,
    "server_error": 500,
    "rate_limit_error": 429,
    "rate_limit_exceeded": 429,
    "invalid_request_error": 400,
    "authentication_error": 401,
    "permission_error": 403,
    "not_found_error": 404,
    "request_too_large": 413,
}


def stream_error_response(error: Any, *, partial_content: str | None = None) -> LLMResponse:
    """L'errore che il server ha scritto dentro uno stream già aperto.

    Lo status della risposta era 200, quindi i metadati si ricavano dal corpo
    dell'errore: ``type``/``code`` come per un errore HTTP, e lo status dal
    ``code`` numerico (OpenRouter manda ``{"error": {"code": 502, ...}}``) o, in
    mancanza, dal tipo (``_STREAM_ERROR_STATUS``). Così un ``overloaded_error``
    è transitorio come lo sarebbe stato il 529 prima dello stream, e un
    ``invalid_request_error`` no.
    """
    detail: dict[str, Any] = error if isinstance(error, dict) else {"message": error}
    error_type, error_code = extract_error_type_code({"error": detail})
    message = str(detail.get("message") or "").strip() or str(error)[:500]

    status: int | None = None
    raw_code = detail.get("code")
    with suppress(TypeError, ValueError):
        numeric = int(raw_code) if not isinstance(raw_code, bool) else None
        if numeric is not None and 400 <= numeric <= 599:
            status = numeric
    if status is None:
        # L'API Responses mette il nome nel ``code`` (``server_error``), non nel
        # ``type``: vale come l'uno o l'altro.
        status = _STREAM_ERROR_STATUS.get(error_type or "") or _STREAM_ERROR_STATUS.get(
            error_code or "",
        )

    label = error_type or error_code
    return LLMResponse(
        content=f"Error: {label}: {message}"[:600] if label else f"Error: {message}"[:600],
        finish_reason="error",
        partial_content=partial_content or None,
        error_status_code=status,
        error_kind="stream_error",
        error_type=error_type,
        error_code=error_code,
    )


def stream_truncated_response(partial_content: str | None = None) -> LLMResponse:
    """Lo stream si è chiuso prima dell'evento che dice «la risposta è finita».

    Non è una risposta completa: è una connessione caduta a metà, e va trattata
    come tale (``error_kind="connection"``, transitorio). Prima diventava
    ``finish_reason="stop"`` col testo arrivato fin lì — cioè una risposta
    troncata salvata come buona, e un ``tool_use`` a metà eseguito.
    """
    return LLMResponse(
        content="Error calling LLM: the stream ended before the response was complete",
        finish_reason="error",
        partial_content=partial_content or None,
        error_kind="connection",
    )


@dataclass(frozen=True)
class GenerationSettings:
    """Default generation settings.

    ``temperature`` ``None`` = non si manda, decide il provider (v. il commento
    su ``AgentDefaults.temperature``).
    """

    temperature: float | None = None
    max_tokens: int = 4096
    reasoning_effort: str | None = None


# Ri-esportato da message_repair per retro-compatibilità (era definito qui).


class LLMProvider(ABC):
    """Base class for LLM providers."""

    supports_progress_deltas = False

    # Nome del provider come definito in config (``providers.providers[].name``),
    # stampato dalla factory alla creazione; serve alla WebUI per il branding.
    provider_name: str | None = None

    _CHAT_RETRY_DELAYS = (1, 2, 4)
    # Server a monte sovraccarico (``retry_policy.is_overloaded_response``): gli
    # stessi tre tentativi, più distanti. Il 05/11/2026 OpenCode Go rispondeva
    # «overloaded» con ``Retry-After: 2``, e tre attese da 2 s finivano in 8 s,
    # dentro il sovraccarico. Qui il ``Retry-After`` è un minimo, non l'attesa.
    _OVERLOAD_RETRY_DELAYS = (4, 8, 16)
    # Modalità ``background``: chi chiama non ha un utente che aspetta (un
    # aiutante), e arrendersi costa il lavoro fatto. Nella riprova del 25/10 un
    # 429 di OpenCode Go durava più dei 7 secondi della scala standard: nove
    # richieste perse, otto aiutanti chiusi e rilanciati da zero. Quasi tre
    # minuti di pazienza, col ``Retry-After`` del server se c'è (stesso tetto).
    _BACKGROUND_RETRY_DELAYS = (5, 15, 30, 60, 60)
    _PERSISTENT_MAX_DELAY = 60
    # Tetto di una singola attesa in modalità standard (v. ``_run_with_retry``).
    _STANDARD_MAX_DELAY = 60
    _PERSISTENT_IDENTICAL_ERROR_LIMIT = 10
    _RETRY_HEARTBEAT_CHUNK = 30
    # Classificazione retry estratta in ``providers/retry_policy.py``.

    _SENTINEL = object()

    # Richieste in volo (retry compresi) e chiusura chiesta: v. ``aclose``.
    # Attributi di classe come default, così anche una sottoclasse che non
    # passa da ``__init__`` (i finti dei test) li ha.
    _inflight = 0
    _close_requested = False

    # Quante richieste il provider regge insieme: ``None`` = nessun limite. Chi
    # lo sa lo dichiara (il gateway della Play, dal livello dell'abbonamento);
    # oltre, le richieste aspettano un posto invece di prendersi un 429 (v.
    # ``providers/request_slots.py``).
    max_concurrent_requests: int | None = None
    _request_slots: Any = None
    # Per modello, i parametri che il provider ha rifiutato con un 400 (v.
    # ``_refused_param``): da li in poi non si mandano piu a quel modello. Solo
    # in memoria: al riavvio costa un 400 per modello, e un modello che impara
    # ad accettarli torna a riceverli. Creato al primo rifiuto, perche' non
    # tutte le sottoclassi chiamano ``__init__``.
    _refused_params: dict[str, set[str]] | None = None

    def __init__(self, api_key: str | None = None, api_base: str | None = None):
        self.api_key = api_key
        self.api_base = api_base
        self.generation: GenerationSettings = GenerationSettings()

    @staticmethod
    def _sanitize_request_messages(
        messages: list[dict[str, Any]],
        allowed_keys: frozenset[str],
    ) -> list[dict[str, Any]]:
        """Keep only provider-safe message keys and normalize assistant content."""
        sanitized = []
        for msg in messages:
            clean = {k: v for k, v in msg.items() if k in allowed_keys}
            if clean.get("role") == "assistant" and "content" not in clean:
                clean["content"] = None
            sanitized.append(clean)
        return sanitized

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> LLMResponse:
        """
        Send a chat completion request.

        Args:
            messages: List of message dicts with 'role' and 'content'.
            tools: Optional list of tool definitions.
            model: Model identifier (provider-specific).
            max_tokens: Maximum tokens in response.
            temperature: Sampling temperature.
            tool_choice: Tool selection strategy ("auto", "required", or specific tool dict).

        Returns:
            LLMResponse with content and/or tool calls.
        """
        pass

    # Delegatori sottili verso ``providers/retry_policy.py`` (preservano i
    # call-site interni e i test che usano ``LLMProvider._is_transient_response``
    # / ``.is_arrearage_response`` ecc.).
    @classmethod
    def _is_transient_response(cls, response: LLMResponse) -> bool:
        return is_transient_response(response)

    @classmethod
    def is_arrearage_response(cls, response: LLMResponse) -> bool:
        return is_arrearage_response(response)

    @classmethod
    def _extract_error_type_code(cls, payload: Any) -> tuple[str | None, str | None]:
        return extract_error_type_code(payload)

    @staticmethod
    def _error_headers(e: Exception) -> Any:
        """Gli header di un errore: quelli dell'eccezione, se li porta, poi quelli
        della risposta. ``ProviderHTTPError`` se li tiene addosso perché a quel
        punto la risposta è già chiusa: è la fonte più vicina all'errore."""
        headers = getattr(e, "headers", None)
        if headers is None:
            headers = getattr(getattr(e, "response", None), "headers", None)
        return headers

    @staticmethod
    def _error_payload(e: Exception) -> Any:
        """Il corpo dell'errore, nella forma in cui c'è: ``body``, ``doc``, il testo
        della risposta, il suo JSON.

        La lettura di ``.text`` è protetta: su una risposta in streaming non ancora
        letta solleva ``ResponseNotRead``, e qui l'errore vero è *e*, non il
        fallimento della lettura. Fino al 24/09/2026 la protezione c'era solo
        dal lato Anthropic, e dal lato OpenAI-compat era il gestore d'errore a
        sollevare.
        """
        response = getattr(e, "response", None)
        try:
            payload = (
                getattr(e, "body", None)
                or getattr(e, "doc", None)
                or getattr(response, "text", None)
            )
        except Exception:
            payload = None
        if payload is None and response is not None:
            response_json = getattr(response, "json", None)
            if callable(response_json):
                try:
                    payload = response_json()
                except Exception:
                    payload = None
        return payload

    @classmethod
    def _error_metadata(cls, e: Exception, *, payload: Any = None) -> dict[str, Any]:
        """I campi ``error_*`` di un ``LLMResponse`` d'errore, uguali per ogni provider.

        Erano copiati in ``AnthropicProvider._handle_error`` e in
        ``OpenAICompatProvider._extract_error_metadata``, e già divergenti (la
        lettura protetta del corpo, l'ordine degli header). *payload* si passa se
        il chiamante l'ha già letto; ``error_retry_after_s`` viene dagli header e
        basta — il ripiego sul testo del messaggio lo fa chi decide l'attesa.
        """
        response = getattr(e, "response", None)
        headers = cls._error_headers(e)
        if payload is None:
            payload = cls._error_payload(e)
        error_type, error_code = cls._extract_error_type_code(payload)

        status_code = getattr(e, "status_code", None)
        if status_code is None and response is not None:
            status_code = getattr(response, "status_code", None)

        should_retry: bool | None = None
        if headers is not None:
            raw = headers.get("x-should-retry")
            if isinstance(raw, str):
                lowered = raw.strip().lower()
                if lowered == "true":
                    should_retry = True
                elif lowered == "false":
                    should_retry = False

        error_kind: str | None = None
        error_name = e.__class__.__name__.lower()
        if "timeout" in error_name:
            error_kind = "timeout"
        elif "connection" in error_name or isinstance(
            e, (httpx.NetworkError, httpx.RemoteProtocolError),
        ):
            # ``RemoteProtocolError`` («Server disconnected without sending a
            # response») è il keep-alive chiuso dal server, ``ReadError`` la
            # connessione resettata: nessuno dei due nomi dice «connection», e
            # il testo non porta marker, quindi finivano in chat come errori
            # definitivi. Una connessione nuova, al tentativo dopo, passa.
            error_kind = "connection"

        return {
            "error_status_code": int(status_code) if status_code is not None else None,
            "error_kind": error_kind,
            "error_type": error_type,
            "error_code": error_code,
            "error_retry_after_s": cls._extract_retry_after_from_headers(headers),
            "error_should_retry": should_retry,
        }

    async def _safe_chat(self, **kwargs: Any) -> LLMResponse:
        """Call chat() and convert unexpected exceptions to error responses."""
        try:
            return await self.chat(**kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return LLMResponse(content=f"Error calling LLM: {describe_exc(exc)}", finish_reason="error")

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        on_content_delta: Callable[[str], Awaitable[None]] | None = None,
        on_thinking_delta: Callable[[str], Awaitable[None]] | None = None,
        on_tool_call_delta: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> LLMResponse:
        """Stream a chat completion, calling *on_content_delta* for each text chunk.

        *on_thinking_delta* is reserved for providers that expose incremental
        thinking/reasoning on the wire; the default fallback invokes neither
        callback for native deltas (only the optional single *on_content_delta*
        after :meth:`chat`).

        Returns the same ``LLMResponse`` as :meth:`chat`.  The default
        implementation falls back to a non-streaming call and delivers the
        full content as a single delta.  Providers that support native
        streaming should override this method.
        """
        _ = on_thinking_delta, on_tool_call_delta
        response = await self.chat(
            messages=messages, tools=tools, model=model,
            max_tokens=max_tokens, temperature=temperature,
            reasoning_effort=reasoning_effort, tool_choice=tool_choice,
        )
        if on_content_delta and response.content:
            await on_content_delta(response.content)
        return response

    async def _safe_chat_stream(self, **kwargs: Any) -> LLMResponse:
        """Call chat_stream() and convert unexpected exceptions to error responses."""
        try:
            return await self.chat_stream(**kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return LLMResponse(content=f"Error calling LLM: {describe_exc(exc)}", finish_reason="error")

    async def chat_stream_with_retry(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: object = _SENTINEL,
        temperature: object = _SENTINEL,
        reasoning_effort: object = _SENTINEL,
        tool_choice: str | dict[str, Any] | None = None,
        on_content_delta: Callable[[str], Awaitable[None]] | None = None,
        on_thinking_delta: Callable[[str], Awaitable[None]] | None = None,
        on_tool_call_delta: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        on_stream_recover: Callable[[], Awaitable[None]] | None = None,
        retry_mode: str = "standard",
        on_retry_wait: Callable[[str], Awaitable[None]] | None = None,
    ) -> LLMResponse:
        """Call chat_stream() with retry on transient provider failures."""
        if max_tokens is self._SENTINEL or max_tokens is None:
            max_tokens = self.generation.max_tokens
        if temperature is self._SENTINEL or temperature is None:
            temperature = self.generation.temperature
        if reasoning_effort is self._SENTINEL:
            reasoning_effort = self.generation.reasoning_effort
        temperature, reasoning_effort = self._without_refused(
            model, temperature, reasoning_effort,
        )

        has_streamed_content = False
        # Text (never tool-call JSON, see on_tool_call_delta) streamed in the
        # segment currently in flight, and text already flushed from prior
        # segments that stalled and were retried. When a stall is recovered
        # from, the in-flight segment's text is preserved here so the final
        # persisted response reflects everything the user actually saw on
        # screen, not just the last retry attempt (#audit stall-retry loss).
        current_segment_parts: list[str] = []
        prior_segments_text: list[str] = []

        async def _tracking_delta(text: str) -> None:
            nonlocal has_streamed_content
            if text:
                has_streamed_content = True
                current_segment_parts.append(text)
            if on_content_delta:
                await on_content_delta(text)

        async def _recover_stream() -> None:
            nonlocal has_streamed_content
            if current_segment_parts:
                prior_segments_text.append("".join(current_segment_parts))
                current_segment_parts.clear()
            if on_stream_recover:
                await on_stream_recover()
            has_streamed_content = False

        # Ragionamento e frammenti di tool call non fermano il retry (un errore
        # passeggero dopo un lungo ragionamento si ritenta), ma quello che un
        # tentativo fallito ha già mostrato non si ripete: il ragionamento del
        # tentativo dopo comparirebbe sotto il suo doppione, e i suoi frammenti
        # di tool call si accoderebbero ai vecchi nello stesso ``index``
        # dell'anteprima dei file. Il primo tentativo che ne manda uno di un
        # tipo lo tiene; i successivi, di quel tipo, tacciono.
        attempt_no = 0
        thinking_attempt: int | None = None
        tool_call_attempt: int | None = None
        # Un turno con l'utente non resta muto oltre questo tempo, tentativi
        # compresi (``resolve_silent_model_deadline_s``). Gli aiutanti
        # (``background``) e chi ha scelto ``persistent`` tengono la loro pazienza.
        silence_s = (
            resolve_silent_model_deadline_s(local=bool(getattr(self, "_is_local", False)))
            if retry_mode == "standard" else None
        )
        loop = asyncio.get_running_loop()
        silence_deadline = loop.time() + silence_s if silence_s is not None else None
        model_spoke = False

        async def _attempt(**call_kw: Any) -> LLMResponse:
            nonlocal attempt_no
            attempt_no += 1
            if silence_deadline is None:
                return await self._safe_chat_stream(**call_kw)
            return await self._within_silence_deadline(
                self._safe_chat_stream(**call_kw),
                deadline=silence_deadline, waited_s=silence_s or 0.0,
                spoke=lambda: model_spoke,
            )

        async def _first_attempt_thinking(text: str) -> None:
            nonlocal thinking_attempt, model_spoke
            if text:
                model_spoke = True
            if on_thinking_delta is None or thinking_attempt not in (None, attempt_no):
                return
            if text:
                thinking_attempt = attempt_no
            await on_thinking_delta(text)

        async def _first_attempt_tool_call(delta: dict[str, Any]) -> None:
            nonlocal tool_call_attempt, model_spoke
            model_spoke = True
            if on_tool_call_delta is None or tool_call_attempt not in (None, attempt_no):
                return
            tool_call_attempt = attempt_no
            await on_tool_call_delta(delta)

        async def _spoken_delta(text: str) -> None:
            nonlocal model_spoke
            if text:
                model_spoke = True
            # Senza una callback del chiamante il testo non va mostrato né contato
            # come «già mostrato»: il retry resta quello di prima.
            if on_content_delta is not None:
                await _tracking_delta(text)

        # Le tre callback ci sono sempre quando c'è una scadenza: servono a sapere
        # se il modello ha detto qualcosa. Chi non le ha chieste non riceve niente.
        watching = silence_deadline is not None
        kw: dict[str, Any] = dict(
            messages=messages, tools=tools, model=model,
            max_tokens=max_tokens, temperature=temperature,
            reasoning_effort=reasoning_effort, tool_choice=tool_choice,
            on_content_delta=(
                _spoken_delta if (on_content_delta is not None or watching) else None
            ),
            on_thinking_delta=(
                _first_attempt_thinking if (on_thinking_delta is not None or watching) else None
            ),
            on_tool_call_delta=(
                _first_attempt_tool_call if (on_tool_call_delta is not None or watching) else None
            ),
        )
        response = await self._run_with_retry(
            _attempt,
            kw,
            messages,
            retry_mode=retry_mode,
            on_retry_wait=on_retry_wait,
            should_retry_guard=lambda: not has_streamed_content,
            on_stream_recover=_recover_stream if on_stream_recover else None,
        )
        if response.finish_reason == "error":
            # A retry esauriti il contenuto resta il messaggio d'errore: col
            # testo dei segmenti davanti, il runner lo pubblicava come finale e
            # l'utente rivedeva tutto con l'errore in coda. Ciò che è stato
            # mostrato va invece in ``partial_content`` — tutti i segmenti, anche
            # quello dell'ultimo tentativo, che un timeout non si porta dietro —
            # così la history combacia con lo schermo.
            shown = "".join(prior_segments_text) + "".join(current_segment_parts)
            if shown:
                response = replace(response, partial_content=shown)
            return response
        if prior_segments_text:
            # Concatenate text-only content from stalled-and-retried segments
            # ahead of the final attempt's content, in the order it was shown
            # to the user, so history/model context matches the screen.
            prior_text = "".join(prior_segments_text)
            response = replace(response, content=prior_text + (response.content or ""))
        return response

    async def chat_with_retry(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: object = _SENTINEL,
        temperature: object = _SENTINEL,
        reasoning_effort: object = _SENTINEL,
        tool_choice: str | dict[str, Any] | None = None,
        retry_mode: str = "standard",
        on_retry_wait: Callable[[str], Awaitable[None]] | None = None,
    ) -> LLMResponse:
        """Call chat() with retry on transient provider failures.

        Parameters default to ``self.generation`` when not explicitly passed,
        so callers no longer need to thread temperature / max_tokens /
        reasoning_effort through every layer. Explicit ``None`` is also
        normalized to the provider's generation defaults so that downstream
        ``_build_kwargs`` never sees ``None`` for ``max_tokens`` (which would
        crash ``max(1, max_tokens)``); ``temperature`` may still end up ``None``
        when no default is configured, and then it is not sent.
        """
        if max_tokens is self._SENTINEL or max_tokens is None:
            max_tokens = self.generation.max_tokens
        if temperature is self._SENTINEL or temperature is None:
            temperature = self.generation.temperature
        if reasoning_effort is self._SENTINEL:
            reasoning_effort = self.generation.reasoning_effort
        temperature, reasoning_effort = self._without_refused(
            model, temperature, reasoning_effort,
        )

        kw: dict[str, Any] = dict(
            messages=messages, tools=tools, model=model,
            max_tokens=max_tokens, temperature=temperature,
            reasoning_effort=reasoning_effort, tool_choice=tool_choice,
        )
        return await self._run_with_retry(
            self._safe_chat,
            kw,
            messages,
            retry_mode=retry_mode,
            on_retry_wait=on_retry_wait,
        )

    @classmethod
    def _extract_retry_after(cls, content: str | None) -> float | None:
        text = (content or "").lower()
        patterns = (
            r"retry after\s+(\d+(?:\.\d+)?)\s*(ms|milliseconds|s|sec|secs|seconds|m|min|minutes)?",
            r"try again in\s+(\d+(?:\.\d+)?)\s*(ms|milliseconds|s|sec|secs|seconds|m|min|minutes)",
            r"wait\s+(\d+(?:\.\d+)?)\s*(ms|milliseconds|s|sec|secs|seconds|m|min|minutes)\s*before retry",
            r"retry[_-]?after[\"'\s:=]+(\d+(?:\.\d+)?)",
        )
        for idx, pattern in enumerate(patterns):
            match = re.search(pattern, text)
            if not match:
                continue
            value = float(match.group(1))
            unit = match.group(2) if idx < 3 else "s"
            return cls._to_retry_seconds(value, unit)
        return None

    @classmethod
    def _to_retry_seconds(cls, value: float, unit: str | None = None) -> float:
        normalized_unit = (unit or "s").lower()
        if normalized_unit in {"ms", "milliseconds"}:
            return max(0.1, value / 1000.0)
        if normalized_unit in {"m", "min", "minutes"}:
            return max(0.1, value * 60.0)
        return max(0.1, value)

    @classmethod
    def _extract_retry_after_from_headers(cls, headers: Any) -> float | None:
        if not headers:
            return None

        def _header_value(name: str) -> Any:
            if hasattr(headers, "get"):
                value = headers.get(name) or headers.get(name.title())
                if value is not None:
                    return value
            if isinstance(headers, dict):
                for key, value in headers.items():
                    if isinstance(key, str) and key.lower() == name.lower():
                        return value
            return None

        with suppress(TypeError, ValueError):
            retry_ms = _header_value("retry-after-ms")
            if retry_ms is not None:
                value = float(retry_ms) / 1000.0
                if value > 0:
                    return value

        retry_after = _header_value("retry-after")
        if retry_after is None:
            return None
        retry_after_text = str(retry_after).strip()
        if not retry_after_text:
            return None
        if re.fullmatch(r"\d+(?:\.\d+)?", retry_after_text):
            return cls._to_retry_seconds(float(retry_after_text), "s")
        try:
            retry_at = parsedate_to_datetime(retry_after_text)
        except Exception:
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        remaining = (retry_at - datetime.now(retry_at.tzinfo)).total_seconds()
        return max(0.1, remaining)

    @classmethod
    def _extract_retry_after_from_response(cls, response: LLMResponse) -> float | None:
        if response.error_retry_after_s is not None and response.error_retry_after_s > 0:
            return response.error_retry_after_s
        if response.retry_after is not None and response.retry_after > 0:
            return response.retry_after
        return cls._extract_retry_after(response.content)

    @staticmethod
    async def _within_silence_deadline(
        attempt: Awaitable[LLMResponse],
        *,
        deadline: float,
        waited_s: float,
        spoke: Callable[[], bool],
    ) -> LLMResponse:
        """Il tentativo, interrotto se arriva *deadline* e il modello non ha detto niente.

        Appena il modello parla (testo, ragionamento o una tool call) la
        scadenza non vale più: uno stream sano e lungo non si taglia. Scaduta
        nel silenzio, il tentativo si cancella e la risposta d'errore dice di non
        ritentare: il tempo per questa richiesta è finito, tentativi compresi.
        """
        loop = asyncio.get_running_loop()
        if not spoke() and loop.time() >= deadline:
            close = getattr(attempt, "close", None)
            if close is not None:
                close()
            return _silent_model_response(waited_s)
        task = asyncio.ensure_future(attempt)
        try:
            while not spoke():
                remaining = deadline - loop.time()
                if remaining <= 0:
                    task.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await task
                    logger.warning(
                        "LLM silent for {:g}s across attempts: giving up on this request",
                        waited_s,
                    )
                    return _silent_model_response(waited_s)
                done, _pending = await asyncio.wait({task}, timeout=remaining)
                if done:
                    return task.result()
            return await task
        except asyncio.CancelledError:
            task.cancel()
            raise

    async def _sleep_with_heartbeat(
        self,
        delay: float,
        *,
        attempt: int,
        persistent: bool,
        on_retry_wait: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        remaining = max(0.0, delay)
        while remaining > 0:
            if on_retry_wait:
                await on_retry_wait(retry_notice.waiting(
                    max(1, int(round(remaining))), attempt, persistent=persistent,
                ))
            chunk = min(remaining, self._RETRY_HEARTBEAT_CHUNK)
            await asyncio.sleep(chunk)
            remaining -= chunk

    async def aclose(self) -> None:
        """Chiude il client httpx del provider, quando nessuno lo usa più.

        Si chiama sul provider *sostituito* dopo un cambio di impostazioni: il
        nuovo ne ha un altro, e il vecchio teneva aperti connessioni e pool per
        sempre, uno per salvataggio. Se una richiesta è ancora in volo (un
        turno partito col provider vecchio) la chiusura aspetta che finisca,
        retry compresi: troncarla vorrebbe dire rompere il turno dell'utente.
        Idempotente.
        """
        self._close_requested = True
        if self._inflight == 0:
            await self._close_http_client()

    async def _close_http_client(self) -> None:
        client = getattr(self, "_http_client", None)
        if client is None:
            return
        with suppress(Exception):
            await client.aclose()

    async def _run_with_retry(
        self,
        call: Callable[..., Awaitable[LLMResponse]],
        kw: dict[str, Any],
        original_messages: list[dict[str, Any]],
        *,
        retry_mode: str,
        on_retry_wait: Callable[[str], Awaitable[None]] | None,
        should_retry_guard: Callable[[], bool] | None = None,
        on_stream_recover: Callable[[], Awaitable[None]] | None = None,
    ) -> LLMResponse:
        # Il conteggio copre tutto il ciclo, attese comprese: un ``aclose``
        # arrivato fra due tentativi non deve chiudere il client sotto al retry.
        self._inflight += 1
        try:
            response = await self._run_with_retry_loop(
                call, kw, original_messages,
                retry_mode=retry_mode,
                on_retry_wait=on_retry_wait,
                should_retry_guard=should_retry_guard,
                on_stream_recover=on_stream_recover,
            )
            note_outcome(response, kw.get("model"))
            return response
        finally:
            self._inflight -= 1
            if self._close_requested and self._inflight == 0:
                await self._close_http_client()

    @asynccontextmanager
    async def _request_slot(self, *, background: bool) -> AsyncIterator[None]:
        limit = self.max_concurrent_requests
        if not limit or limit < 1:
            yield
            return
        from jenny.providers.request_slots import RequestSlots

        slots = self._request_slots
        if slots is None or slots.limit != limit:
            slots = self._request_slots = RequestSlots(limit)
        async with slots.hold(background):
            yield

    # Le parole con cui un 400 nomina il parametro rifiutato. ``effort`` copre
    # ``reasoning_effort``, ``reasoning.effort`` (Responses) e
    # ``output_config.effort`` (Anthropic). Non ``thinking``: lo nomina anche un
    # 400 sui blocchi di ragionamento della cronologia, e toglierebbe il
    # ragionamento a quel modello per sempre.
    _REFUSAL_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("temperature", ("temperature",)),
        ("reasoning_effort", ("effort",)),
    )

    @classmethod
    def _refused_param(cls, response: LLMResponse, kw: dict[str, Any]) -> str | None:
        """Il parametro che *response* rifiuta, se e uno che si puo togliere.

        Temperatura ed effort non hanno un elenco affidabile di chi li accetta
        (provato il 30/11/2026 su OpenCode Go: le tabelle pubbliche sbagliano in
        tutte e due le direzioni), quindi si mandano e, se un 400/422 ne nomina
        uno, si riprova senza e ci si ricorda la scelta per quel modello. Solo un
        parametro che la richiesta portava davvero: senza, il 400 e un altro.
        """
        if response.error_status_code not in (400, 422):
            return None
        text = (response.content or "").lower()
        for param, words in cls._REFUSAL_WORDS:
            if kw.get(param) is not None and any(w in text for w in words):
                return param
        return None

    def _remember_refused(self, model: Any, param: str) -> None:
        key = model if isinstance(model, str) and model else self.get_default_model()
        if self._refused_params is None:
            self._refused_params = {}
        self._refused_params.setdefault(key, set()).add(param)
        logger.warning(
            "Model {} refused {}: retrying without it, and not sending it again",
            key, param,
        )

    def _without_refused(
        self, model: Any, temperature: Any, reasoning_effort: Any,
    ) -> tuple[Any, Any]:
        """Toglie i parametri che *model* ha gia rifiutato in questo processo."""
        if not self._refused_params:
            return temperature, reasoning_effort
        key = model if isinstance(model, str) and model else self.get_default_model()
        refused = self._refused_params.get(key) or ()
        if "temperature" in refused:
            temperature = None
        if "reasoning_effort" in refused:
            reasoning_effort = None
        return temperature, reasoning_effort

    async def _run_with_retry_loop(
        self,
        call: Callable[..., Awaitable[LLMResponse]],
        kw: dict[str, Any],
        original_messages: list[dict[str, Any]],
        *,
        retry_mode: str,
        on_retry_wait: Callable[[str], Awaitable[None]] | None,
        should_retry_guard: Callable[[], bool] | None = None,
        on_stream_recover: Callable[[], Awaitable[None]] | None = None,
    ) -> LLMResponse:
        attempt = 0
        delays = list(
            self._BACKGROUND_RETRY_DELAYS if retry_mode == "background"
            else self._CHAT_RETRY_DELAYS
        )
        persistent = retry_mode == "persistent"
        last_response: LLMResponse | None = None
        last_error_key: str | None = None
        identical_error_count = 0
        while True:
            attempt += 1
            # Il posto vale per il tentativo, non per l'attesa che lo segue.
            async with self._request_slot(background=retry_mode == "background"):
                response = await call(**kw)
            if response.finish_reason != "error":
                return response
            last_response = response
            if should_retry_guard is not None and not should_retry_guard():
                is_timeout = (response.error_kind or "").lower() == "timeout"
                if is_timeout:
                    if on_stream_recover:
                        logger.warning(
                            "LLM stream stalled after content was emitted; "
                            "starting a new stream segment and retrying"
                        )
                        await on_stream_recover()
                    else:
                        logger.warning(
                            "LLM stream stalled after content was emitted; "
                            "suppressing delta callbacks and retrying"
                        )
                        kw["on_content_delta"] = None
                        kw["on_thinking_delta"] = None
                        kw["on_tool_call_delta"] = None
                        should_retry_guard = None
                else:
                    logger.warning(
                        "LLM stream failed after content was emitted; skipping retry"
                    )
                    return response
            error_key = ((response.content or "").strip().lower() or None)
            if error_key and error_key == last_error_key:
                identical_error_count += 1
            else:
                last_error_key = error_key
                identical_error_count = 1 if error_key else 0

            if not self._is_transient_response(response):
                refused = self._refused_param(response, kw)
                if refused is not None:
                    self._remember_refused(kw.get("model"), refused)
                    kw[refused] = None
                    # Il tentativo senza il parametro non consuma un retry: il
                    # primo non era un guasto, era una domanda sbagliata.
                    attempt -= 1
                    continue
                stripped = strip_image_content(original_messages)
                if stripped is not None and stripped != kw["messages"]:
                    logger.warning(
                        "Non-transient LLM error with image content, retrying without images"
                    )
                    retry_kw = dict(kw)
                    retry_kw["messages"] = stripped
                    result = await call(**retry_kw)
                    # Permanently strip images from the original messages so
                    # subsequent iterations do not repeat the error-retry cycle.
                    if result.finish_reason != "error":
                        strip_image_content_inplace(original_messages)
                        result.images_stripped = True
                    return result
                return response

            if persistent and identical_error_count >= self._PERSISTENT_IDENTICAL_ERROR_LIMIT:
                logger.warning(
                    "Stopping persistent retry after {} identical transient errors: {}",
                    identical_error_count,
                    (response.content or "")[:120].lower(),
                )
                if on_retry_wait:
                    await on_retry_wait(retry_notice.stopped(identical_error_count))
                return response

            if not persistent and attempt > len(delays):
                logger.warning(
                    "LLM request failed after {} attempts, giving up: {}",
                    attempt,
                    (response.content or "")[:120].lower(),
                )
                if on_retry_wait:
                    await on_retry_wait(retry_notice.gave_up(attempt))
                break

            hinted = self._extract_retry_after_from_response(response)
            if retry_mode == "standard" and is_overloaded_response(response):
                base_delay = self._OVERLOAD_RETRY_DELAYS[
                    min(attempt, len(self._OVERLOAD_RETRY_DELAYS)) - 1
                ]
                delay = max(hinted or 0, base_delay)
            else:
                base_delay = delays[min(attempt - 1, len(delays) - 1)]
                delay = hinted or base_delay
            # Il ``Retry-After`` del server ha un tetto in entrambe le modalità:
            # in standard si prendeva alla lettera, e un ``3600`` teneva la
            # sessione ferma tre ore (tre tentativi) prima dell'errore.
            delay = min(
                delay, self._PERSISTENT_MAX_DELAY if persistent else self._STANDARD_MAX_DELAY,
            )

            logger.warning(
                "LLM transient error (attempt {}{}), retrying in {}s: {}",
                attempt,
                "+" if persistent and attempt > len(delays) else f"/{len(delays)}",
                int(round(delay)),
                (response.content or "")[:120].lower(),
            )
            await self._sleep_with_heartbeat(
                delay,
                attempt=attempt,
                persistent=persistent,
                on_retry_wait=on_retry_wait,
            )

        return last_response if last_response is not None else await call(**kw)

    @abstractmethod
    def get_default_model(self) -> str:
        """Get the default model for this provider."""
        pass


@dataclass(frozen=True)
class LLMRuntime:
    """Il provider attivo e il suo modello, passati insieme."""

    provider: LLMProvider
    model: str
