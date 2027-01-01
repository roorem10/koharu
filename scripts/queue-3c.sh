#!/bin/bash
# Serial queue 3, part c: build the fork's third variant of the idle memory change ("before use", 0b199cb), then
# full runs on 100 regular pages of today's code, "before use" and "idle" (warm, back to back), then the tight case
# ("idle" once more, then "before use" and "beside" mirrored), then the picture stages only ("before use" and
# today's code mirrored). One run at a time; nothing leaves the machine.
R="$KOHARU_TESTS"
cd "$R" || exit 1
while pgrep -f "scripts/runner.py" > /dev/null; do sleep 5; done
scripts/build-before-use.sh || exit 1
for b in ff3 gv5 pu4; do
  caffeinate -i python3 scripts/runner.py --batch "batches/$b.json"
done
