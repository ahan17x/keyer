#!/usr/bin/env python3
"""Pair the flops of the RTL (gold) and the netlist (gate) and cut both
designs at their flops and SRAM macros (the middle step of run.sh).

    python3 -I formal/lec/lec.py GOLD_JSON GATE_JSON OUTDIR

Both JSON files are one flattened module each, from Yosys after `techmap`
(single-bit gates and `$_DFF_*` flops; run.sh writes them). Writes
OUTDIR/gold_cut.json and OUTDIR/gate_cut.json: the same two designs with
every flop and macro instance removed, and in their place ports with the
same names on both sides:

  q:NAME (input)      the flop's output
  d:NAME (output)     its data input
  c:NAME (output)     its rising-edge clock (the clock pin, inverted for a
                      falling-edge flop)
  r:NAME (output)     its active-high asynchronous reset (constant 0 for a
                      flop without one)
  m:INST:PORT[i]      each macro pin bit: an input where the macro drives
                      the logic, an output where the logic drives the macro
  k:NAME (output)     the obligation of a flop that only the RTL has (below)

so that "every output port is equal for all values of the input ports" is
the statement that, from paired states, both designs load the same next
state, clock and reset every flop alike, drive the macros and the pads
alike. run.sh then proves that with Yosys.

Pairing, in this order (each step is reported with its count):
  1. by name: a gate flop is paired with the gold flop whose output net
     has a name in common with its own (any RTL name of the net: Yosys
     keeps the names of every wire the net passes through, on both sides).
     A name that leads to two flops is an error, not a pairing.
  2. by function: flops still unpaired on both sides (in this design the
     read-address registers Yosys adds to each FIFO memory, which have no
     name in either netlist) are paired when their next-state functions,
     simulated on 256 random states of the paired flops, inputs and macro
     outputs, are equal and unique. A wrong pairing cannot pass: the proof
     then fails.
  3. what synthesis removed: a gold flop left over is accepted only as
     - constant: with its output at c, its data input is c on all 256
       states, and it has no asynchronous reset to the other value; its
       output is replaced by c and k:NAME = its data input must then
       equal c (proved), or
     - duplicate of a paired gold flop F: same simulated data input and
       the same clock and reset (nets, polarities, reset value); its
       output is replaced by F's and k:NAME = its data input must equal
       the gate flop paired with F's data input (proved).
     Both hold once the flop has been loaded (the first clock edge after
     reset, for a flop with a reset): synthesis (opt_dff, opt_merge)
     removed such flops for that reason.
Before pairing, each side is refused (exit 1, "REJECTED (multiply driven
net)" or "REJECTED (undriven net)") if a bit has two drivers (two cell
outputs, or a cell output on an input port) or a bit some cell or output
port reads has none: the proof sees one driver per bit and reads an
undriven bit as x, a don't care (QA red team 14; run.sh's Yosys `check`
refuses the same first). It is refused too if a pin is the constant z
("floating net"; x as well in the netlist) or a net has an initial value
(QA red team 19).
Any flop of either side left after step 3 fails the check (exit 1), as
does a macro instance missing on one side, or a flop type other than a
plain D flop with optional asynchronous set/reset.
Exit 0 with the cut designs written; 1 on any unpaired flop; 2 on errors.
"""
import json
import os
import random
import re
import sys
from collections import defaultdict

TOP = "tt_um_ahan17x_keyer"
NSIG = 256
MASK = (1 << NSIG) - 1
FF_RE = re.compile(r"^\$_DFF_([NP])_$|^\$_DFF_([NP])([NP])([01])_$")


class Design:
    def __init__(self, path, side):
        self.side = side
        data = json.load(open(path))
        mods = data["modules"]
        if TOP not in mods:
            raise SystemExit(f"lec.py: no module {TOP} in {path}")
        self.m = mods[TOP]
        self.cells = self.m["cells"]
        self.names = defaultdict(set)      # bit -> public names of that bit
        for n, w in self.m["netnames"].items():
            if w.get("hide_name"):
                continue
            bits = w["bits"]
            off = w.get("offset", 0)
            upto = w.get("upto", 0)
            nb = len(bits)
            for i, b in enumerate(bits):
                if isinstance(b, str):
                    continue
                idx = off + (nb - 1 - i if upto else i)
                if nb == 1:
                    self.names[b].add(n)
                self.names[b].add(f"{n}[{idx}]")
        self.ffs = {}        # cell name -> dict(q, d, c, r, clkpol, rpol, rval)
        self.macros = {}     # cell name -> cell
        self.bad = []
        self.driver = {}     # bit -> (cell name, output port)
        self.inputs = {}
        for p, d in self.m["ports"].items():
            if d["direction"] == "input":
                for i, b in enumerate(d["bits"]):
                    self.inputs[b] = f"{p}[{i}]"
        multi = defaultdict(list)    # bit -> every driver beyond the first

        def drive(b, who):
            if isinstance(b, str):
                return
            if b in self.driver or b in self.inputs:
                multi[b].append(who)
            else:
                self.driver[b] = who
        for cn, c in self.cells.items():
            t = c["type"]
            conn = c["connections"]
            if t.startswith("$_DFF") or t.startswith("$_SDFF") or t.startswith("$_DLATCH") \
                    or t.startswith("$_ALDFF") or t.startswith("$_DFFSR") or t.startswith("$_SR_"):
                mm = FF_RE.match(t)
                if not mm:
                    self.bad.append(f"{side}: flop {cn} has type {t} (not a D flop with "
                                    "optional asynchronous reset)")
                    continue
                if mm.group(1):
                    ff = dict(clkpol=mm.group(1), rpol=None, rval=None, r=None)
                else:
                    ff = dict(clkpol=mm.group(2), rpol=mm.group(3), rval=int(mm.group(4)),
                              r=conn["R"][0])
                ff.update(q=conn["Q"][0], d=conn["D"][0], c=conn["C"][0])
                self.ffs[cn] = ff
                drive(conn["Q"][0], (cn, "Q"))
            elif t.startswith("$_"):
                drive(conn["Y"][0], (cn, "Y"))
            elif t.startswith("$"):
                self.bad.append(f"{side}: cell {cn} has coarse type {t} (techmap missed it)")
            else:
                self.macros[cn] = c
                for p, bits in conn.items():
                    if c["port_directions"][p] == "output":
                        for i, b in enumerate(bits):
                            drive(b, (cn, f"{p}[{i}]"))
        # Structure (QA red team 14, docs/QA.md P2): the proof sees one
        # driver per bit and reads an undriven bit as x, a don't care, so a
        # short (two outputs on one net) or a net with no driver would pass.
        for b in sorted(multi):
            first = ("input port " + self.inputs[b]) if b in self.inputs else \
                "{} {}".format(*self.driver[b])
            others = ", ".join(f"{cn} {p}" for cn, p in multi[b])
            self.bad.append(f"REJECTED (multiply driven net): {side}: {self.label(b)} is driven "
                            f"by {first} and by {others}")
        # z anywhere, or x in the netlist: equiv_simple reads z as 0, and an x
        # in the netlist as a don't care (QA red team 19)
        for cn, c in list(self.cells.items()) + [("the top's ports", {"connections": {
                p: d["bits"] for p, d in self.m["ports"].items()}})]:
            for p, bits in c["connections"].items():
                for i, b in enumerate(bits):
                    if isinstance(b, str) and (b == "z" or b == "x" and side == "gate"):
                        self.bad.append(f"REJECTED (floating net): {side}: {cn} {p}[{i}] is the "
                                        f"constant {b}")
        for n, w in self.m["netnames"].items():
            if "init" in w.get("attributes", {}):
                self.bad.append(f"REJECTED (initial value): {side}: net {n} has one; the chip's "
                                "flops power up at either value, and the proof does not read it")
        used = set()
        for cn, c in self.cells.items():
            for p, bits in c["connections"].items():
                dirn = c.get("port_directions", {}).get(p)
                if dirn == "input" or (dirn is None and p not in ("Y", "Q")):
                    used.update(b for b in bits if not isinstance(b, str))
        for p, d in self.m["ports"].items():
            if d["direction"] != "input":
                used.update(b for b in d["bits"] if not isinstance(b, str))
        for b in sorted(used - set(self.driver) - set(self.inputs)):
            self.bad.append(f"REJECTED (undriven net): {side}: {self.label(b)} is used but "
                            "has no driver (the proof would read it as x, a don't care)")

    def label(self, b):
        nm = sorted(self.names.get(b, ()), key=lambda s: (s.count("."), len(s), s))
        return f"net {', '.join(nm[:3])}" if nm else f"bit {b}"

    def eval(self, bits, src):
        """Values (NSIG-bit ints) of the given bits; src maps source bits
        (inputs, flop outputs, macro outputs) to values."""
        val = dict(src)
        for b in bits:
            if b in val or isinstance(b, str):
                continue
            stack = [b]
            while stack:
                x = stack[-1]
                if x in val:
                    stack.pop()
                    continue
                drv = self.driver.get(x)
                if drv is None or drv[1] != "Y":
                    val[x] = 0              # undriven (or a source not given)
                    stack.pop()
                    continue
                c = self.cells[drv[0]]
                ins = [c["connections"][p][0] for p in ("A", "B", "C", "D", "S")
                       if p in c["connections"]]
                need = [i for i in ins if not isinstance(i, str) and i not in val]
                if need:
                    stack.extend(need)
                    continue
                stack.pop()
                val[x] = self.gate(c, val)
        return val

    @staticmethod
    def gate(c, val):
        def g(p):
            b = c["connections"][p][0]
            if isinstance(b, str):
                return MASK if b == "1" else 0
            return val[b]
        t = c["type"]
        if t == "$_NOT_":
            return ~g("A") & MASK
        if t == "$_BUF_":
            return g("A")
        if t == "$_AND_":
            return g("A") & g("B")
        if t == "$_OR_":
            return g("A") | g("B")
        if t == "$_XOR_":
            return g("A") ^ g("B")
        if t == "$_XNOR_":
            return ~(g("A") ^ g("B")) & MASK
        if t == "$_NAND_":
            return ~(g("A") & g("B")) & MASK
        if t == "$_NOR_":
            return ~(g("A") | g("B")) & MASK
        if t == "$_ANDNOT_":
            return g("A") & ~g("B") & MASK
        if t == "$_ORNOT_":
            return (g("A") | ~g("B")) & MASK
        if t == "$_MUX_":
            s = g("S")
            return (g("B") & s) | (g("A") & ~s & MASK)
        if t == "$_NMUX_":
            s = g("S")
            return ~((g("B") & s) | (g("A") & ~s)) & MASK
        raise SystemExit(f"lec.py: cannot simulate cell type {t}")


def rnd(rng):
    return rng.getrandbits(NSIG)


def main(argv):
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    gold, gate = Design(argv[1], "gold"), Design(argv[2], "gate")
    out = argv[3]
    errors = gold.bad + gate.bad
    if errors:
        for e in errors[:40]:
            print("lec.py: " + e)
        return 1
    print(f"flops: gold {len(gold.ffs)}, gate {len(gate.ffs)}; "
          f"macros: gold {len(gold.macros)}, gate {len(gate.macros)}")

    # macros by instance name
    fail = False
    for cn in sorted(set(gold.macros) ^ set(gate.macros)):
        side = "gold" if cn in gold.macros else "gate"
        print(f"UNPAIRED macro {cn} (only in {side})")
        fail = True
    for cn in sorted(set(gold.macros) & set(gate.macros)):
        if gold.macros[cn]["type"] != gate.macros[cn]["type"]:
            print(f"MACRO TYPE {cn}: gold {gold.macros[cn]['type']}, gate {gate.macros[cn]['type']}")
            fail = True

    # 1. by name
    idx = defaultdict(set)
    for cn, ff in gold.ffs.items():
        for n in gold.names.get(ff["q"], ()):
            idx[n].add(cn)
    pair = {}          # gate cell -> gold cell
    for cn, ff in gate.ffs.items():
        cands = set()
        for n in gate.names.get(ff["q"], ()):
            cands |= idx.get(n, set())
        if len(cands) == 1:
            pair[cn] = next(iter(cands))
        elif len(cands) > 1:
            print(f"AMBIGUOUS gate flop {cn} ({sorted(gate.names[ff['q']])[:3]}): "
                  f"gold {sorted(cands)[:4]}")
            fail = True
    back = defaultdict(list)
    for h, g in pair.items():
        back[g].append(h)
    for g, hs in back.items():
        if len(hs) > 1:
            print(f"TWO gate flops {hs[:4]} have gold flop {g}'s name")
            fail = True
    n_name = len(pair)
    print(f"1. paired by name: {n_name}")

    canon = {}
    for h, g in pair.items():
        common = gold.names[gold.ffs[g]["q"]] & gate.names[gate.ffs[h]["q"]]
        canon[g] = min(common, key=lambda s: (s.count("."), len(s), s))

    # shared random sources
    rng = random.Random(20261223)
    src_name = {}
    def sources(d, side_pairs, unpaired_val):
        s = {}
        for b, n in d.inputs.items():
            s[b] = src_name.setdefault("i:" + n, rnd(rng))
        for cn, c in d.macros.items():
            for p, bits in c["connections"].items():
                if c["port_directions"][p] == "output":
                    for i, b in enumerate(bits):
                        s[b] = src_name.setdefault(f"m:{cn}:{p}[{i}]", rnd(rng))
        for cn, ff in d.ffs.items():
            key = side_pairs.get(cn)
            s[ff["q"]] = src_name.setdefault("q:" + key, rnd(rng)) if key else unpaired_val(cn)
        return s

    # 2. by function
    n_func = 0
    while True:
        gold_key = {g: canon[g] for g in canon}
        gate_key = {h: canon[g] for h, g in pair.items()}
        ug = [g for g in gold.ffs if g not in canon]
        uh = [h for h in gate.ffs if h not in pair]
        if not ug or not uh:
            break
        vg = gold.eval([gold.ffs[g]["d"] for g in ug], sources(gold, gold_key, lambda c: 0))
        vh = gate.eval([gate.ffs[h]["d"] for h in uh], sources(gate, gate_key, lambda c: 0))
        sig = lambda v, b: (MASK if b == "1" else 0) if isinstance(b, str) else v[b]
        bg = defaultdict(list)
        for g in ug:
            bg[sig(vg, gold.ffs[g]["d"])].append(g)
        bh = defaultdict(list)
        for h in uh:
            bh[sig(vh, gate.ffs[h]["d"])].append(h)
        new = 0
        for s, hs in bh.items():
            gs = bg.get(s, [])
            if len(hs) == 1 and len(gs) == 1 and s not in (0, MASK):
                pair[hs[0]] = gs[0]
                nm = sorted(gold.names.get(gold.ffs[gs[0]]["q"], ()))
                canon[gs[0]] = nm[0] if nm else "cell:" + gs[0].replace(" ", "_")
                new += 1
        n_func += new
        if not new:
            break
    print(f"2. paired by function (no name in common): {n_func}")

    # 3. gold flops synthesis removed
    gold_key = {g: canon[g] for g in canon}
    removed_const, removed_dup = {}, {}
    const = lambda c: MASK if c else 0
    dval = lambda v, b: (MASK if b == "1" else 0) if isinstance(b, str) else v[b]

    def ctl(ff):
        return (ff["c"], ff["clkpol"], ff["r"], ff["rpol"], ff["rval"])

    def base():
        """random sources, with the removals found so far applied"""
        s = sources(gold, gold_key, lambda cn: rnd(rng))
        for g, c in removed_const.items():
            s[gold.ffs[g]["q"]] = const(c)
        for g, f in removed_dup.items():
            s[gold.ffs[g]["q"]] = s[gold.ffs[f]["q"]]
        return s

    while True:
        progress = False
        # duplicates: the same data input as a paired flop
        ug = [g for g in gold.ffs if g not in canon and g not in removed_const
              and g not in removed_dup]
        if not ug:
            break
        v = gold.eval([gold.ffs[g]["d"] for g in list(canon) + ug], base())
        pd = {}
        for g in sorted(canon):
            pd.setdefault(dval(v, gold.ffs[g]["d"]), []).append(g)
        for g in ug:
            # a duplicate must also be clocked and reset as the flop it
            # duplicates (same nets, polarities and reset value): its k:
            # obligation compares only the data input (QA red team 14, gap 5)
            cands = [f for f in pd.get(dval(v, gold.ffs[g]["d"]), ())
                     if ctl(gold.ffs[f]) == ctl(gold.ffs[g])]
            if cands:
                removed_dup[g] = cands[0]
                progress = True
        # constants: the largest set that holds its values together (each
        # flop's data input equals its constant while all of them hold theirs)
        for c in (0, 1):
            cand = {g for g in gold.ffs if g not in canon and g not in removed_const
                    and g not in removed_dup and gold.ffs[g]["rval"] in (None, c)}
            while cand:
                s = base()
                for g in cand:
                    s[gold.ffs[g]["q"]] = const(c)
                v = gold.eval([gold.ffs[g]["d"] for g in cand], s)
                drop = {g for g in cand if dval(v, gold.ffs[g]["d"]) != const(c)}
                if not drop:
                    break
                cand -= drop
            for g in cand:
                removed_const[g] = c
                progress = True
        if not progress:
            break
    print(f"3. gold flops synthesis removed: {len(removed_const)} constant "
          f"({sum(1 for v in removed_const.values() if v == 0)} at 0, "
          f"{sum(1 for v in removed_const.values() if v == 1)} at 1), "
          f"{len(removed_dup)} duplicates of a paired flop")

    left_gold = [g for g in gold.ffs if g not in canon and g not in removed_const
                 and g not in removed_dup]
    left_gate = [h for h in gate.ffs if h not in pair]
    gname = lambda d, cn: sorted(d.names.get(d.ffs[cn]["q"], ()) or {cn})[0]
    for g in sorted(left_gold, key=lambda x: gname(gold, x)):
        print(f"UNPAIRED gold flop {gname(gold, g)}")
    for h in sorted(left_gate, key=lambda x: gname(gate, x)):
        print(f"UNPAIRED gate flop {gname(gate, h)} (cell {h})")
    paired = len(pair)
    print(f"paired {paired} flops: gold {paired} of {len(gold.ffs)} "
          f"(+{len(removed_const) + len(removed_dup)} removed by synthesis, each proved below), "
          f"gate {paired} of {len(gate.ffs)}; unpaired gold {len(left_gold)}, gate {len(left_gate)}")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "pairs.txt"), "w") as f:
        for h, g in sorted(pair.items(), key=lambda x: canon[x[1]]):
            f.write(f"{canon[g]}\t{gname(gate, h)}\n")
        for g, c in sorted(removed_const.items(), key=lambda x: gname(gold, x[0])):
            f.write(f"{gname(gold, g)}\tconstant {c}\n")
        for g, r in sorted(removed_dup.items(), key=lambda x: gname(gold, x[0])):
            f.write(f"{gname(gold, g)}\tduplicate of {canon[r]}\n")
    if left_gold or left_gate or fail:
        return 1

    # cut both designs
    gate_of = {g: h for h, g in pair.items()}
    obligations = {}
    for g, c in removed_const.items():
        obligations[g] = ("const", c, gname(gold, g))
    for g, r in removed_dup.items():
        obligations[g] = ("dup", r, gname(gold, g))
    cut(gold, {g: canon[g] for g in canon}, obligations, None, os.path.join(out, "gold_cut.json"))
    cut(gate, {h: canon[g] for h, g in pair.items()}, obligations, gate_of,
        os.path.join(out, "gate_cut.json"))
    return 0


def cut(d, key, obligations, gate_of, path):
    m = d.m
    nxt = [max([b for c in m["cells"].values() for bits in c["connections"].values()
                for b in bits if not isinstance(b, str)] + [0]) + 1]
    def newbit():
        nxt[0] += 1
        return nxt[0]
    cells = {}
    ports = {p: v for p, v in m["ports"].items()}
    subst = {}       # gold only: bit -> replacement (constant or other bit)
    if gate_of is None:
        for g, (kind, arg, _) in obligations.items():
            subst[d.ffs[g]["q"]] = ("1" if arg else "0") if kind == "const" else d.ffs[arg]["q"]
    def s(b):
        while b in subst:
            b = subst[b]
        return b
    def out_bit(b, name):
        """an output port carrying bit b (a constant gets a buffer)"""
        if isinstance(b, str):
            nb = newbit()
            cells["lec_const_" + name] = {"type": "$_BUF_", "connections": {"A": [b], "Y": [nb]},
                                          "port_directions": {"A": "input", "Y": "output"}}
            b = nb
        ports[name] = {"direction": "output", "bits": [b]}
    def inv(b, name):
        nb = newbit()
        cells["lec_inv_" + name] = {"type": "$_NOT_", "connections": {"A": [b], "Y": [nb]},
                                    "port_directions": {"A": "input", "Y": "output"}}
        return nb
    removed = set()
    for cn, ff in d.ffs.items():
        removed.add(cn)
        if cn not in key:
            continue           # a gold flop removed by synthesis: its obligation below
        k = key[cn]
        ports["q:" + k] = {"direction": "input", "bits": [ff["q"]]}
        out_bit(s(ff["d"]), "d:" + k)
        cb = s(ff["c"])
        out_bit(cb if ff["clkpol"] == "P" or isinstance(cb, str) else inv(cb, "c:" + k), "c:" + k)
        if ff["r"] is None:
            out_bit("0", "r:" + k)
        else:
            rb = s(ff["r"])
            out_bit(rb if ff["rpol"] == "P" else inv(rb, "r:" + k), "r:" + k)
    for g, (kind, arg, label) in obligations.items():
        name = "k:" + label
        if gate_of is None:
            out_bit(s(d.ffs[g]["d"]), name)
        elif kind == "const":
            out_bit("1" if arg else "0", name)
        else:
            out_bit(d.ffs[gate_of[arg]]["d"], name)
    for cn, c in d.macros.items():
        removed.add(cn)
        for p, bits in c["connections"].items():
            for i, b in enumerate(bits):
                name = f"m:{cn}:{p}[{i}]"
                if c["port_directions"][p] == "output":
                    ports[name] = {"direction": "input", "bits": [b]}
                else:
                    out_bit(s(b), name)
    for cn, c in d.cells.items():
        if cn in removed:
            continue
        if subst:
            c = dict(c)
            c["connections"] = {p: [s(b) for b in bits] for p, bits in c["connections"].items()}
        cells[cn] = c
    if subst:
        for p, v in list(ports.items()):
            if v["direction"] == "output" and not p.startswith(("d:", "c:", "r:", "k:", "m:")):
                ports[p] = {"direction": "output", "bits": [s(b) for b in v["bits"]]}
    # Every input bit (pads, flop outputs, macro outputs) enters the logic
    # through (in === 1): the logic sees only 0 and 1. The proof models
    # undefined values (equiv_simple -undef) so that the RTL's x is a don't
    # care, as synthesis read it; without this an x on an input would count
    # as a difference wherever the two netlists propagate x differently.
    defd = {}
    one = "0" * 31 + "1"
    for p, v in ports.items():
        if v["direction"] != "input":
            continue
        for b in v["bits"]:
            if isinstance(b, str) or b in defd:
                continue
            nb = newbit()
            defd[b] = nb
            cells[f"lec_def_{d.side}_{nb}"] = {
                "type": "$eqx",
                "parameters": {"A_SIGNED": "0" * 32, "B_SIGNED": "0" * 32,
                               "A_WIDTH": one, "B_WIDTH": one, "Y_WIDTH": one},
                "connections": {"A": [b], "B": ["1"], "Y": [nb]},
                "port_directions": {"A": "input", "B": "input", "Y": "output"}}
    for cn, c in list(cells.items()):
        if cn.startswith("lec_def_"):
            continue
        conn = c["connections"]
        if any(b in defd for bits in conn.values() for b in bits if not isinstance(b, str)):
            c = dict(c)
            c["connections"] = {p: [defd.get(b, b) if not isinstance(b, str) else b for b in bits]
                                for p, bits in conn.items()}
            cells[cn] = c
    for p, v in list(ports.items()):
        if v["direction"] == "output":
            ports[p] = {"direction": "output",
                        "bits": [defd.get(b, b) if not isinstance(b, str) else b
                                 for b in v["bits"]]}
    mod = {"ports": ports, "cells": cells, "netnames": {}}
    json.dump({"modules": {d.side: mod}}, open(path, "w"))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
