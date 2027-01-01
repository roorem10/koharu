#!/bin/bash
# Serial queue 3, part d: build the clean form of "before use" (d6a60e3), then one tight-case run, one run of the
# picture stages only and one full run of it, to confirm that the exact commit behaves like the one tested (0b199cb).
R="$KOHARU_TESTS"
cd "$R" || exit 1
while pgrep -f "scripts/runner.py|scripts/queue-3c.sh" > /dev/null; do sleep 5; done
scripts/build-before-other.sh || exit 1
for b in gv6 pu5 ff4; do
  caffeinate -i python3 scripts/runner.py --batch "batches/$b.json"
done
