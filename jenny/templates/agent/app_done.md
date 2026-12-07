{# The turn opened when a background function of a Jenny App ends and the function
   asked to wake Jenny (`"wake": true` in app.json). Written by code; what the app
   returned is data from the app, not words of the user. #}
[APP «{{ app }}»: the background function `{{ fn }}` {{ "has finished" if ok else "failed" }}. This turn was opened by the app, not by a message from the user.]
{% if text %}
{{ "It returned" if ok else "The error" }}: {{ text }}
{% endif %}
{% if ok %}
Tell the user what they need to know about it, in a few lines, and go on with what you were doing for them if this result was the missing piece. Do not repeat what you already told them.
{% else %}
Tell the user in one or two lines that it did not work and why, if the reason is readable. Do not run it again by yourself more than once.
{% endif %}
