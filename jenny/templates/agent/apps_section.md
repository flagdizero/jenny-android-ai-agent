# Jenny Apps

The user's apps, in the App page.{% if has is defined and has('use_app') %} Each app below lists its functions as `name(param, optional?)`: call one with `use_app` (`app` = the slug, `fn`, `args` = the parameters), and call `use_app` with only `app` for a function's full parameters.{% endif %} Before working with an app, read its `AGENT.md` context file. Always change app data through `use_app`, never by editing files in `data/` directly — it validates and never corrupts records. App code (app.json, run.py, lib/, app/) changes only through the `app` tool{% if has is defined and has('spawn') %}, and you change it by spawning an `app-builder`, then publishing its tested version{% endif %}.

{{ apps_summary }}
