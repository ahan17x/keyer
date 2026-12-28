#!/usr/bin/env python3
"""The fuzz farm's running total (docs/QA.md, "Fuzz farm: running total").

Reads every finished run of the qa_fuzz workflow, downloads each shard's
summary.json once (kept in test/qa/fuzz/ledger.json), and rewrites the
table between <!-- fuzz-total --> and <!-- /fuzz-total --> in docs/QA.md:
one row per candidate (src/ tree), compared cycles, divergences.
Minimised divergences (min_*.json) are copied to test/qa/fuzz/found/.

Usage: tools/qa/fuzz_tally.py [--no-download]
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
LEDGER = os.path.join(ROOT, "test", "qa", "fuzz", "ledger.json")
FOUND = os.path.join(ROOT, "test", "qa", "fuzz", "found")
QA = os.path.join(ROOT, "docs", "QA.md")


def sh(*a):
    return subprocess.check_output(a, text=True, cwd=ROOT)


def load():
    if os.path.exists(LEDGER):
        with open(LEDGER) as f:
            return json.load(f)
    return {"runs": {}, "static": []}


def download(led):
    runs = json.loads(sh("gh", "run", "list", "--workflow", "qa_fuzz.yaml", "--limit", "200",
                         "--json", "databaseId,status,conclusion,createdAt,headSha"))
    for r in runs:
        rid = str(r["databaseId"])
        if r["status"] != "completed" or rid in led["runs"]:
            continue
        entry = {"created": r["createdAt"], "conclusion": r["conclusion"], "commit": r["headSha"], "shards": []}
        with tempfile.TemporaryDirectory() as d:
            try:
                subprocess.run(["gh", "run", "download", rid, "-p", "fuzz-*", "-D", d], cwd=ROOT,
                               check=True, capture_output=True)
            except subprocess.CalledProcessError:
                pass
            for s in sorted(glob.glob(os.path.join(d, "fuzz-*", "summary.json"))):
                with open(s) as f:
                    entry["shards"].append(json.load(f))
            for m in glob.glob(os.path.join(d, "fuzz-*", "min_*.json")):
                os.makedirs(FOUND, exist_ok=True)
                shutil.copy(m, os.path.join(FOUND, "%s_%s" % (rid, os.path.basename(m))))
        led["runs"][rid] = entry
        print("run %s: %d shards, %d compared cycles" % (
            rid, len(entry["shards"]), sum(s["compared"] for s in entry["shards"])), file=sys.stderr)


def label(src_tree):
    """The candidate a src/ tree belongs to: the first branch head (s3b,
    master, qa) whose src/ is this tree, else the tree's short id."""
    for ref in ("origin/s3b", "origin/master", "origin/qa", "origin/s3a"):
        try:
            if sh("git", "rev-parse", ref + ":src").strip() == src_tree:
                return "%s %s" % (ref.split("/")[1], sh("git", "rev-parse", "--short", ref).strip())
        except subprocess.CalledProcessError:
            pass
    return "src " + src_tree[:8]


_spec_cache = {}


def spec_version(commit):
    """The SEMANTICS version the model of that commit follows (its first
    "Version x.y.z" line)."""
    if commit not in _spec_cache:
        v = "?"
        try:
            for line in sh("git", "show", commit + ":docs/SEMANTICS.md").splitlines()[:12]:
                if line.startswith("Version "):
                    v = line.split()[1].rstrip(",")
                    break
        except subprocess.CalledProcessError:
            pass
        _spec_cache[commit] = v
    return _spec_cache[commit]


def table(led):
    rows = {}
    for rid, e in sorted(led["runs"].items()):
        for s in e["shards"]:
            key = (s.get("src_tree", "?"), s.get("kind") or "rtl", s.get("gds_run"),
                   s.get("spec") or spec_version(s.get("commit") or e.get("commit")), s.get("cand_ref") or "")
            r = rows.setdefault(key, {"runs": set(), "compared": 0, "div": 0, "shards": 0, "notes": []})
            if e.get("note") and e["note"] not in r["notes"]:
                r["notes"].append(e["note"])
            r["runs"].add(rid)
            r["compared"] += s["compared"]
            r["div"] += s["divergences"]
            r["shards"] += 1
    lines = ["<!-- fuzz-total -->",
             "| Runs | Candidate (src/ tree) | Design under test | Model (SEMANTICS) | Compared cycles | Divergences |",
             "|---|---|---|---|---|---|"]
    total = 0
    for st in led.get("static", []):
        lines.append("| %s | %s | %s | %s | %.1f M | %s |" % (st["what"], st["candidate"], st.get("dut", "RTL (Verilator)"),
                                                          st.get("spec", "0.12"), st["compared"] / 1e6, st["div"]))
        total += st["compared"]
    for (tree, kind, gds, spec, cref), r in rows.items():
        ids = sorted(r["runs"])
        dut = "RTL (Verilator)" if kind == "rtl" else "gate-level netlist of gds run %s (Icarus)" % gds
        div = "%d" % r["div"] + (" (%s)" % "; ".join(r["notes"]) if r["div"] and r["notes"] else "")
        lines.append("| qa_fuzz %s (%d runs, %d shards) | %s | %s | %s | %.2f M | %s |" % (
            ", ".join(ids) if len(ids) <= 3 else "%s ... %s" % (ids[0], ids[-1]), len(ids), r["shards"],
            ("%s (src %s)" % (cref, tree[:8])) if cref else label(tree), dut, spec, r["compared"] / 1e6, div))
        total += r["compared"]
    lines.append("| **total** | | | | **%s cycles** | |" % ("{:,}".format(total)))
    fc = led.get("final_candidate")
    if fc:
        # Q-008 item 2: the final candidate's own count, apart from the total
        # above (which includes it): RTL shards on its src/ tree, and
        # gate-level shards on its own evidence netlist only.
        n, d = 0, 0
        for e in led["runs"].values():
            for s in e["shards"]:
                if s.get("src_tree") != fc["src_tree"]:
                    continue
                if (s.get("kind") or "rtl") == "gl" and str(s.get("gds_run")) != str(fc.get("gds_run")):
                    continue
                n += s["compared"]
                d += s["divergences"]
        lines.append("| **final candidate** %s (src %s; gate level: %s) | | | | **%s of %s cycles** | %d |" % (
            fc["ref"], fc["src_tree"][:8], ("its gds run %s only" % fc["gds_run"]) if fc.get("gds_run") else "none until its evidence gds", "{:,}".format(n),
            "{:,}".format(int(fc["target"])), d))
    lines.append("<!-- /fuzz-total -->")
    return "\n".join(lines), total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-download", action="store_true")
    a = ap.parse_args()
    led = load()
    if not a.no_download:
        download(led)
    with open(LEDGER, "w") as f:
        json.dump(led, f, indent=1)
    t, total = table(led)
    with open(QA) as f:
        s = f.read()
    i, j = s.index("<!-- fuzz-total -->"), s.index("<!-- /fuzz-total -->") + len("<!-- /fuzz-total -->")
    with open(QA, "w") as f:
        f.write(s[:i] + t + s[j:])
    print(t)
    print("total compared cycles: {:,}".format(total))


if __name__ == "__main__":
    main()
