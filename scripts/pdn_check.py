#!/usr/bin/env python3
"""Power-grid connectivity check of a finished hardening run (D-065, D-067).

OpenROAD's PSM (v26.4.post5, LibreLane 3.1.0rc1) treats a fixed macro's LEF
obstructions as metal no supply shape may touch (FACTS T23), so the
official ExtendPowerStripes grid fails `OpenROAD.IRDropReport` on the
SRAM's Metal4 OBS band at the VDD!/VDDARRAY! split (FACTS T24), and the
flow runs with `RUN_IRDROP_REPORT` false. This script is the check that
replaces the waiver with evidence. It is a check, not a fix: the layout is
not changed.

Pass 1 (`classify`): PSM's own report on the run's final ODB
(`check_power_grid` on VPWR and VGND, from `pdn_check.tcl`). It passes only
if
  - no shape and no instance is unconnected (PSM-0038, PSM-0039), and
  - every short (PSM-0043) is a supply net on Metal4 against an instance of
    an SRAM macro, and lies wholly inside one Metal4 OBS rectangle of that
    instance's own macro (placement and orientation applied, so any number
    of macros, and of macro types: the hybrid of D-083 has two);
    each such rectangle must be one the macro's GDS has no Metal4 in
    (`gds_empty_rects`, checked by tools/test_pdn_check.py).
It writes a copy of each macro LEF without exactly its waived rectangles.

Pass 2 (`verify`): `pdn_check.tcl` swaps every SRAM instance to that copy
(in memory, written to a scratch ODB) and LibreLane's own
`OpenROAD.IRDropReport` step runs on it. Its report must say "All shapes on
net VPWR are connected" and the same for VGND, with no error; the worst IR
drop is printed for AREA.

Every subcommand exits 0 on pass and 1 on fail. Stdlib only.
"""
import argparse
import json
import re
import sys

SUPPLY_NETS = ("VPWR", "VGND")
SRAM = "RM_IHPSG13_1P_256x16_c2_bm_bist"
EPS = 0.0015          # um: half the 0.005 um grid, and more than PSM's 4-digit rounding

SHORT = re.compile(r"PSM-0043\]\s*Shorted shape on net (\S+) to instance (\S+) at "
                   r"\(([-\d.]+)um, ([-\d.]+)um\) - \(([-\d.]+)um, ([-\d.]+)um\), layer: (\S+?)\.?$")
UNCONNECTED = re.compile(r"PSM-00(38|39)\]\s*(.*)$")
CONNECTED = re.compile(r"PSM-0040\]\s*All shapes on net (\S+) are connected")
WORST = re.compile(r"^Net\s*:\s*(\S+)|^Worstcase IR drop\s*:\s*(\S+)")


def parse_lef_macro(text, macro):
    """(width, height, [(layer, (x0, y0, x1, y1)), ...] OBS rects) of one MACRO."""
    start = text.index("MACRO %s" % macro)
    end = text.index("END %s" % macro, start)
    body = text[start:end]
    size = re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)", body)
    w, h = float(size.group(1)), float(size.group(2))
    obs = []
    i = body.find("\n  OBS")
    if i >= 0:
        layer = None
        for line in body[i:].splitlines()[1:]:
            t = line.replace(";", " ").split()
            if t[:1] == ["END"]:
                break
            if t[:1] == ["LAYER"]:
                layer = t[1]
            elif t[:1] == ["RECT"]:
                obs.append((layer, tuple(float(v) for v in t[1:5])))
    return w, h, obs


def place(rect, x, y, orient, w, h):
    """A master-coordinate rect on the die: DEF placement, (x, y) the
    lower-left corner of the placed bounding box."""
    x0, y0, x1, y1 = rect
    if orient in ("N", "R0"):
        r = (x0, y0, x1, y1)
    elif orient in ("FS", "MX"):
        r = (x0, h - y1, x1, h - y0)
    elif orient in ("FN", "MY"):
        r = (w - x1, y0, w - x0, y1)
    elif orient in ("S", "R180"):
        r = (w - x1, h - y1, w - x0, h - y0)
    else:
        raise ValueError("orientation %s not handled (rotated macro)" % orient)
    return (r[0] + x, r[1] + y, r[2] + x, r[3] + y)


def inside(a, b):
    return (a[0] >= b[0] - EPS and a[1] >= b[1] - EPS and
            a[2] <= b[2] + EPS and a[3] <= b[3] + EPS)


def parse_psm(text):
    shorts, unconnected, connected = [], [], set()
    for line in text.splitlines():
        m = SHORT.search(line)
        if m:
            shorts.append({"net": m.group(1), "inst": m.group(2),
                           "box": tuple(float(m.group(k)) for k in (3, 4, 5, 6)),
                           "layer": m.group(7)})
            continue
        m = UNCONNECTED.search(line)
        if m:
            unconnected.append("PSM-00%s %s" % (m.group(1), m.group(2)))
            continue
        m = CONNECTED.search(line)
        if m:
            connected.add(m.group(1))
    return shorts, unconnected, connected


def parse_insts(text):
    """`MACRO_INST name master x y orient` lines from pdn_check.tcl."""
    insts = {}
    for line in text.splitlines():
        t = line.split()
        if t[:1] == ["MACRO_INST"]:
            insts[t[1]] = {"master": t[2], "x": float(t[3]), "y": float(t[4]), "orient": t[5]}
    return insts


def classify(psm_text, insts, lef_text, macro=SRAM, empty=None):
    """Returns (problems, waived) where waived is {master OBS rect: [shorts]}."""
    problems, waived = classify_macros(psm_text, insts, {macro: (lef_text, empty)})
    return problems, {r: ss for (_, r), ss in waived.items()}


def classify_macros(psm_text, insts, specs):
    """`specs` is {macro name: (its LEF text, its empty Metal4 OBS rects or
    None)}, one entry per SRAM type in the design (the hybrid of D-083 has
    two). A short is judged against the OBS of its own instance's macro.
    Returns (problems, waived) where waived is {(macro, OBS rect): [shorts]}."""
    geo = {m: parse_lef_macro(lef, m) for m, (lef, _) in specs.items()}
    shorts, unconnected, _ = parse_psm(psm_text)
    problems = list(unconnected)
    waived = {}
    for s in shorts:
        why = None
        inst = insts.get(s["inst"])
        if s["net"] not in SUPPLY_NETS:
            why = "net %s is not a supply" % s["net"]
        elif s["layer"] != "Metal4":
            why = "layer %s is not Metal4" % s["layer"]
        elif inst is None:
            why = "instance %s is not a macro instance of the design" % s["inst"]
        elif inst["master"] not in specs:
            why = "instance %s is a %s, not the SRAM" % (s["inst"], inst["master"])
        else:
            macro = inst["master"]
            w, h, obs = geo[macro]
            empty = specs[macro][1]
            hits = [r for (layer, r) in obs if layer == "Metal4" and
                    inside(s["box"], place(r, inst["x"], inst["y"], inst["orient"], w, h))]
            if not hits:
                why = "not inside any Metal4 OBS rectangle of %s" % s["inst"]
            elif empty is not None and not any(r in empty for r in hits):
                why = "inside OBS %s, which has Metal4 in the macro's GDS" % (hits,)
            else:
                r = next(r for r in hits if empty is None or r in empty)
                waived.setdefault((macro, r), []).append(s)
        if why:
            problems.append("short on %s to %s at %s %s: %s" % (s["net"], s["inst"], s["box"], s["layer"], why))
    return problems, waived


def strip_lef(lef_text, macro, rects):
    """The LEF with the given Metal4 OBS rects of `macro` removed."""
    start = lef_text.index("MACRO %s" % macro)
    end = lef_text.index("END %s" % macro, start)
    body = lef_text[start:end]
    i = body.index("\n  OBS")
    head, obs = body[:i], body[i:]
    out, layer, removed = [], None, 0
    for line in obs.splitlines(keepends=True):
        t = line.replace(";", " ").split()
        if t[:1] == ["LAYER"]:
            layer = t[1]
        if t[:1] == ["RECT"] and layer == "Metal4" and tuple(float(v) for v in t[1:5]) in rects:
            removed += 1
            continue
        out.append(line)
    if removed != len(rects):
        raise ValueError("removed %d of %d rectangles" % (removed, len(rects)))
    return lef_text[:start] + head + "".join(out) + lef_text[end:]


def gds_empty_rects(lef_text, gds_path, macro=SRAM, layer=50):
    """Metal4 OBS rects of `macro` with no polygon of GDS `layer` in them
    (layer 50 is Metal4: its datatype 2 covers every LEF Metal4 pin rect,
    tools/test_pdn_check.py). Needs gdstk."""
    import gdstk
    _, _, obs = parse_lef_macro(lef_text, macro)
    cell = [c for c in gdstk.read_gds(gds_path).top_level() if c.name == macro][0]
    polys = [p for p in cell.get_polygons(depth=None) if p.layer == layer]
    empty = set()
    for lay, r in obs:
        if lay != "Metal4":
            continue
        near = [p for p in polys if not (p.bounding_box()[1][0] <= r[0] or p.bounding_box()[0][0] >= r[2] or
                                         p.bounding_box()[1][1] <= r[1] or p.bounding_box()[0][1] >= r[3])]
        inter = gdstk.boolean([gdstk.rectangle(r[:2], r[2:])], near, "and") if near else []
        if sum(q.area() for q in inter) < 1e-9:
            empty.add(r)
    return empty


def verify(report_text):
    """LibreLane IRDropReport's log on the swapped ODB: every supply net
    connected, no short, no error. Returns (problems, {net: worst drop})."""
    shorts, unconnected, connected = parse_psm(report_text)
    problems = list(unconnected)
    problems += ["short on %s to %s at %s" % (s["net"], s["inst"], s["box"]) for s in shorts]
    problems += ["no PSM-0040 for %s" % n for n in SUPPLY_NETS if n not in connected]
    problems += [l.strip() for l in report_text.splitlines() if "[ERROR" in l]
    worst, net = {}, None
    for line in report_text.splitlines():
        m = WORST.search(line.strip())
        if m and m.group(1):
            net = m.group(1)
        elif m and m.group(2) and net:
            worst[net] = m.group(2)
    return problems, worst


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("classify", help="pass 1: PSM's report on the final ODB")
    c.add_argument("--psm", required=True, help="log of pdn_check.tcl (check mode)")
    c.add_argument("--macro", action="append", help="an SRAM type; repeat for each (default the 256 x 16)")
    c.add_argument("--lef", action="append", required=True, help="its LEF, in --macro order")
    c.add_argument("--gds", action="append", help="its GDS: waive only OBS rectangles with no Metal4 in it")
    c.add_argument("--out-lef", action="append", help="write each LEF without its waived rectangles")
    c.add_argument("--json", help="write the result as JSON")
    v = sub.add_parser("verify", help="pass 2: IRDropReport's log on the swapped ODB")
    v.add_argument("--log", required=True, help="the step's own openroad-irdropreport.log")
    v.add_argument("--json")
    a = ap.parse_args(argv)

    if a.cmd == "classify":
        psm = open(a.psm).read()
        insts = parse_insts(psm)
        macros = a.macro or [SRAM]
        for opt in ("lef", "gds", "out_lef"):
            if getattr(a, opt) is not None and len(getattr(a, opt)) != len(macros):
                ap.error("give one --%s per --macro" % opt.replace("_", "-"))
        specs = {}
        for i, m in enumerate(macros):
            lef = open(a.lef[i]).read()
            specs[m] = (lef, gds_empty_rects(lef, a.gds[i], m) if a.gds else None)
        problems, waived = classify_macros(psm, insts, specs)
        srams = sorted(n for n, i in insts.items() if i["master"] in specs)
        for m in macros:
            if not any(i["master"] == m for i in insts.values()):
                problems.append("no %s instance found in the ODB" % m)
        nshort = sum(len(v) for v in waived.values())
        print("pdn_check pass 1: %d SRAM instances (%s); %d shorts against OBS rectangles with no Metal4 "
              "in the GDS (%d rectangles); %d problems" % (len(srams), ", ".join(srams), nshort, len(waived), len(problems)))
        for (m, r), ss in sorted(waived.items()):
            print("  OBS Metal4 %s%s: %d shorts (%s)" % (r, "" if len(macros) == 1 else " of " + m, len(ss),
                                                        ", ".join(sorted({s["inst"] for s in ss}))))
        for p in problems:
            print("  PROBLEM " + p)
        if a.out_lef:
            for i, m in enumerate(macros):
                open(a.out_lef[i], "w").write(strip_lef(specs[m][0], m, {r for (mm, r) in waived if mm == m}))
        if a.json:
            json.dump({"srams": srams, "shorts": nshort,
                       "rects": [[m] + list(r) for (m, r) in sorted(waived)] if len(macros) > 1
                       else [list(r) for (_, r) in sorted(waived)],
                       "problems": problems}, open(a.json, "w"), indent=1)
        return 1 if problems else 0

    problems, worst = verify(open(a.log).read())
    print("pdn_check pass 2: %s; worst IR drop %s; %d problems" % (
        ", ".join("%s connected" % n for n in SUPPLY_NETS if not any(n in p for p in problems)),
        ", ".join("%s %s V" % kv for kv in sorted(worst.items())) or "not reported", len(problems)))
    for p in problems:
        print("  PROBLEM " + p)
    if a.json:
        json.dump({"worst": worst, "problems": problems}, open(a.json, "w"), indent=1)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
