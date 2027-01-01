#!/usr/bin/env python3
"""Per-run facts for the tight case (Gemma 4 26B with FLUX.3 Klein): total time, the translator's load call,
FLUX's redraw windows and the budget it found, text-encoder unloads, memory warnings (each log line is printed
twice, so counts are of distinct stamped lines), when each page's translation finished, pressure and swap.
Usage: python3 scripts/tight.py <prefix> [<prefix> ...]   (writes nothing; prints one line per run)"""
import csv, json, os, re, sys
R = "$KOHARU_TESTS/runs/"
ANSI = re.compile(r'\x1b\[[0-9;]*m')


def events(run):
    """Every log event once. The program prints each event twice, a few microseconds apart, and the first copy
    can follow a progress bar on the same line, so events are found anywhere in a line and a copy is dropped
    when the same text was stamped less than 1 ms earlier."""
    last = {}
    stamp = re.compile(r'(\d+\.\d{9})s\s+(?:(TRACE|DEBUG|INFO|WARN|ERROR)\s)?')
    for line in open(R + run + "/run.log", errors="replace"):
        line = ANSI.sub("", line.rstrip("\n"))
        own = re.match(r'\s*(\d+\.\d)s\s+(page \d+ \w+ finished.*)', line)   # printed by the test program itself, once
        if own:
            yield float(own.group(1)), "", own.group(2)
            continue
        ms = list(stamp.finditer(line))
        for i, m in enumerate(ms):
            t = float(m.group(1)); level = m.group(2) or ""
            rest = line[m.end():(ms[i + 1].start() if i + 1 < len(ms) else len(line))].strip()
            key = level + " " + rest
            if key in last and 0 <= t - last[key] < 0.001:
                del last[key]
                continue
            last[key] = t
            yield t, level, rest


def facts(run):
    out = {"run": run, "dgl": [], "tf": [], "budget": [], "warn": 0, "unload": 0, "errors": []}
    for t, level, rest in events(run):
        if "++ pipeline run;" in rest: out["start"] = t
        elif "using device MTL0" in rest and "load_from_file" in rest: out["ldev"] = t
        elif "offloaded" in rest and "layers to GPU" in rest: out["lend"] = t; out["layers"] = re.search(r'offloaded (\d+/\d+)', rest).group(1)
        elif re.search(r'\bn_ctx\s+=\s*\d+', rest) and "n_ctx_seq" not in rest: out["ctx"] = int(re.search(r'n_ctx\s+=\s*(\d+)', rest).group(1))
        elif "DGL execution completed in" in rest: out["dgl"].append((t, float(re.search(r'completed in ([0-9.]+) s', rest).group(1))))
        elif re.search(r'page \d+ translate finished', rest): out["tf"].append(t)
        elif "available weight/compute budget" in rest: out["budget"].append(float(re.search(r'budget ([0-9.]+) MiB', rest).group(1)))
        elif "memory precheck" in rest or "weight residency memory" in rest: out["warn"] += 1
        elif "unloaded idle text_encoder" in rest: out["unload"] += 1
        elif "pipeline run{" in rest and "close" in rest and "pipeline stage" not in rest: out["end"] = t
        if level == "ERROR" or "failed:" in rest:
            out["errors"].append("%.1f %s" % (t, rest[:160]))
    rows = list(csv.DictReader(open(R + run + "/mem.csv")))
    lv = [int(float(r["pressure"])) for r in rows]
    out["warn_s"] = sum(1 for x in lv if x >= 2) * 0.5
    out["crit_s"] = sum(1 for x in lv if x >= 4) * 0.5
    sw = [int(float(r["swap_mib"])) for r in rows]
    out["swap"] = (sw[0], sw[-1], max(sw))
    s = json.load(open(R + run + "/summary.json"))
    out["peak"] = s["memory_mib"]["footprint_max"]; out["mean"] = s["memory_mib"]["footprint_mean"]
    out["exit"] = s.get("final", {}).get("exit_code", s.get("exit_code"))
    return out


def main():
    names = sorted(d for d in os.listdir(R) if any(d.startswith(p + "-") for p in sys.argv[1:]) and os.path.exists(R + d + "/summary.json"))
    names.sort(key=lambda d: (d.split("-")[0], int(d.split("-")[1])))
    print("run          total   load  noload | redraw sum  w1-5   w6-8 | lowest budget | warnings | TE unloads | page finish times        | tail  | s>=warn s=crit | swap start/end/max | peak  mean | ctx")
    for run in names:
        f = facts(run)
        if "end" not in f or "start" not in f:
            print("%-11s no pipeline end" % run); continue
        tot = f["end"] - f["start"]; ld = f.get("lend", 0) - f.get("ldev", 0); d = [x[1] for x in f["dgl"]]
        if f["errors"] or len(d) < 8:
            print("%-11s %6.1f  %4.1f  FAILED after %d redraws | budgets %s | pressure %s/%s | swap %s | %s" % (run, tot, ld, len(d), " ".join("%.0f" % b for b in f["budget"]), f["warn_s"], f["crit_s"], f["swap"], "; ".join(f["errors"][:2])))
            continue
        if "--json" in sys.argv:
            pass
        print("%-11s %6.1f  %4.1f  %6.1f | %6.1f  %6.1f %6.1f | %6.0f | %5d | %d | %s | %5.1f | %5.1f %4.1f | %5d %5d %5d | %5d %5d | %s %s" % (
            run, tot, ld, tot - ld, sum(d), sum(d[:5]), sum(d[5:]), min(f["budget"]) if f["budget"] else -1, f["warn"], f["unload"],
            " ".join("%6.1f" % x for x in f["tf"]), f["end"] - f["dgl"][-1][0], f["warn_s"], f["crit_s"], f["swap"][0], f["swap"][1], f["swap"][2], f["peak"], f["mean"], f.get("ctx"), f.get("layers")))


if __name__ == "__main__":
    main()
