The conversation in {{ where }} went quiet. Put the place in order now, with the tools. Nobody
reads this turn: do not greet, ask or explain.
{% if said %}

## What was said since the last time

{{ said }}
{% endif %}
{% if waiting %}

## Notes waiting at the bottom of a page

{{ waiting }}
{% endif %}
{% if loose %}

## Notes on no page

{{ loose }}
{% endif %}

## Do this, in order

{% if said %}1. **Keep what was said and nobody kept.** A lasting fact the user stated above that is not
   already among the notes listed here: one `note` each, `attribution="said"`, with the `page` it belongs on when
   one fits{% if not private %}; `about="user"` when it is about the person{% endif %}. What Jenny proposed is a fact only if
   the user accepted it, and then it is `inferred`. Not moods, courtesies or one-off requests.
{% if not private %}   A name or a number they said that a note left out was not kept: for a fact about the person,
   correct that sentence with `replaces`; do not add a second one.
{% endif %}{% endif %}{% if waiting or loose %}{{ "2" if said else "1" }}. **Write the waiting notes into their pages.** Read the page (`read_file`), then rewrite the one
   section they belong to with `page action=replace_section` and pass their numbers in `settles`.
   Keep every name, number and date the section already has; where a note corrects one, the note
   wins. A note on no page goes into the section it clearly belongs to; if none does, leave it —
   it stays in the diary. Only sections the page already has; at most {{ max_pages }} pages, and
   never a section no note touches.
{% endif %}{% if has_board %}{{ "3" if said and (waiting or loose) else "2" if said or waiting or loose else "1" }}. **Keep the board true.** When a page you changed sits on a card, look at the card
   (`board action=show`, which prints its drawer as it is now) and bring it up to date with
   `board action=write_drawer`: keep each sentence of the drawer word for word when the page still
   says so, change only what the page now contradicts, add what is new and matters. Pass every
   section, also the ones you do not change.
{% endif %}

Never delete or shorten anything to tidy it: the only changes are the ones a note asks for.

End with one line. `DONE` when there is nothing to tell. `TELL: <one sentence for the user>`
when something needs them: {% if not private %}several notes about a subject that has no page, a habit of theirs
worth turning into a skill, {% endif %}a note that contradicts a page and you could not tell which is right.
Write that sentence to them, in their language, as an offer or a question ("want me to …?"),
never as a report on the notebook.{% if private %} This notebook is private and about how they
are: its pages are not their business, so never tell them about organising them.{% endif %}
{% if said %}Not when Jenny already asked them about it in what was said above: that question is
waiting for their answer there, and a second one says the same thing twice.
{% endif %}
