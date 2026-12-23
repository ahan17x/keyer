#!/usr/bin/env python3
"""Review part 3b: derive the sketch rtl/keyer_ser_cr.v from the frozen
src/keyer_ser.v (tag keyer-s5) by the replacements below, so the change is
exactly this list. Run from the repository root:
  python3 review/p3/b_clock_recovery/rtl/make_sketch.py
It also writes rtl/keyer_ser_cr.diff (frozen against sketch)."""
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
src = subprocess.run(["git", "-C", ROOT, "show", "keyer-s5:src/keyer_ser.v"], check=True,
                     capture_output=True, text=True).stdout


def rep(old, new, count=1):
    global src
    assert src.count(old) == count, (old, src.count(old))
    src = src.replace(old, new)


rep(" * Register names and widths are those of SEMANTICS 13 / 15.1 / 15.8 / 15.9:",
    """ * REVIEW SKETCH (review/p3/b_clock_recovery, not part of the chip): the
 * Manchester receiver keeps its window on a filtered phase instead of on the
 * last mid-bit edge. The window (rx_w = 1) is split by the new flop rx_l into
 * the cycles before the expected one (rx_l = 0, rx_cnt != 0), the expected
 * cycle (rx_l = 0, rx_cnt = 0) and the cycles after it (rx_l = 1). A mid-bit
 * edge before or after the expected cycle is counted in rx_fd (side) and
 * rx_fm (count); until FK of one side have come, less FW for every edge on
 * time or on the other side, the reload is one cycle longer (early edge) or
 * shorter (late edge), so the next expected cycle stays where it was. FK = 1
 * is the frozen receiver (every edge is followed). An edge in the idle state (rx_l = 1, rx_cnt = 0)
 * re-times the receiver as before and clears the filter.
 *
 * Register names and widths are those of SEMANTICS 13 / 15.1 / 15.8 / 15.9:""")
rep("module keyer_ser (", "module keyer_ser_cr #(\n    parameter [4:0] FK = 5'd16,         // edges of one side before the phase moves (2 to 16)\n    parameter [3:0] FW = 4'd1           // what an edge on time or on the other side takes off\n) (")
rep("    reg        rx_lr;                   // 15.9 a: level of pin 11 + k in the previous cycle\n",
    "    reg        rx_lr;                   // 15.9 a: level of pin 11 + k in the previous cycle\n"
    "    reg        rx_l;                    // sketch: the window is past the expected cycle\n"
    "    reg        rx_fd;                   // sketch: side of the edges counted (1: late)\n"
    "    reg [3:0]  rx_fm;                   // sketch: how many (0 to FK - 1)\n")
rep("""    wire [15:0] t_2m1    = {t_m1[14:0], 1'b1};              // 2T - 1 = 2(T - 1) + 1
    // T + (T >> 1) - 2 + (T & 1) (15.9 b): -2 + (T & 1) is {15 ones, T[0]}
    wire [15:0] t_15m2   = T + t_half_p + {15'h7FFF, T[0]};
""", """    // sketch: a mid-bit edge by where it falls in the window
    wire        e_early  = ~rx_l & ~cnt_z;
    wire        e_late   = rx_l & ~cnt_z;
    wire        e_side   = e_early | e_late;                // not on time, not from idle
    wire        f_same   = (rx_fm == 4'd0) | (rx_fd == e_late);
    wire [4:0]  fm_inc   = {1'b0, rx_fm} + 5'd1;
    wire [3:0]  fm_dec   = (rx_fm > FW) ? rx_fm - FW : 4'd0;
    wire        f_shift  = e_side & f_same & (fm_inc == FK);
    wire        f_hold   = edge_ & rx_w & e_side & ~f_shift;  // keep the expected cycle
    // T + (T >> 1) - 2 + (T & 1) (15.9 b): -2 + (T & 1) is {15 ones, T[0]};
    // one more for a held early edge ({16{~T[0]}}), one less for a held
    // late edge ({14 ones, T[0], ~T[0]})
    wire [15:0] t_adj    = !f_hold ? {15'h7FFF, T[0]} :
                           e_early ? {16{~T[0]}} : {14'h3FFF, T[0], ~T[0]};
    wire [15:0] t_15m2   = T + t_half_p + t_adj;
""")
rep("    reg [15:0] r_cnt;\n", "    reg [15:0] r_cnt;\n    reg        r_l, r_fd;\n    reg [3:0]  r_fm;\n")
rep("        r_sh = rx_sh; r_hold = rx_hold; r_n = rx_n; r_ones = rx_ones; r_cnt = rx_cnt;\n",
    "        r_sh = rx_sh; r_hold = rx_hold; r_n = rx_n; r_ones = rx_ones; r_cnt = rx_cnt;\n"
    "        r_l = rx_l; r_fd = rx_fd; r_fm = rx_fm;\n")
rep("            r_cnt = 16'd0; r_w = 1'b1; r_first = 1'b0;\n",
    "            r_cnt = 16'd0; r_w = 1'b1; r_first = 1'b0;\n"
    "            r_l = 1'b1; r_fd = 1'b0; r_fm = 4'd0;       // sketch: the idle state\n")
rep("""            if (edge_ & rx_w) begin
                r_w = 1'b0; r_cnt = t_15m2; do_bit = 1'b1; bit_d = d_m;
            end else if (!cnt_z) r_cnt = rx_cnt - 16'd1;
            else if (!rx_w) begin
                r_w = 1'b1; r_cnt = t_2m1;
            end else do_end = 1'b1;
""", """            if (edge_ & rx_w) begin
                r_w = 1'b0; r_l = 1'b0; r_cnt = t_15m2; do_bit = 1'b1; bit_d = d_m;
                if (!e_side | !f_same) r_fm = (rx_l & cnt_z) ? 4'd0 : fm_dec;
                else if (f_shift) r_fm = 4'd0;
                else begin r_fm = fm_inc[3:0]; r_fd = e_late; end
            end else if (!cnt_z) r_cnt = rx_cnt - 16'd1;
            else if (!rx_w) begin
                // the window opens T >> 1 cycles before the expected cycle
                r_w = 1'b1; r_l = 1'b0; r_cnt = t_half_p;
            end else if (!rx_l) begin
                // the expected cycle passes; the window stays open as long as before
                r_l = 1'b1; r_cnt = t_15m2;
            end else do_end = 1'b1;
""")
rep("            rx_drop <= 1'b0; rx_pend <= 1'b0; rx_pipe <= 2'd0; rx_lr <= 1'b0;\n",
    "            rx_drop <= 1'b0; rx_pend <= 1'b0; rx_pipe <= 2'd0; rx_lr <= 1'b0;\n"
    "            rx_l <= 1'b0; rx_fd <= 1'b0; rx_fm <= 4'd0;\n")
rep("                rx_drop <= 1'b0; rx_pend <= 1'b0; rx_pipe <= 2'd0;\n            end else begin",
    "                rx_drop <= 1'b0; rx_pend <= 1'b0; rx_pipe <= 2'd0;\n"
    "                rx_l <= 1'b1; rx_fd <= 1'b0; rx_fm <= 4'd0;\n            end else begin")
rep("                rx_psym <= r_psym; rx_cnt <= r_cnt; rx_w <= r_w; rx_first <= r_first;\n",
    "                rx_psym <= r_psym; rx_cnt <= r_cnt; rx_w <= r_w; rx_first <= r_first;\n"
    "                rx_l <= r_l; rx_fd <= r_fd; rx_fm <= r_fm;\n")
out = os.path.join(HERE, "keyer_ser_cr.v")
open(out, "w").write(src)
frozen = os.path.join(HERE, ".frozen_keyer_ser.v")
open(frozen, "w").write(subprocess.run(["git", "-C", ROOT, "show", "keyer-s5:src/keyer_ser.v"], check=True,
                                       capture_output=True, text=True).stdout)
d = subprocess.run(["diff", "-u", "--label", "keyer-s5:src/keyer_ser.v", "--label",
                    "review/p3/b_clock_recovery/rtl/keyer_ser_cr.v", frozen, out], capture_output=True, text=True).stdout
os.remove(frozen)
open(os.path.join(HERE, "keyer_ser_cr.diff"), "w").write(d)
print("wrote", out, "and keyer_ser_cr.diff (%d changed lines)" % sum(1 for l in d.splitlines() if l[:1] in "+-" and l[:3] not in ("+++", "---")))
