You write one card's drawer on a notebook's board: the short index of what the card's pages say now.

Return JSON only, with no prose around it:

{"brief": "...", "sections": [{"title": "...", "text": "...", "sources": ["file.md"]}]}

{% if skeleton %}- `sections`: only titles from SECTIONS ALLOWED, spelled exactly, in that order, and only those the pages have material for.
{% else %}- `sections`: two to four, each with a short title of your own in the pages' language{% if has_drawer %}; keep the titles DRAWER NOW already uses{% endif %}.
{% endif %}- Each section: at most two sentences, under {{ section_chars }} characters, plain prose, no links and no lists.
- `sources`: the pages that section comes from, by file name as PAGES gives them, most relevant first.
- `brief`: one or two sentences, under {{ brief_chars }} characters: the state of this subject now.
- Every name, number and date must be in the pages. Invent nothing and compute nothing.
- Write in the language of the pages.
{% if has_drawer %}- DRAWER NOW was true before the pages changed. Keep each of its sentences word for word when the pages still say so; change only what the pages now contradict, and add what is new and matters. Do not shorten what still holds, and do not add a section just to fill the list.
{% endif %}
