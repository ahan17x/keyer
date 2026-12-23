#!/usr/bin/env python3
"""review/p3/c_bitflip/mk_rtl.py: writes the scratch copies of keyer_xbar.v and
keyer_front.v for candidate 3c from the frozen sources (git show keyer-s5:src/...)
by exact text replacement, so the whole change is this file. Every replacement
must match exactly once or the script stops.

    python3 review/p3/c_bitflip/mk_rtl.py        (from the repository root)

Writes review/p3/c_bitflip/rtl/keyer_xbar.v and keyer_front.v. keyer_flip.v
(the unit itself) is hand-written beside them.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
NOTE = ("/* REVIEW SKETCH (review/p3/c_bitflip): keyer-s5's %s with the hardware-timed\n"
        " * bit flip added by mk_rtl.py. Not part of the chip. */\n")


def show(name):
    return subprocess.run(["git", "-C", ROOT, "show", "keyer-s5:src/" + name],
                          capture_output=True, text=True, check=True).stdout


def sub(text, old, new):
    if text.count(old) != 1:
        sys.exit("mk_rtl: expected exactly one match of:\n" + old)
    return text.replace(old, new)


# ---- keyer_xbar.v: the unit, and bit 5 of a PASS byte opts a pin in -------------
x = show("keyer_xbar.v")
x = sub(x, "    input  wire                 front_miso,\n",
        "    input  wire                 front_miso,\n"
        "    input  wire                 flip_cfg_we,  // FLIPN data byte flip_idx written\n"
        "    input  wire [3:0]           flip_idx,\n"
        "    input  wire                 flip_ctl_we,  // FLIPC byte 0 written\n"
        "    input  wire [7:0]           flip_wdata,\n"
        "    output wire [7:0]           flip_status,\n")
x = sub(x, "    // transpose to pin-major:",
        "    // ---- hardware-timed flip: hf inverts the passed pins with PASS bit 5 set ----\n"
        "    wire hf;\n"
        "    keyer_flip #(.NB(FLIP_NB), .MB(FLIP_MB), .DB(FLIP_DB), .SHADOW(FLIP_SHADOW)) u_flip (\n"
        "        .clk (clk), .rst_n (rst_n), .xs (xs),\n"
        "        .cfg_we (flip_cfg_we), .cfg_idx (flip_idx), .ctl_we (flip_ctl_we),\n"
        "        .wdata (flip_wdata), .hf (hf), .status (flip_status)\n"
        "    );\n\n"
        "    // transpose to pin-major:")
x = sub(x, "    parameter NCORES = 2\n",
        "    parameter NCORES = 2,\n    parameter FLIP_NB = 2,\n    parameter FLIP_MB = 2,\n"
        "    parameter FLIP_DB = 0,\n    parameter FLIP_SHADOW = 1\n")
x = sub(x, "assign uio_out[p] = thru ? xs[pb[3:0]] ^ b : ~multi & |(o & out);",
        "assign uio_out[p] = thru ? xs[pb[3:0]] ^ b ^ (pb[5] & hf) : ~multi & |(o & out);")
x = sub(x, "assign uo_out[p] = thru ? xs[pb[3:0]] ^ b : (multi ? &(~o | v) : |(o & v));",
        "assign uo_out[p] = thru ? xs[pb[3:0]] ^ b ^ (pb[5] & hf) : (multi ? &(~o | v) : |(o & v));")
open(os.path.join(HERE, "rtl", "keyer_xbar.v"), "w").write(NOTE % "keyer_xbar.v" + x)

# ---- keyer_front.v: 0x76 FLIPN and 0x77 FLIPC ------------------------------------
f = show("keyer_front.v")
f = sub(f, "    output wire [5*8-1:0]       loop          // loop[j] = loop[j*8 +: 8] (LOOP byte j)\n",
        "    output wire [5*8-1:0]       loop,         // loop[j] = loop[j*8 +: 8] (LOOP byte j)\n"
        "    output wire                 flip_cfg_we,  // 0x76 FLIPN: data byte flip_idx is written\n"
        "    output wire [3:0]           flip_idx,\n"
        "    output wire                 flip_ctl_we,  // 0x77 FLIPC: byte 0 is written\n"
        "    output wire [7:0]           flip_wdata,\n"
        "    input  wire [7:0]           flip_status   // read of FLIPC byte 0\n")
f = sub(f, "                     F_PASS = 3'd4, F_LOOP = 3'd5;\n",
        "                     F_PASS = 3'd4, F_LOOP = 3'd5, F_FLIPN = 3'd6, F_FLIPC = 3'd7;\n")
f = sub(f, "    localparam [7:0] FRONT_VERSION = 8'd2;", "    localparam [7:0] FRONT_VERSION = 8'd3;")
f = sub(f, "    integer i;\n    always @(posedge clk) begin\n        if (!rst_n) begin\n            sel      <= TILE0;",
        "    assign flip_cfg_we = wr_data && rsel == F_FLIPN;\n"
        "    assign flip_ctl_we = wr_data && rsel == F_FLIPC && data_idx == 4'd0;\n"
        "    assign flip_idx    = data_idx;\n"
        "    assign flip_wdata  = shift_in;\n"
        "    integer i;\n    always @(posedge clk) begin\n        if (!rst_n) begin\n            sel      <= TILE0;")
f = sub(f, "            F_LOOP:    rd_byte = loop_rd;\n",
        "            F_LOOP:    rd_byte = loop_rd;\n"
        "            F_FLIPC:   if (data_idx == 4'd0) rd_byte = flip_status;\n")
open(os.path.join(HERE, "rtl", "keyer_front.v"), "w").write(NOTE % "keyer_front.v" + f)
print("wrote rtl/keyer_xbar.v and rtl/keyer_front.v")
