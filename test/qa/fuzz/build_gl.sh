#!/usr/bin/env bash
# Build the gate-level fuzz harness (Icarus): NETLIST is a gds run's
# tt_submission/tt_um_ahan17x_keyer.v, CELLS the directory with the PDK's
# sg13cmos5l_stdcell.v and sg13cmos5l_udp.v, OUT the vvp file to write.
# The SRAM macros are the vendored behavioural models (as test/Makefile's
# gate-level build has them).
set -euo pipefail
NETLIST=$1; CELLS=$2; OUT=$3
HERE=$(cd "$(dirname "$0")" && pwd)
M=$(cd "$HERE/../../../macro" && pwd)
iverilog -g2012 -DFUNCTIONAL -DSIM -DGL_TEST -o "$OUT" -s gl_tb \
  "$HERE/gl_tb.v" "$NETLIST" "$CELLS/sg13cmos5l_stdcell.v" "$CELLS/sg13cmos5l_udp.v" \
  "$M/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v" \
  "$M/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_512x16_c2_bm_bist.v" \
  "$M/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_256x16_c2_bm_bist.v"
echo "$OUT"
