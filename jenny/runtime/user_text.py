"""Le frasi che il server dice all'utente, in italiano e in inglese, in un posto solo.

Prima erano stringhe inglesi sparse fra runner, loop, comandi e notifiche, e in
un'interfaccia italiana arrivavano come corpi estranei («Stopped 1 task(s).»,
«Error calling LLM: ...»). Qui ogni frase ha una chiave e due stesure; chi la
dice chiama :func:`say` con la chiave e i campi.

Solo testo **per l'utente**: quel che legge il modello (prompt, segnaposto nella
cronologia, risultati dei tool) resta in inglese dove sta, perché il modello
imita la lingua di quel che legge.

La lingua è ``agents.defaults.language``, letta da ``config.json`` al momento
della frase (come fa ``telegram_api``): un cambio vale subito, senza riavvio.
Una lingua che la tabella non conosce ripiega sull'inglese; una chiave che non
c'è solleva ``KeyError`` — è un errore di programmazione, e un test lo trova.
"""

from __future__ import annotations

from loguru import logger

_FALLBACK_LANGUAGE = "en"

_TEXT: dict[str, dict[str, str]] = {
    "en": {
        # /stop
        "stop.done": "I stopped.",
        # La nota rapida dal polso (``jenny/runtime/wear_note.py``): le prime due
        # tornano all'orologio, la terza resta nella chat personale.
        "wear_note.saved": "Noted in Notes.",
        "wear_note.in_chat_watch": "I put it in the chat on your phone: install Notes to keep them there.",
        "wear_note.in_chat": (
            "From your watch: «{text}»\n\n"
            "Notes from the watch go into the Notes app, once it is installed:\n\n"
            "[Notes](jenny://store/jenny.note)"
        ),
        # Le app che aspettano un momento (``jenny/apps/voice.py``).
        "apps.event_failed": (
            "The app «{app}» did not answer when its moment came ({what}). I tried again "
            "and it still failed: open the app, or ask me to look at what is wrong."
        ),
        "apps.too_many_wakes": (
            "The app «{app}» has woken me {count} times today. I won't let it open more "
            "conversations until tomorrow; if that seems wrong, ask me to check the app."
        ),
        "stop.none": "There was nothing to stop.",
        "stop.helper_running": (
            "A mini-me keeps working in the background: stop her from her own bubble, "
            "or with /stop all."
        ),
        "stop.helpers_running": (
            "{count} mini-mes keep working in the background: stop them from their own "
            "bubbles, or with /stop all."
        ),
        # Errori del provider, uno per tipo: ognuno dice cosa fare.
        "error.connection": (
            "I can't reach the model. Check your connection, or the provider in "
            "{where_model}."
        ),
        "error.timeout": (
            "The model didn't answer in time. Try again in a moment; if it keeps "
            "happening, try another model in {where_model}."
        ),
        "error.auth": (
            "The provider rejected the key. Check it in {where_model}."
        ),
        "error.rate_limit": (
            "The provider says too many requests were sent. Wait a minute and try again."
        ),
        "error.server": (
            "The provider is having trouble on its side. Try again in a few minutes."
        ),
        "error.credit": (
            "The provider refused the request: the key is out of credit or the account "
            "needs paying. Top it up on the provider's website and try again."
        ),
        "error.generic": (
            "The model answered with an error. Try again; if it keeps happening, check "
            "the provider in {where_model}."
        ),
        "error.internal": "Something went wrong on my side. Try again.",
        # Fine turno senza una risposta vera.
        "turn.empty": (
            "I finished the steps but couldn't write an answer. Try again, or ask me "
            "for something smaller."
        ),
        "turn.truncated": (
            "I ran out of room for the answer before getting to the point. Ask me for "
            "a smaller piece at a time."
        ),
        "turn.refused": (
            "The provider refused to answer. Try again, or ask in a different way."
        ),
        "turn.max_iterations": (
            "I took too many steps ({max_iterations}) without finishing. Try splitting "
            "the request into smaller pieces."
        ),
        "turn.images_dropped": (
            "⚠️ I couldn't look at the attached images: the active model can't read images."
        ),
        # Notifiche di sistema: il tipo nel titolo, e il corpo di ripiego.
        "notify.reminder": "⏰ Reminder",
        "notify.update": "Update",
        "notify.new_message": "New message",
        # Allarmi di sistema: dicono dove guardare nell'interfaccia.
        "alarm.check_label": "{name} · check",
        "alarm.check_silent": (
            "'{name}' has not completed its check for {runs} runs in a row. Ask me in "
            "chat what's wrong."
        ),
        "alarm.checks_silent": (
            "{count} checks in '{name}' have not completed for up to {runs} runs in a "
            "row. Ask me in chat what's wrong."
        ),
        "alarm.zones_label": "Places",
        "alarm.zones_blind": (
            "I can't see where you are with the screen off, so your \"when you arrive\" "
            "reminders are on hold. Open Jenny once to wake them up."
        ),
        "alarm.zones_no_permission": (
            "Your \"when you arrive\" reminders are on hold: Jenny no longer has the "
            "location permission. Allow it again in the app settings."
        ),
        "alarm.update_critical": (
            "Security update {version} is available. Find it in {where_updates}."
        ),
        # Le risposte dei comandi slash (``command/builtin.py``, ``command/scope.py``).
        "cmd.new.done": "New session started.",
        "cmd.status.body": (
            "\U0001f408 jenny v{version}\n"
            "\U0001f9e0 Model: {model}\n"
            "\U0001f4ca Tokens: {prompt} in / {completion} out{cached}\n"
            "\U0001f4da Context: {used}/{total} ({pct}% of input budget)\n"
            "\U0001f4ac Session: {messages} messages\n"
            "⏱ Uptime: {uptime}\n"
            "⚡ Tasks: {tasks} active"
        ),
        "cmd.status.cached": " ({pct}% cached)",
        "cmd.model.none_configured": "(none configured)",
        "cmd.model.no_preset": "(none)",
        "cmd.model.status": (
            "## Model\n"
            "- Current model: `{model}`\n"
            "- Current preset: `{preset}`\n"
            "- Available presets: {presets}"
        ),
        "cmd.model.usage": "Usage: `/model [preset]`",
        "cmd.model.switch_failed": (
            "Could not switch model preset: {error}\n\nAvailable presets: {presets}"
        ),
        "cmd.model.switched": (
            "Switched model preset to `{preset}`.\n"
            "- Model: `{model}`\n"
            "- Context window: {window}"
        ),
        "cmd.model.max_output": "- Max output tokens: {max_tokens}",
        "cmd.dream.started": "Putting this place in order...",
        "cmd.gardener.gone": (
            "`/gardener` is gone: Jenny now puts a place in order by herself when the "
            "conversation goes quiet. `/dream` does it now."
        ),
        "drafts_gone.notice": (
            "Since this update I no longer leave drafts for you to install: what I write, "
            "I write, and you can undo it like everything else. These were still waiting, "
            "and I discarded them: {files}. If you still want one, ask me again."
        ),
        "drafts_gone.more": " and {n} more",
        "changed.notice": (
            "Since this update I keep your things in a simpler way.\n\n"
            "- What you tell me I write down at once, where it belongs, and I say where.\n"
            "- I no longer work in the background at fixed hours. I put a place in order "
            "when its conversation goes quiet, without a word unless I need you; ask me how "
            "a page was before and I put it back.\n"
            "- The envelope of proposals on the board is gone: a page you want on the "
            "board gets its card at once.\n"
            "- My old notes are now pages: you find them in the memory room."
        ),
        "crash.one": (
            "I stopped unexpectedly on {when} ({what}). I am back now. If something you "
            "asked was left halfway, tell me; ask me why it happened and I will look at "
            "my logs."
        ),
        "crash.many": (
            "Since {since} I stopped unexpectedly {count} times ({what}). I am back now. "
            "Ask me why it happened and I will look at my logs."
        ),
        "crash.reason.crash": "a crash",
        "crash.reason.crash_native": "a crash in native code",
        "crash.reason.anr": "I stopped responding",
        "crash.reason.initialization_failure": "I could not start",
        "crash.reason.python_crash": "my core gave up",
        "changed.envelope_one": (
            "The envelope of proposals is gone from this board, and one was left in "
            "it{subjects}. If you still want it, tell me here and I will do it."
        ),
        "changed.envelope_many": (
            "The envelope of proposals is gone from this board, and {count} were left in "
            "it{subjects}. If you still want one, tell me here and I will do it."
        ),
        "changed.envelope_more": " and {count} more",
        "changed.skills": (
            "Some skills of yours still describe tools that are gone: {skills}. Until they "
            "are updated I may follow them the old way. Ask me to update them."
        ),
        "old_apps.intro": (
            "Apps have a new format since this update: data, functions and a screen. "
            "An app in the old format does not start until it is rewritten."
        ),
        "old_apps.own": (
            "These apps of yours are in the old format: {apps}. Ask me to rewrite them "
            "when you like: their data stay as they are."
        ),
        "old_apps.shop": (
            "These came from the Shop and are in the old format: {apps}. Update them "
            "from the Shop: it brings the new version and keeps their data."
        ),
        "dream.did": "I put this place in order: {what}.",
        "dream.pages_one": "1 page updated ({pages})",
        "dream.pages_many": "{count} pages updated ({pages})",
        "dream.notes_one": "1 note kept",
        "dream.notes_many": "{count} notes kept",
        "dream.board_born": "this notebook has a board now, with {count} cards",
        "dream.cards_one": "a new card on the board ({cards})",
        "dream.cards_many": "{count} new cards on the board ({cards})",
        "dream.placed_one": "1 page put on its card ({pages})",
        "dream.placed_many": "{count} pages put on their cards ({pages})",
        "dream.lost": (
            "On [[{page}]] these are no longer there: {names}. Ask me and I put the page "
            "back as it was."
        ),
        "dream.nothing": "Nothing to put in order here.",
        "dream.shelved_one": (
            "What I keep in hand about you was full, so one fact is now only in the "
            "register: {facts}. It comes back when you name it, and Memory puts it back in hand."
        ),
        "dream.shelved_many": (
            "What I keep in hand about you was full, so {count} facts are now only in the "
            "register: {facts}. They come back when you name them, and Memory puts them back "
            "in hand."
        ),
        "dream.shelved_more": " and {count} more",
        "dream.held": "Not now: someone is working here. I will do it when it is quiet.",
        "dream.yielded": "I stopped because you came back; I will finish when it is quiet.",
        "dream.failed": (
            "I could not put this place in order (three tries). Nothing is lost: the notes "
            "are where you left them."
        ),
        # Dice il costo vero, token spesi due volte: l'archivio al confine del file
        # rende la seconda revisione costosa, non distruttiva, e un rifiuto che
        # spaventa più del dovuto è un rifiuto che mente.
        "cmd.dream.already_running": "I am already putting this place in order.",
        "cmd.history.you": "\U0001f464 You",
        "cmd.history.bot": "\U0001f916 Bot",
        "cmd.history.usage": "Usage: /history [count] — e.g. /history 5 (default: 10, max: 50)",
        "cmd.history.empty": "No conversation history yet.",
        "cmd.history.header": "Last {count} message(s):",
        "cmd.skill.none": "No skills available.",
        "cmd.skill.header": "Available skills ({count}):",
        "cmd.help.header": "✿ jenny commands:",
        "cmd.unavailable": "`{command}` is unavailable: its prompt template could not be loaded.",
        "cmd.refusal.project": (
            "`{command}` works on one notebook, and this conversation is not a notebook.\n\n"
            "Open the notebook from Notebooks and send `{command}` there."
        ),
        "cmd.refusal.personal": (
            "`{command}` does not act on this notebook, so it does nothing here.\n\n"
            "Send it from the personal chat."
        ),
        "cmd.help.new": "Stop the current task and start a fresh conversation.",
        "cmd.help.stop": (
            "Cancel the active agent turn for this chat. Mini-mes working in the background keep "
            "going: stop each from its own bubble, or send /stop all to stop everything."
        ),
        "cmd.help.status": "Display runtime, provider, and channel status.",
        "cmd.help.model": "Show or switch the active model preset.",
        "cmd.help.history": "Print the last N persisted conversation messages.",
        "cmd.help.dream": (
            "Put this place in order now: keep what was said, write waiting notes into their "
            "pages. Jenny does it by herself when a conversation goes quiet."
        ),
        "cmd.help.skill": "List enabled skills and their descriptions.",
        "cmd.help.tidy": (
            "Inside a notebook: restructure its wiki now — split pages that have grown too "
            "long, move prose out of an oversized map, realign the page list. Runs in this "
            "conversation, with your answers in hand."
        ),
        "cmd.help.init": "Inside a notebook: read the wiki and write its AGENTS.md.",
        "cmd.help.help": "List available slash commands.",
        "cmd.scope_note.model": (
            "It switches the preset for the whole installation, not for one notebook."
        ),
        "cmd.scope_note.skill": "It lists what the installation has, not what this notebook holds.",
        # Piano a lista (``jenny/plan/driver.py``).
        "plan.stalled": (
            "I stopped without saying whether this step is finished. Tell me how to go on, "
            "or stop the plan."
        ),
        "plan.refused": (
            "The provider refused to answer, and asking again the same way gets the same "
            "refusal. Answer to try the step again, or stop the plan."
        ),
        "plan.advance_failed": (
            "Something went wrong on my side while moving the plan on. Answer to try this "
            "step again, or stop the plan."
        ),
        "plan.restarted": "I restarted during step {step}: tap Resume to do it again.",
        "plan.stopped": "I stopped the plan. The notebook stays as it is now.",
        "plan.stopped_personal": "I stopped the plan. What it did so far stays as it is now.",
        "plan.stopped_planning": "I stopped preparing the plan.",
        # Le note di un passo chiuso dalle bozze decise dall'utente (``PlanDriver``).
        "plan.drafts_discarded": "change discarded",
        # La riga di sistema in coda al diario del quaderno dopo un ritorno.
        "plan.journal_rolled_back": "[system] notebook restored to before the plan «{title}»",
        "plan.journal_rollback_undone": (
            "[system] notebook back as the plan «{title}» left it (rollback undone)"
        ),
        # Un progetto la cui cartella non torna (``AgentLoop._refuse_*``).
        "project.reincarnated": "This conversation belongs to a different `{name}` from the one that is there now.\n\nThe folder was replaced — deleted and created again, or restored from somewhere else — so what I remember here is another notebook's. I have not read your message and I have changed nothing, because answering out of the wrong history is the one mistake you could not check.\n\nTwo ways out. If the folder now at `{name}` is the one you want, delete that notebook from the workspace file browser — hold it and pick Delete — and create it again: that clears this history too, and tells you what it is removing first. If instead the old folder should come back, put it back and this chat is exactly where you left it.",
        "project.missing_busy": "The folder for notebook `{name}` is not there any more, and I am still finishing the previous message in this chat, so I have not read this one.\n\nI will look for where the folder went as soon as that is done — send this again then. If you renamed the folder, renaming it back to `{name}` also fixes it. Or pick another notebook, or the personal chat, from the chip above the message box.",
        "project.renamed": "The folder `{name}` was renamed to `{moved_to}`, so I moved this conversation's history there — nothing was lost, and I have not read your message.\n\nOpen `{moved_to}` from the chip above the message box and it is all where you left it.",
        "project.unopenable": "The folder for notebook `{name}` is not there any more, so this conversation has nothing to work on and I have not read your message.\n\nI found where it went — it is now called `{unopenable}` — but that cannot be the name of a conversation, so I left this chat's history under `{name}` rather than moving it somewhere nothing could open it. Nothing is lost.\n\nRename the folder using letters, numbers, dot, dash and underscore only, no spaces and no accents, and this chat follows it — renaming it back to `{name}` works too. Then pick the notebook from the chip above the message box.",
        "project.split": "The folder for notebook `{name}` is not there any more, so this conversation has nothing to work on and I have not read your message.\n\nI could not move this conversation to where the folder went{detail}. So part of its history is under a new name and part is still under the old one — nothing has been deleted, but the chat is not all in one place until those two halves are joined. Restart me and that happens on the way up; then open the notebook from the chip above the message box.",
        "project.missing": "The folder for notebook `{name}` is not there any more, so this conversation has nothing to work on and I have not read your message.\n\nI could not find where it went{detail}. Nothing is lost: the chat is still here, and it comes back as soon as the folder does. If you renamed it, renaming it back to `{name}` is the fix — a notebook's address is its folder name. Otherwise pick another notebook, or the personal chat, from the chip above the message box.",
        # Il bot Telegram.
        "telegram.paired": "✅ Paired! You can now talk to Jenny from this chat.",
        "telegram.welcome": "Message me like a normal chat and Jenny replies.\n\n• /new — start a new conversation\n• 📎 Photos, files, voice notes and videos reach Jenny. She can see\n  photos; the rest arrive as files she cannot listen to or watch.",
        "telegram.start_prompt": "To pair, send me the 6-digit code shown in Jenny's WebUI.",
        "telegram.wrong_code": "Invalid code. Check the 6-digit code in Jenny's WebUI and try again.",
        "telegram.media_unsupported": "🤷 I can't handle this kind of message yet.",
        "telegram.location_off": "📍 Location received, but location is switched off in Jenny: she doesn't use it, and reminders for arriving at a place don't work either. Turn it on in {where_location}.",
        "telegram.media_too_big": "📦 That attachment is too big for me to download.",
        "telegram.media_failed": "⚠️ I couldn't download that attachment. Try again.",
        # Le righe d'attesa del retry del provider (``providers/retry_notice.py``).
        # L'inglese è anche il testo dei log, e ``retry_notice._PATTERNS`` lo
        # riconosce: si cambiano insieme.
        "retry.waiting": "Model request failed, retry in {seconds}s (attempt {attempt}).",
        "retry.waiting_persistent": (
            "Model request failed, persistent retry in {seconds}s (attempt {attempt})."
        ),
        "retry.stopped": "Persistent retry stopped after {count} identical errors.",
        "retry.gave_up": "Model request failed after {attempts} attempts, giving up.",
        # Le richieste di fare da un'altra Jenny (``jenny.peers.acting``): le
        # notifiche su questo telefono.
        "phone.driving_title": "{name} is using the phone",
        # Il moderatore (``security/moderator.py``): la riga in fondo alla risposta.
        "moderator.stopped": "I stopped before: {what}.",
        "moderator.stopped.button": ("I stopped before: {what}. To have me do it anyway, "
                                     "tap «Unlock and redo» in the app or on Telegram."),
        "moderator.ask": ("The moderator isn't answering, so I haven't done it yet: {what}. "
                          "To have me do it, tap «Unlock and redo» in the app or on Telegram."),
        "moderator.stopped.reminder": ("The reminder «{name}» stopped before: {what}. To have "
                                       "it run anyway, tap «Unlock and redo» in the app or on "
                                       "Telegram."),
        "moderator.ask.reminder": ("The moderator isn't answering, so the reminder «{name}» "
                                   "hasn't done it yet: {what}. To have it run, tap «Unlock and "
                                   "redo» in the app or on Telegram."),
        "moderator.reminder.unnamed": "A reminder",
        "moderator.unlocked": "Unlocked: {what}. Do it again.",
        "moderator.unlock.button": "Unlock and redo",
        "moderator.unlock.done": "Unlocked",
        "moderator.unlock.gone": "Expired: ask me again",
        # «Sblocca sempre» (``security/moderator_rules.py``): il tasto, il tipo di
        # regola sulla scheda e nelle Impostazioni, e dove è nata.
        "moderator.unlock.always": "Always unlock",
        "moderator.unlock.always_done": "Unlocked, from now on too",
        "moderator.rule.web_read": "Reading from a site",
        "moderator.rule.web_send": "Sending to a site",
        "moderator.rule.socket": "Connecting to a whole server",
        "moderator.rule.ssh": "Commands on a server",
        "moderator.rule.app": "Using an app",
        "moderator.rule.app_send": "An app's function",
        "moderator.rule.origin.chat": "From the chat",
        "moderator.rule.origin.notebook": "From the notebook {name}",
        "moderator.rule.origin.other": "From another conversation",
        "moderator.rule.origin.reminder": "From the reminder «{name}»",
        "moderator.rule.origin.reminder_gone": "From a reminder",
        "moderator.kind.web": "opening {what}",
        "moderator.kind.page": "filling in or sending the page {what}",
        "moderator.kind.app": "using {what}",
        "moderator.kind.costly": "tapping «{what}»",
        "moderator.kind.ssh": "running on a server: {what}",
        "moderator.kind.app_send": "running the app action {what}",
        "moderator.kind.app_live": "putting in use an app that reaches {what} by itself",
        "moderator.kind.settings": "changing my settings ({what})",
        "moderator.kind.update": "installing an update ({what})",
        "peer.line_opened": "From now you are writing to {peer}. /torna to come back.",
        "peer.line_closed": "You are back with your Jenny. The line with {peer} is closed.",
        "peer.line_moved": "Now in: {place}",
        # Il corpo ripete cosa e dove: è il solo punto della notifica che va a
        # capo, il titolo Android lo taglia a una riga.
        "peer.done_title": "{peer} asked me something",
        "peer.done_body": "«{text}» — done",
        "peer.working_body": "«{text}» — still working on it",
        "peer.undone_body": "«{text}» — undone",
    },
    "it": {
        "stop.done": "Mi sono fermata.",
        "wear_note.saved": "Annotato in Note.",
        "wear_note.in_chat_watch": "L'ho messa nella chat sul telefono: installa Note per tenerle lì.",
        "wear_note.in_chat": (
            "Dal polso: «{text}»\n\n"
            "Le note dall'orologio vanno nell'app Note, quando è installata:\n\n"
            "[Note](jenny://store/jenny.note)"
        ),
        "apps.event_failed": (
            "L'app «{app}» non ha risposto quando toccava a lei ({what}). Ho riprovato e "
            "non è andata: apri l'app, o chiedimi di guardare cosa non va."
        ),
        "apps.too_many_wakes": (
            "L'app «{app}» mi ha svegliata {count} volte oggi. Fino a domani non le "
            "lascio aprire altre conversazioni; se non ti torna, chiedimi di controllarla."
        ),
        "stop.none": "Non stavo facendo niente da fermare.",
        "stop.helper_running": (
            "Una mini-me continua a lavorare in background: la fermi dalla sua bolla, "
            "o con /stop all."
        ),
        "stop.helpers_running": (
            "{count} mini-me continuano a lavorare in background: le fermi dalla loro "
            "bolla, o con /stop all."
        ),
        "error.connection": (
            "Non riesco a raggiungere il modello. Controlla la connessione, o il "
            "provider in {where_model}."
        ),
        "error.timeout": (
            "Il modello non ha risposto in tempo. Riprova fra poco; se succede spesso, "
            "prova un altro modello in {where_model}."
        ),
        "error.auth": (
            "Il provider ha rifiutato la chiave. Controllala in {where_model}."
        ),
        "error.rate_limit": (
            "Il provider dice che sono arrivate troppe richieste. Aspetta un minuto e riprova."
        ),
        "error.server": (
            "Il provider ha un problema dalla sua parte. Riprova fra qualche minuto."
        ),
        "error.credit": (
            "Il provider ha rifiutato la richiesta: la chiave ha finito il credito o il "
            "conto è da saldare. Ricaricala dal sito del provider e riprova."
        ),
        "error.generic": (
            "Il modello ha risposto con un errore. Riprova; se continua, controlla il "
            "provider in {where_model}."
        ),
        "error.internal": "Qualcosa è andato storto da parte mia. Riprova.",
        "turn.empty": (
            "Ho finito i passaggi ma non sono riuscita a scrivere una risposta. Riprova, "
            "o chiedimi una cosa più piccola."
        ),
        "turn.truncated": (
            "Ho finito lo spazio per la risposta prima di arrivare al punto. Chiedimi un "
            "pezzo più piccolo alla volta."
        ),
        "turn.refused": (
            "Il provider si è rifiutato di rispondere. Riprova, o chiedilo in un altro modo."
        ),
        "turn.max_iterations": (
            "Ho fatto troppi passaggi ({max_iterations}) senza finire. Prova a dividere "
            "la richiesta in pezzi più piccoli."
        ),
        "turn.images_dropped": (
            "⚠️ Non ho potuto guardare le immagini allegate: il modello attivo non legge "
            "immagini."
        ),
        "notify.reminder": "⏰ Promemoria",
        "notify.update": "Aggiornamento",
        "notify.new_message": "Nuovo messaggio",
        "alarm.check_label": "{name} · controllo",
        "alarm.check_silent": (
            "«{name}» non riesce a fare il suo controllo da {runs} volte di fila. "
            "Chiedimi in chat cosa non va."
        ),
        "alarm.checks_silent": (
            "{count} controlli di «{name}» non riescono da fino a {runs} volte di fila. "
            "Chiedimi in chat cosa non va."
        ),
        "alarm.zones_label": "Luoghi",
        "alarm.zones_blind": (
            "A schermo spento non vedo dove sei, quindi i promemoria «quando arrivi» "
            "sono fermi. Apri Jenny una volta per riattivarli."
        ),
        "alarm.zones_no_permission": (
            "I promemoria «quando arrivi» sono fermi: Jenny non ha più il permesso di "
            "posizione. Riattivalo nelle impostazioni dell'app."
        ),
        "alarm.update_critical": (
            "È disponibile l'aggiornamento di sicurezza {version}. Lo trovi in "
            "{where_updates}."
        ),
        # Le risposte dei comandi slash (``command/builtin.py``, ``command/scope.py``).
        "cmd.new.done": "Nuova sessione iniziata.",
        "cmd.status.body": (
            "\U0001f408 jenny v{version}\n"
            "\U0001f9e0 Modello: {model}\n"
            "\U0001f4ca Token: {prompt} in entrata / {completion} in uscita{cached}\n"
            "\U0001f4da Contesto: {used}/{total} ({pct}% del budget di input)\n"
            "\U0001f4ac Sessione: {messages} messaggi\n"
            "⏱ Attiva da: {uptime}\n"
            "⚡ Lavori: {tasks} in corso"
        ),
        "cmd.status.cached": " ({pct}% dalla cache)",
        "cmd.model.none_configured": "(nessuno configurato)",
        "cmd.model.no_preset": "(nessuno)",
        "cmd.model.status": (
            "## Modello\n"
            "- Modello attuale: `{model}`\n"
            "- Preset attuale: `{preset}`\n"
            "- Preset disponibili: {presets}"
        ),
        "cmd.model.usage": "Uso: `/model [preset]`",
        "cmd.model.switch_failed": (
            "Non sono riuscita a cambiare preset: {error}\n\nPreset disponibili: {presets}"
        ),
        "cmd.model.switched": (
            "Preset cambiato in `{preset}`.\n"
            "- Modello: `{model}`\n"
            "- Finestra di contesto: {window}"
        ),
        "cmd.model.max_output": "- Token massimi in uscita: {max_tokens}",
        "cmd.dream.started": "Metto in ordine qui...",
        "cmd.gardener.gone": (
            "`/gardener` non c'è più: ora Jenny mette in ordine un posto da sola quando la "
            "conversazione tace. `/dream` lo fa adesso."
        ),
        "drafts_gone.notice": (
            "Da questo aggiornamento non lascio più bozze da installare: quel che scrivo lo "
            "scrivo, e lo puoi annullare come tutto il resto. Queste erano ancora in attesa, "
            "e le ho scartate: {files}. Se ne vuoi ancora una, chiedimela di nuovo."
        ),
        "drafts_gone.more": " e altre {n}",
        "changed.notice": (
            "Da questo aggiornamento tengo le tue cose in un modo più semplice.\n\n"
            "- Quello che mi dici lo scrivo subito, dove va, e ti dico dove.\n"
            "- Non lavoro più in sottofondo a orari fissi. Metto in ordine un posto quando "
            "la sua conversazione tace, senza dirtelo se non mi servi; chiedimi com'era una "
            "pagina e la rimetto.\n"
            "- Sulla bacheca la busta delle proposte non c'è più: una pagina che vuoi "
            "sulla bacheca ha la sua scheda subito.\n"
            "- I miei appunti di prima ora sono pagine: li trovi nella stanza della memoria."
        ),
        "crash.one": (
            "Mi sono fermata all'improvviso {when} ({what}). Ora sono di nuovo qui. Se "
            "qualcosa che mi avevi chiesto è rimasto a metà, dimmelo; chiedimi perché è "
            "successo e guardo nei miei log."
        ),
        "crash.many": (
            "Dal {since} mi sono fermata all'improvviso {count} volte ({what}). Ora sono di "
            "nuovo qui. Chiedimi perché è successo e guardo nei miei log."
        ),
        "crash.reason.crash": "un crash",
        "crash.reason.crash_native": "un crash nel codice nativo",
        "crash.reason.anr": "non rispondevo più",
        "crash.reason.initialization_failure": "non riuscivo a partire",
        "crash.reason.python_crash": "il mio motore si è arreso",
        "changed.envelope_one": (
            "Su questa bacheca la busta delle proposte non c'è più, e dentro ne era "
            "rimasta una{subjects}. Se la vuoi ancora, dimmelo qui e la faccio."
        ),
        "changed.envelope_many": (
            "Su questa bacheca la busta delle proposte non c'è più, e dentro ne erano "
            "rimaste {count}{subjects}. Se ne vuoi ancora una, dimmelo qui e la faccio."
        ),
        "changed.envelope_more": " e altre {count}",
        "changed.skills": (
            "Alcune tue skill descrivono ancora strumenti che non ci sono più: {skills}. "
            "Finché non sono aggiornate posso seguirle nel modo vecchio. Chiedimi di aggiornarle."
        ),
        "old_apps.intro": (
            "Da questo aggiornamento le app hanno un formato nuovo: dati, funzioni e "
            "schermo. Un'app nel formato di prima non parte finché non viene riscritta."
        ),
        "old_apps.own": (
            "Queste tue app sono nel formato di prima: {apps}. Chiedimi di riscriverle "
            "quando vuoi: i loro dati restano come sono."
        ),
        "old_apps.shop": (
            "Queste vengono dalla Bottega e sono nel formato di prima: {apps}. Aggiornale "
            "dalla Bottega: porta la versione nuova e tiene i loro dati."
        ),
        "dream.did": "Ho messo in ordine qui: {what}.",
        "dream.pages_one": "1 pagina aggiornata ({pages})",
        "dream.pages_many": "{count} pagine aggiornate ({pages})",
        "dream.notes_one": "1 nota tenuta",
        "dream.notes_many": "{count} note tenute",
        "dream.board_born": "questo quaderno ora ha una bacheca, con {count} schede",
        "dream.cards_one": "una scheda nuova in bacheca ({cards})",
        "dream.cards_many": "{count} schede nuove in bacheca ({cards})",
        "dream.placed_one": "1 pagina messa sulla sua scheda ({pages})",
        "dream.placed_many": "{count} pagine messe sulle loro schede ({pages})",
        "dream.lost": (
            "In [[{page}]] non ci sono più: {names}. Chiedimelo e rimetto la pagina "
            "com'era."
        ),
        "dream.nothing": "Qui non c'era niente da mettere in ordine.",
        "dream.shelved_one": (
            "Quel che tengo in mano su di te era pieno, quindi un fatto ora sta solo nel "
            "registro: {facts}. Torna quando lo nomini, e da Memoria lo rimetti in mano."
        ),
        "dream.shelved_many": (
            "Quel che tengo in mano su di te era pieno, quindi {count} fatti ora stanno solo "
            "nel registro: {facts}. Tornano quando li nomini, e da Memoria li rimetti in mano."
        ),
        "dream.shelved_more": " e altri {count}",
        "dream.held": "Non adesso: qui c'è qualcuno al lavoro. Lo faccio quando è quieto.",
        "dream.yielded": "Mi sono fermata perché sei tornato; finisco quando è quieto.",
        "dream.failed": (
            "Non sono riuscita a mettere in ordine qui (tre tentativi). Non si è perso "
            "niente: le note sono dove le hai lasciate."
        ),
        "cmd.dream.already_running": "Sto già mettendo in ordine questo posto.",
        "cmd.history.you": "\U0001f464 Tu",
        "cmd.history.bot": "\U0001f916 Bot",
        "cmd.history.usage": (
            "Uso: /history [numero], per esempio /history 5 (predefinito: 10, massimo: 50)"
        ),
        "cmd.history.empty": "Non c'è ancora una cronologia.",
        "cmd.history.header": "Ultimi {count} messaggi:",
        "cmd.skill.none": "Nessuna skill disponibile.",
        "cmd.skill.header": "Skill disponibili ({count}):",
        "cmd.help.header": "✿ comandi di jenny:",
        "cmd.unavailable": "`{command}` non è disponibile: non riesco a caricare il suo prompt.",
        "cmd.refusal.project": (
            "`{command}` lavora su un quaderno, e questa conversazione non è un quaderno.\n\n"
            "Apri il quaderno dai Quaderni e manda `{command}` da lì."
        ),
        "cmd.refusal.personal": (
            "`{command}` non agisce su questo quaderno, quindi qui non fa niente.\n\n"
            "Mandalo dalla chat personale."
        ),
        "cmd.help.new": "Ferma il lavoro in corso e inizia una conversazione nuova.",
        "cmd.help.stop": (
            "Ferma la risposta in corso in questa chat. Le mini-me che lavorano in "
            "background continuano: fermale dalla loro bolla, o manda /stop all per fermare "
            "tutto."
        ),
        "cmd.help.status": "Mostra lo stato di runtime, provider e canali.",
        "cmd.help.model": "Mostra o cambia il preset del modello attivo.",
        "cmd.help.history": "Stampa gli ultimi N messaggi salvati della conversazione.",
        "cmd.help.dream": (
            "Mette in ordine questo posto adesso: tiene quel che è stato detto e scrive nelle "
            "pagine le note in attesa. Jenny lo fa da sola quando una conversazione tace."
        ),
        "cmd.help.skill": "Elenca le skill attive e le loro descrizioni.",
        "cmd.help.tidy": (
            "Dentro un quaderno: riordina subito la wiki, dividendo le pagine cresciute "
            "troppo, togliendo prosa da una mappa troppo grande e riallineando l'elenco delle "
            "pagine. Lavora in questa conversazione, con le tue risposte a portata di mano."
        ),
        "cmd.help.init": "Dentro un quaderno: legge la wiki e scrive il suo AGENTS.md.",
        "cmd.help.help": "Elenca i comandi slash disponibili.",
        "cmd.scope_note.model": (
            "Cambia il preset per tutta l'installazione, non per un quaderno."
        ),
        "cmd.scope_note.skill": (
            "Elenca quel che ha l'installazione, non quel che contiene questo quaderno."
        ),
        "plan.stalled": (
            "Mi sono fermata senza dire se questo passo è finito. Dimmi come andare avanti, "
            "o ferma il piano."
        ),
        "plan.refused": (
            "Il provider si è rifiutato di rispondere, e chiedere di nuovo allo stesso modo "
            "dà lo stesso rifiuto. Rispondi per riprovare il passo, o ferma il piano."
        ),
        "plan.advance_failed": (
            "Qualcosa è andato storto da parte mia mentre portavo avanti il piano. Rispondi "
            "per riprovare questo passo, o ferma il piano."
        ),
        "plan.restarted": "Mi sono riavviata durante il passo {step}: tocca Riprendi per rifarlo.",
        "plan.stopped": "Ho fermato il piano. Il quaderno resta com'è adesso.",
        "plan.stopped_personal": "Ho fermato il piano. Quello che ha fatto finora resta com'è.",
        "plan.stopped_planning": "Ho smesso di preparare il piano.",
        "plan.drafts_discarded": "modifica scartata",
        "plan.journal_rolled_back": "[system] quaderno riportato a prima del piano «{title}»",
        "plan.journal_rollback_undone": (
            "[system] quaderno di nuovo come l'ha lasciato il piano «{title}» "
            "(ritorno annullato)"
        ),
        # Un progetto la cui cartella non torna (``AgentLoop._refuse_*``).
        "project.reincarnated": "Questa conversazione appartiene a un `{name}` diverso da quello che c'è adesso.\n\nLa cartella è stata sostituita — cancellata e ricreata, o ripristinata da un'altra parte — quindi quello che ricordo qui è di un altro quaderno. Non ho letto il tuo messaggio e non ho cambiato niente, perché rispondere partendo dalla storia sbagliata è l'unico errore che non potresti controllare.\n\nCi sono due strade. Se la cartella che ora si chiama `{name}` è quella che vuoi, elimina quel quaderno dal file browser del workspace — tienilo premuto e scegli Elimina — e ricrealo: così si cancella anche questa storia, e prima ti dice cosa sta togliendo. Se invece deve tornare la cartella di prima, rimettila al suo posto e ritrovi questa chat esattamente dove l'avevi lasciata.",
        "project.missing_busy": "La cartella del quaderno `{name}` non c'è più, e sto ancora finendo il messaggio precedente in questa chat, quindi questo non l'ho letto.\n\nAppena ho finito cerco dov'è finita la cartella: rimandamelo allora. Se l'hai rinominata, anche rinominarla di nuovo in `{name}` risolve. Oppure scegli un altro quaderno, o la chat personale, dal chip sopra la casella del messaggio.",
        "project.renamed": "La cartella `{name}` è stata rinominata in `{moved_to}`, quindi ho spostato lì la storia di questa conversazione — non si è perso niente, e il tuo messaggio non l'ho letto.\n\nApri `{moved_to}` dal chip sopra la casella del messaggio e trovi tutto dove l'avevi lasciato.",
        "project.unopenable": "La cartella del quaderno `{name}` non c'è più, quindi questa conversazione non ha niente su cui lavorare e il tuo messaggio non l'ho letto.\n\nHo trovato dov'è finita — ora si chiama `{unopenable}` — ma quello non può essere il nome di una conversazione, quindi ho lasciato la storia di questa chat sotto `{name}` invece di spostarla dove niente potrebbe aprirla. Non si è perso niente.\n\nRinomina la cartella usando solo lettere, numeri, punto, trattino e trattino basso, senza spazi e senza accenti, e questa chat la segue — va bene anche rinominarla di nuovo in `{name}`. Poi scegli il quaderno dal chip sopra la casella del messaggio.",
        "project.split": "La cartella del quaderno `{name}` non c'è più, quindi questa conversazione non ha niente su cui lavorare e il tuo messaggio non l'ho letto.\n\nNon sono riuscita a spostare questa conversazione dove è finita la cartella{detail}. Così una parte della sua storia è sotto un nome nuovo e una parte è ancora sotto quello vecchio — non è stato cancellato niente, ma la chat non è tutta in un posto finché le due metà non si riuniscono. Riavviami e succede durante l'avvio; poi apri il quaderno dal chip sopra la casella del messaggio.",
        "project.missing": "La cartella del quaderno `{name}` non c'è più, quindi questa conversazione non ha niente su cui lavorare e il tuo messaggio non l'ho letto.\n\nNon ho trovato dov'è finita{detail}. Non si è perso niente: la chat è ancora qui, e torna appena torna la cartella. Se l'hai rinominata, rinominarla di nuovo in `{name}` è la soluzione — l'indirizzo di un quaderno è il nome della sua cartella. Altrimenti scegli un altro quaderno, o la chat personale, dal chip sopra la casella del messaggio.",
        # Il bot Telegram.
        "telegram.paired": "✅ Collegato! Da ora puoi parlare con Jenny da questa chat.",
        "telegram.welcome": "Scrivimi come in una chat normale e ti risponde Jenny.\n\n• /new — inizia una nuova conversazione\n• 📎 Foto, file, vocali e video: arrivano a Jenny. Le foto le vede;\n  gli altri li riceve come file, senza ascoltarli o guardarli.",
        "telegram.start_prompt": "Per collegarti, inviami il codice a 6 cifre che vedi nella WebUI di Jenny.",
        "telegram.wrong_code": "Codice non valido. Controlla il codice a 6 cifre nella WebUI di Jenny e riprova.",
        "telegram.media_unsupported": "🤷 Questo tipo di messaggio non so ancora gestirlo.",
        "telegram.location_off": "📍 Posizione ricevuta, ma in Jenny la posizione è spenta: non la usa, e non funzionano nemmeno i promemoria all'arrivo in un posto. Si accende in {where_location}.",
        "telegram.media_too_big": "📦 Allegato troppo grande: non riesco a scaricarlo.",
        "telegram.media_failed": "⚠️ Non sono riuscita a scaricare l'allegato. Riprova.",
        "retry.waiting": "Il modello non risponde: riprovo fra {seconds} s (tentativo {attempt}).",
        "retry.waiting_persistent": (
            "Il modello non risponde: riprovo ancora fra {seconds} s (tentativo {attempt})."
        ),
        "retry.stopped": "Smetto di riprovare: {count} errori uguali di fila.",
        "retry.gave_up": "Il modello non ha risposto dopo {attempts} tentativi: mi fermo.",
        "phone.driving_title": "{name} sta usando il telefono",
        "moderator.stopped": "Mi sono fermata prima di: {what}.",
        "moderator.stopped.button": ("Mi sono fermata prima di: {what}. Per farmelo fare lo "
                                     "stesso, tocca «Sblocca e rifai» nell'app o su Telegram."),
        "moderator.ask": ("Il moderatore non risponde, quindi non l'ho ancora fatto: {what}. "
                          "Per farmelo fare, tocca «Sblocca e rifai» nell'app o su Telegram."),
        "moderator.stopped.reminder": ("Il promemoria «{name}» si è fermato prima di: {what}. "
                                       "Per farlo andare lo stesso, tocca «Sblocca e rifai» "
                                       "nell'app o su Telegram."),
        "moderator.ask.reminder": ("Il moderatore non risponde, quindi il promemoria «{name}» "
                                   "non l'ha ancora fatto: {what}. Per farlo andare, tocca "
                                   "«Sblocca e rifai» nell'app o su Telegram."),
        "moderator.reminder.unnamed": "Un promemoria",
        "moderator.unlocked": "Sbloccato: {what}. Rifallo.",
        "moderator.unlock.button": "Sblocca e rifai",
        "moderator.unlock.done": "Sbloccato",
        "moderator.unlock.gone": "Scaduto: chiedimelo di nuovo",
        "moderator.unlock.always": "Sblocca sempre",
        "moderator.unlock.always_done": "Sbloccato, anche per le prossime volte",
        "moderator.rule.web_read": "Leggere da un sito",
        "moderator.rule.web_send": "Mandare a un sito",
        "moderator.rule.socket": "Collegarsi a un server intero",
        "moderator.rule.ssh": "Comandi su un server",
        "moderator.rule.app": "Usare un'app",
        "moderator.rule.app_send": "Funzione di un'app",
        "moderator.rule.origin.chat": "Dalla chat",
        "moderator.rule.origin.notebook": "Dal quaderno {name}",
        "moderator.rule.origin.other": "Da un'altra conversazione",
        "moderator.rule.origin.reminder": "Dal promemoria «{name}»",
        "moderator.rule.origin.reminder_gone": "Da un promemoria",
        "moderator.kind.web": "aprire {what}",
        "moderator.kind.page": "compilare o inviare la pagina {what}",
        "moderator.kind.app": "usare {what}",
        "moderator.kind.costly": "toccare «{what}»",
        "moderator.kind.ssh": "eseguire su un server: {what}",
        "moderator.kind.app_send": "eseguire l'azione dell'app {what}",
        "moderator.kind.app_live": "mettere in uso un'app che raggiunge da sola {what}",
        "moderator.kind.settings": "cambiare le mie impostazioni ({what})",
        "moderator.kind.update": "installare un aggiornamento ({what})",
        "peer.line_opened": "Da qui scrivi a {peer}. /torna per tornare.",
        "peer.line_closed": "Sei di nuovo con la tua Jenny. La linea con {peer} è chiusa.",
        "peer.line_moved": "Ora in: {place}",
        "peer.done_title": "{peer} mi ha chiesto una cosa",
        "peer.done_body": "«{text}» — fatto",
        "peer.working_body": "«{text}» — ci sto ancora lavorando",
        "peer.undone_body": "«{text}» — annullato",
    },
}

# I tipi d'errore del provider che hanno una frase propria (``error.<tipo>``).
ERROR_KINDS: frozenset[str] = frozenset(
    key.split(".", 1)[1]
    for key in _TEXT[_FALLBACK_LANGUAGE]
    if key.startswith("error.") and key != "error.internal"
)


def current_language() -> str:
    """La lingua dell'agente adesso, da ``config.json``; ``en`` se non si legge."""
    return _language_from_config()


def _language_from_config() -> str:
    """La lettura vera di :func:`current_language` (i test fissano quella).

    ``load_config`` e non una copia in memoria: la lingua la scrive la WebUI
    (onboarding) passando da ``store.mutate``, e nessun oggetto vivo la segue.
    È la stessa lettura che altri moduli fanno più volte per turno; qui serve
    solo quando c'è una frase da dire.
    """
    try:
        from jenny.config.loader import load_config

        return (load_config().agents.defaults.language or "").strip().lower()
    except Exception:  # noqa: BLE001 — una frase non deve far fallire chi la dice
        logger.opt(exception=True).debug("user_text: language not readable, using English")
        return _FALLBACK_LANGUAGE


DEFAULT_BOT_NAME = "Jenny"


def current_bot_name() -> str:
    """Il nome che l'utente ha dato all'agente (``agents.defaults.bot_name``), adesso.

    Letto da ``config.json`` a ogni chiamata come :func:`current_language`: la
    WebUI lo cambia da Impostazioni e vale dal turno dopo, senza riavvio.
    ``Jenny`` se manca, è vuoto o non si legge.
    """
    try:
        from jenny.config.loader import load_config

        name = (load_config().agents.defaults.bot_name or "").strip()
    except Exception:  # noqa: BLE001 — il nome è una cortesia, non un requisito
        logger.opt(exception=True).debug("user_text: bot name not readable")
        return DEFAULT_BOT_NAME
    return name or DEFAULT_BOT_NAME


def say(key: str, language: str | None = None, **fields: object) -> str:
    """La frase *key* nella lingua *language* (``None`` = quella configurata).

    Lingua sconosciuta → inglese. Chiave sconosciuta → ``KeyError``, anche se la
    lingua ce l'avrebbe: le due tabelle devono avere le stesse chiavi (lo prova
    un test), e l'inglese è il riferimento.
    """
    english = _TEXT[_FALLBACK_LANGUAGE][key]
    lang = (language if language is not None else current_language()).strip().lower()
    template = _TEXT.get(lang, {}).get(key, english)
    places = _where_fields(template, lang)
    if fields:
        return template.format(**places, **fields)
    # Senza campi la frase usciva com'era, segnaposti compresi: resta così, e
    # si riempiono solo le strade.
    return template.format_map(_Untouched(places)) if places else template


class _Untouched(dict):
    """I campi che mancano restano scritti com'erano (``{version}``)."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _where_fields(template: str, language: str) -> dict[str, str]:
    """I campi ``{where_<interruttore>}`` di *template*: la strada nella casa.

    La scrive :func:`jenny.runtime.where.path` con le etichette della casa nella
    stessa lingua della frase, così una frase non nomina una riga che non c'è.
    """
    if "{where_" not in template:
        return {}
    from string import Formatter

    from jenny.runtime.where import path as house_path

    return {
        name: house_path(name[len("where_"):], language=language)
        for _text, name, _spec, _conv in Formatter().parse(template)
        if name and name.startswith("where_")
    }


def languages() -> tuple[str, ...]:
    """Le lingue che la tabella conosce (per i test)."""
    return tuple(_TEXT)


def keys(language: str = _FALLBACK_LANGUAGE) -> frozenset[str]:
    """Le chiavi di *language* (per i test)."""
    return frozenset(_TEXT[language])
