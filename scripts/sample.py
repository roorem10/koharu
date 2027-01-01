# Samples one process's memory twice a second: phys_footprint (what macOS
# charges the process, Metal memory included), resident size, CPU seconds,
# and the system's swap in use. CSV to stdout's file argument.
import ctypes, ctypes.util, struct, sys, time
pid, out = int(sys.argv[1]), sys.argv[2]
libc = ctypes.CDLL(ctypes.util.find_library("c"))
buf = ctypes.create_string_buffer(512)
def usage():
    if libc.proc_pid_rusage(pid, 4, buf) != 0:
        return None
    user, system = struct.unpack_from("QQ", buf, 16)
    resident, footprint = struct.unpack_from("QQ", buf, 64)
    return user, system, resident, footprint
def swap():
    b = ctypes.create_string_buffer(32); n = ctypes.c_size_t(32)
    libc.sysctlbyname(b"vm.swapusage", b, ctypes.byref(n), None, 0)
    return struct.unpack_from("QQQ", b, 0)[2]
start = time.time()
with open(out, "w") as f:
    f.write("t,footprint_mib,resident_mib,cpu_ticks,swap_mib\n")
    while True:
        u = usage()
        if u is None:
            break
        f.write("%.1f,%d,%d,%d,%d\n" % (time.time() - start, u[3] >> 20, u[2] >> 20, u[0] + u[1], swap() >> 20))
        f.flush()
        time.sleep(0.5)
