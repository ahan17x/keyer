#!/usr/bin/env python3
"""Per-module line, branch and toggle coverage of src/ from Verilator
coverage.dat files (docs/QA.md, Coverage).

Points are merged across files and instances by (file, line, column, type,
comment): a module's point counts as covered if any instance in any build
reached it. Only files under src/ are reported, and only points whose
hierarchy is inside the chip (`tb.user_project` in the cocotb benches,
`TOP.tt_um_ahan17x_keyer` in the fuzz harness).

Usage: cov_report.py OUT.md coverage1.dat [coverage2.dat ...] [--json OUT.json]
OUT.md gets the per-module table and every uncovered line and branch with
its source text; toggles are summarised per signal.
"""
import argparse
import collections
import json
import os
import re


def points(path):
    with open(path, encoding="latin1") as f:
        for line in f:
            if not line.startswith("C '"):
                continue
            body, cnt = line[3:].rstrip("\n").rsplit("' ", 1)
            kv = dict(p.split("\x02", 1) for p in body.split("\x01") if "\x02" in p)
            yield kv, int(cnt)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("dat", nargs="+")
    ap.add_argument("--json")
    ap.add_argument("--title", default="")
    a = ap.parse_args()
    merged = {}
    for d in a.dat:
        for kv, n in points(d):
            f = kv.get("f", "")
            if "/src/" not in f or not kv.get("h", "").startswith(("tb.user_project", "TOP.tt_um_ahan17x_keyer")):
                continue
            key = (os.path.basename(f), int(kv["l"]), int(kv.get("n", 0)), kv["t"], kv.get("o", ""))
            if key not in merged:
                merged[key] = [0, kv.get("S", kv["l"]), f]
            merged[key][0] += n
    mods = collections.defaultdict(lambda: {"line": [0, 0], "branch": [0, 0], "toggle": [0, 0]})
    unc = collections.defaultdict(list)
    tog = collections.defaultdict(lambda: collections.defaultdict(list))
    paths = {}
    for (fname, l, n, t, o), (cnt, span, full) in merged.items():
        mod = fname[:-2] if fname.endswith(".v") else fname
        paths[mod] = full
        kind = {"line": "line", "branch": "branch", "toggle": "toggle"}.get(t)
        if kind is None:
            continue
        mods[mod][kind][1] += 1
        if cnt:
            mods[mod][kind][0] += 1
        elif kind == "toggle":
            sig = re.sub(r"\[\d+\]", "[]", o.split(":")[0])
            tog[mod][sig].append(o)
        else:
            unc[mod].append((l, n, kind, o, span))
    src = {}
    for mod, p in paths.items():
        try:
            with open(p) as f:
                src[mod] = f.read().split("\n")
        except OSError:
            src[mod] = []

    def pct(x):
        return "%d/%d (%.1f%%)" % (x[0], x[1], 100.0 * x[0] / x[1]) if x[1] else "-"

    out = ["# Coverage%s" % (": " + a.title if a.title else ""), "",
           "From: " + ", ".join(os.path.basename(os.path.dirname(d)) or d for d in a.dat), "",
           "| Module | Line | Branch | Toggle (bit transitions) |", "|---|---|---|---|"]
    tot = {"line": [0, 0], "branch": [0, 0], "toggle": [0, 0]}
    for mod in sorted(mods):
        m = mods[mod]
        for k in tot:
            tot[k][0] += m[k][0]
            tot[k][1] += m[k][1]
        out.append("| %s | %s | %s | %s |" % (mod, pct(m["line"]), pct(m["branch"]), pct(m["toggle"])))
    out.append("| **all** | %s | %s | %s |" % (pct(tot["line"]), pct(tot["branch"]), pct(tot["toggle"])))
    out += ["", "## Uncovered lines and branches", ""]
    for mod in sorted(unc):
        out.append("### %s" % mod)
        out.append("")
        for l, n, kind, o, span in sorted(unc[mod]):
            text = src[mod][l - 1].strip() if 0 < l <= len(src[mod]) else ""
            out.append("- `%s.v:%d` %s %s: `%s`" % (mod, l, kind, o, text[:110]))
        out.append("")
    out += ["## Signals with an untoggled bit", ""]
    for mod in sorted(tog):
        out.append("- **%s**: " % mod + "; ".join(
            "%s (%d)" % (s, len(v)) for s, v in sorted(tog[mod].items())))
    with open(a.out, "w") as f:
        f.write("\n".join(out) + "\n")
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"modules": mods, "total": tot,
                       "uncovered": {m: [list(x) for x in v] for m, v in unc.items()}}, f, indent=1)
    print("\n".join(out[:len(mods) + 8]))


if __name__ == "__main__":
    main()
