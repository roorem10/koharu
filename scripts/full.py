#!/usr/bin/env python3
"""One line per run for default-model runs (full or picture stages only), from each run's summary.json:
time, memory, time inside picture calls, processor seconds, gaps between queued calls, and machine state.
Usage: python3 scripts/full.py <run or prefix> [...]"""
import json, os, sys
R = "$KOHARU_TESTS/runs/"
NAMES = {"B": "today (earlier)", "A": "as built (earlier)", "F": "today's code", "G": "both as built", "S": "beside", "W": "idle", "U": "before use", "V": "before use (clean)"}


def main():
    runs = []
    for a in sys.argv[1:]:
        if os.path.exists(R + a + "/summary.json"):
            runs.append(a)
        else:
            more = [d for d in os.listdir(R) if d.startswith(a + "-") and os.path.exists(R + d + "/summary.json")]
            runs += sorted(more, key=lambda d: int(d.split("-")[1]))
    print("run          build               time s |  peak  mean median 2nd-half | in picture calls (det/rec/inp) | pictures end | cpu s (sys) | gaps n / s | transl busy | page-ins | press therm | exit outcome | start")
    for run in runs:
        s = json.load(open(R + run + "/summary.json")); L = s["log"]; M = s["memory_mib"]; st = L["stages"]
        pic = [st[k]["busy"] for k in ("detect", "recognize", "inpaint") if k in st]
        end = max(st[k]["last_end"] for k in ("detect", "recognize", "inpaint") if k in st)
        g = L["gaps_between_queued_calls"]["all"]
        cell = run.split("-")[-1]
        name = NAMES.get(cell[0], "?") + (" +translator change" if cell[1:] == "1" else "")
        print("%-12s %-18s %7.2f | %5d %5d %5d %5d | %6.1f (%5.1f/%5.1f/%5.1f) | %6.1f | %5.1f (%4.1f) | %3d / %5.2f | %5.1f | %7d | %d %d | %s %s | %s" % (
            run, name, L["pipeline_seconds"], s["final"]["lifetime_peak_footprint_mib"], round(M["footprint_mean"]), round(M["footprint_median"]),
            round(M["footprint_mean_second_half"]), sum(pic), *(pic + [0, 0, 0])[:3], end, s["final"]["cpu_seconds"], s["final"]["system_cpu_seconds"],
            g["n"], g["sum"] / 1000.0, st.get("translate", {}).get("busy", 0), s["final"]["pageins"], M["pressure_max"], M["thermal_max"],
            s["exit"], s["ended"]["outcome"], s["machine_before"]["time"][11:19]))


if __name__ == "__main__":
    main()
