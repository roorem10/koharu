# MacBook memory test backup

Scripts, settings and measurements from the Koharu memory tests of 30 December 2026 on a MacBook Pro (M2 Max, 32 GB, macOS 27.2.1). This branch shares no history with the app and is not meant to be merged.

- `scripts/`: building, running, measuring and comparing. `$KOHARU_TESTS` stands for the test folder's path. Shell scripts read it as a variable; in the Python scripts, replace it with the real path.
- `batches/`: which runs were started, in which order and with which settings. `<test folder>` is the same path.
- `runs/`: for each run, the summary, the memory samples, the machine state and a SHA-256 of every result picture. `texts-hash.json` is the SHA-256 of `texts.json`, parsed and written again with `json.dumps(data, sort_keys=True, ensure_ascii=False)`.
- `results/`: the run log with times, build logs, per-table figures and the dry-run output.
- `patches/`: three local source edits that are in no other commit. The first line of each names the commit it applies to.

Left out: the test pages, result pictures, page text, full logs, built programs and models.

The tested source is in this fork's `Test-*` branches. Each run's `meta.json` names its program, and the build scripts name the branch or commit it came from.

Every test program must start with `HOME` set to a stand-in folder, as `scripts/runner.py` does. Otherwise it can remove libraries that an installed Koharu needs.
