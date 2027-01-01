#!/bin/bash
# Builds the test program from the fork's full-run test branches: today's code, both changes, and the two
# variants of the idle memory change ("beside" and "idle"). Nothing is pushed; the binaries go to bin/.
set -e
R="$KOHARU_TESTS"
for pair in "full-main:run-full-main" "full-both:run-full-both" "full-beside:run-full-beside" "full-idle:run-full-idle"; do
  wt="${pair%%:*}"; bin="${pair##*:}"
  ( cd "$R/src/$wt" && CARGO_TARGET_DIR="$R/target" cargo build --release -p koharu-pipeline --example run > "$R/results/build-$bin.log" 2>&1 )
  cp "$R/target/release/examples/run" "$R/bin/$bin"
  echo "$bin: $(tail -1 "$R/results/build-$bin.log") $(git -C "$R/src/$wt" rev-parse --short=8 HEAD) $(shasum -a 256 "$R/bin/$bin" | cut -c1-16)"
done
