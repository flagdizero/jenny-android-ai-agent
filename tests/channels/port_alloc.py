"""Allocatore di porte condiviso per i test di ``tests/channels/``.

I test di questa cartella aprono server veri su ``127.0.0.1``. Con porte fisse
due sessioni di pytest sullo stesso host si contendono la stessa porta e la
seconda muore con ``OSError: [Errno 48] Address already in use``: una
collisione deterministica, non un problema di tempi. Ogni test deve quindi
chiedere qui la sua porta::

    from port_alloc import free_port

    port = free_port()

L'import "nudo" funziona perché pytest mette la cartella del test in
``sys.path`` (nessun ``__init__.py``), lo stesso meccanismo con cui i test
importano ``ws_test_client``.
"""

from __future__ import annotations

import asyncio
import random
import socket
from typing import Any

_LOW = 30_000
_HIGH = 60_000
_ATTEMPTS = 100


def free_port() -> int:
    """Restituisce una porta TCP libera su localhost.

    Sonda porte casuali fuori dall'intervallo effimero tipico finché una
    ``bind`` riesce, poi chiude il socket e restituisce il numero. Fra la
    chiusura e la ``bind`` del canale resta una finestra TOCTOU: a questo
    intervallo è trascurabile ed è il compromesso già in uso nel repo.
    """
    for _ in range(_ATTEMPTS):
        port = random.randint(_LOW, _HIGH)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("could not find a free localhost port")


async def wait_port(host: str, port: int, *, timeout: float = 5.0) -> None:
    """Aspetta che *host*:*port* accetti connessioni: un tentativo ogni 10 ms,
    fino a *timeout*."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        try:
            _, writer = await asyncio.open_connection(host, port)
        except OSError:
            if asyncio.get_running_loop().time() > deadline:
                raise TimeoutError(f"{host}:{port} non ascolta dopo {timeout}s") from None
            await asyncio.sleep(0.01)
            continue
        writer.close()
        await writer.wait_closed()
        return


async def wait_listening(channel: Any, *, timeout: float = 5.0) -> None:
    """Aspetta che il canale avviato con ``create_task(channel.start())`` accetti
    connessioni sulla sua porta.

    Prima ogni test aspettava 0,3 s fissi: troppo per un server che è su in
    pochi millisecondi, e poco su una macchina carica. Qui si prova a connettersi
    ogni 10 ms finché la porta risponde, fino a *timeout*.
    """
    await wait_port(channel.config.host, channel.config.port, timeout=timeout)


async def start_with_remote(
    channel: Any, *, key: str = "remote-key", timeout: float = 5.0
) -> asyncio.Task[None]:
    """Avvia il canale e accende il suo ascoltatore remoto (``channel._remote``,
    già sostituito dal test) con *key*; torna quando anche quella porta ascolta.

    Non basta aspettare la porta del telefono e chiamare ``_remote.apply``:
    ``start()``, aperto il server, chiama da sé ``apply_remote_access``, che legge
    ``config.json`` in un thread e di solito trova l'accesso remoto spento. Se
    quel giro finisce dopo l'``apply`` del test, spegne l'ascoltatore appena
    acceso, e la prima richiesta alla porta remota trova ``ConnectError`` (rosso a
    caso sulla CI, PR #142 e #144 del 29/11/2026). Qui si aspetta che il giro del
    canale sia finito, poi si accende, poi si aspetta la porta.
    """
    applied = asyncio.Event()
    own_apply = channel.apply_remote_access

    async def apply_and_mark() -> None:
        try:
            await own_apply()
        finally:
            applied.set()

    channel.apply_remote_access = apply_and_mark
    task = asyncio.create_task(channel.start())
    try:
        await asyncio.wait_for(applied.wait(), timeout)
    except BaseException:
        # Il canale non e' partito (bind fallito, tempo scaduto): niente task
        # vivo ne' metodo avvolto lasciati al test dopo.
        task.cancel()
        raise
    finally:
        del channel.apply_remote_access  # torna il metodo della classe
    await channel._remote.apply(enabled=True, key=key)
    await wait_port("127.0.0.1", channel._remote.port, timeout=timeout)
    return task
