#!/bin/bash
# Serial queue 3, part b: one full run of the variant "idle", a third round of the four builds in the tight case with nothing else running, the translator change with page pictures on two pages, today's code in both test families on
# 20 pages, and the translator-only harness with the display off. One run at a time; nothing leaves the machine.
R="$KOHARU_TESTS"
cd "$R" || exit 1
while pgrep -f "scripts/runner.py" > /dev/null; do sleep 5; done
for b in fw1 gv4c v2 r20f h40b; do
  caffeinate -i python3 scripts/runner.py --batch "batches/$b.json"
done
