#!/usr/bin/env python3
"""Compares the output of runs with each other: same.py <run> <run> ...

For every pair: how many PNGs have the same SHA-256 (by file name), whether texts.json is byte-identical, and,
when it is not, how many text lines differ in what was read and in the translation. Prints no page text.
"""
import json, os, sys

R = "$KOHARU_TESTS"


def lines(run):
    path = os.path.join(R, "runs", run, "texts.json")
    if not os.path.exists(path):
        return None
    out = []

    def walk(x, where):
        if isinstance(x, dict):
            if any(k in x for k in ("translation", "translated", "text", "source")):
                src = x.get("text", x.get("source"))
                out.append((where, src if isinstance(src, str) else None, x.get("translation", x.get("translated"))))
            for k, v in x.items():
                if isinstance(v, (dict, list)):
                    walk(v, where + (k,))
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, where + (i,))
    walk(json.load(open(path)), ())
    return out


def main():
    runs = sys.argv[1:]
    H = {}
    for r in runs:
        p = os.path.join(R, "runs", r, "hashes.json")
        H[r] = json.load(open(p)) if os.path.exists(p) else None
    L = {r: lines(r) for r in runs}
    for r in runs:
        h = H[r]
        print("%-16s pictures %s  lines %s  with a translation %s" % (
            r, sum(1 for k in h if k.endswith(".png")) if h else "none",
            len(L[r]) if L[r] is not None else "none",
            sum(1 for x in L[r] if x[2]) if L[r] is not None else "-"))
    print()
    for i, a in enumerate(runs):
        for b in runs[i + 1:]:
            if not H[a] or not H[b]:
                print("%-16s vs %-16s  no output to compare" % (a, b))
                continue
            names = sorted(set(k for k in H[a] if k.endswith(".png")) | set(k for k in H[b] if k.endswith(".png")))
            same = sum(1 for k in names if H[a].get(k) == H[b].get(k))
            text = H[a].get("texts.json") == H[b].get("texts.json")
            extra = ""
            if not text and L[a] is not None and L[b] is not None:
                if len(L[a]) != len(L[b]):
                    extra = "  line counts %d and %d" % (len(L[a]), len(L[b]))
                else:
                    src = sum(1 for x, y in zip(L[a], L[b]) if x[1] != y[1])
                    tr = sum(1 for x, y in zip(L[a], L[b]) if x[2] != y[2])
                    extra = "  of %d lines: read differently %d, translated differently %d" % (len(L[a]), src, tr)
            diff = [k for k in names if H[a].get(k) != H[b].get(k)]
            kinds = {}
            for k in diff:
                kind = k.rsplit("_", 1)[-1]
                kinds[kind] = kinds.get(kind, 0) + 1
            print("%-16s vs %-16s  pictures identical %d of %d%s  text %s%s" % (
                a, b, same, len(names), ("  (differ: %s)" % kinds) if diff else "", "identical" if text else "DIFFERS", extra))


if __name__ == "__main__":
    main()
