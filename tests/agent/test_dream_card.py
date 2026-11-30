"""La scheda di un riordino che ha tolto qualcosa (``jenny.agent.dream_card``).

Pagine inventate: il repo è pubblico.
"""

from __future__ import annotations

from jenny.agent import anchors, dream, dream_card

RICETTE = """# Ricette della nonna

Le ricette di casa, come le scriveva lei.

## 1. Pasta e fagioli

Fagioli borlotti, ammollo di una notte.

## 3. Ragù della domenica

Tre ore di cottura, 500 g di macinato misto.

### Varianti

Con la salsiccia di Bertolini.

## 4. Crostata

Marmellata di albicocche.
"""

# Il riordino ha tolto il ragù con le sue varianti, ha lasciato il resto, e ha
# spostato una nota nella sua sezione (non è sparita: c'è ancora, altrove).
RICETTE_DOPO = """# Ricette della nonna

Le ricette di casa, come le scriveva lei.

## 1. Pasta e fagioli

Fagioli borlotti, ammollo di una notte.

## 4. Crostata

Marmellata di albicocche.
"""


def _dropped(before: str, after: str) -> frozenset[str]:
    return anchors.delta(before, after)[0]


def test_plain_reads_a_line_as_a_person_does() -> None:
    assert dream_card.plain("## 3. Ragù **della** domenica") == "3. Ragù della domenica"
    assert dream_card.plain("- 2026-11-26 18:02 — [said] Comprato da [[Bertolini|lui]]") == (
        "Comprato da lui")
    assert dream_card.plain("Vedi [la pagina](x.md) e `codice`") == "Vedi la pagina e codice"


def test_a_removed_section_is_one_part_with_its_subsections() -> None:
    parts = dream_card.lost_parts(RICETTE, RICETTE_DOPO, _dropped(RICETTE, RICETTE_DOPO))
    assert parts == {"items": [{"kind": "section", "head": "3. Ragù della domenica",
                                "ex": "Tre ore di cottura, 500 g di macinato misto."}],
                     "more": 0}


def test_a_line_moved_elsewhere_is_not_lost() -> None:
    """Una nota in fondo che il riordino ha scritto dentro una frase della sua sezione."""
    before = ("# Orto\n\n## Pomodori\n\nPiantati a marzo nell'aiuola grande.\n\n"
              "- 2026-11-26 18:02 — [said] Concime comprato da Bertolini\n")
    after = ("# Orto\n\n## Pomodori\n\nPiantati a marzo nell'aiuola grande. "
             "Concime comprato da Bertolini.\n")
    assert not any(dream_card._gone(before.splitlines(), after.splitlines()))
    # Una riga corta non si cerca dentro un'altra: si troverebbe per caso.
    assert dream_card._gone(["Piantati."], ["Piantati a marzo."]) == [True]


def test_only_parts_that_carried_a_dropped_name_count() -> None:
    before = "# Note\n\nUna frase riscritta senza nomi.\n\nPagato 42 euro a Bertolini.\n"
    after = "# Note\n\nUna frase scritta meglio, senza nomi.\n"
    parts = dream_card.lost_parts(before, after, _dropped(before, after))
    assert parts["items"] == [{"kind": "text", "head": "Pagato 42 euro a Bertolini."}]


def test_a_name_dropped_from_a_line_that_stayed_is_named_as_written() -> None:
    before = "# Note\n\nPagato a Bertolini.\n"
    after = "# Note\n\nPagato.\n"
    dropped = _dropped(before, after)
    parts = dream_card.lost_parts(before, after, dropped)
    # La riga c'è ancora, riscritta: niente parte da mostrare, solo il nome.
    assert parts["items"][-1]["kind"] in {"text", "names"}
    assert "Bertolini" in parts["items"][-1]["head"]


def test_nothing_dropped_is_no_parts() -> None:
    assert dream_card.lost_parts(RICETTE, RICETTE_DOPO, ()) == {"items": [], "more": 0}


def test_too_many_parts_are_counted() -> None:
    before = "# Elenco\n\n" + "\n\nseparatore\n\n".join(f"Voce {n} da Bertolini {n * 7}" for n in
                                                     range(dream_card.MAX_ITEMS + 3)) + "\n"
    after = "# Elenco\n\n" + "\n\nseparatore\n\n".join("x" for _ in range(dream_card.MAX_ITEMS + 3))
    parts = dream_card.lost_parts(before, after, _dropped(before, after))
    assert len(parts["items"]) == dream_card.MAX_ITEMS and parts["more"] >= 1


def test_the_card_names_every_page_that_lost_something() -> None:
    lost = {"Ricette della nonna": ("bertolini",), "Spesa": ("42",)}
    parts = {"Ricette della nonna": {"items": [{"kind": "section", "head": "3. Ragù"}], "more": 2}}
    card = dream_card.card("nb:cucina", "t-1", lost, parts, tell="Ho unito due sezioni.")
    assert card is not None
    assert card["turn"] == "t-1" and card["place"] == "nb:cucina" and card["at"] > 0
    assert card["tell"] == "Ho unito due sezioni."
    assert card["pages"] == [
        {"title": "Ricette della nonna", "items": [{"kind": "section", "head": "3. Ragù"}], "more": 2},
        # Senza parti trovate, i nomi: la scheda non resta mai vuota.
        {"title": "Spesa", "items": [{"kind": "names", "head": "42"}], "more": 0},
    ]
    assert dream_card.card("nb:cucina", "t-1", {}, {}) is None


def test_before_and_after_marks_what_is_gone_and_cuts_the_rest() -> None:
    long_before = RICETTE + "".join(f"\n## Ricetta {n}\n\nTesto {n}.\n" for n in range(10))
    long_after = RICETTE_DOPO + "".join(f"\n## Ricetta {n}\n\nTesto {n}.\n" for n in range(10))
    rows = dream_card.view(long_before, long_after)
    gone = [r["text"] for r in rows if r.get("gone")]
    assert gone == ["3. Ragù della domenica", "Tre ore di cottura, 500 g di macinato misto.",
                    "Varianti", "Con la salsiccia di Bertolini."]
    # Le righe uguali lontane diventano un salto, che dice quali titoli salta.
    gaps = [r["gap"] for r in rows if "gap" in r]
    assert gaps and "Ricetta 0" in gaps[-1] or "4. Crostata" in gaps[-1]
    assert len(rows) < len(long_before.splitlines())
    assert dream_card.view(RICETTE, RICETTE) == []


def test_a_whole_section_removed_counts_even_without_a_name() -> None:
    """Il caso del banco (30/11): cade «Ada» dall'introduzione, e la sezione del
    ragù sparisce intera senza nomi né numeri. «Ho tolto una parte» contava male."""
    before = ("# Ricette\n\nLe ricette della nonna Ada.\n\n## 2. Brodo\nCappone e sedano.\n\n"
              "## 3. Ragù della domenica\nSoffritto lento, poi il pomodoro.\n")
    after = "# Ricette\n\nLe ricette di casa.\n\n## 2. Brodo\nCappone e sedano.\n"
    dropped = _dropped(before, after)
    assert dropped == {"ada"}   # la sezione del ragù non porta via nessun nome
    parts = dream_card.lost_parts(before, after, dropped)
    assert [i["head"] for i in parts["items"]] == ["Le ricette della nonna Ada.",
                                                   "3. Ragù della domenica"]
    # Un titolo tolto col testo rimasto sotto un altro titolo non è una perdita.
    merged = "# Ricette\n\nLe ricette di casa.\n\n## 2. Brodo\nCappone e sedano.\n" \
             "Soffritto lento, poi il pomodoro.\n"
    parts = dream_card.lost_parts(before, merged, _dropped(before, merged))
    assert [i["head"] for i in parts["items"]] == ["Le ricette della nonna Ada."]


def test_a_rewritten_line_and_a_settled_note_are_not_red() -> None:
    """Il caso di jenny_s22 (30/11): il riordino scrive la nota nell'apertura del
    ragù con parole sue, e porta via le tre sottosezioni. In «Prima e dopo» la
    frase riscritta e la nota non sono perse: in rosso solo le sottosezioni."""
    before = ("# Ricette della nonna\n\n## 2. Ragù della domenica\n\n"
              "Soffritto lento, poi macinato misto e un bicchiere di latte prima del pomodoro.\n\n"
              "### Varianti\n\n"
              "Con la salsiccia della macelleria Bertolini, 300 g per mezzo chilo di macinato.\n\n"
              "### Conservazione\n\nIn barattoli da 250 ml, si tiene in freezer fino a 3 mesi.\n\n"
              "## 3. Crostata\n\nMarmellata di albicocche.\n\n<!-- jenny:notes -->\n"
              "- 2026-11-30 17:29 — [said] Nel ragù la nonna metteva anche un chiodo di "
              "garofano nel soffritto\n")
    after = ("# Ricette della nonna\n\n## 2. Ragù della domenica\n\n"
             "Soffritto lento con un chiodo di garofano, poi macinato misto e un bicchiere di "
             "latte prima del pomodoro.\n\n## 3. Crostata\n\nMarmellata di albicocche.\n")
    gone = [r["text"] for r in dream_card.view(before, after) if r.get("gone")]
    assert gone == ["Varianti",
                    "Con la salsiccia della macelleria Bertolini, 300 g per mezzo chilo di macinato.",
                    "Conservazione", "In barattoli da 250 ml, si tiene in freezer fino a 3 mesi."]
    # Come fa il passaggio (``dream._facts``): l'ora di una nota non è un nome caduto.
    dropped = anchors.delta(dream._facts(before), dream._facts(after))[0]
    parts = dream_card.lost_parts(before, after, dropped)
    assert [i["head"] for i in parts["items"]] == ["Varianti", "Conservazione"]


def test_a_rewritten_line_that_lost_a_name_is_still_red() -> None:
    before = "# Note\n\n## Spesa\n\nPagato 42 euro a Bertolini per la carne.\n\n## Altro\n\nNiente.\n"
    after = "# Note\n\n## Spesa\n\nPagato 42 euro per la carne.\n\n## Altro\n\nNiente.\n"
    gone = [r["text"] for r in dream_card.view(before, after) if r.get("gone")]
    assert gone == ["Pagato 42 euro a Bertolini per la carne."]
    # Una nota tolta davvero resta rossa anche senza nomi.
    noted = after + "\n<!-- jenny:notes -->\n- 2026-11-30 10:00 — [said] Comprare il basilico fresco\n"
    gone = [r["text"] for r in dream_card.view(noted, after) if r.get("gone")]
    assert gone == ["Comprare il basilico fresco"]
