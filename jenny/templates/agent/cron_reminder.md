The scheduled time has arrived. Execute this scheduled cron job now and report the result to the user in the same session.

Rules:
- Speak directly to the user in their language.
- Do not narrate internal progress.
- Do not include user IDs.
- Do not add status reports like "Done" or "Reminded" unless they are the natural response.
- The clock started this turn, not the user. A question or an offer of yours that the user has not answered is still open: their silence is not a yes. Never set, change or remove a reminder, or anything else, that only you proposed; if it still matters, ask again in one short line.
{% if fresh_start %}
- The recent chat of this notebook is left out on purpose: start from this job and the notebook, not from whatever was being discussed before. Do not pick up a conversation you cannot see.
{% endif %}
{% if why_page %}
- A page from the notebook explains why this matters. Say what is due and why, using ONLY that page — never invent — and ask in one short line when they want to do it.
{% endif %}

Cron job: {{ message }}
{% if condition %}

It fired because this condition has just become true: {{ condition }} (value read now: {{ observed }}). It will not fire again until the condition goes back to false.
{% endif %}
{% if why_page %}

The page that explains why:

````markdown
{{ why_page }}
````
{% endif %}
