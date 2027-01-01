#!/usr/bin/env python3
"""Compares two run folders: PNGs by SHA-256 (per kind) and texts.json line by line.

compare.py <run a> <run b>      -> one JSON line
Needs analyze.py to have written hashes.json in both (it computes them itself if missing).
"""
import hashlib, json, os, sys


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def hashes(run):
    return {n: sha(os.path.join(run, n)) for n in sorted(os.listdir(run)) if n.endswith(".png") or n == "texts.json"}


def texts(run):
    path = os.path.join(run, "texts.json")
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def compare(a, b):
    ha, hb = hashes(a), hashes(b)
    kinds = {}
    for name in sorted(set(ha) | set(hb)):
        if not name.endswith(".png"):
            continue
        kind = name.rsplit("_", 1)[-1][:-4]
        k = kinds.setdefault(kind, {"both": 0, "same": 0, "only_a": 0, "only_b": 0, "differ": []})
        if name in ha and name in hb:
            k["both"] += 1
            if ha[name] == hb[name]:
                k["same"] += 1
            else:
                k["differ"].append(name)
        elif name in ha:
            k["only_a"] += 1
        else:
            k["only_b"] += 1
    out = {"a": os.path.basename(a.rstrip("/")), "b": os.path.basename(b.rstrip("/")), "images": {}}
    total_both = total_same = 0
    for kind, k in kinds.items():
        total_both += k["both"]
        total_same += k["same"]
        out["images"][kind] = {"same": k["same"], "of": k["both"], "only_a": k["only_a"], "only_b": k["only_b"], "differ": k["differ"][:10]}
    out["images_same"] = total_same
    out["images_of"] = total_both
    ta, tb = texts(a), texts(b)
    if ta is not None and tb is not None:
        lines = same = sources_differ = blocks_differ = pages_changed = untranslated_a = untranslated_b = 0
        changed = []
        if len(ta) != len(tb):
            out["page_counts"] = [len(ta), len(tb)]
        for pa, pb in zip(ta, tb):
            if pa["page"] != pb["page"]:
                out.setdefault("page_names_differ", 0)
                out["page_names_differ"] += 1
            la, lb = pa["texts"], pb["texts"]
            if len(la) != len(lb):
                blocks_differ += 1
            page_changed = False
            for x, y in zip(la, lb):
                lines += 1
                if x["source"] != y["source"]:
                    sources_differ += 1
                untranslated_a += x["translation"] is None
                untranslated_b += y["translation"] is None
                if x["translation"] == y["translation"]:
                    same += 1
                else:
                    page_changed = True
                    changed.append(pa["page"])
            pages_changed += page_changed
        out["texts"] = {
            "lines": lines, "same": same, "sources_differ": sources_differ, "block_counts_differ": blocks_differ,
            "pages_changed": pages_changed, "untranslated_a": untranslated_a, "untranslated_b": untranslated_b,
            "file_identical": ha.get("texts.json") == hb.get("texts.json"),
            "first_changed_pages": sorted(set(changed))[:8],
        }
    return out


if __name__ == "__main__":
    print(json.dumps(compare(sys.argv[1], sys.argv[2]), ensure_ascii=False))
