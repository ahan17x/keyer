#!/usr/bin/env python3
"""Every Magic DRC marker lies inside a macro box (D-086).

Magic DRC runs outside the hardening job (`RUN_MAGIC_DRC` 0, FACTS T27) in
.github/workflows/magic.yaml, on a finished run's layout. Sign-off uses
KLayout DRC; Magic's markers are allowed only inside the SRAM macros
(FACTS C25), and this is the merge rule's check of that.

  magic_check.py --rpt drc.magic.rpt --def final.def --lef A.lef [--lef B.lef ...]

The macros are the DEF components whose master is a MACRO in one of the
given LEFs; each box is its placement and LEF size (rotated orientations
swap width and height). Exits 0 when the report parses and every marker is
inside some macro box, 1 otherwise. Stdlib only.
"""
import argparse
import re
import sys

COORD = re.compile(r"^\s*(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s+(-?[\d.]+)um\s*$")
EPS = 0.01


def parse_rpt(text):
    """[(rule, (x0, y0, x1, y1))] from Magic's drc.magic.rpt."""
    out, rule, prev = [], None, None
    for line in text.splitlines():
        m = COORD.match(line)
        if m:
            out.append((rule, tuple(float(v) for v in m.groups())))
        elif line.startswith("----") and prev is not None and not prev.startswith("----"):
            rule = rule if COORD.match(prev) else prev.strip()
        prev = line
    return out


def lef_sizes(text):
    return {m.group(1): (float(m.group(2)), float(m.group(3))) for m in
            re.finditer(r"MACRO\s+(\S+).*?SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", text, re.S)}


def macro_boxes(def_text, sizes):
    units = int(re.search(r"UNITS DISTANCE MICRONS (\d+)", def_text).group(1))
    boxes = []
    for m in re.finditer(r"-\s+(\S+)\s+(\S+)\s+\+\s+(?:FIXED|PLACED)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\S+)", def_text):
        inst, master, x, y, orient = m.groups()
        if master not in sizes:
            continue
        w, h = sizes[master]
        if orient in ("E", "W", "FE", "FW"):
            w, h = h, w
        x, y = int(x) / units, int(y) / units
        boxes.append((inst, master, (x, y, x + w, y + h)))
    return boxes


def inside(r, b):
    return b[0] - EPS <= r[0] and r[2] <= b[2] + EPS and b[1] - EPS <= r[1] and r[3] <= b[3] + EPS


def check(rpt_text, def_text, lef_texts):
    sizes = {}
    for t in lef_texts:
        sizes.update(lef_sizes(t))
    boxes = macro_boxes(def_text, sizes)
    markers = parse_rpt(rpt_text)
    per = {inst: 0 for inst, _, _ in boxes}
    outside = []
    for rule, r in markers:
        hit = next((inst for inst, _, b in boxes if inside(r, b)), None)
        if hit is None:
            outside.append((rule, r))
        else:
            per[hit] += 1
    return boxes, markers, per, outside


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rpt", required=True)
    ap.add_argument("--def", dest="deff", required=True)
    ap.add_argument("--lef", action="append", required=True)
    ap.add_argument("--expect", type=int, help="the marker count the run's own Magic step reported, if it had one")
    a = ap.parse_args(argv)
    rpt = open(a.rpt).read()
    boxes, markers, per, outside = check(rpt, open(a.deff).read(), [open(p).read() for p in a.lef])
    ok = bool(boxes) and not outside and (rpt.strip() != "")
    print("magic_check: %d markers, %d inside %d macro boxes, %d outside" % (
        len(markers), len(markers) - len(outside), len(boxes), len(outside)))
    for inst, master, b in boxes:
        print("  %s (%s) %s: %d" % (inst, master, b, per[inst]))
    for rule, r in outside[:20]:
        print("  OUTSIDE %s %s" % (r, rule))
    if not boxes:
        print("  PROBLEM no macro of the given LEFs is placed in the DEF")
    if a.expect is not None and a.expect != len(markers):
        print("  PROBLEM the run's own Magic step reported %d markers" % a.expect)
        ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
