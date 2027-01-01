#!/usr/bin/env python3
"""Summarises one run folder (run.log, mem.csv, meta.json, texts.json, PNGs) as summary.json.

analyze.py <run folder> [<run folder> ...]   -> writes <folder>/summary.json and hashes.json, prints one line each

Times come from the log's own stamps (seconds since the program started its log), never from the
example's printed "page N stage started/finished" lines, which are stamped one event late.
"""
import csv, hashlib, json, os, re, statistics, subprocess, sys

ROOT = "$KOHARU_TESTS"
BUN = "~/.bun/bin/bun"
SUMMARIZE = ROOT + "/src/before/perf-tests/translator/summarize.mjs"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
UNITS = {"ns": 1e-9, "µs": 1e-6, "μs": 1e-6, "us": 1e-6, "ms": 1e-3, "s": 1.0}


def seconds(text):
    m = re.fullmatch(r"([0-9.]+)(ns|µs|μs|us|ms|s)", text)
    if not m:
        raise ValueError(text)
    return float(m.group(1)) * UNITS[m.group(2)]


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def spread(values, scale=1.0, digits=3):
    values = sorted(v * scale for v in values)
    if not values:
        return None
    return {
        "n": len(values),
        "sum": round(sum(values), digits),
        "mean": round(sum(values) / len(values), digits),
        "median": round(statistics.median(values), digits),
        "p90": round(values[int(0.9 * (len(values) - 1))], digits),
        "max": round(values[-1], digits),
    }


def weighted(rows, key, lo, hi):
    """Time-weighted mean of a column between two times, by the trapezoid rule."""
    pts = [(r["t"], r[key]) for r in rows if lo <= r["t"] <= hi]
    if len(pts) < 2:
        return pts[0][1] if pts else None
    area = sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(pts, pts[1:]))
    return round(area / (pts[-1][0] - pts[0][0]), 1)


def memory(path, end):
    """Memory over the pipeline's own window (up to `end` seconds), and what follows it."""
    rows = []
    with open(path) as f:
        for raw in csv.DictReader(f):
            row = {}
            for k, v in raw.items():
                try:
                    row[k] = float(v)
                except (TypeError, ValueError):
                    row[k] = 0.0
            rows.append(row)
    rows = [r for r in rows if r.get("footprint_mib", 0) > 0]
    if not rows:
        return {}
    if end is None:
        end = rows[-1]["t"]
    inside = [r for r in rows if r["t"] <= end + 0.3]
    after = [r for r in rows if r["t"] > end + 0.3]
    if not inside:
        inside = rows
    out = {
        "samples": len(inside),
        "window_seconds": round(end, 1),
        "footprint_max": int(max(r["footprint_mib"] for r in inside)),
        "footprint_mean": weighted(inside, "footprint_mib", 0, end + 0.3),
        "footprint_median": statistics.median(r["footprint_mib"] for r in inside),
        # the second half of the window: every model is loaded and libtorch's cache has grown
        "footprint_mean_second_half": weighted(inside, "footprint_mib", end / 2, end + 0.3),
        "footprint_min_second_half": int(min(r["footprint_mib"] for r in inside if r["t"] >= end / 2)) if any(r["t"] >= end / 2 for r in inside) else None,
        "resident_max": int(max(r["resident_mib"] for r in inside)),
        "resident_mean": weighted(inside, "resident_mib", 0, end + 0.3),
    }
    if "interval_peak_mib" in inside[0]:
        out["footprint_peak_between_samples"] = int(max(r["interval_peak_mib"] for r in inside))
        out["graphics_max"] = int(max(r["graphics_mib"] for r in inside))
        out["graphics_mean"] = weighted(inside, "graphics_mib", 0, end + 0.3)
        out["graphics_mean_second_half"] = weighted(inside, "graphics_mib", end / 2, end + 0.3)
        out["graphics_min_second_half"] = int(min((r["graphics_mib"] for r in inside if r["t"] >= end / 2), default=0))
        out["internal_max"] = int(max(r["internal_mib"] for r in inside))
        out["internal_mean"] = weighted(inside, "internal_mib", 0, end + 0.3)
        out["internal_mean_second_half"] = weighted(inside, "internal_mib", end / 2, end + 0.3)
        out["compressed_max"] = int(max(r["internal_compressed_mib"] for r in inside))
        out["swapouts_during"] = int(inside[-1]["swapouts"] - inside[0]["swapouts"])
        out["pressure_max"] = int(max(r["pressure"] for r in rows))
        out["thermal_max"] = int(max(r["thermal"] for r in rows))
        # samples are half a second apart
        out["thermal_seconds_1_or_more"] = sum(1 for r in inside if r["thermal"] >= 1) / 2
        out["thermal_seconds_2_or_more"] = sum(1 for r in inside if r["thermal"] >= 2) / 2
        out["free_min"] = int(min(r["free_mib"] for r in inside))
        out["pageins"] = int(rows[-1]["pageins"])
    out["swap_first"] = int(rows[0]["swap_mib"])
    out["swap_last"] = int(rows[-1]["swap_mib"])
    out["swap_max"] = int(max(r["swap_mib"] for r in rows))
    if after:
        # what the process holds once the run has ended (the before build empties libtorch's cache then)
        out["footprint_last_inside"] = int(inside[-1]["footprint_mib"])
        out["footprint_min_after"] = int(min(r["footprint_mib"] for r in after))
        out["footprint_first_after"] = int(after[min(2, len(after) - 1)]["footprint_mib"])
        if "graphics_mib" in after[0]:
            out["graphics_last_inside"] = int(inside[-1]["graphics_mib"])
            out["graphics_first_after"] = int(after[min(2, len(after) - 1)]["graphics_mib"])
    return out


LINE = re.compile(r"^\s*([0-9.]+)s\s+(INFO|WARN|ERROR|DEBUG|TRACE)\s+(.*)$")
OPEN = re.compile(r"koharu_pipeline::stages: \+\+ inference; stage=(\w+) pages=\[([0-9, ]*)\] waited=(\S+) span=(\d+)")
CLOSE = re.compile(r"^inference\{stage=(\w+) pages=\[([0-9, ]*)\] waited=(\S+)\}: koharu_pipeline::stages: close time\.busy=(\S+) time\.idle=(\S+)")
INNER = re.compile(r":(ocr\{crops=(\d+)\}|redraw\{width=(\d+) height=(\d+)\}|load\{model=([^}]*)\}): [\w:]+: close time\.busy=(\S+) time\.idle=(\S+)")
STAGE_OPEN = re.compile(r"\+\+ pipeline stage; sentry\.op=\"pipeline\.stage\" stage=(\w+) page=([0-9a-f-]+)")
STAGE_CLOSE = re.compile(r"pipeline stage\{sentry\.op=\"pipeline\.stage\" stage=(\w+) page=([0-9a-f-]+)\}: koharu_pipeline::event: close")
RUN_OPEN = re.compile(r"koharu_pipeline::event: \+\+ pipeline run;")
RUN_CLOSE = re.compile(r"^pipeline run\{[^}]*\}: koharu_pipeline::event: close")
TORCH = re.compile(r"torch memory ([^:]+): reserved (\d+) MiB, active (\d+) MiB, device free (\d+) MiB")
EMPTY = re.compile(r"torch emptying: waited (\d+) us, released in (\d+) us, left reserved (\d+) MiB, active (\d+) MiB, device free (\d+) MiB")
REPLY = re.compile(r"koharu_perf: reply (.*)$")
PAGE = re.compile(r"koharu_perf: page (.*)$")
LLAMA = {
    "compute": re.compile(r"(\S+)\s+compute buffer size\s*=\s*([0-9.]+) MiB"),
    "outputs_max": re.compile(r"n_outputs_max\s+=\s+(\d+)"),
    "n_ctx": re.compile(r"\bn_ctx\s+=\s+(\d+)"),
    "n_ubatch": re.compile(r"\bn_ubatch\s+=\s+(\d+)"),
    "offloaded": re.compile(r"offloaded (\d+)/(\d+) layers to GPU"),
    "free": re.compile(r"using device (\S+) .* - (\d+) MiB free"),
}
SD = {
    "evicted": re.compile(r"weight residency evicted.*?([0-9.]+) MiB", re.I),
    "released": re.compile(r"weight residency released.*?([0-9.]+) MiB", re.I),
    "moved": re.compile(r"weight residency moved.*?([0-9.]+) MiB", re.I),
    "precheck": re.compile(r"device memory precheck", re.I),
    "residency_memory": re.compile(r"weight residency memory on", re.I),
    "workspace": re.compile(r"releasing workspace to fit the memory budget", re.I),
    "budget": re.compile(r"available weight/compute budget\s+([0-9.]+) MiB", re.I),
    "mmap": re.compile(r"mmap: mapped", re.I),
    "segments": re.compile(r"using (\d+) segments", re.I),
}


def log(path):
    calls, open_calls = [], {}
    inner = {"ocr": [], "redraw": [], "load": []}
    windows = []
    stage_open, stage_spans = {}, {}
    run_start = run_end = None
    torch, emptying = [], []
    replies, pages, seen = [], [], set()
    llama = {"compute": [], "outputs_max": [], "n_ctx": [], "n_ubatch": [], "offloaded": [], "free": []}
    sd = {k: [] for k in SD}
    errors, warns = [], []
    counts = {"asking_again": 0, "echo_retry": 0, "context_again": 0, "cache_not_emptied": 0, "assert": 0, "oom": 0}
    last_stamp = 0.0
    previous = ("", 0.0)
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = ANSI.sub("", raw.rstrip("\n"))
            if "GGML_ASSERT" in line:
                counts["assert"] += 1
                errors.append(line.strip()[:300])
            if re.search(r"out of memory|OutOfMemory|Insufficient Memory|kIOGPUCommandBufferCallbackErrorOutOfMemory", line, re.I):
                counts["oom"] += 1
                errors.append(line.strip()[:300])
            for key, pattern in SD.items():
                m3 = pattern.search(line)
                if m3:
                    sd[key].append(float(m3.group(1)) if pattern.groups else 1.0)
            m = LINE.match(line)
            if not m:
                if re.search(r"panicked|Abort trap|SIGABRT|fatal", line, re.I):
                    errors.append(line.strip()[:300])
                continue
            at, level, rest = float(m.group(1)), m.group(2), m.group(3)
            last_stamp = at
            # The program prints each of its own events twice, a few microseconds apart (spans and
            # llama.cpp's lines once): count the second copy of an event as the same event.
            if "++ " not in rest and " close time.busy" not in rest and "llama-cpp-2" not in rest:
                if rest == previous[0] and at - previous[1] < 0.005:
                    previous = ("", at)
                    continue
                previous = (rest, at)
            if level == "ERROR":
                errors.append(line.strip()[:300])
            elif level == "WARN" and "CONT log" not in rest:
                warns.append(line.strip()[:300])
            if "asking the page again" in rest:
                counts["asking_again"] += 1
            if "asking again without the history" in rest:
                counts["echo_retry"] += 1
            if "making the context again" in rest:
                counts["context_again"] += 1
            if "cache wasn't emptied" in rest:
                counts["cache_not_emptied"] += 1
            if RUN_OPEN.search(rest) and run_start is None:
                run_start = at
            if RUN_CLOSE.match(rest):
                run_end = at
            o = OPEN.search(rest)
            if o:
                call = {"stage": o.group(1), "pages": o.group(2), "start": at, "waited": seconds(o.group(3))}
                open_calls[(o.group(1), o.group(2), o.group(3))] = call
                calls.append(call)
                continue
            c = CLOSE.match(rest)
            if c:
                call = open_calls.pop((c.group(1), c.group(2), c.group(3)), None)
                if call is not None:
                    call["end"] = at
                    call["busy"] = seconds(c.group(4))
                continue
            so = STAGE_OPEN.search(rest)
            if so:
                stage_open[(so.group(1), so.group(2))] = at
                continue
            sc = STAGE_CLOSE.search(rest)
            if sc:
                key = (sc.group(1), sc.group(2))
                if key in stage_open:
                    stage_spans.setdefault(sc.group(1), []).append((stage_open.pop(key), at))
                continue
            i = INNER.search(rest)
            if i:
                busy = seconds(i.group(6))
                if i.group(2) is not None:
                    inner["ocr"].append(busy)
                elif i.group(3) is not None:
                    inner["redraw"].append(busy)
                    windows.append((int(i.group(3)), int(i.group(4)), busy))
                else:
                    inner["load"].append((i.group(5), busy))
                    # a call that loads a model is not comparable with one that doesn't
                    for call in calls[::-1]:
                        if "end" not in call:
                            call["loads"] = True
                            break
                continue
            t = TORCH.search(rest)
            if t:
                torch.append((at, t.group(1), int(t.group(2)), int(t.group(3)), int(t.group(4))))
                continue
            e = EMPTY.search(rest)
            if e:
                emptying.append((at,) + tuple(int(e.group(k)) for k in range(1, 6)))
                continue
            r = REPLY.search(rest)
            if r:
                if r.group(1) not in seen:
                    seen.add(r.group(1))
                    fields = dict(re.findall(r"(\w+)=(\S+)", r.group(1)))
                    fields["at"] = at
                    replies.append(fields)
                continue
            p = PAGE.search(rest)
            if p:
                if ("page", p.group(1)) not in seen:
                    seen.add(("page", p.group(1)))
                    pages.append(dict(re.findall(r"(\w+)=(\S+)", p.group(1))))
                continue
            if "llama-cpp-2" in rest:
                for key in ("compute", "free"):
                    m2 = LLAMA[key].search(rest)
                    if m2:
                        llama[key].append((m2.group(1), float(m2.group(2))))
                for key in ("outputs_max", "n_ctx", "n_ubatch"):
                    m2 = LLAMA[key].search(rest)
                    if m2:
                        llama[key].append(int(m2.group(1)))
                m2 = LLAMA["offloaded"].search(rest)
                if m2:
                    llama["offloaded"].append("%s/%s" % (m2.group(1), m2.group(2)))
    done = [c for c in calls if "end" in c]
    stages = {}
    for c in done:
        s = stages.setdefault(c["stage"], {"calls": 0, "busy": 0.0, "busy_no_load": 0.0, "calls_no_load": 0, "waited": 0.0})
        s["calls"] += 1
        s["busy"] += c["end"] - c["start"]
        s["waited"] += c["waited"]
        if not c.get("loads"):
            s["busy_no_load"] += c["end"] - c["start"]
            s["calls_no_load"] += 1
    for stage, s in stages.items():
        for k in ("busy", "busy_no_load", "waited"):
            s[k] = round(s[k], 3)
        s["median_ms_no_load"] = round(statistics.median([(c["end"] - c["start"]) * 1e3 for c in done if c["stage"] == stage and not c.get("loads")] or [0]), 2)
    for stage, spans in stage_spans.items():
        s = stages.setdefault(stage, {})
        s["pages"] = len(spans)
        s["wall"] = round(max(b for _, b in spans) - min(a for a, _ in spans), 3)
        s["first_start"] = round(min(a for a, _ in spans), 3)
        s["last_end"] = round(max(b for _, b in spans), 3)
        s["page_seconds_sum"] = round(sum(b - a for a, b in spans), 3)
    # Between one GPU-thread call closing and the next starting, when the next was already waiting,
    # the thread does only its own bookkeeping, and the emptying where there is one.
    exact, bound = {}, {}
    ordered = sorted(done, key=lambda c: c["start"])
    for a, b in zip(ordered, ordered[1:]):
        gap = b["start"] - a["end"]
        if gap < 0:
            continue
        if b["waited"] >= gap:
            exact.setdefault(a["stage"], []).append(gap)
        elif b["waited"] > 0.001:
            bound.setdefault(a["stage"], []).append(b["waited"])
    all_exact = [g for gs in exact.values() for g in gs]
    gaps = {
        "all": spread(all_exact, 1e3),
        "by_stage_before": {stage: spread(gs, 1e3) for stage, gs in exact.items()},
        "lower_bounds": {stage: spread(gs, 1e3) for stage, gs in bound.items()},
        "unit": "ms (sum in ms)",
    }
    reply_sums = {}
    for key in ("prompt_tokens", "reused", "output_tokens", "passes", "batches", "drafted", "accepted", "guessed", "kept",
                "tokenize_ms", "prompt_ms", "reply_ms", "draft_ms", "decode_ms", "process_ms", "pick_ms"):
        reply_sums[key] = round(sum(float(r.get(key, 0)) for r in replies), 1)
    page_sums = {}
    for key in ("read_ms", "fetch_ms", "llm_ms", "place_ms", "write_ms"):
        page_sums[key] = round(sum(float(p.get(key, 0)) for p in pages), 1)
    page_sums["gap_ms"] = round(sum(max(0.0, float(p.get("gap_ms", 0))) for p in pages), 1)
    out = {
        "pipeline_start": run_start,
        "pipeline_end": run_end,
        "pipeline_seconds": round(run_end - run_start, 3) if run_start is not None and run_end is not None else None,
        "last_stamp": last_stamp,
        "gpu_calls": len(done),
        "gpu_calls_unclosed": len(calls) - len(done),
        "stages": stages,
        "gaps_between_queued_calls": gaps,
        "ocr_ms": spread(inner["ocr"], 1e3),
        "redraw_ms": spread(inner["redraw"], 1e3),
        "redraw_sizes": len({(w, h) for w, h, _ in windows}),
        "redraw_megapixels": round(sum(w * h for w, h, _ in windows) / 1e6, 2),
        "loads": [(name, round(busy, 3)) for name, busy in inner["load"]],
        "replies": len(replies),
        "replies_forced": sum(1 for r in replies if r.get("forced") != "false"),
        "replies_cut_off": sum(1 for r in replies if r.get("length") == "true"),
        "reply_sums": reply_sums,
        "page_sums": page_sums,
        "counts": counts,
        "llama": {
            "compute_gpu_first": next((v for d, v in llama["compute"] if d != "CPU"), None),
            "compute_gpu_last": next((v for d, v in llama["compute"][::-1] if d != "CPU"), None),
            "compute_gpu_values": sorted({v for d, v in llama["compute"] if d != "CPU"}),
            "outputs_max": llama["outputs_max"][:8],
            "n_ctx": llama["n_ctx"][:8],
            "n_ubatch": sorted(set(llama["n_ubatch"])),
            "contexts_made": len(llama["n_ctx"]),
            "offloaded": llama["offloaded"],
            "free_at_load": llama["free"],
        },
        "errors": errors[:20],
        "error_count": len(errors),
        "warnings": sorted(set(re.sub(r"^\s*[0-9.]+s\s+", "", w) for w in warns))[:20],
        "warning_count": len(warns),
    }
    if torch:
        after_call = [t for t in torch if t[1] == "after a call"]
        out["torch"] = {
            "lines": len(torch),
            "reserved_max": max(t[2] for t in torch),
            "active_max": max(t[3] for t in torch),
            "reserved_after_call": spread([t[2] for t in after_call], 1, 0),
            "active_after_call": spread([t[3] for t in after_call], 1, 0),
            "device_free_min": min(t[4] for t in torch),
            "reserved_at_calls": {str(k): after_call[k - 1][2] for k in (1, 4, 10, 40, 100, 200, 400) if len(after_call) >= k},
            "reserved_last": after_call[-1][2] if after_call else None,
        }
    if emptying:
        out["emptying"] = {
            "n": len(emptying),
            "waited_ms": spread([e[1] for e in emptying], 1e-3),
            "released_ms": spread([e[2] for e in emptying], 1e-3),
            "left_reserved": spread([e[3] for e in emptying], 1, 0),
            "left_active": spread([e[4] for e in emptying], 1, 0),
            "device_free_min": min(e[5] for e in emptying),
        }
    if any(sd.values()):
        out["diffusion"] = {k: ({"n": len(v), "sum": round(sum(v), 1)} if k in ("evicted", "released", "moved") else
                                ({"n": len(v), "min": min(v), "max": max(v)} if k in ("budget", "segments") and v else len(v)))
                            for k, v in sd.items()}
    return out


def summarize(run):
    out = {"run": os.path.basename(run.rstrip("/"))}
    meta_path = os.path.join(run, "meta.json")
    if os.path.exists(meta_path):
        meta = json.load(open(meta_path))
        out["env"] = meta.get("env")
        out["program"] = meta.get("program")
        out["args"] = meta.get("args")
        out["exit"] = meta.get("exit")
        out["process_seconds"] = meta.get("process_seconds")
        out["final"] = meta.get("final")
        out["nice_priority"] = meta.get("nice_priority")
        out["disturbed"] = meta.get("disturbed")
        out["machine_before"] = meta.get("before")
        out["machine_after"] = meta.get("after")
    else:
        env = os.path.join(run, "env.txt")
        if os.path.exists(env):
            out["env"] = open(env).read().split()
        done = os.path.join(run, "done.txt")
        if os.path.exists(done):
            m = re.match(r"exit (-?\d+) seconds ([0-9.]+)", open(done).read())
            if m:
                out["exit"], out["process_seconds"] = int(m.group(1)), float(m.group(2))
    runlog = os.path.join(run, "run.log")
    end = None
    if os.path.exists(runlog):
        out["log"] = log(runlog)
        end = out["log"]["pipeline_end"]
        try:
            raw = subprocess.run([BUN, SUMMARIZE, "log", runlog], capture_output=True, text=True, check=True).stdout
            parsed = json.loads(raw)
            out["ended"] = parsed.get("ended")
            out["failures"] = parsed.get("failures")
            out["summarize_replies"] = parsed.get("replies")
        except Exception as error:
            out["summarize_error"] = str(error)[:300]
    mem = os.path.join(run, "mem.csv")
    if os.path.exists(mem):
        out["memory_mib"] = memory(mem, end)
    hashes = {}
    for name in sorted(os.listdir(run)):
        if name.endswith(".png") or name == "texts.json":
            hashes[name] = sha(os.path.join(run, name))
    out["files"] = {"png": sum(1 for n in hashes if n.endswith(".png")), "texts": "texts.json" in hashes}
    texts = os.path.join(run, "texts.json")
    if os.path.exists(texts):
        pages = json.load(open(texts, encoding="utf-8"))
        out["texts"] = {
            "pages": len(pages),
            "pages_with_text": sum(1 for p in pages if p["texts"]),
            "lines": sum(len(p["texts"]) for p in pages),
            "untranslated": sum(1 for p in pages for t in p["texts"] if t["translation"] is None),
        }
    with open(os.path.join(run, "hashes.json"), "w") as f:
        json.dump(hashes, f, indent=1, sort_keys=True)
    with open(os.path.join(run, "summary.json"), "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    return out


def brief(s):
    m = s.get("memory_mib", {})
    l = s.get("log", {})
    st = l.get("stages", {})
    return {
        "run": s["run"], "exit": s.get("exit"), "pipeline_s": l.get("pipeline_seconds"),
        "foot_max": m.get("footprint_max"), "foot_peak": (s.get("final") or {}).get("lifetime_peak_footprint_mib"),
        "foot_mean": m.get("footprint_mean"), "foot_mean_2nd_half": m.get("footprint_mean_second_half"),
        "gfx_mean_2nd_half": m.get("graphics_mean_second_half"), "res_max": m.get("resident_max"),
        "swap": [m.get("swap_first"), m.get("swap_last")],
        "gpu_busy": {k: v.get("busy_no_load") for k, v in st.items()},
        "gap_ms": (l.get("gaps_between_queued_calls") or {}).get("all"),
        "prompt_s": round(l.get("reply_sums", {}).get("prompt_ms", 0) / 1e3, 1),
        "reply_s": round(l.get("reply_sums", {}).get("reply_ms", 0) / 1e3, 1),
        "passes": l.get("reply_sums", {}).get("passes"), "tokens": l.get("reply_sums", {}).get("output_tokens"),
        "again": l.get("counts", {}).get("asking_again"), "lines": (s.get("texts") or {}).get("lines"),
        "png": s["files"]["png"], "errors": l.get("error_count"), "failures": len(s.get("failures") or []),
        "compute": l.get("llama", {}).get("compute_gpu_values"), "offloaded": l.get("llama", {}).get("offloaded"),
        "thermal_max": m.get("thermal_max"), "pressure_max": m.get("pressure_max"),
    }


if __name__ == "__main__":
    for run in sys.argv[1:]:
        print(json.dumps(brief(summarize(run)), ensure_ascii=False))
