---
title: Notebook board
source: docs/using/board.md
---

# Notebook board

A notebook (page using/projects) opens on its **board**: a few cards pinned to one screen, one card per subject the notebook keeps coming back to. Each card opens a **drawer**, a short summary of that subject written from the notebook's wiki pages, with links to the pages themselves. The wiki stays the source of truth; the board is the face of it, and the way in.

The board replaced the notebook's page list and its graph map. Both are gone from the home, and so is the file that remembered where you had dragged the map's nodes (`workspace/.jenny/map-layout.json`, removed at the next start). Every page is still there and still reachable, from a drawer or from search.

## Getting there

Tap a notebook on the **Notebooks** page and it opens on its board, under the header row **← Notebooks › name**. A notebook you pinned as a page of its own opens its board as soon as you land on that page. The notebook's chat is behind Jenny: tap her and its conversation comes up full screen over the board, which stays visible beneath; tap her again, or press Back, to return to the board.

<p align="center"><img src="../img/chat-over-board.png" alt="A notebook's chat open over its board, which stays visible beneath, blurred" width="300"></p>

Back from the board returns to the notebook's chat. Back from a drawer returns to the board, and back from a page returns to the drawer you opened it from — or to the board, if you opened it from search.

## What is on the board

<p align="center"><img src="../img/notebook-board.png" alt="A notebook's board: six polaroid cards, the soil sensor's strip, decks of photos and lilac notes beside the cards, yellow reminders, a mint automation label and threads" width="300"></p>

| Thing | What it is |
|---|---|
| **Cards** | Polaroids, one per subject — *Maple*, *Monstera* — with an icon and the subject's name. Tap one to open its drawer. A card can also **be an app** (*Portfolio*, *WaterBot*): its live value takes the place of the photo, and tapping it opens the app — see App cards (page using/board#app-cards). |
| **Sticky notes** | One yellow note per card that has reminders: its next three, each with its date, and *+N more* for the rest. A thread runs from the note's pin to its card's pin. Tapping it opens that card's drawer, where the care calendar (page using/board#the-drawer) lists them all. Reminders that belong to the **whole notebook** gather on one more yellow note, free on the cork and without a thread; tapping it opens their list in a sheet, with **+ Reminder**. A reminder is a job of the scheduler: one with a date fires once and then it is gone; one that waits on an app's value is a line too, and says how often it is checked; one that waits for you to arrive at a place (page using/scheduling#arriving-at-a-place) says where ("on arrival at…"), and "on hold" when Jenny cannot read the position. |
| **Labels** | One mint label per card that has automations (page using/board#cron) — notebook crons that repeat: one row each, with how often in big (*Every Sunday at 18:30*), its name and its last run, and *+N more* after three. Tied to its card by a mint thread, beside the card's sticky note: two branches from the same card. The automations of the **whole notebook** are on one free label, without a thread. Tapping a card's label opens its drawer; tapping the free one opens its automations in a sheet, with **Pause**, **Change** and **Remove**. |
| **Lilac notes** | One lilac note per card that has your notes (page using/board#note), gathered: the two newest, each with its date, and *+N notes* for the rest; with more than one, the edge of a second sheet shows under it. Tied to its card by a thread, like the yellow one. Tapping it opens all the card's notes in a sheet, right there on the board. |
| **Galleries** | A card's photos (page using/board#photo): the three newest fanned out as small polaroids, the front one with its note, and how many there are. Tied to its card by a thread. Tapping it opens the card's gallery in a sheet, right there on the board. |
| **Threads** | Thin red lines between two cards that a page ties together. See Threads (page using/board#threads). |
| **Since you last looked · N new** | A row at the top, shown only when something changed since you last opened the board. See Since you last looked (page using/board#since-you-last-looked). |

The board is a **wall** you move around in every direction, with its origin in the middle: the screen you see when you open it is the origin, and there is room to the left, right, above and below. One finger on the background moves the wall, two fingers zoom and move it like a map — a pinch can start with a finger on a card, which then stays where it was. Opening a notebook from outside frames everything on its board, the slips of its apps included, and a double tap on the background frames it all again; on a computer the wheel moves it and Ctrl + wheel zooms. Drag a card near the edge of the screen and the wall moves with it. A new card is placed in the free spot nearest to the middle of what you are looking at, and a card's sticky note next to it, wherever that card is. It holds at most **40 items**, cards and yellow sticky notes together — one note per card, however many reminders it holds, plus the free note of the whole notebook — and up to 16 threads. Lilac notes, galleries and labels do not count: they come from a card's drawer or from something you asked Jenny, and a photo or a cron should never be what fills the board. Positions are stored as percentages of the screen, from −1,000 to 1,000 (the screen to the right starts at 100, the one to the left at −100), so the same board fits a square screen and a tall one.

Three buttons in the header work on the board: **+** asks what to add — a new card (see Your cards (page using/board#your-cards)), a reminder for the whole notebook, or an automation, which opens the notebook's chat with the request started for Jenny — the **lens** opens search (page using/board#search), and the **list** icon swaps the board for a plain list of the same cards — name, next reminder, how many notes and photos, signal — for anyone who prefers a list, and for screen readers.

### One signal per card

A card shows at most one signal, so that when something lights up it means something. In order of priority:

| Signal | Meaning |
|---|---|
| Red corner — *problem* | An app on this card (in its drawer, or the card itself) is in alarm, or its data has stopped arriving. |
| Yellow corner — *coming up* | The card's nearest dated reminder is due within **14 days**. |
| Blue dot — *new* | The drawer was rewritten since you last opened it. |

No signal means nothing needs you.

### Gestures

- **Tap** a card, its yellow sticky note or its label to open the drawer; a lilac note, a gallery, or the free note and label of the whole notebook open their sheet on the board.
- **Drag** a card, a sticky note, a label or a gallery to move it. Its pin turns red: a red pin marks something you placed, a grey one something placed by the code when it was created. Jenny never moves a card or a note on her own — not the ones you placed, not the ones she placed; she does it when you ask her to (see Asking Jenny (page using/board#asking-jenny)). A card's position is chosen once, when it is created: in the free spot nearest to where it was asked for — the middle of what you are looking at, or the point you held.
- **Press and hold** a card (about half a second) to lift it: its threads turn bold and show their labels, the cards at the other end lift, the rest of the board dims, and a bar rises at the bottom with **Rename** and **Remove from the board**. Tap the background, the **×** on the bar or Back to put everything back.
- **Press and hold** the empty wall to make a new card right there, under your finger.

### Your cards

The board's shape is yours, and you change it directly, or by asking Jenny (page using/board#asking-jenny):

- **New card**: the **+** in the header, or a press and hold on the empty wall. You give it a name; it is born empty, in the free spot nearest to where you asked, and fills as Jenny puts pages in it when you ask, or as you add sections.
- **Rename**: from the bar of a held card, or at the bottom of its drawer. The name becomes yours, and Jenny no longer rewrites it.
- **Remove from the board**: from the same two places. There is no question first: the card goes, and **Undo** appears for a few seconds. Undo puts it back where it was, with its threads. Meanwhile what the card did by itself stops — its notebook crons and its reminders pause — and resumes with the undo. A removed card can be put back for **7 days** (the last 5 removed); after that it is gone for good, together with its crons and reminders. The wiki is never touched: its pages stay, and search finds them.

### Asking Jenny

In the notebook's chat you can ask for any change to the notebook, in your own words: *split this card into one per plant*, *move the vase pages to the Ginkgo card*, *tie the fig to the terrace project*, *remind me to divide the cherry in November*, *put the old card away*. A small change — a card, a thread, a reminder, a page moved to another card — Jenny makes herself, in the turn. A big one, such as splitting or merging several pages, she hands to a helper of hers, the **notebook editor**, which changes pages, the map and the board, and rewrites the drawer of every card whose pages it moved. The board under the chat redraws itself when it is done.

What Jenny or the editor changes this way counts as yours, exactly as if you had done it by hand, and the turn's chip lets you go back to before it. When a request could mean two things — or is only a question, *could this card be split?* — Jenny asks once before doing anything.

### App cards

A Jenny App (page using/mini-apps) goes on the board as a **card of its own**. Polaroids are the things; apps are **strips**: paper two polaroids wide, with the app's icon, its name and one datum on the right (*4 to buy*, *today +0.8 %* — or, when the app names none, its state: *at 14:02*, *stopped · 2 d ago*, *in alarm*), and below a few **blocks** the app chose: a big value with its trend, a week's chart, a list you can tick, a row of buttons, this week, this month, a progress bar, the latest photos…

Strips come in four sizes — **S, M, L, XL**: an M is as tall as a polaroid, an XL as two. The size comes from the app, not from its data, so the board never jumps when the numbers change; a list that does not fit ends with *and N more*. When the data stops arriving the strip greys out and the datum on the right says how old it is — an old value never looks fresh — and an alarm turns the value and the corner red. An app with no data at all stays a polaroid with its icon.

**Tapping a strip opens the app**: its screen; an app with no screen opens the card's drawer, which starts from the same strip. **Up close** — once the board is zoomed in enough for a finger — the controls inside a strip work right there: tick the shopping list, press *Water now*, flip a switch. Farther away they sleep, and any tap opens the app, so a tap meant for the strip never fires a button by mistake.

An app never goes inside another card's drawer, and a subject card always keeps its own photo. When an app belongs with a subject — *Portfolio* with *ETF* — the two cards are tied by a **thread**. That is what **Next to «ETF»** does when you put an app in a notebook from the App page, and **App → Or put one of your apps next to it…** from a drawer.

### Threads

A thread is always visible as a thin line with no words on it; its label — the reason two cards are tied, in a few words, such as *seeds taken from it* — appears when you press and hold either card. A drawer also lists its card's threads, and tapping one opens the card at the other end; the **×** beside it removes the thread, and Jenny will not propose that thread again. A board has at most **16** threads: more than that would be the graph the board replaced. On her own, Jenny adds threads only by proposing them; ask her in the chat and she ties two cards for you.

## The drawer

<p align="center"><img src="../img/notebook-drawer.png" alt="The drawer of the Lemon tree card: its brief, a polaroid from its photos and a lilac note" width="300"></p>

Tap a card and its drawer opens. From the top:

1. **The title**, the number of wiki pages the drawer covers and when it was last updated.
2. **The brief**: one or two sentences on the state of this subject now. Under it, in a row, **your photos** and **your notes**, if the card has any: a small deck of polaroids on the left (see Photo (page using/board#photo)) and one of lilac sticky notes on the right (see Note (page using/board#note)); on a narrow screen one goes under the other.
3. A warning when a mini-app section in this drawer is in alarm or stalled, saying that the data comes from the app, not from the wiki.
4. **The care calendar**: the card's reminders, each shown once, on a timeline — **Today**, then one group per month, then the ones that wait for an app's value (**When it happens**), with how often each is checked. The nearest is a yellow card with a **Done** button; every reminder has a **⋯** with **Edit**, **Done** and **Remove**. The brief and the sections do not repeat the dates: the calendar is where they are.
5. **The sections.** Every notebook has a *skeleton*, the list of sections every drawer has, in the same order on every card — for a plant notebook, *Pot and repotting, Water, Feeding, Light, History*. Each section is two short sentences, with chips that open the pages it was written from. Sections are folded: a row with the title and the first line; tap it to read the rest, the pages and **Correct**. A section the pages have nothing on is left out rather than filled with "no data". A blue dot beside a section's title means its text changed since you last opened the drawer.
6. **Your sections**, if you added any (see below).
7. **Threads**, if the card has any.
8. **The pages (N)**: a collapsed list of every page in this drawer.

A drawer that has not been written yet says so. Jenny writes it when she changes that card's pages, and Dream when it puts the notebook in order (page using/memory#dream-putting-a-place-in-order).

### Correcting a section

The drawer is written by Jenny from the wiki, so you do not edit it directly: you correct it, and the correction goes to the page it came from.

1. Open a section and tap **Correct** under it. Its text becomes a text field, and a line under it names the page the correction will go to — the section's first source page: *I write it into "…" when this conversation closes.*
2. Write what it should say, and tap **Send to Jenny**.
3. The correction is a thing **you said**: it is written to the notebook's journal as a line marked `[said]`, naming the card and the section, and the same line is added at the bottom of that page, among the notes that wait. Until it is dealt with, the section shows your text with a paperclip: *Your correction · I write it into "…" at the close*.
4. When the notebook's conversation next goes quiet, Dream (page using/memory#dream-putting-a-place-in-order) writes the correction into the page and rewrites the drawer from the corrected page. The section then shows **Written into the page** until you next open the drawer. `/dream` in the notebook's chat does it at once.

A correction does not take you to the chat, and there is no report file: it takes the same road as a note you leave on the card.

### Adding a section

The yellow **+** at the bottom right — the same corner as the + of the Notebooks page — stays on screen while the drawer scrolls. It opens a fan of six kinds: reminder, note, app, cron, photo and other; tap outside it, the **×** or Back to close it. They are yours: Jenny does not add, change or remove them on her own — only when you ask her in the chat. Apps are sections that can be moved up or removed; removing one never changes the wiki. A card's crons are not sections: they are listed under **Automations**, from the jobs themselves. Notes and photos are not sections: they are the two decks under the brief. An app or a cron always comes that way: Jenny makes it **because you asked for it**.

The rule behind apps and crons: **everything a notebook does by itself is on its board, where you can see it.** An app's timed function reads a value for free; a cron is a job Jenny does on a schedule. Both carry the same signature — how often, the last run, the next one, and whether it uses the model.

#### Note

Something to remember, in your words — *it stays on the south windowsill only in winter*. Notes are lilac sticky notes — yellow is for reminders. In the drawer a card's notes are a small deck under the brief, newest in front, under **YOUR NOTES · N**; on the board they are gathered on the card's lilac note (page using/board#what-is-on-the-board). In the drawer tap the deck and the front note slides off to the side and goes to the back, bringing the next one forward.

**All ›** — or a tap on the lilac note on the board — opens them all in a sheet, two to a row, with **New note** first. A note there shows at most four lines, and **Read all** when it is longer; tap a note to open it in full, with its date and whether it is in the wiki yet. **Edit** turns it into text you can change — **Save**, **Cancel**, and **Remove**, which asks first. **Note** in the drawer's **+** opens the sheet straight on a new note.

The note stays on the card as you wrote it, and it is also written to the notebook's journal as a line marked `[said]`, so it reaches the wiki like anything you say in the chat. The note shows **to be worked into the notebook** until Dream has read that line at a close, then **✓ in the wiki**. Editing a note writes a new journal line; the old one stays, because the journal is append-only.

#### Reminder

Something to do, with a date: **What?** and **When?**, and a **Month only** box for something like "around March". The reminder goes into the card's care calendar and, when it is among the card's next three, onto its sticky note on the board. A reminder that concerns the whole notebook — *bring all the plants indoors on 1 December* — has no card: add it from the board's **+** or from the free note's sheet, or ask Jenny, who decides where it belongs. **Done** takes it away, and a `[said]` journal line records that it was done. **Remove**, from its **⋯**, takes it away; **Edit** changes its text or date. See Reminders (page using/board#reminders) for when you are told.

#### App

An app that shows **live data** — a sensor, a price, a count, a portfolio's value — and keeps it fresh. Since October 2026 there are no separate "micro apps": it is an ordinary app (page using/mini-apps), and it lives on its own card next to this one (App cards (page using/board#app-cards)). An app placed inside a drawer by an older version (a micro app, after the update) stays there and is drawn as below; the drawer of an app card with no screen shows its summary the same way.

**App** asks *What do you want to see, or do?*; your sentence goes to the notebook's chat, and Jenny writes the app there and puts it on the board as a card of its own, tied to this one by a thread. She **runs its reader once before saving it**, and tells you the first value actually read and where it came from — *Acerello: 38 % · online, read from the WaterBot hub at 14:02*. **Or put one of your apps next to it…**, at the bottom of the sheet, does the same with an app you already have (asking for its parameters — which sensor, which plant — so the same app can be two cards showing two different things).

The drawer draws the app's **summary** in one of five shapes, always the same way:

| Shape | For | Example |
|---|---|---|
| value (the default) | one number, big, with its trend and alarm | *Acerello 38 %* |
| chips | several values side by side | *Temperature 18° · Rain 70 % · Wind 12 km/h* |
| progress | a value towards a target | *41,200 / 80,000 words* and a bar |
| list | rows: the first column is the title, the others the line below | *7 to buy*: milk, eggs… |
| table | a few columns (up to 4), a few rows (up to 20) | three funds: name, value, weight |

For a list or a table the drawer also counts the rows: that count is what the trend, **Remind me when…** and the journal events work on.

An app with a timed function is read every *N* minutes (at least 15) with **no model turn**, so a reading costs nothing, and right after every change you make (a purchase recorded on its screen, or said to Jenny), so its value always matches its data. The section shows the value big, up to two more values as chips, a trend, the signature *every 30 min · from waterbot-imh*, up to two of the app's functions as buttons (*Water now*), **Open the app** when it has a screen, and **Remind me when…**, **Change** (asks Jenny in the chat) and **Remove** (the placement only: the app stays in the App page).

When something goes wrong the last good value stays, greyed, with its age, and the section says who fixes it:

| What happened | What you see |
|---|---|
| the device or the network did not answer | a note under the value; it tries again by itself, and this never counts as broken |
| the function failed three times in a row | **It broke**, the card's red corner, and **Ask Jenny to fix it** |
| a reading never stopped | it is put on hold until it is fixed |
| the app is in the trash | **Put the app back** |

Alarm and stale data light the card's red corner, and a change of state (into alarm, stalled, back to normal) writes **one** journal line marked `[inferred]` and one *since you last looked* row; the readings themselves never go into the wiki. Placing an app here also lets this notebook's chat use it (see Apps on a notebook's board (page using/mini-apps#apps-on-a-notebooks-board)).

#### Cron

A job Jenny does by herself on a schedule — *every morning look at the weather and tell me whether to water*, *every Monday look for new listings*. Ask for it in the notebook's chat (from a drawer, **Cron** opens the chat with *In the … drawer, every …* for you to finish). **Jenny decides where it belongs, without asking**: on the card it is about, or on the **whole notebook** when it concerns all of it, several cards or nothing on the board.

A cron that repeats is a row of a mint label (page using/board#what-is-on-the-board) on the board — the card's, or the free one of the whole notebook — and a card's crons are also in its drawer, under **Automations**. Each shows what the job does, how often in words (*every Sunday at 18:30*), its next run, its last result — *Last result (Monday 09:02): 3 new listings* — and **uses the model**, because every run is a real turn. A run that has something to say also delivers it in the notebook's chat, with the usual notification; a run with nothing to say only updates the label. **Pause**, **Change** and **Remove** are in the drawer and in the free label's sheet. A cron that fires once is a date: it is a line of a sticky note (page using/board#what-is-on-the-board).  See Notebook crons (page using/scheduling#notebook-crons).

#### Photo

A picture — how the plant looked when it arrived, how it turns red in October — with a few words of yours about it. A card's photos are a **gallery**: white polaroids held by tape (lilac is for notes, yellow for reminders). In the drawer they are a small deck under the brief, newest in front, under **YOUR PHOTOS · N**: tap the deck and the front photo slides off to the side and goes to the back, bringing the next one forward. On the board they are the card's gallery (page using/board#what-is-on-the-board).

**All ›** — or a tap on the gallery on the board — opens them all in a sheet, three to a row, newest first, with **New photo** first. Tap a photo and it opens as an **album page**: the square polaroid with its note on the left; on the right its date, whether the note is in the wiki yet, and **Edit the note** (you write it right on the polaroid — **Save**, **Cancel**), **Full screen** and **Remove from the card**, which asks first. **All photos** goes back to the grid, the arrows to the photo before or after.

Tap the polaroid, or **Full screen**, and the photo opens **whole**, in its own proportions, over a blurred backdrop of its own colours, with its note under it and one dot per photo. Swipe for the next one; pinch, or tap, to zoom. **✕** or Back returns to the album page.

**New photo**, or **Photo** in the drawer's **+**, asks for a picture and opens it on its own album page, with the field for its note on the polaroid. The note is optional. Nothing is sent until **Save**: **Cancel** leaves nothing behind. The picture is resized on the phone first (longest side 1,600 pixels, JPEG) and stored in the notebook's `raw/photos/`.

A photo's note follows a note's rules: it is written to the notebook's journal as a `[said]` line that ends with the photo's path, so Dream carries it into the wiki — the note, not the picture — and the photo shows **to be worked into the notebook**, then **✓ in the wiki**. A photo without a note writes nothing to the journal. Removing a photo takes it off the card; the file stays in `raw/photos/`, and what already reached the wiki stays.

Jenny sees a card's photos: when you talk about a card — its whole name, or a word of it that no other card has — its drawer reaches her with its photos, their notes and their paths, and she opens one when she needs to look at it. In the message right after you pin a photo or a note, she is told what you pinned, even if you do not name the card: *did you see it?* is enough.

#### Other

Opens the notebook's chat with a sentence ready — *In the Maple drawer I'd like a section that…* — for you to finish and send.

## Pages, from a drawer

Tapping a page chip opens the page in the reader, with **Edit** and **Report** as described in Wiki (page using/wiki#reading-a-page). Links inside a page are shown through the board, in three kinds:

| Link | Looks like | Opens |
|---|---|---|
| A page in the **same drawer** | an ordinary link | that page, in place of the current one |
| A page in **another drawer** | a link with a chip naming the card, *▸ Monstera* | that card's drawer |
| A page **not on the board** | a dotted link | a sheet with the first ~170 characters of the page, **Close**, and **I want it on the board** |

The pages themselves do not change: the `[[links]]` stay as they are written, and only the reader shows them this way.

**I want it on the board** makes a card for that page at once, named after the page, next to the card you came from. Its drawer is empty until it is written; to put the page into an existing card instead, ask Jenny in the chat.

## Search

The lens is the one way to everything in the notebook, including pages that are in no drawer. It searches card names and every page, with the same rules the page search always had: page contents, not just titles; accents optional; the last word matching by prefix; titles ranking above a word buried in a paragraph. Each result says where it lives: **card** for a card, the card's name for a page in a drawer, **not on the board** for a page that is in none. A card opens its drawer, a page in a drawer opens in the reader (and back returns to that drawer), and a page off the board opens the preview sheet.

## The envelope: Jenny's proposals

**There is no envelope any more.** Until version 2.0.0 a background pass filed proposals there — a new card, a thread, a card to put away — and they waited for your yes or no. The pass is gone (see The gardener (page using/gardener)), and so is the envelope.

The board's shape — which cards, where, which threads — is still yours: you change it directly (see Your cards (page using/board#your-cards)) or ask Jenny to (see Asking Jenny (page using/board#asking-jenny)). What she used to file there she now says **in the chat**, as a sentence you can answer: a card that seems to be missing, a thread between two cards. When Dream, putting the notebook in order, finds several notes about a subject that has no page, its message says so.

If a notebook still had proposals in its envelope when you updated, a message in that notebook's chat lists them, once.

### A notebook's first board

A notebook that has pages but no board does not get one on its own. The empty board says *I build the board when you ask me, in the chat*, with an example sentence — *Build the board of this notebook* — and tapping it opens the chat with the sentence ready. Jenny then proposes the skeleton of the drawers and the cards, and builds them when you agree.

A page that fits no card stays off the board, which is fine: it remains searchable.

### A new notebook

When you create a notebook in the home, its chat opens over the board and Jenny greets you (see Creating a notebook (page using/projects#creating-a-notebook)). The skeleton is not asked: while the board is still empty you can ask her in the chat for the sections you want — *Pot and repotting, Water, Feeding, Light, History*.

Close the chat and you find the empty board. *The board is empty* comes with an example sentence; tapping it opens the chat with the sentence ready to finish. The board fills as you talk and ask.

## Since you last looked

The row at the top counts what happened since you last opened the board: cards added or put away, threads added, pages put into drawers, drawers rewritten, corrections applied, what a notebook cron or reminder said when it ran, a mini-app section that changed state. Tap it for the list.

Every line is written by the code, from what was actually done, not by the model. Opening the board marks them as seen.

## Reminders

A notebook's reminders are jobs of the scheduler (page using/scheduling), like everything that happens "later": they live in the scheduler's list next to the personal chat's, and carry a label that says where they belong — the notebook, and the card when they have one. They come from two places: the ones you add (in a drawer, or for the whole notebook from the board's **+**), and the ones Jenny takes from what you say in the chat — something you decide or plan with a date (*repot it around March*) becomes a reminder on the card it is about, or on the whole notebook when it concerns no card in particular, pointing at the page that explains why. You can also ask for one from the personal chat: *remind me to repot the maple in March, in the plants notebook*.

- A **dated** reminder is a job that fires once: at **09:00** (your time zone) on its day, or on the first of the month when only the month is known — or at the exact time you asked for. If the app was not running then, it fires as soon as it is back.
- It rings in the **notebook's chat**, whichever chat it was asked from, with a notification, and Jenny says **why**: what is due and the reason, taken from the page the reminder points to.
- Once it has fired it is **gone** — from the sticky note, from the calendar, from the list. Before that, **Done** takes it away and writes a `[said]` journal line that it was done; **Remove** just takes it away.

A reminder can also wait on an app's value instead of a date — *when moisture is below 20*. That is a job that **repeats**, at the pace you choose: **Remind me when…**, on an app section in a drawer, asks what to do, whether the value should drop below or rise above a threshold, and **Check every** — 1 hour, 6 hours or 1 day. At each check the code runs the app's reader and compares the fresh value: while the condition is false nothing else happens, and the model is not involved, so a check costs nothing. When it becomes true Jenny tells you, once; it is armed again only after a check finds it false. It stays on the sticky note, with its pace, until you mark it **Done** or **Remove** it.

The system job **`reminders`** — the notebook clock — no longer looks at reminders: every **15 minutes** it runs the app functions that are due, notices when an app section changes state, and clears the cards removed more than a week ago. It is registered when the wiki is enabled (`wiki.enabled`), is listed among the protected system jobs (page using/scheduling#protected-system-jobs), and costs nothing: an app's reading never involves the model.

## What Jenny sees in a notebook with a board

In the notebook's conversation, the board takes the place of the map (`wiki/index.md`) in the block Jenny gets on every turn: one line per card, with its brief, what runs by itself in its drawer (*auto: cron Weather*), its nearest reminder, and a problem flag when an app in its drawer is in alarm, stalled or broken, within **2,000 characters**, plus how many pages are off the board. One more line carries what belongs to the whole notebook — the names of its crons and its nearest reminder — even on a board with no cards. When your message names a card, that card's whole drawer is added to that turn — up to two drawers per message. See What Jenny actually sees (page using/projects#what-jenny-actually-sees-the-board-the-map-and-the-pages).

## What Dream does to the board

When the notebook's conversation goes quiet, Dream (page using/memory#dream-putting-a-place-in-order) writes the waiting notes — your corrections, the notes and photo notes you left on cards — into their pages, and rewrites the drawer of each card whose pages it changed.

That is all it can do to a board, and the code enforces it: of the board tool it has only *show* and *write a drawer*. It cannot move, add or remove a card, touch your sections, threads or skeleton, or take a page out of a drawer. Research wikis — the ones with `concepts/` or `entities/` folders and no journal — get no board; a notebook you keep a journal in gets one whatever its folders look like.

## Where it is stored

Everything lives inside the notebook's folder, so it is part of your backups and snapshots (page using/backup):

```text
workspace/wikis/<notebook>/
  board/
    board.json         the board: skeleton, cards and their positions, your sections,
                       the cards that are apps, threads, since rows, the cards removed
                       in the last week (for Undo)
    cards/<id>.json    each drawer's written summary — derived from the wiki, regenerable
    corrections.json   the last corrections you sent from a drawer, for the paperclip
  raw/photos/          photos added to drawers
```

The files under `board/cards/` are summaries of the wiki: a missing one is rewritten when its card's pages next change, or when you ask Jenny. `board.json` is yours: losing it loses your layout and sections. The notebook's reminders and crons are not in the notebook: they are jobs of the scheduler, in Jenny's state database. The apps placed on a board are not in the notebook: they live in `workspace/apps/`, with their data, and a notebook only points at them.

## See also

- Notebooks (page using/projects) — what a notebook is, capture, and what Jenny sees on every turn.
- Memory and Dream (page using/memory) — notes, and the pass that writes them into pages when a conversation closes.
- Plans (page using/plans) — reorganising a whole notebook, step by step, with a way back.
- Wiki (page using/wiki) — reading, editing and reporting a page.
- Mini-apps (page using/mini-apps) — the apps whose data can sit in a drawer.
- Scheduling and proactivity (page using/scheduling) — the jobs a reminder is made of, and the system jobs, the notebook clock among them.
