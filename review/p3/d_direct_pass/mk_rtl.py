#!/usr/bin/env python3
"""review/p3/d_direct_pass/mk_rtl.py: writes rtl/keyer_xbar.v, keyer-s5's crossbar
(git show keyer-s5:src/keyer_xbar.v) with a direct, unsynchronised pass-through,
by exact text replacement (each must match once). The whole change is this file.

    python3 review/p3/d_direct_pass/mk_rtl.py        (from the repository root)

PASS bit 4 (stored today, unused) selects the direct path for a passed pin:
  DIRECT_SRC = 8   the source is ui[src[2:0]] and only when src[3] = 1 (pins
                   8-15, inputs only: no path from a pad back to itself)
  DIRECT_SRC = 16  any of the 16 input pads (uio pads included)
  DIRECT_MASK      bit i: output i (0-7 uio, 8-13 uo[2..7]) has the bypass
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))


def sub(text, old, new):
    if text.count(old) != 1:
        sys.exit("mk_rtl: expected exactly one match of:\n" + old)
    return text.replace(old, new)


x = subprocess.run(["git", "-C", ROOT, "show", "keyer-s5:src/keyer_xbar.v"],
                   capture_output=True, text=True, check=True).stdout
x = sub(x, "    parameter NCORES = 2\n",
        "    parameter NCORES = 2,\n"
        "    parameter DIRECT_SRC = 8,               // 8: ui pads only; 16: any input pad\n"
        "    parameter [13:0] DIRECT_MASK = 14'h3FFF // outputs that have the bypass\n")
x = sub(x, "    // transpose to pin-major:",
        "    // ---- direct pass-through (review sketch): the pads, not synchronised ------\n"
        "    wire [15:0] pads = {ui_in, uio_in};\n\n"
        "    // transpose to pin-major:")
DSEL = ("            wire              dsel  = pb[4] & DIRECT_MASK[%s] & ((DIRECT_SRC == 16) | pb[3]);\n"
        "            wire              dv    = (DIRECT_SRC == 16) ? pads[pb[3:0]] : ui_in[pb[2:0]];\n"
        "            wire              sv    = dsel ? dv : xs[pb[3:0]];   // direct or two flops late\n")
x = sub(x, "            assign uio_oe[p]  = thru |",
        DSEL % "p" + "            assign uio_oe[p]  = thru |")
x = sub(x, "assign uio_out[p] = thru ? xs[pb[3:0]] ^ b : ~multi & |(o & out);",
        "assign uio_out[p] = thru ? sv ^ b : ~multi & |(o & out);")
x = sub(x, "            assign uo_out[p] = thru ? xs[pb[3:0]] ^ b : (multi ? &(~o | v) : |(o & v));",
        DSEL % "p+6" + "            assign uo_out[p] = thru ? sv ^ b : (multi ? &(~o | v) : |(o & v));")
note = ("/* REVIEW SKETCH (review/p3/d_direct_pass): keyer-s5's keyer_xbar.v with a direct\n"
        " * pass-through selected by PASS bit 4, written by mk_rtl.py. Not part of the chip. */\n")
open(os.path.join(HERE, "rtl", "keyer_xbar.v"), "w").write(note + x)
print("wrote rtl/keyer_xbar.v")
