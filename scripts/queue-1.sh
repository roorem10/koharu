#!/bin/bash
# Serial queue: Gemma on 20 pages as on the PC, Qwen-Image on 8 pages, then build the real commits and
# run them on the picture stages. One run at a time; nothing leaves the machine.
R="$KOHARU_TESTS"
cd "$R" || exit 1
caffeinate -i python3 scripts/runner.py --batch batches/g20r.json
caffeinate -i python3 scripts/runner.py --batch batches/q8r.json
caffeinate -i scripts/build-real.sh
caffeinate -i python3 scripts/runner.py --batch batches/pr4.json
caffeinate -i python3 scripts/runner.py --batch batches/o2r.json
