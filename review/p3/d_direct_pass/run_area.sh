#!/bin/bash
# review/p3/d_direct_pass/run_area.sh T
# Area and pre-layout timing of candidate 3d (recipe: ../a_crc/synth_mod.sh, the
# commands of synth/run_sram.ys). T: scratch directory. Needs LIB; honours LOCK.
# The chip's front end + crossbar without tiles (../c_bitflip/rtl/p3_fx_frozen.v,
# NCORES = 3), with keyer-s5's keyer_xbar.v and with the sketch's, for three
# builds of the bypass; then the logic cone that ends at the pads.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
T=$1; mkdir -p "$T/out" "$T/fz" "$T/dp"
S="bash $HERE/../a_crc/synth_mod.sh"
for f in keyer_front.v keyer_xbar.v; do git -C "$ROOT" show keyer-s5:src/$f > "$T/fz/$f"; done
cp "$T/fz/keyer_front.v" "$T/dp/"; cp "$HERE/rtl/keyer_xbar.v" "$T/dp/"
cp "$HERE/../c_bitflip/rtl/p3_fx_frozen.v" "$T/fz/"
# the same wrapper with the bypass parameters passed down
python3 - "$HERE/../c_bitflip/rtl/p3_fx_frozen.v" "$T/dp/p3_fx_frozen.v" <<'PY'
import sys
s = open(sys.argv[1]).read()
for old, new in (("    parameter NCORES = 3\n", "    parameter NCORES = 3,\n    parameter DSRC = 8,\n    parameter [13:0] DMASK = 14'h3FFF\n"),
                 ("keyer_xbar #(.NCORES (NCORES)) u_xbar", "keyer_xbar #(.NCORES (NCORES), .DIRECT_SRC (DSRC), .DIRECT_MASK (DMASK)) u_xbar")):
    assert s.count(old) == 1, old
    s = s.replace(old, new)
open(sys.argv[2], "w").write(s)
PY
F="keyer_front.v keyer_xbar.v p3_fx_frozen.v"
echo "front+xbar, frozen:                         $($S "$T/out/fx_frozen" p3_fx_frozen "$T/fz" "$F" "-chparam NCORES 3")"
echo "bypass from ui pads, all 14 outputs:        $($S "$T/out/fx_d8_all" p3_fx_frozen "$T/dp" "$F" "-chparam NCORES 3 -chparam DSRC 8 -chparam DMASK 16383")"
echo "bypass from ui pads, uo[2..7] only:         $($S "$T/out/fx_d8_uo" p3_fx_frozen "$T/dp" "$F" "-chparam NCORES 3 -chparam DSRC 8 -chparam DMASK 16128")"
echo "bypass from ui pads, uo[2] and uo[3] only:  $($S "$T/out/fx_d8_two" p3_fx_frozen "$T/dp" "$F" "-chparam NCORES 3 -chparam DSRC 8 -chparam DMASK 768")"
echo "bypass from any input pad, all 14 outputs:  $($S "$T/out/fx_d16_all" p3_fx_frozen "$T/dp" "$F" "-chparam NCORES 3 -chparam DSRC 16 -chparam DMASK 16383")"
PADS='o:uo_out o:uio_out o:uio_oe'
echo "cone -> pads, frozen:                       $($S "$T/out/cone_frozen" p3_fx_frozen "$T/fz" "$F" "-chparam NCORES 3" "$PADS")"
echo "cone -> pads, bypass from ui, all outputs:  $($S "$T/out/cone_d8_all" p3_fx_frozen "$T/dp" "$F" "-chparam NCORES 3 -chparam DSRC 8 -chparam DMASK 16383" "$PADS")"
for f in cone_frozen cone_d8_all; do
  echo "$f slow: $(grep -E 'Start-point' "$T/out/$f.slow.time" | sed 's/ABC: //') levels $(grep -cE 'ABC: Path' "$T/out/$f.slow.time")"
done
