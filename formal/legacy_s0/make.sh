#!/bin/bash
# Writes keyer-s0's tile (0.6.1) into src/ as keyer_s0_* (SEMANTICS 19, D-085).
#
#   formal/legacy_s0/make.sh [REF]           write the copies (REF default: keyer-s0)
#   formal/legacy_s0/make.sh --check [REF]   exit 1 if a copy differs from REF
#
# Each file is `git show REF:src/<file>` with one mechanical rename so that
# the 0.6.1 tile can be built beside the 0.7 one: in the chip, as the
# 256-word tiles of the hybrid (src/tt_um_ahan17x_keyer.v, MEM512), in
# test/tb.v (Icarus) and in one Yosys session (formal/lineage_s1.sh):
# every identifier starting `keyer_` becomes `keyer_s0_` (module and file
# names, the include of the ISA header) and every `KEYER_` becomes
# `KEYER_S0_` (the header's macros, its include guard and the
# KEYER_IMEM_FLOPS switch, here KEYER_S0_IMEM_FLOPS). Nothing else changes.
# The 256 x 16 SRAM blackbox, RM_IHPSG13_1P_256x16_c2_bm_bist.v, is copied
# without a rename (it is the macro's name).
#
# The tile sources of branch `multi` (from which formal/legacy_s0/ was first
# made, at 09921a4) and of tag keyer-s0 are identical: `git diff keyer-s0
# multi` on the nine files is empty (checked 2026-12-16).
#
# --check compares bytes (cmp). formal/legacy_s0/equiv.sh proves the
# generated tile equivalent to the tag's keyer_tile.
set -eu
cd "$(dirname "$0")/../.."
check=0
if [ "${1:-}" = "--check" ]; then check=1; shift; fi
REF=${1:-keyer-s0}
git rev-parse -q --verify "$REF^{commit}" >/dev/null ||
  { echo "legacy_s0: no git ref '$REF' in this checkout (git fetch origin tag $REF)"; exit 2; }
TMP=$(mktemp "${TMPDIR:-/tmp}/legacy_s0.XXXXXX")
trap 'rm -f "$TMP"' EXIT
bad=0
for f in keyer_isa.vh keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v \
         keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v \
         RM_IHPSG13_1P_256x16_c2_bm_bist.v; do
  case $f in
    keyer_*) out=src/$(echo "$f" | sed 's/^keyer_/keyer_s0_/')
             git show "$REF:src/$f" | perl -pe 's/\bkeyer_/keyer_s0_/g; s/\bKEYER_/KEYER_S0_/g' > "$TMP" ;;
    *)       out=src/$f
             git show "$REF:src/$f" > "$TMP" ;;
  esac
  if [ $check -eq 1 ]; then
    cmp -s "$TMP" "$out" || { echo "legacy_s0: $out differs from $REF:src/$f"; bad=1; }
  else
    cp "$TMP" "$out"
  fi
done
[ $check -eq 1 ] && [ $bad -eq 0 ] && echo "legacy_s0: src/keyer_s0_* and the 256 x 16 blackbox match $REF"
exit $bad
