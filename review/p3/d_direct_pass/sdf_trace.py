#!/usr/bin/env python3
"""review/p3/d_direct_pass/sdf_trace.py RUN

Reads the three post-layout SDF files of a LibreLane run (RUN = .../runs/wokwi,
step 58-openroad-stapostpnr: cell and wire delays after extraction, one file
per corner) and traces today's pass-through of the crossbar, pin by pin:

    input pad pin --(d_in)--> xs1 flop --(d_ff)--> xs flop --(d_out)--> output pad pin

d_in  : port ui_in[i] / uio_in[i] to the D pin of the crossbar's first
        synchroniser flop (input buffers and wire)
d_out : the Q pin of the second synchroniser flop to every pad it can reach
        combinationally (the 16:1 source mux, the XOR, the pass mux, output
        buffers and wire): the logic a direct path would also need
The crossbar's flops are found by structure, since the flattened netlist has
no names: a flop whose D is reached combinationally from the port (A), whose
Q reaches combinationally the D of a flop (B) whose Q reaches a top-level
output combinationally. The tiles' synchronisers fail the last test. d_in
and d_ff include the AND gate of the synchronous reset in front of each flop,
which a direct path would not have.

Prints, per corner: d_in per input pin, d_out min/max per input pin over the
14 output pads, the clock-to-Q of B, and the estimate for a direct path
d_in + d_out (+ MUX for the one mux a bypass adds; default 0.25 ns slow,
scaled by corner). Rise and fall are both traced; "min" is the smaller of
the two fastest, "max" the larger of the two slowest. No derating.
"""
import collections
import re
import sys

CORNERS = ["nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C"]
SEQ = re.compile(r"dfr|dfb|sdf|dlh|dll|dlygate_never|RM_IHP")
BUF = re.compile(r"sg13cmos5l_(buf|dlygate)")
TRI = re.compile(r"\(([-\d.]*):([-\d.]*):([-\d.]*)\)")


def triple(s):
    m = TRI.findall(s)
    vals = []
    for t in m:
        if t[0] == "" and t[2] == "":
            continue
        vals.append((float(t[0] or t[2]), float(t[2] or t[0])))
    if not vals:
        return None
    return min(v[0] for v in vals), max(v[1] for v in vals)


def load(path):
    wires = collections.defaultdict(list)      # pin -> [(pin, dmin, dmax)]
    arcs = collections.defaultdict(list)       # inst.pin -> [(inst.pin, dmin, dmax)]
    ctype = {}
    inst = None
    ct = None
    with open(path) as f:
        for line in f:
            s = line.strip()
            if s.startswith("(CELLTYPE"):
                ct = s.split('"')[1]
            elif s.startswith("(INSTANCE"):
                inst = s[len("(INSTANCE"):].strip(" )")
                if inst:
                    ctype[inst] = ct
            elif s.startswith("(INTERCONNECT"):
                p = s.split()
                d = triple(s)
                if d:
                    wires[p[1]].append((p[2], d[0], d[1]))
            elif "(IOPATH" in s and inst:
                p = s[s.index("(IOPATH"):].split()
                d = triple(s)
                if d:
                    a = p[1]
                    if a.startswith("("):       # (posedge CLK)
                        a = p[2].rstrip(")")
                        z = p[3]
                    else:
                        z = p[2]
                    arcs[inst + "." + a].append((inst + "." + z, d[0], d[1]))
    return wires, arcs, ctype


def trace(start, wires, arcs, ctype, through_seq_clk=False):
    """Min and max combinational arrival at every pin reachable from pin `start`.
    Returns {pin: (min, max, buffers_only)}; stops at sequential cells."""
    arr = {start: (0.0, 0.0, True)}
    work = collections.deque([start])
    while work:
        p = work.popleft()
        a0, a1, bo = arr[p]
        nxt = [(q, d0, d1, bo) for q, d0, d1 in wires.get(p, ())]
        if "." in p:
            i = p.rsplit(".", 1)[0]
            t = ctype.get(i, "")
            if not SEQ.search(t):
                nxt += [(q, d0, d1, bo and bool(BUF.search(t))) for q, d0, d1 in arcs.get(p, ())]
        for q, d0, d1, b in nxt:
            n = (a0 + d0, a1 + d1, b)
            o = arr.get(q)
            if o is None or n[0] < o[0] - 1e-9 or n[1] > o[1] + 1e-9 or (b and not o[2]):
                arr[q] = (min(n[0], o[0]) if o else n[0], max(n[1], o[1]) if o else n[1], b or (o[2] if o else False))
                work.append(q)
    return arr


def is_seq_d(pin, ctype):
    if "." not in pin:
        return False
    i, p = pin.rsplit(".", 1)
    return bool(SEQ.search(ctype.get(i, ""))) and p == "D"


def main():
    run = sys.argv[1]
    mux_slow = float(sys.argv[2]) if len(sys.argv) > 2 else 0.25
    scale = {"nom_fast_1p32V_m40C": 0.40, "nom_typ_1p20V_25C": 0.62, "nom_slow_1p08V_125C": 1.0}
    ins = ["uio_in[%d]" % i for i in range(8)] + ["ui_in[%d]" % i for i in range(8)]
    summary = {}
    matrix = {}
    for c in CORNERS:
        wires, arcs, ctype = load("%s/58-openroad-stapostpnr/%s/tt_um_ahan17x_keyer__%s.sdf" % (run, c, c))
        print("== %s" % c)
        print("%-10s %13s %13s %8s %15s %5s %19s" % ("input pin", "d_in min/max", "d_ff min/max", "clk->Q", "d_out min/max", "pads", "direct min/max"))
        tot = []
        for port in ins:
            a = trace(port, wires, arcs, ctype)
            found = None
            for pin, (d0, d1, bo) in a.items():
                if not is_seq_d(pin, ctype):
                    continue
                fa = pin.rsplit(".", 1)[0]
                b = trace(fa + ".Q", wires, arcs, ctype)
                for pin2, (e0, e1, bo2) in b.items():
                    if not is_seq_d(pin2, ctype):
                        continue
                    fb = pin2.rsplit(".", 1)[0]
                    o = trace(fb + ".Q", wires, arcs, ctype)
                    outs = {p: v for p, v in o.items() if re.match(r"(uo_out|uio_out)\[\d\]$", p)}
                    if outs:
                        found = (d0, d1, e0, e1, fb, outs)
            if not found:
                print("%-10s  no crossbar synchroniser found" % port)
                continue
            d0, d1, e0, e1, fb, outs = found
            cq = [d for z, d0_, d in arcs.get(fb + ".CLK", ())]
            o0 = min(v[0] for v in outs.values())
            o1 = max(v[1] for v in outs.values())
            k = mux_slow * scale[c]
            tot.append((d0 + o0 + k, d1 + o1 + k, d0, d1, o0, o1))
            matrix[(c, port)] = {p: (d0 + v[0] + k, d1 + v[1] + k) for p, v in outs.items()}
            print("%-10s %6.3f/%6.3f %6.3f/%6.3f %8.3f %7.3f/%7.3f %5d %9.3f/%9.3f" %
                  (port, d0, d1, e0, e1, max(cq) if cq else 0.0, o0, o1, len(outs), d0 + o0 + k, d1 + o1 + k))
        if tot:
            summary[c] = (min(t[0] for t in tot), max(t[1] for t in tot),
                          min(t[2] for t in tot), max(t[3] for t in tot),
                          min(t[4] for t in tot), max(t[5] for t in tot))
    print("== summary: direct path inside the block, ns (best pin pair min .. worst pin pair max)")
    for c in CORNERS:
        if c in summary:
            s = summary[c]
            print("%-22s d_in %.3f..%.3f  d_out %.3f..%.3f  direct %.2f..%.2f" % (c, s[2], s[3], s[4], s[5], s[0], s[1]))
    ui = {}
    for (c, port), row in matrix.items():
        if port.startswith("ui_in"):
            a = ui.setdefault(c, [1e9, 0.0])
            a[0] = min(a[0], min(v[0] for v in row.values())); a[1] = max(a[1], max(v[1] for v in row.values()))
    print("== the same, sources ui_in[0..7] only")
    for c in CORNERS:
        if c in ui:
            print("%-22s direct %.2f..%.2f" % (c, ui[c][0], ui[c][1]))
    print_matrix(matrix)


def print_matrix(matrix):
    outs = ["uo_out[%d]" % i for i in range(2, 8)] + ["uio_out[%d]" % i for i in range(8)]
    for c in CORNERS:
        print("== direct estimate per pin pair, %s, ns (slower edge; rows: source pad, columns: output pad)" % c)
        print("%-9s" % "" + "".join("%6s" % o.replace("_out", "").replace("[", "").replace("]", "") for o in outs))
        for i in range(8):
            row = matrix.get((c, "ui_in[%d]" % i))
            if row:
                print("%-9s" % ("ui_in[%d]" % i) + "".join("%6.2f" % row[o][1] for o in outs))


if __name__ == "__main__":
    main()
