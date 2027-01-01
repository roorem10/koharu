#!/usr/bin/env python3
"""Starts one of the test programs and samples its memory twice a second.

runner.py <run name> <program in bin/> [program arguments...]
runner.py --batch <spec.json>        a list of runs, one after another

The program's switches (KOHARU_*, RUST_LOG, ...) come from the caller's environment, or from
"env" in a batch entry. HOME is pointed at the test home for the program only, so it uses the
cloned model store and never the installed app's.

Per run it writes runs/<name>/: run.log, mem.csv, meta.json, done.txt.
"""
import ctypes, ctypes.util, json, os, shutil, struct, subprocess, sys, time

R = "$KOHARU_TESTS"
HOME = R + "/home"
libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
libc.ledger.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
libc.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
MIB = 1 << 20


class Timebase(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


_tb = Timebase()
libc.mach_timebase_info(ctypes.byref(_tb))
TICK = _tb.numer / _tb.denom / 1e9  # seconds per Mach tick


def sysctl(name):
    buf = ctypes.create_string_buffer(64)
    size = ctypes.c_size_t(64)
    if libc.sysctlbyname(name.encode(), buf, ctypes.byref(size), None, 0) != 0:
        return None
    if size.value == 4:
        return struct.unpack_from("I", buf)[0]
    if size.value == 8:
        return struct.unpack_from("Q", buf)[0]
    return buf.raw[: size.value]


def swap_used():
    raw = sysctl("vm.swapusage")
    return struct.unpack_from("QQQ", raw)[2] if isinstance(raw, bytes) and len(raw) >= 24 else 0


_thermal_token = ctypes.c_int(0)
libc.notify_register_check(b"com.apple.system.thermalpressurelevel", ctypes.byref(_thermal_token))


def thermal():
    state = ctypes.c_uint64(0)
    libc.notify_get_state(_thermal_token, ctypes.byref(state))
    return state.value


def ledger_names():
    count = ctypes.c_int64(256)
    buf = ctypes.create_string_buffer(96 * 256)
    if libc.ledger(2, buf, ctypes.byref(count), None) != 0:
        return []
    return [buf.raw[i * 96 : i * 96 + 32].split(b"\0")[0].decode() for i in range(count.value & 0xFFFFFFFF)]


LEDGER = ledger_names()
WANTED = ["graphics_footprint", "internal", "internal_compressed", "iokit_mapped", "purgeable_nonvolatile",
          "graphics_footprint_compressed", "graphics_nofootprint"]
LEDGER_AT = {name: LEDGER.index(name) for name in WANTED if name in LEDGER}


def ledger(pid):
    n = max(len(LEDGER), 1)
    count = ctypes.c_int64(n)
    buf = ctypes.create_string_buffer(48 * n)
    if libc.ledger(1, ctypes.c_void_p(pid), buf, ctypes.byref(count)) != 0:
        return {}
    got = count.value & 0xFFFFFFFF
    return {name: struct.unpack_from("q", buf, at * 48)[0] for name, at in LEDGER_AT.items() if at < got}


def rusage(pid):
    buf = ctypes.create_string_buffer(512)
    if libc.proc_pid_rusage(pid, 6, buf) != 0:
        return None
    q = lambda at: struct.unpack_from("Q", buf, at)[0]
    return {
        "user": q(16), "system": q(24), "pageins": q(48), "resident": q(64), "footprint": q(72),
        "lifetime_peak": q(240), "instructions": q(248), "cycles": q(256), "interval_peak": q(280),
        "runnable": q(288), "puser": q(304), "psystem": q(312),
    }


def exited(pid):
    """True once the program has ended, without reaping it, so its last figures can still be read."""
    info = ctypes.create_string_buffer(128)
    r = libc.waitid(1, pid, info, 0x4 | 0x20 | 0x1)  # P_PID; WEXITED | WNOWAIT | WNOHANG
    return r == 0 and struct.unpack_from("i", info, 12)[0] == pid


def text(command):
    try:
        return subprocess.run(command, shell=True, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception as error:
        return "failed: %s" % error


def machine():
    """The state that decides whether a timing can be trusted. Starts small processes: only between runs."""
    return {
        "time": time.strftime("%Y-%m-%d %H:%M:%S %z"),
        "power": text("pmset -g batt | head -1"),
        "powermode": text("pmset -g | grep powermode"),
        "thermal_pressure_level": thermal(),
        "memory_pressure_level": sysctl("kern.memorystatus_vm_pressure_level"),
        "recommended_cores": sysctl("kern.sched_recommended_cores"),
        "load": text("sysctl -n vm.loadavg"),
        "swap_used_mib": swap_used() >> 20,
        "swapouts_total": sysctl("vm.compressor.swapper.swapouts_total"),
        "swapins_total": sysctl("vm.compressor.swapper.swapins_total"),
        "free_mib": (sysctl("vm.page_free_count") or 0) * 16384 >> 20,
        "gpu": text("ioreg -r -d 1 -w 0 -c AGXAccelerator | grep -o '\"recoveryCount\"=[0-9]*\\|\"In use system memory\"=[0-9]*\\|\"Alloc system memory\"=[0-9]*' | tr '\\n' ' '"),
        "gpu_utilization_percent": gpu_utilization(),
        "screen_saver_running": text("pgrep -f 'Ventura.appex|ScreenSaverEngine|legacyScreenSaver' | wc -l").strip() != "0",
    }


def gpu_utilization():
    """How busy the graphics chip is with everything on the machine, in percent, as the driver reports it."""
    raw = text("ioreg -r -d 1 -w 0 -c AGXAccelerator | grep -o '\"Device Utilization %\"=[0-9]*' | head -1")
    try:
        return int(raw.split("=")[1])
    except Exception:
        return None


try:
    _cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    _cg.CGMainDisplayID.restype = ctypes.c_uint32
    _cg.CGDisplayIsAsleep.argtypes = [ctypes.c_uint32]
    _cg.CGDisplayIsAsleep.restype = ctypes.c_int
except OSError:
    _cg = None


def display_asleep():
    """1 when the built-in display is off, 0 when it is on, -1 when that can't be read."""
    try:
        return int(_cg.CGDisplayIsAsleep(_cg.CGMainDisplayID())) if _cg else -1
    except Exception:
        return -1


def screen_saver():
    """1 while the screen saver or the moving lock-screen wallpaper is drawing (it takes about a quarter of the graphics chip)."""
    return 0 if text("pgrep -f 'Ventura.appex|ScreenSaverEngine|legacyScreenSaver' | wc -l").strip() == "0" else 1


KEEP = ("KOHARU", "GGML", "RUST_LOG", "PYTORCH", "HF_", "NO_COLOR", "SD_", "TORCH")
COLUMNS = ["t", "footprint_mib", "resident_mib", "interval_peak_mib", "lifetime_peak_mib", "graphics_mib",
           "internal_mib", "internal_compressed_mib", "cpu_s", "pcpu_s", "swap_mib", "swapouts", "free_mib",
           "pressure", "thermal", "pageins", "display_asleep", "saver"]


def run(name, program, args, extra_env=None):
    out = os.path.join(R, "runs", name)
    if os.path.exists(out):
        raise SystemExit("run folder exists already: " + out)
    os.makedirs(out)
    env = dict(os.environ)
    env.update(extra_env or {})
    env["HOME"] = HOME
    exe = program if os.path.isabs(program) else os.path.join(R, "bin", program)
    is_example = os.path.basename(exe).startswith("run-")
    command = [exe] + (["--out", out] if is_example else []) + list(args)
    meta = {
        "run": name, "program": os.path.basename(exe), "args": list(args),
        "env": {k: v for k, v in sorted(env.items()) if k.startswith(KEEP)},
        "before": machine(),
    }
    with open(os.path.join(out, "env.txt"), "w") as f:
        for k, v in meta["env"].items():
            f.write("%s=%s\n" % (k, v))
    log = open(os.path.join(out, "run.log"), "wb")
    start = time.monotonic()
    proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=out)
    pid = proc.pid
    meta["pid"] = pid
    last = None
    first = True
    asleep, saver = display_asleep(), screen_saver()
    seen = {"display_asleep": {asleep}, "saver": {saver}}
    with open(os.path.join(out, "mem.csv"), "w") as f:
        f.write(",".join(COLUMNS) + "\n")
        tick = 0
        while True:
            if tick and tick % 30 == 0:  # every 15 s: has the display or the screen saver changed state?
                asleep, saver = display_asleep(), screen_saver()
                seen["display_asleep"].add(asleep)
                seen["saver"].add(saver)
            ended = exited(pid)
            u = rusage(pid)
            now = time.monotonic() - start
            if u is not None and (u["footprint"] or not ended):
                l = ledger(pid) if not ended else {}
                libc.proc_reset_footprint_interval(pid)
                row = [
                    "%.2f" % now, u["footprint"] // MIB, u["resident"] // MIB, u["interval_peak"] // MIB,
                    u["lifetime_peak"] // MIB, l.get("graphics_footprint", 0) // MIB, l.get("internal", 0) // MIB,
                    l.get("internal_compressed", 0) // MIB, "%.2f" % ((u["user"] + u["system"]) * TICK),
                    "%.2f" % ((u["puser"] + u["psystem"]) * TICK), swap_used() // MIB,
                    sysctl("vm.compressor.swapper.swapouts_total") or 0,
                    (sysctl("vm.page_free_count") or 0) * 16384 // MIB,
                    sysctl("kern.memorystatus_vm_pressure_level") or 0, thermal(), u["pageins"], asleep, saver,
                ]
                f.write(",".join(str(v) for v in row) + "\n")
                f.flush()
            if u is not None:
                last = u
            if first:
                first = False
                meta["nice_priority"] = text("ps -o ni=,pri= -p %d" % pid)
            if ended:
                break
            tick += 1
            time.sleep(max(0.0, start + tick * 0.5 - time.monotonic()))
    code = proc.wait()
    seconds = time.monotonic() - start
    log.close()
    meta["exit"] = code
    meta["process_seconds"] = round(seconds, 2)
    meta["display_asleep_states"] = sorted(seen["display_asleep"])
    meta["screen_saver_states"] = sorted(seen["saver"])
    # a run is disturbed when the screen saver drew during it, or the display went on or off part way
    meta["disturbed"] = (1 in seen["saver"]) or len(seen["display_asleep"]) > 1
    if last:
        cpu = (last["user"] + last["system"]) * TICK
        meta["final"] = {
            "cpu_seconds": round(cpu, 2),
            "system_cpu_seconds": round(last["system"] * TICK, 2),
            "performance_core_share": round((last["puser"] + last["psystem"]) / max(1, last["user"] + last["system"]), 3),
            "cycles_per_cpu_second": round(last["cycles"] / cpu) if cpu else None,
            "instructions": last["instructions"],
            "runnable_seconds": round(last["runnable"] * TICK, 2),
            "lifetime_peak_footprint_mib": last["lifetime_peak"] // MIB,
            "pageins": last["pageins"],
        }
    meta["after"] = machine()
    with open(os.path.join(out, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    with open(os.path.join(out, "done.txt"), "w") as f:
        f.write("exit %d seconds %.1f\n" % (code, seconds))
    for leftover in ("pages.khr", "pages.khr-wal", "pages.khr-shm", "pages.khr-journal"):
        path = os.path.join(out, leftover)
        if os.path.exists(path):
            os.remove(path)
    return meta


def settle(gap):
    """A fixed idle gap, then wait (up to 10 minutes) for the machine to be cool and unpressed."""
    time.sleep(gap)
    waited = 0
    while (thermal() != 0 or (sysctl("kern.memorystatus_vm_pressure_level") or 1) != 1
           or (gpu_utilization() or 0) > 8) and waited < 600:
        time.sleep(10)
        waited += 10
    return waited


def prime(paths):
    """Reads files whole, so that they are in the file cache when the next run starts. Returns MiB read."""
    total = 0
    for path in paths:
        with open(path, "rb", buffering=0) as f:
            while True:
                block = f.read(64 << 20)
                if not block:
                    break
                total += len(block)
    return total >> 20


def batch(spec_path):
    spec = json.load(open(spec_path))
    progress = os.path.join(R, "results", "progress.log")
    for entry in spec["runs"]:
        primed = prime(spec.get("prime", []))
        waited = settle(spec.get("gap", 20))
        meta = run(entry["name"], entry["program"], entry.get("args", []), entry.get("env"))
        line = "%s %s exit %s in %.1f s (settled %d s%s)%s" % (
            time.strftime("%H:%M:%S"), entry["name"], meta["exit"], meta["process_seconds"], waited,
            ", read %d MiB of model files first" % primed if primed else "",
            " DISTURBED: screen saver %s, display asleep %s" % (meta["screen_saver_states"], meta["display_asleep_states"])
            if meta.get("disturbed") else "")
        analysis = subprocess.run([sys.executable, os.path.join(R, "scripts", "analyze.py"), os.path.join(R, "runs", entry["name"])],
                                  capture_output=True, text=True)
        with open(progress, "a") as f:
            f.write(line + "\n")
            if analysis.returncode != 0:
                f.write("  analyze failed: " + analysis.stderr[-400:] + "\n")
        print(line, flush=True)
        if meta["exit"] != 0 and spec.get("stop_on_failure"):
            print("stopping: a run failed", flush=True)
            break


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--batch":
        batch(sys.argv[2])
    elif len(sys.argv) >= 3:
        m = run(sys.argv[1], sys.argv[2], sys.argv[3:])
        print("exit %s seconds %.1f" % (m["exit"], m["process_seconds"]))
    else:
        raise SystemExit(__doc__)
