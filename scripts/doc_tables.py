#!/usr/bin/env python3
"""Prints the doc's three tables on the variants of the idle memory change as Markdown, straight from the runs,
so that no figure is copied by hand. Peak = highest lifetime peak of the runs, average = mean of the runs' averages.
Usage: python3 scripts/doc_tables.py"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tight
R = "$KOHARU_TESTS/runs/"
NAMES = [("F", "Today’s code"), ("G", "Idle memory change as built"), ("S", "Variant “beside”"), ("W", "Variant “idle”"), ("U", "Variant “before use”"), ("V", "“Before use”, clean commit")]


def summ(run):
    p = R + run + "/summary.json"
    return json.load(open(p)) if os.path.exists(p) else None


def runs_of(prefixes, letter):
    out = []
    for p in prefixes:
        for d in os.listdir(R):
            if d.startswith(p + "-") and d.split("-")[-1][0] == letter and os.path.exists(R + d + "/summary.json") \
                    and not os.path.exists(R + d + "/STOPPED-BY-TESTER.txt"):  # a run the tester stopped counts for nothing
                out.append(d)
    return sorted(out, key=lambda d: (prefixes.index(d.split("-")[0]), int(d.split("-")[1])))


def join(vals):
    vals = list(vals)
    return vals[0] if len(vals) == 1 else ", ".join(vals[:-1]) + " and " + vals[-1]


def n(v):
    return "{:,}".format(int(round(v)))


def same(run, ref, files=("hashes.json", "texts.json")):
    for f in files:
        a, b = R + run + "/" + f, R + ref + "/" + f
        if not (os.path.exists(a) and os.path.exists(b)) or open(a, "rb").read() != open(b, "rb").read():
            return False
    return True


def table(title, prefixes, ref, extra=None, files=("hashes.json", "texts.json"), also=None):
    print("\n" + title)
    head = ["Build", "Runs", "Time (s)", "Peak memory (MiB)", "Average memory (MiB)"] + ([extra[0]] if extra else []) + ["Output"]
    print("| " + " | ".join(head) + " |"); print("|" + "---|" * len(head))
    for letter, name in NAMES:
        rs = runs_of(prefixes, letter) + [r for r in (also or {}).get(letter, [])]
        if not rs: continue
        ss = [(r, summ(r)) for r in rs]
        done = [(r, s) for r, s in ss if s["ended"]["outcome"] == "Done"]
        stopped = [(r, s) for r, s in ss if s["ended"]["outcome"] != "Done"]
        times = join("%.1f" % s["log"]["pipeline_seconds"] for r, s in done)
        if stopped: times += "; %d stopped after %s s" % (len(stopped), join("%.0f" % s["log"]["pipeline_seconds"] for r, s in stopped))
        peak = max(s["final"]["lifetime_peak_footprint_mib"] for r, s in done)
        mean = sum(s["memory_mib"]["footprint_mean"] for r, s in done) / len(done)
        ok = all(same(r, ref, files) for r, s in done)
        row = [name, str(len(done)) + (" and %d stopped" % len(stopped) if stopped else ""), times, n(peak), n(mean)]
        if extra: row.append(extra[1](done))
        row.append("identical" if ok else "DIFFERS")
        print("| " + " | ".join(row) + " |   <!-- " + " ".join(rs) + " -->")


def pictures_end(done):
    return join(n(max(s["log"]["stages"][k]["last_end"] for k in ("detect", "recognize", "inpaint"))) for r, s in done)


def budget(done):
    vals = sorted({int(round(min(tight.facts(r)["budget"]))) for r, s in done})
    return join(n(v) for v in vals)


if __name__ == "__main__":
    table("### picture stages only, 100 regular pages", ["pv8", "pu4", "pu5"], "pv8-1-F", files=("hashes.json",))
    table("### default models, 100 regular pages, all four stages", ["fs1", "fw1", "ff3", "ff4"], "t1r-1-B0", extra=("Picture stages done at (s)", pictures_end), also={"G": ["t1r-5-A1"]})
    table("### tight case, 4 regular pages", ["gv4", "gv4c", "gv5", "gv6"], "gv4-1-G", extra=("FLUX’s lowest budget (MiB)", budget))
