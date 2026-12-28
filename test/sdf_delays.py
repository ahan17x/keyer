#!/usr/bin/env python3
"""Write the hardened netlist with a layout SDF's delays in it, for timing
simulation in Icarus (test/Makefile GL_TIMING=..., D-104 2).

Why not $sdf_annotate: Icarus 13 finds every SDF instance by scanning the
scope's child modules one by one (docs/FACTS.md V3), and this netlist is
one flat module of 100,000 cells with 108,000 INTERCONNECT and 52,000
CELL entries per SDF; on a developer Mac it had read 98,000 of the typical
SDF's 777,197 lines after 20 minutes, then aborted on an interconnect into a
macro pin. So the delays are written into the netlist as delayed
continuous assignments, which Icarus simulates directly:

  * every cell output bit drives a new net `\\<net>$r`; the original net
    is `assign #(rise, fall) <net> = \\<net>$r` with the cell's IOPATH
    delay to that output (an output pad's net is `\\<net>$d` instead);
  * every cell input bit is reconnected to a new net `\\<net>$l<k>`, and
    `assign #(rise, fall) \\<net>$l<k> = <net>` carries the SDF's
    INTERCONNECT delay from the net's driver to that pin; an output pad is
    `assign #(rise, fall) port = \\<net>$d` with the driver-to-pad
    INTERCONNECT delay.

One IOPATH delay per output and edge: a cell's arcs to one output (A to
X, B to X, ...) are merged into one, the largest (`--merge max`: slow and
typical corners, the setup side) or the smallest (`--merge min`: fast
corner, the hold side); arcs whose delays are all 0 or empty (RESET_B to Q
of a flop whose RESET_B is tied high) are left out. Each delay is the SDF
triple's min, typ or max (`--pick`). Rise and fall are kept apart (by the
output's edge; the arc's unateness is not used). A delayed continuous
assignment is inertial in Icarus: a pulse shorter than it does not pass
(FACTS V4). The cell models run without their specify blocks (zero delay,
FACTS V2); no setup, hold or width check runs (Icarus 13 has none, FACTS
V1): a path too slow or too fast for the clock shows as a wrong value
at a pad, which the tests compare every cycle.

The script then times the paths of the delays it wrote, as the simulation
will see them (no setup or hold time): clock pad to every register's clock
pin, input pad to register, register to output pad, register to register.
tb.v (GL_TIMING) clocks the DUT on the test clock delayed by
KEYER_DUT_CLK_DELAY, which gives input pad paths that delay and output
pad paths the rest of the period: the script chooses the delay that
leaves both the same margin and writes it at the top of the netlist as a
`define. It exits 1 (after writing the netlist) if a path does not fit the
clock, or the SDF and the netlist do not match:

  * an INTERCONNECT or IOPATH entry this reader cannot read (QA P3b);
  * an INTERCONNECT entry that matches no pin, or a connected cell input
    or output port with no INTERCONNECT entry (P3b);
  * an IOPATH entry that matches no cell output (outputs the netlist
    leaves unconnected, the clkload cells', excepted), or an output of a
    cell with an input that gets no IOPATH delay (only tie cells may have
    none): red team 15's G2;
  * a CELL entry whose CELLTYPE is not the netlist's cell of that name;
  * a VOLTAGE, TEMPERATURE or TIMESCALE that is not --corner's in ns (P3b).

What it cannot see: delays given to the wrong instance of the same cell
type (QA's n8). Nothing in the two files says so; the workflows take both
from one gds run's artifact.

An entry with one triple instead of two holds for both edges (FACTS V9);
the layout's files have about 190 such wire entries (BUGS 199).

    python3 test/sdf_delays.py NETLIST.v LAYOUT.sdf OUT.v --pick max --merge max \\
        --cells sg13cmos5l_stdcell.v RM_..._512x16_....v RM_..._256x16_....v \\
        --corner nom_slow_1p08V_125C [--period-ps 16666] [--scale 1.0]

--cells: the models that say which pins are outputs. --scale multiplies
every delay (to show that a design too slow for the clock fails the
tests).
"""
import argparse
import re
import sys
from collections import defaultdict

TOP_OUT = ("uo_out", "uio_out", "uio_oe")


# ---------------------------------------------------------------- cell pin directions

def cell_outputs(paths):
    """{module: {output port: width}} from the cell and macro models."""
    outs = {}
    for p in paths:
        text = open(p).read()
        for m in re.finditer(r"^\s*module\s+(\w+)(.*?)^\s*endmodule", text, re.S | re.M):
            name, body = m.group(1), m.group(2)
            o = {}
            for d in re.finditer(r"^\s*output\s+(\[(\d+):(\d+)\])?\s*([^;]+);", body, re.M):
                w = abs(int(d.group(2)) - int(d.group(3))) + 1 if d.group(1) else 1
                for n in d.group(4).split(","):
                    n = n.strip()
                    if n and not n.startswith("`"):
                        o[n] = w
            outs[name] = o
    return outs


# ---------------------------------------------------------------- netlist

TOKEN = re.compile(r"\s*(\\\S+|[A-Za-z_][\w$]*(?:\[\d+\])?|\d+'[bBhHdD][0-9a-fA-FxXzZ_]+|[{},])")


def parse_expr(s):
    """A connection expression: a net, a constant or a concatenation, as a
    list of bit tokens, most significant first."""
    toks = [t for t in TOKEN.findall(s)]
    if toks and toks[0] == "{":
        return [t for t in toks if t not in "{},"]
    return toks


def parse_netlist(text):
    """(header lines, [(celltype, instname, [(pin, [bits]), ...], raw text)], tail)."""
    start = text.index(";", text.index("module")) + 1
    lines = text[start:].split("\n")
    head = [text[:start]]
    insts = []
    i = 0
    inst_re = re.compile(r"^ (\w+) (\\\S+ |\S+) ?\((.*)$")
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith(("wire ", "input ", "output ")) or s == "":
            head.append(ln)
            i += 1
            continue
        if s == "endmodule":
            break
        m = inst_re.match(ln)
        assert m, "unexpected netlist line %d: %r" % (i, ln[:80])
        cell, name = m.group(1), m.group(2).strip()
        buf = [m.group(3)]
        while not buf[-1].rstrip().endswith(");"):
            i += 1
            buf.append(lines[i])
        body = " ".join(buf).rstrip()[:-2]        # drop ");"
        conns = []
        for c in re.finditer(r"\.(\w+)\(((?:[^()])*)\)", body):
            conns.append((c.group(1), parse_expr(c.group(2))))
        insts.append((cell, name, conns))
        i += 1
    return head, insts


def is_const(t):
    return "'" in t


def ident(t):
    """An escaped identifier ends at white space: give it one."""
    return t + " " if t.startswith("\\") else t


def esc(base, suffix):
    """A new escaped identifier from a net token and a suffix."""
    b = base[1:] if base.startswith("\\") else base
    return "\\%s%s " % (b, suffix)


# ---------------------------------------------------------------- SDF

TRIPLE = r"\(([-\d.]*):([-\d.]*):([-\d.]*)\)|\(\)"


def triple(m, base):
    if m.group(base) is None and m.group(base + 1) is None:
        return None
    vals = [m.group(base + k) for k in range(3)]
    return tuple(float(v) if v not in ("", None) else None for v in vals)


def sdf_name(s):
    """An SDF instance or pin path to (instance, pin) or (None, port)."""
    s = s.strip()
    # split at the last '.' not escaped
    k = len(s) - 1
    while k >= 0 and not (s[k] == "." and (k == 0 or s[k - 1] != "\\")):
        k -= 1
    if k < 0:
        return None, s
    inst = s[:k].replace("\\.", ".").replace("\\[", "[").replace("\\]", "]")
    if "\\" in s[:k] or "." in inst:
        inst = "\\" + inst                     # an escaped netlist name
    return inst, s[k + 1:]


def pair(m, base):
    """(rise, fall) of an entry's one or two triples: `base` is the first
    triple's group, base + 3 the whole second one. One triple alone is both
    edges' delay (FACTS V9); an empty second one, (), gives none."""
    r = triple(m, base)
    return (r, triple(m, base + 4)) if m.group(base + 3) is not None else (r, r)


def sdf_header(text):
    """{VOLTAGE, TEMPERATURE: [numbers], TIMESCALE: text} of the SDF header."""
    head = text[:text.index("(CELL")] if "(CELL" in text else text
    h = {}
    for k in ("VOLTAGE", "TEMPERATURE"):
        m = re.search(r"\(%s ([-\d.:]+)\)" % k, head)
        h[k] = [float(v) for v in m.group(1).split(":") if v] if m else []
    m = re.search(r"\(TIMESCALE\s+([^)]*)\)", head)
    h["TIMESCALE"] = m.group(1).replace(" ", "") if m else None
    return h


def corner_values(name):
    """(volts, degrees C) of a corner's name, e.g. nom_fast_1p32V_m40C."""
    m = re.fullmatch(r"\w+?_(\d+)p(\d+)V_(m?)(\d+)C", name)
    if not m:
        raise SystemExit("sdf_delays.py: cannot read the corner's name %r" % name)
    return float("%s.%s" % m.group(1, 2)), float(m.group(4)) * (-1 if m.group(3) else 1)


def parse_sdf(text):
    """(interconnects, IOPATHs per output, CELL count, type per instance,
    entries in the file that were not read)."""
    ic = []                                  # (src, dst, rise, fall)
    io = defaultdict(list)                   # (inst, outpin) -> [(rise, fall)]
    io_type = {}                             # inst -> its CELLTYPE in the SDF
    ic_re = re.compile(r"\(INTERCONNECT (\S+) (\S+) (?:%s)( (?:%s))?\)" % (TRIPLE, TRIPLE))
    for m in ic_re.finditer(text):
        ic.append((sdf_name(m.group(1)), sdf_name(m.group(2))) + pair(m, 3))
    cell_re = re.compile(r"\(CELL\s*\(CELLTYPE \"(\w+)\"\)\s*\(INSTANCE ([^)]*)\)(.*?)(?=\(CELL\s*\(CELLTYPE|\Z)", re.S)
    iop_re = re.compile(r"\(IOPATH (\(\w+ \S+\)|\S+) (\S+) (?:%s)( (?:%s))?\)" % (TRIPLE, TRIPLE))
    ncell = nio = 0
    for m in cell_re.finditer(text):
        ctype, inst = m.group(1), m.group(2).strip()
        if ctype == "tt_um_ahan17x_keyer" or not inst:
            continue
        ncell += 1
        inst = sdf_name(inst + ".x")[0]
        io_type[inst] = ctype
        for p in iop_re.finditer(m.group(3)):
            io[(inst, p.group(2))].append(pair(p, 3))
            nio += 1
    unread = {"INTERCONNECT": len(re.findall(r"\(INTERCONNECT\b", text)) - len(ic),
              "IOPATH": len(re.findall(r"\(IOPATH\b", text)) - nio}
    return ic, io, ncell, io_type, unread


# ---------------------------------------------------------------- write

def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("netlist")
    ap.add_argument("sdf")
    ap.add_argument("out")
    ap.add_argument("--pick", choices=("min", "typ", "max"), default="max")
    ap.add_argument("--merge", choices=("min", "max"), default="max")
    ap.add_argument("--cells", nargs="+", required=True)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--period-ps", type=int, default=16666,
                    help="the test clock (test/Makefile KEYER_CLK_PS)")
    ap.add_argument("--corner", required=True,
                    help="the SDF's corner, e.g. nom_slow_1p08V_125C: its header must say the same")
    a = ap.parse_args(argv)
    volts, degrees = corner_values(a.corner)
    pick = {"min": 0, "typ": 1, "max": 2}[a.pick]
    merge = max if a.merge == "max" else min

    outs = cell_outputs(a.cells)
    head, insts = parse_netlist(open(a.netlist).read())
    sdf_text = open(a.sdf).read()
    ic, io, ncell, io_type, unread = parse_sdf(sdf_text)
    header = sdf_header(sdf_text)

    # every connected bit: (inst, pin, bit) -> net token; drivers and loads per net
    driver, loads = {}, defaultdict(list)
    celltype = {}
    connected = set()                          # (inst, pin) with a net on some bit
    for cell, name, conns in insts:
        celltype[name] = cell
        o = outs.get(cell)
        assert o is not None, "no model for cell %s" % cell
        for pin, bits in conns:
            if any(not is_const(t) for t in bits):
                connected.add((name, pin))
            for j, t in enumerate(bits):
                if is_const(t):
                    continue
                bit = len(bits) - 1 - j if len(bits) > 1 or o.get(pin, 0) > 1 else None
                key = (name, pin, bit)
                if pin in o:
                    assert t not in driver, "net %s has two drivers" % t
                    driver[t] = key
                else:
                    loads[t].append(key)

    def pinname(pin, bit):
        return pin if bit is None else "%s[%d]" % (pin, bit)

    def val(tr):
        if tr is None:
            return None
        v = tr[pick]
        return None if v is None else v * a.scale

    # IOPATH delay per driven output bit
    io_delay = {}
    no_io = 0
    no_io_bad = defaultdict(int)               # cell type -> outputs of cells with inputs but no IOPATH
    has_input = {key[0] for ls in loads.values() for key in ls}
    for t, (name, pin, bit) in driver.items():
        arcs = io.get((name, pinname(pin, bit)), [])
        rs, fs = [], []
        for r, f in arcs:
            vr, vf = val(r), val(f)
            if not vr and not vf:
                continue                           # an all-zero or empty arc
            if vr is not None:
                rs.append(vr)
            if vf is not None:
                fs.append(vf)
        if not rs and not fs:
            no_io += 1
            if name in has_input:              # only a cell with no input (a tie cell) has no delay
                no_io_bad[celltype[name]] += 1
            io_delay[t] = (0.0, 0.0)
        else:
            io_delay[t] = (merge(rs) if rs else 0.0, merge(fs) if fs else 0.0)

    # every SDF IOPATH (instance, output) must name a netlist cell output:
    # one that drives a net, or one the netlist leaves unconnected (the
    # clkload cells, whose outputs drive nothing); anything else is a delay
    # the netlist does not get (red team 15 G2)
    driven = {(n, pinname(p, b)) for n, p, b in driver.values()}
    io_matched = io_open = 0
    io_unmatched = defaultdict(int)            # SDF cell type -> entries with no netlist output
    for (n, p) in io:
        if (n, p) in driven:
            io_matched += 1
        elif (n in celltype and p.split("[")[0] in outs[celltype[n]]
              and (n, p.split("[")[0]) not in connected):
            io_open += 1
        else:
            io_unmatched[io_type.get(n, "?")] += 1

    # INTERCONNECT delay per (driver net, load) and per output port
    ic_delay = {}
    for (si, sp), (di, dp), r, f in ic:
        ic_delay[((si, sp), (di, dp))] = (val(r) or 0.0, val(f) or 0.0)

    def src_key(t):
        """The SDF name of net t's driver: (inst, pin[bit]) or (None, port bit)."""
        if t in driver:
            n, p, b = driver[t]
            return (n, pinname(p, b))
        return (None, t)

    out_ports = {"%s[%d]" % (p, i) for p in TOP_OUT for i in range(8)}

    lines = ["`timescale 1ns/1ps",
             "// Written by test/sdf_delays.py from %s and %s (--pick %s --merge %s --scale %g)."
             % (a.netlist.split("/")[-1], a.sdf.split("/")[-1], a.pick, a.merge, a.scale)]
    body, wires, assigns = [], [], []

    def fmt(d):
        r, f = d
        if r == 0 and f == 0:
            return ""
        return "#(%.3f, %.3f) " % (r, f)

    newname = {}                               # (inst, pin, bit) -> replacement token
    stats = defaultdict(int)
    # drivers: the cell drives t$r; t (or t$d for a port) is t$r delayed by IOPATH
    for t, key in driver.items():
        raw = esc(t, "$r")
        newname[key] = raw
        wires.append(raw)
        if t in out_ports:
            d = esc(t, "$d")
            wires.append(d)
            assigns.append("assign %s%s = %s;" % (fmt(io_delay[t]), d, raw))
            stats["io"] += 1
        else:
            assigns.append("assign %s%s = %s;" % (fmt(io_delay[t]), ident(t), raw))
            stats["io"] += 1
    # loads
    ld_delay = {}
    for t, ls in loads.items():
        src = ident(t) if t not in out_ports else esc(t, "$d")
        sk = src_key(t)
        for k, key in enumerate(ls):
            n, p, b = key
            dk = (n, pinname(p, b))
            d = ic_delay.get((sk, dk))
            if d is None:
                stats["load_no_ic"] += 1
                d = (0.0, 0.0)
            else:
                stats["load_ic"] += 1
            ld_delay[key] = d
            ln = esc(t, "$l%d" % k)
            newname[key] = ln
            wires.append(ln)
            assigns.append("assign %s%s = %s;" % (fmt(d), ln, src))
    # top-level output ports
    for t in sorted(out_ports):
        if t not in driver:
            stats["port_undriven"] += 1
            continue
        d = ic_delay.get((src_key(t), (None, t)))
        if d is None:
            stats["port_no_ic"] += 1
            d = (0.0, 0.0)
        else:
            stats["port_ic"] += 1
        # t is assigned from t$d above only for non-ports; ports take the IC stage
        assigns.append("assign %s%s = %s;" % (fmt(d), t, esc(t, "$d")))

    for cell, name, conns in insts:
        o = outs[cell]
        parts = []
        for pin, bits in conns:
            nb = []
            for j, t in enumerate(bits):
                if is_const(t):
                    nb.append(t)
                    continue
                bit = len(bits) - 1 - j if len(bits) > 1 or o.get(pin, 0) > 1 else None
                nb.append(newname[(name, pin, bit)])
            expr = nb[0] if len(bits) == 1 and o.get(pin, 1) == 1 and len(nb) == 1 else "{" + ", ".join(nb) + "}"
            parts.append(".%s(%s)" % (pin, expr))
        nm = name + " " if name.startswith("\\") else name
        body.append(" %s %s (%s);" % (cell, nm, ", ".join(parts)))

    hdr = "\n".join(head)
    out = [lines[0], lines[1], hdr]
    out += [" wire %s;" % w for w in wires]
    out += [" " + s for s in assigns]
    out += body
    out.append("endmodule")
    open(a.out, "w").write("\n".join(out) + "\n")

    used_ic = stats["load_ic"] + stats["port_ic"]
    print("cells: %d instances, %d in the SDF; %d driven nets, %d with no IOPATH delay, "
          "%d of them on a cell with an input (only tie cells may have none)"
          % (len(insts), ncell, len(driver), no_io, sum(no_io_bad.values())))
    for c, k in sorted(no_io_bad.items(), key=lambda x: -x[1])[:8]:
        print("  no IOPATH delay on %d outputs of %s" % (k, c))
    print("IOPATH: %d (instance, output) entries in the SDF; %d matched to a netlist output, %d on outputs "
          "the netlist leaves unconnected (clkload cells), %d match no netlist instance or output"
          % (len(io), io_matched, io_open, sum(io_unmatched.values())))
    for c, k in sorted(io_unmatched.items(), key=lambda x: -x[1])[:8]:
        print("  IOPATH entries of %s matching no netlist output: %d" % (c, k))
    print("interconnects: %d in the SDF; %d to cell input pins, %d to output ports; "
          "%d cell input pins and %d output ports without one; not read: %d INTERCONNECT, %d IOPATH"
          % (len(ic), stats["load_ic"], stats["port_ic"], stats["load_no_ic"], stats["port_no_ic"],
             unread["INTERCONNECT"], unread["IOPATH"]))
    print("SDF header: VOLTAGE %s, TEMPERATURE %s, TIMESCALE %s; corner %s"
          % (header["VOLTAGE"], header["TEMPERATURE"], header["TIMESCALE"], a.corner))
    unmatched = len(ic) - used_ic
    print("SDF interconnects not matched to a netlist pin: %d" % unmatched)
    port_d = {t: ic_delay.get((src_key(t), (None, t)), (0.0, 0.0)) for t in out_ports if t in driver}
    i_max, o_max, rr_max, rr_min = paths(insts, outs, driver, loads, io_delay, ld_delay, port_d, out_ports)
    # tb.v (GL_TIMING) clocks the DUT on the test clock delayed by `shift`:
    # an input pad path has `shift`, an output pad path period - shift.
    # Split the period so both keep the same margin.
    period = a.period_ps / 1000.0
    shift = (period + i_max - o_max) / 2
    margin = shift - i_max
    print("clock %.3f ns: the DUT clock is the test clock delayed by %.3f ns; input and output pad "
          "paths keep %.3f ns, register paths %.3f ns (setup) and %.3f ns (hold)"
          % (period, shift, margin, period - rr_max, rr_min))
    with open(a.out) as f:
        text = f.read()
    with open(a.out, "w") as f:
        f.write("`define KEYER_DUT_CLK_DELAY %.3f\n" % shift + text)
    bad = []
    for k, n in unread.items():
        if n:
            bad.append("%d SDF %s entries are in a form this script does not read" % (n, k))
    if stats["load_no_ic"] or stats["port_no_ic"]:
        bad.append("%d cell input pins and %d output ports have no INTERCONNECT entry"
                   % (stats["load_no_ic"], stats["port_no_ic"]))
    wrong_type = sum(1 for n, c in io_type.items() if n in celltype and celltype[n] != c)
    if wrong_type:
        bad.append("%d CELL entries give another cell type than the netlist" % wrong_type)
    if (not header["VOLTAGE"] or not header["TEMPERATURE"] or set(header["VOLTAGE"]) != {volts}
            or set(header["TEMPERATURE"]) != {degrees} or header["TIMESCALE"] != "1ns"):
        bad.append("the SDF's header is not corner %s's (%g V, %g C) in ns" % (a.corner, volts, degrees))
    if unmatched:
        bad.append("%d SDF interconnects match no netlist pin" % unmatched)
    if io_unmatched:
        bad.append("%d SDF IOPATH entries match no netlist output" % sum(io_unmatched.values()))
    if no_io_bad:
        bad.append("%d outputs of cells with inputs have no IOPATH delay" % sum(no_io_bad.values()))
    if margin <= 0 or rr_max >= period or rr_min <= 0:
        bad.append("a path does not fit the clock")
    for b in bad:
        print("FAIL: %s" % b)
    return 1 if bad else 0


SEQ = ("sg13cmos5l_df", "sg13cmos5l_sdf", "sg13cmos5l_dlh", "sg13cmos5l_dll", "RM_IHPSG13")   # not dlygate
CLK_PINS = ("CLK", "A_CLK", "GATE", "GATE_N")


def paths(insts, outs, driver, loads, io_delay, ld_delay, port_d, out_ports):
    """The longest and shortest paths of the delays just written, as the
    simulation sees them (rise and fall merged: the larger for the longest
    paths, the smaller for the shortest; no setup or hold time): from the
    clock pad to each register's clock pin, input pad to register, register
    to output pad, register to register. Printed so a run shows the margin
    each kind of path has in tb.v's clocking (GL_TIMING)."""
    pins = defaultdict(list)                   # inst -> [(pin, bit, net)]
    for t, key in driver.items():
        pins[key[0]].append((key[1], key[2], t, True))
    for t, ls in loads.items():
        for key in ls:
            pins[key[0]].append((key[1], key[2], t, False))
    cell = {name: c for c, name, _ in insts}
    seq = {n for n, c in cell.items() if c.startswith(SEQ)}
    # combinational fan-in of each driven net
    fanin = {}
    for n, ps in pins.items():
        if n in seq:
            continue
        ins = [(t, (n, p, b)) for p, b, t, isout in ps if not isout]
        for p, b, t, isout in ps:
            if isout:
                fanin[t] = ins
    import functools
    sys.setrecursionlimit(100000)

    def arrival(sources, pick):
        """Arrival time at every net reached from `sources` {net: time}
        through combinational cells only; pick is max or min."""
        memo = dict(sources)

        def arr(t):
            if t in memo:
                return memo[t]
            memo[t] = None                      # a loop or an unreached net
            got = []
            for u, key in fanin.get(t, ()):
                a = arr(u)
                if a is not None:
                    got.append(a + pick(ld_delay.get(key, (0.0, 0.0))))
            v = pick(got) + pick(io_delay[t]) if got else None
            memo[t] = v
            return v
        return arr

    def seq_pins(n):
        clk = [t for p, b, t, o in pins[n] if not o and p in CLK_PINS]
        data = [(t, (n, p, b)) for p, b, t, o in pins[n] if not o and p not in CLK_PINS]
        q = [t for p, b, t, o in pins[n] if o]
        return clk, data, q

    res = {}
    for name, pick in (("max", max), ("min", min)):
        ck = arrival({"clk": 0.0}, pick)
        clk_at = {}
        for n in seq:
            c, d, q = seq_pins(n)
            assert len(c) == 1, n
            k = [key for p, b, t, o in pins[n] if not o and p in CLK_PINS for key in [(n, p, b)]][0]
            clk_at[n] = ck(c[0]) + pick(ld_delay.get(k, (0.0, 0.0)))
        launch = {}
        for n in seq:
            for t in seq_pins(n)[2]:
                launch[t] = clk_at[n] + pick(io_delay[t])
        data_in = {"%s[%d]" % (p, i): 0.0 for p in ("ui_in", "uio_in") for i in range(8)}
        data_in.update({"rst_n": 0.0, "ena": 0.0})
        fr_in, fr_reg = arrival(data_in, pick), arrival(launch, pick)
        in_reg, reg_reg = [], []
        for n in seq:
            for t, key in seq_pins(n)[1]:
                ld = pick(ld_delay.get(key, (0.0, 0.0)))
                a = fr_in(t)
                if a is not None:
                    in_reg.append((a + ld - clk_at[n], n, t))
                a = fr_reg(t)
                if a is not None:
                    reg_reg.append((a + ld - clk_at[n], n, t))
        reg_out = []
        for t in out_ports:
            if t in driver:
                a = fr_reg(t)
                if a is not None:
                    reg_out.append((a + pick(port_d[t]), None, t))
        res[name] = (clk_at, in_reg, reg_reg, reg_out)
    clk_max, in_max, rr_max, out_max = res["max"]
    clk_min, in_min, rr_min, out_min = res["min"]
    pr = lambda what, v: print("  %-50s %7.3f ns  (net %s)" % (what, v[0], v[2].strip()))
    print("paths in these delays (ns; a register's data-pin time is relative to its own clock pin):")
    print("  clock pad to register clock pins: %.3f to %.3f ns" % (min(clk_min.values()), max(clk_max.values())))
    pr("longest input pad to register", max(in_max))
    pr("longest register to output pad", max(out_max))
    pr("longest register to register", max(rr_max))
    pr("shortest register to register (hold side)", min(rr_min))
    return max(in_max)[0], max(out_max)[0], max(rr_max)[0], min(rr_min)[0]



if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
