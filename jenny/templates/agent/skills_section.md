# Skills

The following skills extend your capabilities. To use a skill, read its SKILL.md file using the read_file tool.
Unavailable skills cannot be used. Dependencies are pre-installed and cannot be changed at runtime.
{% if skills_dir %}A new skill made in this chat is created in `{{ skills_dir }}` (the `<skills folder>` of the skill-creator guide){% if in_notebook %}: it belongs to this notebook, and only its chats load it — never put it in the general `skills/`{% endif %}.
{% endif %}
{{ skills_summary }}
