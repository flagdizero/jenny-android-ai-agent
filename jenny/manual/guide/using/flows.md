---
title: Notebooks run by an app
source: docs/using/flows.md
---

# Notebooks run by an app

Some things go in steps: a trip has its planning, its bookings, the days on the road and the way back; a course has its lessons and its daily review. For these the Shop has **ready notebooks**: a notebook that comes with a Jenny App (page using/mini-apps) that runs it.

The app keeps the thread. It knows which step you are at, what is still missing and when to move on — all of that is the app's code, not Jenny's judgement. Jenny is the one who talks with you: in every turn of that notebook the app tells her what to do now, and she asks you, one thing at a time, and saves your answers through the app.

A notebook without such an app stays exactly as it is.

## Taking one from the Shop

Open the **Shop** and pick a ready notebook. Among them are the **Trip** and the **German course**. A course first asks which language you want to learn in. Every piece of the Shop is free. Every piece is also open source: its sheet has a row «Its code is open» with the commit the piece was built from, and a tap opens that exact code on GitHub, in the [jenny-store](https://github.com/flagdizero/jenny-store) repository (before publishing, the Shop rebuilds every piece from that commit and checks it is the same file). A ready notebook you already use says where it is instead of «Free» («In Trip»), and the Shop's row on the App page counts as new only the pieces you have not seen yet and do not use.

A ready notebook is **always a new notebook**, named after the piece: it works the way its maker meant, so it does not mix its rules and pages with one of yours. The app is placed on the new notebook's board and starts at once: it tells Jenny what to do first, and she opens the conversation there.

A piece can ask for its notebook to be **private**: what is said there never becomes a fact Jenny keeps about you in `USER.md`.

A notebook has at most **one** app that runs it. Other apps can sit on the same board and keep their data, but only one tells Jenny what comes next.

## What the app does

- **It knows what is missing.** After every save the app answers Jenny with the next step, in the same reply, so she goes straight on. If what she tried to save is wrong, it says why, and she fixes it before answering you.
- **It asks through Jenny.** The app never writes to you directly. When it needs you, it wakes Jenny in the notebook's chat, and she writes to you in her own words.
- **It remembers moments.** The app keeps the list of what it waits for — the alarm for the train, the evening review — and the notebook's reminders always match that list: a moment that is no longer in it is removed, one whose time changed is moved. When a moment comes, the app's code runs **without the model**; Jenny gets a turn only if the app has something to tell you then. Waiting costs nothing.
- **It remembers places.** The app can also wait for you somewhere — the hotel, the station. It gives a name and a town; Jenny looks the point up on the map in the background, and when the phone arrives there, the app's code runs, again without the model. Two places reached at the same moment are one arrival.
- **It has its own screen.** Tap the app's card on the notebook's board to open it: the app draws its own view of where you are — the days of the trip, the lessons done.
- **It says where you are.** A strip at the top of the board names the step you are at, with a dot for every other step; next to the name the app's own words («lesson 3 of 33»), or, if it has none, «step 3 of 10».

## Places

When the app is waiting for you somewhere, a strip at the top of the notebook's board says how many places, how many you have visited and how many the map could not find. Tap it for the list:

- **I'm here** — for when the phone did not see you arrive. The app does what it would have done on seeing you get there.
- **See on the map** — where the map put the place.
- **It's not there** — the places the map finds for that name, or for other words you type, around the town it was looked up near. Pick the right one: the app keeps your choice and never looks that place up again. Or let Jenny fix it in the chat.

Telling Jenny works too: *we are at the hotel*, said in the notebook's chat or in the personal chat (where the floating mascot leads), is passed on to the app of the notebook that waits for you there.

How close "there" is depends on what the map found: about a block for an address, the whole town for a town. A boulevard or a park can be its whole street or its outline. Arrivals need location to be on for Jenny (see Location (page using/location) and Arriving at a place (page using/scheduling#arriving-at-a-place)).

## When the app calls you

- Its messages arrive in the notebook's chat and as a notification, like any reminder of that notebook. The notification is titled with what the moment is about.
- **Answering the notification answers the notebook**: what you type there lands in the notebook's chat as your message, not in the personal chat.
- Between 22:00 and 7:00 a message from the app does not ring, unless the app says it must (the alarm for a 5 am flight). An arrival rings at any hour.
- At most 40 turns a day per app and notebook. An app that keeps waking Jenny stops there.
- If the app's code fails when its moment comes, it is tried again; if it keeps failing, Jenny tells you in the chat.

## What stays yours

- What the app saves because Jenny called it is part of that turn: undoing the turn puts the app's data back, record by record, and its reminders follow. A record you changed afterwards from the app's screen stays as you left it.
- What the app does on its own — at a moment, on an arrival, from a button you pressed — is not undone with a turn.
- The app's data live in the notebook: deleting the notebook deletes them.
- Updating the app from the Shop keeps your data.

## See also

- Mini-apps (page using/mini-apps): what a Jenny App is.
- Scheduling (page using/scheduling): reminders and arrivals.
- Board (page using/board): where the app's card and the places strip live.
- Location (page using/location): what arriving at a place needs.
- Plans (page using/plans): a big job in steps that Jenny proposes, a different thing.
