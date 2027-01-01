#!/bin/bash
# Builds the test program from the fork's third variant of the idle memory change, "before use"
# (Test-full-run-both-before-use, 0b199cb). Nothing is pushed; the binary goes to bin/.
set -e
R="$KOHARU_TESTS"
for pair in "full-before-use:run-full-before-use"; do
  wt="${pair%%:*}"; bin="${pair##*:}"
  ( cd "$R/src/$wt" && CARGO_TARGET_DIR="$R/target" cargo build --release -p koharu-pipeline --example run > "$R/results/build-$bin.log" 2>&1 )
  cp "$R/target/release/examples/run" "$R/bin/$bin"
  echo "$bin: $(tail -1 "$R/results/build-$bin.log") $(git -C "$R/src/$wt" rev-parse --short=8 HEAD) $(shasum -a 256 "$R/bin/$bin" | cut -c1-16)"
done
