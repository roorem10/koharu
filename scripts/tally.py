#!/usr/bin/env python3
"""Counts for the doc's tight-case section, straight from the runs (Gemma 4 26B with FLUX.3 Klein).
A build "keeps the cache" beside the two models if its letter is B, F or W (today's code, translator change alone, "idle");
it "empties" it there if its letter is A, G, S, U or V (as built, "beside", "before use").
Usage: python3 scripts/tally.py [batch ...]   (default: gf4 gf8r gv4 gv4c gv5 gv6)"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tight
R = tight.R
BATCHES = sys.argv[1:] or ["gf4", "gf8r", "gv4", "gv4c", "gv5", "gv6"]
KEEP = "BFW"
TRANSLATOR_CHANGE = {"A0": False, "A1": True, "B0": False, "B1": True, "F": False, "G": True, "S": True, "W": True, "U": True, "V": True}


def rng(vals, fmt="%.1f"):
    vals = sorted(vals)
    return "-" if not vals else (fmt % vals[0] if vals[0] == vals[-1] else (fmt + " to " + fmt) % (vals[0], vals[-1]))


runs = []
for b in BATCHES:
    names = [d for d in os.listdir(R) if d.startswith(b + "-") and os.path.exists(R + d + "/summary.json") and not os.path.exists(R + d + "/STOPPED-BY-TESTER.txt")]
    for d in sorted(names, key=lambda d: int(d.split("-")[1])):
        f = tight.facts(d)
        cell = d.split("-")[-1]
        f["batch"] = b; f["pos"] = int(d.split("-")[1]); f["cell"] = cell; f["keep"] = cell[0] in KEEP
        f["tc"] = TRANSLATOR_CHANGE[cell if cell in TRANSLATOR_CHANGE else cell[0]]
        f["pages"] = 8 if b == "gf8r" else 4
        dgl = [x[1] for x in f["dgl"]]
        f["failed"] = bool(f["errors"]) or "end" not in f or len(dgl) < (17 if f["pages"] == 8 else 8)
        if not f["failed"]:
            f["total"] = f["end"] - f["start"]; f["load"] = f.get("lend", 0) - f.get("ldev", 0); f["noload"] = f["total"] - f["load"]
            f["tail"] = f["end"] - f["dgl"][-1][0]; f["stalled"] = f["tail"] > 5
            f["w68"] = sum(dgl[5:]) if f["pages"] == 4 else None
            f["minbudget"] = min(f["budget"])
        runs.append(f)

reached = runs
failed = [f for f in runs if f["failed"]]
done = [f for f in runs if not f["failed"]]
print("runs that reached the call: %d | stopped: %d (%s)" % (len(reached), len(failed), ", ".join("%s after %.0f s" % (f["run"], f.get("end", 0) - f.get("start", 0)) for f in failed)))
first = [f for f in runs if f["pos"] == 1]; later = [f for f in runs if f["pos"] > 1]
print("first runs of a batch: %d, stopped %d | later runs: %d, stopped %d" % (len(first), sum(f["failed"] for f in first), len(later), sum(f["failed"] for f in later)))
for keep in (True, False):
    g = [f for f in runs if f["keep"] == keep]
    print("  builds that %s the cache: %d reached, %d stopped; first runs %d, stopped %d" % ("keep" if keep else "empty", len(g), sum(f["failed"] for f in g), sum(1 for f in g if f["pos"] == 1), sum(1 for f in g if f["pos"] == 1 and f["failed"])))
print("finished runs: %d | with memory pressure at warning or above at some sample: %d | without: %s" % (len(done), sum(1 for f in done if f["warn_s"] > 0), ", ".join(f["run"] for f in done if f["warn_s"] == 0)))
print("largest rise of swap over a run (end - start): %d MiB (%s)" % max((f["swap"][1] - f["swap"][0], f["run"]) for f in done))
print("context: %s" % {c: sorted({f.get("ctx") for f in runs if f["tc"] == c}) for c in (False, True)}, "| runs without / with the translator change: %d / %d" % (sum(1 for f in runs if not f["tc"]), sum(1 for f in runs if f["tc"])))
for pages in (4, 8):
    for keep in (True, False):
        g = [f for f in done if f["pages"] == pages and f["keep"] == keep]
        if not g: continue
        print("\n%d pages, builds that %s the cache: %d finished runs (%s)" % (pages, "KEEP" if keep else "EMPTY", len(g), " ".join(f["run"] for f in g)))
        print("  total %s s | without the translator's load %s s | load %s s" % (rng([f["total"] for f in g]), rng([f["noload"] for f in g]), rng([f["load"] for f in g])))
        print("  lowest budget %s MiB | warnings %s | runs with a text-encoder unload: %d | runs with a translator stall: %d (%s)" % (
            rng([f["minbudget"] for f in g], "%.0f"), rng([f["warn"] for f in g], "%d"), sum(1 for f in g if f["unload"] > 0), sum(1 for f in g if f["stalled"]),
            ", ".join("%s tail %.1f s" % (f["run"], f["tail"]) for f in g if f["stalled"])))
        if pages == 4:
            print("  last three redraws %s s | s at warning or above %s | s at critical %s" % (rng([f["w68"] for f in g]), rng([f["warn_s"] for f in g]), rng([f["crit_s"] for f in g])))
        else:
            print("  s at warning or above %s" % rng([f["warn_s"] for f in g]))
        print("  stalls by translator change: without %d of %d, with %d of %d" % (sum(1 for f in g if f["stalled"] and not f["tc"]), sum(1 for f in g if not f["tc"]), sum(1 for f in g if f["stalled"] and f["tc"]), sum(1 for f in g if f["tc"])))
        by = {}
        for f in g: by.setdefault(f["cell"][0], []).append(f)
        for c, fs in sorted(by.items()):
            print("    %s: n %d | total %s (mean %.1f) | without load %s | w6-8 %s | TE unloads in %d | stalls %d | warn-s %s" % (
                c, len(fs), ", ".join("%.1f" % f["total"] for f in fs), sum(f["total"] for f in fs) / len(fs), rng([f["noload"] for f in fs]),
                rng([f["w68"] for f in fs]) if pages == 4 else "-", sum(1 for f in fs if f["unload"] > 0), sum(1 for f in fs if f["stalled"]), rng([f["warn_s"] for f in fs])))
