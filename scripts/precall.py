#!/usr/bin/env python3
"""The call at which three tight-case runs stopped: the first detection that starts after both big models have
loaded. For every run of the given batches prints what the program held just before that call and what the next
few seconds looked like, so that builds and finished/stopped runs can be compared.
Usage: python3 scripts/precall.py gf4 gf8r gv4 gv4c gv5 gv6      (reads only; prints one line per run)"""
import csv, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tight
R = tight.R


def one(run):
    ev = list(tight.events(run))
    start = next((t for t, l, r in ev if "++ pipeline run;" in r), None)
    lend = next((t for t, l, r in ev if "offloaded" in r and "layers to GPU" in r), None)
    if start is None or lend is None:
        return None
    call = None; page = None
    for t, l, r in ev:
        m = re.search(r"\+\+ inference; stage=detect pages=\[([\d, ]+)\]", r)
        if m and t > lend:
            call, page = t, m.group(1); break
    if call is None:
        return None
    # the translator's turn that starts within 50 ms of the call, if any
    turn = any(abs(t - call) < 0.05 and "++ inference; stage=translate" in r for t, l, r in ev)
    redraws = sum(1 for t, l, r in ev if "DGL execution completed in" in r and t <= call)
    fail = next((t for t, l, r in ev if "a run failed" in r), None)
    done = next((t for t, l, r in ev if t > call and re.search(r"inference\{stage=detect pages=\[%s\][^}]*\}: koharu_pipeline::stages: close" % re.escape(page), r)), None)
    rows = [{k: float(v) for k, v in r.items()} for r in csv.DictReader(open(R + run + "/mem.csv"))]
    before = [r for r in rows if r["t"] <= call]
    after = [r for r in rows if call < r["t"] <= call + 6]
    b = before[-1]
    return {
        "run": run, "call": call - start, "page": page, "turn": turn, "redraws": redraws,
        "stopped": fail is not None and fail - call < 10, "took": ((fail if fail and fail - call < 10 else done) or 0) - call,
        "fp": b["footprint_mib"], "gfx": b["graphics_mib"], "swap": b["swap_mib"], "free": b["free_mib"], "press": int(b["pressure"]),
        "fp_max": max([r["footprint_mib"] for r in after] or [0]), "free_min": min([r["free_mib"] for r in after] or [0]),
        "swap_max": max([r["swap_mib"] for r in after] or [0]), "press_max": max([int(r["pressure"]) for r in after] or [0]),
        "free_min_before": min(r["free_mib"] for r in before[-6:]),
    }


def main():
    names = [d for d in os.listdir(R) if any(d.startswith(p + "-") for p in sys.argv[1:]) and os.path.exists(R + d + "/summary.json")
             and not os.path.exists(R + d + "/STOPPED-BY-TESTER.txt")]
    names.sort(key=lambda d: (sys.argv[1:].index(d.split("-")[0]), int(d.split("-")[1])))
    print("run          letter | call at s  page  turn  redraws | before: footprint graphics swap  free press | next 6 s: footprint max  free min  swap max  press max | call took s | outcome")
    out = []
    for run in names:
        f = one(run)
        if not f:
            print("%-12s did not reach the call" % run); continue
        f["letter"] = run.split("-")[2]
        out.append(f)
        print("%-12s %-4s | %7.2f  %-4s  %-4s  %d | %6.0f %6.0f %6.0f %6.0f %d | %6.0f %6.0f %6.0f %d | %5.2f | %s" % (
            run, f["letter"], f["call"], f["page"], "yes" if f["turn"] else "no", f["redraws"], f["fp"], f["gfx"], f["swap"], f["free"], f["press"],
            f["fp_max"], f["free_min"], f["swap_max"], f["press_max"], f["took"], "STOPPED" if f["stopped"] else "finished the call"))
    print()
    print("reached the call: %d | stopped at it: %d" % (len(out), sum(f["stopped"] for f in out)))
    for name, pick in (("without the translator change (B0, A0, F)", lambda f: f["letter"] in ("B0", "A0", "F")),
                       ("with the translator change (B1, A1, G, S, W, U, V)", lambda f: f["letter"] in ("B1", "A1", "G", "S", "W", "U", "V"))):
        g = [f for f in out if pick(f)]
        if g:
            fp = sorted(f["fp"] for f in g)
            print("  footprint before the call, %s: n %d, %.0f to %.0f MiB, median %.0f" % (name, len(g), fp[0], fp[-1], fp[len(fp) // 2]))
    for letter in sorted(set(f["letter"] for f in out)):
        g = [f for f in out if f["letter"] == letter]
        print("  %-3s n %2d stopped %d | footprint before %s | swap rise in the next 6 s: %s" % (
            letter, len(g), sum(f["stopped"] for f in g), " ".join("%.0f" % f["fp"] for f in g), " ".join("%.0f" % (f["swap_max"] - f["swap"]) for f in g)))
    st = [f for f in out if f["stopped"]]; ok = [f for f in out if not f["stopped"]]
    print("  stopped runs: free before %s | finished runs: free before %.0f to %.0f (median %.0f)" % (
        " ".join("%.0f" % f["free"] for f in st), min(f["free"] for f in ok), max(f["free"] for f in ok), sorted(f["free"] for f in ok)[len(ok) // 2]))
    print("  stopped runs: swap before %s | finished runs: swap before %.0f to %.0f (median %.0f)" % (
        " ".join("%.0f" % f["swap"] for f in st), min(f["swap"] for f in ok), max(f["swap"] for f in ok), sorted(f["swap"] for f in ok)[len(ok) // 2]))
    print("  finished runs whose swap rose by 500 MiB or more in the 6 s after the call: %s" % " ".join(
        "%s(+%.0f)" % (f["run"], f["swap_max"] - f["swap"]) for f in ok if f["swap_max"] - f["swap"] >= 500))
    print("  the call started together with a translator turn in %d of %d runs" % (sum(f["turn"] for f in out), len(out)))


if __name__ == "__main__":
    main()
