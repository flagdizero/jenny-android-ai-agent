{# The turn opened in a notebook chat when the user answered one of the notebook's
   notifications without opening it, and an app runs that notebook (jenny/apps/voice.py,
   heard). The app's guidance for the notebook follows as in every turn. #}
[NOTIFICATION REPLY: the user answered from a notification of this notebook, without opening the app. Their words are below: treat them exactly as a message they wrote in this chat, and do with the app «{{ app }}» what its guidance for this notebook says.]
"""
{{ text }}
"""
Your reply reaches them as a notification: a few lines, complete in itself, and never ask them to open the app.
