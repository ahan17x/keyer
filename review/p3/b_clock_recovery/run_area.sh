#!/bin/bash
# Review part 3b: area and pre-layout timing of the frozen serializer against
# the sketch, each synthesised alone with the recipe of synth/run_sram.ys
# (review/p3/a_crc/synth_mod.sh: area from `stat -liberty`, delay from ABC
# `topo; stime -p` on the typical and the slow liberty; logic only, no wires,
# no clock-to-Q, no setup).
# Usage (repository root): LIB=...typ_1p20V_25C.lib review/p3/b_clock_recovery/run_area.sh [OUT]
# LOCK=dir makes every yosys run take that directory as a mutex.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
OUT=${1:-${OUT:-${TMPDIR:-/tmp}/keyer_p3b}}
SM="$HERE/../a_crc/synth_mod.sh"
mkdir -p "$OUT/frozen" "$OUT/syn"
git -C "$ROOT" show keyer-s5:src/keyer_ser.v > "$OUT/frozen/keyer_ser.v"
git -C "$ROOT" show keyer-s5:src/keyer_s0_ser.v > "$OUT/frozen/keyer_s0_ser.v"
cp "$HERE/rtl/keyer_ser_cr.v" "$OUT/syn/keyer_ser_cr.v"
echo "frozen:"
bash "$SM" "$OUT/syn/ser"    keyer_ser    "$OUT/frozen" keyer_ser.v
bash "$SM" "$OUT/syn/s0ser"  keyer_s0_ser "$OUT/frozen" keyer_s0_ser.v
echo "sketch (FK, FW):"
for p in "1 1" "4 4" "8 1" "16 1"; do
    set -- $p
    printf '(%s, %s) ' "$1" "$2"
    bash "$SM" "$OUT/syn/cr_$1_$2" keyer_ser_cr "$OUT/syn" keyer_ser_cr.v "-chparam FK $1 -chparam FW $2"
done
echo "worst path, typical corner (start, end):"
for n in ser cr_8_1 cr_16_1; do
    printf '%s: ' "$n"; grep -E 'Start-point|End-point' "$OUT/syn/$n.typ.time" | sed 's/ABC: //' | tr '\n' ' '; echo
done
