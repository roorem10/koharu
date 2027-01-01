#!/bin/bash
# Serial queue 3, part a: builds the fork's full-run test branches, then the picture stages for today's code, both changes and
# the variants "beside" and "idle" (two mirrored rounds), one full run of "beside", and the four builds in the tight case. One run at a time; nothing leaves the machine.
R="$KOHARU_TESTS"
cd "$R" || exit 1
while pgrep -f "scripts/runner.py" > /dev/null; do sleep 5; done
caffeinate -i scripts/build-full.sh || exit 1
for b in pv8 fs1 gv4; do
  caffeinate -i python3 scripts/runner.py --batch "batches/$b.json"
done
