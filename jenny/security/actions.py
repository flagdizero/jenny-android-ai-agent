"""Un'azione che non si annulla, come la descrive uno strumento al moderatore.

Modulo foglia, senza import di Jenny: lo usano ``agent/tools/base.py`` (ogni
strumento dice le sue con ``Tool.to_moderate``) e ``security/moderator.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

#: I tipi di azione, con la frase che legge il moderatore. La frase per l'utente
#: sta in ``runtime/user_text.py`` (``moderator.kind.<tipo>``).
KINDS: dict[str, str] = {
    "web": "send a request to an address on the internet",
    "page": "type into, or submit, a web page",
    "app": "use another app on the user's phone",
    "costly": "tap something that pays, buys, deletes, transfers or signs in",
    "ssh": "run commands on one of the user's servers",
    "app_send": "run an app function that sends or changes something outside the phone",
    "app_live": ("make an app live that reaches these internet hosts by itself (on a timer, "
                 "an event or a button), with no further check on each request"),
    "settings": "change Jenny's own settings",
    "update": "install a new version of Jenny",
}


@dataclass(frozen=True)
class Action:
    """Un'azione da guardare prima che parta.

    *target* è ciò su cui vale una risposta dentro un turno (un host, un'app, un
    server): un sì a ``example.org`` non si richiede per la pagina dopo.
    *detail* è il dato che il moderatore e l'utente vedono (l'indirizzo intero, il
    comando, lo scopo), scritto dal modello e trattato sempre come dato.
    *names* sono le parole che, dette dall'utente, contano come «l'hai chiesto tu»
    (il nome dell'app, l'alias del server); un host si confronta da sé.
    *label* è come la riga per l'utente nomina l'azione («WhatsApp», «Paga»);
    vuoto, si usa *detail*.
    *verb* è quel che una regola «Sblocca sempre» distingue
    (``security/moderator_rules.py``): per ``web`` il metodo della richiesta
    (``GET``/``POST``; vuoto per un socket aperto a mano), per ``ssh`` la prima
    parola di un comando semplice; scritto dal codice dello strumento.
    """

    tool: str
    kind: str
    target: str
    detail: str = ""
    names: tuple[str, ...] = ()
    label: str = ""
    verb: str = ""

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown action kind {self.kind!r}")


def host_of(url: object) -> str:
    """L'host di un indirizzo, minuscolo e senza ``www.``; vuoto se non ce n'è."""
    if not isinstance(url, str) or not url.strip():
        return ""
    url = url.strip()
    try:
        host = urlsplit(url if "://" in url else f"https://{url}").hostname or ""
    except ValueError:
        return ""
    return host.lower().rstrip(".").removeprefix("www.")


def web_actions(tool: str, url: object, verb: str = "GET") -> list[Action]:
    """L'azione di una richiesta a *url*: vale per il suo host, mostra l'indirizzo intero.

    *verb* è il metodo: ``GET`` per un'apertura (``web_fetch``, un download, la
    navigazione del browser), che è quel che fanno tutti i chiamanti di oggi.
    """
    if not isinstance(url, str) or not url.strip():
        return []
    url = url.strip(" \t\r\n`\"'")
    return [Action(tool=tool, kind="web", target=host_of(url) or url[:200], detail=url,
                   verb=verb)]
