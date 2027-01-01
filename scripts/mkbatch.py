#!/usr/bin/env python3
"""Writes a batch list for runner.py.

mkbatch.py <prefix> <pages folder> <cells> [--mem] [--gap N] [--first N] [--env K=V ...] [-- example args...]

<cells> is a comma list in run order. A cell is B or A (the before or after test build), Q (the local variant), or M, I, O (the real commits:
upstream head, the idle memory change, the translator change), optionally followed
by 0 or 1 (KOHARU_OUTPUTS, default 0): B0,A0,A1,B1. Runs are named <prefix>-<order>-<cell>.
--mem uses the measurement-only builds and switches their libtorch memory lines on.
--first N numbers the runs from N.
"""
import json, sys

R = "$KOHARU_TESTS"


def main():
    argv = sys.argv[1:]
    extra = []
    if "--" in argv:
        at = argv.index("--")
        argv, extra = argv[:at], argv[at + 1:]
    prefix, pages, cells = argv[0], argv[1], argv[2].split(",")
    mem = "--mem" in argv
    gap = int(argv[argv.index("--gap") + 1]) if "--gap" in argv else 30
    first = int(argv[argv.index("--first") + 1]) if "--first" in argv else 1
    env_extra = {}
    for i, a in enumerate(argv):
        if a == "--env":
            k, v = argv[i + 1].split("=", 1)
            env_extra[k] = v
    if not pages.startswith("/"):
        pages = R + "/" + pages
    runs = []
    for order, cell in enumerate(cells, first):
        # T = today's code that empties libtorch's cache only when the device has less than 4,096 MiB free
        # (the test builds' KOHARU_TORCH_TRIM switch, which works on a Mac only in the local -mem build).
        # F, G, S, W = the fork's full-run test branches (upstream head plus the seed switch): today's code, both
        # changes as built, and the variants "beside" and "idle" of the idle memory change. They have no
        # KOHARU_FORCED or KOHARU_OUTPUTS switch: the translator change is compiled into G, S and W.
        build = {"B": "before", "A": "after", "Q": "after-q", "M": "main", "I": "idle", "O": "outputs", "T": "before-mem",
                 "F": "full-main", "G": "full-both", "S": "full-beside", "W": "full-idle", "U": "full-before-use", "V": "full-before-other"}[cell[0]]
        env = {"KOHARU_SEED": "1", "KOHARU_FORCED": "0", "KOHARU_OUTPUTS": cell[1] if len(cell) > 1 else "0"}
        if cell[0] in "FGSWUV":
            env = {"KOHARU_SEED": "1"}
        if cell[0] == "T":
            env["KOHARU_TORCH_TRIM"] = "4096"
        if mem:
            env["KOHARU_TORCH_MEMORY"] = "1"
        env.update(env_extra)
        runs.append({"name": "%s-%d-%s" % (prefix, order, cell),
                     "program": "run-%s%s" % (build, "-mem" if mem and cell[0] != "T" else ""),
                     "args": extra + [pages], "env": env})
    path = "%s/batches/%s.json" % (R, prefix)
    json.dump({"gap": gap, "stop_on_failure": "--keep-going" not in argv, "runs": runs}, open(path, "w"), indent=1)
    print(path, [r["name"] for r in runs])


if __name__ == "__main__":
    main()
