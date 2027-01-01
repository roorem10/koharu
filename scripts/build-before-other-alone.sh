#!/bin/bash
# Builds the test program from the fork's "before use" variant WITHOUT the translator change
# (Test-full-run-torch-cache-before-other-models, d37f6c6: the same patch as Perf-empty-torch-cache-before-other-models
# 370e7f0, on top of today's code and the test-only seed, 25eebb4). Nothing is pushed; the binary goes to bin/.
set -e
R="$KOHARU_TESTS"
for pair in "full-before-other-alone:run-full-before-other-alone"; do
  wt="${pair%%:*}"; bin="${pair##*:}"
  ( cd "$R/src/$wt" && CARGO_TARGET_DIR="$R/target" cargo build --release -p koharu-pipeline --example run > "$R/results/build-$bin.log" 2>&1 )
  cp "$R/target/release/examples/run" "$R/bin/$bin"
  echo "$bin: $(tail -1 "$R/results/build-$bin.log") $(git -C "$R/src/$wt" rev-parse --short=8 HEAD) $(shasum -a 256 "$R/bin/$bin" | cut -c1-16)"
done
