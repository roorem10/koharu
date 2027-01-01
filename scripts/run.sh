#!/bin/zsh
# run.sh <name> <before|after> <image folder> [example args...]; switches come from the caller's environment.
R="$KOHARU_TESTS"
name=$1; exe=$2; images=$3; shift 3
out="$R/runs/$name"; rm -rf "$out"; mkdir -p "$out"
export HOME="$R/home"
env | grep -E "^(KOHARU|GGML)" > "$out/env.txt"
t0=$(python3 -c 'import time; print(time.time())')
"$R/bin/run-$exe" --out "$out" "$@" "$images" > "$out/run.log" 2>&1 &
pid=$!
/usr/bin/python3 "$R/scripts/sample.py" $pid "$out/mem.csv" &
wait $pid; code=$?
t1=$(python3 -c 'import time; print(time.time())')
wait
echo "exit $code seconds $(python3 -c "print(round($t1-$t0,1))")" > "$out/done.txt"
rm -f "$out/pages.khr" "$out/pages.khr-wal" "$out/pages.khr-shm"
cat "$out/done.txt"
