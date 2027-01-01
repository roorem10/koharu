#!/bin/bash
# Runs the corrected dry-run test (bin/dry-run-3, fork commit 2501291) with the stand-in home folder, as every test
# program here must be started. With KOHARU_DRY_RUN_REAL it also loads each model once with zeros for weights.
# Records the test store, the installed Koharu's folders and the crash-report count before and after.
R="$KOHARU_TESTS"
S=<scratch>
T="$S/dryrun-tmp"
mkdir -p "$T"
listing() { (cd "$R/home/Library/Caches/koharu" && find . -type f -exec stat -f '%N %z %m' {} + | sort); }
installed() { for d in "$HOME/Library/Caches/koharu" "$HOME/Library/Application Support/Koharu" "$HOME/.koharu" "$HOME/Library/Logs/Koharu"; do [ -e "$d" ] && find "$d" -newer "$S/dry3-stamp" 2>/dev/null; done | wc -l | tr -d ' '; }
touch "$S/dry3-stamp"
listing > "$S/store-before-3.txt"
crash_before=$(ls "$HOME/Library/Logs/DiagnosticReports" | wc -l | tr -d ' ')
echo "start $(date '+%H:%M:%S'), store files $(wc -l < "$S/store-before-3.txt" | tr -d ' '), reports $crash_before"
( while sleep 1; do echo "$(date '+%H:%M:%S') pressure $(sysctl -n kern.memorystatus_vm_pressure_level) free_pages $(vm_stat | awk '/Pages free/{gsub("\\.","",$3); print $3}') rss_mib $(ps -axo rss=,comm= | awk '/bin\/dry-run-3/{s+=$1} END{printf "%d", s/1024}')"; done > "$R/results/dry-mac-real-2.mem" ) &
sampler=$!
HOME="$R/home" KOHARU_DRY_RUN_OTHERS=1160 KOHARU_DRY_RUN_REAL=1160 KOHARU_DRY_RUN_OUT="$R/results/dry-mac-real-2.json" KOHARU_DRY_RUN_DIR="$T" "$R/bin/dry-run-3" dry_run --ignored --nocapture > "$R/results/dry-mac-real-2.out" 2>&1
code=$?
kill $sampler 2>/dev/null
listing > "$S/store-after-3.txt"
echo "end $(date '+%H:%M:%S'), exit $code"
echo "store unchanged: $(cmp -s "$S/store-before-3.txt" "$S/store-after-3.txt" && echo yes || echo NO)"
echo "placeholders left: $(find "$T" -type f | wc -l | tr -d ' ')"
echo "installed Koharu entries changed: $(installed)"
echo "reports now: $(ls "$HOME/Library/Logs/DiagnosticReports" | wc -l | tr -d ' ') (before $crash_before)"
echo "worst memory pressure level seen: $(awk '{print $3}' "$R/results/dry-mac-real-2.mem" | sort -n | tail -1), lowest free pages: $(awk '{print $5}' "$R/results/dry-mac-real-2.mem" | sort -n | head -1), largest test-process memory: $(awk '{print $7}' "$R/results/dry-mac-real-2.mem" | sort -n | tail -1) MiB"
grep -n -E "^SHORT|^REAL|^took|test result|panicked" "$R/results/dry-mac-real-2.out" | head -20
