#!/usr/bin/env python3
"""Shards and the count of the gate-level catalogue (.github/workflows/
gl_catalogue.yaml, FACTORY_LOG F-012 item 6): every judge in tools/judges/
with an rtl_case() run through the pads on the netlist
(test/test_catalogue_pads.py), one simulator process per judge (FB-003).

  python3 tools/gl_catalogue.py plan [--shards 16] [--github]
      the judges split into shards of about equal length: each judge
      weighs the cycles its run takes (the SPI load of its program and
      inbox, rtl_case()'s `cycles`, the readback), assigned longest first
      to the lightest shard. The two negative controls (`control`) go to
      the lightest shard at the end. --github writes `matrix=` to
      $GITHUB_OUTPUT for a job matrix.
  python3 tools/gl_catalogue.py summary DIR
      reads every cocotb results file under DIR and prints the count:
      judges run, passed, failed (with the names), and the controls. A
      judge with no result counts as failed. Exit 1 unless every judge and
      both controls passed. With $GITHUB_STEP_SUMMARY set, the same text
      goes there too.
  python3 tools/gl_catalogue.py sdf-ext [--batch N [--shards 6] [--github]]
      the batches of the SDF extension (docs/GL_SDF.md section 9); with
      --batch, that batch's shards at each corner (gl_sdf_ext.yaml).
  python3 tools/gl_catalogue.py sdf-ext-summary DIR --batch N
      reads DIR/gl_sdf_ext_<corner>_<shard>/ and prints one row per judge
      and the count per corner. Exit 1 unless every judge passed at every
      corner and both controls did at each.
"""

import argparse
import glob
import hashlib
import re
import importlib
import json
import math
import os
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
# KEYER_JUDGES: `judges`, the catalogue (the default), or `judges_r2`, round 2
# (docs/ROUND2.md), whose batches for `sdf-ext` are its drawn order in tens.
JUDGES = os.path.join(HERE, os.environ.get("KEYER_JUDGES") or "judges")
ROUND2 = os.path.basename(JUDGES) == "judges_r2"
ROUND2_BATCH = 10
CONTROLS = ("test_control_wrong_pad", "test_control_forced_pin")
CONTROL_CYCLES = 2 * 20_000      # the controls stop at their first mismatch, early in a short case
SHARDS = 16
MS_PER_CYCLE = 3.0               # the planning figure for the netlist (the workflow file's comment)
READBACK = 1_500                 # LEVELS and two outbox reads after the check


def judges():
    """The ids of the judges with an rtl_case(), sorted (test_catalogue.py's rule)."""
    out = []
    for path in sorted(glob.glob(os.path.join(JUDGES, "test_judge_*.py"))):
        with open(path) as f:
            if "def rtl_case" in f.read():
                out.append(os.path.basename(path)[len("test_judge_"):-3])
    return out


# The SDF subset (docs/GL_SDF.md, pre-registered before its drand round).
SDF_ROUND = 35071012
SDF_DRAW = 12
SDF_CORNERS = ("nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C")


def sdf_key(R, jid):
    return hashlib.sha256(("keyer-gl-sdf|%s|%s" % (R, jid)).encode("ascii")).hexdigest()


def sdf_draw(R, pool=None, n=SDF_DRAW):
    """The n judges of the pool with the smallest keys, in key order
    (docs/GL_SDF.md section 3)."""
    if not re.fullmatch(r"[0-9a-f]{64}", R):
        raise ValueError("R must be 64 lowercase hex characters")
    return sorted(judges() if pool is None else pool, key=lambda j: sdf_key(R, j))[:n]


# The extension beyond that subset (docs/GL_SDF.md section 9; D-111): the
# judges not drawn, in the same key order, then the drawn twelve again.
SDF_DOC = os.path.join(os.path.dirname(HERE), "docs", "GL_SDF.md")
SDF_EXT_BATCH = 20
SDF_EXT_SHARDS = 6
SDF_EXT_CORNERS = ("fast", "typ", "slow")       # test/sdf_delays.py's netlists


def sdf_round_randomness():
    """R as docs/GL_SDF.md section 8 records it."""
    with open(SDF_DOC) as f:
        return re.search(r"\*\*R = `([0-9a-f]{64})`\*\*", f.read()).group(1)


def sdf_ext_batches(R, pool=None):
    pool = judges() if pool is None else pool
    order = sdf_draw(R, pool, len(pool))
    drawn, rest = order[:SDF_DRAW], order[SDF_DRAW:]
    return [rest[i:i + SDF_EXT_BATCH] for i in range(0, len(rest), SDF_EXT_BATCH)] + [drawn]


def round2_batches(pool=None):
    """Round 2's judges in the drawn order (docs/ROUND2.md), in tens of that
    order: batch 1 is orders 1 to 10, and so on. An order with no judge that
    has an rtl_case() (a protocol the chip cannot do) is left out of its ten."""
    import round2
    pool = set(judges() if pool is None else pool)
    ids = [e["pyid"] for e in round2.drawn()]
    missing = pool - set(ids)
    if missing:
        raise ValueError("judges not in the draw: %s" % ", ".join(sorted(missing)))
    return [[j for j in ids[i:i + ROUND2_BATCH] if j in pool] for i in range(0, len(ids), ROUND2_BATCH)]


def sdf_ext_matrix(bins):
    return {"include": [dict(e, corner=c) for c in SDF_EXT_CORNERS for e in matrix(bins)["include"]]}


def sdf_ext_summary(directory, ids):
    """(text, ok): a judge without a result at a corner is "not run"."""
    res = {c: {} for c in SDF_EXT_CORNERS}
    for c in SDF_EXT_CORNERS:
        for d in sorted(glob.glob(os.path.join(directory, "gl_sdf_ext_%s_*" % c))):
            res[c].update(results(d))
    state = lambda c, name: {"passed": "passed", None: "not run"}.get(res[c].get(name), "FAILED")
    lines = ["| Judge | fast | typical | slow |", "|---|---|---|---|"]
    lines += ["| %s | %s |" % (j, " | ".join(state(c, "test_pads_" + j) for c in SDF_EXT_CORNERS)) for j in ids]
    got = [state(c, "test_pads_" + j) for c in SDF_EXT_CORNERS for j in ids]
    ctl = [state(c, k) for c in SDF_EXT_CORNERS for k in CONTROLS]
    lines += ["", "extension, %d judges at %d corners: %d cases, %d passed, %d failed, %d not run"
              % (len(ids), len(SDF_EXT_CORNERS), len(got), got.count("passed"), got.count("FAILED"),
                 got.count("not run")),
              "negative controls on the model's side (each must report a pads mismatch): %d of %d passed"
              % (ctl.count("passed"), len(ctl))]
    return "\n".join(lines), set(got + ctl) == {"passed"}


def spi_cycles(nbytes):
    """keyer_tb.SpiMaster.xfer at half = 4: the command and nbytes data bytes."""
    return 16 + 64 * (1 + nbytes)


def weight(jid):
    """Cycles of one judge's run through the pads (test_catalogue_pads.py):
    the host traffic, rounded up to the 500-cycle steps the harness runs it
    in, then rtl_case()'s cycles and the readback."""
    for p in (HERE, JUDGES):
        if p not in sys.path:
            sys.path.insert(0, p)
    import proto_judge as pj
    mod = importlib.import_module("test_judge_" + jid)
    case = mod.rtl_case(getattr(mod, "RTL_CLK_HZ", pj.CLOCKS[0]))
    words, _, _ = pj.assemble(pj.fw_path(case["fw"]), case["clk_hz"], case.get("symbols"),
                              case.get("max_words", 256))
    used = max(i for i, w in enumerate(words) if w) + 1
    host = spi_cycles(2) + spi_cycles(2 * used) + len(case["inbox"]) * spi_cycles(1) + spi_cycles(1)
    return int(math.ceil(host / 500.0)) * 500 + int(case["cycles"]) + READBACK


def plan(weights, shards):
    """[(total cycles, [ids])] per shard: longest first onto the lightest
    shard (ties to the lower index), then the controls; ids keep that
    order within a shard. Deterministic for a given set of weights."""
    bins = [[0, []] for _ in range(max(1, min(shards, len(weights))))]
    for jid in sorted(weights, key=lambda j: (-weights[j], j)):
        b = min(range(len(bins)), key=lambda i: (bins[i][0], i))
        bins[b][0] += weights[jid]
        bins[b][1].append(jid)
    b = min(range(len(bins)), key=lambda i: (bins[i][0], i))
    bins[b][0] += CONTROL_CYCLES
    bins[b][1].append("control")
    return [(c, ids) for c, ids in bins]


def matrix(bins):
    return {"include": [{"shard": "%02d" % i, "judges": ",".join(ids), "cycles": c}
                        for i, (c, ids) in enumerate(bins)]}


def results(directory):
    """{test name: "passed" | "failed" | "skipped"} from every results*.xml
    under directory (a test that appears twice keeps its worst result)."""
    rank = {"passed": 0, "skipped": 1, "failed": 2}
    out = {}
    for path in sorted(glob.glob(os.path.join(directory, "**", "*.xml"), recursive=True)):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        for tc in root.iter("testcase"):
            name = tc.get("name", "")
            if tc.find("failure") is not None or tc.find("error") is not None:
                st = "failed"
            elif tc.find("skipped") is not None:
                st = "skipped"
            else:
                st = "passed"
            if rank[st] >= rank.get(out.get(name), -1):
                out[name] = st
    return out


def summary(res, expected):
    """(text, ok) of the count for the judges `expected`."""
    passed = [j for j in expected if res.get("test_pads_" + j) == "passed"]
    failed = [j for j in expected if res.get("test_pads_" + j) in ("failed", "skipped")]
    missing = [j for j in expected if "test_pads_" + j not in res]
    ctl_ok = [c for c in CONTROLS if res.get(c) == "passed"]
    lines = [
        "Gate-level catalogue: %d judges with an rtl_case(); run %d, passed %d, failed %d"
        % (len(expected), len(passed) + len(failed), len(passed), len(failed) + len(missing)),
    ]
    if failed:
        lines.append("failed: " + ", ".join(failed))
    if missing:
        lines.append("no result (counted as failed): " + ", ".join(missing))
    lines.append("negative controls (each must report a pads mismatch): %d of %d passed%s"
                 % (len(ctl_ok), len(CONTROLS),
                    "" if len(ctl_ok) == len(CONTROLS)
                    else "; not passed: " + ", ".join(c for c in CONTROLS if c not in ctl_ok)))
    ok = not failed and not missing and len(ctl_ok) == len(CONTROLS)
    return "\n".join(lines), ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--shards", type=int, default=SHARDS)
    p.add_argument("--github", action="store_true")
    s = sub.add_parser("summary")
    s.add_argument("dir")
    e = sub.add_parser("sdf-ext")
    e.add_argument("--batch", type=int)
    e.add_argument("--shards", type=int, default=SDF_EXT_SHARDS)
    e.add_argument("--github", action="store_true")
    q = sub.add_parser("sdf-ext-summary")
    q.add_argument("dir")
    q.add_argument("--batch", type=int, required=True)
    a = ap.parse_args(argv)
    if a.cmd in ("sdf-ext", "sdf-ext-summary"):
        batches = round2_batches() if ROUND2 else sdf_ext_batches(sdf_round_randomness())
        if a.batch is not None and not 1 <= a.batch <= len(batches):
            ap.error("--batch is 1 to %d" % len(batches))
    if a.cmd == "sdf-ext":
        if a.batch is None:
            for i, ids in enumerate(batches, 1):
                print("batch %d (%d): %s" % (i, len(ids), " ".join(ids)))
            return 0
        bins = plan({j: weight(j) for j in batches[a.batch - 1]}, a.shards)
        for i, (c, ids) in enumerate(bins):
            print("batch %d shard %02d, each corner: %d cycles: %s" % (a.batch, i, c, " ".join(ids)))
        if a.github:
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write("matrix=%s\n" % json.dumps(sdf_ext_matrix(bins), separators=(",", ":")))
        return 0
    if a.cmd == "sdf-ext-summary":
        text, ok = sdf_ext_summary(a.dir, batches[a.batch - 1])
        print(text)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
                f.write(text + "\n")
        return 0 if ok else 1
    if a.cmd == "plan":
        weights = {j: weight(j) for j in judges()}
        bins = plan(weights, a.shards)
        for i, (c, ids) in enumerate(bins):
            print("shard %02d: %9d cycles (about %3.0f min at %.1f ms a cycle): %s"
                  % (i, c, c * MS_PER_CYCLE / 60000.0, MS_PER_CYCLE, " ".join(ids)))
        print("%d judges, %d cycles in all" % (len(weights), sum(weights.values())))
        if a.github:
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write("matrix=%s\n" % json.dumps(matrix(bins), separators=(",", ":")))
        return 0
    text, ok = summary(results(a.dir), judges())
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write("```\n%s\n```\n" % text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
