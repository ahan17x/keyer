#!/bin/sh
# Build the RT16 latency testbench: info.yaml's source_files, the SRAM models
# (as test/Makefile), -DFUNCTIONAL, SYNTHESIS undefined; NCORES=3 MEM512=1 set
# in lat_tb.v's instance.
set -e
W=$(cd "$(dirname "$0")" && pwd); R=${KEYER_REPO:-$W/../../../..}
cd $W
SRCS=$(sed -n '/source_files:/,/^$/p' $R/info.yaml | sed -n 's/^ *- *"\(.*\.v\)"/\1/p' | sed "s#^#$R/src/#")
M=$R/macro
nice -n 19 iverilog -g2012 -DFUNCTIONAL -I $R/src -s lat_tb -o $W/lat_tb.vvp \
  $SRCS \
  $M/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v \
  $M/RM_IHPSG13_1P_512x16_c2_bm_bist/RM_IHPSG13_1P_512x16_c2_bm_bist.v \
  $M/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_256x16_c2_bm_bist.v \
  $W/lat_tb.v
