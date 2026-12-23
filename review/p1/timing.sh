#!/bin/bash
# review/p1/timing.sh [SRCDIR] [TOP] [OUT]
# Pre-layout, no-wire estimate of the longest combinational path: the baseline recipe
# (synth/run_sram.ys, flattened) with ABC's default mapping script followed by the
# finishing steps the layout flow uses (run 51012864700, 06-yosys-synthesis/DELAY_4.abc:
# `buffer -c -N 10; topo; stime -c; upsize -c; dnsize -c; stime -p`, driving cell buf_4,
# load 6 fF), once on the typical and once on the slow liberty. Without the buffering
# the answer is the unbuffered reset net (fanout 1672), not logic. The number is the
# logic between flop / SRAM / pad boundaries only: no clock-to-Q, no setup, no wires, no
# repair buffers. With MAP=layout (and RUN) the mapping script is the layout run's
# DELAY_4.abc itself, which maps for delay: use it to compare two versions' worst path
# (the default, area-oriented mapping moves the longest path by up to 10% between
# netlists of different structure). TOP defaults to the chip (NCORES=3, MEM512=1); for another TOP the
# module is synthesised alone with its default parameters.
. "$(dirname "$0")/common.sh"
SRC=${1:-$(frozen)}; TOP=${2:-tt_um_ahan17x_keyer}; OUT=${3:-$P1TMP/timing_$TOP}
files=""; for f in $CHIP_FILES; do files="$files $SRC/$f"; done
CH=""; [ "$TOP" = tt_um_ahan17x_keyer ] && CH="-chparam NCORES 3 -chparam MEM512 1"
if [ "${MAP:-}" = layout ]; then   # the layout run's own delay-oriented script (SYNTH_STRATEGY DELAY 4)
  grep -v print_stats "${RUN:?set RUN}/GDS_logs/runs/wokwi/06-yosys-synthesis/DELAY_4.abc" > "$OUT.abc"
else
  echo 'strash; &get -n; &fraig -x; &put; scorr; dc2; dretime; strash; &get -n; &dch -f; &nf; &put; buffer -c -N 10; topo; stime -c; upsize -c; dnsize -c; stime -p' > "$OUT.abc"
fi
printf 'set_driving_cell sg13cmos5l_buf_4\nset_load 6.0\n' > "$OUT.sdc"
for corner in typ slow; do
  L=$LIB; [ $corner = slow ] && L=$LIBSLOW
  cat > "$OUT.$corner.ys" <<YS
read_verilog -lib $SRC/RM_IHPSG13_1P_512x16_c2_bm_bist.v
read_verilog -lib $SRC/RM_IHPSG13_1P_256x16_c2_bm_bist.v
read_verilog -I$SRC $files
hierarchy -check -top $TOP $CH
proc; flatten; opt -full; memory -nomap; opt; memory_map; opt -full
techmap; opt -fast
dfflibmap -liberty $L
abc -liberty $L -constr $OUT.sdc -script $OUT.abc
opt_clean
tee -o $OUT.$corner.stat stat -liberty $L
write_json $OUT.$corner.json
YS
  heavy "$YOSYS" -l "$OUT.$corner.log" "$OUT.$corner.ys" >/dev/null 2>&1 || { echo "yosys failed ($corner)"; tail -5 "$OUT.$corner.log"; exit 1; }
  python3 "$P1/stime.py" "$OUT.$corner.log" $corner "$OUT.$corner.json" ${STIME_V:-}
done
