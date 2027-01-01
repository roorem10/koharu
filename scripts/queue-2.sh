#!/bin/bash
# Serial queue 2: the two local variants on the picture stages and in the tight case, Gemma with the default
# picture models on upscaled pages, a short full run of the real upstream build against the test build,
# a closing run of today's code on the upscaled set, the translator change with page pictures, and the
# translator-only harness with the display off. One run at a time; nothing leaves the machine.
R="$KOHARU_TESTS"
cd "$R" || exit 1
for b in p3v gt4 r20 g20u v2 v20 t1u-5 h40b; do
  caffeinate -i python3 scripts/runner.py --batch "batches/$b.json"
done
