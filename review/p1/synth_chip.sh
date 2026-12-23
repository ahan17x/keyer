#!/bin/bash
# review/p1/synth_chip.sh MODE [SRCDIR] [OUT]
# Synthesise the whole chip (NCORES=3, MEM512=1: config.json SYNTH_PARAMETERS) with the
# recipe of synth/run_sram.ys (SRAM macros black-boxed, typ liberty).
#   MODE  flat  the repo's recipe verbatim (proc; flatten; ...; abc -liberty)
#         hier  the same without `flatten`, so stat reports each module
#         synth the same mapping after yosys' own `synth -flatten` (alumacc, share, fsm,
#               memory passes: nearer to what the layout flow's synthesis does); a second
#               opinion on every saving, never the baseline
#   SRCDIR  directory of sources (default: src/ at keyer-s5)
#   OUT     prefix for OUT.log, OUT.stat, OUT.json (default $P1TMP/chip_MODE)
# Prints the cell count, flop count and area.
. "$(dirname "$0")/common.sh"
MODE=${1:-flat}; SRC=${2:-$(frozen)}; OUT=${3:-$P1TMP/chip_$MODE}
FL=""; [ "$MODE" = flat ] && FL="flatten;"
FRONT="proc; $FL opt -full; memory -nomap; opt; memory_map; opt -full
techmap; opt -fast"
[ "$MODE" = synth ] && FRONT="synth -top tt_um_ahan17x_keyer -flatten"
files=""; for f in $CHIP_FILES; do files="$files $SRC/$f"; done
cat > "$OUT.ys" <<YS
read_verilog -lib $SRC/RM_IHPSG13_1P_512x16_c2_bm_bist.v
read_verilog -lib $SRC/RM_IHPSG13_1P_256x16_c2_bm_bist.v
read_verilog -I$SRC $files
hierarchy -check -top tt_um_ahan17x_keyer -chparam NCORES 3 -chparam MEM512 1
$FRONT
dfflibmap -liberty $LIB
abc -liberty $LIB
opt_clean
tee -o $OUT.stat stat -liberty $LIB -top tt_um_ahan17x_keyer
write_json $OUT.json
YS
heavy "$YOSYS" -q -l "$OUT.log" "$OUT.ys" 2>/dev/null || { echo "yosys failed"; tail -20 "$OUT.log"; exit 1; }
python3 "$P1/statsum.py" "$OUT.stat"
