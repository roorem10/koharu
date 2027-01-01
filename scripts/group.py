#!/usr/bin/env python3
"""One row per build for the runs with a prefix: group.py <prefix> [reference run for output]

For each build letter (the end of the run's name): the runs' pipeline seconds (mean and each value), the highest
footprint peak, the mean of the runs' average footprints, the busy time of each stage's calls, processor seconds,
and how many runs gave output identical to the reference (default: the first run of today's code in the prefix).
Runs that did not end with "Done" are listed and left out of the means. Prints no page text.
"""
import hashlib, json, os, statistics, sys

R = "$KOHARU_TESTS"
BUILD = {"B": "today's code (earlier test family)", "A": "idle memory change (earlier test family)",
         "Q": "local: empty when no call waits", "T": "local: trim when short",
         "M": "real upstream head", "I": "real idle memory change", "O": "real translator change",
         "F": "today's code", "G": "both changes as built", "S": "variant beside", "W": "variant idle", "U": "variant before use", "V": "before use, clean commit"}


def pictures(run):
    out = {}
    base = os.path.join(R, "runs", run)
    for root, _, files in os.walk(base):
        for f in files:
            if f.lower().endswith(".png"):
                p = os.path.join(root, f)
                out[os.path.relpath(p, base)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return out


def texts(run):
    p = os.path.join(R, "runs", run, "texts.json")
    return open(p, "rb").read() if os.path.exists(p) else None


def main():
    prefix = sys.argv[1]
    names = sorted(n for n in os.listdir(R + "/runs")
                   if n.startswith(prefix + "-") and os.path.exists(os.path.join(R, "runs", n, "summary.json")))
    runs = {n: json.load(open(os.path.join(R, "runs", n, "summary.json"))) for n in names}
    ref = sys.argv[2] if len(sys.argv) > 2 else next((n for n in names if n.rsplit("-", 1)[-1][0] in "BMF"), names[0])
    ref_pics, ref_texts = pictures(ref), texts(ref)
    print("reference for output: %s (%d pictures%s)" % (ref, len(ref_pics), ", texts" if ref_texts else ", no texts"))
    groups = {}
    for n in names:
        groups.setdefault(n.rsplit("-", 1)[-1], []).append(n)
    for cell, members in groups.items():
        done = [n for n in members if (runs[n].get("ended") or {}).get("outcome") == "Done"]
        bad = [n for n in members if n not in done]
        if not done:
            print("%-3s %-34s no finished run (%s)" % (cell, BUILD.get(cell[0], "?"), ", ".join(bad)))
            continue
        secs = [runs[n]["log"]["pipeline_seconds"] for n in done]
        peaks = [runs[n]["final"]["lifetime_peak_footprint_mib"] for n in done]
        means = [runs[n]["memory_mib"]["footprint_mean"] for n in done]
        cpu = [runs[n]["final"]["cpu_seconds"] for n in done]
        same_p = same_t = 0
        for n in done:
            p = pictures(n)
            same_p += int(p == ref_pics)
            same_t += int(texts(n) == ref_texts)
        stages = {}
        for n in done:
            for stage, v in (runs[n]["log"].get("stages") or {}).items():
                stages.setdefault(stage, []).append(v.get("busy", 0))
        print("%-3s %-34s runs %d  time %7.2f s (%s)  peak %5d  average %5d (%s)  cpu %6.1f s | pictures same in %d of %d, texts same in %d of %d%s" % (
            cell, BUILD.get(cell[0], "?"), len(done), statistics.mean(secs), ", ".join("%.2f" % s for s in secs),
            max(peaks), round(statistics.mean(means)), ", ".join("%d" % round(m) for m in means),
            statistics.mean(cpu), same_p, len(done), same_t, len(done),
            ("  | not finished: " + ", ".join(bad)) if bad else ""))
        print("    busy seconds in calls: " + ", ".join("%s %.1f" % (k, statistics.mean(v)) for k, v in stages.items()))


main()
