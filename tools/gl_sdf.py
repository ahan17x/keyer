#!/usr/bin/env python3
"""The SDF harness of docs/GL_SDF.md section 4 (docs/GL_SDF_HARNESS.md,
.github/workflows/gl_sdf.yaml): the drawn judges at three SDF corners.

  python3 tools/gl_sdf.py filter SRC DST
      copies one corner's SDF file without the entries Icarus 13 cannot
      take: every CELL whose CELLTYPE is not a sg13cmos5l_ cell (the three
      SRAM instances) and every INTERCONNECT with an escaped name (a
      backslash: the SRAM instances' pins). Icarus aborts on the first
      such INTERCONNECT (docs/GL_SDF_HARNESS.md). Prints what it dropped
      and exits 1 unless it dropped exactly the SRAM entries.
  python3 tools/gl_sdf.py sram-model SDF CORE DST
      the SRAM-delay build's model (test/Makefile SDF_SRAM=1): a copy of
      the vendored SRAM core model CORE whose A_DOUT follows the read
      register by the SRAM's clock-to-output delay at SDF's corner. The
      delay is the largest A_CLK to A_DOUT IOPATH of each macro in SDF's
      SRAM CELL entries, which the run's static timing analysis computed
      from the macro's .lib at that corner; one value per macro size
      (P_ADDR_WIDTH 9: the 512x16, 8: the 256x16). Only for that check:
      the drawn cases run without it (docs/GL_SDF.md section 8).
  python3 tools/gl_sdf.py draw [--round FILE] [--R HEX] [--github]
      the drawn judges, tools/gl_catalogue.py sdf_draw(R). R is read from
      section 8 of FILE (docs/GL_SDF.md): the round SDF_ROUND, its
      signature and `R = ...`, with SHA-256 of the signature equal to R;
      otherwise the draw refuses. --R gives R instead and must equal
      FILE's when FILE has one.
      --github writes `matrix=` (judge x corner) and `judges=` to
      $GITHUB_OUTPUT.
  python3 tools/gl_sdf.py delays FILE...
      the delays-present check over the three corners' reports
      (test/test_gl_sdf.py test_sdf_delays): every measured pad delay > 0,
      and the named pad's delay fast < typical < slow.
  python3 tools/gl_sdf.py control FILE
      the negative control's report (test_sdf_control_short_clock): the
      slow corner at CONTROL_CLK_PS (7.5 ns), and the comparison failed.
  python3 tools/gl_sdf.py sram-check FILE
      the SRAM-delay check's report (test_sdf_sweep in the SDF_SRAM=1
      build at the slow corner): with the SRAM's clock-to-output delay
      added, the case passes at 16.667 ns and the comparison fails at
      the registered control's 10 ns.
  python3 tools/gl_sdf.py summary DIR --judges a,b,...
      the status of each judge at each corner from DIR: passed or failed
      from results_<judge>__<corner>.xml, "not run" where the case job
      left timeout_<judge>__<corner> (stopped at the time limit), "no
      result" otherwise. Exit 1 unless every case passed.
"""

import argparse
import glob
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gl_catalogue as gc  # noqa: E402

CORNERS = gc.SDF_CORNERS                         # fast, typical, slow
ROUND_FILE = os.path.join(ROOT, "docs", "GL_SDF.md")      # section 8 holds the round's value
CLK_PS = 16667                                   # docs/GL_SDF.md section 4
# The negative control's period. GL_SDF.md section 4 registered 10 ns; the
# case passed there, because the simulation leaves out the SRAM's
# clock-to-output delay (FB-036). F-020 replaced it with a period measured
# to fail: the slow corner's sweep of 2026-12-23 passed at 9.5, 9.0, 8.5
# and 8.0 ns and failed at 7.5 and 7.0 ns (GL_SDF.md section 8).
CONTROL_CLK_PS = 7500
# The SRAM-delay check (F-020): the case at these periods in the SDF_SRAM=1
# build, slow corner; it must pass at the first and fail at the second.
SRAM_CHECK_PS = (16667, 10000)
CONTROL_CORNER = "nom_slow_1p08V_125C"
# The SDC of gds run 51012864700 (final/sdc/tt_um_ahan17x_keyer.sdc):
# set_input_delay 3.3334 on every input. tb.v applies the inputs this long
# after the rising edge in the SDF build.
INPUT_DELAY_PS = 3334
# The SRAM entries the filter drops from each corner's file (observed on
# gds run 51012864700's three files; docs/GL_SDF_HARNESS.md).
SRAM_CELLS = 3
SRAM_INTERCONNECTS = 337
NAMED_PAD = "uo_out[0]"                          # MISO: the delays check's named pad


def sdf_name(corner):
    return "tt_um_ahan17x_keyer__%s.sdf" % corner


def filter_sdf(src, dst):
    """Copy src to dst without the CELLs whose CELLTYPE is not sg13cmos5l_*
    (the design's own top cell is kept) and the INTERCONNECTs with an
    escaped name. Returns {"cells": [(celltype, instance)], "interconnects": n}."""
    dropped_cells, dropped_ic = [], 0
    with open(src) as f:
        lines = f.readlines()
    out, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]
        if line.strip() == "(CELL":
            # a CELL block: to the line where the parentheses close
            depth, j = 0, i
            while True:
                depth += lines[j].count("(") - lines[j].count(")")
                j += 1
                if depth == 0:
                    break
            block = lines[i:j]
            m = re.search(r'\(CELLTYPE "([^"]*)"\)', "".join(block[:3]))
            ctype = m.group(1) if m else ""
            if ctype.startswith("sg13cmos5l_") or ctype == "tt_um_ahan17x_keyer":
                for b in block:
                    if b.lstrip().startswith("(INTERCONNECT") and "\\" in b:
                        dropped_ic += 1
                    else:
                        out.append(b)
            else:
                inst = re.search(r"\(INSTANCE ([^)]*)\)", "".join(block[:4]))
                dropped_cells.append((ctype, inst.group(1) if inst else ""))
            i = j
            continue
        out.append(line)
        i += 1
    # written beside dst and renamed: a simulator still reading the old
    # file keeps it whole (two runs of one corner share the build directory)
    with open(dst + ".tmp", "w") as f:
        f.writelines(out)
    os.replace(dst + ".tmp", dst)
    return {"cells": dropped_cells, "interconnects": dropped_ic}


# The one line of the vendored SRAM core model that drives the output
# (macro/*/RM_IHPSG13_1P_core_behavioral_bm_bist.v): the read register,
# with no delay.
SRAM_DOUT_LINE = "assign A_DOUT=  dr_r;"
SRAM_MACROS = {"RM_IHPSG13_1P_512x16_c2_bm_bist": 9, "RM_IHPSG13_1P_256x16_c2_bm_bist": 8}


def sram_tco(src):
    """{celltype: ns}: the largest A_CLK to A_DOUT[*] IOPATH value (rise or
    fall, min:typ:max) over each SRAM macro's instances in one corner's SDF."""
    out, ctype = {}, None
    with open(src) as f:
        for line in f:
            m = re.search(r'\(CELLTYPE "([^"]*)"\)', line)
            if m:
                ctype = m.group(1)
                continue
            if ctype in SRAM_MACROS and "IOPATH A_CLK A_DOUT[" in line:
                vals = [float(v) for t in re.findall(r"\(([0-9.:]+)\)", line) for v in t.split(":")]
                out[ctype] = max([out.get(ctype, 0.0)] + vals)
    return out


def sram_model(core_src, dst, tco):
    """Write core_src to dst with A_DOUT delayed by tco's value for the
    instance's macro size; the model's timescale is 1ns/10ps."""
    if sorted(tco) != sorted(SRAM_MACROS):
        raise ValueError("SRAM delays for %s, expected %s" % (sorted(tco), sorted(SRAM_MACROS)))
    with open(core_src) as f:
        text = f.read()
    if text.count(SRAM_DOUT_LINE) != 1 or "`timescale 1ns/10ps" not in text:
        raise ValueError("%s: not one %r under a 1ns/10ps timescale" % (core_src, SRAM_DOUT_LINE))
    by_width = {SRAM_MACROS[c]: tco[c] for c in tco}
    delayed = ("// tools/gl_sdf.py sram-model: the clock-to-output delay from the run's SDF\n"
               "assign #((P_ADDR_WIDTH == 9) ? %.3f : %.3f) A_DOUT = dr_r;" % (by_width[9], by_width[8]))
    with open(dst + ".tmp", "w") as f:
        f.write(text.replace(SRAM_DOUT_LINE, delayed))
    os.replace(dst + ".tmp", dst)
    return by_width


def read_round(path=ROUND_FILE):
    """R from section 8 of docs/GL_SDF.md, or ValueError. The section must
    name round gc.SDF_ROUND and give the round's signature (`- signature
    hex`) and randomness (`R = hex`, 64 lowercase hex), with SHA-256
    of the signature's bytes equal to the randomness (docs/catalogue.md
    section 2, FACTS_PROTOCOLS R3)."""
    with open(path) as f:
        text = f.read()
    m = re.search(r"^## 8\. Result\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        raise ValueError("%s has no section 8" % path)
    sec = m.group(1)
    if "Round %d" % gc.SDF_ROUND not in sec:
        raise ValueError("%s section 8 does not name round %d" % (path, gc.SDF_ROUND))
    r = re.findall(r"R = `([^`]*)`", sec)
    sig = re.findall(r"signature `([^`]*)`", sec)
    if len(r) != 1 or len(sig) != 1:
        raise ValueError("%s section 8: no single `R = ...` and `signature ...`: the round's value "
                         "is not filled in" % path)
    R, sig = r[0], sig[0]
    if not re.fullmatch(r"[0-9a-f]{64}", R):
        raise ValueError("%s: R %r is not 64 lowercase hex characters" % (path, R))
    if not re.fullmatch(r"(?:[0-9a-f]{2})+", sig):
        raise ValueError("%s: signature %r is not lowercase hex" % (path, sig))
    if hashlib.sha256(bytes.fromhex(sig)).hexdigest() != R:
        raise ValueError("%s: SHA-256 of the signature is not R" % path)
    return R


def matrix(drawn):
    """The workflow's case matrix: one entry per judge and corner."""
    return {"include": [{"judge": j, "corner": c} for j in drawn for c in CORNERS]}


def delays_check(reports):
    """(text, ok) of the delays-present check over {corner: report}
    (test_gl_sdf.py writes the report: per pad bit the fewest and most
    ps from the rising clock edge to a change, over the run)."""
    lines, ok = [], True
    for c in CORNERS:
        r = reports.get(c)
        if r is None:
            lines.append("%s: no report" % c)
            ok = False
            continue
        pads = r["pads"]
        lo = min(p["min_ps"] for p in pads.values())
        hi = max(p["max_ps"] for p in pads.values())
        named = pads.get(NAMED_PAD)
        lines.append("%s: %d pads changed; clock to pad %d to %d ps; %s %s ps; period %d ps"
                     % (c, len(pads), lo, hi, NAMED_PAD,
                        "%d to %d" % (named["min_ps"], named["max_ps"]) if named else "never changed",
                        r["clk_ps"]))
        if lo <= 0 or named is None or hi >= r["clk_ps"]:
            ok = False
    if ok:
        for key in ("min_ps", "max_ps"):
            v = [reports[c]["pads"][NAMED_PAD][key] for c in CORNERS]
            good = v[0] < v[1] < v[2]
            lines.append("%s %s: fast %d < typical %d < slow %d: %s"
                         % (NAMED_PAD, key, v[0], v[1], v[2], "yes" if good else "NO"))
            ok = ok and good
    lines.append("delays present: %s" % ("pass" if ok else "FAIL"))
    return "\n".join(lines), ok


def control_check(r):
    """(text, ok) of the negative control's report (test_gl_sdf.py
    test_sdf_control_short_clock): at the slow corner, below its critical
    path, the comparison failed."""
    ok = (r.get("corner") == CONTROL_CORNER and r.get("clk_ps") == CONTROL_CLK_PS
          and bool(r.get("failed")) and "pads differ from the model" in (r.get("message") or ""))
    text = "negative control: %s at %s ps, %s: %s\nnegative control: %s" % (
        r.get("corner"), r.get("clk_ps"), "the comparison failed" if r.get("failed") else "the case PASSED",
        r.get("message"), "pass" if ok else "FAIL")
    return text, ok


def sram_check(r):
    """(text, ok) of the SRAM-delay check's report (test_gl_sdf.py
    test_sdf_sweep, SDF_SRAM=1, KEYER_SDF_SWEEP=16667,10000)."""
    per = r.get("periods", {})
    keep, short = (per.get(str(p)) for p in SRAM_CHECK_PS)
    ok = (r.get("corner") == CONTROL_CORNER and bool(r.get("sram_delay")) and keep is not None
          and short is not None and not keep["failed"] and short["failed"]
          and "pads differ from the model" in (short.get("message") or ""))

    def say(p, v):
        if v is None:
            return "%d ps: not run" % p
        return "%d ps: %s" % (p, "the comparison failed: %s" % v["message"] if v["failed"] else "passed")
    text = "SRAM delay added, %s: %s; %s\nSRAM-delay check: %s" % (
        r.get("corner"), say(SRAM_CHECK_PS[0], keep), say(SRAM_CHECK_PS[1], short), "pass" if ok else "FAIL")
    return text, ok


def case_results(directory):
    """{(judge, corner): status} from DIR: "passed" or "failed" from each
    results_<judge>__<corner>.xml (its test_pads_<judge>; skipped counts
    as failed), else "not run" where the case job left
    timeout_<judge>__<corner> (the simulator was stopped at the time
    limit)."""
    out = {}
    for path in sorted(glob.glob(os.path.join(directory, "**", "timeout_*__*"), recursive=True)):
        m = re.fullmatch(r"timeout_(.+)__(nom_[A-Za-z0-9_]+)", os.path.basename(path))
        if m:
            out[m.groups()] = "not run"
    for path in sorted(glob.glob(os.path.join(directory, "**", "results_*__*.xml"), recursive=True)):
        m = re.fullmatch(r"results_(.+)__(nom_[A-Za-z0-9_]+)\.xml", os.path.basename(path))
        if not m:
            continue
        jid, corner = m.groups()
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        for tc in root.iter("testcase"):
            if tc.get("name") != "test_pads_" + jid:
                continue
            ok = tc.find("failure") is None and tc.find("error") is None and tc.find("skipped") is None
            out[(jid, corner)] = "passed" if ok else "failed"
    return out


STATUSES = ("passed", "failed", "not run", "no result")


def summary(res, drawn):
    """(text, ok): the status of each judge at each corner and the counts.
    "not run": stopped at the time limit (docs/GL_SDF.md section 5); "no
    result": no results file and no time-limit marker (the job or the
    simulator ended some other way). ok only when every case passed."""
    rows = ["%-24s %s" % ("judge", "  ".join("%-20s" % c for c in CORNERS))]
    counts = dict.fromkeys(STATUSES, 0)
    for j in drawn:
        cells = []
        for c in CORNERS:
            st = res.get((j, c), "no result")
            counts[st] += 1
            cells.append("%-20s" % st)
        rows.append("%-24s %s" % (j, "  ".join(cells).rstrip()))
    rows.append("passed per corner: " + ", ".join(
        "%s %d of %d" % (c, sum(res.get((j, c)) == "passed" for j in drawn), len(drawn)) for c in CORNERS))
    rows.append("SDF cases: %d; %s" % (len(drawn) * len(CORNERS),
                                       ", ".join("%s %d" % (k, counts[k]) for k in STATUSES)))
    ok = bool(drawn) and counts["passed"] == len(drawn) * len(CORNERS)
    return "\n".join(rows), ok


def _gh_write(name, text):
    p = os.environ.get(name)
    if p:
        with open(p, "a") as f:
            f.write(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("filter")
    f.add_argument("src")
    f.add_argument("dst")
    sm = sub.add_parser("sram-model")
    sm.add_argument("sdf")
    sm.add_argument("core")
    sm.add_argument("dst")
    d = sub.add_parser("draw")
    d.add_argument("--round", default=ROUND_FILE)
    d.add_argument("--R", default="")
    d.add_argument("--github", action="store_true")
    dl = sub.add_parser("delays")
    dl.add_argument("files", nargs="+")
    ct = sub.add_parser("control")
    ct.add_argument("file")
    sc = sub.add_parser("sram-check")
    sc.add_argument("file")
    s = sub.add_parser("summary")
    s.add_argument("dir")
    s.add_argument("--judges", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "filter":
        r = filter_sdf(a.src, a.dst)
        print("%s: dropped %d CELLs (%s) and %d INTERCONNECTs with an escaped name"
              % (os.path.basename(a.src), len(r["cells"]),
                 ", ".join("%s %s" % c for c in r["cells"]), r["interconnects"]))
        ok = (len(r["cells"]) == SRAM_CELLS and r["interconnects"] == SRAM_INTERCONNECTS
              and all(c.startswith("RM_IHPSG13_1P_") for c, _ in r["cells"]))
        if not ok:
            print("expected exactly the SRAM entries: %d CELLs, %d INTERCONNECTs"
                  % (SRAM_CELLS, SRAM_INTERCONNECTS))
            os.remove(a.dst)        # a refused file is not left for the next make to take as up to date
        return 0 if ok else 1

    if a.cmd == "sram-model":
        try:
            w = sram_model(a.core, a.dst, sram_tco(a.sdf))
        except ValueError as e:
            print(e)
            return 1
        print("%s: SRAM A_CLK to A_DOUT %.3f ns (512x16), %.3f ns (256x16)"
              % (os.path.basename(a.sdf), w[9], w[8]))
        return 0

    if a.cmd == "draw":
        try:
            if a.R:
                try:
                    recorded = read_round(a.round)
                except (OSError, ValueError):
                    recorded = None
                if recorded is not None and recorded != a.R:
                    raise ValueError("--R differs from the R of %s section 8" % a.round)
            R = a.R if a.R else read_round(a.round)
            drawn = gc.sdf_draw(R)
        except ValueError as e:
            print("refusing to draw: %s" % e)
            return 1
        print("round %d, R %s" % (gc.SDF_ROUND, R))
        print("drawn: %s" % " ".join(drawn))
        if a.github:
            _gh_write("GITHUB_OUTPUT", "matrix=%s\njudges=%s\n"
                      % (json.dumps(matrix(drawn), separators=(",", ":")), ",".join(drawn)))
        return 0

    if a.cmd == "delays":
        reports = {}
        for p in a.files:
            with open(p) as fh:
                r = json.load(fh)
            reports[r["corner"]] = r
        text, ok = delays_check(reports)
        print(text)
        _gh_write("GITHUB_STEP_SUMMARY", "```\n%s\n```\n" % text)
        return 0 if ok else 1

    if a.cmd == "control":
        with open(a.file) as fh:
            text, ok = control_check(json.load(fh))
        print(text)
        _gh_write("GITHUB_STEP_SUMMARY", "```\n%s\n```\n" % text)
        return 0 if ok else 1

    if a.cmd == "sram-check":
        with open(a.file) as fh:
            text, ok = sram_check(json.load(fh))
        print(text)
        _gh_write("GITHUB_STEP_SUMMARY", "```\n%s\n```\n" % text)
        return 0 if ok else 1

    drawn = [j for j in a.judges.split(",") if j]
    text, ok = summary(case_results(a.dir), drawn)
    print(text)
    _gh_write("GITHUB_STEP_SUMMARY", "```\n%s\n```\n" % text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
