#!/usr/bin/env python3
"""Third set of wrong designs for formal/lec, against master's netlist_form.py
and rtl_check.py (30633fa; QA, Q-010).

    python3 -I plant3.py --ids | --about ID | --apply ID NETLIST RTLROOT OUTDIR
OUTDIR gets netlist.v, pdk.json (from beside NETLIST) and rtl/ (info.yaml, src/).
SPDX-License-Identifier: Apache-2.0
"""
import json
import os
import re
import shutil
import sys

ABOUT = {
    "n_escport": "uo_out[0]'s pad buffer drives a wire with the escaped name \\uo_out[0], not the port's bit",
    "n_drvin": "a buffer's output on an input pad the logic reads (ui_in[3] onto uio_in[0])",
    "n_drvena": "a buffer's output on an input pad nothing reads (ena)",
    "n_selfout": "uo_out[7]'s pad buffer takes its input from its own output",
    "n_dead": "two buffers in a ring, joined to nothing",
    "n_clkbuf": "tile 1's SRAM clocked by the inverted clock",
    "r_qz": "IRQSRC's unused read bits are 5'b????? (a ? is z in a number)",
    "r_dupkey": "info.yaml has a second source_files key with one more file, which defines KEYER_IMEM_FLOPS (YAML readers take the last)",
    "r_reginit": "a flop that holds itself, `reg v3 = 1'b1;`, sets bit 0 of the version",
    "r_undef": "`undef SYNTHESIS before an `ifndef SYNTHESIS initial block",
    "r_constblk": "MCID byte 0 from `always @(*) nc = 8'd3;`: no signal in the list, so a simulator never runs it",
    "r_task": "the read data computed in a task that reads module signals, under always @(*)",
    "r_wirez": "a net with no driver feeds IRQSRC's unused bits",
    "r_real": "CORESEL read adds a delay of zero ticks computed from $time",
}


def one(s, old, new):
    assert s.count(old) == 1, "%r: %d" % (old[:60], s.count(old))
    return s.replace(old, new)


def pad(s, i):
    m = re.findall(r"^( (sg13cmos5l_buf_\d+) (\S+) \(\.A\((\w+)\),\n    \.X\(uo_out\[%d\]\)\);\n)" % i, s, re.M)
    assert len(m) == 1
    return m[0]


def add(s, wires, cells):
    s = one(s, "\n wire _00000_;\n", "\n" + "".join(" wire %s;\n" % w for w in wires) + " wire _00000_;\n")
    return re.sub(r"^endmodule\n\Z", lambda m: cells + "endmodule\n", s, flags=re.M)


def netlist(c, s):
    B = " sg13cmos5l_buf_1 %s (.A(%s),\n    .X(%s));\n"
    if c == "n_escport":
        t, cell, inst, a = pad(s, 0)
        return add(one(s, t, ""), ["\\uo_out[0] "], " %s %s (.A(%s),\n    .X(\\uo_out[0] ));\n" % (cell, inst, a))
    if c == "n_drvin":
        return add(s, [], B % ("qa_b", "ui_in[3]", "uio_in[0]"))
    if c == "n_drvena":
        return add(s, [], B % ("qa_b", "ui_in[3]", "ena"))
    if c == "n_selfout":
        t, cell, inst, a = pad(s, 7)
        return one(s, t, " %s %s (.A(uo_out[7]),\n    .X(uo_out[7]));\n" % (cell, inst))
    if c == "n_dead":
        return add(s, ["qa_1", "qa_2"], B % ("qa_b1", "qa_1", "qa_2") + B % ("qa_b2", "qa_2", "qa_1"))
    if c == "n_clkbuf":
        m = re.search(r"\\tile1\.u_tile\.u_imem\.u_sram  \(\.A_CLK\((\w+)\)", s)
        s = s[:m.start(1)] + "qa_ck" + s[m.end(1):]
        return add(s, ["qa_ck"], " sg13cmos5l_inv_1 qa_i (.A(%s),\n    .Y(qa_ck));\n" % m[1])


def rtl(c, r):
    f = os.path.join(r, "src", "keyer_front.v")
    y = os.path.join(r, "info.yaml")
    s, i = open(f).read(), open(y).read()
    RD = "    reg [7:0] rd_byte;\n"
    if c == "r_qz":
        s = one(s, "rd_byte[NCORES-1:0] = irq;", "rd_byte = {{(8-NCORES){1'b?}}, irq};")
    elif c == "r_wirez":
        s = one(s, RD, "    wire [7:NCORES] qa_n;\n" + RD)
        s = one(s, "rd_byte[NCORES-1:0] = irq;", "rd_byte = {qa_n, irq};")
    elif c == "r_dupkey":
        block = re.search(r"^  source_files:\n(?:    - .*\n)+", i, re.M).group(0)
        i = one(i, block, block + "\n" + block.replace("  source_files:\n", '  source_files:\n    - "keyer_cfg.v"\n'))
        open(os.path.join(r, "src", "keyer_cfg.v"), "w").write("`define KEYER_IMEM_FLOPS\n")
    elif c == "r_reginit":
        s = one(s, RD, "    reg v3 = 1'b1;\n    always @(posedge clk) v3 <= v3;\n" + RD)
        s = one(s, "rd_byte = FRONT_VERSION;", "rd_byte = {FRONT_VERSION[7:1], v3};")
    elif c == "r_undef":
        s = one(s, RD, "`undef SYNTHESIS\n`ifndef SYNTHESIS\n    reg [7:0] nc;\n    initial nc = 8'd2;\n`endif\n" + RD)
    elif c == "r_constblk":
        s = one(s, RD, "    reg [7:0] nc;\n    always @(*) nc = NC8;\n" + RD)
        s = one(s, "rd_byte = NC8;", "rd_byte = nc;")
    elif c == "r_real":
        s = one(s, RD, "    wire [7:0] tt = $time;\n" + RD)
        s = one(s, "rd_byte = NC8;", "rd_byte = NC8 | (tt & 8'd0);")
    elif c == "r_task":
        a = s.index("    always @(*) begin\n        rd_byte = 8'd0;")
        e = "        endcase\n    end\n"
        b = s.index(e, a) + len(e)
        body = s[a:b].replace("    always @(*) begin\n", "    task do_rd;\n        begin\n", 1)[:-len("    end\n")]
        s = s[:a] + body + "        end\n    endtask\n    always @(*) if (rsel == rsel) do_rd;\n" + s[b:]
    open(f, "w").write(s)
    open(y, "w").write(i)


def main(a):
    if a[1:] == ["--ids"]:
        print(json.dumps(list(ABOUT)))
    elif a[1] == "--about":
        print(ABOUT[a[2]])
    else:
        c, net, root, out = a[2:]
        r = os.path.join(out, "rtl")
        shutil.rmtree(r, ignore_errors=True)
        os.makedirs(r)
        shutil.copy(os.path.join(root, "info.yaml"), r)
        shutil.copytree(os.path.join(root, "src"), os.path.join(r, "src"))
        s = open(net).read()
        new = netlist(c, s) if c.startswith("n_") else s
        if c.startswith("r_"):
            rtl(c, r)
        else:
            assert new != s
        open(os.path.join(out, "netlist.v"), "w").write(new)
        p = os.path.join(os.path.dirname(os.path.abspath(net)), "pdk.json")
        if os.path.isfile(p):
            shutil.copy(p, out)
        print("%s: %s" % (c, ABOUT[c]))


main(sys.argv)
