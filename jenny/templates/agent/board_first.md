A notebook has pages and no board yet. Make its first board: group the pages into cards, one card per subject the user would look for.

Return JSON only, with no prose around it:

{"sections": ["...", "..."], "cards": [{"title": "...", "icon": "...", "pages": ["file.md"]}], "off": ["file.md"]}

- Every page goes on exactly one card or in `off`. Use the file names exactly as PAGES gives them; invent none.
- `off`: nothing to look for on a board — a log, a list of sources, scratch notes, an almost empty page.
- Few cards, at most {{ max_cards }}: pages about the same subject share a card. A card holds a single page only when no other page is about that subject.
- A card that would hold most of the pages, or that is named after the whole notebook, is no card: split it into the parts the user follows one by one — for a wedding the venue, the guests, the budget, not one card «Wedding».
- A named thing that several pages are about — one plant with its pages on soil, light and pruning — gets its own card, never one shared with another thing of its kind. Single pages that are each one item of a series — episodes, recipes, weekly entries — share the series' card.
- `title`: the subject in one to three words, in the pages' language — what the user would call it. One subject, never a list of the card's pages.
- `icon`: one name from ICONS, or "".
- `sections`: the three or four short headings every card's summary will use, in the pages' language and fitting this notebook — for a project, something like State, Decided, Open, Next.

ICONS: {{ icons }}
