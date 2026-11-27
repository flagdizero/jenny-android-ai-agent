"""La terza categoria di sessione, e il confine che la tiene fuori dal diario.

Fino a ieri le sessioni erano due — lavoro interno e conversazione con l'utente —
e "chi non e' interno" bastava come definizione di "personale". Con le sessioni
progetto ne esiste una terza che e' conversazione con l'utente e **non** deve
alimentare la memoria di lungo periodo, quindi quella definizione diventa
silenziosamente sbagliata: una chiave ``project:`` non e' interna, e per la
vecchia regola risultava percio' personale, cioe' sarebbe finita in ``MEMORY.md``.

Questi test arrivano **prima** che qualcosa produca una chiave di progetto, e
usano chiavi sintetiche di proposito: il confine deve essere una proprieta della
chiave e non della UI che la sceglie, altrimenti legare la cartella alla sessione
sarebbe un cambiamento che accende una falla invece di una funzione.

Le due meta vanno lette insieme, e l'asimmetria con le sessioni interne e'
voluta: per un job cron scrivere in quella coda e' la cura di un difetto vero
(rilegge i propri run passati), per un progetto e' una perdita. Chi tocca uno dei
due rami legga ``test_dream_history_boundary.py``, che tiene ferma l'altra meta.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from loguru import logger

from jenny.agent.context import ContextBuilder
from jenny.agent.memory import Consolidator, MemoryStore
from jenny.session.keys import (
    is_internal_session_key,
    is_personal_session_key,
    is_project_session_key,
    normalize_user_session_key,
    project_session_key,
    session_kind,
)
from jenny.session.manager import Session

PERSONAL = "unified:default"
PROJECT = "project:palestra"
OTHER_PROJECT = "project:etna-guide"
CRON = "cron:job-1"
OTHER_CRON = "cron:job-2"


@pytest.fixture
def store(tmp_path):
    return MemoryStore(tmp_path)


def _inject_raw(store: MemoryStore, content: str, session_key: str) -> None:
    """Scrive una voce nella coda scavalcando il gate.

    Serve perche' il gate sulla scrittura rende impossibile creare una voce di
    progetto passando dall'API: senza questo, i test della *lettura* verificherebbero
    solo che una cosa che non puo' esistere non si vede. Una voce del genere puo'
    arrivare da una versione precedente del codice o da un file modificato a mano,
    ed e' esattamente il caso che il secondo giro di chiave deve coprire.
    """
    cursor = store._next_cursor()
    record = {
        "cursor": cursor,
        "timestamp": "2026-08-21 12:00",
        "content": content,
        "session_key": session_key,
    }
    with open(store.history_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ── la classificazione ───────────────────────────────────────────────────────


class TestTheClassificationIsTernary:
    @pytest.mark.parametrize(
        ("key", "kind"),
        [
            (PERSONAL, "personal"),
            ("websocket:qualunque", "personal"),
            (PROJECT, "project"),
            (OTHER_PROJECT, "project"),
            (CRON, "internal"),
            ("dream:20260821-1200", "internal"),
            ("subagent:abc", "internal"),
            ("gardener:orto-20260821", "internal"),
            ("internal:direct", "internal"),
        ],
    )
    def test_every_key_falls_in_exactly_one_category(self, key, kind):
        assert session_kind(key) == kind
        # E i tre predicati sono d'accordo con lei: sono la stessa funzione.
        assert is_personal_session_key(key) is (kind == "personal")
        assert is_project_session_key(key) is (kind == "project")
        assert is_internal_session_key(key) is (kind == "internal")

    @pytest.mark.parametrize(
        "key",
        ["api:vision", "system", "review:20260823", "qualcosa-di-nuovo", "websocketx:y"],
    )
    def test_an_unregistered_prefix_is_not_personal(self, key):
        """**T4.10.** Il residuo cade nel bucket prudente, non nel diario.

        Prima di oggi ``session_kind`` era: interna se il prefisso e' registrato,
        progetto se e' ``project:``, **personale tutto il resto**. Cioe' un kind
        nuovo il cui prefisso qualcuno si dimenticasse di registrare finiva nel
        solo bucket che Dream consuma (``MemoryStore.build_dream_prompt`` filtra
        su ``is_personal_session_key``): il suo contenuto entrava in
        ``MEMORY.md``, senza che nessuna riga dica da dove viene.

        Ora la terza categoria e' una whitelist vera e il residuo e' ``internal``,
        che e' il bucket "lavoro del sistema": non alimenta la memoria di lungo
        periodo e non compare negli elenchi user-facing. Un kind legittimo nuovo
        classificato cosi' si rompe **a vista** al primo giro; uno classificato
        personale non si rompe affatto, scrive nel diario e non lo si scopre.
        """
        assert not is_personal_session_key(key)
        assert session_kind(key) == "internal"

    def test_the_personal_whitelist_is_the_previous_conversation_and_keys(self):
        """Chi *puo'* alimentare ``MEMORY.md``: la sessione unica e le legacy.

        Le ``<canale>:<chat_id>`` non sono piu' sessioni, ma stanno scritte nelle
        voci di ``history.jsonl`` di prima della sessione unica ed erano la
        conversazione con l'utente: tenerle fuori dalla whitelist renderebbe
        invisibile a Dream la storia gia' sul disco.
        """
        assert is_personal_session_key(PERSONAL)
        assert is_personal_session_key("websocket:qualunque")
        assert is_personal_session_key("telegram:12345")

    def test_an_unclassified_key_says_so(self):
        """Fail-closed **e** ad alta voce: il silenzio era metà del difetto.

        Il rifiuto non e' un'eccezione di proposito: ``session_kind`` gira anche
        sul campo ``session_key`` delle voci di ``history.jsonl``, scritte da
        versioni precedenti e modificabili a mano, e un'eccezione la' farebbe
        cadere Dream e l'autocompaction su una riga vecchia. Resta il log.
        """
        from jenny.session import keys as keys_mod

        keys_mod._UNCLASSIFIED_WARNED.discard("zzsconosciuto")
        messages: list[str] = []
        sink = logger.add(lambda m: messages.append(m.record["message"]), level="WARNING")
        try:
            assert session_kind("zzsconosciuto:1") == "internal"
        finally:
            logger.remove(sink)
        assert any("zzsconosciuto:1" in m for m in messages), messages

    def test_a_project_is_neither_internal_nor_personal(self):
        """Il difetto che questa categoria esiste per chiudere.

        Prima, ``is_personal_session_key`` era ``not is_internal_session_key``, e
        una chiave di progetto passava quel filtro: la conversazione di un
        progetto sarebbe entrata nel diario personale.
        """
        assert not is_internal_session_key(PROJECT)
        assert not is_personal_session_key(PROJECT)

    def test_the_key_is_composed_in_a_single_place(self):
        assert project_session_key("palestra") == PROJECT
        assert is_project_session_key(project_session_key("qualunque-cosa"))

    def test_the_legacy_key_migration_does_not_touch_a_project(self):
        """``<canale>:<chat_id>`` collassa sulla conversazione unica, un progetto no.

        E' il motivo per cui quell'elenco e' chiuso e non un pattern: collassare
        ``project:<id>`` sulla chat personale ci farebbe girare dentro il lavoro
        di un progetto.
        """
        assert normalize_user_session_key("websocket:default") == PERSONAL
        assert normalize_user_session_key(PROJECT) == PROJECT


# ── la scrittura ─────────────────────────────────────────────────────────────


class TestTheWritePassesWithItsKey:
    """**Cambiato l'08/09/2026.** Fino a quel giorno questa classe si chiamava
    ``TestLaScritturaEChiusa`` e provava il contrario: un progetto non scriveva
    affatto in questa coda, e l'isolamento era un'*assenza*.

    Il cancello guardava l'asse sbagliato. La riga dichiarata e' «chi sei viaggia,
    dove altro lavori no» — una regola sulla **categoria del fatto** — e quello era
    un cancello sull'**origine della sessione**: un fatto identitario detto dentro
    un progetto e' identita', cioe' la classe autorizzata a viaggiare, e veniva
    fermato lo stesso. Misurato sul telefono: 39 righe su 72 dei journal di
    progetto erano fatti sulla persona, e 18 su 23 campionati non stavano in
    nessun file di memoria.

    L'isolamento adesso e' **una chiave piu' una destinazione**, ed e' piu'
    stretto e non piu' largo: la chiave tiene la voce fuori da ogni prompt (la
    classe qui sotto), la destinazione riduce la cassetta di Dream a ``USER.md``
    (``TestTheToolboxOfAProjectRun``). Chi togliesse una delle due deve
    rimettere il cancello.
    """

    def test_a_project_writes_with_its_own_key(self, store):
        cursor = store.append_history("cosa detta dentro il progetto", session_key=PROJECT)

        assert cursor > 0
        record = json.loads(store.history_file.read_text(encoding="utf-8").splitlines()[-1])
        assert record["content"] == "cosa detta dentro il progetto"
        # **La chiave e' meta' della garanzia.** Una voce di progetto scritta senza
        # la sua chiave sarebbe indistinguibile da una personale: entrerebbe in
        # ogni prompt e Dream la estrarrebbe con le regole sbagliate.
        assert record["session_key"] == PROJECT

    def test_there_is_one_cursor_and_it_advances_for_all(self, store):
        """Una filigrana sola, e non una per tipo.

        Il batch resta omogeneo scegliendo *quali* voci prendere
        (``TestUnBatchNonMescolaIDueTipi``), non tenendo due cursori: due
        filigrane su un file append-only che si puo' correggere a mano possono
        divergere, e una divergenza li' si paga in voci mai lette.
        """
        personal_cursor = store.append_history("fatto personale", session_key=PERSONAL)

        project_cursor = store.append_history("cosa di progetto", session_key=PROJECT)

        assert project_cursor == personal_cursor + 1

    def test_the_raw_dump_passes_too(self, store):
        """``raw_archive`` e' il ramo di fallback quando la chiamata LLM fallisce.

        Passa dallo stesso imbuto, ed e' la ragione per cui la decisione sta in
        ``append_history`` e non in ``Consolidator.archive``: quando il cancello
        c'era, aprire solo il ramo felice avrebbe lasciato chiuso quello che
        scatta quando le cose vanno male — e vale identico adesso, in tutti e due
        i versi.
        """
        store.raw_archive(
            [{"role": "user", "content": "una cosa personale detta in un progetto"}],
            session_key=PROJECT,
        )

        record = json.loads(store.history_file.read_text(encoding="utf-8").splitlines()[-1])
        assert record["session_key"] == PROJECT

    def test_an_internal_session_still_writes(self, store):
        """L'asimmetria, fissata: non e' una dimenticanza da "sistemare".

        Un job cron rilegge le proprie voci in questa coda — e' cosi che si
        ricorda dei run passati. Chiudere anche questa scrittura romperebbe la
        cura dell'amnesia dei job ricorrenti.
        """
        cursor = store.append_history("il job ha girato", session_key=CRON)

        assert cursor > 0
        assert "il job ha girato" in store.history_file.read_text(encoding="utf-8")

    def test_an_entry_without_key_still_writes(self, store):
        """Il campo e' opzionale: il gate non deve trasformare l'assenza in un rifiuto."""
        assert store.append_history("voce senza attribuzione") > 0


# ── la lettura ───────────────────────────────────────────────────────────────


class TestTheReadIsAnAbsence:
    def test_a_project_does_not_read_the_tail(self, store):
        store.append_history("fatto personale", session_key=PERSONAL)
        store.append_history("voce di un job", session_key=CRON)

        assert store.read_recent_history_for_prompt(0, session_key=PROJECT) == []

    def test_not_even_its_own_entries(self, store):
        """Non "niente di altrui": proprio niente.

        Un progetto non condivide la finestra — il cursore di Dream — quindi non
        ha senso che ci legga dentro nemmeno le voci che porterebbero la sua
        chiave. La continuita di un progetto vive nella sua sessione e nei suoi
        file.
        """
        _inject_raw(store, "vecchia voce del progetto", PROJECT)

        assert store.read_recent_history_for_prompt(0, session_key=PROJECT) == []

    def test_a_personal_session_does_not_see_a_project_entry(self, store):
        """Il secondo giro di chiave: la whitelist, non la negazione.

        Con la vecchia condizione (``not e' interna``) una voce di progetto
        finita nel file — da una versione precedente, o scritta a mano — sarebbe
        entrata nel prompt di *ogni* sessione.
        """
        store.append_history("fatto personale", session_key=PERSONAL)
        _inject_raw(store, "roba del progetto", PROJECT)

        entries = store.read_recent_history_for_prompt(0, session_key=PERSONAL)

        contents = [e["content"] for e in entries]
        assert "fatto personale" in contents
        assert "roba del progetto" not in contents

    def test_an_internal_session_does_not_see_a_project_entry(self, store):
        store.append_history("voce mia", session_key=CRON)
        _inject_raw(store, "roba del progetto", PROJECT)

        contents = [
            e["content"] for e in store.read_recent_history_for_prompt(0, session_key=CRON)
        ]
        assert "voce mia" in contents
        assert "roba del progetto" not in contents

    def test_the_ternary_rule_of_an_internal_session_remains(self, store):
        """Le proprie voci *piu* la conversazione personale, e non quelle di un altro job."""
        store.append_history("conversazione personale", session_key=PERSONAL)
        store.append_history("voce mia", session_key=CRON)
        store.append_history("voce di un altro job", session_key=OTHER_CRON)

        contents = [
            e["content"] for e in store.read_recent_history_for_prompt(0, session_key=CRON)
        ]
        assert "conversazione personale" in contents
        assert "voce mia" in contents
        assert "voce di un altro job" not in contents

    def test_without_key_everything_is_read(self, store):
        """``session_key=None`` e' l'accesso non filtrato di chi non e' un turno."""
        store.append_history("personale", session_key=PERSONAL)
        store.append_history("interna", session_key=CRON)

        assert len(store.read_recent_history_for_prompt(0, session_key=None)) == 2


# ── Dream ────────────────────────────────────────────────────────────────────


class TestDreamDoesNotSeeAProject:
    def test_a_project_entry_is_not_material_for_the_main_chat(self, store, tmp_path):
        """Il registro e' uno, i posti no.

        Quel che una sessione di progetto scrive nella coda non e' materia del
        passaggio di Dream sulla chat principale: la casa di quel fatto sono le
        pagine del suo quaderno, e un passaggio che lo raccogliesse qui porterebbe
        inventario di progetto nella memoria personale.
        """
        from types import SimpleNamespace

        from jenny.agent import dream
        from jenny.session.manager import SessionManager
        from jenny.session.places import main_place

        store.append_history("- [durable] fatto personale", session_key=PERSONAL)
        store.append_history("- [durable] fatto detto in un progetto", session_key=PROJECT)
        agent = SimpleNamespace(
            sessions=SessionManager(tmp_path), context=SimpleNamespace(memory=store))

        material = dream.gather(agent, main_place(tmp_path))

        assert any("fatto personale" in line for line in material.loose)
        assert not any("detto in un progetto" in line for line in material.loose)


# ── il prompt di un turno ────────────────────────────────────────────────────


class TestTheProjectPrompt:
    pytestmark = pytest.mark.usefixtures("_configure_jenny_workspace")

    def test_has_no_recent_history_block(self, tmp_path):
        """Non un blocco filtrato: nessun blocco.

        E' la forma che il piano chiede, e la ragione e' che un'assenza non si
        puo' sbagliare mentre un filtro si.
        """
        workspace = tmp_path / "workspace"
        workspace.mkdir(parents=True)
        builder = ContextBuilder(workspace)
        builder.memory.append_history("storia personale", session_key=PERSONAL)
        builder.memory.append_history("storia di un job", session_key=CRON)

        prompt = builder.build_system_prompt(session_key=PROJECT)

        assert "# Recent History" not in prompt
        assert "storia personale" not in prompt
        assert "storia di un job" not in prompt

    def test_the_personal_conversation_has_none_either_and_internal_work_does(self, tmp_path):
        """Una conversazione dell'utente ha il proprio riassunto e il diario;
        «Recent History» resta al lavoro interno, che non ha una conversazione
        sua (un promemoria che deve sapere cosa si è detto di recente)."""
        workspace = tmp_path / "workspace"
        workspace.mkdir(parents=True)
        builder = ContextBuilder(workspace)
        builder.memory.append_history("storia personale", session_key=PERSONAL)

        assert "# Recent History" not in builder.build_system_prompt(session_key=PERSONAL)
        internal = builder.build_system_prompt(session_key="cron:job-1")
        assert "# Recent History" in internal and "storia personale" in internal

# ── la compattazione, che deve continuare a funzionare ───────────────────────


@pytest.fixture
def consolidator(store):
    """Consolidator con un provider finto: il riassunto e' una costante."""
    provider = MagicMock()
    provider.chat_with_retry = AsyncMock(
        return_value=MagicMock(content="riassunto della conversazione", finish_reason="stop")
    )
    return Consolidator(
        store=store,
        provider=provider,
        model="test-model",
        sessions=MagicMock(save=MagicMock()),
        context_window_tokens=100_000,
        build_messages=MagicMock(return_value=[]),
        get_tool_definitions=MagicMock(return_value=[]),
        max_completion_tokens=100,
    )


class TestProjectCompactionWorks:
    """La meta che si rompe se si chiude la cosa sbagliata.

    Un progetto **si compatta** — e' il modello di Claude Code, una
    conversazione sola che quando diventa lunga viene riassunta e va avanti. Quel
    che non deve fare e' mandare il riassunto nella coda del diario. Se qualcuno
    chiudesse la compattazione invece della scrittura, un progetto riaperto dopo
    mesi non avrebbe piu niente in mano, e nessun test lo direbbe: sarebbero solo
    dei messaggi in meno.
    """

    async def test_the_summary_is_produced_and_the_queue_receives_it_with_the_key(
        self, consolidator, store
    ):
        """Il rovescio del vecchio ``...ma_la_coda_non_lo_riceve``.

        E' il riassunto della compattazione a diventare la materia prima da cui
        Dream estrae i fatti sulla persona: senza questo passaggio la corsia
        esiste e non trasporta niente.
        """
        summary = await consolidator.archive(
            [{"role": "user", "content": "una lunga conversazione sul progetto"}],
            session_key=PROJECT,
        )

        assert summary == "riassunto della conversazione"
        record = json.loads(store.history_file.read_text(encoding="utf-8").splitlines()[-1])
        assert record["content"] == "riassunto della conversazione"
        assert record["session_key"] == PROJECT

    async def test_the_summary_ends_up_in_the_session_metadata(
        self, consolidator, store
    ):
        """E' da lì che il turno dopo lo rilegge, non dalla coda.

        Per questo chiudere la scrittura non costa niente alla compattazione:
        ``_last_summary`` e la sessione sono la stessa cosa, e la coda non c'entra.
        """
        session = Session(key=PROJECT)

        summary = await consolidator.archive(
            [{"role": "user", "content": "conversazione"}], session_key=session.key
        )
        consolidator._persist_summaries(session, [summary])

        assert session.metadata["_last_summary"]["text"].endswith("\nriassunto della conversazione")

    async def test_for_the_personal_conversation_the_tail_receives_it(
        self, consolidator, store
    ):
        """Controllo: il consolidamento non ha smesso di scrivere per tutti."""
        await consolidator.archive(
            [{"role": "user", "content": "una conversazione"}], session_key=PERSONAL
        )

        assert "riassunto della conversazione" in store.history_file.read_text("utf-8")
