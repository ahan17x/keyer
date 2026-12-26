#!/usr/bin/env python3
"""QA's second round of wrong designs for formal/lec/run.sh (red team 19).

    python3 -I formal/lec/plant_qa2.py --ids               # the cases that must be refused
    python3 -I formal/lec/plant_qa2.py --reason ID         # the class run.sh must print
    python3 -I formal/lec/plant_qa2.py --apply ID NETLIST RTLROOT OUTDIR

Ported from branch qa, test/qa/redteam_19/plant_new.py (docs/QA.md P2b):
30 wrong designs, 18 of which passed the check as it was on 2026-12-26.
Same interface as plant_qa.py; nl_* cases change only the netlist, rtl_*
only the RTL root. Case rtl_cwdinc also writes OUTDIR/cwd: run.sh must be
started from that folder (qa_controls.sh does). Each edit has a fixed
anchor and exits 2 if it is not found exactly once.

NOT_STRUCTURAL holds the cases --ids leaves out, with why: the proof or
lec.py catches them, they are not wrong, or the README lists them as not
covered.
"""
import json
import os
import re
import shutil
import sys

ABOUT = {
    "nl_wand": "net declared `wand` with two outputs on it (buf and or2, shorted) before uo_out[0]'s pad buffer",
    "nl_escwand": "the same short on a plain wire with the attribute (* \\wand *), which simulators ignore",
    "nl_ebufn": "uo_out[0]'s pad buffer replaced by a tri-state ebufn_2 whose enable is its own data: drives 1, floats for 0",
    "nl_zlit": "tile 0 SRAM: A_BIST_EN connected to the literal 1'bz instead of its tie-low cell",
    "nl_zassign": "tile 0 SRAM: the tie-low cell on A_BIST_EN's net replaced by `assign net = 1'bz;`",
    "nl_shortbus": "tile 0 SRAM: A_BIST_ADDR's concatenation has 8 nets for 9 pins (the MSB pin left open)",
    "nl_always": "uo_out[0]'s pad buffer input made by `always @(ui_in[0]) r = net;` text in the netlist (no cell)",
    "nl_upto": "uo_out declared [0:7] and every uo_out[i] renamed uo_out[7-i]: pin uo_out[0] carries the RTL's uo_out[7]",
    "nl_tieshort": "an and2_1 output shorted onto a tie-low cell's net (tile 0 A_BIST_EN)",
    "nl_macroshort": "two data outputs of tile 0's SRAM (A_DOUT[0], [1]) shorted by an assign",
    "nl_padshort": "input pads uio_in[0] and ui_in[3] shorted by an assign",
    "nl_float": "an extra inverter whose input net has no driver",
    "nl_nopin": "an extra and2_1 with its B pin left out",
    "nl_supply0": "tile 0 A_BIST_EN's net declared supply0 while an and2_1 drives it",
    "nl_vddpin": "a flop given a power pin connection, .VDD(rst_n)",
    "nl_clkgate": "u_front.rsel[0]'s flop clocked through an and2_1 of its clock and ena",
    "nl_xname": "the Q nets of u_front.rsel[0] and rsel[1] exchanged (two flops renamed crosswise)",
    "nl_noflop": "u_front.rsel[0]'s flop removed, its Q net assigned from its D net",
    "nl_bm": "tile 0 SRAM: write mask A_BM[0] tied low instead of high",
    "nl_macroswap": "the instance names of tile 1's and tile 2's SRAMs exchanged",
    "rtl_force": "`ifndef SYNTHESIS holds `initial force`: MCID byte 0 reads 2 in simulation, 3 in synthesis",
    "rtl_strap": "a flop with `initial` 1 that holds itself (v3 <= v3) sets bit 0 of the version: 3, not 2",
    "rtl_func": "the read-data block moved into a function that reads module signals; always @(*) lists only its argument",
    "rtl_cfgvh": "a listed source keyer_cfg.vh `defines KEYER_MCID4, which adds a fourth MCID byte 0x44; run.sh drops .vh files",
    "rtl_yamlcmt": "info.yaml lists keyer_cfg.v (`define KEYER_IMEM_FLOPS) with a YAML comment after the name: the check's regex skips the line",
    "rtl_param": "top parameter MCID3 = 1 by default (third MCID byte 0x33), set to 0 in config.json's SYNTH_PARAMETERS",
    "rtl_z": "IRQSRC's unused read bits are 5'bz instead of 0",
    "rtl_portw": "CORESEL read through a new module with an 8-bit input connected to the 3-bit sel (upper bits open)",
    "rtl_escwand": "LOOP's read data on a wire with (* \\wand *) and two assigns that disagree while MOSI is 1",
    "rtl_hidlist": "`wire \\rd// ; always @(byte_idx[3]) begin`: the escaped name hides the event list from rtl_check.py",
    "rtl_race": "sck_s assigned with blocking = in its clocked block and read by another",
    "rtl_latch": "the read-data block's default `loop_rd = 0` removed (a latch)",
    "rtl_cwdinc": "src/keyer_isa.vh says ISA version 5; a keyer_isa.vh with version 4 lies in the folder run.sh is started from",
}
FORM = "netlist form"
REASON = {
    "nl_wand": FORM, "nl_escwand": FORM, "nl_ebufn": FORM, "nl_zlit": FORM, "nl_zassign": FORM,
    "nl_shortbus": FORM, "nl_always": FORM, "nl_upto": FORM, "nl_macroshort": FORM,
    "nl_padshort": FORM, "nl_nopin": FORM, "nl_supply0": FORM, "nl_vddpin": FORM, "nl_noflop": FORM,
    "nl_tieshort": "Yosys check", "nl_float": "undriven net",
    "rtl_force": "SYNTHESIS", "rtl_strap": "initial value", "rtl_cfgvh": "macro",
    "rtl_yamlcmt": "macro", "rtl_param": "config key", "rtl_z": "floating net",
    "rtl_escwand": "attribute", "rtl_hidlist": "escaped name", "rtl_cwdinc": "include path",
}
NOT_STRUCTURAL = {
    "nl_clkgate": "the proof fails", "nl_xname": "the proof fails", "nl_bm": "the proof fails",
    "nl_macroswap": "not wrong (two macros of one type renamed); the proof fails, on the safe side",
    "rtl_latch": "lec.py refuses the latch cells",
    "rtl_func": "accepted: README, 'What the check does not cover' (a function reading module signals)",
    "rtl_race": "accepted, no difference seen", "rtl_portw": "accepted, not wrong",
}
IDS = list(REASON)


def die(msg):
    print("plant_new.py: " + msg, file=sys.stderr)
    sys.exit(2)


def rep(s, old, new, what):
    if s.count(old) != 1:
        die(f"{what}: anchor {old[:50]!r} found {s.count(old)} times, want 1")
    return s.replace(old, new, 1)


def sub1(s, pat, new, what):
    s, n = re.subn(pat, new, s, flags=re.M)
    if n != 1:
        die(f"{what}: pattern matched {n} times, want 1")
    return s


def decl(s, text):
    """a declaration put before the netlist's first wire"""
    return rep(s, "\n wire _00000_;\n", "\n" + text + "\n wire _00000_;\n", "first wire")


def pad(s, i, what):
    """(match, cell, instance, input net) of the pad buffer of uo_out[i]"""
    ms = list(re.finditer(r"^ (sg13cmos5l_buf_\d+) (\S+) \(\.A\((\w+)\),\n    \.X\(uo_out\[%d\]\)\);\n" % i,
                          s, re.M))
    if len(ms) != 1:
        die(f"{what}: {len(ms)} pad buffers of uo_out[{i}]")
    return ms[0]


def end(s, text):
    return sub1(s, r"^endmodule\n\Z", lambda m: text + "endmodule\n", "end")


def bist_en(s, what):
    m = re.search(r"\\tile0\.u_tile\.u_imem\.u_sram  \(.*?\.A_BIST_EN\((\w+)\)", s, re.S)
    if not m:
        die(what + ": no A_BIST_EN")
    return m


def netlist(c, s):
    if c in ("nl_wand", "nl_escwand"):
        m = pad(s, 0, c)
        d = " wand qa_n;" if c == "nl_wand" else " (* \\wand *) wire qa_n;"
        s = s[:m.start()] + (
            f" sg13cmos5l_buf_1 qa_d1 (.A({m[3]}),\n    .X(qa_n));\n"
            f" sg13cmos5l_or2_1 qa_d2 (.A({m[3]}),\n    .B(ui_in[3]),\n    .X(qa_n));\n"
            f" {m[1]} {m[2]} (.A(qa_n),\n    .X(uo_out[0]));\n") + s[m.end():]
        return decl(s, d)
    if c in ("nl_ebufn", "nl_ebufn1"):
        i = 0 if c == "nl_ebufn" else 1
        m = pad(s, i, c)
        s = s[:m.start()] + (
            f" sg13cmos5l_inv_1 qa_en (.A({m[3]}),\n    .Y(qa_enb));\n"
            f" sg13cmos5l_ebufn_2 {m[2]} (.A({m[3]}),\n    .TE_B(qa_enb),\n    .Z(uo_out[{i}]));\n") + s[m.end():]
        return decl(s, " wire qa_enb;")
    if c in ("nl_always", "nl_always1"):
        i = 0 if c == "nl_always" else 2
        m = pad(s, i, c)
        s = s[:m.start()] + (f" always @(ui_in[0]) qa_r = {m[3]};\n"
                             f" {m[1]} {m[2]} (.A(qa_r),\n    .X(uo_out[{i}]));\n") + s[m.end():]
        return decl(s, " reg qa_r;")
    if c == "nl_upto":
        s = rep(s, " output [7:0] uo_out;\n", " output [0:7] uo_out;\n", c)
        return re.sub(r"\buo_out\[(\d)\]", lambda m: f"uo_out[{7 - int(m[1])}]", s)
    if c == "nl_shortbus":
        return sub1(s, r"(u_sram  \(\.A_CLK\((?:(?!\.A_BIST_ADDR)[^;])*\.A_BIST_ADDR\(\{)net16055,\n    ",
                    r"\1", c)
    if c in ("nl_zlit", "nl_zassign", "nl_tieshort", "nl_supply0"):
        m = bist_en(s, c)
        net = m[1]
        tie = r"^ sg13cmos5l_tielo \S+  \(\.L_LO\(" + net + r"\)\);\n"
        if c == "nl_zlit":
            s = s[:m.start(1)] + "1'bz" + s[m.end(1):]
            return sub1(s, tie, "", c)
        if c == "nl_zassign":
            return sub1(s, tie, f" assign {net} = 1'bz;\n", c)
        short = f" sg13cmos5l_and2_1 qa_s (.A(ui_in[3]),\n    .B(ui_in[4]),\n    .X({net}));\n"
        if c == "nl_supply0":
            s = sub1(s, tie, "", c)
            s = rep(s, f"\n wire {net};\n", f"\n supply0 {net};\n", c)
        return end(s, short)
    if c == "nl_macroshort":
        return end(s, " assign \\tile0.u_tile.dbg_ir[0]  = \\tile0.u_tile.dbg_ir[1] ;\n")
    if c == "nl_padshort":
        return end(s, " assign uio_in[0] = ui_in[3];\n")
    if c == "nl_float":
        return end(decl(s, " wire qa_f;\n wire qa_o;"), " sg13cmos5l_inv_1 qa_i (.A(qa_f),\n    .Y(qa_o));\n")
    if c == "nl_nopin":
        return end(decl(s, " wire qa_o;"), " sg13cmos5l_and2_1 qa_i (.A(ui_in[3]),\n    .X(qa_o));\n")
    ff = re.search(r"^ sg13cmos5l_dfrbpq_1 (\S+) \(\.RESET_B\((\w+)\),\n    \.D\((\w+)\),\n"
                   r"    \.Q\(\\u_front\.rsel\[0\] \),\n    \.CLK\((\w+)\)\);\n", s, re.M)
    if not ff:
        die(c + ": no flop u_front.rsel[0]")
    if c == "nl_vddpin":
        return s[:ff.end() - 3] + ",\n    .VDD(rst_n));\n" + s[ff.end():]
    if c == "nl_clkgate":
        s = s[:ff.start(4)] + "qa_ck" + s[ff.end(4):]
        return end(decl(s, " wire qa_ck;"),
                   f" sg13cmos5l_and2_1 qa_g (.A({ff[4]}),\n    .B(ena),\n    .X(qa_ck));\n")
    if c == "nl_xname":
        s = rep(s, ".Q(\\u_front.rsel[0] )", ".Q(QA_T)", c)
        s = rep(s, ".Q(\\u_front.rsel[1] )", ".Q(\\u_front.rsel[0] )", c)
        return rep(s, ".Q(QA_T)", ".Q(\\u_front.rsel[1] )", c)
    if c == "nl_noflop":
        return s[:ff.start()] + f" assign \\u_front.rsel[0]  = {ff[3]};\n" + s[ff.end():]
    if c == "nl_bm":
        m = re.search(r"\\tile0\.u_tile\.u_imem\.u_sram  \(.*?\.A_BM\(\{(.*?)\}\)", s, re.S)
        net = m[1].split(",")[-1].strip()
        return sub1(s, r"^ sg13cmos5l_tiehi (\S+)  ?\(\.L_HI\(" + net + r"\)\);\n",
                    lambda k: f" sg13cmos5l_tielo {k[1]}  (.L_LO({net}));\n", c)
    if c == "nl_macroswap":
        a, b = "\\tile1.u_tile.u_imem.u_sram  (", "\\tile2.u_tile.u_imem.u_sram  ("
        s = rep(s, a, "QA_T", c)
        s = rep(s, b, a, c)
        return rep(s, "QA_T", b, c)
    die(f"no case {c}")


def rtl(c, root, out):
    src = os.path.join(root, "src")

    def ed(f, *pairs):
        p = os.path.join(src, f) if f != "info.yaml" else os.path.join(root, f)
        s = open(p, encoding="utf-8").read()
        for old, new in pairs:
            s = rep(s, old, new, c)
        open(p, "w", encoding="utf-8").write(s)

    fr = "keyer_front.v"
    RD = "    reg [7:0] rd_byte;\n"
    MC = "else if (data_idx == 4'd1) rd_byte = "
    if c == "rtl_force":
        ed(fr, (RD, "    wire [7:0] nc8_w = NC8;\n`ifndef SYNTHESIS\n    initial force nc8_w = 8'd2;\n"
                    "`endif\n" + RD), ("rd_byte = NC8;", "rd_byte = nc8_w;"))
    elif c == "rtl_strap":
        ed(fr, (RD, "    reg v3;\n    initial v3 = 1'b1;\n    always @(posedge clk) v3 <= v3;\n" + RD),
           ("rd_byte = FRONT_VERSION;", "rd_byte = {FRONT_VERSION[7:1], v3};"))
    elif c == "rtl_cfgvh":
        ed(fr, ("            F_PASS:    rd_byte = pass_rd;\n",
                "`ifdef KEYER_MCID4\n                       else if (data_idx == 4'd3) rd_byte = 8'h44;\n"
                "`endif\n            F_PASS:    rd_byte = pass_rd;\n"))
        ed("info.yaml", ("  source_files:\n", '  source_files:\n    - "keyer_cfg.vh"\n'))
        open(os.path.join(src, "keyer_cfg.vh"), "w").write("// build options\n`define KEYER_MCID4\n")
    elif c == "rtl_yamlcmt":
        ed("info.yaml", ("  source_files:\n", '  source_files:\n    - "keyer_cfg.v"  # build options\n'))
        open(os.path.join(src, "keyer_cfg.v"), "w").write("`define KEYER_IMEM_FLOPS\n")
    elif c == "rtl_param":
        ed(fr, ("    parameter NCORES = 2\n", "    parameter NCORES = 2,\n    parameter MCID3 = 1\n"),
           ("rd_byte = NC8;", "rd_byte = NC8;\n                       else if (data_idx == 4'd2 && "
                              "MCID3 != 0) rd_byte = 8'h33;") if "rd_byte = NC8;" in
           open(os.path.join(src, fr)).read() else
           ("rd_byte = nc8_w;", "rd_byte = nc8_w;\n                       else if (data_idx == 4'd2 && "
                                "MCID3 != 0) rd_byte = 8'h33;"))
        ed("tt_um_ahan17x_keyer.v", ("    parameter NCORES = 2,  ", "    parameter MCID3 = 1,\n    parameter NCORES = 2,  "),
           ("keyer_front #(.NCORES (NCORES))", "keyer_front #(.NCORES (NCORES), .MCID3 (MCID3))"))
        ed("config.json", ('["NCORES=3", "MEM512=1"]', '["NCORES=3", "MEM512=1", "MCID3=0"]'))
    elif c == "rtl_z":
        ed(fr, ("rd_byte[NCORES-1:0] = irq;", "rd_byte = {{(8-NCORES){1'bz}}, irq};"))
    elif c == "rtl_portw":
        ed(fr, (RD, "    wire [7:0] sel_pad;\n    keyer_pad8 u_pad (.v(sel), .q(sel_pad));\n" + RD),
           ("rd_byte[NCORES-1:0] = sel;", "rd_byte = sel_pad;"))
        ed("info.yaml", ('    - "keyer_front.v"\n', '    - "keyer_pad8.v"\n    - "keyer_front.v"\n'))
        open(os.path.join(src, "keyer_pad8.v"), "w").write(
            "`default_nettype none\nmodule keyer_pad8 (input wire [7:0] v, output wire [7:0] q);\n"
            "    assign q = v;\nendmodule\n")
    elif c == "rtl_escwand":
        ed(fr, (RD, "    (* \\wand *) wire [7:0] loop_w;\n    assign loop_w = loop_rd;\n"
                    "    assign loop_w = loop_rd | {8{mosi_s[1]}};\n" + RD),
           ("rd_byte = loop_rd;", "rd_byte = loop_w;"))
    elif c == "rtl_hidlist":
        ed(fr, ("    always @(*) begin\n        own_rd =",
                "    wire \\rd// ; always @(byte_idx[3]) begin\n        own_rd ="))
    elif c == "rtl_race":
        ed(fr, ("            sck_s  <= {sck_s[1:0], sck};", "            sck_s  = {sck_s[1:0], sck};"),
           ("begin sck_s <= 3'b000;", "begin sck_s = 3'b000;"))
    elif c == "rtl_latch":
        ed(fr, (" loop_rd = 8'd0;\n", "\n"))
    elif c == "rtl_func":
        p = os.path.join(src, fr)
        s = open(p, encoding="utf-8").read()
        a = s.index("    always @(*) begin\n        rd_byte = 8'd0;")
        b = s.index("        endcase\n    end\n", a) + len("        endcase\n    end\n")
        body = s[a:b].replace("rd_byte", "front_rd").replace("case (rsel)", "case (s)")
        body = body.replace("    always @(*) begin\n", "    function [7:0] front_rd;\n        input [2:0] s;\n        begin\n", 1)
        body = body[:-len("    end\n")] + "        end\n    endfunction\n    always @(*) rd_byte = front_rd(rsel);\n"
        open(p, "w", encoding="utf-8").write(s[:a] + body + s[b:])
    elif c == "rtl_cwdinc":
        os.makedirs(os.path.join(out, "cwd"), exist_ok=True)
        shutil.copy(os.path.join(src, "keyer_isa.vh"), os.path.join(out, "cwd", "keyer_isa.vh"))
        ed("keyer_isa.vh", ("`define KEYER_ISA_VERSION 8'd4", "`define KEYER_ISA_VERSION 8'd5"))
    else:
        die(f"no case {c}")


def apply(case, net, root, out):
    text = open(net, encoding="utf-8").read()
    os.makedirs(out, exist_ok=True)
    r = os.path.join(out, "rtl")
    if os.path.exists(r):
        shutil.rmtree(r)
    os.makedirs(r)
    shutil.copy(os.path.join(root, "info.yaml"), r)
    shutil.copytree(os.path.join(root, "src"), os.path.join(r, "src"))
    cases = [case]
    for c in cases:
        if c.startswith("nl_"):
            text = netlist(c, text)
        else:
            rtl(c, r, out)
    open(os.path.join(out, "netlist.v"), "w", encoding="utf-8").write(text)
    pj = os.path.join(os.path.dirname(os.path.abspath(net)), "pdk.json")
    if os.path.isfile(pj):
        shutil.copy(pj, os.path.join(out, "pdk.json"))
    print(f"{case}: " + ABOUT[case])


def main(argv):
    if argv[1:] == ["--ids"]:
        print(json.dumps(IDS))
        return 0
    if argv[1:2] == ["--reason"] and len(argv) == 3 and argv[2] in REASON:
        print(REASON[argv[2]])
        return 0
    if argv[1:2] == ["--apply"] and len(argv) == 6 and argv[2] in ABOUT:
        apply(*argv[2:])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
