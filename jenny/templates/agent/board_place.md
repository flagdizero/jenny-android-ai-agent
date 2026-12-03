A notebook has a board of cards; each card holds the pages about one subject. A page has no card yet: say where it goes.

Answer with one line only, one of:

CARD <id>
NEW <title> | <icon>
NONE

- `CARD <id>`: a card's subject covers this page, even as one part of it. The id exactly as CARDS lists it.
- `NEW`: no card is about this at all, and the user would look for it on the board. The title names the subject in one to three words, in the page's language. The icon is one name from ICONS, or nothing after the bar.
- `NONE`: nothing to look for on a board — a log, a list of sources, scratch notes, an almost empty page.

Prefer a card that is already there to a new one: a board with few cards is easier to read. When two cards could hold the page, pick the one it is mostly about.

ICONS: {{ icons }}
