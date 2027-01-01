#!/usr/bin/env python3
"""Per-run rows for a batch: rows.py <prefix> [reference run]

One line per run in run order: build, pipeline seconds, footprint peak and average (MiB), exit, outcome, and how its
output compares with the reference run (default: the first run of today's code in the batch). Prints no page text.
"""
import json, os, re, sys

R = "$KOHARU_TESTS"
sys.path.insert(0, os.path.join(R, "scripts"))
from same import lines  # noqa: E402

NAMES = {"B": "today's code", "B0": "today's code", "B1": "translator change alone", "A": "idle memory change alone",
         "A0": "idle memory change alone", "A1": "both changes", "Q": "local variant", "Q0": "local variant",
         "M": "real upstream head", "I": "real idle memory change", "O": "real translator change",
         "T": "trim when short (local)", "F": "today's code", "G": "both changes as built", "S": "variant beside", "W": "variant idle", "U": "variant before use", "V": "before use, clean commit"}


def main():
    prefix = sys.argv[1]
    if prefix == "fa1":  # in batch fa1 the cell T is the build of "before use" without the translator change (d37f6c69)
        NAMES["T"] = "before use, alone"
    runs = sorted((d for d in os.listdir(os.path.join(R, "runs")) if re.match(re.escape(prefix) + r"-\d+-", d)),
                  key=lambda d: int(d[len(prefix) + 1:].split("-")[0]))
    ref = sys.argv[2] if len(sys.argv) > 2 else next((r for r in runs if r.rsplit("-", 1)[1] in ("B", "B0", "M", "F")), runs[0])
    H = lambda r: json.load(open(os.path.join(R, "runs", r, "hashes.json"))) if os.path.exists(os.path.join(R, "runs", r, "hashes.json")) else {}
    href, lref = H(ref), lines(ref)
    print("reference for output:", ref, "| pictures", sum(1 for k in href if k.endswith(".png")), "| lines", len(lref) if lref is not None else None,
          "| with a translation", sum(1 for x in lref if x[2]) if lref is not None else None)
    for r in runs:
        p = os.path.join(R, "runs", r, "summary.json")
        if not os.path.exists(p):
            print(r, "no summary yet")
            continue
        s = json.load(open(p))
        m = s["memory_mib"]; f = s.get("final") or {}; l = s["log"]
        h, ln = H(r), lines(r)
        names = sorted(set(k for k in h if k.endswith(".png")) | set(k for k in href if k.endswith(".png")))
        same = sum(1 for k in names if h.get(k) == href.get(k))
        if ln is None or lref is None:
            text = "no text file"
        elif len(ln) != len(lref):
            text = "line counts differ (%d against %d)" % (len(ln), len(lref))
        else:
            src = sum(1 for x, y in zip(ln, lref) if x[1] != y[1])
            tr = sum(1 for x, y in zip(ln, lref) if x[2] != y[2])
            text = "lines identical (%d)" % len(ln) if src == 0 and tr == 0 else "of %d lines: read differently %d, translated differently %d" % (len(ln), src, tr)
        cell = r.rsplit("-", 1)[1]
        print("%-12s %-25s %8.2f s  peak %5s  average %5.0f  exit %3s  %-6s | pictures identical %d of %d | %s" % (
            r, NAMES.get(cell, cell), l.get("pipeline_seconds") or float("nan"), f.get("lifetime_peak_footprint_mib"), m["footprint_mean"],
            s["exit"], str((s.get("ended") or {}).get("outcome"))[:6], same, len(names), text))


if __name__ == "__main__":
    main()
