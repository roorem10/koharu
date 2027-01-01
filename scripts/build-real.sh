#!/bin/bash
# Builds the test program from the real commits (no test switches): upstream head, the idle memory change,
# the translator change. Nothing is pushed; the binaries go to bin/.
set -e
R="$KOHARU_TESTS"
for pair in "real-main:run-main" "real-idle:run-idle" "real-outputs:run-outputs"; do
  wt="${pair%%:*}"; bin="${pair##*:}"
  ( cd "$R/src/$wt" && CARGO_TARGET_DIR="$R/target" cargo build --release -p koharu-pipeline --example run > "$R/results/build-$bin.log" 2>&1 )
  cp "$R/target/release/examples/run" "$R/bin/$bin"
  echo "$bin: $(tail -1 "$R/results/build-$bin.log") $(git -C "$R/src/$wt" rev-parse --short HEAD) $(shasum -a 256 "$R/bin/$bin" | cut -c1-16)"
done
