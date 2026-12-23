#!/bin/bash
# review/p3/c_bitflip/run_area.sh T
# Area and pre-layout timing of candidate 3c (recipe: ../a_crc/synth_mod.sh,
# the commands of synth/run_sram.ys). T: scratch directory. Needs LIB;
# honours LOCK.
#   unit alone:  keyer_flip for several (N bytes, M bytes, D bytes, SHADOW)
#   in place:    the chip's front end + crossbar without the tiles (NCORES=3),
#                frozen (p3_fx_frozen) against the scratch copies with the
#                unit (p3_fx_flip): the difference is what the chip would gain
#   cones:       the logic ending at the pads uo_out / uio_out / uio_oe, frozen
#                and with the unit (clock-to-pad logic of a passed-through pin)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
T=$1; mkdir -p "$T/out" "$T/fz" "$T/fl"
S="bash $HERE/../a_crc/synth_mod.sh"
for f in keyer_front.v keyer_xbar.v; do git -C "$ROOT" show keyer-s5:src/$f > "$T/fz/$f"; done
cp "$HERE/rtl/p3_fx_frozen.v" "$T/fz/"
cp "$HERE"/rtl/keyer_flip.v "$HERE"/rtl/keyer_xbar.v "$HERE"/rtl/keyer_front.v "$HERE"/rtl/p3_fx_flip.v "$T/fl/"
for cfg in "1 1 0 1" "2 1 0 1" "2 2 0 1" "2 2 1 1" "2 2 2 1" "1 1 0 0" "2 1 0 0" "2 2 0 0"; do
  set -- $cfg
  echo "unit N=$((8*$1)) M=$((8*$2)) D=$((8*$3)) bits, SHADOW=$4: $($S "$T/out/flip_$1$2$3$4" keyer_flip "$T/fl" keyer_flip.v "-chparam NB $1 -chparam MB $2 -chparam DB $3 -chparam SHADOW $4")"
done
echo "front+xbar, frozen:            $($S "$T/out/fx_frozen" p3_fx_frozen "$T/fz" "keyer_front.v keyer_xbar.v p3_fx_frozen.v" "-chparam NCORES 3")"
for cfg in "1 1 0 1" "2 2 0 1" "2 2 2 1" "1 1 0 0" "2 2 0 0"; do
  set -- $cfg
  echo "front+xbar+flip N=$((8*$1)) M=$((8*$2)) D=$((8*$3)) SHADOW=$4: $($S "$T/out/fx_flip_$1$2$3$4" p3_fx_flip "$T/fl" "keyer_flip.v keyer_front.v keyer_xbar.v p3_fx_flip.v" "-chparam NCORES 3 -chparam FLIP_NB $1 -chparam FLIP_MB $2 -chparam FLIP_DB $3 -chparam FLIP_SHADOW $4")"
done
PADS='o:uo_out o:uio_out o:uio_oe'
echo "cone -> pads, frozen:          $($S "$T/out/cone_pads_frozen" p3_fx_frozen "$T/fz" "keyer_front.v keyer_xbar.v p3_fx_frozen.v" "-chparam NCORES 3" "$PADS")"
echo "cone -> pads, with flip 16/16: $($S "$T/out/cone_pads_flip" p3_fx_flip "$T/fl" "keyer_flip.v keyer_front.v keyer_xbar.v p3_fx_flip.v" "-chparam NCORES 3" "$PADS")"
for f in fx_frozen fx_flip_2201 cone_pads_frozen cone_pads_flip; do
  echo "$f slow: $(grep -E 'Start-point' "$T/out/$f.slow.time" | sed 's/ABC: //') levels $(grep -cE 'ABC: Path' "$T/out/$f.slow.time")"
done
