#!/usr/bin/env python3
"""Generates the SEMANTICS 17 lineage miter (formal/lineage_s1.sh).

Two tiles on the same inputs: `n`, the 0.7 tile (src/), and `o`, the 0.6.1
tile as tagged (keyer-s0's tile, identifiers renamed keyer_s0_*, written by
`formal/legacy_s0/make.sh --tag` into LINEAGE_OLD; not src/keyer_s0_*,
which carry D-100's fix). Both program
memories are replaced by one shared 512-word memory (lineage/imem_stubs.v
and the miter's smem): the 0.7 tile addresses it with 9 bits, the 0.6.1
tile with {0, 8 bits}, so words 0 to 255 are the same words for both and
words 256 to 511 are the 0.7 tile's alone. Initial memory contents are
free.

The miter reads internal signals of both tiles through probe wires that
Yosys connects after flattening (`connect -set probe n.u_core.pc_next`), as
the open-source front end has no hierarchical references. It writes:

  lineage_top.v   the miter: pads, assumptions, assertions, monitors
  connect.ys      the connect commands, run after `prep -flatten`
  lineage.sby     tasks bmc and prove

Assertions:
  P1  every pad equal, except MISO while a byte the constraint forbids the
      host to sample is loaded (flag fl, see below);
  P2  every flop of the 0.6.1 tile equals the same-named flop of the 0.7
      tile, zero-extended (state correspondence: the induction invariant),
      with the exceptions listed in EXCEPT;
  P3  the two memory ports do the same thing: the same write enable, the
      same address bits 7:0 (except where the 0.7 tile's D-100 fix
      redirects a fetch, fetch_hw), and on a write address bit 8 = 0 and
      the same data. The read data registers are equal unless the last
      read was at 256 or more (rpoison) or such a redirected fetch
      (fpois); after a redirected fetch no thread executes.

Assumptions (the SEMANTICS 17 constraint as of D-074, D-087 and D-092, written on the 0.7
tile; each is at most as strong as the text of 17):
  A1  17.1: no instruction completes with a next PC of 256 or more
      (pc_next[8] = 0 at every commit), and no instruction writes an LR of
      256 or more (no CALL at word 255).
  A2  17.2: a PC0 / PC1 byte-1 write has bit 0 = 0; an IMEM_ADDR byte-1
      write has bit 0 = 0; no IMEM_DATA data byte completes while the
      address is 256 or more (so after a transfer that ends at word 255 the
      address is written again before IMEM_DATA is used; an IMEM_ADDR read
      then is covered by A3); a CAP_BUF / REP_BUF byte 2 has bits 1:0 = 0
      (17.2 excludes byte 2 altogether); the capture and replay engines use
      the memory port only below word 256 (base + n <= 256, n the entries
      used).
  A3  17.3 and the MISO exception: the host never samples a byte 17
      excludes. After the 0.7 host loads one (the second byte of ID; byte 2
      and later of CAP_BUF, REP_BUF, CR_COUNT; the second byte of IMEM_ADDR
      while its address is 256 or more; IMEM_DATA bytes of a word read at
      256 or more) no SCK rise is acted on before CS_n rises (flag fl). Its
      bit 7 is on MISO in the meantime (10.1, 10.2), which is why P1 masks
      MISO while fl is set: "MISO compared where the host samples it".
  A4  17.4: the capture produces at most 255 entries (cap_n[8] = 0).
  A5  a reset (rst_n low) in the first cycle.
  A6  not in 17 (spec question Q36): 10.3 writes CAP_BUF / REP_BUF byte by
      byte, 0.6.1 wrote base and length together after byte 1. So a
      CAP_BUF / REP_BUF write has both bytes 0 and 1 (CS_n does not rise
      and no other command starts between them), and the engine does not
      use that base between them (no capture write while CAP_BUF is between
      bytes 0 and 1, no replay read while REP_BUF is). The monitors wcap /
      wrep mark that window; there the 0.7 base equals the 0.6.1 host's
      imem_lo, the byte 0.6.1 will write.
  A7  17.5 (Q43, D-087): no SERCFG selects mode 3 (rs[1:0] = 3), the SPI
      master of 15.8 that 0.6.1 treats as off. With it the 0.7 tile's cfg
      never holds mode 3 and its mode-3 registers rx_pend and rx_pipe stay 0
      (helper invariants below).
  A8  17.6 (D-092): no SERCFG selects mode 2 with the receiver on
      (rs[1:0] = 2 and rs[4] = 1): from 0.12 the Manchester receiver reads
      pin 11 + k against rx_lr and re-centres its window at odd T (15.9 a,
      b). With it the 0.7 receiver never runs in mode 2, so rx_lr, the one
      new flop, is never read.
  A9  17.7 (D-092): no CAP_CFG write selects capture group 7 and no REP_CFG
      write selects replay group 7 (15.9 c: group 7 is the serializer, pins
      28 to 31 in 0.6.1). With it cap_group and rep_group never hold 7
      (helper invariants), the capture takes no byte and the replay never
      writes the transmitter's holding register.
  A10 17.8 (D-100): no host PC write (keyer_host pc_we, byte 0 or byte 1)
      is asserted in a cycle in which the executing thread commits START on
      that thread (the core's own condition, xo_pc[t] & do_start). With it
      a fetch the 0.7 tile's fix redirects (a host PC write for the next
      slot's thread, not running) is never executed: that thread is still
      not running in the next cycle. LINEAGE_NOA10=1 leaves it out (the
      lineage_s1.sh selftest shows the proof then fails).
"""

import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
# LINEAGE_SRC: the 0.7 sources (default src/; lineage_s1.sh selftest points it
# at mutated copies)
SRC = os.environ.get("LINEAGE_SRC", os.path.join(ROOT, "src"))
NEW = [os.path.join(SRC, f) for f in ("keyer_fifo.v", "keyer_pins.v", "keyer_core.v", "keyer_host.v",
                                      "keyer_capture.v", "keyer_ser.v", "keyer_tile.v")]
# LINEAGE_OLD: keyer-s0's tile as tagged, renamed (make.sh --tag)
OLD_DIR = os.environ.get("LINEAGE_OLD", os.path.join(ROOT, "src"))
OLD = [os.path.join(OLD_DIR, "keyer_s0_%s.v" % m) for m in
       ("fifo", "pins", "core", "host", "capture", "ser", "tile")]
STUBS = "formal/lineage/imem_stubs.v"

# flops with a relation other than plain zero-extended equality
EXCEPT = {
    # after a transfer that ends with word 255: 0.7 holds 256, 0.6.1 holds 0
    "u_host.imem_addr_q": "({pn}[7:0] == {po}) && (!{pn}[8] || {po} == 8'd0)",
    # the word read for the host from 256 or more differs (poison)
    "u_host.imem_rd_q": "poison || {pn} == {po}",
    # a forbidden byte loaded for MISO (fl)
    "u_host.tx_shift": "fl || {pn} == {po}",
    "u_host.miso": "fl || {pn} == {po}",
    # 0.7 pulses pc_we for byte 1 too, with pc_hi (bit 8 only); 0.6.1 only for byte 0
    "u_host.pc_we": "{po} == ({pn} & {{2{{!q_u_host_pc_hi}}}})",
    # 0.7 pulses CAP_BUF / REP_BUF for each of bytes 0 to 2 (10.3); 0.6.1
    # once, for byte 1, writing base and length together
    "u_host.cap_buf_we": "{po} == ({pn} && q_u_host_buf_idx == 2'd1)",
    "u_host.rep_buf_we": "{po} == ({pn} && q_u_host_buf_idx == 2'd1)",
    # between bytes 0 and 1 (wcap, wrep) 0.7 holds the new base, which 0.6.1
    # still has in imem_lo
    "u_cr.cap_base": "wcap ? ({pn} == {{1'b0, q_u_host_imem_lo}}) : ({pn} == {{1'b0, {po}}})",
    "u_cr.rep_base": "wrep ? ({pn} == {{1'b0, q_u_host_imem_lo}}) : ({pn} == {{1'b0, {po}}})",
}
# flops of the 0.7 tile alone (no 0.6.1 counterpart)
NEW_ONLY = {"u_host.pc_hi", "u_host.buf_idx",
            # SEMANTICS 15.8 (0.11): the SPI master's MISO pipe, 0 under A7
            "u_ser.rx_pend", "u_ser.rx_pipe",
            # SEMANTICS 15.9 a (0.12): mode 2's receive pin's last level, not read under A8
            "u_ser.rx_lr"}

# Helper invariants of the 0.7 tile for the induction (asserted, so proved
# here too). They are the structural invariants formal/capture_props.sv
# proves for keyer_capture in any environment (capture.sby prove).
HELPERS = [
    "pn_u_cr_q_count != 2'd3",
    "pn_u_cr_cap_n == pn_u_cr_cap_w + {7'd0, pn_u_cr_q_count} + {8'd0, pn_u_cr_cap_ovf}",
    "!pn_u_cr_rep_active || (pn_u_cr_rep_n != 9'd0 && pn_u_cr_rep_k < pn_u_cr_rep_n && "
    "pn_u_cr_rep_k <= pn_u_cr_rep_f && pn_u_cr_rep_f <= pn_u_cr_rep_n)",
    "!pn_u_cr_rep_active || pn_u_cr_rep_f == pn_u_cr_rep_k + {7'd0, pn_u_cr_pf_count} + {8'd0, pn_u_cr_pf_fly}",
    "{1'b0, pn_u_cr_pf_count} + {2'b00, pn_u_cr_pf_fly} <= 3'd2",
    "pn_u_cr_rep_active || pn_u_cr_pf_count == 2'd0",
    "!pn_u_cr_cap_armed || !pn_u_cr_cap_ovf",
    "!(pn_u_cr_cap_armed && !pn_u_cr_cap_trig) || (pn_u_cr_cap_n == 9'd0 && pn_u_cr_q_count == 2'd0)",
    "pn_u_cr_cap_was_armed || (!pn_u_cr_cap_armed && pn_u_cr_q_count == 2'd0)",
    # the replay's word in flight was read below 256 (A2), so it is the same word
    "!pn_u_cr_pf_fly || !rpoison",
    # keyer_host: a read byte is loaded only after the command byte
    "!pn_u_host_load_pending || pn_u_host_byte_idx != 8'd0",
    # bytes are eight SCK rises apart: a byte completes with bitcnt back at
    # 0, and the IMEM_DATA write a byte starts is not next to another byte
    "!pn_u_host_byte_done || pn_u_host_bitcnt == 3'd0",
    "!pn_u_host_imem_we || !pn_u_host_byte_done",
    # a CAP_BUF / REP_BUF byte-0 pulse carries the byte imem_lo took
    "!((pn_u_host_cap_buf_we || pn_u_host_rep_buf_we) && q_u_host_buf_idx == 2'd0) || pn_u_host_wdata_q == pn_u_host_imem_lo",
    "!(pn_u_host_cap_buf_we || pn_u_host_rep_buf_we) || !pn_u_host_byte_done",
    "q_u_host_buf_idx != 2'd3",
    "!pn_u_host_imem_hi || pn_u_host_reg_sel == 7'h05",
    # a byte-1 pulse comes inside the window its byte-0 pulse opened
    "!(pn_u_host_cap_buf_we && q_u_host_buf_idx == 2'd1) || wcap",
    "!(pn_u_host_rep_buf_we && q_u_host_buf_idx == 2'd1) || wrep",
    # A7: the serializer never holds mode 3, so its mode-3 registers stay 0
    "pn_u_ser_cfg[1:0] != 2'd3",
    "!q_u_ser_rx_pend && q_u_ser_rx_pipe == 2'd0",
    # A8, A9: no mode-2 receiver, no group 7
    "!(pn_u_ser_cfg[1:0] == 2'd2 && pn_u_ser_cfg[4])",
    "pn_u_cr_cap_group != 3'd7",
    "pn_u_cr_rep_group != 3'd7",
    "!(wcap && wrep)",
    # A10 (D-100): a host PC write and a CTRL write are different registers'
    # pulses, and the thread-select copies agree (keyer_core's S1)
    "!(pn_u_host_run_we && pn_u_host_pc_we != 2'd0)",
    "pn_u_core_sel_pc == 2'b01 || pn_u_core_sel_pc == 2'b10",
    "pn_u_core_sel_rf == pn_u_core_sel_pc && pn_u_core_sel_tm == pn_u_core_sel_pc && "
    "pn_u_core_sel_io == pn_u_core_sel_pc",
    # a redirected fetch is a fetch: no host or replay read in flight after it
    "!fpois || (!pn_u_host_imem_re_d && !pn_u_cr_pf_fly)",
    # no host or replay read is requested in a cycle that writes the memory
    # (a write holds the read data, and with it a difference fpois marks)
    "!(q_u_imem_p_we && (pn_u_host_imem_re || q_u_cr_mem_re))",
    # a pulse comes in the cycle after its byte, inside its write
    # (byte_idx has moved on to the next byte, or CS_n high has cleared it)
    "!pn_u_host_cap_buf_we || (pn_u_host_is_write && pn_u_host_reg_sel == 7'h13 && "
    "(pn_u_host_byte_idx == {6'd0, q_u_host_buf_idx} + 8'd2 || pn_u_host_byte_idx == 8'd0))",
    "!pn_u_host_rep_buf_we || (pn_u_host_is_write && pn_u_host_reg_sel == 7'h15 && "
    "(pn_u_host_byte_idx == {6'd0, q_u_host_buf_idx} + 8'd2 || pn_u_host_byte_idx == 8'd0))",
    # and conversely: during data byte 1 of such a write the window is open
    "!(pn_u_host_is_write && pn_u_host_reg_sel == 7'h13 && pn_u_host_byte_idx == 8'd2) || wcap || "
    "(pn_u_host_cap_buf_we && q_u_host_buf_idx == 2'd0)",
    "!(pn_u_host_is_write && pn_u_host_reg_sel == 7'h15 && pn_u_host_byte_idx == 8'd2) || wrep || "
    "(pn_u_host_rep_buf_we && q_u_host_buf_idx == 2'd0)",
    # the window lies inside its CAP_BUF / REP_BUF write, during data byte 1
    "!wcap || (pn_u_host_is_write && pn_u_host_reg_sel == 7'h13 && (pn_u_host_byte_idx == 8'd2 || "
    "(pn_u_host_byte_idx == 8'd3 && pn_u_host_cap_buf_we && q_u_host_buf_idx == 2'd1)))",
    "!wrep || (pn_u_host_is_write && pn_u_host_reg_sel == 7'h15 && (pn_u_host_byte_idx == 8'd2 || "
    "(pn_u_host_byte_idx == 8'd3 && pn_u_host_rep_buf_we && q_u_host_buf_idx == 2'd1)))",
]

# A9 on the 0.7 tile's power-up state (see main)
PWRUP = [
    "pn_u_cr_cap_group != 3'd7",
    "pn_u_cr_rep_group != 3'd7",
]

# probes of the 0.7 tile for the assumptions and monitors: name -> width
NPROBE = {
    "u_core.commit": 1, "u_core.exec": 1, "u_core.pc_next": 9, "u_core.lr_we": 1,
    "u_core.pc_inc": 9,
    "u_host.pc_we": 2, "u_host.pc_hi": 1, "u_host.pc_val": 8, "u_host.data_done": 1,
    "u_host.is_write": 1, "u_host.reg_sel": 7, "u_host.data_idx": 8, "u_host.rx_byte": 8,
    "u_host.imem_addr_q": 9, "u_host.byte_done": 1, "u_host.cmd_phase": 1,
    "u_host.cap_buf_we": 1, "u_host.rep_buf_we": 1, "u_host.buf_idx": 2,
    "u_host.cap_buf_val": 8, "u_host.imem_lo": 8, "u_host.cmd_done": 1, "u_cr.cap_wr": 1,
    "u_host.sck_fall": 1, "u_host.sck_rise": 1, "u_host.load_pending": 1,
    "u_host.byte_idx": 8, "u_host.active": 1, "u_host.imem_re": 1, "u_host.imem_re_d": 1,
    "u_cr.mem_we": 1, "u_cr.mem_re": 1, "u_cr.mem_addr": 9, "u_cr.cap_n": 9,
    "u_imem.p_we": 1, "u_imem.p_addr": 9, "u_imem.p_wdata": 16, "fetch_ok": 1,
    "u_ser.cfg_we": 1, "u_ser.cfg_val": 8, "u_ser.rx_pend": 1, "u_ser.rx_pipe": 2,
    "u_cr.cap_cfg_we": 1, "u_cr.cap_cfg_val": 16, "u_cr.rep_cfg_we": 1, "u_cr.rep_cfg_val": 8,
    "u_core.fetch_hw": 1, "u_core.do_start": 1, "u_core.xo_pc": 2,
}
OPROBE = {"u_imem.p_we": 1, "u_imem.p_addr": 8, "u_imem.p_wdata": 16}


def yosys():
    for y in ("yosys", "yowasp-yosys"):
        if subprocess.run(["which", y], capture_output=True).returncode == 0:
            return y
    sys.exit("lineage: no yosys")


def flops(files, inc, top):
    """[(name, width)] of every flop output of the flattened tile."""
    out = os.path.join(BUILD, top + ".ff")
    script = ("read_verilog -mem2reg -I%s %s %s; hierarchy -top %s; proc; flatten; opt_clean; "
              "tee -q -o %s select -list t:$*dff* %%co:+[Q] w:* %%i; "
              "write_json %s.json" % (inc, " ".join(files), STUBS, top, out, out))
    r = subprocess.run([YOSYS, "-q", "-p", script], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        sys.exit("lineage: yosys failed on %s:\n%s" % (top, r.stderr[-2000:]))
    import json
    data = json.loads(open(out + ".json").read())
    nets = data["modules"][top]["netnames"]
    res = []
    for line in open(out):
        name = line.strip().split("/", 1)[1]
        res.append((name, len(nets[name]["bits"])))
    return res


def main():
    global BUILD, YOSYS
    BUILD = sys.argv[1]
    os.makedirs(BUILD, exist_ok=True)
    YOSYS = yosys()
    nf = dict(flops(NEW, SRC, "keyer_tile"))
    of = dict(flops(OLD, OLD_DIR, "keyer_s0_tile"))
    missing = sorted(set(of) - set(nf))
    extra = sorted(set(nf) - set(of) - NEW_ONLY)
    if missing or extra:
        sys.exit("lineage: flop lists differ: 0.6.1 only %s, 0.7 only %s" % (missing, extra))

    v, con = [], []
    w = v.append
    w("// Generated by formal/lineage/gen.py. Do not edit.")
    w("`default_nettype none")
    w("module lineage_top (input wire clk, input wire rst_n, input wire ena,")
    w("                    input wire [7:0] ui_in, input wire [7:0] uio_ext);")
    w("    wire [7:0] n_uo, n_uio_out, n_uio_oe, o_uo, o_uio_out, o_uio_oe;")
    w("    wire [7:0] n_uio_in = (n_uio_oe & n_uio_out) | (~n_uio_oe & uio_ext);")
    w("    wire [7:0] o_uio_in = (o_uio_oe & o_uio_out) | (~o_uio_oe & uio_ext);")
    w("    keyer_tile n (.ui_in(ui_in), .uo_out(n_uo), .uio_in(n_uio_in), .uio_out(n_uio_out),")
    w("                  .uio_oe(n_uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));")
    w("    keyer_s0_tile o (.ui_in(ui_in), .uo_out(o_uo), .uio_in(o_uio_in), .uio_out(o_uio_out),")
    w("                     .uio_oe(o_uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));")
    w("")
    w("    // ---- probes (connected by connect.ys after flattening) ----")

    def probe(prefix, inst, name, width):
        p = prefix + re.sub(r"[^A-Za-z0-9]", "_", name)
        w("    (* keep *) wire [%d:0] %s;" % (width - 1, p))
        con.append("connect -nounset -set %s %s.%s" % (p, inst, name))
        return p

    np = {k: probe("q_", "n", k, wd) for k, wd in NPROBE.items()}
    op = {k: probe("r_", "o", k, wd) for k, wd in OPROBE.items()}
    pairs = []
    for name, wo in sorted(of.items()):
        pn = probe("pn_", "n", name, nf[name])
        po = probe("po_", "o", name, wo)
        pairs.append((name, pn, po, nf[name], wo))
    # the stubs' read data, driven from the shared memory below
    w("    (* keep *) wire [15:0] n_rdata, o_rdata;")
    con.append("connect -nounset -set n.u_imem.p_rdata n_rdata")
    con.append("connect -nounset -set o.u_imem.p_rdata o_rdata")
    w("")
    w("    reg f_past_valid = 1'b0;")
    w("    always @(posedge clk) f_past_valid <= 1'b1;")
    w("    always @(*) if (!f_past_valid) assume(!rst_n);                 // A5")
    w("    // the miter's own registers start at 0 (an induction step may start")
    w("    // from a state with f_past_valid = 0; this ties it to the initial state)")
    w("    always @(*) if (!f_past_valid) assert(!wcap && !wrep && !poison && !fl && !rpoison && !fpois);")
    w("")
    w("    // ---- shared program memory (one-cycle registered read, A_REN = ~we) ----")
    w("    reg [15:0] smem [0:511];")
    w("    reg [15:0] rq_n, rq_o;")
    w("    reg        rpoison = 1'b0;   // the last read: 0.7 at 256 or more, 0.6.1 elsewhere")
    w("    reg        fpois = 1'b0;     // the last read: a fetch the 0.7 fix redirected (D-100)")
    w("    assign n_rdata = rq_n;")
    w("    assign o_rdata = rq_o;")
    w("    always @(posedge clk) begin")
    w("        if (%s) smem[%s] <= %s;" % (np["u_imem.p_we"], np["u_imem.p_addr"], np["u_imem.p_wdata"]))
    w("        if (!%s) rq_n <= smem[%s];" % (np["u_imem.p_we"], np["u_imem.p_addr"]))
    w("        if (!%s) rq_o <= smem[{1'b0, %s}];" % (op["u_imem.p_we"], op["u_imem.p_addr"]))
    w("        if (!%s) rpoison <= %s[8];" % (np["u_imem.p_we"], np["u_imem.p_addr"]))
    w("        if (!%s) fpois <= (%s[7:0] != %s);" % (np["u_imem.p_we"], np["u_imem.p_addr"], op["u_imem.p_addr"]))
    w("    end")
    w("")
    w("    // ---- monitors ----")
    w("    reg poison = 1'b0, fl = 1'b0;   // poison: imem_rd_q holds a word read at 256+ (0.7)")
    w("    reg wcap = 1'b0, wrep = 1'b0;   // CAP_BUF / REP_BUF byte 0 written, byte 1 not yet")
    w("    wire [6:0] h_reg = %s;" % np["u_host.reg_sel"])
    w("    wire [7:0] h_idx = %s;" % np["u_host.byte_idx"])
    w("    wire       h_a8  = %s[8];" % np["u_host.imem_addr_q"])
    w("    wire forb = (h_reg == 7'h0F && !h_idx[0]) ||")
    w("                ((h_reg == 7'h13 || h_reg == 7'h15 || h_reg == 7'h16) && h_idx >= 8'd3) ||")
    w("                (h_reg == 7'h04 && !h_idx[0] && h_a8) ||")
    w("                (h_reg == 7'h05 && (h_a8 || poison));")
    w("    always @(posedge clk) begin")
    w("        if (!rst_n) poison <= 1'b0;")
    w("        else if (%s) poison <= rpoison;" % np["u_host.imem_re_d"])
    w("        if (!rst_n) begin wcap <= 1'b0; wrep <= 1'b0; end")
    w("        else begin")
    w("            if (%s) wcap <= (%s == 2'd0);" % (np["u_host.cap_buf_we"], np["u_host.buf_idx"]))
    w("            if (%s) wrep <= (%s == 2'd0);" % (np["u_host.rep_buf_we"], np["u_host.buf_idx"]))
    w("        end")
    w("        if (!rst_n || !%s) fl <= 1'b0;" % np["u_host.active"])
    w("        else if (%s && %s && forb) fl <= 1'b1;" % (np["u_host.sck_fall"], np["u_host.load_pending"]))
    w("    end")
    w("")
    w("    // ---- assumptions: SEMANTICS 17 on the 0.7 tile ----")
    w("    always @(*) if (f_past_valid) begin")
    w("        assume(!(%s && %s[8]));" % (np["u_core.commit"], np["u_core.pc_next"]))
    w("        assume(!(%s && %s && %s[8]));" % (np["u_core.exec"], np["u_core.lr_we"], np["u_core.pc_inc"]))
    w("        assume(!(%s != 2'd0 && %s && %s[0]));" % (np["u_host.pc_we"], np["u_host.pc_hi"], np["u_host.pc_val"]))
    w("        assume(!(%s && %s && h_reg == 7'h04 && %s == 8'd1 && %s[0]));" % (
        np["u_host.data_done"], np["u_host.is_write"], np["u_host.data_idx"], np["u_host.rx_byte"]))
    w("        assume(!(h_a8 && h_reg == 7'h05 && %s && !%s));" % (np["u_host.byte_done"], np["u_host.cmd_phase"]))
    w("        assume(!((%s || %s) && %s == 2'd2 && %s[1:0] != 2'd0));" % (
        np["u_host.cap_buf_we"], np["u_host.rep_buf_we"], np["u_host.buf_idx"], np["u_host.cap_buf_val"]))
    w("        // A6 (Q36): a CAP_BUF / REP_BUF write has bytes 0 and 1, and the")
    w("        // engine does not use that base between them")
    w("        assume(!((wcap || wrep) && (%s || !%s)));" % (np["u_host.cmd_done"], np["u_host.active"]))
    w("        assume(!((%s || %s) && %s == 2'd0 && (%s == 8'd0 || !%s)));" % (
        np["u_host.cap_buf_we"], np["u_host.rep_buf_we"], np["u_host.buf_idx"], np["u_host.byte_idx"],
        np["u_host.active"]))
    w("        assume(!(wcap && (%s || %s) && %s));" % (np["u_cr.mem_we"], np["u_cr.mem_re"], np["u_cr.cap_wr"]))
    w("        assume(!(wrep && (%s || %s) && !%s));" % (np["u_cr.mem_we"], np["u_cr.mem_re"], np["u_cr.cap_wr"]))
    w("        assume(!((%s || %s) && %s[8]));" % (np["u_cr.mem_we"], np["u_cr.mem_re"], np["u_cr.mem_addr"]))
    w("        assume(!(fl && %s));" % np["u_host.sck_rise"])
    w("        assume(!%s[8]);" % np["u_cr.cap_n"])
    w("        // A7 (17.5): no SERCFG selects mode 3")
    w("        assume(!(%s && %s[1:0] == 2'd3));" % (np["u_ser.cfg_we"], np["u_ser.cfg_val"]))
    w("        // A8 (17.6): no SERCFG selects mode 2 with rxen")
    w("        assume(!(%s && %s[1:0] == 2'd2 && %s[4]));" % (np["u_ser.cfg_we"], np["u_ser.cfg_val"],
                                                          np["u_ser.cfg_val"]))
    w("        // A9 (17.7): no CAP_CFG or REP_CFG write selects group 7")
    w("        assume(!(%s && %s[2:0] == 3'd7));" % (np["u_cr.cap_cfg_we"], np["u_cr.cap_cfg_val"]))
    w("        assume(!(%s && %s[2:0] == 3'd7));" % (np["u_cr.rep_cfg_we"], np["u_cr.rep_cfg_val"]))
    if os.environ.get("LINEAGE_NOA10") == "1":
        w("        // A10 left out (LINEAGE_NOA10=1)")
    else:
        w("        // A10 (17.8, D-100): no host PC write lands in the cycle the other")
        w("        // thread commits START on that thread")
        w("        assume(!(%s && (%s & %s) != 2'd0));" % (np["u_core.do_start"], np["u_core.xo_pc"],
                                                         np["u_host.pc_we"]))
    w("    end")
    w("")
    w("    // ---- assertions ----")
    w("    wire [7:0] miso_mask = {7'h7F, !fl};")
    w("    always @(*) if (f_past_valid) begin")
    w("        assert((n_uo & miso_mask) == (o_uo & miso_mask));       // P1")
    w("        assert(n_uio_out == o_uio_out);")
    w("        assert(n_uio_oe == o_uio_oe);")
    w("        assert(%s == %s);                                     // P3" % (np["u_imem.p_we"], op["u_imem.p_we"]))
    w("        assert(%s[7:0] == %s || %s);" % (np["u_imem.p_addr"], op["u_imem.p_addr"], np["u_core.fetch_hw"]))
    w("        if (%s) assert(!%s[8] && %s == %s);" % (
        np["u_imem.p_we"], np["u_imem.p_addr"], np["u_imem.p_wdata"], op["u_imem.p_wdata"]))
    w("        assert(rpoison || fpois || rq_n == rq_o);")
    w("        if (fpois) assert(!%s);    // a redirected fetch is not executed (A10)" % np["u_core.exec"])
    w("        if (rpoison) assert(!%s);    // a read at 256+ was the host's: no fetch next" % np["fetch_ok"])
    w("    end")
    # P2, and in the first cycle the same relation as an assumption: both
    # tiles start from the same power-up state (the flops reset does not
    # clear, the FIFO words, hold the same values), as the shared memory
    # gives both the same program memory
    rel = []
    for name, pn, po, wn, wo in pairs:
        if name in EXCEPT:
            rel.append((EXCEPT[name].format(pn=pn, po=po), name))
        elif wn == wo:
            rel.append(("%s == %s" % (pn, po), name))
        else:
            rel.append(("%s == {%d'd0, %s}" % (pn, wn - wo, po), name))
    w("    always @(*) if (!f_past_valid) begin                           // power-up state")
    w("        assume(rq_n == rq_o);")
    # A9 in the power-up state too: these registers are cleared by the
    # reset of cycle 0 (A5), so their power-up value acts only during cycle 0,
    # where a group of 7 changes the replay's apply and so its memory read
    # (keyer_capture's rep_rd), and the read data of cycle 1 (rq_n) would
    # differ from 0.6.1's though nothing uses it.
    for e in PWRUP:
        w("        assume(%s);" % e)
    for e, name in rel:
        w("        assume(%s);   // %s" % (e, name))
    w("    end")
    w("    always @(*) if (f_past_valid) begin                            // helpers")
    for e in HELPERS:
        w("        assert(%s);" % e)
    w("    end")
    w("    always @(*) if (f_past_valid) begin                            // P2")
    for e, name in rel:
        w("        assert(%s);   // %s" % (e, name))
    w("    end")
    w("endmodule")
    w("`default_nettype wire")
    open(os.path.join(BUILD, "lineage_top.v"), "w").write("\n".join(v) + "\n")
    open(os.path.join(BUILD, "connect.ys"), "w").write(
        "cd lineage_top\n" + "\n".join(con) + "\ncd ..\n")
    print("lineage: %d flops matched (%d widened, %d with a stated exception), %d 0.7-only"
          % (len(pairs), sum(1 for p in pairs if p[3] != p[4] and p[0] not in EXCEPT),
             len(EXCEPT), len(NEW_ONLY)))


if __name__ == "__main__":
    main()
