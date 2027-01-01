#!/usr/bin/env python3
"""Full-run rows with the extra columns: fullrows.py <run> [<run> ...]

Per run: pipeline seconds, footprint peak and average, when the picture stages were done, the mean footprint while
they ran and after them, the graphics part of the footprint (highest and average), processor seconds, page-ins,
swap and free memory at the start, the highest thermal and memory-pressure levels, and the translator's free budget.
Reads summary.json, meta.json, mem.csv and run.log of each run. Prints no page text.
"""
import csv, json, os, re, statistics as st, sys

R = "$KOHARU_TESTS/runs"
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def one(run):
    d = os.path.join(R, run)
    s = json.load(open(os.path.join(d, "summary.json")))
    m = json.load(open(os.path.join(d, "meta.json")))
    log = s["log"]
    stages = log["stages"]
    pic_end = max(stages[k]["last_end"] for k in ("detect", "recognize", "inpaint") if k in stages)
    total = log["pipeline_seconds"]
    t0 = None
    free = None
    empties = 0
    with open(os.path.join(d, "run.log"), errors="replace") as f:
        for line in f:
            if t0 is None and "++ pipeline run;" in line:
                t0 = float(re.match(r"\s*([0-9.]+)s", ANSI.sub("", line)).group(1))
            elif free is None and "MiB free" in line and "using device" in line:
                free = int(re.search(r"(\d+) MiB free", line).group(1))
    during, after, foot, gfx, therm, press = [], [], [], [], [], []
    with open(os.path.join(d, "mem.csv")) as f:
        for r in csv.DictReader(f):
            t = float(r["t"]) - (t0 or 0.0)
            if t < 0 or t > total:
                continue
            v = float(r["footprint_mib"])
            foot.append(v)
            (during if t <= pic_end - (t0 or 0.0) else after).append(v)
            gfx.append(float(r["graphics_mib"]))
            therm.append(int(float(r["thermal"] or 0)))
            press.append(int(float(r["pressure"] or 0)))
    fin = m.get("final") or {}
    b = m.get("before") or {}
    return {
        "run": run, "program": m.get("program"), "seconds": total, "peak": fin.get("lifetime_peak_footprint_mib"),
        "mean": st.mean(foot), "pic_end": pic_end, "pic_end_from_start": pic_end - (t0 or 0.0),
        "mean_during": st.mean(during), "mean_after": st.mean(after), "gfx_max": max(gfx), "gfx_mean": st.mean(gfx),
        "cpu_s": fin.get("cpu_seconds"), "sys_s": fin.get("system_seconds"), "pageins": fin.get("pageins"),
        "start": b.get("time"), "load": b.get("load"), "swap": b.get("swap_used_mib"), "free": b.get("free_mib"),
        "thermal_max": max(therm), "thermal_s": 0.5 * sum(1 for x in therm if x > 0),
        "pressure_max": max(press), "translator_free": free, "exit": m.get("exit"), "disturbed": m.get("disturbed"),
        "display_asleep": m.get("display_asleep_states"), "env": m.get("env"),
    }


def main():
    for run in sys.argv[1:]:
        r = one(run)
        print("%-10s %-30s %8.2f s | peak %5s | mean %6.0f | pictures done %6.1f s (%.1f after start) | during %5.0f | after %5.0f"
              % (r["run"], r["program"], r["seconds"], r["peak"], r["mean"], r["pic_end"], r["pic_end_from_start"], r["mean_during"], r["mean_after"]))
        print("           graphics part max %5.0f mean %5.0f | cpu %s s (system %s) | page-ins %s | start %s load %s swap %s free %s"
              % (r["gfx_max"], r["gfx_mean"], r["cpu_s"] and round(r["cpu_s"], 1), r["sys_s"] and round(r["sys_s"], 1), r["pageins"], r["start"], r["load"], r["swap"], r["free"]))
        print("           thermal max %s (%.0f s above 0) | pressure max %s | translator saw %s MiB free | exit %s | disturbed %s | display asleep %s | env %s"
              % (r["thermal_max"], r["thermal_s"], r["pressure_max"], r["translator_free"], r["exit"], r["disturbed"], r["display_asleep"], r["env"]))


if __name__ == "__main__":
    main()
