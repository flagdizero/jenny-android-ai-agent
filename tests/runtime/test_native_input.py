"""Test per ``jenny/runtime/native_input.py`` (ingresso dalla tendina).

Il chiamante vero è Kotlin da un thread JNI, e questo file lo imita: l'unica
prova che conta davvero è quella che entra da un thread che **non** è il loop,
perché è l'unica in cui un ``publish_inbound`` chiamato male perderebbe il
messaggio invece di consegnarlo.
"""

from __future__ import annotations

import asyncio
import inspect

import pytest
from support.aio import wait_until
from support.bus import FakeBus
from support.kotlin_source import ANDROID_SRC, read_source

from jenny.bus.events import NOTIFICATION_CHANNEL, WEAR_CHANNEL
from jenny.runtime import native_input as ni
from jenny.session.keys import UNIFIED_SESSION_KEY


@pytest.fixture(autouse=True)
def _clean_state():
    """Ogni test parte e finisce slegato: i globali sono di modulo."""
    ni.reset_native_input()
    yield
    ni.reset_native_input()


async def _bound() -> FakeBus:
    bus = FakeBus()
    assert ni.bind_native_input(bus) is True
    return bus


class TestRejections:
    async def test_without_bind_does_not_raise_and_says_no(self):
        assert ni.on_native_text("ciao") is False

    async def test_after_reset_does_not_reuse_the_dead_loop(self):
        await _bound()
        ni.reset_native_input()
        assert ni.on_native_text("ciao") is False

    @pytest.mark.parametrize("text", ["", "   ", "\n\t "])
    async def test_empty_text(self, text: str):
        bus = await _bound()
        assert ni.on_native_text(text) is False
        assert bus.inbound == []

    async def test_beyond_the_cap(self):
        bus = await _bound()
        assert ni.on_native_text("x" * (ni.MAX_TEXT_CHARS + 1)) is False
        assert bus.inbound == []

    async def test_the_cap_is_inclusive(self):
        bus = await _bound()
        assert ni.on_native_text("x" * ni.MAX_TEXT_CHARS) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert len(bus.inbound[0].content) == ni.MAX_TEXT_CHARS

    async def test_unknown_source(self):
        """L'elenco delle sorgenti è chiuso: Kotlin non può inventare un canale."""
        bus = await _bound()
        assert ni.on_native_text("ciao", "overlay-che-non-esiste") is False
        assert bus.inbound == []

    async def test_the_cap_is_measured_on_the_clean_text(self):
        """Spazi in coda non devono far sforare un messaggio che ci sta."""
        bus = await _bound()
        assert ni.on_native_text("x" * ni.MAX_TEXT_CHARS + "   \n") is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert len(bus.inbound[0].content) == ni.MAX_TEXT_CHARS


class TestBind:
    async def test_without_bus_does_not_claim_to_be_attached(self):
        """Un log che dichiara agganciato ciò che non lo è costa una diagnosi."""
        assert ni.bind_native_input(None) is False
        assert ni.on_native_text("ciao") is False

    def test_the_gateway_hooks_it_at_startup(self):
        """Il bind vive in ``GatewayContainer.run`` e nessun test lo esercita
        end-to-end: senza questa guardia, toglierlo lascerebbe la suite verde e
        la tendina muta sul telefono. Stessa forma di
        ``test_the_agent_is_handed_the_generic_hook``.
        """
        import inspect

        from jenny.runtime.container import GatewayContainer

        source = inspect.getsource(GatewayContainer.run)
        assert "bind_native_input(self.bus)" in source

    def test_the_gateway_unbinds_it_at_every_restart(self):
        """``run_gateway`` riparte nello stesso processo: il loop del giro
        precedente è morto e i suoi riferimenti vanno buttati."""
        import inspect

        from jenny import android_entry

        source = inspect.getsource(android_entry)
        assert "reset_native_input()" in source


class TestBoundaryWithKotlin:
    """Il punto in cui un rename rompe solo sul telefono.

    Kotlin raggiunge questo modulo per **nome**, attraverso Chaquopy: né il
    compilatore Kotlin né pyright vedono quel legame, e rinominare il modulo, la
    funzione o una stringa di sorgente lascerebbe tutto verde qui e muta la
    superficie là. Queste asserzioni sono l'unico posto in cui quel legame è
    controllato.
    """

    @staticmethod
    def _gateway_service() -> str:
        return read_source(ANDROID_SRC / "GatewayService.kt")

    def test_kotlin_calls_this_module(self):
        assert 'getModule("jenny.runtime.native_input")' in self._gateway_service()
        assert ni.__name__ == "jenny.runtime.native_input"

    def test_kotlin_calls_this_function(self):
        assert 'callAttr("on_native_text"' in self._gateway_service()
        assert callable(ni.on_native_text)

    def test_kotlin_passes_source_thread_and_screen(self):
        """Quattro argomenti, in quest'ordine: testo, sorgente, tag del filo e
        riassunto della lettura dello schermo. La sorgente è una variabile da
        quando le superfici native sono due, quindi il legame vero sono le
        costanti — v. il test qui sotto."""
        assert (
            '.callAttr("on_native_text", text, source, sourceTag, screen)'
            in self._gateway_service()
        )
        assert list(inspect.signature(ni.on_native_text).parameters) == [
            "text", "source", "thread", "screen",
        ]

    def test_the_mascot_sends_the_screen_summary(self):
        """La lettura presa al tocco viaggia col testo del fumetto, e solo lì."""
        src = self._gateway_service()
        assert "ScreenSnapshots.await(SCREEN_WAIT_MS)?.summaryJson()" in src
        assert "FLOATING_DELIVERY_BUDGET_MS, screen)" in src

    @pytest.mark.parametrize(
        "kotlin_const, python_source",
        [
            ("NATIVE_SOURCE_NOTIFICATION", "SOURCE_NOTIFICATION"),
            ("NATIVE_SOURCE_FLOATING", "SOURCE_FLOATING"),
            ("NATIVE_SOURCE_WEAR", "SOURCE_WEAR"),
            ("NATIVE_SOURCE_WEAR_NOTE", "SOURCE_WEAR_NOTE"),
        ],
    )
    def test_kotlin_sources_are_recognized(self, kotlin_const, python_source):
        """Una sorgente fuori elenco viene rifiutata, in silenzio: se le due
        stringhe divergono, ogni messaggio di quella superficie viene scartato e
        nulla lo dice a compilazione."""
        value = getattr(ni, python_source)
        assert f'const val {kotlin_const} = "{value}"' in self._gateway_service()
        assert value in ni._CHANNEL_BY_SOURCE

    def test_the_mascot_delivers_from_the_same_boundary(self):
        """La seconda superficie non si è portata un percorso suo: passa dalla
        stessa funzione, con la sua sorgente."""
        src = self._gateway_service()
        assert "fun deliverFloatingText(" in src
        assert "deliverWithRetry(text, NATIVE_SOURCE_FLOATING" in src


class TestDelivery:
    async def test_happy_path(self):
        bus = await _bound()
        assert ni.on_native_text("ricordamelo domani") is True
        await asyncio.wait_for(bus.arrived.wait(), 2)

        (msg,) = bus.inbound
        assert msg.channel == NOTIFICATION_CHANNEL
        assert msg.chat_id == ni.NATIVE_CHAT_ID
        assert msg.sender_id == "user"
        assert msg.content == "ricordamelo domani"
        assert msg.metadata[ni.NATIVE_SOURCE_KEY] == ni.SOURCE_NOTIFICATION

    async def test_every_native_message_opens_a_turn_of_its_own(self):
        """L'id lega il registro dell'annulla (``agent.turn_work``): senza, una
        nota presa dalla tendina o dall'orologio non si poteva togliere."""
        from jenny.agent.turn_work import turn_id_of

        bus = await _bound()
        assert ni.on_native_text("uno") is True
        assert ni.on_native_text("due") is True
        await wait_until(lambda: len(bus.inbound) == 2)

        ids = [turn_id_of(msg.metadata) for msg in bus.inbound]
        assert all(ids) and ids[0] != ids[1]

    async def test_lands_on_the_single_conversation(self):
        """La ragione per cui questa funzionalità vale: stessa conversazione.

        Se questa asserzione cade, il testo scritto dalla tendina apre una
        sessione parallela — invisibile in chat e fuori dalla memoria di Dream.
        """
        bus = await _bound()
        ni.on_native_text("ciao")
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert bus.inbound[0].session_key == UNIFIED_SESSION_KEY

    async def test_from_a_thread_that_is_not_the_loop(self):
        """Il test che conta: è la condizione vera, Kotlin da un thread JNI.

        Da lì l'unica cosa lecita è ``call_soon_threadsafe``. Una versione che
        toccasse la coda direttamente passerebbe tutti gli altri test di questo
        file e perderebbe messaggi sul telefono.
        """
        bus = await _bound()
        ok = await asyncio.to_thread(ni.on_native_text, "scritto dal thread JNI")
        assert ok is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert bus.inbound[0].content == "scritto dal thread JNI"

    async def test_the_mascot_enters_on_its_own_channel(self):
        """Due superfici native, due canali: la risposta a una domanda scritta
        nel fumetto deve tornare **nel fumetto**, non squillare in tendina."""
        from jenny.bus.events import FLOATING_CHANNEL

        bus = await _bound()
        assert ni.on_native_text("che ore sono?", ni.SOURCE_FLOATING) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)

        (msg,) = bus.inbound
        assert msg.channel == FLOATING_CHANNEL
        assert msg.metadata[ni.NATIVE_SOURCE_KEY] == ni.SOURCE_FLOATING
        assert msg.session_key == UNIFIED_SESSION_KEY

    async def test_the_mascot_carries_no_thread(self):
        """La sua finestra è una sola: non ha schede da tenere distinte, e una
        chiave a vuoto nei metadata la dovrebbe ignorare ogni lettore a valle."""
        bus = await _bound()
        assert ni.on_native_text("ciao", ni.SOURCE_FLOATING) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert ni.NATIVE_THREAD_KEY not in bus.inbound[0].metadata

    async def test_the_watch_enters_on_its_own_channel_with_its_address(self):
        """La domanda dal polso torna al polso: canale suo, e l'indirizzo
        (``<nodo>/<id>``) viaggia nel *thread* intatto, perché solo Kotlin lo
        legge. Nessuna lettura dello schermo: quella vale solo per la mascotte."""
        from jenny.bus.events import WEAR_CHANNEL

        bus = await _bound()
        assert ni.on_native_text(
            "come stanno le piante", ni.SOURCE_WEAR, "node-1/q-42", '{"package": "x"}'
        ) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)

        (msg,) = bus.inbound
        assert msg.channel == WEAR_CHANNEL
        assert msg.metadata[ni.NATIVE_SOURCE_KEY] == ni.SOURCE_WEAR
        assert msg.metadata[ni.NATIVE_THREAD_KEY] == "node-1/q-42"
        assert msg.session_key == UNIFIED_SESSION_KEY
        from jenny.runtime.screen import SCREEN_META_KEY
        assert SCREEN_META_KEY not in msg.metadata

    async def test_the_mascot_carries_the_screen_reading(self):
        """Il riassunto della lettura presa al tocco entra nei metadata del
        turno, ridotto ai campi noti: da lì lo leggono il loop e il tool."""
        from jenny.runtime.screen import SCREEN_META_KEY

        bus = await _bound()
        summary = '{"id": "s1", "app": "Chrome", "url": "x.org/a", "extra": "no"}'
        assert ni.on_native_text("salvati questo", ni.SOURCE_FLOATING, None, summary) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert bus.inbound[0].metadata[SCREEN_META_KEY] == {
            "id": "s1", "app": "Chrome", "url": "x.org/a",
        }

    @pytest.mark.parametrize("summary", [None, "", "{not json", '{"app": "no id"}', "[1]"])
    async def test_a_missing_or_broken_reading_still_delivers_the_text(self, summary):
        """Le parole dell'utente arrivano comunque: si perde solo lo schermo."""
        from jenny.runtime.screen import SCREEN_META_KEY

        bus = await _bound()
        assert ni.on_native_text("ciao", ni.SOURCE_FLOATING, None, summary) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert SCREEN_META_KEY not in bus.inbound[0].metadata

    async def test_only_the_mascot_carries_a_screen(self):
        """Lo schermo si legge solo dal fumetto: da un'altra sorgente il
        riassunto si ignora anche se arriva."""
        from jenny.runtime.screen import SCREEN_META_KEY

        bus = await _bound()
        assert ni.on_native_text("ok", ni.SOURCE_NOTIFICATION, None, '{"id": "s1"}') is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert SCREEN_META_KEY not in bus.inbound[0].metadata

    async def test_the_thread_tag_enters_the_metadata(self):
        """È il tag della notifica da cui è partita la domanda: torna a valle e
        ci fa postare la risposta **su quella scheda**."""
        bus = await _bound()
        assert ni.on_native_text("ok", ni.SOURCE_NOTIFICATION, "cron:spesa") is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert bus.inbound[0].metadata[ni.NATIVE_THREAD_KEY] == "cron:spesa"

    @pytest.mark.parametrize("thread", [None, "", "   ", 42])
    async def test_a_missing_thread_leaves_no_empty_key(self, thread):
        """Una chiave a ``None`` è una chiave che ogni lettore a valle deve
        imparare a ignorare: meglio non scriverla."""
        bus = await _bound()
        assert ni.on_native_text("ok", ni.SOURCE_NOTIFICATION, thread) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert ni.NATIVE_THREAD_KEY not in bus.inbound[0].metadata

    async def test_the_tag_is_cleaned(self):
        bus = await _bound()
        ni.on_native_text("ok", ni.SOURCE_NOTIFICATION, "  update \n")
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert bus.inbound[0].metadata[ni.NATIVE_THREAD_KEY] == "update"

    async def test_two_messages_in_a_row_stay_two(self):
        bus = await _bound()
        assert ni.on_native_text("primo") is True
        assert ni.on_native_text("secondo") is True
        await wait_until(lambda: len(bus.inbound) == 2)
        assert [m.content for m in bus.inbound] == ["primo", "secondo"]

    async def test_the_rebind_moves_the_bus(self):
        """Un gateway che riparte nello stesso processo non deve consegnare al vecchio."""
        old = await _bound()
        fresh = FakeBus()
        ni.bind_native_input(fresh)
        ni.on_native_text("dopo il riavvio")
        await asyncio.wait_for(fresh.arrived.wait(), 2)
        assert old.inbound == []
        assert fresh.inbound[0].content == "dopo il riavvio"


class TestRepliesToANotebookApp:
    """La risposta scritta su una notifica di un quaderno che un'app conduce va a quel
    quaderno, non alla chat personale (dove Jenny non ha né la domanda né l'app)."""

    @pytest.fixture
    def driver(self, monkeypatch, tmp_path):
        from jenny.apps import voice

        class _Heard:
            def __init__(self) -> None:
                self.heard_calls: list = []
                self.conducted = {"gita"}

            async def heard(self, _workspace, notebook, text, *, origin, thread=None):
                if notebook not in self.conducted:
                    return False
                self.heard_calls.append((notebook, text, origin, thread))
                return True

        fake = _Heard()
        monkeypatch.setattr(voice, "heard", lambda *a, **k: fake.heard(*a, **k))
        monkeypatch.setattr("jenny.config.paths.get_workspace_path", lambda: tmp_path)
        return fake

    async def test_a_reply_on_a_notebooks_notification_goes_to_its_app(self, driver):
        bus = await _bound()
        tag = "project:gita|cron:Check-in"
        assert ni.on_native_text("fatto, posti 12A e 12B", ni.SOURCE_NOTIFICATION, tag) is True
        await wait_until(lambda: bool(driver.heard_calls))
        assert driver.heard_calls == [("gita", "fatto, posti 12A e 12B", NOTIFICATION_CHANNEL, tag)]
        assert bus.inbound == [], "non anche nella chat personale"

    async def test_without_a_conducting_app_it_goes_where_it_always_went(self, driver):
        bus = await _bound()
        assert ni.on_native_text("ciao", ni.SOURCE_NOTIFICATION, "project:ricette|message") is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert driver.heard_calls == [] and bus.inbound[0].session_key == UNIFIED_SESSION_KEY

    @pytest.mark.parametrize("tag", ["cron:Acqua", "project:../fuori|message", None])
    async def test_a_personal_or_forged_thread_stays_personal(self, driver, tag):
        bus = await _bound()
        assert ni.on_native_text("ciao", ni.SOURCE_NOTIFICATION, tag) is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert driver.heard_calls == []

    async def test_the_mascot_never_takes_that_road(self, driver):
        bus = await _bound()
        assert ni.on_native_text("ciao", ni.SOURCE_FLOATING, "project:gita|message") is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert driver.heard_calls == []

    async def test_an_app_that_breaks_does_not_lose_the_words(self, driver, monkeypatch):
        from jenny.apps import voice

        async def boom(*_a, **_k):
            raise RuntimeError("no")

        monkeypatch.setattr(voice, "heard", boom)
        bus = await _bound()
        assert ni.on_native_text("ciao", ni.SOURCE_NOTIFICATION, "project:gita|message") is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        assert bus.inbound[0].content == "ciao"


class TestWearNote:
    """La nota rapida dal polso: va al suo gestore, non diventa un turno, e se il
    gestore manca o cade entra come una domanda dal polso — mai persa."""

    async def test_goes_to_the_handler_and_not_to_the_bus(self):
        bus = await _bound()
        got: list[tuple[str, str | None]] = []

        async def handler(text: str, address: str | None) -> None:
            got.append((text, address))

        ni.set_wear_note_handler(handler)
        assert ni.on_native_text("  comprare il latte ", ni.SOURCE_WEAR_NOTE, "nodo/1") is True
        await wait_until(lambda: bool(got))
        assert got == [("comprare il latte", "nodo/1")]
        assert bus.inbound == []

    async def test_without_a_handler_kotlin_is_told_to_retry(self):
        bus = await _bound()
        assert ni.on_native_text("comprare il latte", ni.SOURCE_WEAR_NOTE, "nodo/1") is False
        assert bus.inbound == []

    async def test_a_failing_handler_turns_it_into_a_question(self):
        bus = await _bound()

        async def handler(text: str, address: str | None) -> None:
            raise RuntimeError("boom")

        ni.set_wear_note_handler(handler)
        assert ni.on_native_text("comprare il latte", ni.SOURCE_WEAR_NOTE, "nodo/1") is True
        await asyncio.wait_for(bus.arrived.wait(), 2)
        (msg,) = bus.inbound
        assert msg.channel == WEAR_CHANNEL
        assert msg.content == "comprare il latte"
        assert msg.metadata[ni.NATIVE_SOURCE_KEY] == ni.SOURCE_WEAR
        # La risposta torna allo stesso orologio.
        assert msg.metadata[ni.NATIVE_THREAD_KEY] == "nodo/1"

    async def test_a_reset_clears_the_handler(self):
        async def handler(text: str, address: str | None) -> None:
            return None

        ni.set_wear_note_handler(handler)
        ni.reset_native_input()
        await _bound()
        assert ni.on_native_text("x", ni.SOURCE_WEAR_NOTE, "nodo/1") is False

    def test_the_container_registers_it(self):
        from pathlib import Path

        src = (Path(ni.__file__).parent / "container.py").read_text(encoding="utf-8")
        assert "native_input.set_wear_note_handler(on_wear_note)" in src
        assert "self._wire_wear_note(config)" in src
