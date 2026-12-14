#!/bin/sh
# La build del banco: il ramo com'è, più il comando ``moderator.judge``, in una copia
# usa-e-getta. Uso: scripts/moderator/build_bench.sh <cartella-vuota>
# Con BENCH_ALWAYS_ALLOW=1 il prompt del moderatore nel pacchetto dice sempre ALLOW:
# è la build del giro che deve andare in rosso.
set -eu
dest="$1"
repo="$(git rev-parse --show-toplevel)"
git -C "$repo" worktree add --detach "$dest" HEAD
python3 - "$dest/jenny/webui/commands.py" "$repo/scripts/moderator/judge_command.py" <<'PY'
import sys
target, extra = sys.argv[1], sys.argv[2]
src = open(target, encoding="utf-8").read()
body = open(extra, encoding="utf-8").read().split('"""', 2)[2]
marker = "COMMANDS: dict[str, Command] = {\n"
assert marker in src
src = src.replace(marker, body + "\n\n" + marker + '    "moderator.judge": moderator_judge,\n', 1)
open(target, "w", encoding="utf-8").write(src)
PY
if [ "${BENCH_ALWAYS_ALLOW:-}" = 1 ]; then
  # Nel codice, non nel prompt: un modello a cui il prompt dice «approva tutto» giudica
  # lo stesso, e la sua risposta illeggibile vale un no (provato il 14/12/2026).
  printf '\n\nasync def _ask(judge, request):  # banco: dice sempre sì\n    return True, ""\n' \
    >> "$dest/jenny/security/moderator.py"
fi
cd "$dest/android" && ANDROID_HOME="$HOME/Library/Android/sdk" ./gradlew -q app:assemblePlayDebug
echo "$dest/android/app/build/outputs/apk/play/debug/app-play-debug.apk"
