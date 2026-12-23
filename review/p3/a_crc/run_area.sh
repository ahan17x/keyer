#!/bin/bash
# review/p3/a_crc/run_area.sh T
# Area and pre-layout timing for candidate 3a. T: scratch directory (trees
# are built there by mk_trees.sh). Needs LIB; honours LOCK. Prints one line
# per netlist and writes them to T/out/*.{stat,time}.
#   unit alone:  keyer_crc at origin/s3a, and the restructured one
#   tile 0:      keyer_tile at keyer-s5; at the merge base (keyer-s4); at
#                origin/s3a; and keyer-s5 + s3a's diff + the restructured unit
#   cones:       the logic that ends at crc_r's D inputs in the rebased tile
#                (SRAM data out / flops -> decode -> register read -> eight
#                steps -> crc_r), and, for comparison under the same method,
#                the cone that ends at the register file in the frozen tile
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
T=$1
[ -d "$T/reb/src" ] || bash "$HERE/mk_trees.sh" "$T" >/dev/null
mkdir -p "$T/out"
TILE="keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v"
S="bash $HERE/synth_mod.sh"
echo "unit, origin/s3a:   $($S "$T/out/crc_s3a" keyer_crc "$T/s3a/src" keyer_crc.v)"
echo "unit, restructured: $($S "$T/out/crc_fix" keyer_crc "$T/reb/src" keyer_crc.v)"
echo "tile, keyer-s5:     $($S "$T/out/tile_s5"  keyer_tile "$T/s5/src"  "$TILE")"
echo "tile, s5+3a+fix:    $($S "$T/out/tile_reb" keyer_tile "$T/reb/src" "$TILE keyer_crc.v")"
echo "tile, merge base:   $($S "$T/out/tile_mb"  keyer_tile "$T/mb/src"  "$TILE")"
echo "tile, origin/s3a:   $($S "$T/out/tile_s3a" keyer_tile "$T/s3a/src" "$TILE keyer_crc.v")"
echo "cone -> u_crc.crc_r.d (s5+3a+fix): $($S "$T/out/cone_crc" keyer_tile "$T/reb/src" "$TILE keyer_crc.v" "" 'o:u_crc.crc_r.d')"
echo "cone -> u_core.regs*.d (keyer-s5): $($S "$T/out/cone_regs_s5" keyer_tile "$T/s5/src" "$TILE" "" 'o:u_core.regs*.d')"
echo "cone -> u_core.regs*.d (s5+3a+fix): $($S "$T/out/cone_regs_reb" keyer_tile "$T/reb/src" "$TILE keyer_crc.v" "" 'o:u_core.regs*.d')"
for f in tile_s5 tile_reb cone_crc cone_regs_s5 cone_regs_reb; do
  for c in typ slow; do echo "$f $c: $(grep -E 'Start-point' "$T/out/$f.$c.time" | sed 's/ABC: //') levels $(grep -cE 'ABC: Path' "$T/out/$f.$c.time")"; done
done
# cheaper variants of the datapath (rtl/keyer_crc_steps.v): steps per slot
for n in 8 4 2 1; do
  echo "unit, STEPS=$n:      $($S "$T/out/crc_steps$n" keyer_crc_steps "$HERE/rtl" keyer_crc_steps.v "-chparam STEPS $n")"
done
