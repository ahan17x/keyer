#!/usr/bin/env python3
"""Check formal/lec/cells.py against the PDK's own models, in Icarus.

    python3 -I formal/lec/check_cells.py STDCELL_V UDP_V NETLIST_V WORKDIR

For every cell type the netlist uses, the model cells.py writes (renamed
NAME_lec) and the PDK's model (STDCELL_V with UDP_V) are driven with the
same inputs and their outputs compared with !== after every change:
  - combinational cells: all 2^n input combinations, in Gray-code order
    and then in counting order (so each input is seen to toggle alone and
    together with others);
  - cells with a flop: 4000 random steps, one input changing per step
    (clock, data and reset in any order), outputs x until both models
    leave x together.
Cells without outputs (fill, decap, antenna) are listed and skipped.
Prints one line per cell and exits 1 on any difference, 2 on a tool error.
"""
import os
import random
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def ports(text):
    body = re.sub(r"`ifdef USE_POWER_PINS.*?`endif", "", text, flags=re.S)
    ins, outs = [], []
    for kind, names in re.findall(r"^\s*(input|output)\s+(?:reg\s+)?([\w\s,]+);", body, re.M):
        lst = [n.strip() for n in names.split(",") if n.strip()]
        (ins if kind == "input" else outs).extend(lst)
    return ins, outs


def main(argv):
    if len(argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    lib, udp, net, work = argv[1:]
    os.makedirs(work, exist_ok=True)
    lec_v = os.path.join(work, "cells_lec_suffixed.v")
    with open(lec_v, "w") as f:
        r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "cells.py"), lib, net,
                            "--suffix", "_lec"], stdout=f, stderr=subprocess.PIPE, text=True)
    if r.returncode:
        print(r.stderr, file=sys.stderr)
        return 2
    text = open(lec_v).read()
    mods = {m.group(1)[:-4]: m.group(0) for m in
            re.finditer(r"^module\s+(\w+_lec)\b.*?^endmodule\b", text, re.M | re.S)}
    rng = random.Random(1)
    tb = ["`timescale 1ns/10ps", "module tb;", "integer errors = 0;", "integer k;"]
    checks, skipped = [], []
    for cell, body in sorted(mods.items()):
        if cell.startswith("ihp_"):
            continue    # the UDP models: compared through the cells that use them
        ins, outs = ports(body)
        if not outs:
            skipped.append(cell)
            continue
        seq = "ihp_dff" in body
        p = cell
        tb.append(f"reg [{max(len(ins), 1)-1}:0] {p}_i;")
        for o in outs:
            tb.append(f"wire {p}_{o}_ref, {p}_{o}_lec;")
        conn_ref = ", ".join([f".{n}({p}_i[{j}])" for j, n in enumerate(ins)] +
                             [f".{o}({p}_{o}_ref)" for o in outs])
        conn_lec = ", ".join([f".{n}({p}_i[{j}])" for j, n in enumerate(ins)] +
                             [f".{o}({p}_{o}_lec)" for o in outs])
        tb.append(f"{cell} ref_{p} ({conn_ref});")
        tb.append(f"{cell}_lec lec_{p} ({conn_lec});")
        cmp_ = " || ".join(f"({p}_{o}_ref !== {p}_{o}_lec)" for o in outs)
        show = ", ".join(f"{p}_{o}_ref, {p}_{o}_lec" for o in outs)
        fmt = " ".join(f"{o}=%b/%b" for o in outs)
        chk = (f"if ({cmp_}) begin errors = errors + 1; "
               f"if (errors < 20) $display(\"DIFF {cell} in=%b {fmt}\", {p}_i, {show}); end")
        steps = []
        n = len(ins)
        w = max(n, 1)
        if not seq:
            for v in range(1 << n):
                steps.append(v ^ (v >> 1))
            steps.extend(range(1 << n))
        else:
            v = 0
            for _ in range(4000):
                v ^= 1 << rng.randrange(n)
                steps.append(v)
        checks.append((cell, seq, n, len(steps)))
        tb.append("initial begin")
        tb.append(f"  {p}_i = 0; #5;")
        for v in steps:
            tb.append(f"  {p}_i = {w}'d{v}; #5; {chk}")
        tb.append("end")
    tb.append("initial begin #" + str(5 * (max(c[3] for c in checks) + 4)) +
              "; $display(\"ERRORS %0d\", errors); $finish; end")
    tb.append("endmodule")
    tb_v = os.path.join(work, "tb_cells.v")
    open(tb_v, "w").write("\n".join(tb) + "\n")
    vvp = os.path.join(work, "tb_cells.vvp")
    r = subprocess.run(["iverilog", "-g2005", "-o", vvp, tb_v, lib, udp, lec_v],
                       capture_output=True, text=True)
    if r.returncode:
        print("check_cells: iverilog failed:\n" + r.stderr[-3000:], file=sys.stderr)
        return 2
    r = subprocess.run(["vvp", "-n", vvp], capture_output=True, text=True)
    out = r.stdout
    m = re.search(r"ERRORS (\d+)", out)
    for line in out.splitlines():
        if line.startswith("DIFF"):
            print(line)
    for cell, seq, n, s in checks:
        print(f"  {cell}: {n} inputs, {'random sequence' if seq else 'exhaustive'}, {s} steps")
    print(f"  no outputs, skipped: {', '.join(skipped) or 'none'}")
    if not m:
        print("check_cells: no result from vvp:\n" + out[-2000:] + r.stderr[-2000:])
        return 2
    errs = int(m.group(1))
    print(f"check_cells: {len(checks)} cell types compared, {errs} differences")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
