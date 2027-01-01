#!/usr/bin/env python3
"""What the heavy inpainters and the translator were given to work with, per run.

heavy.py <prefix> [<prefix> ...]

From each run's log: stable-diffusion.cpp's redraw windows (count, time in all, mean, slowest), the
device budget it planned with for each window (lowest, highest), how its plan placed the weights, the
free memory llama.cpp saw when the translator loaded and how many layers it put on the graphics chip,
and how the program ended.
"""
import json, os, re, statistics, sys

R = "$KOHARU_TESTS"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
STAMP = re.compile(r"^\s*([0-9]+\.[0-9]+)s\s")


def read(run):
    out = {"run": run, "dgl": [], "sample": [], "budget": [], "weights_ram": [], "placements": {}, "free": [],
           "offloaded": [], "ctx": [], "abort": None, "phases": {}, "compute": [], "ended": None, "warn": {}, "pages_done": 0}
    seen = None
    path = os.path.join(R, "runs", run, "run.log")
    for raw in open(path, errors="replace"):
        line = ANSI.sub("", raw.rstrip("\n"))
        m = STAMP.match(line)
        rest = line[m.end():] if m else line
        at = float(m.group(1)) if m else None
        # koharu prints each event line twice a few microseconds apart
        if m and "llama-cpp-2" not in rest:
            if seen and rest == seen[0] and at - seen[1] < 0.005:
                seen = None
                continue
            seen = (rest, at)
        k = re.search(r"DGL execution completed in ([0-9.]+) s", rest)
        if k:
            out["dgl"].append(float(k.group(1)))
        k = re.search(r"sample completed in ([0-9.]+) s", rest)
        if k:
            out["sample"].append(float(k.group(1)))
        k = re.search(r"available weight/compute budget ([0-9.]+) MiB", rest)
        if k:
            out["budget"].append(float(k.group(1)))
        k = re.search(r"auto-fit plan: (\d+) models, (\d+) phases, ([0-9.]+) MiB RAM for weights", rest)
        if k:
            out["weights_ram"].append(float(k.group(3)))
        k = re.search(r"\s(load_\w+): ([0-9.]+) MiB params, compute (\w+), params (\w+)", rest)
        if k:
            key = "%s compute %s params %s" % (k.group(1), k.group(3), k.group(4))
            out["placements"][key] = out["placements"].get(key, 0) + 1
        k = re.search(r"using device (\w+) .* - (\d+) MiB free", rest)
        if k:
            out["free"].append(int(k.group(2)))
        k = re.search(r"offloaded (\d+)/(\d+) layers to GPU", rest)
        if k:
            out["offloaded"].append("%s/%s" % (k.group(1), k.group(2)))
        k = re.search(r"n_ctx\s+= (\d+)", rest)
        if k:
            out["ctx"].append(int(k.group(1)))
        k = re.search(r"MTL0 compute buffer size =\s+([0-9.]+) MiB", rest)
        if k:
            out["compute"].append(float(k.group(1)))
        k = re.search(r"^\s*[0-9.]+s ended: (.*)$", line)
        if k:
            out["ended"] = k.group(1)[:230]
        if re.search(r"page \d+ translate finished", line):
            out["pages_done"] += 1
        for word in ("device memory precheck", "host memory precheck", "weight residency memory"):
            if word in rest:
                out["warn"][word] = out["warn"].get(word, 0) + 1
        if "GGML_ASSERT" in line:
            out["abort"] = "assert at exit: " + line.split("/")[-1][:90]
        if "terminating due to uncaught exception" in line:
            out["abort"] = line.strip()[:110]
    return out


def main():
    for prefix in sys.argv[1:]:
        print("\n" + prefix)
        for run in sorted(os.listdir(R + "/runs")):
            if not run.startswith(prefix) or not os.path.exists(os.path.join(R, "runs", run, "summary.json")):
                continue
            s = json.load(open(os.path.join(R, "runs", run, "summary.json")))
            o = read(run)
            d = o["dgl"]
            print("%-12s exit %3s  pipeline %7.1f s  windows %2d  redraw sum %6.1f s  mean %5.2f  slowest %5.1f | budget MiB %s..%s | weights in RAM MiB %s..%s" % (
                run, s.get("exit"), s["log"]["pipeline_seconds"] or -1, len(d), sum(d), statistics.mean(d) if d else 0, max(d) if d else 0,
                round(min(o["budget"])) if o["budget"] else "-", round(max(o["budget"])) if o["budget"] else "-",
                round(min(o["weights_ram"])) if o["weights_ram"] else "-", round(max(o["weights_ram"])) if o["weights_ram"] else "-"))
            print("             translator: free at load %s MiB, layers %s, context %s, compute buffers %s | placements %s" % (
                o["free"], sorted(set(o["offloaded"])), sorted(set(o["ctx"])), sorted(set(o["compute"])), o["placements"]))
            m = s["memory_mib"]
            print("             footprint peak %s MiB, mean %s, resident max %s, pressure max %s, swap %s -> %s, free min %s | %s" % (
                (s.get("final") or {}).get("lifetime_peak_footprint_mib"), round(m["footprint_mean"]), m["resident_max"], m["pressure_max"],
                m["swap_first"], m["swap_last"], m["free_min"], o["abort"] or ("exit signal %s" % -s.get("exit") if (s.get("exit") or 0) < 0 else "clean exit")))
            print("             ended: %s | pages with translate finished %s | sd.cpp memory warnings %s" % (o["ended"], o["pages_done"], o["warn"]))


if __name__ == "__main__":
    main()
