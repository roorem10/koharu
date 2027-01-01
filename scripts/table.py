#!/usr/bin/env python3
"""Lays runs side by side from their summary.json, and compares two groups of them.

table.py <prefix>                      every run whose folder name starts with the prefix
table.py <prefix> --groups B A         also: group means and the B -> A difference, by the letter(s) ending each name
                                       (a pattern is allowed: "B*" "A*" pools B0 and B1, "?0" "?1" pools B0 and A0)
table.py <prefix> --same               also: are all the runs' PNGs and texts identical to the first run's

Run names end in "-<order>-<group>", e.g. p3r-2-A, t1r-4-B1.
"""
import fnmatch, json, os, statistics, sys

R = "$KOHARU_TESTS"


def get(d, path):
    for key in path.split("."):
        if d is None:
            return None
        d = d.get(key) if isinstance(d, dict) else None
    return d


# (label, path in summary.json, digits)
METRICS = [
    ("pipeline s", "log.pipeline_seconds", 2),
    ("process s", "process_seconds", 2),
    ("cpu s", "final.cpu_seconds", 1),
    ("detect busy s", "log.stages.detect.busy_no_load", 2),
    ("recognize busy s", "log.stages.recognize.busy_no_load", 2),
    ("inpaint busy s", "log.stages.inpaint.busy_no_load", 2),
    ("gpu waited s", None, 2),
    ("gaps n", "log.gaps_between_queued_calls.all.n", 0),
    ("gaps sum ms", "log.gaps_between_queued_calls.all.sum", 1),
    ("gap median ms", "log.gaps_between_queued_calls.all.median", 3),
    ("gap p90 ms", "log.gaps_between_queued_calls.all.p90", 3),
    ("gap max ms", "log.gaps_between_queued_calls.all.max", 2),
    ("translate wall s", "log.stages.translate.wall", 2),
    ("prompt s", "log.reply_sums.prompt_ms", 1),
    ("reply s", "log.reply_sums.reply_ms", 1),
    ("llm s (pages)", "log.page_sums.llm_ms", 1),
    ("output tokens", "log.reply_sums.output_tokens", 0),
    ("passes", "log.reply_sums.passes", 0),
    ("asked again", "log.counts.asking_again", 0),
    ("footprint max", "memory_mib.footprint_max", 0),
    ("footprint peak", "final.lifetime_peak_footprint_mib", 0),
    ("footprint mean", "memory_mib.footprint_mean", 0),
    ("footprint mean 2nd half", "memory_mib.footprint_mean_second_half", 0),
    ("footprint min 2nd half", "memory_mib.footprint_min_second_half", 0),
    ("graphics max", "memory_mib.graphics_max", 0),
    ("graphics mean", "memory_mib.graphics_mean", 0),
    ("graphics mean 2nd half", "memory_mib.graphics_mean_second_half", 0),
    ("internal mean 2nd half", "memory_mib.internal_mean_second_half", 0),
    ("resident max", "memory_mib.resident_max", 0),
    ("resident mean", "memory_mib.resident_mean", 0),
    ("swap delta", None, 0),
    ("swapouts during", "memory_mib.swapouts_during", 0),
    ("pressure max", "memory_mib.pressure_max", 0),
    ("thermal max", "memory_mib.thermal_max", 0),
    ("thermal s at 1+", "memory_mib.thermal_seconds_1_or_more", 0),
    ("thermal s at 2+", "memory_mib.thermal_seconds_2_or_more", 0),
    ("pictures done s", None, 1),
    ("lines", "texts.lines", 0),
    ("untranslated", "texts.untranslated", 0),
    ("png", "files.png", 0),
    ("errors", "log.error_count", 0),
    ("disturbed", "disturbed", 0),
    ("exit", "exit", 0),
]


def value(s, label, path):
    if label == "gpu waited s":
        stages = get(s, "log.stages") or {}
        return round(sum(v.get("waited", 0) for v in stages.values()), 2)
    if label == "pictures done s":
        stages = get(s, "log.stages") or {}
        ends = [stages[k].get("last_end") for k in ("detect", "recognize", "inpaint") if stages.get(k, {}).get("last_end") is not None]
        return max(ends) if ends else None
    if label == "swap delta":
        m = s.get("memory_mib") or {}
        if m.get("swap_last") is None:
            return None
        return m["swap_last"] - m["swap_first"]
    if path in ("log.reply_sums.prompt_ms", "log.reply_sums.reply_ms", "log.page_sums.llm_ms"):
        v = get(s, path)
        return None if v is None else v / 1e3
    return get(s, path)


def load(prefix):
    runs = []
    base = os.path.join(R, "runs")
    for name in sorted(os.listdir(base)):
        path = os.path.join(base, name, "summary.json")
        if name.startswith(prefix) and os.path.exists(path):
            runs.append(json.load(open(path)))
    return runs


def fmt(v, digits):
    if v is None:
        return "-"
    if isinstance(v, (int, float)):
        return ("%." + str(digits) + "f") % v
    return str(v)


def main():
    args = sys.argv[1:]
    prefix = args[0]
    runs = load(prefix)
    if not runs:
        raise SystemExit("no runs with a summary start with " + prefix)
    names = [s["run"] for s in runs]
    width = max(24, max(len(m[0]) for m in METRICS) + 1)
    print(" " * width + " ".join("%12s" % n[-12:] for n in names))
    table = {}
    for label, path, digits in METRICS:
        row = [value(s, label, path) for s in runs]
        table[label] = row
        if all(v is None for v in row):
            continue
        print(label.ljust(width) + " ".join("%12s" % fmt(v, digits) for v in row))
    if "--groups" in args:
        at = args.index("--groups")
        a, b = args[at + 1], args[at + 2]
        group = lambda pattern: [i for i, n in enumerate(names) if fnmatch.fnmatchcase(n.rsplit("-", 1)[-1], pattern)]
        ia, ib = group(a), group(b)
        print("\n%s (%d runs) -> %s (%d runs): mean, range, difference of means" % (a, len(ia), b, len(ib)))
        for label, path, digits in METRICS:
            va = [table[label][i] for i in ia if isinstance(table[label][i], (int, float))]
            vb = [table[label][i] for i in ib if isinstance(table[label][i], (int, float))]
            if not va or not vb:
                continue
            ma, mb = statistics.mean(va), statistics.mean(vb)
            d = max(digits, 1)
            pct = (" (%+.1f%%)" % ((mb - ma) / ma * 100)) if ma else ""
            print("%s %s [%s..%s] -> %s [%s..%s]  %s%s" % (
                label.ljust(width), fmt(ma, d), fmt(min(va), digits), fmt(max(va), digits),
                fmt(mb, d), fmt(min(vb), digits), fmt(max(vb), digits), ("%+." + str(d) + "f") % (mb - ma), pct))
    if "--same" in args:
        first = json.load(open(os.path.join(R, "runs", names[0], "hashes.json")))
        print("\nfiles identical to %s's (%d files):" % (names[0], len(first)))
        for n in names[1:]:
            other = json.load(open(os.path.join(R, "runs", n, "hashes.json")))
            same = sum(1 for k, v in first.items() if other.get(k) == v)
            differ = sorted(k for k, v in first.items() if k in other and other[k] != v)
            missing = sorted(set(first) ^ set(other))
            print("  %s: %d of %d identical%s%s" % (n, same, len(first),
                                                    ("; differ: " + ", ".join(differ[:6])) if differ else "",
                                                    ("; not in both: %d" % len(missing)) if missing else ""))


if __name__ == "__main__":
    main()
