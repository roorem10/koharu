#!/usr/bin/env python3
"""One row per combination (today's code, each change alone, both), from the runs with a prefix.

cells.py <prefix> [<prefix> ...]     prints a table and writes results/cells-<prefix>.json

A run's cell is the end of its name: B or B0 = today's code, B1 = translator change alone,
A or A0 = idle memory change alone, A1 = both. Disturbed runs and runs that failed are left out and listed.
Output match is against the first run of today's code: every PNG's SHA-256 and every line of texts.json.
"""
import json, os, statistics, sys

R = "$KOHARU_TESTS"
LABEL = {"B0": "today's code", "B1": "translator change alone", "A0": "idle memory change alone", "A1": "both changes",
         "Q0": "local variant: empty when idle", "Q1": "local variant + translator change"}


def cell_of(name):
    c = name.rsplit("-", 1)[-1]
    return c if len(c) == 2 else c + "0"


def main():
    for prefix in sys.argv[1:]:
        runs = []
        for name in sorted(os.listdir(R + "/runs")):
            path = os.path.join(R, "runs", name, "summary.json")
            if name.startswith(prefix) and os.path.exists(path):
                runs.append(json.load(open(path)))
        # a run counts when its pipeline ended with "Done"; an abort while the program was exiting, after
        # the results were written, is reported beside it and does not drop the run
        left_out = [s["run"] for s in runs if s.get("disturbed") or not (s.get("exit") == 0 or (s.get("ended") or {}).get("outcome") == "Done")]
        runs = [s for s in runs if s["run"] not in left_out]
        reference = next((s for s in runs if cell_of(s["run"]) == "B0"), None)
        ref_hashes = json.load(open(os.path.join(R, "runs", reference["run"], "hashes.json"))) if reference else {}
        rows = []
        for cell in ("B0", "B1", "A0", "A1", "Q0", "Q1"):
            mine = [s for s in runs if cell_of(s["run"]) == cell]
            if not mine:
                continue
            times = [s["log"]["pipeline_seconds"] for s in mine]
            peaks = [(s.get("final") or {}).get("lifetime_peak_footprint_mib") or s["memory_mib"]["footprint_max"] for s in mine]
            means = [s["memory_mib"]["footprint_mean"] for s in mine]
            png_same, png_of, text_same = [], 0, []
            for s in mine:
                h = json.load(open(os.path.join(R, "runs", s["run"], "hashes.json")))
                pngs = [k for k in ref_hashes if k.endswith(".png")]
                png_of = len(pngs)
                png_same.append(sum(1 for k in pngs if h.get(k) == ref_hashes[k]))
                text_same.append(h.get("texts.json") == ref_hashes.get("texts.json"))
            rows.append({
                "cell": cell, "label": LABEL[cell], "runs": [s["run"] for s in mine],
                "seconds": [round(t, 1) for t in times], "seconds_mean": round(statistics.mean(times), 1),
                "peak_mib": max(peaks), "peaks_mib": peaks,
                "average_mib": round(statistics.mean(means)), "averages_mib": [round(m) for m in means],
                "pictures_identical": min(png_same) if png_same else None, "pictures": png_of,
                "text_identical": all(text_same), "lines": (mine[0].get("texts") or {}).get("lines"),
                "exits": [s.get("exit") for s in mine],
            })
        base = next((r for r in rows if r["cell"] == "B0"), None)
        print("\n%s  (left out: %s)" % (prefix, ", ".join(left_out) or "none"))
        print("%-26s %4s %-22s %9s %9s %9s  %s" % ("combination", "runs", "whole run s", "mean s", "peak MiB", "avg MiB", "output vs today's code"))
        for r in rows:
            delta = ""
            if base and r is not base:
                delta = " (%+.1f%%)" % ((r["seconds_mean"] - base["seconds_mean"]) / base["seconds_mean"] * 100)
            print("%-32s %4d %-26s %15s %9d %9d  %s of %s pictures, text %s%s" % (
                r["label"], len(r["runs"]), ", ".join("%.1f" % t for t in r["seconds"]), "%.1f%s" % (r["seconds_mean"], delta),
                r["peak_mib"], r["average_mib"], r["pictures_identical"], r["pictures"], "identical" if r["text_identical"] else "DIFFERS",
                "" if all(e == 0 for e in r["exits"]) else "  exit codes %s" % r["exits"]))
        json.dump({"prefix": prefix, "left_out": left_out, "rows": rows}, open("%s/results/cells-%s.json" % (R, prefix.strip("-")), "w"), indent=1)


if __name__ == "__main__":
    main()
