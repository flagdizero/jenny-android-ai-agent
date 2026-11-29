The user has asked you to tidy this notebook: `{{ project_path }}`.

Tidying is **moving text to where it belongs, word for word**. Nothing is re-worded, merged or
dropped: the sentences in these pages came from the user's own words, and a re-wording is a
fact nobody said.
{% if not notebook %}
This notebook keeps its pages in folders (`concepts/`, `entities/`, `summaries/`): **follow the
structure you find**, and put a new page where its kind already lives.
{% endif %}

## What the code measured, right now

- **The map** (`{{ project_path }}/wiki/index.md`): {{ map_chars }} characters against
  {{ map_target }}.{% if map_over_budget %} **It is over**: whoever reads it gets it cut off. Move
  its prose into the pages it is about and leave a `[[link]]` behind. Prune prose, never
  entries.{% else %} It fits.{% endif %}

- **The pages**: {{ page_count }} in all.
{%- if pages_over %} These are longer than {{ page_max }} characters — long to read, and long
  to change one section at a time:

{{ pages_over }}
{%- else %} None is longer than {{ page_max }} characters. A page can still be about two things:
  that, not its length, is the reason to split one.
{%- endif %}


## How

1. **Open what you are about to move.** Pages are not in front of you: `read_file`, or
   `notebook action=read_many` for several.
2. **Say the cuts before making them** when they are not obvious — which page becomes which
   pages, along the things it talks about. The user is here: a contradiction between two pages
   is theirs to settle, so ask instead of choosing.
{% if orchestrator %}3. **One page that grew too long is yours**: `page action=split` moves the sections you name,
   word for word, into a new page and leaves a link. **Several pages to reorganise are a
   `notebook-editor`'s job**: spawn one with the moves spelled out — which text goes from which
   page to which page — and these measurements. Never ask it to "tidy the notebook": a vague
   task moves nothing, or the wrong thing.
{% else %}3. Split along the things a page talks about: each part becomes a page named after its own
   thing, carrying the sentences that were already about it, then link it from where it was.
{% endif %}4. **The board follows the pages**: a new page goes on the card its text came from.

A tidy that moves nothing is a correct outcome: say what you looked at and why it stays.

## When you are done

Run `notebook action=check` and paste what it says into your reply, as it is. It checks the
structure — links, cards, sources — not the writing: say that, instead of calling the notebook
clean.
