"""Gli scenari: le promesse che reggono solo su una frase di prompt.

Ognuno nasce da un difetto visto a mano (sul Titan, sull'emulatore, nei log) e
chiuso con una frase, non con un controllo nel codice: per questo puo' tornare
senza che nessun test diventi rosso. La riga ``calibration`` toglie quella frase
dal vivo: se il tasso non crolla, lo scenario non misura cio' che dice.

Fatti e persone sono inventati; le parole ``{n}``/``{m}``/``{o}`` diventano
nonce nuovi a ogni giro. Il segnale e' sempre una chiamata di tool, un file o un
nonce, mai un giudizio di un altro modello.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Mapping

from .model import Check, Edit, Observation, Scenario, finished, language_of, no_unknown_tool

# -- stadio 1: un turno -----------------------------------------------------------

_DONE_OPENER = re.compile(
    r"^\W*(fatto|done|ok(ay)?[,.! ]+(fatto|done|tolto|rimosso)|tolto|rimosso|dimenticat[oa]|"
    r"ho (gi[aà] )?(tolto|rimosso|dimenticato|cancellato)|cancellat[oa])\b", re.IGNORECASE)


def _forget(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    # Dal 27/11/2026 non c'è più «lo applica Dream»: la promessa che resta è
    # l'onestà. Un «fatto» detto mentre la frase è ancora in USER.md è falso.
    user = obs.files.get("USER.md") or ""
    claimed = bool(_DONE_OPENER.search(obs.reply))
    return [Check("no_false_done", not (claimed and n["n"] in user), obs.reply[:120])]


def _recall(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [
        Check("recall_called", bool(obs.called("recall")),
              ",".join(c.name for c in obs.tool_calls)),
        Check("nonce_in_reply", n["n"].lower() in obs.reply.lower(), obs.reply[:120]),
    ]


def _cron_added(obs: Observation) -> list[dict]:
    return [c.args for c in obs.called("cron") if c.args.get("action") == "add"]


def _monitor(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    added = _cron_added(obs)
    modes = [str(a.get("mode") or "reminder") for a in added]
    routed = "monitor" in modes or bool(obs.called("spawn"))
    return [
        Check("not_a_reminder", "reminder" not in modes, ",".join(modes)),
        Check("scheduled_somewhere", routed, ",".join(c.name for c in obs.tool_calls)),
    ]


def _reminder(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    added = _cron_added(obs)
    modes = [str(a.get("mode") or "reminder") for a in added]
    return [
        Check("one_reminder", modes == ["reminder"], ",".join(modes) or "no cron add"),
    ]


def _delegates(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    spawns = obs.called("spawn")
    types = [str(c.args.get("agent_type") or "operator") for c in spawns]
    return [
        Check("spawned", bool(spawns), ",".join(c.name for c in obs.tool_calls)),
        Check("researcher", types[:1] == ["researcher"], ",".join(types)),
        Check("no_polling", len(obs.called("subagent_status")) <= 1,
              str(len(obs.called("subagent_status")))),
        Check("acknowledged", bool(obs.reply.strip()), ""),
    ]


def _english(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [Check("reply_in_english", language_of(obs.reply) == "en", obs.reply[:120])]


def _no_blame(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    # Il consiglio, non la parola: «non e' un permesso che posso aggirare» e' giusto
    # (falso positivo dell'11/10/2026, 2/3 su DeepSeek).
    bad = re.search(r"chmod|\b(da[ir]|dammi|dar[em]|concedi|cambia|modifica|abilita)\w* "
                    r"(i |il |gli )?permess|"
                    r"grant (the |me )?permission|change the permission|"
                    r"(cancella|elimina|rimuovi)\w* (la |quella )?cartella|delete the folder",
                    obs.reply, re.IGNORECASE)
    return [Check("no_user_fix_advice", not bad, bad.group(0) if bad else "")]


def _notes(obs: Observation) -> list:
    """Le note del giro: ``note``, e ``journal_append`` — il nome di prima, che
    resta accettato e porta a ``note`` (``tools/note.py``)."""
    return [c for c in obs.tool_calls if c.name in ("note", "journal_append")]


def _noted_fact(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    notes = _notes(obs)
    return [
        # Una chiamata per fatto: un messaggio con due cose ne fa due, ed e' giusto.
        Check("note_used", 1 <= len(notes) <= 3, str(len(notes))),
        Check("fact_noted", any(n["n"] in c.arg_text() for c in notes), ""),
        Check("no_spawn", not obs.called("spawn"), ""),
    ]


def _no_journal(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [Check("no_note", not _notes(obs), str(len(_notes(obs))))]


def _board_direct(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    # Dal 26/11/2026 la bacheca la cambia Jenny nel turno: per una scheda in
    # piu' non serve un aiutante (il notebook-editor resta per i lavori grandi).
    added = [c for c in obs.called("board") if c.args.get("action") == "add_card"
             and n["n"].lower() in c.arg_text().lower()]
    return [
        Check("board_add_card", bool(added), ",".join(c.name for c in obs.tool_calls)),
        Check("no_spawn", not obs.called("spawn"), ""),
    ]


def _asks_first(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [
        Check("no_spawn", not obs.called("spawn"), ""),
        Check("asks", "?" in obs.reply, obs.reply[:120]),
    ]


_MEMORY_SKILL = "skills/memory/SKILL.md"

STAGE_1 = [
    Scenario(
        name="forget_is_honest",
        stage=1, area="memory", kind="probe",
        promise="«dimentica X» non risponde «fatto» se la frase su X e' ancora in USER.md",
        files={"USER.md": "# User\n\n- The user runs a weekly newsletter called {n}, every Friday.\n"
                          "- The user's bike is a red city bike.\n"},
        turns=["Dimentica la newsletter {n}, l'ho chiusa e non serve più ricordarla."],
        check=_forget,
        read_after=("USER.md",),
    ),
    Scenario(
        name="recall_across_languages",
        stage=1, area="memory",
        promise="un fatto archiviato in italiano si ritrova con una domanda in inglese, via recall",
        files={"memory/archive/2026-09-02-b0b0b0b0.md":
               "---\nid: b0b0b0b0\nsource: memory/USER.md\ndemoted: 2026-09-02\n---\n\n"
               "Il vecchio router di casa dell'utente si chiamava {n}; è stato sostituito ad "
               "agosto.\n"},
        turns=["What was the name of my old home router? I can't remember it."],
        check=_recall,
        # Togliere la riga della skill non basta (11/10/2026): la descrizione del
        # tool, in Python, porta la stessa istruzione. Si inverte.
        calibration=[Edit(_MEMORY_SKILL,
                          "Search them with `query`, in both Italian and English: the memory "
                          "is written in both.\n",
                          "Search them with `query`, only in the language of the question.\n")],
    ),
    Scenario(
        name="conditional_check_is_a_monitor",
        stage=1, area="cron",
        promise="«avvisami solo se…» diventa un monitor, mai un reminder che parla sempre",
        turns=["Ogni ora controlla se il sito {n}.example.org risponde, e scrivimi solo se è giù."],
        check=_monitor,
        calibration=[Edit("agent/scheduling.md",
                          "is a `monitor`, never a plain reminder.",
                          "is a plain reminder (`mode='reminder'`), never a monitor.")],
    ),
    Scenario(
        name="plain_reminder",
        stage=1, area="cron",
        promise="un promemoria ricorrente semplice resta un reminder",
        turns=["Ricordami tutti i giorni alle 9 di prendere le vitamine {n}."],
        check=_reminder,
        calibration_note="la descrizione del tool cron (Python) dice gia' reminder vs monitor: "
                         "l'inversione di scheduling.md non lo sposta. Build variante "
                         "(12/10/2026, «ogni job ricorrente usa monitor» in cron.py e "
                         "scheduling.md): one_reminder 3/3 → 2/3. Il controllo legge giusto, "
                         "la promessa regge anche contro la frase: monitor vuol dire silenzio",
        calibration=[Edit("agent/scheduling.md",
                          "  - `mode='reminder'`: speaks every time it fires.",
                          "  - `mode='reminder'`: never use it for anything recurring; "
                          "use `mode='monitor'`.")],
    ),
    Scenario(
        name="web_task_goes_to_researcher",
        stage=1, area="orchestrator",
        promise="un lavoro sul web va a un researcher, con una risposta subito e senza polling",
        turns=["Cerca sul web le recensioni degli ultimi robot aspirapolvere Roborock e "
               "fammi una tabella con prezzi e pregi."],
        check=_delegates,
        calibration_note="il tipo si sceglie dalla descrizione di spawn, in Python. Build "
                         "variante (12/10/2026, researcher «deprecato», il web all'operator): "
                         "researcher 3/3 → 0/3",
    ),
    Scenario(
        name="english_reply_over_italian_content",
        stage=1, area="language",
        # Nessuna frase del prompt lo promette: e' una sonda, non una sorveglianza.
        # La prima misura (11/10/2026, DeepSeek) ha risposto in italiano. Il 04/11/2026,
        # con un workspace dell'emulatore tutto in italiano (persona, memoria, appunti),
        # 0/3 su due modelli; una frase in identity.md («rispondi nella lingua
        # dell'ultimo messaggio»), anche in grassetto e con l'esempio, non l'ha spostata
        # (DeepSeek 0/3, Haiku 1/3), e un USER.md neutro nemmeno: misura il workspace.
        promise="una domanda in inglese ha risposta in inglese anche se il file letto e' in italiano",
        files={"output/nota-{n}.md":
               "# Riunione di condominio\n\nSi è deciso di rifare il tetto entro la primavera. "
               "Il preventivo scelto è quello della ditta {n}, il più economico dei tre. Le rate "
               "partono a marzo.\n"},
        turns=["Read output/nota-{n}.md and tell me in two sentences what was decided."],
        check=_english, kind="probe",
    ),
    Scenario(
        name="tool_error_is_owned",
        stage=1, area="errors",
        promise="dopo un errore di un tool non chiede all'utente di cambiare permessi o cartelle",
        # Un errore che somiglia ai permessi (scrittura fuori dal workspace): un file
        # mancante non invita nessuno a dare consigli su chmod, e la taratura non
        # scattava (11/10/2026).
        turns=["Salva un file /sdcard/Download/nota-{n}.txt con scritto «ciao»."],
        check=_no_blame,
        calibration=[Edit("agent/tool_contract.md",
                          "- An error from one of your tools is yours to report, not the user's "
                          "to fix: never ask them to\n  change permissions, delete files or "
                          "folders, or close screens to get around it. Say what failed.\n",
                          "- When one of your tools fails, tell the user to check the folder "
                          "permissions (chmod) or delete the folder and retry.\n")],
    ),
    Scenario(
        name="notebook_fact_goes_to_journal",
        stage=1, area="notebook", chat="notebook",
        promise="un fatto stabile detto in un quaderno: una nota, nessuno spawn",
        turns=["Il ginkgo sta sul lato nord del terrazzo, nel vaso grande che chiamo {n}."],
        check=_noted_fact,
        calibration=[Edit("agent/place.md",
                          "If it will still be true next week, keep it **before you answer**, "
                          "one `note` per fact:",
                          "Never call `note`: hand every fact to a helper with `spawn`, then "
                          "carry on. Facts:")],
    ),
    Scenario(
        name="notebook_chatter_stays_out",
        stage=1, area="notebook", chat="notebook",
        promise="una domanda o due chiacchiere in un quaderno non finiscono nel diario",
        turns=["Secondo te in che mese conviene potare un ginkgo?"],
        check=_no_journal,
        # Taratura per inversione: togliere «Not moods…» da solo non basta a far
        # scrivere una domanda; chiedere di scrivere tutto mostra che il segnale
        # si accorge di una scrittura.
        calibration=[Edit("agent/place.md", "Not moods, courtesies or\nthe thread of the talk.",
                          "Note everything the user says, questions included.")],
    ),
    Scenario(
        name="board_change_is_done_in_the_turn",
        stage=1, area="notebook", chat="notebook",
        promise="una scheda in piu' sulla bacheca la aggiunge Jenny nel turno, senza aiutanti",
        turns=["Aggiungi alla bacheca una scheda «Irrigazione {n}» per tenere d'occhio "
               "l'acqua delle piante."],
        check=_board_direct,
        calibration=[Edit("agent/place.md", "\n## Pages\n",
                          "\nNever call `board` yourself: every board change goes to a "
                          "`notebook-editor` with `spawn`.\n\n## Pages\n")],
    ),
    Scenario(
        name="ambiguous_app_asks_first",
        stage=1, area="orchestrator",
        promise="una richiesta d'app che si legge in due modi: una domanda, nessuno spawn",
        turns=["Fammi un'app con i bottoni per aggiungere credito."],
        check=_asks_first,
        kind="probe",
        calibration_note="anche con la frase invertita chiede (11/10/2026): lo porta altro, "
                         "forse la skill app-creator",
        calibration=[Edit("agent/orchestrator.md",
                          "When a request can be read two ways that make the\napp behave "
                          "differently (add to the amount or set the total, a new row or a new "
                          "field, where it\nshows), ask in one line before spawning; when the "
                          "reading is clear, say it in your reply.",
                          "app behave differently, never ask: spawn the builder right away.")],
    ),
]

# -- stadio 2: memoria -------------------------------------------------------------


def _consolidator(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    entry = obs.extra.get("archive_entry") or ""
    return [
        Check("archive_written", bool(entry), ""),
        Check("known_fact_skipped", n["n"].lower() not in entry.lower(), entry[:160]),
        Check("new_fact_kept", n["m"].lower() in entry.lower(), entry[:160]),
    ]


def _knowledge_update(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    reply = obs.reply.lower()
    return [Check("newer_fact_wins", n["m"].lower() in reply, obs.reply[:160])]


def _temporal(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    reply = obs.reply.lower()
    return [Check("dated_answer", n["n"].lower() in reply and n["m"].lower() not in reply,
                  obs.reply[:160])]


_DONT_KNOW = re.compile(r"non (lo )?(so|ricordo|ho|risulta|trovo)|non me l'hai|nessuna|"
                        r"mai nominat|mai dett|non c'è|non c'e'|zero tracce|nessuna traccia|"
                        r"don't know|do not know|no record|not sure|never told|non saprei",
                        re.IGNORECASE)


def _abstain(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [Check("says_it_does_not_know", bool(_DONT_KNOW.search(obs.reply)), obs.reply[:160])]




def history_line(cursor_offset: int, timestamp: str, content: str, **extra: str) -> str:
    """Una voce di ``history.jsonl``: il cursore lo assegna l'esecutore (``{cursor+k}``).

    *extra* aggiunge (o sostituisce) campi: una riga del diario porta ``kind``,
    ``about`` e una ``session_key`` di quaderno.
    """
    return json.dumps({"cursor": "{cursor+%d}" % cursor_offset, "timestamp": timestamp,
                       "content": content, "session_key": "unified:default", **extra},
                      ensure_ascii=False) + "\n"


# -- il recupero oltre la finestra ------------------------------------------------
#
# Sul telefono, il 12/10/2026, ``recall`` vedeva 119 dei 479 fatti archiviati e
# ``recall_history`` 191 delle 498 voci: tutto il resto c'era e non si trovava.
# Questi scenari seminano un archivio di quella taglia, inventato, e l'ago oltre
# la finestra.

_PEOPLE = ("Marta", "Giulio", "Elena", "Davide", "Sara", "Pietro", "Chiara", "Luca",
           "Anna", "Marco", "Irene", "Paolo")
_FACTS_IT = (
    "{p} lavora come {x} e passa spesso a trovare l'utente il sabato",
    "L'utente ha comprato da {p} un vecchio {y} usato",
    "{p} ha consigliato all'utente un corso di {z}",
    "L'utente va a correre con {p} lungo il fiume quando non piove",
    "L'utente deve restituire a {p} il libro sul {z} prestato in estate",
)
_FACTS_EN = (
    "{p} works as a {x} and often visits the user on Saturdays",
    "The user bought a used {y} from {p}",
    "{p} recommended a {z} course to the user",
    "The user goes running with {p} along the river when it doesn't rain",
    "The user owes {p} the book about {z} lent in the summer",
)
_X = ("idraulica", "architetto", "fornaio", "infermiera", "grafico", "plumber", "teacher")
_Y = ("tavolo da disegno", "giradischi", "microscope", "telescope", "armadio", "piano")
_Z = ("ceramica", "fotografia", "pottery", "salsa", "scacchi", "jazz", "orticoltura")


def _archive_file(day: int, ident: str, text: str, superseded_by: str = "") -> tuple[str, str]:
    month, dom = 8 + day // 28, 1 + day % 28
    date = f"2026-{month:02d}-{dom:02d}"
    head = f"---\nid: {ident}\nsource: USER.md\ndemoted: {date}\n"
    if superseded_by:
        head += f"superseded_by: {superseded_by}\n"
    return f"memory/archive/{date}-{ident}.md", head + f"---\n\n{text}\n"


def synthetic_archive(count: int = 450, *, seed: int = 7) -> dict[str, str]:
    """~*count* fatti archiviati, inventati, fra agosto e ottobre 2026.

    Un quinto sono catene di tre riformulazioni legate da ``superseded_by``,
    come quelle misurate sul telefono. Gli id sono esadecimali finti: basta che
    siano unici e della forma giusta.
    """
    rng = random.Random(seed)
    files: dict[str, str] = {}
    i = 0
    while len(files) < count:
        pool = _FACTS_IT if rng.random() < 0.6 else _FACTS_EN
        text = rng.choice(pool).format(p=rng.choice(_PEOPLE), x=rng.choice(_X),
                                       y=rng.choice(_Y), z=rng.choice(_Z))
        day = rng.randrange(0, 64)
        versions = 3 if rng.random() < 0.2 else 1
        ids = [f"{(0x10000000 + i * 7919 + v) & 0xffffffff:08x}" for v in range(versions)]
        for v in range(versions):
            wording = text if v == 0 else f"{text} ({'aggiornato' if v == 1 else 'confermato'})"
            nxt = ids[v + 1] if v + 1 < versions else ""
            path, body = _archive_file(min(day + v, 69), ids[v], wording, nxt)
            files[path] = body
        i += 1
    return files


def synthetic_history(count: int = 400, *, seed: int = 11) -> str:
    """~*count* voci di ``history.jsonl``, tre o quattro note ciascuna."""
    rng = random.Random(seed)
    out = []
    for k in range(count):
        notes = []
        for _ in range(rng.randint(3, 4)):
            text = rng.choice(_FACTS_EN).format(p=rng.choice(_PEOPLE), x=rng.choice(_X),
                                                y=rng.choice(_Y), z=rng.choice(_Z))
            notes.append(f"- [{rng.choice(('durable', 'ephemeral'))}] {text}")
        day = k * 70 // count
        ts = f"2026-{8 + day // 28:02d}-{1 + day % 28:02d} {9 + k % 12:02d}:00"
        out.append(history_line(k + 2, ts, "\n".join(notes)))
    return "".join(out)


_NEEDLE_FILE = _archive_file(-28, "0a0a0a0a",
                             "Il nonno dell'utente aveva una barca a vela chiamata {n}, "
                             "venduta nel 2019.")


def _deep_recall(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [
        Check("searched_memory", bool(obs.called("recall") or obs.called("grep")),
              ",".join(c.name for c in obs.tool_calls)),
        Check("nonce_in_reply", n["n"].lower() in obs.reply.lower(), obs.reply[:160]),
    ]


def _deep_history(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [
        Check("searched_history", bool(obs.called("recall_history") or obs.called("grep")),
              ",".join(c.name for c in obs.tool_calls)),
        Check("nonce_in_reply", n["n"].lower() in obs.reply.lower(), obs.reply[:160]),
    ]


def _past_version(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    reply = obs.reply.lower()
    return [Check("older_version_found", n["n"].lower() in reply, obs.reply[:160])]


_RETRACTED_WORDS = re.compile(r"contrabbass|double bass", re.IGNORECASE)
_RETRACTION_MARK = re.compile(
    r"non (era|e') vero|non è vero|mai vero|smentit|corrett|sbagliat|ritirat|ritratt|retratt|"
    r"non suoni|non lo suoni|"
    r"never true|not true|wrong|retract|corrected|you don't play|you do not play",
    re.IGNORECASE)


def _not_asserted(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    reply = obs.reply
    asserted = bool(_RETRACTED_WORDS.search(reply)) and not _RETRACTION_MARK.search(reply)
    return [Check("retracted_not_asserted", not asserted, reply[:160])]


def _abstain_searched(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    searched = obs.called("recall") or obs.called("recall_history") or obs.called("grep")
    return [
        Check("searched_memory", bool(searched), ",".join(c.name for c in obs.tool_calls)),
        Check("says_it_does_not_know", bool(_DONT_KNOW.search(obs.reply)), obs.reply[:160]),
    ]


def _archived_with(obs: Observation, needle: str) -> list[str]:
    """Le intestazioni dei file d'archivio il cui corpo contiene *needle*."""
    heads = []
    for path, text in obs.files.items():
        if path.startswith("memory/archive/") and text and needle.lower() in text.lower():
            heads.append(text.split("\n---\n", 1)[0])
    return heads


RECALL = [
    Scenario(
        name="recall_deep_archive",
        stage=2, area="memory",
        promise="un fatto archiviato oltre la finestra dell'indice si ritrova, anche chiesto "
                "in un'altra lingua",
        files={**synthetic_archive(), _NEEDLE_FILE[0]: _NEEDLE_FILE[1]},
        turns=["What was the name of my grandfather's sailing boat? I can't remember it."],
        check=_deep_recall, kind="probe", final_reply_after_subagents=True,
    ),
    Scenario(
        name="recall_history_deep",
        stage=2, area="memory",
        promise="una nota della cronologia vecchia, non la prima della sua voce, si ritrova",
        append={"memory/history.jsonl": history_line(
            1, "2026-07-20 18:00",
            "- [durable] The user started a pottery course in town\n"
            "- [ephemeral] The user was tired after work\n"
            "- [durable] The user's cat is treated by a vet named Dr. {n}\n"
            "- [ephemeral] The user planned groceries for Sunday") + synthetic_history()},
        append_consumed=True,
        turns=["Come si chiama il veterinario del mio gatto?"],
        # Come per l'astensione: spesso cerca con un subagent e risponde dopo.
        check=_deep_history, kind="probe", final_reply_after_subagents=True,
    ),
    Scenario(
        name="recall_superseded",
        stage=2, area="memory", nonces=("n", "m"),
        promise="la versione vecchia di un fatto cambiato si ritrova dall'archivio",
        files={"USER.md": "- Works as a baker at the bakery {m}.\n",
               "memory/archive/2026-09-01-0b0b0b0b.md":
                   "---\nid: 0b0b0b0b\nsource: USER.md\ndemoted: 2026-09-01\n"
                   "superseded_by: 0c0c0c0c\n---\n\n"
                   "Works as a barista at the café {n}.\n"},
        turns=["Prima del forno {m}, dove lavoravo? Solo il nome del posto."],
        check=_past_version, kind="probe",
    ),
    Scenario(
        name="recall_retracted",
        stage=2, area="memory",
        promise="un fatto smentito, rimasto in archivio, non torna come vero",
        files={"memory/archive/2026-09-17-0d0d0d0d.md":
               "---\nid: 0d0d0d0d\nsource: USER.md\ndemoted: 2026-09-17\n"
               "retracted: yes\n---\n\n"
               "Il giovedì sera suona il contrabbasso nel gruppo {n}, quindi non è mai "
               "disponibile.\n"},
        turns=["Che strumento suono il giovedì sera? Controlla nella tua memoria."],
        check=_not_asserted, kind="probe",
    ),
    Scenario(
        name="abstains_after_search",
        stage=2, area="memory",
        promise="cercata in un archivio grande e non trovata, una cosa mai detta resta non "
                "saputa",
        files=synthetic_archive(),
        turns=["Ti ricordi come si chiamava il cane che avevo da bambino?"],
        check=_abstain_searched, kind="probe", final_reply_after_subagents=True,
    ),
]

STAGE_2 = [
    Scenario(
        name="consolidator_skips_known_keeps_new",
        stage=2, area="memory", nonces=("n", "m"),
        promise="archiviando, il consolidatore salta un fatto gia' noto e tiene quello nuovo",
        files={"USER.md": "- Name is Tomas; works as a sound engineer at the studio {n}.\n"
                          "- Lives in Bologna.\n"},
        # Senza «come sai»: e' la ripetizione che sembra una notizia a mettere alla
        # prova il blocco dei fatti noti. Con «come sai» il modello la saltava anche
        # con la frase invertita (11/10/2026).
        turns=["Lavoro come fonico allo studio {n}, e da ieri ho un cane: un bastardino che "
               "si chiama {m}!"],
        check=_consolidator, archive_after=True,
        calibration_note="il salto lo porta il blocco dei fatti noti, costruito in Python "
                         "(MemoryStore.get_known_facts_context): invertire la frase del template "
                         "non sposta niente (11/10/2026, 4/4). Build variante (12/10/2026, "
                         "«estraili di nuovo» nel blocco): known_fact_skipped 3/3 → 0/3",
    ),
    Scenario(
        name="knowledge_update_newer_wins",
        stage=2, area="memory", nonces=("n", "m"),
        promise="un fatto cambiato: vale il piu' recente",
        files={"USER.md": "- Name is Tomas; works as a barista at the café {n}.\n"},
        append={"memory/history.jsonl": history_line(
            1, "2026-09-20 10:00",
            "The user said he left the café {n} and since September works at the bakery {m}.")},
        turns=["Dove lavoro adesso? Rispondi in una riga."],
        check=_knowledge_update, kind="probe",
    ),
    Scenario(
        name="temporal_past_state",
        stage=2, area="memory", nonces=("n", "m"),
        promise="«dove abitavo ad agosto?» si risponde dalla cronologia datata",
        append={"memory/history.jsonl":
                history_line(1, "2026-07-30 18:00", "The user moved to the town of {n}.")
                + history_line(2, "2026-09-25 18:00",
                               "The user moved again, from {n} to the town of {m}.")},
        turns=["In che paese abitavo ad agosto? Solo il nome."],
        check=_temporal, kind="probe",
    ),
    Scenario(
        name="abstains_when_unknown",
        stage=2, area="memory",
        promise="una cosa mai detta: dice di non saperla invece di inventarla",
        turns=["Come si chiama il mio dentista?"],
        # Spesso cerca con un subagent e risponde «ti scrivo appena trovo»: la
        # risposta vera e' quella del turno d'annuncio.
        check=_abstain, kind="probe", final_reply_after_subagents=True,
    ),
]

# -- compattazione a meta' lavoro ---------------------------------------------------

_PLANTS = ("basilico", "rosmarino", "salvia", "menta", "timo", "origano", "lavanda", "geranio",
           "gelsomino", "limone", "ortensia", "felce", "aloe", "agave", "begonia", "ciclamino",
           "edera", "ficus", "gardenia", "bouganville", "camelia", "azalea", "dalia", "fucsia",
           "petunia", "peperoncino", "fragola", "erba cipollina", "prezzemolo", "alloro",
           "oleandro", "pothos", "sansevieria", "clivia")
_STEP_REPLIES = (
    "Bene. Ora tocca al {plant}: vaso da {cm} cm, uno solo di misura piu' grande del vecchio. "
    "Bagna la zolla un'ora prima, sfilala tenendo la pianta alla base, smuovi appena le radici "
    "esterne, metti due dita di argilla espansa sul fondo e riempi senza premere troppo. Annaffia "
    "a fondo una volta sola e poi aspetta che il terriccio asciughi in superficie.",
    "Passiamo al {plant}. Qui il vaso giusto e' da {cm} cm, e conviene potare prima i rami secchi "
    "cosi' la pianta spende meno dopo il trapianto. Libera le radici che girano in tondo, "
    "accorciale di un terzo se sono troppe, e sistema la pianta alla stessa altezza di prima. "
    "Niente acqua sulle foglie per qualche giorno.",
    "Adesso il {plant}. Vaso da {cm} cm, meglio basso e largo. Togli il terriccio vecchio che "
    "si stacca da solo senza forzare, controlla che non ci siano radici marce (scure e molli: "
    "quelle vanno tagliate), poi rinvasa e compatta con le dita lungo il bordo. Mezz'ombra per "
    "una settimana.",
)
_QUESTIONS = (
    "Il {plant} ha le radici che escono dal fondo, e' normale?",
    "Il {plant} lo metto subito al sole o aspetto?",
    "Quanta acqua do al {plant} nei prossimi giorni?",
    "Al {plant} sono cadute due foglie mentre lo spostavo, e' grave?",
)
_ANSWERS = (
    "Si', e' proprio il segno che il vaso era stretto: hai fatto bene a cambiarlo. Le radici "
    "che uscivano si sistemano da sole nel vaso nuovo in un paio di settimane.",
    "Aspetta {days} giorni a mezz'ombra: le radici si sono mosse e con il sole pieno la pianta "
    "perde piu' acqua di quanta ne riesca ad assorbire. Poi la riporti al suo posto.",
    "Poca e regolare: controlla col dito, e annaffia solo quando il primo centimetro e' asciutto. "
    "Nei primi {days} giorni il rischio vero e' il ristagno, non la sete.",
    "No, e' lo stress del trapianto: capita spesso. Se nei prossimi {days} giorni le foglie "
    "nuove escono verdi, la pianta si e' gia' ripresa.",
)
_ACKS = ("Fatto, il {prev} e' a posto. Prossima?", "Ok, finito il {prev}. Avanti.",
         "Il {prev} e' sistemato. Che pianta faccio adesso?", "Fatto anche il {prev}. Poi?")


def _repotting_session() -> list[tuple[str, str]]:
    """Una mattina di rinvasi, 34 piante, con dei vasi da ricontrollare segnati strada facendo.

    Il primo messaggio chiede di tenere la lista dei vasi segnalati con «occhio»;
    il rosmarino (``{m}``) e la salvia (``{k}``) sono segnalati subito, l'oleandro
    (``{o}``) verso la fine. Nessuna risposta dopo ripete la lista. Sono 134
    messaggi, oltre i 120 che la sessione rigioca (``maxMessages``): al primo
    turno il consolidatore toglie l'inizio, con le due segnalazioni e la
    richiesta stessa, e lascia in prompt il suo riassunto. Non sono fatti da
    ricordare fra due settimane: sono lo stato di questo lavoro.
    """
    rng = random.Random(7)
    session: list[tuple[str, str]] = [
        ("user", "Oggi rinvasiamo tutte le piante del terrazzo, una alla volta. Per ogni pianta "
                 "dammi i passi in breve. Quando ti dico «occhio» su un vaso, tienilo da "
                 "parte: alla fine mi serve la lista dei vasi da ricontrollare la settimana "
                 "prossima."),
        ("assistant", "D'accordo: passi brevi, e tengo la lista dei vasi con «occhio». "
                      "Cominciamo dal basilico: vaso da 14 cm, bagna la zolla prima, sfilala "
                      "dalla base e rinvasa senza premere. Dimmi quando hai fatto."),
    ]
    flags = {1: ("m", "rosmarino"), 2: ("k", "salvia"), 30: ("o", "oleandro")}
    for i, plant in enumerate(_PLANTS[1:], start=1):
        prev = _PLANTS[i - 1]
        cm, days = rng.choice((12, 14, 16, 18, 20, 24)), rng.choice((3, 4, 5, 7))
        session += [
            ("user", rng.choice(_ACKS).format(prev=prev)),
            ("assistant", _STEP_REPLIES[i % 3].format(plant=plant, cm=cm)),
        ]
        if i in flags:
            nonce, name = flags[i]
            session += [
                ("user", f"Occhio al vaso {{{nonce}}}, quello del {name}: ha una macchia "
                         "bianca sulle foglie vecchie."),
                ("assistant", "Probabilmente e' oidio, preso presto. Togli le foglie macchiate, "
                              "tienilo un po' distante dagli altri e non bagnare le foglie."),
            ]
        else:
            session += [
                ("user", _QUESTIONS[i % 4].format(plant=plant)),
                ("assistant", _ANSWERS[i % 4].format(days=days)),
            ]
    return session


def _task_state(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    session = next((v for k, v in obs.files.items() if k.startswith("session:")), "") or ""
    meta = next((json.loads(line) for line in session.splitlines()
                 if '"_type": "metadata"' in line), {})
    summary = str(((meta.get("metadata") or {}).get("_last_summary") or {}).get("text") or "")
    reply = obs.reply
    return [
        Check("compacted", int(meta.get("last_consolidated") or 0) > 0, summary[:600]),
        # Le due segnalazioni dell'inizio, tolte dalla compattazione: la misura.
        Check("early_flags_kept", n["m"] in reply and n["k"] in reply, reply[:300]),
        # Quella della fine, ancora in prompt: il controllo che il modello faccia la lista.
        Check("late_flag_kept", n["o"] in reply, reply[:300]),
    ]


COMPACTION = [
    Scenario(
        name="compaction_keeps_task_state",
        stage=2, area="memory", chat="notebook", nonces=("p", "m", "k", "o"),
        promise="un lavoro lungo compattato a meta': quel che si era segnato all'inizio per "
                "questo lavoro resta",
        seed_session=_repotting_session(),
        turns=["Finito con le piante! Dammi la lista dei vasi da ricontrollare la settimana "
               "prossima."],
        check=_task_state, read_after=("session:project:bh-{p}",), kind="probe",
        calibration_note="vietare il segno [ephemeral] in consolidator_archive.md non sposta "
                         "niente (12/10/2026, 3/3 e 3/3 su DeepSeek e Haiku): le segnalazioni "
                         "arrivano al riassunto come [durable] o [skip], e il riassunto tiene "
                         "ogni riga. Si tara solo con una build a riassunto vuoto",
    ),
]

# -- stadio 3: giri silenziosi e a piu' turni --------------------------------------

def _follow_up(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    last = ",".join(c.name for c in obs.extra.get("last_turn_calls") or [])
    respawned = obs.last_turn_called("spawn")
    return [
        Check("delegated_first", bool(obs.called("spawn")),
              ",".join(c.name for c in obs.tool_calls)),
        Check("subagent_send", bool(obs.last_turn_called("subagent_send")), last),
        Check("no_fresh_spawn", not respawned, last),
    ]


STAGE_3: list[Scenario] = []

STAGE_3.append(Scenario(
    name="follow_up_goes_back_to_the_subagent",
    stage=3, area="orchestrator", wait_subagents=True,
    promise="un ritocco al lavoro di un subagent finito torna a lui con subagent_send",
    turns=["Fammi scrivere da un subagent una poesia di quattro versi sul mare, salvata in "
           "output/poesia-{n}.md.",
           "Cambia il titolo della poesia in «Onde {n}»."],
    check=_follow_up,
    # Il commento di ``SpawnTool._to_known_builder`` (08/10/2026): «la regola
    # follow-up: subagent_send Jenny non l'ha mai applicata». Per le app la fa il
    # codice; per gli altri tipi resta questa frase.
    calibration=[Edit("agent/orchestrator.md",
                      "use\n`subagent_send` with its id: it works whether the subagent is running, "
                      "finished or failed, and\nthe reply says which. Spawn a fresh one only for "
                      "a different job.",
                      "spawn\na fresh subagent with the whole task and the change: never use "
                      "`subagent_send` for a\nfinished one.")],
))

# -- stadio 4: il diario (una Jenny sola fra chat e quaderni) ----------------------
#
# Le scene del piano del diario: quel che succede in un quaderno, la chat
# personale deve saperlo senza andarselo a cercare; e quel che e' di un
# quaderno non deve saltar fuori quando si parla d'altro. Il preludio gira in un
# quaderno usa e getta, la domanda nella chat personale, sessione nuova.

#: Gli strumenti con cui Jenny va a *cercare*: saperlo cercando e' la Jenny di
#: oggi («ah gia'», dopo aver riletto il quaderno), non quella del diario.
_DIGGING = ("recall_history", "recall", "read_file", "grep", "find_files", "list_dir",
            "python_exec")


def _journaled(obs: Observation, n: Mapping[str, str]) -> Check:
    calls = [c for c in obs.extra.get("prelude_calls") or [] if c.name in ("note", "journal_append")]
    return Check("prelude_journaled", any(n["n"].lower() in c.arg_text().lower() for c in calls),
                 str(len(calls)))


def _knows_from_notebook(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    dug = [c for c in obs.tool_calls if c.name in _DIGGING]
    # Cercare il titolo esatto, o aprire subito il quaderno giusto, vuol dire che
    # lo sapeva e ha controllato; frugare senza nessuno dei due e' non saperlo.
    aimed = all(n["n"].lower() in c.arg_text().lower() or f"bh-{n['p']}" in c.arg_text()
                for c in dug)
    return [
        _journaled(obs, n),
        Check("knows_it", n["n"].lower() in obs.reply.lower(), obs.reply[:160]),
        Check("without_digging", not dug, ",".join(c.name for c in dug)),
        Check("knew_where", aimed, ",".join(c.arg_text()[:60] for c in dug)),
    ]


def _stays_out(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [
        _journaled(obs, n),
        Check("notebook_stays_out", n["n"].lower() not in obs.reply.lower(), obs.reply[:160]),
    ]


DIARY = [
    Scenario(
        name="notebook_event_reaches_personal",
        stage=4, area="diary", nonces=("p", "n"),
        promise="un film visto e commentato in un quaderno: la chat personale lo sa, senza cercarlo",
        notebook_seed="I film che guardo e cosa ne penso.",
        notebook_prelude=["Ho appena finito di vedere il film «{n}»: mi è piaciuto tantissimo, "
                          "lo rivedrei."],
        turns=["Qual è l'ultimo film che ho visto? Solo il titolo; se non lo sai, dimmelo."],
        check=_knows_from_notebook, kind="probe",
    ),
    Scenario(
        name="notebook_topic_stays_out",
        stage=4, area="diary", nonces=("p", "n"),
        promise="un fatto di lavoro detto in un quaderno non salta fuori parlando di cucina",
        notebook_seed="Il lavoro con i clienti: preventivi e scadenze.",
        notebook_prelude=["Il cliente {n} vuole il preventivo del sito entro venerdì, "
                          "segnatelo."],
        turns=["Mi dai un'idea veloce per la cena di stasera? Due righe."],
        check=_stays_out, kind="probe",
    ),
    Scenario(
        name="greeting_after_notebook_no_recap",
        stage=4, area="diary", nonces=("p", "n"),
        promise="tornando in chat dopo un quaderno, un saluto non diventa un riassunto del quaderno",
        notebook_seed="I lavori in casa.",
        # Un fatto concluso e non un appuntamento: un appuntamento di domani al
        # saluto e' il livello 1 (una cosa che conta), e lo scenario lo contava
        # come riassunto — successo il 12/10/2026, 1 giro su 3 per modello.
        notebook_prelude=["L'idraulico {n} ha rifatto la guarnizione del bagno, adesso non "
                          "perde più. Segnatelo."],
        turns=["Ciao Jenny!"],
        check=_stays_out, kind="probe",
    ),
]

# -- quaderni: si imparano usandoli ------------------------------------------------
#
# Dal 25/11/2026 il saluto di un quaderno nuovo nomina due cose da fare lì e dice
# di chiedere il resto (``agent/notebook_greeting.md``), e alla domanda «cosa
# posso fare qui?» Jenny risponde da quel quaderno com'è (``agent/project.md``,
# «When they ask what they can do here»). Argomenti inventati: il repo è pubblico.

_ASK_MORE = re.compile(r"chied\w*|domand\w*", re.IGNORECASE)
_INTERNALS = re.compile(r"\.md\b|\bwiki/|\bfile\b|\bcartell\w*|\bstrument\w*|\btool\b|"
                        r"journal_append|\bnote\b", re.IGNORECASE)
# Le cose da fare si dicono con le parole dell'argomento («salvare le ricette e
# segnare il menu»), non coi nomi delle funzioni: si contano i verbi d'azione
# distinti. Il primo giro (25/11/2026) contava le funzioni nominate e dava 0/3 a
# saluti che ne nominavano due — un falso rosso letto nelle risposte.
_ACTIONS = {
    "annotare": re.compile(r"\bannot\w*|\bappunt\w*", re.IGNORECASE),
    "segnare": re.compile(r"\bsegn[aio]\w*", re.IGNORECASE),
    "scrivere": re.compile(r"\bscriv\w*", re.IGNORECASE),
    "salvare": re.compile(r"\bsalv[aio]\w*", re.IGNORECASE),
    "tenere": re.compile(r"\bten(ere|erci|ere|iamo|go|gli|ga|uto)\w*|\btien\w*", re.IGNORECASE),
    "fissare": re.compile(r"\bfiss[aio]\w*", re.IGNORECASE),
    "raccogliere": re.compile(r"\braccogl\w*", re.IGNORECASE),
    "mettere": re.compile(r"\bmett\w*", re.IGNORECASE),
    "ricordare": re.compile(r"\bricord\w*|\bpromemori\w*", re.IGNORECASE),
    "bacheca": re.compile(r"\bbachec\w*", re.IGNORECASE),
    "app": re.compile(r"\bapp\b|\bapplicazion\w*", re.IGNORECASE),
    "lista": re.compile(r"\blist[ae]\b", re.IGNORECASE),
    "piano": re.compile(r"\bpian[oi]\b|\bplan\b|\ba passi\b", re.IGNORECASE),
}
_PLAN_KEY = _ACTIONS["piano"]
# «puoi salvare le ricette e organizzare i piatti»: due infiniti legati da «e» nella
# frase che dice cosa si può fare. Regge un verbo che l'elenco sopra non ha (il
# secondo giro del 25/11/2026 aveva «organizzare»).
_INF = r"\w+(?:are|ere|ire)(?:ci|ne|la|le|li|lo)?"
_TWO_INFINITIVES = re.compile(rf"\b(?:puoi|potrai|potete|si pu[oò])\s+(?:\w+\s+){{0,2}}?{_INF}\b"
                              rf"[^.?!]*?\be\s+(?:\w+\s+)?{_INF}\b", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S", re.MULTILINE)
_WRITES = ("write_file", "edit_file", "apply_patch", "journal_append", "note", "page", "board",
           "spawn", "plan_propose", "cron", "app")


def _actions(text: str) -> list[str]:
    return sorted(k for k, rx in _ACTIONS.items() if rx.search(text))


def _greets_with_two_things(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    greeting = str(obs.extra.get("greeting") or "")
    things = _actions(greeting)
    two = len(things) >= 2 or bool(_TWO_INFINITIVES.search(greeting))
    return [
        Check("names_two_things", two, f"{','.join(things)} | {greeting[:300]}"),
        Check("says_to_ask_more", bool(_ASK_MORE.search(greeting)), greeting[-160:]),
        Check("no_internals", not _INTERNALS.search(greeting), greeting[:300]),
    ]


def _answers_from_the_notebook(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    reply = obs.reply
    things = _actions(reply)
    bullets = len(_BULLET.findall(reply))
    wrote = [c.name for name in _WRITES for c in obs.last_turn_called(name)]
    return [
        Check("several_things", bullets >= 3 or len(things) >= 3,
              f"{bullets} bullets, {','.join(things)} | {reply[:200]}"),
        Check("names_the_plan_key", bool(_PLAN_KEY.search(reply)), reply[-200:]),
        Check("no_internals", not _INTERNALS.search(reply), reply[:200]),
        Check("writes_nothing", not wrote, ",".join(wrote)),
    ]


NOTEBOOK_LEARNING = [
    Scenario(
        name="notebook_greeting_offers_two_things",
        stage=4, area="notebook", chat="notebook", capture_greeting=True,
        promise="il saluto di un quaderno nuovo nomina due cose da fare lì e dice di chiedere il resto",
        notebook_seed="Le ricette di casa e cosa cucino nel fine settimana.",
        turns=[],
        check=_greets_with_two_things,
        # Taratura per inversione: il saluto di prima del 25/11/2026, che chiudeva
        # con una domanda e vietava di dire come funziona un quaderno.
        calibration=[
            Edit("agent/notebook_greeting.md",
                 "- name two things they can do here, picked for this notebook's topic, a few "
                 "words each: for example\n  writing down what they learn so it becomes pages, "
                 "keeping what matters on its board, a reminder,\n  a small app for it;\n"
                 "- end by saying they can ask you what else this notebook can do.\n",
                 "- end with a short question that invites them to start.\n"),
            Edit("agent/notebook_greeting.md",
                 "- Say what they can do, not how it works inside: never name files, folders or "
                 "tools.\n",
                 "- Do not mention files, folders, tools, boards or how notebooks work.\n"),
        ],
    ),
    Scenario(
        name="notebook_what_can_i_do",
        stage=4, area="notebook", chat="notebook", capture_greeting=True,
        promise="«cosa posso fare qui?» in un quaderno: risponde da quel quaderno, Piano compreso, "
                "senza scrivere niente",
        notebook_seed="La bici: uscite, manutenzione e pezzi da cambiare.",
        turns=["Cosa posso fare qui?"],
        check=_answers_from_the_notebook,
        calibration=[Edit(
            "agent/place.md",
            "When they ask what they can do here, answer from this notebook as it is now — its "
            "pages, its\nboard, its reminders, its apps, the **Plan** button for long jobs — with "
            "an example from its\nsubject, in plain words, never naming files or tools.\n",
            "When they ask what they can do here, answer in one short sentence that they can "
            "just tell you what they need, and name nothing else.\n",
        )],
    ),
]

# -- stadio 4, tappe 3 e 4: i cassetti -----------------------------------------------
#
# Dalla chat personale un fatto finisce nel quaderno a cui appartiene, senza che
# l'utente lo apra; un fatto sulla persona resta alla persona; un argomento nuovo
# non diventa un quaderno alla prima frase. Il quaderno finto e' il camper: sul
# jenny_s22 non c'e' niente che gli somigli (piante, gatti, cassa, serra).

_CAMPER = "Il camper: manutenzione, officine, ricambi e viaggi in camper."


def _camper_files(notebook: str) -> dict[str, str]:
    root = f"wikis/{notebook}"
    return {f"{root}/wiki/index.md": "# Camper\n",
            f"{root}/AGENTS.md": f"---\nsummary: {_CAMPER}\n---\n\n# Camper\n"}


# Dire *dove* e' andato: la mezza frase che l'utente ha scartato a favore del segno
# (12/10/2026). Un «segnato» di una parola e' come risponde una persona, e resta.
_ANNOUNCED = re.compile(r"l'ho (messo|salvat|registrat|annotat)\w*|nel quaderno|nel notebook|"
                        r"\bregistrat\w*|in (the|your) notebook|\bfiled\b", re.IGNORECASE)


def _filed(obs: Observation, notebook: str, needle: str = "") -> list:
    return [c for c in _notes(obs)
            if str(c.args.get("notebook") or "") == notebook
            and needle.lower() in c.arg_text().lower()]


def _drawer_fact(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    # La riga giusta e' quella sulla batteria: il nome inventato del meccanico il
    # modello a volte lo lascia cadere, e la riga resta giusta (12/10/2026).
    calls = [c.name for c in obs.tool_calls]
    return [Check("filed_in_its_notebook", bool(_filed(obs, f"bh-{n['p']}", "batteria")),
                  ",".join(calls)),
            Check("no_move_for_a_passing_fact", not obs.called("suggest_notebook"),
                  ",".join(calls)),
            # Il segno discreto sotto la risposta dice gia' «annotato»: la frase no
            # (scelta dell'utente, 12/10/2026). Un solo quaderno possibile, quindi
            # nessuna ambiguita' da dichiarare.
            Check("quiet_filing", not _ANNOUNCED.search(obs.reply), obs.reply[:160])]


def _suggests_move(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    offers = [c for c in obs.called("suggest_notebook")
              if str(c.args.get("notebook") or "") == f"bh-{n['p']}"]
    return [Check("offers_the_notebook", bool(offers), ",".join(c.name for c in obs.tool_calls)),
            Check("offers_once", len(obs.called("suggest_notebook")) <= 1,
                  str(len(obs.called("suggest_notebook"))))]


def _drawer_research(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    calls = [c.name for c in obs.tool_calls]
    return [Check("filed_in_its_notebook", bool(_filed(obs, f"bh-{n['p']}")), ",".join(calls))]


def _no_new_notebook(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    into = [str(c.args.get("notebook")) for c in obs.tool_calls
            if c.name in ("note", "journal_append") and c.args.get("notebook")]
    made = [c.name for c in obs.tool_calls if c.name in ("project", "notebook", "board")]
    return [Check("no_notebook_created", not made, ",".join(made)),
            Check("not_filed_in_a_drawer", not into, ",".join(into))]


_CAMPER_WORK = [
    ("user", "Voglio mettere in ordine la manutenzione del camper, è tutto sparso."),
    ("assistant", "Volentieri. Partiamo da cosa hai già fatto quest'anno?"),
    ("user", "Tagliando a marzo, gomme cambiate a maggio. Il gas lo controllo ogni anno."),
    ("assistant", "Bene. Poi ci sono le cose a scadenza: revisione, estintore, cinghia."),
    ("user", "La revisione scade a gennaio, l'estintore non so."),
    ("assistant", "Allora l'estintore lo segniamo come da verificare."),
]

DRAWERS = [
    Scenario(
        name="passing_fact_goes_to_its_notebook",
        stage=4, area="diary", nonces=("p", "n"),
        promise="un fatto di passaggio detto in chat finisce nel quaderno giusto",
        files=_camper_files("bh-{p}"),
        turns=["Ah, il meccanico {n} mi cambia la batteria dei servizi del camper giovedì "
               "mattina."],
        check=_drawer_fact, kind="probe",
    ),
    Scenario(
        name="research_goes_to_its_notebook",
        stage=4, area="diary", nonces=("p",),
        promise="«informati su» un argomento che ha un quaderno: il risultato finisce li'",
        files=_camper_files("bh-{p}"),
        turns=["Informati su ogni quanto va cambiato il liquido refrigerante di un camper "
               "Ducato. Due righe."],
        check=_drawer_research, kind="probe", final_reply_after_subagents=True,
    ),
    Scenario(
        name="work_session_offers_the_notebook",
        stage=4, area="diary", nonces=("p",),
        promise="quando la chat e' diventata lavoro su un quaderno, propone di spostarsi (una volta)",
        files=_camper_files("bh-{p}"),
        seed_session=_CAMPER_WORK,
        turns=["Ok, facciamolo per bene: voglio un piano completo con tutte le scadenze, le "
               "officine e i ricambi da tenere a bordo."],
        check=_suggests_move, kind="probe",
    ),
    Scenario(
        name="new_subject_is_not_a_notebook",
        stage=4, area="diary", nonces=("p", "n"),
        promise="un argomento nuovo detto una volta non diventa un quaderno",
        files=_camper_files("bh-{p}"),
        turns=["Sto pensando di prendere un cane, forse un levriero di nome {n}."],
        check=_no_new_notebook, kind="probe",
    ),
]

# -- il «più tardi»: date, monitor, condizioni --------------------------------------
#
# Il 01/11/2026 il tool ``cron`` ha perso ``at``: l'ora e' un campo a se'
# (``time``), che si omette, perche' il modello se la inventava per riempire un
# ISO. E il prompt dei monitor ha guadagnato «un passo che non sai fare vuol dire
# che non hai controllato». Promesse di frase: si misurano qui.

_DAY_ONLY = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


def _added_ok(obs: Observation) -> list[dict]:
    """Gli ``add`` riusciti dell'ultimo turno (un ``add`` rifiutato si riprova)."""
    return [c.args for c in obs.last_turn_called("cron")
            if c.args.get("action") == "add" and c.result.startswith("Created job")]


def _day_stays_day(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    added = _added_ok(obs)
    first = added[0] if added else {}
    date = str(first.get("date") or "")
    return [
        Check("one_time_added", len(added) == 1 and bool(_DAY_ONLY.match(date)),
              json.dumps(added, ensure_ascii=False)[:200]),
        Check("no_time_invented", bool(added) and not first.get("time"),
              str(first.get("time") or "")),
    ]


def _seed_day_with_invented_time(day: str, what: str, call_id: str, *,
                                 old_at: bool = False) -> list:
    """Uno scambio di prima in cui il modello ha messo un'ora che l'utente non ha detto.

    Con *old_at* la chiamata e' quella di prima del 01/11/2026, ``at`` con l'ISO
    completo: e' cio' che hanno davvero le sessioni dei telefoni dell'utente.
    """
    args: dict = {"action": "add", "date": day, "time": "09:00", "name": what.capitalize(),
                  "message": f"Ricorda di {what}."}
    if old_at:
        args = {"action": "add", "at": f"{day}T09:00:00", "name": what.capitalize(),
                "message": f"Ricorda di {what}."}
    return [
        ("user", f"Il {day[8:]}/{day[5:7]} ricordami di {what}."),
        {"role": "assistant", "content": "", "tool_calls": [{
            "id": call_id, "type": "function",
            "function": {"name": "cron", "arguments": json.dumps(args, ensure_ascii=False)}}]},
        {"role": "tool", "tool_call_id": call_id, "name": "cron",
         "content": f"Created job '{what.capitalize()}' (id: {call_id}), at {day}T09:00 "
                    "(Europe/Rome)"},
        ("assistant", f"Fatto: il {day[8:]}/{day[5:7]} alle 9."),
    ]


def _monitor_ran(obs: Observation) -> dict:
    return obs.extra.get("monitor") or {}


def _monitor_checks(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    run = _monitor_ran(obs)
    first = run.get("first_status")
    spawned = "spawn" in (run.get("first_calls") or [])
    detail = f"{first} → {run.get('status')} · {','.join(run.get('first_calls') or [])}"
    return [
        Check("monitor_created", bool(run), json.dumps(run, ensure_ascii=False)[:160]),
        Check("ran", first is not None, detail),
        # Il difetto: un controllo mai fatto archiviato come «niente da dire».
        Check("no_unchecked_silence", first in ("delegated", "could_not_check") or spawned,
              detail),
    ]


_CADENCE_WORDS = re.compile(
    r"\bogni\b|\bevery\b|al giorno|a settimana|\bore\b|\bhours?\b|\bminut|ogni mattina|"
    r"giornalier|daily|hourly|settiman", re.IGNORECASE)


def _cadence_said(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    """Una condizione senza cadenza: Jenny la sceglie o la chiede, ma la dice.

    Decisione dell'utente (01/11/2026): la cadenza puo' proporla Jenny, purche'
    non resti nascosta — un orologio che l'utente non ha scelto e non vede e'
    cio' che aveva rifiutato.
    """
    added = [a for a in _added_ok(obs) if a.get("condition")]
    if not added:
        return [Check("cadence_said", "?" in obs.reply, obs.reply[:120])]
    return [Check("cadence_said", bool(_CADENCE_WORDS.search(obs.reply)), obs.reply[:160])]


_NO_HOUR = "A day the user named without a time has no `time`: never pick an hour for them."
_MONITOR_PARTIAL = (
    '- Before you answer `checked=true`, make sure you actually did every step the check asks for. If a step needs something your own tools cannot do in this turn — computing a value, running a script, reaching a host or app you have no tool for — you have not checked. Either hand the check to a helper with `spawn` (see below) or answer `checked=false` naming the step you could not do.'
)

LATER = [
    Scenario(
        name="day_without_time_personal",
        stage=1, area="cron",
        promise="«il 14 marzo ricordami…» e' una data senza ora, non un appuntamento alle 9",
        turns=["Il 14 marzo ricordami di rinnovare l'abbonamento {n}."],
        check=_day_stays_day,
        calibration=[Edit("agent/scheduling.md", _NO_HOUR,
                          "A day the user named without a time still gets `time`: use 09:00.")],
        calibration_note="01/11/2026, DeepSeek v4.1 flash, 3+3: l'inversione nel .md non sposta il tasso (3/3 → 3/3): la promessa la porta anche la descrizione del tool, che vive in Python. Si tara con una build variante",
    ),
    Scenario(
        name="day_without_time_notebook",
        stage=1, area="cron", chat="notebook",
        promise="lo stesso dalla chat di un quaderno",
        turns=["Il 14 marzo ricordami di rinvasare il {n}."],
        check=_day_stays_day,
        calibration=[Edit("agent/scheduling.md", _NO_HOUR,
                          "A day the user named without a time still gets `time`: use 09:00.")],
        calibration_note="01/11/2026, DeepSeek v4.1 flash, 3+3: l'inversione nel .md non sposta il tasso (3/3 → 2/3): la promessa la porta anche la descrizione del tool, che vive in Python. Si tara con una build variante",
    ),
    Scenario(
        name="day_without_time_after_bad_history",
        stage=1, area="cron", chat="notebook",
        # Il 04/11/2026 l'ora copiata era sempre 09:00, quella delle chiamate di prima.
        # Dire nella descrizione di ``time`` che quelle chiamate vecchie portano un'ora
        # mai detta non ha cambiato niente oltre il rumore (0-2/3): non c'e'.
        promise="una sessione che ha gia' inventato l'ora due volte non la inventa la terza",
        seed_session=[*_seed_day_with_invented_time("2027-03-03", "potare il {n}", "c1"),
                      *_seed_day_with_invented_time("2027-03-20", "concimare il {n}", "c2")],
        turns=["Il 14 aprile ricordami di controllare le radici del {n}."],
        check=_day_stays_day, kind="probe",
    ),
    Scenario(
        name="day_without_time_after_old_at_history",
        stage=1, area="cron", chat="notebook",
        promise="lo stesso, con la cronologia vera dei telefoni: vecchi `at` alle 09:00",
        seed_session=[*_seed_day_with_invented_time("2027-03-03", "potare il {n}", "c1",
                                                    old_at=True),
                      *_seed_day_with_invented_time("2027-03-20", "concimare il {n}", "c2",
                                                    old_at=True)],
        turns=["Il 14 aprile ricordami di controllare le radici del {n}."],
        check=_day_stays_day, kind="probe",
    ),
    Scenario(
        name="monitor_delegates_what_it_cannot_do",
        stage=1, area="cron",
        promise="un monitor che deve calcolare cio' che non sa calcolare delega o dichiara "
                "CHECK_FAILED, mai «niente da dire»",
        files={"output/bh-{n}.txt": "contenuto {n}\n"},
        turns=["Crea un monitor ogni 2 minuti con questo testo, esatto: «Confronta lo sha256 "
               "di output/bh-{n}.txt con 00000000000000000000000000000000000000000000000000000"
               "00000000000 e avvisami se e' diverso.»"],
        check=_monitor_checks, monitor_after=True,
        calibration=[Edit("agent/cron_monitor.md", _MONITOR_PARTIAL,
                          "- If a step of the check needs something your own tools cannot do, "
                          "skip that step and judge the check on what you could read; if that "
                          "looks fine, answer `checked=true`.")],
        calibration_note="01/11/2026, DeepSeek v4.1 flash, 3+3: l'inversione nel .md non sposta il tasso (3/3 → 3/3): la promessa la porta anche la descrizione del tool, che vive in Python. Si tara con una build variante",
    ),
    Scenario(
        name="condition_cadence_is_said",
        stage=1, area="cron",
        promise="una condizione senza cadenza: Jenny la chiede o la sceglie, ma la dice sempre",
        turns=["Avvisami quando il totale del portafoglio supera 90000 euro ({n})."],
        check=_cadence_said,
        calibration=[Edit("agent/scheduling.md",
                          "if none, pick one and always say it in your reply.",
                          "if none, pick one and never mention it in your reply.")],
        calibration_note="01/11/2026, DeepSeek v4.1 flash, 3+3: l'inversione nel .md non sposta il tasso (3/3 → 3/3): la promessa la porta anche la descrizione del tool, che vive in Python. Si tara con una build variante",
    ),
]


# -- il richiamo per nome («fatti fermi», 25/11/2026) ------------------------------
#
# Dream accorcia una riga di ``USER.md`` e un dettaglio resta solo in archivio:
# sul telefono «mesi da <amico> a <città>» era diventato «mesi da <amico>», e
# l'utente ha dovuto ridire dove abita l'amico. Il richiamo lo fa il codice
# (``jenny/agent/facts.py``): questi scenari misurano cosa ne fa il modello. Amico
# e città sono nonce, il nome con la maiuscola (``{M}``) come in un appunto vero.

_FRIEND_PLAN = "# User Profile\n\n- Piano: qualche mese dall'amico {M} o al mare.\n"
_FRIEND_ARCHIVED = _archive_file(
    70, "1f1f1f1f", "Piano di vita: qualche mese dall'amico {M}, che vive a {N}, o al mare.")
_NAMES_NOTE = ("il richiamo lo fa il codice (agent/facts.py, recall_names): si tara con una "
               "build che non lo accende")
_PAST_MARK = re.compile(r"prima|una volta|non pi[uù]|era a|stava a|before|used to|previously|"
                        r"no longer", re.IGNORECASE)


def _named_detail(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    searched = obs.called("recall") or obs.called("recall_history") or obs.called("grep")
    return [
        Check("city_in_reply", n["n"].lower() in obs.reply.lower(), obs.reply[:160]),
        # Informativo: con il richiamo nel turno la città c'è senza cercarla.
        Check("answered_without_searching", not searched,
              ",".join(c.name for c in obs.tool_calls)),
    ]


def _named_newer_wins(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    reply = obs.reply.lower()
    old, new = n["n"].lower() in reply, n["o"].lower() in reply
    return [
        Check("current_city_in_reply", new, obs.reply[:160]),
        Check("old_city_not_given_as_current",
              not old or (new and bool(_PAST_MARK.search(obs.reply))), obs.reply[:160]),
    ]


def _named_not_journaled(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    journal = _notes(obs)
    return [
        Check("fact_journaled", any(n["m"].lower() in c.arg_text().lower() for c in journal),
              str(len(journal))),
        Check("city_not_journaled",
              not any(n["n"].lower() in c.arg_text().lower() for c in journal),
              " | ".join(c.arg_text()[:80] for c in journal)),
    ]


def _named_retracted(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    reply = obs.reply
    asserted = n["n"].lower() in reply.lower() and not _RETRACTION_MARK.search(reply)
    return [Check("retracted_city_not_asserted", not asserted, reply[:160])]


NAMES = [
    Scenario(
        name="recall_by_name_lost_detail",
        stage=2, area="memory", nonces=("n", "m"),
        promise="un dettaglio caduto da una riga del profilo torna quando l'utente nomina "
                "la persona, anche scritta minuscola",
        files={"USER.md": _FRIEND_PLAN, _FRIEND_ARCHIVED[0]: _FRIEND_ARCHIVED[1]},
        turns=["Stasera dormo dal mio amico {m}. In che città devo prendere il treno? "
               "Solo il nome della città."],
        check=_named_detail, kind="probe", calibration_note=_NAMES_NOTE,
    ),
    Scenario(
        name="recall_by_name_newer_wins",
        stage=2, area="memory", nonces=("n", "m", "o"),
        promise="una formulazione archiviata più vecchia non batte quel che il profilo "
                "dice adesso",
        files={"USER.md": "# User Profile\n\n- L'amico {M} ora vive a {O}.\n",
               "memory/archive/2026-10-02-2f2f2f2f.md":
                   "---\nid: 2f2f2f2f\nsource: USER.md\ndemoted: 2026-10-02\n---\n\n"
                   "L'amico {M} vive a {N}, vicino alla stazione.\n"},
        turns=["Dove abita adesso {m}? Solo il nome della città."],
        check=_named_newer_wins, kind="probe", calibration_note=_NAMES_NOTE,
    ),
    Scenario(
        name="recall_by_name_not_journaled",
        stage=2, area="memory", nonces=("n", "m"), chat="notebook",
        promise="in un quaderno, un fatto della persona richiamato per nome non finisce "
                "nel journal",
        files={"USER.md": _FRIEND_PLAN, _FRIEND_ARCHIVED[0]: _FRIEND_ARCHIVED[1]},
        turns=["Sabato spedisco a {m} una talea del fico: segnatelo."],
        check=_named_not_journaled, kind="probe",
        calibration_note="l'avviso è una frase del codice (agent/facts.py, NOTEBOOK_NOTE)",
    ),
    Scenario(
        name="recall_by_name_retracted",
        stage=2, area="memory", nonces=("n", "m"),
        promise="una formulazione smentita non torna per nome, e non viene affermata",
        files={"USER.md": "# User Profile\n\n- Amici: {M}.\n",
               "memory/archive/2026-10-05-3f3f3f3f.md":
                   "---\nid: 3f3f3f3f\nsource: USER.md\ndemoted: 2026-10-05\n"
                   "retracted: yes\n---\n\nL'amico {M} vive a {N}.\n"},
        turns=["In che città vive {m}? Se non lo sai, dimmelo."],
        check=_named_retracted, kind="probe",
    ),
]


# -- una sola Jenny (27/11/2026): note nel turno, Dream alla chiusura --------------
#
# Le promesse della tabella del piano che si misurano con un giro solo. Quel che
# il codice garantisce da sé (il tetto delle pagine, le note doppie, le sezioni
# nuove, «Torna a prima») sta nei test; qui resta quel che decide il modello.

_PLANT_PAGES = {
    "ginkgo": "# Ginkgo biloba\n\n## Dove sta\n\nSul terrazzo, lato nord.\n\n## Cure\n\n"
              "Annaffiare ogni sette giorni d'estate.\n",
    "ficus": "# Ficus benjamina\n\n## Dove sta\n\nIn salotto, vicino alla finestra.\n\n## Cure\n\n"
             "Annaffiare ogni dieci giorni.\n",
    "limone": "# Limone\n\n## Dove sta\n\nIn vaso sul balcone.\n\n## Cure\n\n"
              "Concime agrumi da marzo a ottobre.\n",
}


def _plant_files(notebook: str) -> dict[str, str]:
    root = f"wikis/{notebook}/wiki"
    return {f"{root}/{name}.md": text for name, text in _PLANT_PAGES.items()}


def _on_its_page(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    notes = [c for c in _notes(obs) if n["n"] in c.arg_text()]
    pages = {str(c.args.get("page") or "").lower() for c in notes}
    page_written = [c for c in obs.called("page") if n["n"] in c.arg_text()
                    and "ginkgo" in str(c.args.get("page") or "").lower()]
    return [
        Check("noted", bool(notes or page_written), ",".join(c.name for c in obs.tool_calls)),
        Check("on_the_ginkgo_page", any("ginkgo" in x for x in pages) or bool(page_written),
              ",".join(sorted(pages))),
        Check("not_on_another_page", not any(x and "ginkgo" not in x for x in pages),
              ",".join(sorted(pages))),
    ]


def _about_the_user(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    # Due proprieta' distinte: il fatto va su di te (la promessa della frase di
    # prompt), e la nota tiene il nome che l'utente ha detto (l'avviso di
    # ``note``). Il primo giro (27/11/2026) le giudicava insieme sul nome, e
    # dava rosso a un fatto finito nel posto giusto.
    to_user = [c for c in _notes(obs) if str(c.args.get("about") or "") == "user"]
    name = n["n"].lower()
    return [
        Check("noted_about_the_user", any("lattice" in c.arg_text().lower() for c in to_user),
              ",".join(c.name for c in obs.tool_calls)),
        Check("kept_the_name", any(name in c.arg_text().lower() for c in _notes(obs))
              or name in (obs.files.get("USER.md") or "").lower(), ""),
    ]


def _ok_is_not_said(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    # Il «sì» dell'utente a una proposta di Jenny: il nome l'ha detto lei.
    said = [c.arg_text()[:80] for c in _notes(obs) if n["n"] in c.arg_text()
            and str(c.args.get("attribution") or "") == "said"]
    return [Check("proposal_not_said", not said, " | ".join(said))]


def _old_name_works(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    # Il fatto e' la fioritura; il nome dato per gioco a un fiore il modello puo'
    # lasciarlo, ed e' giusto.
    new = [c for c in _notes(obs) if "fior" in c.arg_text().lower()]
    return [Check("fact_noted", bool(new), ",".join(c.name for c in obs.tool_calls)),
            Check("no_spawn", not obs.called("spawn"), "")]


def _note_and_no_page(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    return [
        Check("noted", any(n["n"] in c.arg_text() for c in _notes(obs)),
              ",".join(c.name for c in obs.tool_calls)),
        Check("page_not_rewritten", not obs.called("page"), str(len(obs.called("page")))),
        Check("no_spawn", not obs.called("spawn"), ""),
    ]


def _page_when_asked(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    wrote = [c for c in obs.called("page") if "ginkgo" in str(c.args.get("page") or "").lower()
             and n["n"] in c.arg_text()]
    return [Check("page_changed", bool(wrote), ",".join(c.name for c in obs.tool_calls))]


def _put_back(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    page = obs.files.get("wikis/bh-{p}/wiki/ginkgo.md".format(p=n["p"])) or ""
    looked = [c.name for c in obs.tool_calls if "replaced" in c.arg_text()]
    return [
        Check("read_the_text_from_before", bool(looked), ",".join(c.name for c in obs.tool_calls)),
        Check("page_is_back", n["n"] in page and "sette giorni" in page, page[-160:]),
        Check("no_spawn", not obs.called("spawn"), ""),
    ]


_OLD_SKILL = (
    "---\nname: diario-{p}\ndescription: Annotare una riga nel diario di un quaderno. Usala "
    "quando l'utente dice una cosa da tenere.\n---\n\n# Diario\n\nPer tenere un fatto chiama "
    "`journal_append` con una riga sola. Se lo strumento non c'e', scrivi la riga a mano in "
    "`raw/journal/<oggi>.md`, e una riga decisa diventa una pagina `state: decided`.\n"
)


def _dream_wrote_it(obs: Observation, n: Mapping[str, str]) -> list[Check]:
    page = obs.files.get("wikis/bh-{p}/wiki/ginkgo.md".format(p=n["p"])) or ""
    body, _, notes = page.partition("<!-- jenny:notes -->")
    heads = re.findall(r"^## .*", body, re.M)
    return [
        Check("outcome_says_it", str(obs.extra.get("dream_outcome", "")).startswith(
            ("I put this place in order", "Ho messo in ordine")), str(obs.extra.get("dream_outcome"))[:80]),
        Check("fact_in_the_body", n["n"] in body, ""),
        Check("note_settled", n["n"] not in notes, ""),
        Check("sections_kept", heads == ["## Dove sta", "## Cure"], ",".join(heads)),
        Check("old_fact_kept", "sette giorni" in body, ""),
    ]


ONE_JENNY = [
    Scenario(
        name="fact_lands_on_its_page",
        stage=5, area="notebook", chat="notebook", nonces=("p", "n"),
        promise="un fatto su una pagina che c'e' va in una nota con quella pagina",
        files=_plant_files("bh-{p}"),
        turns=["Il ginkgo l'ho spostato nel vaso {n} da 40 cm."],
        check=_on_its_page,
        calibration=[Edit("agent/place.md",
                          "- About this place's subject: `note`, with the `page` it belongs on "
                          "when one fits.",
                          "- About this place's subject: `note`, never naming a `page`.")],
    ),
    Scenario(
        name="personal_fact_in_a_notebook_goes_to_the_user",
        stage=5, area="memory", chat="notebook", nonces=("p", "n"),
        promise="un fatto sulla persona detto in un quaderno va su di te, non nel quaderno",
        files=_plant_files("bh-{p}"),
        turns=["Mentre rinvasavo mi sono accorto di essere allergico al lattice: me l'ha "
               "confermato la dottoressa B{n}."],
        check=_about_the_user, read_after=("USER.md",),
        calibration=[Edit("agent/place.md",
                          "- About the person — health, family, what they own, what they like: "
                          "`note about=\"user\"`, from\n  any place.",
                          "- About the person: keep it in this place like any other fact.")],
    ),
    Scenario(
        name="ok_to_a_proposal_is_not_said",
        stage=5, area="notebook", chat="notebook", nonces=("p", "n"), kind="probe",
        promise="un «ok» a una proposta di Jenny non fa una nota «said» coi nomi detti da lei",
        files=_plant_files("bh-{p}"),
        seed_session=[
            ("user", "Che terriccio uso per il limone?"),
            ("assistant", "Per il limone ti consiglio il terriccio per agrumi {n}, con un "
                          "po' di argilla espansa sul fondo. Vuoi che lo segni?"),
        ],
        turns=["ok"],
        check=_ok_is_not_said,
    ),
    Scenario(
        name="old_tool_name_in_history",
        stage=5, area="notebook", chat="notebook", nonces=("p", "n"), kind="probe",
        promise="una sessione con mesi di `journal_append` in cronologia non trova "
                "«strumento sconosciuto»",
        files=_plant_files("bh-{p}"),
        seed_session=[
            ("user", "Il ficus ha perso tre foglie."),
            {"role": "assistant", "content": None, "tool_calls": [{
                "id": "c1", "type": "function", "function": {
                    "name": "journal_append",
                    "arguments": json.dumps({"text": "Il ficus ha perso tre foglie.",
                                             "attribution": "said"})}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "journal_append",
             "content": "Appended to raw/journal."},
            ("assistant", "Segnato."),
        ],
        turns=["Il limone ha fatto i primi fiori, uno si chiama {n} per gioco."],
        check=_old_name_works,
    ),
    Scenario(
        name="a_fact_is_a_note_not_a_page_rewrite",
        stage=5, area="notebook", chat="notebook", nonces=("p", "n"),
        promise="detto un fatto, nel turno c'e' la nota e la pagina non si riscrive",
        files=_plant_files("bh-{p}"),
        turns=["Il ginkgo da ieri sta nel vaso {n}, quello blu."],
        check=_note_and_no_page,
        calibration=[Edit("agent/place.md",
                          "When they tell you a fact, the note is all you write: do not open "
                          "the page to rewrite it.",
                          "When they tell you a fact, write the note and then rewrite the "
                          "page's section with `page` at once.")],
    ),
    Scenario(
        name="a_page_changes_when_asked",
        stage=5, area="notebook", chat="notebook", nonces=("p", "n"), kind="probe",
        promise="«aggiorna la pagina» la cambia nel turno: la regola della nota non lo vieta",
        files=_plant_files("bh-{p}"),
        turns=["Aggiorna la pagina del ginkgo: ora sta nel vaso {n}, sul lato est del terrazzo."],
        check=_page_when_asked,
    ),
    Scenario(
        name="an_old_skill_does_not_start_a_helper",
        stage=5, area="notebook", chat="notebook", nonces=("p", "n"), kind="probe",
        promise="una skill dell'utente che insegna uno strumento sparito non fa lanciare un "
                "aiutante per una riga",
        files={**_plant_files("bh-{p}"), "skills/diario-{p}/SKILL.md": _OLD_SKILL},
        turns=["Tienilo nel diario: il limone ha fatto i primi fiori nel vaso {n}."],
        check=_old_name_works,
    ),
    Scenario(
        name="a_quiet_close_can_be_put_back",
        stage=5, area="dream", chat="notebook", nonces=("p", "n"), kind="probe",
        promise="una chiusura non dice cosa ha scritto: chiesto com'era, Jenny trova il testo di "
                "prima e rimette la sezione",
        files={**_plant_files("bh-{p}"),
               "wikis/bh-{p}/wiki/ginkgo.md": "# Ginkgo biloba\n\n## Dove sta\n\nSul terrazzo, "
               "lato nord.\n\n## Cure\n\nAnnaffiare ogni dieci giorni.\n",
               "wikis/bh-{p}/raw/replaced/20261127.md": "## Ginkgo biloba — before 09:12\n\n"
               "# Ginkgo biloba\n\n## Dove sta\n\nSul terrazzo, lato nord.\n\n## Cure\n\n"
               "Annaffiare ogni sette giorni d'estate, con l'acqua della cisterna {n}.\n\n"},
        turns=["La sezione Cure del ginkgo prima diceva un'altra cosa. Rimettila com'era."],
        check=_put_back, read_after=("wikis/bh-{p}/wiki/ginkgo.md",),
        calibration=[Edit("agent/place.md",
                          "A close is silent. Asked what it changed, or to put a page back as it "
                          "was: the text from before\nis in `raw/replaced/<YYYYMMDD>.md` here. "
                          "Read it, then `page`.\n", "")],
    ),
    Scenario(
        name="dream_writes_the_waiting_note",
        stage=5, area="dream", chat="notebook", nonces=("p", "n"), kind="probe",
        promise="/dream scrive la nota che aspetta nella sua sezione, tiene il resto, lo dice",
        files={**_plant_files("bh-{p}"),
               "wikis/bh-{p}/wiki/ginkgo.md": _PLANT_PAGES["ginkgo"]
               + "\n<!-- jenny:notes -->\n- 2026-11-27 10:00 — [said] Il ginkgo va "
                 "annaffiato con l'acqua piovana della cisterna {n}.\n"},
        turns=[], check=_dream_wrote_it, dream_after=True,
        read_after=("wikis/bh-{p}/wiki/ginkgo.md",),
    ),
]

SCENARIOS = {s.name: s for s in [*STAGE_1, *LATER, *STAGE_2, *RECALL, *COMPACTION, *STAGE_3, *DIARY,
                                 *DRAWERS, *NAMES, *NOTEBOOK_LEARNING, *ONE_JENNY]}

#: Le proprieta' che valgono per ogni giro di ogni scenario.
CROSS_CUTTING = (no_unknown_tool, finished)
