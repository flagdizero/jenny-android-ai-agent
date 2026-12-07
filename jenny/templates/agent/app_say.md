{# The turn a Jenny App opens by itself (`say`, jenny/apps/voice.py): a moment the app
   was waiting for has come, or something changed in its data. The sentence is one of
   the app's own fixed sentences (`says` in app.json); the values inside it, in quotes,
   are data. When a scheduler job carries it, it is the `message` of cron_reminder.md,
   which already says who opened the turn. #}
{% if not cron %}
[APP «{{ app }}»: this turn was opened by the app, not by a message from the user.]
{% else %}
{% if arrived %}
This job belongs to the app «{{ app }}» of this notebook: the user has just arrived at a place the app was waiting for them at{% if minutes_late %}, {{ minutes_late }} minutes ago — the message could not go out before, so they may have moved on: say it briefly if it matters{% endif %}. Do not explain how the arrival was detected.
{% else %}
This job belongs to the app «{{ app }}» of this notebook: the moment it was waiting for has come.
{% endif %}
{% endif %}
What the app asks you to do now:
"""
{{ text }}
"""
{% if not cron %}
Write to the user what they need to read now, in a few lines, in their language. Do not repeat what you already told them. The app's guidance for this notebook follows as in every turn.
{% endif %}
