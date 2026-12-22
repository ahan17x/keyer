#!/usr/bin/env python3
"""Generates the D-100 miter (formal/legacy_s0/fix.sh).

SEMANTICS 19 (0.14, DECISIONS D-100 amending D-085): the 256-word tile is
keyer-s0's tile with one fix, and its outputs equal keyer-s0's tile's at
every pin in every cycle, MISO included, for every input in which no host
PC write lands in the cycle the other thread commits START on that thread.

Two tiles on the same inputs: `n`, src/keyer_s0_tile (keyer-s0's tile
renamed by formal/legacy_s0/make.sh, with d100.patch), and `o`, keyer-s0's
tile as tagged (make.sh --tag, then renamed keyer_g0_* here so that both
can be read in one session). The program memories are replaced by one
shared 256-word memory (stubs written below; the read data is registered
and held in a write cycle, as keyer_s0_imem's macro with A_REN = ~we and
its flop fallback both do), so the two tiles see the same words. Initial
memory contents are free. The miter reads internal signals through probe
wires that Yosys connects after flattening (as formal/lineage/gen.py does).

Assumptions:
  A1  a reset (rst_n low) in the first cycle;
  A2  D-100's one assumption, on the `n` tile: no host PC write (keyer_host
      pc_we, the pulse that writes PC[t]) is asserted in a cycle in which
      the thread executing commits START on thread t (the core's own
      condition for running[t] <= 1, xo_pc[t] & do_start). Left out by
      FIX_NOASSUME=1, which must then fail (fix.sh selftest).

Assertions:
  P1  every pad equal (uo_out, MISO and IRQ included, uio_out, uio_oe);
  P2  every flop of `n` equals its namesake in `o` (the flop lists must be
      identical; the fix adds none): the induction invariant;
  P3  the memory ports do the same thing (write enable; address and data of
      a write), and the read addresses differ only where the fix redirects
      the fetch (`n`'s fetch_hw: a host PC write for the thread that owns
      the next slot, applied in this cycle);
  P4  the two read data registers are equal unless the last read was such a
      redirected fetch (monitor fpois), and then no thread executes in this
      cycle in either tile (`n`'s exec, equal to `o`'s by P2): the word the
      fix fetched differently is never used.
Helpers (asserted, so proved too): keyer_host never pulses run_we and
pc_we in the same cycle (they are different registers' writes), else the
induction could start a thread by a CTRL write in the cycle of a redirect;
the core's four thread-select copies are one equal one-hot value (S1 of
keyer_core's own properties), else the induction could start in a state
where one group's strobes see a thread executing and exec does not; a
read whose addresses differed was a fetch, so no host or replay read is in
flight after it (imem_re_d, pf_fly), else the induction could start with a
host or replay word read at two addresses; no host or replay read is
requested in a cycle that writes the memory (a write holds the read data,
and with it a difference fpois marks).
"""

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
MODS = ("fifo", "pins", "core", "host", "capture", "ser", "tile")


def yosys():
    for y in ("yosys", "yowasp-yosys"):
        if subprocess.run(["which", y], capture_output=True).returncode == 0:
            return y
    sys.exit("fix: no yosys")


STUBS = """// Formal-only program memory stubs (formal/legacy_s0/fix_gen.py): the two
// tiles' memories become ports without a body; the miter drives rdata from
// one shared 256-word memory.
`default_nettype none
module %(m)s (
    input  wire        clk,
    input  wire        we,
    input  wire [7:0]  addr,
    input  wire [15:0] wdata,
    output wire [15:0] rdata
);
    (* keep *) wire        p_we    = we;
    (* keep *) wire [7:0]  p_addr  = addr;
    (* keep *) wire [15:0] p_wdata = wdata;
    (* keep *) wire [15:0] p_rdata;               // driven by the miter
    assign rdata = p_rdata;
endmodule
`default_nettype wire
"""


def flops(build, pre, top):
    out = os.path.join(build, top + ".ff")
    files = " ".join(os.path.join(build, d, "%s_%s.v" % (pre, m)) for d, m in
                     [("n" if pre == "keyer_s0" else "o", m) for m in MODS])
    inc = os.path.join(build, "n" if pre == "keyer_s0" else "o")
    script = ("read_verilog -mem2reg -I%s %s %s; hierarchy -top %s; proc; flatten; opt_clean; "
              "tee -q -o %s select -list t:$*dff* %%co:+[Q] w:* %%i; write_json %s.json"
              % (inc, files, os.path.join(build, "stubs.v"), top, out, out))
    r = subprocess.run([YOSYS, "-q", "-p", script], capture_output=True, text=True)
    if r.returncode:
        sys.exit("fix: yosys failed on %s:\n%s" % (top, r.stderr[-2000:]))
    nets = json.load(open(out + ".json"))["modules"][top]["netnames"]
    res = []
    for line in open(out):
        name = line.strip().split("/", 1)[1]
        res.append((name, len(nets[name]["bits"])))
    return res


def main():
    global YOSYS
    build = sys.argv[1]
    noassume = os.environ.get("FIX_NOASSUME") == "1"
    YOSYS = yosys()
    with open(os.path.join(build, "stubs.v"), "w") as f:
        f.write(STUBS % {"m": "keyer_s0_imem"} + STUBS % {"m": "keyer_g0_imem"})
    nf = flops(build, "keyer_s0", "keyer_s0_tile")
    of = flops(build, "keyer_g0", "keyer_g0_tile")
    if sorted(nf) != sorted(of):
        sys.exit("fix: flop lists differ: n only %s, o only %s"
                 % (sorted(set(nf) - set(of)), sorted(set(of) - set(nf))))

    v, con = [], []
    w = v.append

    def probe(prefix, inst, name, width):
        p = prefix + re.sub(r"[^A-Za-z0-9]", "_", name)
        w("    (* keep *) wire [%d:0] %s;" % (width - 1, p))
        con.append("connect -nounset -set %s %s.%s" % (p, inst, name))
        return p

    w("// Generated by formal/legacy_s0/fix_gen.py. Do not edit.")
    w("`default_nettype none")
    w("module fix_top (input wire clk, input wire rst_n, input wire ena,")
    w("                input wire [7:0] ui_in, input wire [7:0] uio_ext);")
    w("    wire [7:0] n_uo, n_uio_out, n_uio_oe, o_uo, o_uio_out, o_uio_oe;")
    w("    wire [7:0] n_uio_in = (n_uio_oe & n_uio_out) | (~n_uio_oe & uio_ext);")
    w("    wire [7:0] o_uio_in = (o_uio_oe & o_uio_out) | (~o_uio_oe & uio_ext);")
    w("    keyer_s0_tile n (.ui_in(ui_in), .uo_out(n_uo), .uio_in(n_uio_in), .uio_out(n_uio_out),")
    w("                     .uio_oe(n_uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));")
    w("    keyer_g0_tile o (.ui_in(ui_in), .uo_out(o_uo), .uio_in(o_uio_in), .uio_out(o_uio_out),")
    w("                     .uio_oe(o_uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));")
    w("")
    q = {k: probe("q_", "n", k, wd) for k, wd in {
        "u_core.exec": 1, "u_core.do_start": 1, "u_core.xo_pc": 2, "u_core.fetch_hw": 1,
        "u_host.pc_we": 2, "u_host.run_we": 1, "u_cr.mem_re": 1,
        "u_imem.p_we": 1, "u_imem.p_addr": 8, "u_imem.p_wdata": 16}.items()}
    r = {k: probe("r_", "o", k, wd) for k, wd in {
        "u_imem.p_we": 1, "u_imem.p_addr": 8, "u_imem.p_wdata": 16}.items()}
    pairs = []
    for name, wd in sorted(nf):
        pairs.append((name, probe("pn_", "n", name, wd), probe("po_", "o", name, wd)))
    w("    (* keep *) wire [15:0] n_rdata, o_rdata;")
    con.append("connect -nounset -set n.u_imem.p_rdata n_rdata")
    con.append("connect -nounset -set o.u_imem.p_rdata o_rdata")
    w("")
    w("    reg f_past_valid = 1'b0;")
    w("    always @(posedge clk) f_past_valid <= 1'b1;")
    w("    always @(*) if (!f_past_valid) assume(!rst_n);                 // A1")
    w("    always @(*) if (!f_past_valid) assert(!fpois);")
    w("")
    w("    // shared program memory: one-cycle registered read, held in a write cycle")
    w("    reg [15:0] smem [0:255];")
    w("    reg [15:0] rq_n, rq_o;")
    w("    reg        fpois = 1'b0;     // the last read was at different addresses")
    w("    assign n_rdata = rq_n;")
    w("    assign o_rdata = rq_o;")
    w("    always @(posedge clk) begin")
    w("        if (%s) smem[%s] <= %s;" % (q["u_imem.p_we"], q["u_imem.p_addr"], q["u_imem.p_wdata"]))
    w("        if (!%s) rq_n <= smem[%s];" % (q["u_imem.p_we"], q["u_imem.p_addr"]))
    w("        if (!%s) rq_o <= smem[%s];" % (r["u_imem.p_we"], r["u_imem.p_addr"]))
    w("        if (!%s) fpois <= (%s != %s);" % (q["u_imem.p_we"], q["u_imem.p_addr"], r["u_imem.p_addr"]))
    w("    end")
    w("")
    if noassume:
        w("    // A2 left out (FIX_NOASSUME=1)")
    else:
        w("    // A2 (D-100): no host PC write lands in the cycle the other thread")
        w("    // commits START on that thread")
        w("    always @(*) if (f_past_valid) assume(!(%s && (%s & %s) != 2'd0));"
          % (q["u_core.do_start"], q["u_core.xo_pc"], q["u_host.pc_we"]))
    w("")
    w("    always @(*) if (f_past_valid) begin")
    w("        assert(n_uo == o_uo);                                    // P1")
    w("        assert(n_uio_out == o_uio_out);")
    w("        assert(n_uio_oe == o_uio_oe);")
    w("        assert(%s == %s);                                     // P3" % (q["u_imem.p_we"], r["u_imem.p_we"]))
    w("        if (%s) assert(%s == %s && %s == %s);" % (
        q["u_imem.p_we"], q["u_imem.p_addr"], r["u_imem.p_addr"], q["u_imem.p_wdata"], r["u_imem.p_wdata"]))
    w("        assert(%s == %s || %s);" % (q["u_imem.p_addr"], r["u_imem.p_addr"], q["u_core.fetch_hw"]))
    w("        assert(fpois || rq_n == rq_o);                           // P4")
    w("        if (fpois) assert(!%s);" % q["u_core.exec"])
    w("        assert(!(%s && %s != 2'd0));                     // helpers" % (q["u_host.run_we"], q["u_host.pc_we"]))
    w("        assert(pn_u_core_sel_pc == 2'b01 || pn_u_core_sel_pc == 2'b10);")
    w("        assert(pn_u_core_sel_rf == pn_u_core_sel_pc && pn_u_core_sel_tm == pn_u_core_sel_pc &&")
    w("               pn_u_core_sel_io == pn_u_core_sel_pc);")
    w("        // a redirected fetch is a fetch: no host or replay read is in flight")
    w("        if (fpois) assert(!pn_u_host_imem_re_d && !pn_u_cr_pf_fly);")
    w("        assert(!(%s && (pn_u_host_imem_re || %s)));    // no read in a write cycle"
      % (q["u_imem.p_we"], q["u_cr.mem_re"]))
    w("    end")
    w("    always @(*) if (!f_past_valid) begin                           // power-up state")
    w("        assume(rq_n == rq_o);")
    for name, pn, po in pairs:
        w("        assume(%s == %s);   // %s" % (pn, po, name))
    w("    end")
    w("    always @(*) if (f_past_valid) begin                            // P2")
    for name, pn, po in pairs:
        w("        assert(%s == %s);   // %s" % (pn, po, name))
    w("    end")
    w("endmodule")
    w("`default_nettype wire")
    open(os.path.join(build, "fix_top.v"), "w").write("\n".join(v) + "\n")
    open(os.path.join(build, "connect.ys"), "w").write("cd fix_top\n" + "\n".join(con) + "\ncd ..\n")
    print("fix: %d flops matched by name%s" % (len(pairs), ", A2 left out" if noassume else ""))


if __name__ == "__main__":
    main()
