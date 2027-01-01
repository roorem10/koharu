#!/bin/zsh
# peek.sh <run name> <log pattern> [seconds to wait after the pattern]
# When runs/<run>/run.log first shows the pattern, saves the system's own memory summaries of the
# test program (footprint and vmmap) into results/. Both stop the program for a moment, so this is
# only for runs that are not timed.
R="$KOHARU_TESTS"
run="$1"; pat="$2"
for i in {1..3600}; do
  if [ -f "$R/runs/$run/run.log" ] && sed 's/\x1b\[[0-9;]*m//g' "$R/runs/$run/run.log" | grep -q -- "$pat"; then break; fi
  [ -f "$R/runs/$run/done.txt" ] && { echo "run ended before the pattern showed"; exit 1; }
  sleep 1
done
sleep ${3:-5}
pid=$(pgrep -f "$R/bin/run-" | head -1)
[ -z "$pid" ] && { echo "no test program found"; exit 1; }
footprint "$pid" > "$R/results/footprint-$run.txt" 2>&1
vmmap --summary "$pid" > "$R/results/vmmap-$run.txt" 2>&1
echo "saved for pid $pid"
