#!/bin/bash
# Builds (does not run) the koharu-llm test binary that holds the "dry_run" test of the fork branch
# claude/project-thread-hxan1u (346a683, one test-only commit on upstream's head 25ed13e). The test asks llama.cpp
# what it would reserve for every catalog model, from file headers kept in the branch; it loads no weights.
# The binary goes to bin/dry-run. It must be started with HOME pointed at the test home, like every test program.
set -e
R="$KOHARU_TESTS"
cd "$R/src/dry-run"
CARGO_TARGET_DIR="$R/target" cargo test -p koharu-llm --release --no-run --message-format=json > "$R/results/build-dry-run.json" 2> "$R/results/build-dry-run.log"
exe=$(python3 - "$R/results/build-dry-run.json" <<'PY'
import json, sys
exe = None
for line in open(sys.argv[1]):
    try: o = json.loads(line)
    except Exception: continue
    if o.get("reason") == "compiler-artifact" and o.get("executable") and o.get("target", {}).get("name") == "koharu_llm" and o.get("profile", {}).get("test"):
        exe = o["executable"]
print(exe or "")
PY
)
[ -n "$exe" ] || { echo "no test executable found"; tail -5 "$R/results/build-dry-run.log"; exit 1; }
cp "$exe" "$R/bin/dry-run"
echo "dry-run: $(tail -1 "$R/results/build-dry-run.log") $(git -C "$R/src/dry-run" rev-parse --short=8 HEAD) $(shasum -a 256 "$R/bin/dry-run" | cut -c1-16)"
echo "downloads during the build: $(grep -c -E 'Downloaded|Downloading' "$R/results/build-dry-run.log")"
