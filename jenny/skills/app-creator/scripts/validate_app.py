"""Kept only so an older installation's copy is overwritten on update.

Validation lives in the `app` tool: `app action=draft` (or `edit`) checks the
manifest, loads run.py, checks the screen, runs the self-running functions once
on the app's real data, and tells you exactly what is wrong. Nothing to run here.
"""

MESSAGE = (
    "validate_app.py is retired: validation is `app action=draft` (or `edit`), which "
    "checks the manifest, run.py and the screen and runs the self-running functions once."
)

if __name__ == "__main__":
    print(MESSAGE)
