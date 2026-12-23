#!/usr/bin/env python3
"""Planted bugs for formal/lec/run.sh: mutated copies of a netlist.

    python3 -I formal/lec/plant.py NETLIST OUTDIR
    python3 -I formal/lec/plant.py --ids          # ["netlist", "invert", ...]
    python3 -I formal/lec/plant.py --expect CASE  # pass or fail

Writes OUTDIR/<id>.v for each mutant below and OUTDIR/manifest.txt (one
line per mutant: id, what changed, where). Each mutant is one small edit
of the netlist text that a layout bug or a wrong ECO could make, and each
is placed by a fixed rule (the first instance in file order that matches),
so the same netlist always gives the same mutants:

  invert   tile 1: the first inverter (inv_1) whose input is a named tile-1
           net becomes a buffer (buf_1): one gate's output inverted
  swap     in the first a21oi_1 (Y = !(A1 & A2 | B1)) with a pin on a named
           tile-2 net, the nets on A1 and B1 are swapped (in the freeze's
           netlist a crossbar gate that reads tile 2's pin level)
  reset    tile 0: the first flop whose output is a tile-0 core register
           gets the chip's rst_n on its asynchronous reset instead of its
           tie-high cell: a flop that resets when the RTL's does not
  reroute  crossbar: the first cell input on a net of the crossbar's
           pass-through configuration (pass[k]) moves to pass[k^1]
  cut      tile 1's SRAM: address pin A_ADDR[3] is cut from its driver (left
           on a new undriven net)
  commute  control, must PASS: the inputs A and B of the first nand2_1
           with a named net on a pin are swapped (a NAND is symmetric)

--ids prints the workflow's cases as JSON: "netlist" (the netlist itself,
which must pass) and the mutant ids; --expect prints what run.sh must say
for a case. Exits 2 if a rule finds no instance to change.
"""
import os
import re
import sys

INST = re.compile(r"^ (sg13cmos5l_\w+|RM_\w+) (\\\S+ |\S+) \((.*?)\);\n", re.M | re.S)
PIN = re.compile(r"\.(\w+)\(\s*(\\\S+ |[^(),\s]+)\s*\)")


def instances(text):
    for m in INST.finditer(text):
        pins = {p: n.strip() for p, n in PIN.findall(m.group(3))}
        yield m, m.group(1), m.group(2).strip(), pins


def repin(text, m, changes, newtype=None):
    """text with instance m's pins renamed per changes {pin: (newpin, newnet)}"""
    body = m.group(0)
    for pin, (newpin, newnet) in changes.items():
        pat = re.compile(r"\." + pin + r"\(\s*(\\\S+ |[^(),\s]+)\s*\)")
        body, n = pat.subn(lambda _m: f".{newpin}({newnet})", body, count=1)
        if n != 1:
            raise SystemExit(f"plant.py: pin {pin} not found in {m.group(2)}")
    if newtype:
        body = body.replace(" " + m.group(1) + " ", " " + newtype + " ", 1)
    return text[:m.start()] + body + text[m.end():]


def esc(net):
    return net if not net.startswith("\\") else net + " "


IDS = ["invert", "swap", "reset", "reroute", "cut", "commute"]
EXPECT = {"netlist": "pass", "commute": "pass"}


def main(argv):
    if argv[1:2] == ["--ids"]:
        print('["' + '", "'.join(["netlist"] + IDS) + '"]')
        return 0
    if argv[1:2] == ["--expect"] and len(argv) == 3:
        if argv[2] not in IDS + ["netlist"]:
            print(f"plant.py: no case {argv[2]}", file=sys.stderr)
            return 2
        print(EXPECT.get(argv[2], "fail"))
        return 0
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    src, out = argv[1], argv[2]
    text = open(src, encoding="utf-8").read()
    os.makedirs(out, exist_ok=True)
    muts = []

    def find(pred):
        for m, typ, name, pins in instances(text):
            if pred(typ, name, pins):
                return m, typ, name, pins
        return None

    named = lambda pins, pre: any(n.startswith("\\" + pre) for n in pins.values())

    r = find(lambda t, n, p: t == "sg13cmos5l_inv_1" and p.get("A", "").startswith("\\tile1."))
    if r:
        m, t, n, p = r
        muts.append(("invert", repin(text, m, {"Y": ("X", esc(p["Y"]))}, "sg13cmos5l_buf_1"),
                     f"{n}: inv_1 ({p['A']} -> {p['Y']}) replaced by buf_1"))
    r = find(lambda t, n, p: t == "sg13cmos5l_a21oi_1" and named(p, "tile2.")
             and p["A1"] != p["B1"])
    if r:
        m, t, n, p = r
        muts.append(("swap", repin(text, m, {"A1": ("A1", esc(p["B1"])), "B1": ("B1", esc(p["A1"]))}),
                     f"{n}: a21oi_1 A1 ({p['A1']}) and B1 ({p['B1']}) swapped"))
    r = find(lambda t, n, p: t == "sg13cmos5l_dfrbpq_1"
             and p.get("Q", "").startswith("\\tile0.u_tile.u_core."))
    if r:
        m, t, n, p = r
        muts.append(("reset", repin(text, m, {"RESET_B": ("RESET_B", "rst_n")}),
                     f"{n}: dfrbpq_1 with Q {p['Q']}, RESET_B from {p['RESET_B']} to rst_n"))
    r = find(lambda t, n, p: any(re.match(r"\\pass\[\d+\]$", v) and k not in ("Q", "X", "Y")
                                 for k, v in p.items()))
    if r:
        m, t, n, p = r
        k, v = next((k, v) for k, v in p.items()
                    if re.match(r"\\pass\[\d+\]$", v) and k not in ("Q", "X", "Y"))
        i = int(re.search(r"\[(\d+)\]", v).group(1))
        nv = f"\\pass[{i ^ 1}]"
        muts.append(("reroute", repin(text, m, {k: (k, esc(nv))}),
                     f"{n}: {t} pin {k} moved from {v} to {nv}"))
    r = find(lambda t, n, p: t.startswith("RM_") and n == "\\tile1.u_tile.u_imem.u_sram")
    if r:
        m, t, n, p = r
        body = m.group(0)
        a = re.search(r"\.A_ADDR\(\{(.*?)\}\)", body, re.S)
        nets = [x.strip() for x in a.group(1).split(",")]
        # Verilog concatenation is MSB first: A_ADDR[3] is nets[len - 1 - 3]
        j = len(nets) - 1 - 3
        old = nets[j]
        nets[j] = "lec_cut_net"
        newbody = body[:a.start(1)] + ",\n    ".join(esc(x) if x.startswith("\\") else x
                                                     for x in nets) + body[a.end(1):]
        t2 = text[:m.start()] + newbody + text[m.end():]
        t2 = t2.replace(" wire _00000_;", " wire lec_cut_net;\n wire _00000_;", 1)
        muts.append(("cut", t2, f"{n}: A_ADDR[3] cut from {old} (now lec_cut_net, undriven)"))
    r = find(lambda t, n, p: t == "sg13cmos5l_nand2_1" and (p["A"].startswith("\\")
                                                             or p["B"].startswith("\\"))
             and p["A"] != p["B"])
    if r:
        m, t, n, p = r
        muts.append(("commute", repin(text, m, {"A": ("A", esc(p["B"])), "B": ("B", esc(p["A"]))}),
                     f"{n}: nand2_1 A ({p['A']}) and B ({p['B']}) swapped (equivalent: must pass)"))
    want = IDS
    got = [x[0] for x in muts]
    if got != want:
        print(f"plant.py: no instance for {sorted(set(want) - set(got))}", file=sys.stderr)
        return 2
    with open(os.path.join(out, "manifest.txt"), "w") as f:
        for mid, t, what in muts:
            if t == text:
                print(f"plant.py: {mid} changed nothing", file=sys.stderr)
                return 2
            open(os.path.join(out, mid + ".v"), "w").write(t)
            f.write(f"{mid}\t{EXPECT.get(mid, 'fail')}\t{what}\n")
            print(f"{mid}: {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
