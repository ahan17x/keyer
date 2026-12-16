#!/bin/bash
# Rebuilds formal/legacy_s0/ from the 0.6.1 tile (SEMANTICS 17, D-072).
#
#   formal/legacy_s0/make.sh [REF]      write the copies (REF default: multi)
#   formal/legacy_s0/make.sh --check [REF]   exit 1 if a copy differs
#
# Each file is `git show REF:src/<file>` with one mechanical rename so that
# the 0.6.1 tile can be compiled beside the 0.7 one (test/tb.v, Icarus) and
# read into the same Yosys session (formal/lineage_s1.sh): every identifier
# starting `keyer_` becomes `keyer_s0_` (module and file names, the include
# of the ISA header) and every `KEYER_` becomes `KEYER_S0_` (the header's
# macros, its include guard and the KEYER_IMEM_FLOPS switch, here
# KEYER_S0_IMEM_FLOPS). Nothing else changes. REF is the branch `multi`
# until the tag keyer-s0 exists; the copies were made from multi at 09921a4 (src/ last changed at 33bf0d5).
set -eu
cd "$(dirname "$0")"
check=0
if [ "${1:-}" = "--check" ]; then check=1; shift; fi
REF=${1:-multi}
bad=0
for f in keyer_isa.vh keyer_fifo.v keyer_imem.v keyer_pins.v keyer_core.v \
         keyer_host.v keyer_capture.v keyer_ser.v keyer_tile.v; do
  out=$(echo "$f" | sed 's/^keyer_/keyer_s0_/')
  new=$(git show "$REF:src/$f" | perl -pe 's/\bkeyer_/keyer_s0_/g; s/\bKEYER_/KEYER_S0_/g')
  if [ $check -eq 1 ]; then
    if [ "$new" != "$(cat "$out")" ]; then echo "legacy_s0: $out differs from $REF:src/$f"; bad=1; fi
  else
    printf '%s\n' "$new" > "$out"
  fi
done
[ $check -eq 1 ] && [ $bad -eq 0 ] && echo "legacy_s0: all copies match $REF"
exit $bad
